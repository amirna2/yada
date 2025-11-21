"""Filesystem access tools.

Provides filesystem operations with two access levels:
1. Workspace (~/.yada/workspace/) - unrestricted read/write for YADA's own files
2. Outside workspace - read/write allowed with user confirmation (session-scoped)

Session permissions are cached during a conversation/session and cleared when
the session ends (e.g., REPL restart, new Slack conversation).
"""

import base64
import json
import logging
import os
from datetime import datetime
from pathlib import Path

from agents import function_tool
from openai import OpenAI

from utils.config import YADA_WORKSPACE, get_settings

logger = logging.getLogger(__name__)

# Workspace configuration
WORKSPACE_ROOT = YADA_WORKSPACE
MAX_READ_SIZE = 10 * 1024 * 1024  # 10MB
MAX_WRITE_SIZE = 50 * 1024 * 1024  # 50MB
MAX_PDF_SIZE = 32 * 1024 * 1024  # 32MB (OpenAI API limit)

# Session-scoped permission cache
# Format: set of (operation, resolved_path_str) tuples
# Cleared on session end (REPL restart, conversation end)
_session_permissions = set()

# Supported text file extensions
TEXT_EXTENSIONS = {
    ".txt", ".csv", ".json", ".md", ".markdown",
    ".py", ".sh", ".bash", ".zsh",
    ".yaml", ".yml", ".toml", ".ini", ".conf", ".cfg",
    ".log", ".sql",
    ".js", ".ts", ".jsx", ".tsx",
    ".html", ".css", ".xml",
    ".env", ".gitignore", ".dockerignore",
    ".rst", ".tex",
}


def _ensure_workspace_exists() -> None:
    """Create workspace directory if it doesn't exist."""
    try:
        WORKSPACE_ROOT.mkdir(parents=True, exist_ok=True)
        logger.debug(f"Workspace directory ensured: {WORKSPACE_ROOT}")
    except Exception as e:
        logger.error(f"Failed to create workspace directory: {e}")
        raise


def _get_current_working_directory() -> Path:
    """Get the current working directory where YADA is running."""
    return Path(os.getcwd()).resolve()


def _validate_path(path: str, operation: str = "read") -> Path:
    """Validate and resolve any filesystem path.

    For write operations with bare filenames (no directory separators),
    automatically resolve to workspace. This supports YADA's design philosophy
    of keeping generated outputs organized in ~/.yada/workspace/.

    Args:
        path: File path (relative or absolute)
        operation: Operation type ("read", "write", "append")

    Returns:
        Resolved absolute Path object

    Raises:
        ValueError: If path is invalid or contains dangerous patterns

    Examples:
        # Write operations with bare filenames → workspace
        _validate_path("script.py", operation="write")
        → ~/.yada/workspace/script.py

        # Write operations with relative paths → CWD
        _validate_path("tools/script.py", operation="write")
        → $CWD/tools/script.py

        # Read operations always use CWD for relative paths
        _validate_path("README.md", operation="read")
        → $CWD/README.md
    """
    _ensure_workspace_exists()

    try:
        # Convert to Path object
        path_obj = Path(path)

        # Smart workspace routing for write operations
        # If it's a bare filename (no directory separators) AND it's a write operation,
        # default to workspace for YADA's generated outputs
        if operation in ("write", "append") and len(path_obj.parts) == 1:
            # Bare filename → workspace
            resolved = (WORKSPACE_ROOT / path_obj).resolve()
            logger.debug(f"Bare filename '{path}' for {operation} operation resolved to workspace: {resolved}")
        elif not path_obj.is_absolute():
            # Relative path with directories → resolve from CWD
            cwd = _get_current_working_directory()
            resolved = (cwd / path_obj).resolve()
        else:
            # Absolute path → use as-is
            resolved = path_obj.resolve()

        # Basic safety checks
        path_str = str(resolved)

        # Prevent null bytes or other dangerous characters
        if "\x00" in path_str:
            raise ValueError("Path contains null bytes")

        return resolved

    except Exception as e:
        if isinstance(e, ValueError):
            raise
        raise ValueError(f"Invalid path '{path}': {e}")


def _is_within_workspace(path: Path) -> bool:
    """Check if a path is within the YADA workspace.

    Args:
        path: Resolved Path object

    Returns:
        True if path is within workspace, False otherwise
    """
    try:
        path.relative_to(WORKSPACE_ROOT)
        return True
    except ValueError:
        return False


