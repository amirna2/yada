"""Slack integration tools using OpenAI Agents SDK."""

import json
import logging
import ssl
import time
from datetime import datetime, timedelta
from typing import Any, Callable

import certifi
from agents import function_tool
from slack_sdk import WebClient
from slack_sdk.errors import SlackApiError

from tools.base import ToolResponse
from utils.config import get_settings
from utils.formatting import (
    clean_slack_formatting,
    format_channel_name,
    format_timestamp,
)
from utils.performance import timing
from utils.slack_user_cache import get_user_mapping, find_slack_user as find_user_in_cache

logger = logging.getLogger(__name__)


def extract_thread_ts_from_permalink(permalink: str) -> str | None:
    """Extract thread timestamp from a Slack permalink.

    Args:
        permalink: Slack message permalink (e.g., https://domain.slack.com/archives/CHANNEL/p1761349209994419)

    Returns:
        Thread timestamp string (e.g., "1761349209.994419") or None if invalid permalink

    Examples:
        >>> extract_thread_ts_from_permalink("https://domain.slack.com/archives/CV2V9JPLG/p1761349209994419")
        "1761349209.994419"
        >>> extract_thread_ts_from_permalink("https://domain.slack.com/archives/CV2V9JPLG/p1761349209994419?thread_ts=1761349209.994419")
        "1761349209.994419"
    """
    try:
        # Extract the message ID from the permalink
        # Format: https://domain.slack.com/archives/CHANNEL_ID/pXXXXXXXXXXXXXXXXX
        if "/p" not in permalink:
            return None

        # Get the part after /p
        parts = permalink.split("/p")
        if len(parts) < 2:
            return None

        # The message ID is after /p and before any query params
        msg_id = parts[1].split("?")[0]

        # Convert pXXXXXXXXXXXXXXXXX to XXXXXXXXXX.XXXXXX
        if len(msg_id) < 7:
            return None

        # Insert a dot before the last 6 digits
        thread_ts = f"{msg_id[:-6]}.{msg_id[-6:]}"
        return thread_ts

    except Exception as e:
        logger.warning(f"Failed to extract thread_ts from permalink '{permalink}': {e}")
        return None


COMMON_SLACK_CHANNELS = [
    "general",
    "random",
]

settings = get_settings()
ssl_context = ssl.create_default_context(cafile=certifi.where())
client = WebClient(token=settings.slack_user_token, ssl=ssl_context)

# User cache will be lazy-loaded on first use
USER_CACHE = None


def _ensure_user_cache():
    """Lazy-load user cache on first use."""
    global USER_CACHE
    if USER_CACHE is None:
        logger.info("Loading Slack user cache...")
        USER_CACHE = get_user_mapping(client)
        logger.info(f"User cache ready: {len(USER_CACHE)} users loaded")


def _retry_with_backoff(func: Callable, max_retries: int = 3) -> Any:
    """Retry a function with exponential backoff.

    Args:
        func: Function to retry
        max_retries: Maximum number of retry attempts (default: 3)

    Returns:
        Result from successful function call

    Raises:
        Last exception if all retries fail
    """
    last_exception = None
    for attempt in range(max_retries):
        try:
            return func()
        except (SlackApiError, Exception) as e:
            last_exception = e
            if attempt < max_retries - 1:
                wait_time = 2 ** attempt
                time.sleep(wait_time)

    raise last_exception

