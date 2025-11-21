"""JIRA integration tools for issue tracking and project management."""

import json
import logging
from datetime import datetime, timedelta
from typing import Any, Optional

from agents import function_tool
from jira import JIRA
from jira.exceptions import JIRAError

from tools.base import ToolResponse
from utils.config import get_settings
from utils.performance import timing

logger = logging.getLogger(__name__)

# Initialize JIRA client at module level
settings = get_settings()
jira_client: Optional[JIRA] = None

if settings.is_jira_configured:
    try:
        # Initialize JIRA client with server and API token
        # For Atlassian Cloud, use basic_auth with email + API token
        if settings.jira_email:
            # Atlassian Cloud authentication (email + API token)
            jira_client = JIRA(
                server=settings.jira_server,
                basic_auth=(settings.jira_email, settings.jira_api_token),
            )
        else:
            # Fallback: token-only auth (for PAT or self-hosted)
            jira_client = JIRA(
                server=settings.jira_server,
                token_auth=settings.jira_api_token,
            )
        logger.info(f"JIRA client initialized for server: {settings.jira_server}")
    except Exception as e:
        logger.error(f"Failed to initialize JIRA client: {e}")
        jira_client = None
else:
    logger.warning(
        "JIRA not configured. Set jira_server, jira_email, and jira_api_token in config.yaml."
    )


def _format_issue(issue: Any) -> dict[str, Any]:
    """Format a JIRA issue into a standardized dictionary.

    Args:
        issue: JIRA issue object

    Returns:
        Formatted issue dictionary with key fields
    """
    try:
        fields = issue.fields

        # Extract assignee information
        assignee = "Unassigned"
        if hasattr(fields, "assignee") and fields.assignee:
            assignee = fields.assignee.displayName

        # Extract reporter information
        reporter = "Unknown"
        if hasattr(fields, "reporter") and fields.reporter:
            reporter = fields.reporter.displayName

        # Extract status
        status = fields.status.name if hasattr(fields, "status") else "Unknown"

        # Extract priority
        priority = fields.priority.name if hasattr(fields, "priority") else "None"

        # Extract story points (custom field, may vary)
        story_points = None
        if hasattr(fields, "customfield_10016"):  # Common story points field
            story_points = fields.customfield_10016

        # Extract labels
        labels = fields.labels if hasattr(fields, "labels") else []

        # Format dates
        created = fields.created if hasattr(fields, "created") else None
        updated = fields.updated if hasattr(fields, "updated") else None

        return {
            "key": issue.key,
            "summary": fields.summary,
            "description": fields.description[:500] if fields.description else None,
            "status": status,
            "priority": priority,
            "assignee": assignee,
            "reporter": reporter,
            "issue_type": fields.issuetype.name if hasattr(fields, "issuetype") else "Unknown",
            "labels": labels,
            "story_points": story_points,
            "created": created,
            "updated": updated,
            "url": f"{settings.jira_server}/browse/{issue.key}",
        }
    except Exception as e:
        logger.error(f"Error formatting issue {issue.key}: {e}")
        return {
            "key": issue.key,
            "summary": "Error formatting issue",
            "error": str(e),
        }


