"""Tool status messages for real-time user feedback.

This module provides user-friendly status messages that are displayed
while tools are executing, improving the UX by showing what's happening.

Usage:
    ```python
    from tools.status import get_tool_status

    # Before calling tool
    status_msg = get_tool_status("memory_search")
    print(f"[dim]{status_msg}[/dim]")  # Using rich

    # Call tool
    result = search_long_term_memory(query="hackathon")
    ```
"""

from typing import Dict

# Tool function name -> User-friendly status message
# These are shown in the UI while the tool is executing
TOOL_STATUS_MESSAGES: Dict[str, str] = {
    # Memory tools
    "search_long_term_memory": "🔍 Searching long-term memory...",

    # GitHub tools
    "github_search_issues": "🔎 Searching GitHub issues...",
    "github_get_pr": "📄 Fetching pull request details...",
    "github_search_code": "💻 Searching code in repository...",
    "github_list_commits": "📋 Listing recent commits...",
    "github_get_user_activity": "👤 Fetching user activity...",

    # JIRA tools
    "jira_get_my_issues": "🎫 Fetching your JIRA issues...",
    "jira_get_issue": "🔍 Retrieving JIRA issue details...",
    "jira_get_issue_activity": "💬 Fetching issue activity and comments...",
    "jira_search_issues": "🔎 Searching JIRA issues...",

    # Slack tools
    "slack_search": "💬 Searching Slack messages...",
    "slack_user_status": "👤 Checking user status...",
    "slack_post_message": "📤 Sending Slack message...",
    "slack_find_user": "🔍 Finding Slack user...",

    # Filesystem tools
    "filesystem_write": "✍️  Writing file...",
    "filesystem_read": "📖 Reading file...",
    "filesystem_list": "📂 Listing directory...",
    "filesystem_append": "➕ Appending to file...",
    "filesystem_info": "ℹ️  Getting file info...",

    # Search tools
    "code_search": "🔍 Searching code...",
    "file_find": "🔎 Finding files...",

    # Git tools
    "code_lineage": "📜 Retrieving code lineage...",
}


def get_tool_status(tool_name: str) -> str:
    """Get user-friendly status message for a tool.

    Args:
        tool_name: Name of the tool function (e.g., "search_long_term_memory")

    Returns:
        User-friendly status message with emoji. Defaults to generic message
        if tool is not in the mapping.

    Examples:
        >>> get_tool_status("search_long_term_memory")
        '🔍 Searching long-term memory...'

        >>> get_tool_status("unknown_tool")
        '⚙️  Running unknown_tool...'
    """
    return TOOL_STATUS_MESSAGES.get(
        tool_name,
        f"⚙️  Running {tool_name.replace('_', ' ')}..."
    )


def list_all_tools() -> list[str]:
    """Get list of all registered tool names.

    Returns:
        List of tool function names
    """
    return list(TOOL_STATUS_MESSAGES.keys())


def get_tools_by_category() -> Dict[str, list[str]]:
    """Get tools organized by category.

    Returns:
        Dictionary mapping category name to list of tool names
    """
    categories = {
        "Memory": [
            "search_long_term_memory",
        ],
        "GitHub": [
            "github_search_issues",
            "github_get_pr",
            "github_search_code",
            "github_list_commits",
            "github_get_user_activity",
        ],
        "JIRA": [
            "jira_get_my_issues",
            "jira_get_issue",
            "jira_get_issue_activity",
            "jira_search_issues",
        ],
        "Slack": [
            "slack_search",
            "slack_user_status",
            "slack_post_message",
            "slack_find_user",
        ],
        "Filesystem": [
            "filesystem_write",
            "filesystem_read",
            "filesystem_list",
            "filesystem_append",
            "filesystem_info",
        ],
        "Search": [
            "code_search",
            "file_find",
        ],
        "Git": [
            "code_lineage",
        ],
    }
    return categories