def slack_search_impl(query: str = "", channels: list[str] | None = None, from_user: str = None, days: int = 7) -> str:
    """Implementation of Slack message search.

    Args:
        query: Search keywords with optional query modifiers to narrow down results.
            Supported modifiers include:
            "exact phrase"       → Match exact phrase (e.g., "marketing report")
            -keyword             → Exclude messages containing a word (e.g., marketing -report)
            in:#channel          → Restrict search to specific channel(s) (e.g., in:#team-marketing)
            from:@username       → Restrict to messages from a specific user (e.g., from:@Sara)
            has::emoji:          → Match messages reacted to with a specific emoji (e.g., has::eyes:)
            is:saved             → Match messages you've saved
            has:pin              → Match pinned messages
            before:YYYY-MM-DD    → Match messages before a date
            after:YYYY-MM-DD     → Match messages after a date
            on:YYYY-MM-DD        → Match messages on a specific date
            during:month/year    → Match messages during a month or year (e.g., during:august)
            is:thread            → Match messages within threads
            with:@username       → Match threads/DMs with a specific user
            creator:@username    → Match canvases created by a specific user
            -in:#channel         → Exclude messages from a channel
            -from:@username      → Exclude messages from a user

        channels: List of channel names to search (e.g., ["general", "random"]). If None, searches all accessible channels.
        from_user: Filter messages by username (without @ symbol)
        days: Number of days back to search (default: 7, max: 1460)

    Returns:
        JSON with search_query, result_count, messages array (including reply_count for threaded messages), channel_filter, days_searched, and optional error
    """
    with timing() as timer:
        try:
            search_query = query if query else ""
            channel_filter = None

            # Check if query already has from: filter
            if from_user and "from:" not in search_query.lower():
                user_formatted = from_user.replace("@", "")
                search_query = f"from:{user_formatted} {search_query}".strip()

            if channels:
                formatted_channels = [ch.replace("#", "") for ch in channels]
                channel_filter = ",".join(formatted_channels)

                # Only add channel filters if they're not already in the query
                channels_to_add = []
                for ch in formatted_channels:
                    if f"in:#{ch}" not in search_query.lower() and f"in:{ch}" not in search_query.lower():
                        channels_to_add.append(ch)

                if channels_to_add:
                    channel_parts = " ".join([f"in:#{ch}" for ch in channels_to_add])
                    search_query = f"{search_query} {channel_parts}".strip()

            # Only add date filter if query doesn't already have one
            # Check for: after:, before:, on:, during:
            has_date_filter = any(
                pattern in search_query.lower()
                for pattern in ["after:", "before:", "on:", "during:"]
            )

            if not has_date_filter:
                # Slack's after:YYYY-MM-DD is exclusive (after end of day), so add 1 day to be inclusive
                since_date = datetime.now() - timedelta(days=min(days, 1460) + 1)
                search_query = f"{search_query} after:{since_date.strftime('%Y-%m-%d')}".strip()

            # Log the exact query being sent
            logger.debug(f"Slack search - Raw query: '{query}', Channels: {channels}, From user: {from_user}, Days: {days}")
            logger.debug(f"Slack search - Final query: '{search_query}', Date filter: after:{since_date.strftime('%Y-%m-%d')}")

            result = _retry_with_backoff(
                lambda: client.search_messages(
                    query=search_query, count=settings.max_search_results, sort="timestamp", sort_dir="desc"
                )
            )

            messages = result.get("messages", {}).get("matches", [])

            # Determine truncation
            total_count = len(messages)
            limit = 10
            truncated = total_count > limit

            # Log result count
            logger.debug(f"Slack API returned {total_count} results")

            formatted_messages = []
            for msg in messages[:limit]:
                username = msg.get("username", "unknown")
                text = clean_slack_formatting(msg.get("text", ""))
                ts = msg.get("ts", "0")
                timestamp = format_timestamp(ts)
                channel_info = msg.get("channel", {})
                channel_name = channel_info.get("name", "unknown")
                permalink = msg.get("permalink", "")
                reply_count = msg.get("reply_count", 0)
                reply_users_count = msg.get("reply_users_count", 0)

                msg_data = {
                    "user": username,
                    "time": timestamp,
                    "text": text,
                    "channel": f"#{channel_name}",
                    "permalink": permalink,
                    "thread_ts": ts  # Include thread_ts so agent can reply to threads
                }

                if reply_count > 0:
                    msg_data["reply_count"] = reply_count
                    msg_data["reply_users_count"] = reply_users_count

                formatted_messages.append(msg_data)

            duration_ms = timer.elapsed_ms()
            logger.debug(f"Slack search: {len(formatted_messages)} results in {duration_ms}ms")

            return ToolResponse.success(
                tool_name="slack_search",
                data={
                    "search_query": query,
                    "result_count": len(formatted_messages),
                    "messages": formatted_messages,
                    "channel_filter": channel_filter,
                    "days_searched": days,
                },
                message=f"Found {len(formatted_messages)} messages" + (f" (showing {len(formatted_messages)} of {total_count})" if truncated else ""),
                duration_ms=duration_ms,
                truncated=truncated,
                total_count=total_count,
                result_type="slack_search_result"
            ).to_json()

        except Exception as e:
            duration_ms = timer.elapsed_ms()
            error_msg = str(e)
            if isinstance(e, SlackApiError):
                error_msg = e.response.get("error", "unknown error")

            return ToolResponse.error(
                tool_name="slack_search",
                error=f"Slack API error: {error_msg}",
                data={
                    "search_query": query,
                    "result_count": 0,
                    "messages": [],
                    "channel_filter": channel_filter,
                    "days_searched": days,
                },
                duration_ms=duration_ms
            ).to_json()

