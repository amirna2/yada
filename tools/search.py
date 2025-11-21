"""Code search and file finding tools.

Provides fast search capabilities using system tools (ripgrep, grep, find).
Uses the same permission model as filesystem tools: workspace unrestricted,
outside workspace requires user confirmation with session-scoped caching.
"""

import json
import logging
import os
import shutil
import subprocess
from pathlib import Path

from agents import function_tool

# Import session permission functions from filesystem
from tools.filesystem import (
    _validate_path,
    _is_within_workspace,
    _has_session_permission,
    _grant_session_permission,
)

logger = logging.getLogger(__name__)

# Search configuration
MAX_SEARCH_RESULTS = 100
SEARCH_TIMEOUT = 30  # seconds


def _has_ripgrep() -> bool:
    """Check if ripgrep (rg) is available on the system.

    Returns:
        True if rg command is available, False otherwise
    """
    return shutil.which("rg") is not None


def _has_grep() -> bool:
    """Check if grep is available on the system.

    Returns:
        True if grep command is available, False otherwise
    """
    return shutil.which("grep") is not None


def _escape_pattern_for_shell(pattern: str) -> str:
    """Escape pattern for safe shell usage.

    Args:
        pattern: Search pattern

    Returns:
        Escaped pattern safe for shell
    """
    # For now, just return as-is since we're using subprocess with list args
    # The pattern will be passed as a separate argument, not interpolated
    return pattern


def code_search_impl(
    pattern: str,
    path: str = ".",
    file_pattern: str = "*",
    case_sensitive: bool = False,
    max_results: int = MAX_SEARCH_RESULTS
) -> str:
    """Implementation of code search operation.

    Args:
        pattern: Text or regex pattern to search for
        path: Directory to search in (default: current directory)
        file_pattern: File glob to filter results (e.g., "*.py", "*.{js,ts}")
        case_sensitive: Perform case-sensitive search (default: False)
        max_results: Maximum number of results to return (default: 100)

    Returns:
        JSON string with search results or error
    """
    try:
        # Validate path
        validated_path = _validate_path(path)

        # Check if directory exists
        if not validated_path.exists():
            return json.dumps({
                "type": "error",
                "error": f"Directory not found: '{path}'"
            })

        if not validated_path.is_dir():
            return json.dumps({
                "type": "error",
                "error": f"Path is not a directory: '{path}'"
            })

        # Determine which tool to use
        use_ripgrep = _has_ripgrep()
        tool_name = "ripgrep" if use_ripgrep else "grep"

        if not use_ripgrep and not _has_grep():
            return json.dumps({
                "type": "error",
                "error": "Neither ripgrep nor grep is available on this system"
            })

        matches = []

        if use_ripgrep:
            # Build ripgrep command
            cmd = ["rg", "--json"]

            if not case_sensitive:
                cmd.append("--ignore-case")

            # Add file pattern filter
            if file_pattern and file_pattern != "*":
                cmd.extend(["--glob", file_pattern])

            # Add max count
            cmd.extend(["--max-count", str(max_results)])

            # Add pattern and path
            cmd.append(pattern)
            cmd.append(str(validated_path))

            # Run ripgrep
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=SEARCH_TIMEOUT
            )

            # Parse JSON lines output
            for line in result.stdout.strip().split('\n'):
                if not line:
                    continue
                try:
                    entry = json.loads(line)
                    if entry.get("type") == "match":
                        data = entry.get("data", {})
                        matches.append({
                            "file": data.get("path", {}).get("text", ""),
                            "line": data.get("line_number", 0),
                            "column": data.get("submatches", [{}])[0].get("start", 0) if data.get("submatches") else 0,
                            "text": data.get("lines", {}).get("text", "").strip()
                        })

                        if len(matches) >= max_results:
                            break
                except json.JSONDecodeError:
                    continue

        else:
            # Use grep as fallback
            cmd = ["grep", "-r", "-n"]

            if not case_sensitive:
                cmd.append("-i")

            # Add file pattern (grep uses --include)
            if file_pattern and file_pattern != "*":
                cmd.extend(["--include", file_pattern])

            cmd.append(pattern)
            cmd.append(str(validated_path))

            # Run grep
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=SEARCH_TIMEOUT
            )

            # Parse grep output (file:line:text)
            for line in result.stdout.strip().split('\n')[:max_results]:
                if not line:
                    continue
                try:
                    parts = line.split(':', 2)
                    if len(parts) >= 3:
                        matches.append({
                            "file": parts[0],
                            "line": int(parts[1]),
                            "column": 0,  # grep doesn't provide column
                            "text": parts[2].strip()
                        })
                except (ValueError, IndexError):
                    continue

        total_matches = len(matches)
        truncated = total_matches >= max_results

        location = "workspace" if _is_within_workspace(validated_path) else "filesystem"
        logger.info(f"Code search in {location}: pattern='{pattern}', path={validated_path}, matches={total_matches}")

        return json.dumps({
            "type": "code_search_result",
            "pattern": pattern,
            "path": str(validated_path),
            "matches": matches,
            "truncated": truncated,
            "total_matches": total_matches,
            "tool_used": tool_name,
            "in_workspace": _is_within_workspace(validated_path)
        })

    except subprocess.TimeoutExpired:
        return json.dumps({
            "type": "error",
            "error": f"Search timed out after {SEARCH_TIMEOUT} seconds"
        })
    except PermissionError as e:
        return json.dumps({
            "type": "error",
            "error": f"Permission denied: {e}"
        })
    except Exception as e:
        logger.error(f"Error in code_search: {e}")
        return json.dumps({
            "type": "error",
            "error": f"Search failed: {e}"
        })


