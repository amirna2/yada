"""GitHub integration tools."""

import json
import traceback
from typing import Optional
from datetime import datetime, timedelta
import logging

from agents import function_tool
from github import Github, GithubException

from tools.base import ToolResponse, ToolStatus
from utils.config import get_settings
from utils.performance import timing

logger = logging.getLogger(__name__)

# Initialize GitHub client (module-level singleton)
settings = get_settings()
GITHUB_TOKEN = settings.github_token
GITHUB_REPOS = settings.github_repos  # List of "owner/repo" strings
GITHUB_DEFAULT_REPO = settings.github_repo  # Default repo (first or explicitly set)

gh = None
repos: dict = {}  # Map of repo_name -> PyGithub repo object

if not GITHUB_TOKEN:
    logger.warning("GitHub not configured in config.yaml. GitHub tools will not be available.")
else:
    gh = Github(GITHUB_TOKEN)

    if GITHUB_REPOS:
        for repo_name in GITHUB_REPOS:
            try:
                repos[repo_name] = gh.get_repo(repo_name)
                logger.info(f"GitHub initialized for repo: {repo_name}")
            except Exception as e:
                logger.error(f"Failed to load GitHub repo {repo_name}: {e}")
        if repos:
            logger.info(f"GitHub ready with {len(repos)} repo(s): {', '.join(repos.keys())}")
    else:
        logger.warning("No GitHub repos configured. Some GitHub tools may not work.")


def _get_repo(repo_name: Optional[str] = None):
    """Get PyGithub repo object by name, or return default repo."""
    if repo_name and repo_name in repos:
        return repos[repo_name]
    if repo_name:
        # Try to fetch it dynamically (in case not pre-configured)
        try:
            return gh.get_repo(repo_name)
        except Exception:
            return None
    # Return default repo
    if GITHUB_DEFAULT_REPO and GITHUB_DEFAULT_REPO in repos:
        return repos[GITHUB_DEFAULT_REPO]
    # Return first available
    return next(iter(repos.values()), None) if repos else None


def _build_repo_filter(repo_name: Optional[str] = None) -> str:
    """Build repo filter for GitHub search queries.

    Args:
        repo_name: Specific repo to search, or None to search all configured repos

    Returns:
        Search query fragment like "repo:owner/repo" or "repo:a OR repo:b"
    """
    if repo_name:
        return f"repo:{repo_name}"
    if len(GITHUB_REPOS) == 1:
        return f"repo:{GITHUB_REPOS[0]}"
    # Multiple repos: use OR syntax
    return " ".join(f"repo:{r}" for r in GITHUB_REPOS)