@function_tool
def slack_search(query: str = "", channels: list[str] | None = None, from_user: str = None, days: int = 7) -> str:
    """Performs a Slack message search using supported query modifiers and logical operators.
        IMPORTANT: Slack query does NOT support logical operators such as AND, OR, NOT.
        Instead, combine terms with spaces (implying AND) or use multiple calls for OR/NOT logic and aggregate results.
    Args:
        query: Search keywords with optional query modifiers to narrow down results.
            Supported modifiers include:
            "exact phrase"       → Match exact phrase (e.g., "marketing report")
            -keyword             → Exclude messages containing a word (e.g., marketing -report)
            in:#channel          → Restrict search to specific channel(s) (e.g., in:#team-marketing)
            from:@username       → Restrict to messages from a specific user (e.g., from:@Sara)
            has::emoji:          → Match messages reacted to with a specific emoji (e.g., has::eyes:)
            is:saved             → Match messages you've saved
            has:pin              → Match pinned messages
            before:YYYY-MM-DD    → Match messages before a date
            after:YYYY-MM-DD     → Match messages after a date
            on:YYYY-MM-DD        → Match messages on a specific date
            during:month/year    → Match messages during a month or year (e.g., during:august)
            is:thread            → Match messages within threads
            with:@username       → Match threads/DMs with a specific user
            creator:@username    → Match canvases created by a specific user
            -in:#channel         → Exclude messages from a channel
            -from:@username      → Exclude messages from a user

        channels: List of channel names to search (e.g., ["general", "random"]). If None, searches all accessible channels.
        from_user: Filter messages by username (without @ symbol)
        days: Number of days back to search (default: 7, max: 1460)

    Returns:
        JSON with search_query, result_count, messages array (including reply_count for threaded messages), channel_filter, days_searched, and optional error
    """
    return slack_search_impl(query, channels, from_user, days)

def slack_user_status_impl(user_id: str) -> str:
    """Implementation of Slack user status lookup.

    Args:
        user_id: Slack user ID or username (e.g., "U12345" or "john")

    Returns:
        JSON string with user status and presence information
    """
    try:
        if not user_id.startswith("U"):
            users_response = _retry_with_backoff(lambda: client.users_list())
            for user in users_response.get("members", []):
                if user.get("name") == user_id or user.get("real_name") == user_id:
                    user_id = user.get("id")
                    break

        user_info = _retry_with_backoff(lambda: client.users_info(user=user_id))
        user = user_info.get("user", {})
        username = user.get("name", "unknown")
        real_name = user.get("real_name", username)

        presence_response = _retry_with_backoff(lambda: client.users_getPresence(user=user_id))
        presence = presence_response.get("presence", "unknown")

        profile = user.get("profile", {})
        status_text = profile.get("status_text", "")
        status_emoji = profile.get("status_emoji", "")

        return json.dumps({
            "user_id": user_id,
            "username": username,
            "real_name": real_name,
            "presence": presence,
            "status_text": status_text,
            "status_emoji": status_emoji,
            "type": "slack_user_status"
        })

    except Exception as e:
        error_msg = str(e)
        if isinstance(e, SlackApiError):
            error_msg = e.response.get("error", "unknown error")

        return json.dumps({
            "user_id": user_id,
            "username": "unknown",
            "real_name": "unknown",
            "presence": "unknown",
            "status_text": "",
            "status_emoji": "",
            "type": "slack_user_status",
            "error": f"Error: {error_msg}"
        })

