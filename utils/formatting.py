"""Rich formatting helpers for terminal output."""

from datetime import datetime
from typing import Any


def format_timestamp(ts: float | str) -> str:
    """Format Unix timestamp to readable string.

    Args:
        ts: Unix timestamp (float or string)

    Returns:
        Formatted timestamp string (e.g., "2 hours ago" or "Oct 17, 2:30pm")
    """
    if isinstance(ts, str):
        ts = float(ts)

    dt = datetime.fromtimestamp(ts)
    now = datetime.now()
    diff = now - dt

    if diff.total_seconds() < 3600:
        minutes = int(diff.total_seconds() / 60)
        return f"{minutes} minute{'s' if minutes != 1 else ''} ago"
    elif diff.total_seconds() < 86400:
        hours = int(diff.total_seconds() / 3600)
        return f"{hours} hour{'s' if hours != 1 else ''} ago"
    elif diff.total_seconds() < 604800:
        days = int(diff.total_seconds() / 86400)
        return f"{days} day{'s' if days != 1 else ''} ago"
    else:
        return dt.strftime("%b %d, %I:%M%p").replace(" 0", " ")


def format_user(user_info: dict[str, Any]) -> str:
    """Format user information for display.

    Args:
        user_info: User info dict from Slack API

    Returns:
        Formatted username (e.g., "@john" or "John Doe")
    """
    if "real_name" in user_info:
        return user_info["real_name"]
    elif "name" in user_info:
        return f"@{user_info['name']}"
    else:
        return "@unknown"


def truncate_text(text: str, max_length: int = 150) -> str:
    """Truncate text to max length with ellipsis.

    Args:
        text: Text to truncate
        max_length: Maximum length (default: 150)

    Returns:
        Truncated text with "..." if needed
    """
    if len(text) <= max_length:
        return text
    return text[:max_length].rstrip() + "..."


def clean_slack_formatting(text: str) -> str:
    """Convert Slack formatting to clean text.

    Args:
        text: Slack message text with formatting codes

    Returns:
        Cleaned text
    """
    import re

    text = re.sub(r':[\w+-]+:', '', text)

    text = re.sub(r'<(https?://[^|>]+)\|([^>]+)>', r'\2 (\1)', text)
    text = re.sub(r'<(https?://[^>]+)>', r'\1', text)

    text = re.sub(r'<@([A-Z0-9]+)>', r'@user', text)
    text = re.sub(r'<#([A-Z0-9]+)\|([^>]+)>', r'#\2', text)

    text = text.strip()

    return text


def format_channel_name(channel: str) -> str:
    """Format channel name with # prefix if needed.

    Args:
        channel: Channel name or ID

    Returns:
        Formatted channel name (e.g., "#engineering")
    """
    if channel.startswith("#"):
        return channel
    elif channel.startswith("C"):
        return channel
    else:
        return f"#{channel}"


def convert_to_slack_deep_link(url: str) -> str:
    """Convert HTTPS Slack URL to slack:// deep link.

    Args:
        url: HTTPS Slack URL (e.g., https://workspace.slack.com/archives/...)

    Returns:
        Slack deep link URL (e.g., slack://open?url=...)
    """
    from urllib.parse import quote

    if not url.startswith("https://") or "slack.com" not in url:
        return url

    return f"slack://open?url={quote(url, safe='')}"