def github_search_issues_impl(
    query: str,
    state: str = "open",
    labels: Optional[list[str]] = None,
    repo: Optional[str] = None,
) -> str:
    """Implementation of GitHub issues search.

    Args:
        query: Search query (e.g., "authentication", "performance bug")
        state: Filter by state - "open", "closed", or "all" (default: "open")
        labels: Optional list of labels to filter by (e.g., ["bug", "high-priority"])
        repo: Optional specific repo to search (default: search all configured repos)

    Returns:
        JSON string with search results
    """
    if not gh or not repos:
        return ToolResponse.error(
            tool_name="github_search_issues",
            error="GitHub not configured. Set github_token and github repos in config.yaml."
        ).to_json()

    with timing() as timer:
        try:
            # Build search query
            search_parts = [query] if query else []
            search_parts.append(_build_repo_filter(repo))

            if state != "all":
                search_parts.append(f"state:{state}")

            if labels:
                for label in labels:
                    search_parts.append(f"label:{label}")

            search_query = " ".join(search_parts)
            logger.debug(f"GitHub search query: {search_query}")

            # Search issues (includes PRs)
            issues = gh.search_issues(search_query)

            # Determine truncation
            total_count = issues.totalCount
            limit = 20
            truncated = total_count > limit

            results = []
            # Only attempt to fetch results if there are any (avoids PyGithub slice bug)
            if total_count > 0:
                for issue in issues[:limit]:  # Limit to 20 results
                    results.append({
                        "number": issue.number,
                        "title": issue.title,
                        "state": issue.state,
                        "is_pull_request": issue.pull_request is not None,
                        "author": issue.user.login if issue.user else "unknown",
                        "labels": [label.name for label in issue.labels],
                        "created_at": issue.created_at.isoformat(),
                        "updated_at": issue.updated_at.isoformat(),
                        "html_url": issue.html_url,
                        "comments_count": issue.comments,
                    })

            duration_ms = timer.elapsed_ms()
            logger.debug(f"GitHub search: {len(results)} results in {duration_ms}ms")

            return ToolResponse.success(
                tool_name="github_search_issues",
                data={
                    "query": query,
                    "state": state,
                    "returned_count": len(results),
                    "issues": results,
                },
                message=f"Found {len(results)} issues/PRs" + (f" (showing {len(results)} of {total_count})" if truncated else ""),
                duration_ms=duration_ms,
                truncated=truncated,
                total_count=total_count,
                result_type="github_search_result"
            ).to_json()

        except GithubException as e:
            duration_ms = timer.elapsed_ms()
            logger.error(f"GitHub API error: {e}")
            logger.debug(traceback.format_exc())
            error_msg = e.data.get('message', str(e)) if hasattr(e, 'data') and e.data else str(e)
            return ToolResponse.error(
                tool_name="github_search_issues",
                error=f"GitHub API error: {error_msg}",
                duration_ms=duration_ms
            ).to_json()
        except Exception as e:
            duration_ms = timer.elapsed_ms()
            logger.error(f"GitHub search error: {e}")
            logger.debug(traceback.format_exc())
            return ToolResponse.error(
                tool_name="github_search_issues",
                error=str(e),
                duration_ms=duration_ms
            ).to_json()


@function_tool
def github_search_issues(
    query: str,
    state: str = "open",
    labels: Optional[list[str]] = None,
    repo: Optional[str] = None,
) -> str:
    """Search GitHub issues and pull requests.

    Use this when users ask about issues, PRs, bugs, or features in GitHub.

    Args:
        query: Search query (e.g., "authentication", "performance bug")
        state: Filter by state - "open", "closed", or "all" (default: "open")
        labels: Optional list of labels to filter by (e.g., ["bug", "high-priority"])
        repo: Optional repo to search in format "owner/repo" (default: search all configured repos)

    Returns:
        JSON string with search results including number, title, state, author,
        labels, created_at, updated_at, html_url, and whether it's a PR.
    """
    return github_search_issues_impl(query, state, labels, repo)


def github_get_pr_impl(number: int, repo: Optional[str] = None) -> str:
    """Implementation of GitHub PR lookup.

    Args:
        number: PR number (e.g., 123 for PR #123)
        repo: Optional repo in format "owner/repo" (default: use default repo)

    Returns:
        JSON string with detailed PR information
    """
    repo_obj = _get_repo(repo)
    if not repo_obj:
        return json.dumps({
            "type": "error",
            "error": "GitHub repository not configured or not found. Set github repos in config.yaml."
        })

    try:
        pr = repo_obj.get_pull(number)

        # Get reviewers (requested reviewers)
        review_requests = pr.get_review_requests()
        requested_reviewers = []
        if review_requests and len(review_requests) > 0 and review_requests[0]:
            requested_reviewers = [user.login for user in review_requests[0]]

        # Get review comments
        reviews = []
        for review in pr.get_reviews():
            reviews.append({
                "author": review.user.login if review.user else "unknown",
                "state": review.state,
                "submitted_at": review.submitted_at.isoformat() if review.submitted_at else None,
            })

        # Get participants (commenters)
        participants = set()
        for comment in pr.get_issue_comments():
            if comment.user:
                participants.add(comment.user.login)

        result = {
            "type": "github_pr_detail",
            "number": pr.number,
            "title": pr.title,
            "body": pr.body or "",
            "state": pr.state,
            "is_merged": pr.merged,
            "merged_at": pr.merged_at.isoformat() if pr.merged_at else None,
            "author": pr.user.login if pr.user else "unknown",
            "created_at": pr.created_at.isoformat(),
            "updated_at": pr.updated_at.isoformat(),
            "requested_reviewers": requested_reviewers,
            "reviews": reviews,
            "participants": list(participants),
            "files_changed": pr.changed_files,
            "additions": pr.additions,
            "deletions": pr.deletions,
            "commits_count": pr.commits,
            "comments_count": pr.comments,
            "html_url": pr.html_url,
            "head_branch": pr.head.ref,
            "base_branch": pr.base.ref,
        }

        return json.dumps(result)

    except GithubException as e:
        logger.error(f"GitHub API error: {e}")
        logger.debug(traceback.format_exc())
        error_msg = e.data.get('message', str(e)) if hasattr(e, 'data') and e.data else str(e)
        return json.dumps({
            "type": "error",
            "error": f"GitHub API error: {error_msg}"
        })
    except Exception as e:
        logger.error(f"Error getting PR #{number}: {e}")
        logger.debug(traceback.format_exc())
        return json.dumps({"type": "error", "error": str(e)})