def jira_get_my_issues_impl(
    status_filter: str = "",
    days_back: int = 7,
    max_results: int = 50,
) -> str:
    """Get issues assigned to the current user.

    Args:
        status_filter: Filter by status (e.g., "Open", "In Progress", "Done"). Leave empty for all.
        days_back: Only show issues updated in the last N days (default: 7)
        max_results: Maximum number of results to return (default: 50)

    Returns:
        JSON string with list of issues
    """
    with timing() as timer:
        if not jira_client:
            return ToolResponse.error(
                tool_name="jira_get_my_issues",
                error="JIRA not configured. Set jira_server, jira_email, and jira_api_token in config.yaml.",
                duration_ms=timer.elapsed_ms(),
            ).to_json()

        try:
            # Build JQL query
            jql_parts = ["assignee = currentUser()"]

            # Add status filter if provided
            if status_filter:
                jql_parts.append(f'status = "{status_filter}"')

            # Add date filter
            if days_back > 0:
                jql_parts.append(f"updated >= -{days_back}d")

            # Add project filter if configured
            if settings.jira_project:
                jql_parts.append(f'project = "{settings.jira_project}"')

            jql_query = " AND ".join(jql_parts)
            jql_query += " ORDER BY updated DESC"

            logger.debug(f"Executing JQL: {jql_query}")

            # Get accurate total count first (maxResults=0 returns all and sets total correctly)
            count_result = jira_client.search_issues(jql_query, maxResults=0)
            total_available = len(count_result)

            # Now fetch limited results
            issues = jira_client.search_issues(
                jql_query,
                maxResults=max_results,
                fields="summary,description,status,priority,assignee,reporter,issuetype,labels,created,updated,customfield_10016",
            )

            # Format results
            formatted_issues = [_format_issue(issue) for issue in issues]

            # Check if results were truncated
            truncated = total_available > len(formatted_issues)

            # Build informative message
            if truncated:
                message = f"Found {len(formatted_issues)} of {total_available} issues assigned to you (limited by max_results={max_results}). Increase max_results to get all results."
            else:
                message = f"Found {len(formatted_issues)} issue(s) assigned to you"

            return ToolResponse.success(
                tool_name="jira_get_my_issues",
                data={
                    "issues": formatted_issues,
                    "count": total_available,
                    "truncated": truncated,
                    "jql": jql_query,
                },
                message=message,
                duration_ms=timer.elapsed_ms(),
                total_count=total_available,
                result_type="jira_issues_result"
            ).to_json()

        except JIRAError as e:
            error_msg = f"JIRA API error: {e.status_code} - {e.text}"
            logger.error(error_msg)
            return ToolResponse.error(
                tool_name="jira_get_my_issues",
                error=error_msg,
                duration_ms=timer.elapsed_ms(),
            ).to_json()
        except Exception as e:
            logger.error(f"Unexpected error in jira_get_my_issues: {e}")
            return ToolResponse.error(
                tool_name="jira_get_my_issues",
                error=str(e),
                duration_ms=timer.elapsed_ms(),
            ).to_json()


@function_tool
def jira_get_my_issues(
    status_filter: str = "",
    days_back: int = 7,
    max_results: int = 50,
) -> str:
    """Get issues assigned to the current user, optionally filtered by status and date.

    Use this tool to find your assigned JIRA tickets, especially for standup updates.

    Args:
        status_filter: Filter by status (e.g., "Open", "In Progress", "Done"). Leave empty for all statuses.
        days_back: Only show issues updated in the last N days (default: 7). Use 1-2 for standup updates.
        max_results: Maximum number of results to return (default: 50)

    Returns:
        JSON string with list of issues including key, summary, status, priority, and more.

    Examples:
        jira_get_my_issues(days_back=2) - Get issues updated in last 2 days for standup
        jira_get_my_issues(status_filter="In Progress") - Get all in-progress issues
    """
    return jira_get_my_issues_impl(status_filter, days_back, max_results)


def jira_get_issue_impl(issue_key: str) -> str:
    """Get detailed information about a specific JIRA issue.

    Args:
        issue_key: JIRA issue key (e.g., "PROJ-123")

    Returns:
        JSON string with detailed issue information
    """
    with timing() as timer:
        if not jira_client:
            return ToolResponse.error(
                tool_name="jira_get_issue",
                error="JIRA not configured. Set jira_server, jira_email, and jira_api_token in config.yaml.",
                duration_ms=timer.elapsed_ms(),
            ).to_json()

        try:
            # Fetch the issue
            issue = jira_client.issue(
                issue_key,
                fields="summary,description,status,priority,assignee,reporter,issuetype,labels,created,updated,customfield_10016,comment",
            )

            # Format the issue
            formatted_issue = _format_issue(issue)

            # Add full description (not truncated)
            formatted_issue["description"] = issue.fields.description

            # Add comment count
            comment_count = 0
            if hasattr(issue.fields, "comment") and issue.fields.comment:
                comment_count = len(issue.fields.comment.comments)
            formatted_issue["comment_count"] = comment_count

            return ToolResponse.success(
                tool_name="jira_get_issue",
                data=formatted_issue,
                message=f"Retrieved issue {issue_key}",
                duration_ms=timer.elapsed_ms(),
                result_type="jira_issue_detail"
            ).to_json()

        except JIRAError as e:
            if e.status_code == 404:
                error_msg = f"Issue {issue_key} not found"
            else:
                error_msg = f"JIRA API error: {e.status_code} - {e.text}"
            logger.error(error_msg)
            return ToolResponse.error(
                tool_name="jira_get_issue",
                error=error_msg,
                duration_ms=timer.elapsed_ms(),
            ).to_json()
        except Exception as e:
            logger.error(f"Unexpected error in jira_get_issue: {e}")
            return ToolResponse.error(
                tool_name="jira_get_issue",
                error=str(e),
                duration_ms=timer.elapsed_ms(),
            ).to_json()


