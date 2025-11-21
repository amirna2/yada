"""Slack user caching system for username/ID mappings.

Caches Slack workspace users to avoid repeated API calls and enable
efficient username lookups for cross-integration (e.g., GitHub → Slack).
"""

import json
import logging
from pathlib import Path
from datetime import datetime, timedelta
from typing import Optional

from utils.config import YADA_SLACK_CACHE

logger = logging.getLogger(__name__)

# Cache file location
CACHE_FILE = YADA_SLACK_CACHE

# Cache time-to-live (refresh daily)
CACHE_TTL_HOURS = 24

# Cache version for future compatibility
CACHE_VERSION = "1.0"


def load_user_cache() -> Optional[dict]:
    """Load cached Slack user data if valid and not stale.

    Returns:
        Dict mapping user_id → {username, real_name, is_bot} if cache is valid,
        None if cache doesn't exist or is stale.
    """
    if not CACHE_FILE.exists():
        logger.debug("User cache file doesn't exist")
        return None

    try:
        data = json.loads(CACHE_FILE.read_text(encoding='utf-8'))

        # Check version compatibility
        if data.get("version") != CACHE_VERSION:
            logger.warning(f"Cache version mismatch: {data.get('version')} != {CACHE_VERSION}")
            return None

        # Check if cache is stale
        cached_at = datetime.fromisoformat(data["cached_at"])
        age = datetime.now() - cached_at

        if age > timedelta(hours=CACHE_TTL_HOURS):
            logger.info(f"User cache is stale (age: {age.total_seconds()/3600:.1f}h > {CACHE_TTL_HOURS}h)")
            return None

        logger.info(f"Loaded {len(data['users'])} users from cache (age: {age.total_seconds()/3600:.1f}h)")
        return data["users"]

    except (json.JSONDecodeError, KeyError, ValueError) as e:
        logger.error(f"Failed to load user cache: {e}")
        return None


def save_user_cache(users: dict) -> bool:
    """Save Slack user mapping to cache file.

    Args:
        users: Dict mapping user_id → {username, real_name, is_bot}

    Returns:
        True if saved successfully, False otherwise
    """
    try:
        data = {
            "cached_at": datetime.now().isoformat(),
            "version": CACHE_VERSION,
            "user_count": len(users),
            "users": users
        }

        CACHE_FILE.write_text(json.dumps(data, indent=2), encoding='utf-8')
        logger.info(f"Saved {len(users)} users to cache at {CACHE_FILE}")
        return True

    except Exception as e:
        logger.error(f"Failed to save user cache: {e}")
        return False


def fetch_users_from_slack(slack_client) -> dict:
    """Fetch all workspace users from Slack API.

    Args:
        slack_client: Slack WebClient instance

    Returns:
        Dict mapping user_id → {username, real_name, is_bot}
    """
    logger.info("Fetching users from Slack API...")

    try:
        response = slack_client.users_list()
        members = response.get("members", [])

        users = {}
        for user in members:
            # Skip deleted users
            if user.get("deleted", False):
                continue

            user_id = user.get("id")
            if not user_id:
                continue

            users[user_id] = {
                "username": user.get("name", ""),
                "real_name": user.get("real_name", ""),
                "is_bot": user.get("is_bot", False),
            }

        logger.info(f"Fetched {len(users)} users from Slack")
        return users

    except Exception as e:
        logger.error(f"Failed to fetch users from Slack: {e}")
        return {}


def get_user_mapping(slack_client, force_refresh: bool = False) -> dict:
    """Get Slack user ID → info mapping with automatic caching.

    This function checks the cache first and only calls Slack API if:
    - Cache doesn't exist
    - Cache is stale (> 24 hours old)
    - force_refresh is True

    Args:
        slack_client: Slack WebClient instance
        force_refresh: If True, bypass cache and fetch from API

    Returns:
        Dict mapping user_id → {username, real_name, is_bot}
    """
    if not force_refresh:
        cached_users = load_user_cache()
        if cached_users is not None:
            return cached_users

    # Cache miss or force refresh - fetch from API
    users = fetch_users_from_slack(slack_client)

    # Save to cache for next time
    if users:
        save_user_cache(users)

    return users


def find_slack_user(
    users: dict,
    search_term: str,
    fuzzy: bool = False
) -> Optional[dict]:
    """Find a Slack user by username, real name, or partial match.

    Args:
        users: User mapping dict from get_user_mapping()
        search_term: Username, real name, or partial match to search for
        fuzzy: If True, do case-insensitive partial matching

    Returns:
        Dict with {user_id, username, real_name, is_bot} if found, None otherwise

    Examples:
        >>> users = get_user_mapping(client)
        >>> find_slack_user(users, "john")  # Exact username match
        >>> find_slack_user(users, "john joe")  # Exact real name match
        >>> find_slack_user(users, "joe", fuzzy=True)  # Partial match
    """
    search_lower = search_term.lower()

    for user_id, user_data in users.items():
        username = user_data.get("username", "").lower()
        real_name = user_data.get("real_name", "").lower()

        if fuzzy:
            # Partial matching
            if search_lower in username or search_lower in real_name:
                return {
                    "user_id": user_id,
                    **user_data
                }
        else:
            # Exact matching (case-insensitive)
            if search_lower == username or search_lower == real_name:
                return {
                    "user_id": user_id,
                    **user_data
                }

    return None


def invalidate_cache() -> bool:
    """Manually invalidate the user cache.

    Returns:
        True if cache was deleted, False if it didn't exist
    """
    if CACHE_FILE.exists():
        CACHE_FILE.unlink()
        logger.info("User cache invalidated")
        return True
    return False
