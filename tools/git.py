"""Git tools for YADA.

Provides git-related tools for code archaeology and history analysis.
"""

import logging
import subprocess
from pathlib import Path

from agents import function_tool
from tools.base import ToolResponse
from utils.performance import timing

logger = logging.getLogger(__name__)


def code_lineage_impl(file_path: str, line_number: int) -> str:
    """Implementation of code lineage retrieval.

    Combines git blame and git show to provide comprehensive historical
    context for a specific line of code.

    Args:
        file_path: Path to the file (absolute or relative)
        line_number: Line number to investigate (1-indexed)

    Returns:
        JSON string with lineage information
    """
    with timing() as timer:
        try:
            # Validate file path
            path = Path(file_path).resolve()
            if not path.exists():
                return ToolResponse.error(
                    tool_name="code_lineage",
                    error=f"File not found: {file_path}",
                    duration_ms=timer.elapsed_ms()
                ).to_json()

            if not path.is_file():
                return ToolResponse.error(
                    tool_name="code_lineage",
                    error=f"Not a file: {file_path}",
                    duration_ms=timer.elapsed_ms()
                ).to_json()

            # Validate line number
            if line_number < 1:
                return ToolResponse.error(
                    tool_name="code_lineage",
                    error=f"Line number must be >= 1, got {line_number}",
                    duration_ms=timer.elapsed_ms()
                ).to_json()

            # Check if in git repo
            git_check = subprocess.run(
                ["git", "rev-parse", "--git-dir"],
                cwd=path.parent,
                capture_output=True,
                text=True
            )
            if git_check.returncode != 0:
                return ToolResponse.error(
                    tool_name="code_lineage",
                    error=f"Not a git repository: {path.parent}",
                    duration_ms=timer.elapsed_ms()
                ).to_json()

            # Run git blame for specific line (porcelain format for parsing)
            blame_result = subprocess.run(
                ["git", "blame", "-L", f"{line_number},{line_number}",
                 "--porcelain", str(path)],
                cwd=path.parent,
                capture_output=True,
                text=True
            )

            if blame_result.returncode != 0:
                error_msg = blame_result.stderr.strip()
                if "no such path" in error_msg.lower():
                    return ToolResponse.error(
                        tool_name="code_lineage",
                        error=f"File not tracked by git: {file_path}",
                        duration_ms=timer.elapsed_ms()
                    ).to_json()
                if "invalid line" in error_msg.lower() or not blame_result.stdout:
                    return ToolResponse.error(
                        tool_name="code_lineage",
                        error=f"Line {line_number} out of range for {file_path}",
                        duration_ms=timer.elapsed_ms()
                    ).to_json()
                return ToolResponse.error(
                    tool_name="code_lineage",
                    error=f"git blame failed: {error_msg}",
                    duration_ms=timer.elapsed_ms()
                ).to_json()

            # Check for empty output (line out of range)
            if not blame_result.stdout.strip():
                return ToolResponse.error(
                    tool_name="code_lineage",
                    error=f"Line {line_number} out of range for {file_path}",
                    duration_ms=timer.elapsed_ms()
                ).to_json()

            # Parse porcelain output
            blame_lines = blame_result.stdout.strip().split('\n')
            commit_hash = blame_lines[0].split()[0]

            # Get line content from blame output (line starting with tab)
            line_content = ""
            for line in blame_lines:
                if line.startswith('\t'):
                    line_content = line[1:]  # Remove leading tab
                    break

            # Check for uncommitted changes (all zeros)
            if commit_hash.startswith('0' * 8):
                return ToolResponse.success(
                    tool_name="code_lineage",
                    data={
                        "file_path": str(path),
                        "line_number": line_number,
                        "line_content": line_content,
                        "commit_hash": None,
                        "uncommitted": True,
                        "author": None,
                        "author_date": None,
                        "committer": None,
                        "committer_date": None,
                        "commit_subject": None,
                        "commit_body": None,
                    },
                    message=f"Line {line_number} contains uncommitted changes",
                    duration_ms=timer.elapsed_ms(),
                    result_type="code_lineage_result"
                ).to_json()

            # Get full commit details (no diff, just metadata)
            show_result = subprocess.run(
                ["git", "show", commit_hash,
                 "--format=fuller", "--no-patch"],
                cwd=path.parent,
                capture_output=True,
                text=True
            )

            if show_result.returncode != 0:
                return ToolResponse.error(
                    tool_name="code_lineage",
                    error=f"git show failed: {show_result.stderr.strip()}",
                    duration_ms=timer.elapsed_ms()
                ).to_json()

            # Parse git show output
            show_output = show_result.stdout.strip()
            author = None
            author_date = None
            committer = None
            committer_date = None
            commit_subject = None
            commit_body_lines = []
            in_body = False

            for line in show_output.split('\n'):
                if line.startswith('Author:'):
                    author = line[7:].strip()
                elif line.startswith('AuthorDate:'):
                    author_date = line[11:].strip()
                elif line.startswith('Commit:'):
                    committer = line[7:].strip()
                elif line.startswith('CommitDate:'):
                    committer_date = line[11:].strip()
                elif line.startswith('    '):
                    # Commit message (indented by 4 spaces)
                    msg_line = line[4:]
                    if commit_subject is None:
                        commit_subject = msg_line
                        in_body = True
                    elif in_body:
                        commit_body_lines.append(msg_line)

            commit_body = '\n'.join(commit_body_lines).strip()

            return ToolResponse.success(
                tool_name="code_lineage",
                data={
                    "file_path": str(path),
                    "line_number": line_number,
                    "line_content": line_content,
                    "commit_hash": commit_hash,
                    "uncommitted": False,
                    "author": author,
                    "author_date": author_date,
                    "committer": committer,
                    "committer_date": committer_date,
                    "commit_subject": commit_subject,
                    "commit_body": commit_body if commit_body else None,
                },
                message=f"Retrieved lineage for {path.name}:{line_number}",
                duration_ms=timer.elapsed_ms(),
                result_type="code_lineage_result"
            ).to_json()

        except Exception as e:
            logger.error(f"code_lineage failed: {e}", exc_info=True)
            return ToolResponse.error(
                tool_name="code_lineage",
                error=str(e),
                duration_ms=timer.elapsed_ms()
            ).to_json()


@function_tool
def code_lineage(file_path: str, line_number: int) -> str:
    """Get historical context for a specific line of code.

    This tool reveals who last modified a line, when they did it, and the
    full commit message explaining why that change was made. Useful for:
    - Understanding the rationale behind specific code
    - Root cause analysis and debugging
    - Software archaeology and code history exploration
    - Identifying the author for follow-up questions

    Args:
        file_path: Path to the file (absolute or relative to working directory)
        line_number: The line number to investigate (1-indexed)

    Returns:
        JSON with commit hash, author, date, and full commit message.
        If the line has uncommitted changes, returns uncommitted=True.
    """
    return code_lineage_impl(file_path, line_number)