@function_tool
def jira_get_issue(issue_key: str) -> str:
    """Get detailed information about a specific JIRA issue by its key.

    Use this tool to get full details about a specific ticket, including description,
    status, assignee, priority, labels, and comment count.

    Args:
        issue_key: JIRA issue key (e.g., "PROJ-123", "ENG-456")

    Returns:
        JSON string with detailed issue information including all fields and metadata.

    Examples:
        jira_get_issue("PROJ-123") - Get full details of issue PROJ-123
    """
    return jira_get_issue_impl(issue_key)


def jira_get_issue_activity_impl(issue_key: str, days_back: int = 2) -> str:
    """Get recent activity and comments on a JIRA issue.

    Args:
        issue_key: JIRA issue key (e.g., "PROJ-123")
        days_back: Number of days to look back for activity (default: 2)

    Returns:
        JSON string with recent comments and activity
    """
    with timing() as timer:
        if not jira_client:
            return ToolResponse.error(
                tool_name="jira_get_issue_activity",
                error="JIRA not configured. Set jira_server, jira_email, and jira_api_token in config.yaml.",
                duration_ms=timer.elapsed_ms(),
            ).to_json()

        try:
            # Fetch the issue with comments and changelog
            issue = jira_client.issue(issue_key, expand="changelog")

            # Calculate cutoff date
            cutoff_date = datetime.now() - timedelta(days=days_back)

            # Extract recent comments
            recent_comments = []
            if hasattr(issue.fields, "comment") and issue.fields.comment:
                for comment in issue.fields.comment.comments:
                    # Parse comment created date
                    comment_date = datetime.strptime(
                        comment.created, "%Y-%m-%dT%H:%M:%S.%f%z"
                    ).replace(tzinfo=None)

                    if comment_date >= cutoff_date:
                        # Safely get author name (might be None or missing)
                        author_name = "Unknown"
                        if hasattr(comment, "author") and comment.author:
                            author_name = getattr(comment.author, "displayName", "Unknown")

                        recent_comments.append({
                            "author": author_name,
                            "body": comment.body,
                            "created": comment.created,
                        })

            # Extract recent changelog entries (status changes, field updates)
            recent_changes = []
            if hasattr(issue, "changelog"):
                for history in issue.changelog.histories:
                    # Parse history created date
                    history_date = datetime.strptime(
                        history.created, "%Y-%m-%dT%H:%M:%S.%f%z"
                    ).replace(tzinfo=None)

                    if history_date >= cutoff_date:
                        # Safely get author name (might be None or missing)
                        author_name = "Unknown"
                        if hasattr(history, "author") and history.author:
                            author_name = getattr(history.author, "displayName", "Unknown")

                        for item in history.items:
                            recent_changes.append({
                                "author": author_name,
                                "field": item.field,
                                "from": item.fromString,
                                "to": item.toString,
                                "created": history.created,
                            })

            return ToolResponse.success(
                tool_name="jira_get_issue_activity",
                data={
                    "issue_key": issue_key,
                    "comments": recent_comments,
                    "changes": recent_changes,
                    "days_back": days_back,
                },
                message=f"Found {len(recent_comments)} comment(s) and {len(recent_changes)} change(s) in the last {days_back} days",
                duration_ms=timer.elapsed_ms(),
                total_count=len(recent_comments) + len(recent_changes),
            ).to_json()

        except JIRAError as e:
            if e.status_code == 404:
                error_msg = f"Issue {issue_key} not found"
            else:
                error_msg = f"JIRA API error: {e.status_code} - {e.text}"
            logger.error(error_msg)
            return ToolResponse.error(
                tool_name="jira_get_issue_activity",
                error=error_msg,
                duration_ms=timer.elapsed_ms(),
            ).to_json()
        except Exception as e:
            logger.error(f"Unexpected error in jira_get_issue_activity: {e}")
            return ToolResponse.error(
                tool_name="jira_get_issue_activity",
                error=str(e),
                duration_ms=timer.elapsed_ms(),
            ).to_json()


