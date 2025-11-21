#!/usr/bin/env python3
"""YADA - AI Developer Assistant entry point."""

import os
import sys

from rich.console import Console

from agent.agent import create_yada_agent
from ui.ui import start_repl
from utils.config import get_settings, ensure_yada_dir
from utils.logging_config import configure_trace_logging

console = Console()


def main() -> None:
    """Main entry point."""
    try:
        settings = get_settings()

        if not settings.is_configured:
            console.print(
                "[bold red]Error:[/bold red] Missing required configuration.\n"
                "Please ensure your config.yaml file contains:\n"
                "  - models.chat (main agent model)\n"
                "  - integrations.slack.user_token\n"
            )
            sys.exit(1)

        # Ensure .yada directory exists before any file operations
        ensure_yada_dir()

        # Configure logging before creating agent (so agent creation logs are captured)
        configure_trace_logging(
            settings.trace_file,
            settings.log_level,
            settings.console_trace,
            settings.theme_mode
        )

        agent = create_yada_agent(settings)

        start_repl(agent, settings)

    except KeyboardInterrupt:
        console.print("\n[dim]Interrupted. Goodbye![/dim]")
        sys.exit(0)
    except Exception as e:
        console.print("\n[bold red]Fatal error:[/bold red] ", end="")
        console.print(str(e), markup=False)
        console.print()
        try:
            if settings.log_level == "DEBUG":
                import traceback

                traceback.print_exc()
        except NameError:
            pass
        sys.exit(1)


if __name__ == "__main__":
    main()