@function_tool
def slack_user_status(user_id: str) -> str:
    """Get a user's Slack status and presence. Returns JSON with presence and status.

    Args:
        user_id: Slack user ID or username (e.g., "U12345" or "john")

    Returns:
        JSON string with structure:
        {
            "user_id": str,
            "username": str,
            "real_name": str,
            "presence": str,  # "active" or "away"
            "status_text": str,
            "status_emoji": str,
            "error": str or null
        }

    Examples:
        get_user_status("john")
        get_user_status("U12345")
    """
    return slack_user_status_impl(user_id)

def slack_post_message_impl(channel: str, message: str, thread_ts: str = None) -> str:
    """Implementation of Slack message posting.

    Args:
        channel: Channel name (e.g., "engineering" or "#engineering") or username for DM (e.g., "@john" or "john")
        message: The message content to post
        thread_ts: Optional thread timestamp to reply to a specific thread

    Returns:
        JSON string with structure:
        {
            "channel": str,
            "message": str,
            "success": bool,
            "permalink": str,
            "timestamp": str,
            "thread_ts": str or null,
            "error": str or null
        }

    Examples:
        post_message(channel="engineering", message="Daily standup completed")
        post_message(channel="@john", message="Can you review the PR?")
        post_message(channel="eng-ai", message="Update posted", thread_ts="1761349209.994419")
    """
    try:
        # Check if this is a DM to a user (starts with @)
        if channel.startswith("@"):
            username = channel[1:]  # Remove @ prefix

            # Look up user ID
            users_response = _retry_with_backoff(lambda: client.users_list())
            user_id = None
            for user in users_response.get("members", []):
                if user.get("name") == username or user.get("real_name") == username:
                    user_id = user.get("id")
                    break

            if not user_id:
                raise ValueError(f"User not found: {username}")

            # Use user ID directly as channel - user tokens can post to user IDs directly
            channel_name = user_id
        else:
            channel_name = format_channel_name(channel)

        # Build the message parameters
        post_params = {
            "channel": channel_name,
            "text": message
        }

        # Add thread_ts if posting to a thread
        if thread_ts:
            post_params["thread_ts"] = thread_ts

        result = _retry_with_backoff(
            lambda: client.chat_postMessage(**post_params)
        )

        ts = result.get("ts")
        channel_id = result.get("channel")

        permalink_response = _retry_with_backoff(
            lambda: client.chat_getPermalink(channel=channel_id, message_ts=ts)
        )
        permalink = permalink_response.get("permalink", "")

        response = {
            "channel": format_channel_name(channel),
            "message": message,
            "success": True,
            "permalink": permalink,
            "timestamp": ts,
            "type": "slack_post_result"
        }

        # Include thread_ts in response if this was a thread reply
        if thread_ts:
            response["thread_ts"] = thread_ts

        return json.dumps(response)

    except Exception as e:
        error_msg = str(e)
        if isinstance(e, SlackApiError):
            error_msg = e.response.get("error", "unknown error")

        return json.dumps({
            "channel": format_channel_name(channel),
            "message": message,
            "success": False,
            "permalink": "",
            "timestamp": "",
            "type": "slack_post_result",
            "error": f"Error: {error_msg}"
        })

