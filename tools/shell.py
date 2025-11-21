"""Shell command execution tool for YADA.

Provides ShellTool integration with the OpenAI Agents SDK (GPT-5+),
allowing the LLM to execute shell commands like find, grep, etc.

Also provides bash_execute, a custom function tool that works with all models.
"""

import asyncio
import logging
import os
from pathlib import Path
from typing import Optional

from agents import function_tool
from agents.tool import (
    ShellCommandRequest,
    ShellResult,
    ShellTool,
    ShellCommandOutput,
    ShellCallOutcome,
)

from utils.config import YADA_WORKSPACE

logger = logging.getLogger(__name__)


# Safety: Patterns that should not be allowed in commands
DANGEROUS_PATTERNS = [
    "rm -rf /",
    "rm -fr /",
    "mkfs",
    "dd if=",
    "fdisk",
    "shutdown",
    "reboot",
    "halt",
    "poweroff",
    "init 0",
    ":(){:|:&};:",  # fork bomb
    "> /dev/sd",  # writing to raw disk
]


def _is_dangerous_command(command: str) -> bool:
    """Check if command contains dangerous patterns.

    Args:
        command: Command string to check

    Returns:
        True if command should be blocked
    """
    if not command:
        return False

    cmd_lower = command.lower().strip()

    # Check against dangerous patterns
    for pattern in DANGEROUS_PATTERNS:
        if pattern.lower() in cmd_lower:
            return True

    return False


class ShellExecutor:
    """Shell executor for YADA following OpenAI Cookbook best practices.

    - Runs commands in current working directory (no workspace restriction)
    - Captures stdout/stderr asynchronously
    - Enforces timeout from action.timeout_ms (default: 30s)
    - Returns ShellResult with ShellCommandOutput entries
    """

    def __init__(self, cwd: Optional[Path] = None):
        # Use current working directory if not specified
        # This allows commands to access the full filesystem
        self.cwd = Path(cwd) if cwd else Path.cwd()

    async def __call__(self, request: ShellCommandRequest) -> ShellResult:
        """Execute shell commands asynchronously.

        Args:
            request: Shell command request from the agent

        Returns:
            ShellResult with output for each command
        """
        action = request.data.action
        commands = action.commands
        timeout_ms = action.timeout_ms
        max_output_length = action.max_output_length

        logger.info(f"Shell executor called with {len(commands)} command(s), timeout={timeout_ms}ms")
        for i, cmd in enumerate(commands):
            logger.info(f"  Command {i+1}: {cmd}")

        outputs: list[ShellCommandOutput] = []

        # Default timeout: 30 seconds
        DEFAULT_TIMEOUT_MS = 30000
        timeout_seconds = (timeout_ms or DEFAULT_TIMEOUT_MS) / 1000.0

        if not timeout_ms:
            logger.info(f"No timeout specified, using default: {DEFAULT_TIMEOUT_MS}ms")

        for command in commands:
            # Safety check
            if _is_dangerous_command(command):
                logger.warning(f"Blocked dangerous command: {command}")
                outputs.append(
                    ShellCommandOutput(
                        command=command,
                        stdout="",
                        stderr="Command blocked for safety reasons (contains dangerous patterns)",
                        outcome=ShellCallOutcome(type="exit", exit_code=1),
                    )
                )
                continue

            # Execute command asynchronously
            logger.info(f"Executing: {command} (timeout: {timeout_seconds}s)")

            try:
                proc = await asyncio.create_subprocess_shell(
                    command,
                    cwd=self.cwd,
                    env=os.environ.copy(),
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                )

                timed_out = False
                try:
                    stdout_bytes, stderr_bytes = await asyncio.wait_for(
                        proc.communicate(),
                        timeout=timeout_seconds,
                    )
                except asyncio.TimeoutError:
                    logger.warning(f"Command timed out: {command}")
                    proc.kill()
                    stdout_bytes, stderr_bytes = await proc.communicate()
                    timed_out = True

                # Decode output
                stdout = stdout_bytes.decode("utf-8", errors="ignore")
                stderr = stderr_bytes.decode("utf-8", errors="ignore")

                # Truncate if needed (default: 50KB per output)
                effective_max_length = max_output_length or 50000
                if len(stdout) > effective_max_length:
                    stdout = stdout[:effective_max_length] + "\n... (output truncated)"
                    logger.info(f"Truncated stdout to {effective_max_length} chars")
                if len(stderr) > effective_max_length:
                    stderr = stderr[:effective_max_length] + "\n... (output truncated)"
                    logger.info(f"Truncated stderr to {effective_max_length} chars")

                outcome = ShellCallOutcome(
                    type="timeout" if timed_out else "exit",
                    exit_code=proc.returncode if not timed_out else None,
                )

                logger.info(f"Command completed: exit_code={outcome.exit_code}, type={outcome.type}")

                outputs.append(
                    ShellCommandOutput(
                        command=command,
                        stdout=stdout,
                        stderr=stderr,
                        outcome=outcome,
                    )
                )

                # Stop on timeout
                if timed_out:
                    break

            except Exception as e:
                logger.error(f"Failed to execute command: {command}", exc_info=True)
                outputs.append(
                    ShellCommandOutput(
                        command=command,
                        stdout="",
                        stderr=f"Failed to execute: {str(e)}",
                        outcome=ShellCallOutcome(type="exit", exit_code=1),
                    )
                )

        return ShellResult(
            output=outputs,
            provider_data={"working_directory": str(self.cwd)},
        )