@function_tool
def github_get_pr(number: int, repo: Optional[str] = None) -> str:
    """Get detailed information about a specific pull request.

    Use this when users ask about a specific PR by number, or when enriching
    context from Slack discussions that mention PR numbers.

    Args:
        number: PR number (e.g., 123 for PR #123)
        repo: Optional repo in format "owner/repo" (default: use default configured repo)

    Returns:
        JSON string with detailed PR information including title, body, state,
        author, reviewers, review comments, files changed, and more.
    """
    return github_get_pr_impl(number, repo)

def github_search_code_impl(query: str, path: Optional[str] = None, repo: Optional[str] = None) -> str:
    """Implementation of GitHub code search.

    Args:
        query: Code search query (e.g., "def authenticate", "TODO", "API_KEY")
        path: Optional path to limit search (e.g., "src/", "tests/")
        repo: Optional specific repo to search (default: search all configured repos)

    Returns:
        JSON string with code search results
    """
    if not gh or not repos:
        return ToolResponse.error(
            tool_name="github_search_code",
            error="GitHub not configured. Set github_token and github repos in config.yaml."
        ).to_json()

    with timing() as timer:
        try:
            # Build search query
            search_parts = [query, _build_repo_filter(repo)]

            if path:
                search_parts.append(f"path:{path}")

            search_query = " ".join(search_parts)
            logger.debug(f"GitHub code search query: {search_query}")

            # Search code
            code_results = gh.search_code(search_query)

            # Determine truncation
            total_count = code_results.totalCount
            limit = 15
            truncated = total_count > limit

            results = []
            # Only attempt to fetch results if there are any (avoids PyGithub slice bug)
            if total_count > 0:
                for code in code_results[:limit]:  # Limit to 15 results
                    results.append({
                        "file_path": code.path,
                        "html_url": code.html_url,
                        "repository": code.repository.full_name,
                    })

            duration_ms = timer.elapsed_ms()
            logger.debug(f"GitHub code search: {len(results)} results in {duration_ms}ms")

            return ToolResponse.success(
                tool_name="github_search_code",
                data={
                    "query": query,
                    "path_filter": path,
                    "returned_count": len(results),
                    "results": results,
                },
                message=f"Found {len(results)} code results" + (f" (showing {len(results)} of {total_count})" if truncated else ""),
                duration_ms=duration_ms,
                truncated=truncated,
                total_count=total_count,
                result_type="github_code_search_result"
            ).to_json()

        except GithubException as e:
            duration_ms = timer.elapsed_ms()
            logger.error(f"GitHub API error in code search: {e}")
            logger.debug(traceback.format_exc())
            error_msg = e.data.get('message', str(e)) if hasattr(e, 'data') and e.data else str(e)
            return ToolResponse.error(
                tool_name="github_search_code",
                error=f"GitHub API error: {error_msg}",
                duration_ms=duration_ms
            ).to_json()
        except Exception as e:
            duration_ms = timer.elapsed_ms()
            logger.error(f"GitHub code search error: {e}")
            logger.debug(traceback.format_exc())
            return ToolResponse.error(
                tool_name="github_search_code",
                error=str(e),
                duration_ms=duration_ms
            ).to_json()