def _has_session_permission(operation: str, path: Path) -> bool:
    """Check if session permission is granted for operation on path.

    Args:
        operation: Operation type ("read", "write", "list", "append", "info")
        path: Resolved Path object

    Returns:
        True if permission previously granted in this session
    """
    permission_key = (operation, str(path))
    return permission_key in _session_permissions


def _grant_session_permission(operation: str, path: Path) -> None:
    """Grant session permission for operation on path.

    Args:
        operation: Operation type ("read", "write", "list", "append", "info")
        path: Resolved Path object
    """
    permission_key = (operation, str(path))
    _session_permissions.add(permission_key)
    logger.debug(f"Granted session permission: {operation} on {path}")


def clear_session_permissions() -> int:
    """Clear all session permissions.

    Call this function when a session ends to reset filesystem permissions:
    - At the start of a new REPL session
    - When starting a new Slack conversation
    - When the user explicitly requests to reset permissions
    - On process restart (automatic)

    Returns:
        Number of permissions that were cleared

    Example:
        >>> from tools.filesystem import clear_session_permissions
        >>> count = clear_session_permissions()
        >>> print(f"Cleared {count} permissions")
    """
    count = len(_session_permissions)
    _session_permissions.clear()
    logger.info(f"Cleared {count} session permissions")
    return count


def _is_text_file(path: Path) -> bool:
    """Check if file is likely a text file.

    Args:
        path: Path to file

    Returns:
        True if file appears to be text-based
    """
    # Check extension
    if path.suffix.lower() in TEXT_EXTENSIONS:
        return True

    # If no extension, sample content for null bytes (binary indicator)
    if path.exists() and path.is_file():
        try:
            with open(path, "rb") as f:
                sample = f.read(8192)
                # Presence of null bytes strongly suggests binary file
                if b"\x00" in sample:
                    return False
                return True
        except Exception:
            # If we can't read it, be conservative
            return False

    # Unknown extension, be conservative
    return path.suffix == "" or path.suffix.lower() in TEXT_EXTENSIONS


def _format_size(size_bytes: int) -> str:
    """Format file size in human-readable format.

    Args:
        size_bytes: Size in bytes

    Returns:
        Formatted string (e.g., "1.2 MB")
    """
    for unit in ["B", "KB", "MB", "GB"]:
        if size_bytes < 1024.0:
            return f"{size_bytes:.1f} {unit}"
        size_bytes /= 1024.0
    return f"{size_bytes:.1f} TB"


def _format_timestamp(timestamp: float) -> str:
    """Format timestamp in ISO format.

    Args:
        timestamp: Unix timestamp

    Returns:
        ISO format datetime string
    """
    return datetime.fromtimestamp(timestamp).isoformat()


def filesystem_write_impl(path: str, content: str, overwrite: bool = False, confirmed: bool = False) -> str:
    """Implementation of filesystem write operation.

    Args:
        path: File path (relative to CWD or absolute)
        content: Text content to write to the file
        overwrite: Allow overwriting existing files (default: False)
        confirmed: User has confirmed the operation (default: False)

    Returns:
        JSON string with write result or error
    """
    try:
        # Validate path with write operation (bare filenames → workspace)
        validated_path = _validate_path(path, operation="write")

        # Check if outside workspace and needs confirmation
        if not _is_within_workspace(validated_path):
            # Check session permissions first
            if not _has_session_permission("write", validated_path):
                # Not in session cache, check if user confirmed this call
                if not confirmed:
                    return json.dumps({
                        "type": "needs_confirmation",
                        "path": str(validated_path),
                        "operation": "write",
                        "message": f"File '{validated_path}' is outside the workspace",
                        "suggestion": "Ask user: 'Should I write to {path}?' Then retry with confirmed=True"
                    })
                # User confirmed this call, grant session permission
                _grant_session_permission("write", validated_path)

        # Check file size
        content_size = len(content.encode("utf-8"))
        if content_size > MAX_WRITE_SIZE:
            return json.dumps({
                "type": "error",
                "error": f"Content size ({_format_size(content_size)}) exceeds maximum allowed size ({_format_size(MAX_WRITE_SIZE)})"
            })

        # Check if file exists
        file_exists = validated_path.exists()
        if file_exists and not overwrite:
            return json.dumps({
                "type": "error",
                "error": f"File '{validated_path.name}' already exists",
                "suggestion": "Ask user if they want to overwrite the existing file, then retry with overwrite=True"
            })

        # Create parent directories if needed
        validated_path.parent.mkdir(parents=True, exist_ok=True)

        # Write file
        validated_path.write_text(content, encoding="utf-8")

        location = "workspace" if _is_within_workspace(validated_path) else "filesystem"
        logger.info(f"{'Overwrote' if file_exists else 'Created'} file in {location}: {validated_path}")

        return json.dumps({
            "type": "filesystem_write_result",
            "path": str(validated_path),
            "size_bytes": content_size,
            "created": not file_exists,
            "in_workspace": _is_within_workspace(validated_path),
            "message": f"File {'created' if not file_exists else 'overwritten'} successfully"
        })

    except ValueError as e:
        return json.dumps({
            "type": "error",
            "error": str(e)
        })
    except PermissionError as e:
        return json.dumps({
            "type": "error",
            "error": f"Permission denied: {e}"
        })
    except Exception as e:
        logger.error(f"Error writing file '{path}': {e}")
        return json.dumps({
            "type": "error",
            "error": f"Failed to write file: {e}"
        })