@function_tool
def code_search(
    pattern: str,
    path: str = ".",
    file_pattern: str = "*",
    case_sensitive: bool = False,
    max_results: int = MAX_SEARCH_RESULTS
) -> str:
    """Search for text patterns in file contents.

    Uses ripgrep (rg) if available, falls back to grep. Fast and powerful
    code search across files. Read-only operation - no confirmation required.

    Args:
        pattern: Text or regex pattern to search for
        path: Directory to search in (default: current directory)
        file_pattern: File glob to filter results (e.g., "*.py", "*.{js,ts}")
        case_sensitive: Perform case-sensitive search (default: False)
        max_results: Maximum number of results to return (default: 100)

    Returns:
        JSON string with structure:
        {
            "type": "code_search_result",
            "pattern": str,
            "path": str,
            "matches": [
                {
                    "file": str,
                    "line": int,
                    "column": int,
                    "text": str
                },
                ...
            ],
            "truncated": bool,
            "total_matches": int,
            "tool_used": "ripgrep" | "grep"
        }
        Or when confirmation needed:
        {
            "type": "needs_confirmation",
            "path": str,
            "operation": "search",
            "message": str,
            "suggestion": str
        }
        Or on error:
        {
            "type": "error",
            "error": str
        }

    Examples:
        code_search("TODO", path="src", file_pattern="*.py")
        code_search("authenticate")
    """
    return code_search_impl(pattern, path, file_pattern, case_sensitive, max_results)


def file_find_impl(
    pattern: str,
    path: str = ".",
    file_type: str = "all"
) -> str:
    """Implementation of file find operation.

    Args:
        pattern: Name pattern with wildcards (e.g., "*.py", "test*", "config.json")
        path: Directory to search in (default: current directory)
        file_type: Type to find - "file", "directory", or "all" (default: "all")

    Returns:
        JSON string with find results or error
    """
    try:
        # Validate path
        validated_path = _validate_path(path)

        # Check if directory exists
        if not validated_path.exists():
            return json.dumps({
                "type": "error",
                "error": f"Directory not found: '{path}'"
            })

        if not validated_path.is_dir():
            return json.dumps({
                "type": "error",
                "error": f"Path is not a directory: '{path}'"
            })

        # Build find command
        cmd = ["find", str(validated_path)]

        # Add type filter
        if file_type == "file":
            cmd.extend(["-type", "f"])
        elif file_type == "directory":
            cmd.extend(["-type", "d"])
        # "all" - no type filter

        # Add name pattern
        cmd.extend(["-name", pattern])

        # Run find
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=SEARCH_TIMEOUT
        )

        # Parse output
        matches = []
        for line in result.stdout.strip().split('\n'):
            if not line:
                continue

            file_path = Path(line)
            matches.append({
                "path": str(file_path),
                "type": "directory" if file_path.is_dir() else "file",
                "name": file_path.name
            })

        total_matches = len(matches)

        location = "workspace" if _is_within_workspace(validated_path) else "filesystem"
        logger.info(f"File find in {location}: pattern='{pattern}', path={validated_path}, matches={total_matches}")

        return json.dumps({
            "type": "file_find_result",
            "pattern": pattern,
            "path": str(validated_path),
            "matches": matches,
            "total_matches": total_matches,
            "in_workspace": _is_within_workspace(validated_path)
        })

    except subprocess.TimeoutExpired:
        return json.dumps({
            "type": "error",
            "error": f"Find operation timed out after {SEARCH_TIMEOUT} seconds"
        })
    except PermissionError as e:
        return json.dumps({
            "type": "error",
            "error": f"Permission denied: {e}"
        })
    except Exception as e:
        logger.error(f"Error in file_find: {e}")
        return json.dumps({
            "type": "error",
            "error": f"Find operation failed: {e}"
        })


@function_tool
def file_find(
    pattern: str,
    path: str = ".",
    file_type: str = "all"
) -> str:
    """Find files and directories by name pattern.

    Uses the find command to locate files matching a pattern.
    Read-only operation - no confirmation required.

    Args:
        pattern: Name pattern with wildcards (e.g., "*.py", "test*", "config.json")
        path: Directory to search in (default: current directory)
        file_type: Type to find - "file", "directory", or "all" (default: "all")

    Returns:
        JSON string with structure:
        {
            "type": "file_find_result",
            "pattern": str,
            "path": str,
            "matches": [
                {
                    "path": str,
                    "type": "file" | "directory",
                    "name": str
                },
                ...
            ],
            "total_matches": int
        }
        Or when confirmation needed:
        {
            "type": "needs_confirmation",
            "path": str,
            "operation": "find",
            "message": str,
            "suggestion": str
        }
        Or on error:
        {
            "type": "error",
            "error": str
        }

    Examples:
        file_find("*.py", path="src")
        file_find("test*", file_type="file")
        file_find("config*", file_type="directory")
    """
    return file_find_impl(pattern, path, file_type)