def bash_execute_impl(
    command: str,
    working_dir: str = ".",
    timeout_ms: int = 30000
) -> str:
    """Implementation of bash command execution.

    This is a custom implementation that works with all models (not just GPT-5+).
    Uses the same safety checks as ShellTool (DANGEROUS_PATTERNS).

    Args:
        command: Shell command to execute
        working_dir: Working directory for command execution (default: current directory)
        timeout_ms: Timeout in milliseconds (default: 30000ms = 30s)

    Returns:
        JSON string with execution results:
        {
            "type": "success" | "error",
            "command": str,
            "stdout": str,
            "stderr": str,
            "exit_code": int,
            "working_directory": str,
            "timed_out": bool
        }
    """
    import json
    import subprocess

    try:
        # Safety check
        if _is_dangerous_command(command):
            logger.warning(f"Blocked dangerous command: {command}")
            return json.dumps({
                "type": "error",
                "command": command,
                "stdout": "",
                "stderr": "Command blocked for safety reasons (contains dangerous patterns)",
                "exit_code": 1,
                "working_directory": working_dir,
                "timed_out": False
            })

        # Validate working directory
        work_path = Path(working_dir).resolve()
        if not work_path.exists():
            return json.dumps({
                "type": "error",
                "command": command,
                "stdout": "",
                "stderr": f"Working directory does not exist: {working_dir}",
                "exit_code": 1,
                "working_directory": str(work_path),
                "timed_out": False
            })

        if not work_path.is_dir():
            return json.dumps({
                "type": "error",
                "command": command,
                "stdout": "",
                "stderr": f"Working directory is not a directory: {working_dir}",
                "exit_code": 1,
                "working_directory": str(work_path),
                "timed_out": False
            })

        # Execute command with timeout
        timeout_seconds = timeout_ms / 1000.0
        logger.info(f"Executing bash command: {command} (timeout: {timeout_seconds}s, cwd: {work_path})")

        timed_out = False
        try:
            result = subprocess.run(
                command,
                shell=True,
                cwd=work_path,
                env=os.environ.copy(),
                capture_output=True,
                text=True,
                timeout=timeout_seconds
            )
            stdout = result.stdout
            stderr = result.stderr
            exit_code = result.returncode

        except subprocess.TimeoutExpired as e:
            logger.warning(f"Command timed out after {timeout_seconds}s: {command}")
            timed_out = True
            stdout = e.stdout.decode("utf-8", errors="ignore") if e.stdout else ""
            stderr = e.stderr.decode("utf-8", errors="ignore") if e.stderr else ""
            stderr += f"\n\nCommand timed out after {timeout_seconds}s"
            exit_code = 124  # Standard timeout exit code

        # Truncate output if too large (50KB max)
        MAX_OUTPUT_LENGTH = 50000
        if len(stdout) > MAX_OUTPUT_LENGTH:
            stdout = stdout[:MAX_OUTPUT_LENGTH] + "\n... (output truncated)"
            logger.info(f"Truncated stdout to {MAX_OUTPUT_LENGTH} chars")
        if len(stderr) > MAX_OUTPUT_LENGTH:
            stderr = stderr[:MAX_OUTPUT_LENGTH] + "\n... (output truncated)"
            logger.info(f"Truncated stderr to {MAX_OUTPUT_LENGTH} chars")

        logger.info(f"Command completed: exit_code={exit_code}, timed_out={timed_out}")

        return json.dumps({
            "type": "success",
            "command": command,
            "stdout": stdout,
            "stderr": stderr,
            "exit_code": exit_code,
            "working_directory": str(work_path),
            "timed_out": timed_out
        })

    except Exception as e:
        logger.error(f"Failed to execute bash command: {command}", exc_info=True)
        return json.dumps({
            "type": "error",
            "command": command,
            "stdout": "",
            "stderr": f"Failed to execute: {str(e)}",
            "exit_code": 1,
            "working_directory": working_dir,
            "timed_out": False
        })


@function_tool
def bash_execute(
    command: str,
    working_dir: str = ".",
    timeout_ms: int = 30000
) -> str:
    """Execute a bash shell command.

    This tool allows you to run shell commands for system operations, git commands,
    process management, and other terminal tasks. Works with all LLM models.

    Use this for:
    - Git operations (status, log, diff, etc.)
    - System information (df, ps, uptime, etc.)
    - Process management (kill, pkill, etc.)
    - Package management (pip, npm, etc.)
    - Build commands (make, npm run, etc.)

    DO NOT use this for:
    - Searching file contents (use code_search instead)
    - Finding files by pattern (use file_find instead)
    - Reading files (use filesystem_read instead)

    Safety: Commands containing dangerous patterns (rm -rf /, mkfs, dd, etc.)
    will be automatically blocked.

    Args:
        command: The shell command to execute (e.g., "git status", "ps aux | grep python")
        working_dir: Working directory for command execution (default: current directory)
        timeout_ms: Timeout in milliseconds (default: 30000ms = 30 seconds)

    Returns:
        JSON string with execution results including stdout, stderr, exit_code, and metadata.
        Example: {"type": "success", "stdout": "...", "stderr": "...", "exit_code": 0}
    """
    return bash_execute_impl(command, working_dir, timeout_ms)


# Create the ShellTool instance for GPT-5+ models
shell_tool = ShellTool(executor=ShellExecutor())