@function_tool
def jira_get_issue_activity(issue_key: str, days_back: int = 2) -> str:
    """Get recent activity, comments, and field changes on a JIRA issue.

    Use this tool to understand what happened on a ticket recently - useful for standup
    updates to show progress and activity.

    Args:
        issue_key: JIRA issue key (e.g., "PROJ-123")
        days_back: Number of days to look back for activity (default: 2, good for standup)

    Returns:
        JSON string with recent comments and changes including author, content, and timestamps.

    Examples:
        jira_get_issue_activity("PROJ-123") - Get last 2 days of activity
        jira_get_issue_activity("ENG-456", days_back=7) - Get last week's activity
    """
    return jira_get_issue_activity_impl(issue_key, days_back)


def jira_search_issues_impl(jql_query: str, max_results: int = 50) -> str:
    """Search for JIRA issues using JQL (JIRA Query Language).

    Args:
        jql_query: JQL query string (e.g., "project = PROJ AND status = Open")
        max_results: Maximum number of results to return (default: 50)

    Returns:
        JSON string with search results
    """
    with timing() as timer:
        if not jira_client:
            return ToolResponse.error(
                tool_name="jira_search_issues",
                error="JIRA not configured. Set jira_server, jira_email, and jira_api_token in config.yaml.",
                duration_ms=timer.elapsed_ms(),
            ).to_json()

        try:
            logger.debug(f"Executing JQL: {jql_query}")

            # Get accurate total count first (maxResults=0 returns all and sets total correctly)
            count_result = jira_client.search_issues(jql_query, maxResults=0)
            total_available = len(count_result)

            # Now fetch limited results
            issues = jira_client.search_issues(
                jql_query,
                maxResults=max_results,
                fields="summary,description,status,priority,assignee,reporter,issuetype,labels,created,updated,customfield_10016",
            )

            # Format results
            formatted_issues = [_format_issue(issue) for issue in issues]

            # Check if results were truncated
            truncated = total_available > len(formatted_issues)

            # Build informative message
            if truncated:
                message = f"Found {len(formatted_issues)} of {total_available} total issues (limited by max_results={max_results}). Increase max_results to get all results."
            else:
                message = f"Found {len(formatted_issues)} issue(s) matching query"

            return ToolResponse.success(
                tool_name="jira_search_issues",
                data={
                    "issues": formatted_issues,
                    "count": total_available,
                    "truncated": truncated,
                    "jql": jql_query,
                },
                message=message,
                duration_ms=timer.elapsed_ms(),
                total_count=total_available,
                result_type="jira_issues_result"
            ).to_json()

        except JIRAError as e:
            error_msg = f"JIRA API error: {e.status_code} - {e.text}"
            logger.error(error_msg)
            return ToolResponse.error(
                tool_name="jira_search_issues",
                error=error_msg,
                duration_ms=timer.elapsed_ms(),
            ).to_json()
        except Exception as e:
            logger.error(f"Unexpected error in jira_search_issues: {e}")
            return ToolResponse.error(
                tool_name="jira_search_issues",
                error=str(e),
                duration_ms=timer.elapsed_ms(),
            ).to_json()


@function_tool
def jira_search_issues(jql_query: str, max_results: int = 50) -> str:
    """Search for JIRA issues using JQL (JIRA Query Language).

    Use this tool for advanced searches beyond simple filters. JQL is a powerful
    query language for finding issues based on multiple criteria.

    Args:
        jql_query: JQL query string. Examples:
            - "project = PROJ AND status = Open"
            - "assignee = currentUser() AND updated >= -7d"
            - "text ~ 'authentication' AND type = Bug"
        max_results: Maximum number of results to return (default: 50)

    Returns:
        JSON string with list of matching issues and their details.

    Examples:
        jira_search_issues("project = ENG AND status = Open AND priority = High")
        jira_search_issues("assignee = currentUser() AND sprint in openSprints()")
    """
    return jira_search_issues_impl(jql_query, max_results)