@function_tool
def github_search_code(query: str, path: Optional[str] = None, repo: Optional[str] = None) -> str:
    """Search code in GitHub repositories.

    Use this when users ask about code implementation, where a function is used,
    or want to find specific code patterns.

    Args:
        query: Code search query (e.g., "def authenticate", "TODO", "API_KEY")
        path: Optional path to limit search (e.g., "src/", "tests/")
        repo: Optional repo to search in format "owner/repo" (default: search all configured repos)

    Returns:
        JSON string with code search results including file paths and URLs.
    """
    return github_search_code_impl(query, path, repo)


def github_list_commits_impl(since_days: int = 7, author: Optional[str] = None, repo: Optional[str] = None) -> str:
    """Implementation of GitHub commits listing.

    Args:
        since_days: Number of days to look back (default: 7)
        author: Optional GitHub username to filter commits by author
        repo: Optional repo in format "owner/repo" (default: use default repo)

    Returns:
        JSON string with list of commits
    """
    repo_obj = _get_repo(repo)
    if not repo_obj:
        return json.dumps({
            "type": "error",
            "error": "GitHub repository not configured or not found."
        })

    try:
        since = datetime.now() - timedelta(days=since_days)

        # Get commits
        if author:
            commits = repo_obj.get_commits(author=author, since=since)
        else:
            commits = repo_obj.get_commits(since=since)

        results = []
        try:
            # Use try-except to handle potential PyGithub slice issues
            for commit in commits[:30]:  # Limit to 30 commits
                results.append({
                    "sha": commit.sha[:8],  # Short SHA
                    "message": commit.commit.message.split('\n')[0],  # First line only
                    "author": commit.commit.author.name if commit.commit.author else "unknown",
                    "author_login": commit.author.login if commit.author else None,
                    "date": commit.commit.author.date.isoformat() if commit.commit.author else None,
                    "html_url": commit.html_url,
                })
        except IndexError:
            # Handle empty results gracefully
            logger.debug("No commits found or slice operation failed")

        return json.dumps({
            "type": "github_commits_result",
            "since_days": since_days,
            "author": author,
            "count": len(results),
            "commits": results,
        })

    except GithubException as e:
        logger.error(f"GitHub API error: {e}")
        logger.debug(traceback.format_exc())
        error_msg = e.data.get('message', str(e)) if hasattr(e, 'data') and e.data else str(e)
        return json.dumps({
            "type": "error",
            "error": f"GitHub API error: {error_msg}"
        })
    except Exception as e:
        logger.error(f"Error listing commits: {e}")
        logger.debug(traceback.format_exc())
        return json.dumps({"type": "error", "error": str(e)})


@function_tool
def github_list_commits(since_days: int = 7, author: Optional[str] = None, repo: Optional[str] = None) -> str:
    """List recent commits in a repository.

    Use this when users ask about recent changes, what was committed, or
    a specific person's commit activity.

    Args:
        since_days: Number of days to look back (default: 7)
        author: Optional GitHub username to filter commits by author
        repo: Optional repo in format "owner/repo" (default: use default configured repo)

    Returns:
        JSON string with list of commits including SHA, message, author, date, URL.
    """
    return github_list_commits_impl(since_days, author, repo)