@function_tool
def filesystem_write(path: str, content: str, overwrite: bool = False, confirmed: bool = False) -> str:
    """Write content to a file.

    **Path Resolution (Smart Workspace Routing):**
    - Bare filename (e.g., "script.py") → Saves to ~/.yada/workspace/script.py
    - Relative path (e.g., "tools/script.py") → Saves to $CWD/tools/script.py
    - Absolute path → Uses exact path specified

    Workspace files can be written freely. Files outside workspace require confirmation.
    Creates parent directories if needed. Returns error if file exists and overwrite=False.

    Args:
        path: File path (bare filename, relative, or absolute)
        content: Text content to write to the file
        overwrite: Allow overwriting existing files (default: False)
        confirmed: User has confirmed the operation (default: False)

    Returns:
        JSON string with structure:
        {
            "type": "filesystem_write_result",
            "path": str,  # Absolute path to file
            "size_bytes": int,
            "created": bool,  # True if new file, False if overwritten
            "message": str
        }
        Or when confirmation needed:
        {
            "type": "needs_confirmation",
            "path": str,
            "operation": "write",
            "message": str,
            "suggestion": str
        }
        Or on error:
        {
            "type": "error",
            "error": str,
            "suggestion": str  # Optional guidance
        }

    Examples:
        filesystem_write("report.csv", "name,value\\nAlice,100", overwrite=True)
        filesystem_write("/path/to/file.txt", "content", confirmed=True)
    """
    return filesystem_write_impl(path, content, overwrite, confirmed)


def filesystem_read_impl(path: str, max_bytes: int = MAX_READ_SIZE) -> str:
    """Implementation of filesystem read operation.

    Args:
        path: File path (relative to CWD or absolute)
        max_bytes: Maximum file size to read (default: 10MB)

    Returns:
        JSON string with read result or error
    """
    try:
        # Validate path
        validated_path = _validate_path(path)

        # Check if file exists
        if not validated_path.exists():
            return json.dumps({
                "type": "error",
                "error": f"File not found: '{path}'"
            })

        if not validated_path.is_file():
            return json.dumps({
                "type": "error",
                "error": f"Path is not a file: '{path}'"
            })

        # Check file size
        file_size = validated_path.stat().st_size
        if file_size > max_bytes:
            return json.dumps({
                "type": "error",
                "error": f"File size ({_format_size(file_size)}) exceeds maximum allowed size ({_format_size(max_bytes)})"
            })

        # Check if text file
        if not _is_text_file(validated_path):
            return json.dumps({
                "type": "error",
                "error": f"File appears to be binary. Only text files are supported. Extension: {validated_path.suffix}"
            })

        # Read file
        content = validated_path.read_text(encoding="utf-8")

        location = "workspace" if _is_within_workspace(validated_path) else "filesystem"
        logger.info(f"Read file from {location}: {validated_path} ({_format_size(file_size)})")

        return json.dumps({
            "type": "filesystem_read_result",
            "path": str(validated_path),
            "content": content,
            "size_bytes": file_size,
            "encoding": "utf-8",
            "in_workspace": _is_within_workspace(validated_path)
        })

    except ValueError as e:
        return json.dumps({
            "type": "error",
            "error": str(e)
        })
    except PermissionError as e:
        return json.dumps({
            "type": "error",
            "error": f"Permission denied: {e}"
        })
    except UnicodeDecodeError:
        return json.dumps({
            "type": "error",
            "error": f"File '{path}' is not a valid UTF-8 text file"
        })
    except Exception as e:
        logger.error(f"Error reading file '{path}': {e}")
        return json.dumps({
            "type": "error",
            "error": f"Failed to read file: {e}"
        })


