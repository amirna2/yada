"""Logging configuration for YADA."""

import logging

from rich.console import Console


class RichLoggingHandler(logging.Handler):
    """Custom logging handler that outputs dimmed logs via Rich console."""

    def __init__(self, rich_console: Console, level=logging.NOTSET):
        super().__init__(level)
        self.rich_console = rich_console

    def emit(self, record: logging.LogRecord) -> None:
        """Emit a log record as dimmed text via Rich console."""
        try:
            msg = self.format(record)
            # Output dimmed log to console
            self.rich_console.print(f"[dim]{msg}[/dim]", markup=True)
        except Exception:
            self.handleError(record)


def configure_trace_logging(trace_file: str, log_level: str, console_trace: bool, theme_mode: str = "dark") -> None:
    """Configure trace logging to file and optionally console.

    Args:
        trace_file: Path to the trace log file
        log_level: Logging level (DEBUG, INFO, WARNING, ERROR)
        console_trace: Whether to also output traces to console (dimmed via Rich)
        theme_mode: Theme mode for console ("dark" or "light")
    """
    # Convert log level string to logging constant
    numeric_level = getattr(logging, log_level, logging.INFO)

    # Create formatter
    formatter = logging.Formatter('%(asctime)s - %(name)s - %(levelname)s - %(message)s')

    # Create file handler (always on) - plain text
    file_handler = logging.FileHandler(trace_file, mode='a')
    file_handler.setLevel(numeric_level)
    file_handler.setFormatter(formatter)

    # Get root logger and apply global level
    root_logger = logging.getLogger()
    root_logger.setLevel(numeric_level)
    root_logger.addHandler(file_handler)

    # Optionally add Rich-based dimmed console handler
    if console_trace:
        # Import theme here to avoid circular imports
        from ui.ui import get_console
        console = get_console(theme_mode)
        rich_handler = RichLoggingHandler(console, level=numeric_level)
        rich_handler.setFormatter(formatter)
        root_logger.addHandler(rich_handler)

    # Suppress verbose LiteLLM logging
    logging.getLogger("LiteLLM").setLevel(logging.WARNING)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)

    # Configure external module loggers with specific levels (to reduce noise)
    logging.getLogger('openai').setLevel(logging.WARNING)
    logging.getLogger('agents').setLevel(logging.WARNING)
    logging.getLogger('httpx').setLevel(logging.WARNING)
    logging.getLogger('chromadb').setLevel(logging.WARNING)
    logging.getLogger('httpcore').setLevel(logging.WARNING)

    # All internal modules (yada.*, memory.*, tools.*, utils.*) inherit global level from root
