"""Shell command execution tool for YADA.

Provides ShellTool integration with the OpenAI Agents SDK (GPT-5+),
allowing the LLM to execute shell commands like find, grep, etc.
"""

import asyncio
import logging
import os
from pathlib import Path
from typing import Optional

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


# Create the ShellTool instance for GPT-5+ models
shell_tool = ShellTool(executor=ShellExecutor())