@function_tool
def filesystem_read(path: str, max_bytes: int = MAX_READ_SIZE) -> str:
    """Read a text file.

    Read operations are always allowed (no confirmation required).

    Args:
        path: File path (relative to CWD or absolute)
        max_bytes: Maximum file size to read (default: 10MB)

    Returns:
        JSON string with structure:
        {
            "type": "filesystem_read_result",
            "path": str,  # Absolute path to file
            "content": str,  # File contents
            "size_bytes": int,
            "encoding": str
        }
        Or when confirmation needed:
        {
            "type": "needs_confirmation",
            "path": str,
            "operation": "read",
            "message": str,
            "suggestion": str
        }
        Or on error:
        {
            "type": "error",
            "error": str
        }

    Examples:
        filesystem_read("report.csv")
        filesystem_read("/path/to/file.txt", confirmed=True)
    """
    return filesystem_read_impl(path, max_bytes)


@function_tool
def filesystem_read_pdf(
    path: str,
    instruction: str = "Extract all text content and describe any visual elements (charts, diagrams, images) in detail.",
    confirmed: bool = False
) -> str:
    """Read and analyze a PDF file using vision-capable AI.

    Uses OpenAI's vision models to extract text and analyze visual content
    from PDF files. Supports PDFs up to 100 pages and 32MB.

    Files in workspace (~/.yada/workspace/) can be read freely.
    Files outside workspace require user confirmation.

    Args:
        path: Path to PDF file (relative to CWD or absolute)
        instruction: Instructions for analyzing the PDF (default: extract all text and describe visuals)
        confirmed: User has confirmed the operation (default: False)

    Returns:
        JSON string with structure:
        {
            "type": "filesystem_read_pdf_result",
            "path": str,  # Absolute path to PDF
            "content": str,  # Extracted text and analysis
            "size_bytes": int,
            "model_used": str,
            "message": str
        }
        Or when confirmation needed:
        {
            "type": "needs_confirmation",
            "path": str,
            "operation": "read_pdf",
            "message": str,
            "suggestion": str
        }
        Or on error:
        {
            "type": "error",
            "error": str,
            "suggestion": str  # Optional guidance
        }

    Examples:
        filesystem_read_pdf("report.pdf")
        filesystem_read_pdf("~/Documents/invoice.pdf", "Extract the total amount and date")
        filesystem_read_pdf("/path/to/file.pdf", confirmed=True)

    Notes:
        - Maximum file size: 32MB
        - Maximum pages: 100
        - Requires OpenAI API key
        - Uses pdf_analysis_model from config.yaml (default: gpt-4o-mini)
    """
    try:
        # Validate path
        validated_path = _validate_path(path)

        # Check if file exists
        if not validated_path.exists():
            return json.dumps({
                "type": "error",
                "error": f"File not found: '{path}'"
            })

        if not validated_path.is_file():
            return json.dumps({
                "type": "error",
                "error": f"Path is not a file: '{path}'"
            })

        # Check file extension
        if validated_path.suffix.lower() != ".pdf":
            return json.dumps({
                "type": "error",
                "error": f"File is not a PDF. Extension: {validated_path.suffix}",
                "suggestion": "Use filesystem_read for text files"
            })

        # Check file size (OpenAI limit: 32MB)
        file_size = validated_path.stat().st_size
        if file_size > MAX_PDF_SIZE:
            return json.dumps({
                "type": "error",
                "error": f"PDF size ({_format_size(file_size)}) exceeds maximum allowed size ({_format_size(MAX_PDF_SIZE)})",
                "suggestion": "OpenAI API supports PDFs up to 32MB and 100 pages"
            })

        # Check if outside workspace and needs confirmation
        if not _is_within_workspace(validated_path):
            # Check session permissions first
            if not _has_session_permission("read_pdf", validated_path):
                # Not in session cache, check if user confirmed this call
                if not confirmed:
                    return json.dumps({
                        "type": "needs_confirmation",
                        "path": str(validated_path),
                        "operation": "read_pdf",
                        "message": f"PDF '{validated_path}' is outside the workspace",
                        "suggestion": "Ask user: 'Should I read the PDF at {path}?' Then retry with confirmed=True"
                    })
                # User confirmed this call, grant session permission
                _grant_session_permission("read_pdf", validated_path)

        # Read PDF file as binary
        logger.info(f"Reading PDF file: {validated_path} ({_format_size(file_size)})")
        pdf_bytes = validated_path.read_bytes()

        # Encode to base64
        base64_pdf = base64.b64encode(pdf_bytes).decode("utf-8")
        file_data_uri = f"data:application/pdf;base64,{base64_pdf}"

        # Call vision model API
        try:
            # Get vision model from settings
            settings = get_settings()
            if "vision" not in settings.model_configs:
                return json.dumps({
                    "type": "error",
                    "error": "PDF analysis not available - vision capability not configured. "
                           "Add 'models.vision' to config.yaml to enable PDF reading."
                })

            vision_config = settings.model_configs["vision"]
            client_kwargs = {"api_key": vision_config.api_key}
            if vision_config.base_url:
                client_kwargs["base_url"] = vision_config.base_url

            client = OpenAI(**client_kwargs)
            model = vision_config.model

            response = client.chat.completions.create(
                model=model,
                messages=[
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "file",
                                "file": {
                                    "filename": validated_path.name,
                                    "file_data": file_data_uri,
                                },
                            },
                            {
                                "type": "text",
                                "text": instruction,
                            },
                        ],
                    }
                ],
            )

            content = response.choices[0].message.content

            location = "workspace" if _is_within_workspace(validated_path) else "filesystem"
            logger.info(f"Successfully analyzed PDF from {location}: {validated_path}")

            return json.dumps({
                "type": "filesystem_read_pdf_result",
                "path": str(validated_path),
                "content": content,
                "size_bytes": file_size,
                "model_used": model,
                "in_workspace": _is_within_workspace(validated_path),
                "message": f"PDF analyzed successfully ({_format_size(file_size)})"
            })

        except Exception as e:
            error_msg = str(e)
            logger.error(f"OpenAI API error while processing PDF '{path}': {error_msg}")

            # Provide helpful error messages for common issues
            if "api_key" in error_msg.lower():
                suggestion = "Ensure openai_api_key is set in config.yaml"
            elif "rate_limit" in error_msg.lower():
                suggestion = "OpenAI API rate limit exceeded. Try again later"
            elif "invalid" in error_msg.lower() and "pdf" in error_msg.lower():
                suggestion = "The PDF file may be corrupted or encrypted"
            else:
                suggestion = "Check OpenAI API status and your account limits"

            return json.dumps({
                "type": "error",
                "error": f"Failed to analyze PDF: {error_msg}",
                "suggestion": suggestion
            })

    except ValueError as e:
        return json.dumps({
            "type": "error",
            "error": str(e)
        })
    except PermissionError as e:
        return json.dumps({
            "type": "error",
            "error": f"Permission denied: {e}"
        })
    except Exception as e:
        logger.error(f"Error reading PDF '{path}': {e}")
        return json.dumps({
            "type": "error",
            "error": f"Failed to read PDF: {e}"
        })