def github_get_user_activity_impl(username: str, since_days: int = 7, repo: Optional[str] = None) -> str:
    """Implementation of GitHub user activity lookup.

    Args:
        username: GitHub username
        since_days: Number of days to look back (default: 7)
        repo: Optional specific repo to search (default: search all configured repos)

    Returns:
        JSON string with user's recent PRs and issues
    """
    if not gh or not repos:
        return json.dumps({
            "type": "error",
            "error": "GitHub not configured."
        })

    try:
        since = datetime.now() - timedelta(days=since_days)
        repo_filter = _build_repo_filter(repo)

        prs_created_list = []
        prs_created_count = 0

        # PRs created by user
        try:
            prs_created_query = f"{repo_filter} author:{username} is:pr created:>={since.date().isoformat()}"
            logger.debug(f"Searching PRs with query: {prs_created_query}")
            prs_created = gh.search_issues(prs_created_query)
            logger.debug(f"Search returned type: {type(prs_created)}")

            try:
                prs_created_count = prs_created.totalCount
                logger.debug(f"Found {prs_created_count} PRs")
            except Exception as count_error:
                logger.error(f"Error getting totalCount: {count_error}")
                logger.debug(traceback.format_exc())
                prs_created_count = 0

            # Only attempt to fetch results if there are any
            prs_list = []
            if prs_created_count > 0:
                try:
                    # Convert to list to avoid pagination issues
                    prs_list = list(prs_created[:10])
                    logger.debug(f"Successfully retrieved {len(prs_list)} PR items")
                except Exception as slice_error:
                    logger.error(f"Error slicing/converting results: {slice_error}")
                    logger.debug(traceback.format_exc())
                    prs_list = []
            else:
                logger.debug("Skipping PR fetch - totalCount is 0")

            for idx, pr in enumerate(prs_list):
                try:
                    logger.debug(f"Processing PR {idx}...")
                    prs_created_list.append({
                        "number": pr.number,
                        "title": pr.title,
                        "state": pr.state,
                        "created_at": pr.created_at.isoformat(),
                        "html_url": pr.html_url,
                    })
                except Exception as item_error:
                    logger.error(f"Error processing PR item {idx}: {item_error}")
                    logger.debug(traceback.format_exc())
        except Exception as e:
            logger.error(f"Error fetching PRs for user {username}: {e}")
            logger.debug(traceback.format_exc())

        issues_list = []
        issues_count = 0

        # Issues created or commented on
        try:
            issues_query = f"{repo_filter} involves:{username} is:issue created:>={since.date().isoformat()}"
            logger.debug(f"Searching issues with query: {issues_query}")
            issues = gh.search_issues(issues_query)
            logger.debug(f"Search returned type: {type(issues)}")

            try:
                issues_count = issues.totalCount
                logger.debug(f"Found {issues_count} issues")
            except Exception as count_error:
                logger.error(f"Error getting totalCount: {count_error}")
                logger.debug(traceback.format_exc())
                issues_count = 0

            # Only attempt to fetch results if there are any
            issues_list_items = []
            if issues_count > 0:
                try:
                    # Convert to list to avoid pagination issues
                    issues_list_items = list(issues[:10])
                    logger.debug(f"Successfully retrieved {len(issues_list_items)} issue items")
                except Exception as slice_error:
                    logger.error(f"Error slicing/converting results: {slice_error}")
                    logger.debug(traceback.format_exc())
                    issues_list_items = []
            else:
                logger.debug("Skipping issues fetch - totalCount is 0")

            for idx, issue in enumerate(issues_list_items):
                try:
                    logger.debug(f"Processing issue {idx}...")
                    issues_list.append({
                        "number": issue.number,
                        "title": issue.title,
                        "state": issue.state,
                        "created_at": issue.created_at.isoformat(),
                        "html_url": issue.html_url,
                    })
                except Exception as item_error:
                    logger.error(f"Error processing issue item {idx}: {item_error}")
                    logger.debug(traceback.format_exc())
        except Exception as e:
            logger.error(f"Error fetching issues for user {username}: {e}")
            logger.debug(traceback.format_exc())

        result = {
            "type": "github_user_activity",
            "username": username,
            "since_days": since_days,
            "prs_created": prs_created_list,
            "prs_created_count": prs_created_count,
            "issues_involved": issues_list,
            "issues_involved_count": issues_count,
        }

        return json.dumps(result)

    except GithubException as e:
        logger.error(f"GitHub API error: {e}")
        logger.debug(traceback.format_exc())
        error_msg = e.data.get('message', str(e)) if hasattr(e, 'data') and e.data else str(e)
        return json.dumps({
            "type": "error",
            "error": f"GitHub API error: {error_msg}"
        })
    except Exception as e:
        logger.error(f"Error getting user activity: {e}")
        logger.debug(traceback.format_exc())
        return json.dumps({"type": "error", "error": str(e)})


@function_tool
def github_get_user_activity(username: str, since_days: int = 7, repo: Optional[str] = None) -> str:
    """Get a user's recent GitHub activity including PRs and issues.

    Use this when users ask "What has Alice been working on?" or want to see
    a team member's recent GitHub contributions.

    Args:
        username: GitHub username
        since_days: Number of days to look back (default: 7)
        repo: Optional repo to search in format "owner/repo" (default: search all configured repos)

    Returns:
        JSON string with user's recent PRs created and issues worked on.
    """
    return github_get_user_activity_impl(username, since_days, repo)