@function_tool
def slack_post_message(channel: str, message: str, thread_ts: str = None) -> str:
    """Post a message to a Slack channel, user DM, or as a reply to a thread. Returns JSON with post details or error.

    Args:
        channel: Channel name (e.g., "engineering" or "#engineering") or username for DM (e.g., "@john" or "john")
        message: The message content to post
        thread_ts: Optional thread timestamp to reply to a specific thread. If provided, the message will be posted as a reply in that thread.
                   You can extract this from a permalink (it's the part after p, converted: p1761349209994419 -> 1761349209.994419)

    Returns:
        JSON string with structure:
        {
            "channel": str,
            "message": str,
            "success": bool,
            "permalink": str,
            "timestamp": str,
            "thread_ts": str or null,
            "error": str or null
        }

    Examples:
        post_message(channel="engineering", message="Daily standup completed")
        post_message(channel="@john", message="Can you review the PR?")
        post_message(channel="eng-ai", message="Update posted", thread_ts="1761349209.994419")
    """
    return slack_post_message_impl(channel, message, thread_ts)

def slack_find_user_impl(search_term: str, fuzzy: bool = False) -> str:
    """Implementation of Slack user search.

    Args:
        search_term: Username, real name, or partial name to search for
        fuzzy: If True, do case-insensitive partial matching (default: False)

    Returns:
        JSON string with user info if found: {user_id, username, real_name, is_bot}
        or error message if not found

    Examples:
        # Exact match by username
        slack_find_user("Jonny")  # Finds user with username "Jonny"

        # Exact match by real name
        slack_find_user("Jonny Jones")  # Finds user with that full name

        # Partial match (fuzzy=True)
        slack_find_user("jones", fuzzy=True)  # Finds "Jonny Jones"

        # Common use case: Cross-referencing from GitHub
        # GitHub PR has reviewer "bjones"
        slack_find_user("bjones")  # Try exact match first
        slack_find_user("Jonny")   # Try common username
        slack_find_user("Jonny", fuzzy=True)  # Try partial name match
    """
    try:
        _ensure_user_cache()
        result = find_user_in_cache(USER_CACHE, search_term, fuzzy=fuzzy)

        if result:
            return json.dumps({
                "type": "slack_user_found",
                "found": True,
                "user_id": result["user_id"],
                "username": result["username"],
                "real_name": result["real_name"],
                "is_bot": result["is_bot"],
                "search_term": search_term,
            })
        else:
            return json.dumps({
                "type": "slack_user_not_found",
                "found": False,
                "search_term": search_term,
                "suggestion": "Try fuzzy=True for partial matching, or ask the user for the correct Slack username"
            })

    except Exception as e:
        logger.error(f"Error finding user: {e}")
        return json.dumps({
            "type": "error",
            "error": str(e),
            "search_term": search_term
        })

@function_tool
def slack_find_user(search_term: str, fuzzy: bool = False) -> str:
    """Find a Slack user by username, real name, or partial match.

    Use this tool to look up Slack usernames when you have names from other systems
    (e.g., GitHub usernames, JIRA users) and need to find the corresponding Slack user.

    CRITICAL: Always use this tool before @mentioning users from external systems
    (GitHub, JIRA, etc.) in Slack messages, since usernames differ across platforms.

    Args:
        search_term: Username, real name, or partial name to search for
                    Examples: "john", "John Doe", "Jonny"
        fuzzy: If True, do case-insensitive partial matching (default: False)
              Exact matching is recommended for accuracy

    Returns:
        JSON string with user info if found: {user_id, username, real_name, is_bot}
        or error message if not found

    Examples:
        # Exact match by username
        slack_find_user("Jonny")  # Finds user with username "Jonny"

        # Exact match by real name
        slack_find_user("Jonny Jones")  # Finds user with that full name

        # Partial match (fuzzy=True)
        slack_find_user("jones", fuzzy=True)  # Finds "Jonny Jones"

        # Common use case: Cross-referencing from GitHub
        # GitHub PR has reviewer "bjones"
        slack_find_user("bjones")  # Try exact match first
        slack_find_user("Jonny")   # Try common username
        slack_find_user("Jonny", fuzzy=True)  # Try partial name match
    """
    return slack_find_user_impl(search_term, fuzzy)