def filesystem_list_impl(path: str = ".") -> str:
    """Implementation of filesystem list operation.

    Args:
        path: Directory path (relative to CWD or absolute, default: current directory)

    Returns:
        JSON string with list result or error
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

        # List directory contents
        items = []
        for item in sorted(validated_path.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower())):
            try:
                stat = item.stat()
                item_data = {
                    "name": item.name,
                    "type": "directory" if item.is_dir() else "file",
                    "modified": _format_timestamp(stat.st_mtime)
                }

                if item.is_file():
                    item_data["size_bytes"] = stat.st_size
                    item_data["size_formatted"] = _format_size(stat.st_size)
                elif item.is_dir():
                    # Count items in directory
                    try:
                        item_data["item_count"] = len(list(item.iterdir()))
                    except Exception:
                        item_data["item_count"] = 0

                items.append(item_data)

            except Exception as e:
                logger.warning(f"Error getting info for '{item.name}': {e}")
                continue

        location = "workspace" if _is_within_workspace(validated_path) else "filesystem"
        logger.info(f"Listed directory in {location}: {validated_path} ({len(items)} items)")

        return json.dumps({
            "type": "filesystem_list_result",
            "path": str(validated_path),
            "items": items,
            "in_workspace": _is_within_workspace(validated_path)
        })

    except ValueError as e:
        return json.dumps({
            "type": "error",
            "error": str(e)
        })
    except PermissionError as e:
        return json.dumps({
            "type": "error",
            "error": f"Permission denied: {e}"
        })
    except Exception as e:
        logger.error(f"Error listing directory '{path}': {e}")
        return json.dumps({
            "type": "error",
            "error": f"Failed to list directory: {e}"
        })


@function_tool
def filesystem_list(path: str = ".") -> str:
    """List files and directories.

    List operations are always allowed (no confirmation required).

    Args:
        path: Directory path (relative to CWD or absolute, default: current directory)

    Returns:
        JSON string with structure:
        {
            "type": "filesystem_list_result",
            "path": str,  # Absolute path to directory
            "items": [
                {
                    "name": str,
                    "type": "file" | "directory",
                    "size_bytes": int,  # For files
                    "size_formatted": str,  # For files
                    "modified": str,  # ISO timestamp
                    "item_count": int  # For directories
                },
                ...
            ]
        }
        Or when confirmation needed:
        {
            "type": "needs_confirmation",
            "path": str,
            "operation": "list",
            "message": str,
            "suggestion": str
        }
        Or on error:
        {
            "type": "error",
            "error": str
        }

    Examples:
        filesystem_list()  # List current directory
        filesystem_list("docs")
        filesystem_list("/path/to/dir")
    """
    return filesystem_list_impl(path)


def filesystem_append_impl(path: str, content: str, confirmed: bool = False) -> str:
    """Implementation of filesystem append operation.

    Args:
        path: File path (relative to CWD or absolute)
        content: Text content to append to the file
        confirmed: User has confirmed the operation (default: False)

    Returns:
        JSON string with append result or error
    """
    try:
        # Validate path with append operation (bare filenames → workspace)
        validated_path = _validate_path(path, operation="append")

        # Check if outside workspace and needs confirmation
        if not _is_within_workspace(validated_path):
            # Check session permissions first
            if not _has_session_permission("append", validated_path):
                # Not in session cache, check if user confirmed this call
                if not confirmed:
                    return json.dumps({
                        "type": "needs_confirmation",
                        "path": str(validated_path),
                        "operation": "append",
                        "message": f"File '{validated_path}' is outside the workspace",
                        "suggestion": "Ask user: 'Should I append to {path}?' Then retry with confirmed=True"
                    })
                # User confirmed this call, grant session permission
                _grant_session_permission("append", validated_path)

        # Check content size
        content_size = len(content.encode("utf-8"))
        if content_size > MAX_WRITE_SIZE:
            return json.dumps({
                "type": "error",
                "error": f"Content size ({_format_size(content_size)}) exceeds maximum allowed size ({_format_size(MAX_WRITE_SIZE)})"
            })

        # Check if file exists and get current size
        file_existed = validated_path.exists()
        if file_existed and not _is_text_file(validated_path):
            return json.dumps({
                "type": "error",
                "error": f"File appears to be binary. Can only append to text files. Extension: {validated_path.suffix}"
            })

        # Create parent directories if needed
        validated_path.parent.mkdir(parents=True, exist_ok=True)

        # Append to file
        with open(validated_path, "a", encoding="utf-8") as f:
            f.write(content)

        # Get final file size
        final_size = validated_path.stat().st_size

        location = "workspace" if _is_within_workspace(validated_path) else "filesystem"
        logger.info(f"Appended to file in {location}: {validated_path} (+{_format_size(content_size)})")

        return json.dumps({
            "type": "filesystem_append_result",
            "path": str(validated_path),
            "size_bytes": final_size,
            "appended_bytes": content_size,
            "in_workspace": _is_within_workspace(validated_path),
            "message": f"Content appended successfully to {'existing' if file_existed else 'new'} file"
        })

    except ValueError as e:
        return json.dumps({
            "type": "error",
            "error": str(e)
        })
    except PermissionError as e:
        return json.dumps({
            "type": "error",
            "error": f"Permission denied: {e}"
        })
    except Exception as e:
        logger.error(f"Error appending to file '{path}': {e}")
        return json.dumps({
            "type": "error",
            "error": f"Failed to append to file: {e}"
        })


@function_tool
def filesystem_append(path: str, content: str, confirmed: bool = False) -> str:
    """Append content to a file.

    **Path Resolution (Smart Workspace Routing):**
    - Bare filename (e.g., "log.txt") → Appends to ~/.yada/workspace/log.txt
    - Relative path (e.g., "logs/app.log") → Appends to $CWD/logs/app.log
    - Absolute path → Uses exact path specified

    Workspace files can be appended to freely. Files outside workspace require confirmation.
    Creates file if it doesn't exist. Useful for logs, journals, or incrementally building documents.

    Args:
        path: File path (bare filename, relative, or absolute)
        content: Text content to append to the file
        confirmed: User has confirmed the operation (default: False)

    Returns:
        JSON string with structure:
        {
            "type": "filesystem_append_result",
            "path": str,  # Absolute path to file
            "size_bytes": int,  # Total file size after append
            "appended_bytes": int,  # Size of appended content
            "message": str
        }
        Or when confirmation needed:
        {
            "type": "needs_confirmation",
            "path": str,
            "operation": "append",
            "message": str,
            "suggestion": str
        }
        Or on error:
        {
            "type": "error",
            "error": str
        }

    Examples:
        filesystem_append("journal.md", "\\n## 2025-10-31\\nMeeting notes...")
        filesystem_append("/path/to/log.txt", "Entry\\n", confirmed=True)
    """
    return filesystem_append_impl(path, content, confirmed)


def filesystem_info_impl(path: str) -> str:
    """Implementation of filesystem info operation.

    Args:
        path: File or directory path (relative to CWD or absolute)

    Returns:
        JSON string with file/directory info or error
    """
    try:
        # Validate path
        validated_path = _validate_path(path)

        # Check if exists
        if not validated_path.exists():
            return json.dumps({
                "type": "filesystem_info_result",
                "path": str(validated_path),
                "exists": False,
                "in_workspace": _is_within_workspace(validated_path)
            })

        # Get file stats
        stat = validated_path.stat()

        result = {
            "type": "filesystem_info_result",
            "path": str(validated_path),
            "exists": True,
            "created": _format_timestamp(stat.st_ctime),
            "modified": _format_timestamp(stat.st_mtime),
            "in_workspace": _is_within_workspace(validated_path)
        }

        if validated_path.is_file():
            result["item_type"] = "file"
            result["size_bytes"] = stat.st_size
            result["size_formatted"] = _format_size(stat.st_size)
            result["is_text_file"] = _is_text_file(validated_path)
        elif validated_path.is_dir():
            result["item_type"] = "directory"
            try:
                result["item_count"] = len(list(validated_path.iterdir()))
            except Exception:
                result["item_count"] = 0
        else:
            result["item_type"] = "unknown"

        location = "workspace" if _is_within_workspace(validated_path) else "filesystem"
        logger.info(f"Got info for path in {location}: {validated_path}")

        return json.dumps(result)

    except ValueError as e:
        return json.dumps({
            "type": "error",
            "error": str(e)
        })
    except PermissionError as e:
        return json.dumps({
            "type": "error",
            "error": f"Permission denied: {e}"
        })
    except Exception as e:
        logger.error(f"Error getting info for '{path}': {e}")
        return json.dumps({
            "type": "error",
            "error": f"Failed to get file info: {e}"
        })


@function_tool
def filesystem_info(path: str) -> str:
    """Get information about a file or directory.

    Info operations are always allowed (no confirmation required).

    Args:
        path: File or directory path (relative to CWD or absolute)

    Returns:
        JSON string with structure:
        {
            "type": "filesystem_info_result",
            "path": str,  # Absolute path
            "exists": bool,
            "item_type": "file" | "directory" | "unknown",
            "size_bytes": int,  # For files
            "size_formatted": str,  # For files
            "created": str,  # ISO timestamp
            "modified": str,  # ISO timestamp
            "item_count": int  # For directories
        }
        Or when confirmation needed:
        {
            "type": "needs_confirmation",
            "path": str,
            "operation": "info",
            "message": str,
            "suggestion": str
        }
        Or on error:
        {
            "type": "error",
            "error": str
        }

    Examples:
        filesystem_info("report.csv")
        filesystem_info("/path/to/file")
    """
    return filesystem_info_impl(path)
