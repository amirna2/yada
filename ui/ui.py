"""REPL interface using Prompt Toolkit and Rich."""

import asyncio
import base64
import logging
import os
import re
import time
import json
from importlib.metadata import version
from pathlib import Path

from agents import Agent, Runner, RunConfig
from agents.exceptions import MaxTurnsExceeded
from agents.memory import SQLiteSession
from prompt_toolkit import PromptSession
from prompt_toolkit.application.current import get_app_session
from prompt_toolkit.history import FileHistory
from prompt_toolkit.key_binding import KeyBindings
from prompt_toolkit.styles import Style as PromptStyle
from prompt_toolkit.cursor_shapes import CursorShape
from prompt_toolkit.shortcuts import CompleteStyle
from rich.console import Console
from rich.live import Live
from rich.markdown import Markdown
from rich.spinner import Spinner
from rich.theme import Theme

from memory.indexer import index_tool_results, index_agent_response
from memory.vector_memory import VectorMemory
from tools.status import get_tool_status
from utils.config import Settings, YADA_HISTORY_FILE, YADA_SESSIONS_DB, YADA_SESSION_VERSION, get_settings
from utils.metrics_storage import MetricsStorage
from utils.performance import QueryMetrics
from utils.query_summarizer import summarize_query
from utils.session_usage import SessionUsageTracker

# Dark theme (for dark terminals/backgrounds)
dark_theme = Theme({
    "info": "bold bright_blue",
    "success": "bold bright_cyan",
    "warning": "bold bright_yellow",
    "error": "bold bright_magenta",
    "dim": "dim white",
    "highlight": "bold bright_white on blue",
    # Brighten markdown text for better readability
    "markdown.text": "bright_white",
    "markdown.paragraph": "bright_white",
    "markdown.h1": "bold bright_cyan",
    "markdown.h2": "bold bright_blue",
    "markdown.h3": "bold bright_yellow",
    "markdown.code": "bright_magenta",
    "markdown.code_block": "bright_cyan",
    "markdown.link": "bright_blue underline",
    "markdown.strong": "bold bright_white",
    "markdown.em": "italic bright_white",
    "markdown.item.bullet": "bright_cyan",
    "markdown.item": "bright_white",
})

# Light theme (for light terminals/backgrounds)
light_theme = Theme({
    "info": "bold blue",
    "success": "bold cyan",
    "warning": "bold yellow",
    "error": "bold magenta",
    "dim": "dim black",
    "highlight": "bold black on cyan",
    # Darken markdown text for better readability on light backgrounds
    "markdown.text": "black",
    "markdown.paragraph": "black",
    "markdown.h1": "bold cyan",
    "markdown.h2": "bold blue",
    "markdown.h3": "bold yellow",
    "markdown.code": "magenta",
    "markdown.code_block": "cyan",
    "markdown.link": "blue underline",
    "markdown.strong": "bold black",
    "markdown.em": "italic black",
    "markdown.item.bullet": "cyan",
    "markdown.item": "black",
})

# Global console instance (will be initialized in start_repl)
console = None

# Known REPL commands (for distinguishing from file paths)
KNOWN_COMMANDS = {"/help", "/exit", "/quit", "/clear", "/model", "/stats", "/usage"}

# Current model for the session (will be initialized in start_repl)
# Stores the LitellmModel instance (not just the model name string)
current_model = None

# Session usage tracker (will be initialized in start_repl)
session_usage_tracker = None

# Supported image file extensions
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp", ".tiff", ".tif"}


def extract_file_path(user_input: str) -> tuple[Path | None, str]:
    r"""Extract file path from user input.

    Handles escaped spaces from terminal drag-and-drop.
    Terminal drag-and-drop produces: /Users/foo\ bar/file.png
    We split on unescaped whitespace and unescape the spaces.

    Args:
        user_input: The user's input string

    Returns:
        Tuple of (Path object or None, remaining query text)
    """
    # Split on whitespace that is NOT preceded by backslash
    # This handles: /Users/foo\ bar/file.png here's text
    # Result: ["/Users/foo\ bar/file.png", "here's", "text"]
    tokens = re.split(r'(?<!\\)\s+', user_input)

    # Unescape backslash-spaces in each token
    tokens = [t.replace('\\ ', ' ') for t in tokens]

    # Check each token - is it a valid file?
    for i, token in enumerate(tokens):
        try:
            path = Path(token).expanduser()
            if path.exists() and path.is_file():
                # Build remaining query (everything except this token)
                remaining_tokens = tokens[:i] + tokens[i+1:]
                return path, " ".join(remaining_tokens)
        except Exception:
            continue

    return None, user_input


def get_image_mime_type(file_path: Path) -> str:
    """Get MIME type for an image file based on extension.

    Args:
        file_path: Path to the image file

    Returns:
        MIME type string (e.g., "image/png")
    """
    extension = file_path.suffix.lower()
    mime_types = {
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".gif": "image/gif",
        ".bmp": "image/bmp",
        ".webp": "image/webp",
        ".tiff": "image/tiff",
        ".tif": "image/tiff",
    }
    return mime_types.get(extension, "image/png")


def read_image_file(file_path: Path) -> dict:
    """Read an image file and return it in a format suitable for the OpenAI API.

    Args:
        file_path: Path to the image file

    Returns:
        Dictionary with image data and metadata

    Raises:
        ValueError: If file is too large or not an image
        IOError: If file cannot be read
    """
    # Check file size (limit to 20MB for images)
    MAX_IMAGE_SIZE = 20 * 1024 * 1024
    file_size = file_path.stat().st_size

    if file_size > MAX_IMAGE_SIZE:
        raise ValueError(f"Image file too large: {file_size / (1024*1024):.1f}MB (max 20MB)")

    # Check if it's an image file
    if file_path.suffix.lower() not in IMAGE_EXTENSIONS:
        raise ValueError(f"Not a supported image format: {file_path.suffix}")

    # Read and encode the image
    with open(file_path, "rb") as f:
        image_data = f.read()

    base64_image = base64.b64encode(image_data).decode("utf-8")
    mime_type = get_image_mime_type(file_path)

    return {
        "type": "image",
        "path": str(file_path),
        "size_bytes": file_size,
        "mime_type": mime_type,
        "base64_data": base64_image,
    }


def get_console(theme_mode: str = "dark") -> Console:
    """Get a Console instance with the appropriate theme.

    Args:
        theme_mode: "dark" or "light"

    Returns:
        Console instance configured with the appropriate theme
    """
    theme = dark_theme if theme_mode == "dark" else light_theme
    return Console(theme=theme, legacy_windows=False, tab_size=4, markup=True)

MAX_TURNS = 30


def print_banner(theme_mode: str = "dark") -> None:
    """Print the YADA startup banner.

    Args:
        theme_mode: "dark" or "light" to adjust gradient direction
    """
    try:
        app_version = version("yada")
    except Exception:
        app_version = "unknown"

    # Build the banner text with grayscale gradient
    banner_text = f"YADA - Yet Another Developer Assistant ({app_version})"
    gradient_banner = ""

    # Create a grayscale gradient
    text_length = len(banner_text)
    for i, char in enumerate(banner_text):
        if theme_mode == "dark":
            # For dark mode: light to darker (200 -> 45)
            gray_value = int(200 - (i / text_length * 155))
        else:
            # For light mode: dark to lighter (60 -> 180)
            gray_value = int(60 + (i / text_length * 120))

        gradient_banner += f"[bold rgb({gray_value},{gray_value},{gray_value})]{char}[/bold rgb({gray_value},{gray_value},{gray_value})]"

    console.print(gradient_banner)
    console.print("Type /help to show help, [cyan]Enter[/cyan] for multi-line, [cyan]Esc+Enter[/cyan] to submit, [cyan]Ctrl+U[/cyan] to clear input")
    console.print()


def display_status_header(settings: Settings, memory: VectorMemory) -> None:
    """Display status header with model, workspace, and memory info.

    Args:
        settings: Application settings
        memory: Vector memory manager
    """

    # Get memory count
    try:
        collection = memory.collection
        memory_count = collection.count()
    except Exception:
        memory_count = 0

    # Build status line components
    # Extract model name from Model instance
    model_display = current_model.model if current_model else 'not set'
    status_parts = [
        f"Model: [bold cyan]{model_display}[/bold cyan]",
        f"Version: [bold cyan]0.1.0[/bold cyan]",
    ]

    # Add Slack workspace if configured
    if settings.slack_user_token:
        workspace_name = getattr(settings, 'slack_workspace_name', None) or settings.slack_username or "Connected"
        status_parts.append(f"Slack: [bold cyan]{workspace_name}[/bold cyan]")

    # Add GitHub repos if configured
    if settings.github_repos:
        if len(settings.github_repos) == 1:
            repo_name = settings.github_repos[0].split('/')[-1] if '/' in settings.github_repos[0] else settings.github_repos[0]
            status_parts.append(f"Repo: [bold cyan]{repo_name}[/bold cyan]")
        else:
            # Show count for multiple repos
            status_parts.append(f"Repos: [bold cyan]{len(settings.github_repos)}[/bold cyan]")

    # Add memory count
    memory_text = f"{memory_count:,}" if memory_count > 0 else "empty"
    status_parts.append(f"Memory: [bold cyan]{memory_text}[/bold cyan]")

    # Print status line
    console.print(" | ".join(status_parts))

    # Print working directory
    cwd = os.getcwd()
    console.print(f"[dim]Working Directory: {cwd}[/dim]")
    console.print()


def get_contextual_hint(session: SQLiteSession, memory: VectorMemory, settings: Settings) -> str:
    """Generate a contextual hint based on current state.

    Args:
        session: SQLite session for conversation history
        memory: Vector memory manager
        settings: Application settings

    Returns:
        A helpful hint string appropriate to the current context
    """
    # Check if session has history
    has_session_history = False
    try:
        history = session.load()
        has_session_history = len(history) > 0
    except Exception:
        pass

    # Check memory count
    memory_count = 0
    try:
        collection = memory.collection
        memory_count = collection.count()
    except Exception:
        pass

    # Generate contextual hint
    if has_session_history:
        return "Continue your conversation or ask a new question"
    elif memory_count > 0:
        if settings.slack_user_token and settings.github_repos:
            return 'Try: "search for messages about X" or "show me recent GitHub activity"'
        elif settings.slack_user_token:
            return 'Try: "search for messages about X" or "what did @user say about Y?"'
        elif settings.github_repos:
            return 'Try: "show me recent commits" or "search for open issues"'
        else:
            return 'Ask me anything - type /help for commands'
    else:
        # Empty memory, suggest what the agent can do
        if settings.slack_user_token:
            return 'Try: "what are the latest messages in #engineering?"'
        elif settings.github_repos:
            return 'Try: "show me recent pull requests"'
        else:
            return 'Ask me anything - type /help for commands'






def print_help() -> None:
    """Print help information."""
    console.print()
    console.print("[cyan]" + "-" * 80 + "[/cyan]")
    console.print("[bold cyan]Help[/bold cyan]")
    console.print("[cyan]" + "-" * 80 + "[/cyan]")
    console.print()
    console.print("[bold]Available Commands:[/bold]")
    console.print()
    console.print("  [cyan]/help[/cyan]          Show this help message")
    console.print("  [cyan]/exit[/cyan]          Exit YADA (or press Ctrl+D)")
    console.print("  [cyan]/clear[/cyan]         Clear the screen")
    console.print("  [cyan]/usage[/cyan]         Show session token usage statistics")
    console.print("  [cyan]/stats[/cyan]              Show performance metrics summary")
    console.print("  [cyan]/stats slow[/cyan]         Show slowest queries")
    console.print("  [cyan]/stats tools[/cyan]        Show tool performance stats")
    console.print("  [cyan]/stats errors[/cyan]       Show error statistics")
    console.print("  [cyan]/stats detail <ID>[/cyan]  Show full details for a query")
    console.print()
    console.print("[bold]File Support:[/bold]")
    console.print()
    console.print("  • Drag and drop files directly into the prompt")
    console.print("  • Supported images: PNG, JPG, GIF, BMP, WebP, TIFF")
    console.print("  • Text files can be analyzed using filesystem tools")
    console.print()
    console.print("[bold]Example Queries:[/bold]")
    console.print()
    console.print("  • What's the latest conversation in #eng-ai?")
    console.print("  • Search GitHub for open issues about authentication")
    console.print("  • Is @john available?")
    console.print("  • Show me recent activity in #general from the last 2 hours")
    console.print()
    console.print("[bold]Tips:[/bold]")
    console.print()
    console.print("  • Use natural language - YADA understands context")
    console.print("  • Press ↑/↓ to navigate command history")
    console.print("  • Press [cyan]Enter[/cyan] to add new lines")
    console.print("  • Press [cyan]Esc then Enter[/cyan] to submit your message")
    console.print("  • Press [cyan]Ctrl+U[/cyan] to clear input")
    console.print("  • Press Ctrl+C to cancel current request")
    console.print("  • Messages are streamed in real-time")
    console.print("  • YADA will retry searches if initial results are empty")
    console.print()


def get_last_message_id(session: SQLiteSession) -> int:
    """Get the ID of the last message in the session.

    This directly queries the conversation database to get the auto-incremented
    message ID that was just added by the Agents SDK.

    Args:
        session: SQLiteSession instance

    Returns:
        Message ID of the last message, or 0 if no messages exist
    """
    import sqlite3

    try:
        # Get connection to the same database
        conn = sqlite3.connect(str(session.db_path), check_same_thread=False)
        cursor = conn.execute(
            f"""
            SELECT id FROM {session.messages_table}
            WHERE session_id = ?
            ORDER BY created_at DESC
            LIMIT 1
            """,
            (session.session_id,)
        )
        row = cursor.fetchone()
        conn.close()

        if row:
            return row[0]
        return 0
    except Exception as e:
        # Log but don't fail - metrics are non-critical
        logging.getLogger('yada.repl').debug(f"Failed to get last message ID: {e}")
        return 0


async def handle_query(
    agent: Agent,
    user_input: str,
    session: SQLiteSession,
    settings: Settings,
    image_data: dict = None
) -> None:
    """Handle a user query with streaming response.

    Args:
        agent: The configured Agent instance
        user_input: The user's input text
        session: SQLite session for conversation history
        settings: Application settings
        image_data: Optional image data dictionary from read_image_file()
    """
    trace_logger = logging.getLogger('yada.repl')

    try:
        start_time = time.time()

        # Extract model name from Model instance
        model_name = current_model.model if current_model else "unknown"

        # Initialize comprehensive metrics tracking with session linkage
        metrics = QueryMetrics(
            session_id=session.session_id,
            message_id=None,  # Will be set after user message is added by Runner
            model_name=model_name
        )

        trace_logger.info(f"❓ User input: {user_input}")

        # Sliding window callback: load only recent N turns instead of all history
        async def sliding_window_callback(history, new_input):
            max_turns = 3  # Keep last 3 complete turns (user message + agent response cycles)

            if not history:
                metrics.mark_window_loaded(messages_loaded=0, total_messages=0, turns_loaded=max_turns)
                return new_input

            # Find turn boundaries by looking for user input messages
            # User messages have role="user" but type is typically empty/null
            # A complete turn: user message → reasoning → [function_calls → outputs] → assistant message
            turn_boundaries = []
            for i, item in enumerate(history):
                item_role = item.get("role")
                item_type = item.get("type")
                # User messages: role="user" and type is empty/null
                if item_role == "user" and not item_type:
                    turn_boundaries.append(i)

            if len(turn_boundaries) <= max_turns:
                # Not enough turns to truncate
                metrics.mark_window_loaded(messages_loaded=len(history), total_messages=len(history), turns_loaded=max_turns)
                trace_logger.info(f"Sliding window: {len(history)}/{len(history)} messages loaded (all history)")
                return history + new_input

            # Keep items from the last max_turns user messages onward
            cutoff_index = turn_boundaries[-(max_turns)]
            recent_window = history[cutoff_index:]

            metrics.mark_window_loaded(messages_loaded=len(recent_window), total_messages=len(history), turns_loaded=max_turns)
            trace_logger.info(f"Sliding window: {len(recent_window)}/{len(history)} messages loaded ({max_turns} turns)")
            return recent_window + new_input

        # Configure RunConfig with sliding window callback
        run_config = RunConfig(model=current_model, session_input_callback=sliding_window_callback)

        # Mark when runner starts (for planner timing breakdown)
        metrics.mark_runner_started()

        # Construct input with image support if image_data is provided
        if image_data:
            # Use Agents SDK proper format
            # https://github.com/openai/openai-python/blob/main/src/openai/types/responses/
            agent_input = [{
                "type": "message",
                "role": "user",
                "content": [
                    {
                        "type": "input_text",
                        "text": user_input
                    },
                    {
                        "type": "input_image",
                        "detail": "auto",
                        "image_url": f"data:{image_data['mime_type']};base64,{image_data['base64_data']}"
                    }
                ]
            }]
            trace_logger.info(f"Sending query with image attachment: {image_data['path']}")
        else:
            agent_input = user_input


        result = Runner.run_streamed(agent, input=agent_input, session=session, run_config=run_config, max_turns=MAX_TURNS)

        tool_calls_shown = set()
        response_buffer = ""
        tool_result_items = []  # Collect tool results for indexing
        message_id_captured = False  # Track if we've captured the message ID

        # Show spinner initially
        with Live(Spinner("dots", text="[dim]Working...[/dim]"), console=console) as live:

            async for event in result.stream_events():
                # Capture message ID on first event (user message has been added by now)
                if not message_id_captured:
                    metrics.message_id = get_last_message_id(session)
                    message_id_captured = True

                if event.type == "run_item_stream_event":
                    item = event.item
                    trace_logger.debug(f"Run item: type={item.type}")

                    if item.type == "tool_call_item":
                        # Handle different tool call types
                        # ResponseFunctionToolCall has .name, but ResponseFunctionShellToolCall has .type
                        if hasattr(item.raw_item, 'name'):
                            tool_name = item.raw_item.name
                        else:
                            # Shell and other calls use type field
                            tool_name = getattr(item.raw_item, 'type', 'unknown')
                        tool_args = getattr(item.raw_item, 'arguments', '')

                        if tool_name not in tool_calls_shown:
                            # Mark tool start for metrics tracking
                            metrics.mark_tool_start(tool_name)

                            trace_logger.info(f"Tool call: {tool_name}")
                            trace_logger.info(f"Tool arguments: {tool_args}")
                            status_msg = get_tool_status(tool_name)
                            live.update(Spinner("dots", text=f"[dim]{status_msg}[/dim]"))
                            tool_calls_shown.add(tool_name)

                    elif item.type == "tool_call_output_item":
                        tool_call_id = getattr(item.raw_item, 'tool_call_id', 'unknown')
                        # Use item.output (the actual tool return value) instead of raw_item.content
                        result_content = item.output if hasattr(item, 'output') else getattr(item.raw_item, 'content', '')
                        trace_logger.debug(f"Tool result [{tool_call_id}]: {result_content[:500]}...")

                        # Parse and log metrics from tool response (logs only, no terminal clutter)
                        try:

                            result_data = json.loads(result_content)

                            # Extract metrics for structured tracking
                            duration_ms = result_data.get('duration_ms')
                            tool_name = result_data.get('tool', 'unknown')

                            # Extract result count (could be in different places depending on tool)
                            result_count = None
                            if 'data' in result_data:
                                data = result_data['data']
                                # Try common keys for result count
                                if isinstance(data, dict):
                                    result_count = (
                                        data.get('total_results') or
                                        len(data.get('results', [])) or
                                        len(data.get('messages', [])) or
                                        len(data.get('issues', []))
                                    )

                            # Extract top relevance score if available
                            top_relevance = None
                            if 'data' in result_data and isinstance(result_data['data'], dict):
                                results = result_data['data'].get('results', [])
                                if results and isinstance(results, list) and len(results) > 0:
                                    first_result = results[0]
                                    if isinstance(first_result, dict):
                                        top_relevance = first_result.get('relevance_score')

                            # Mark tool end with extracted metrics
                            metrics.mark_tool_end(
                                duration_ms=duration_ms,
                                result_count=result_count,
                                top_relevance=top_relevance
                            )

                            # Log performance metrics to trace file for analysis
                            if duration_ms is not None:
                                trace_logger.info(f"Tool '{tool_name}' completed in {duration_ms}ms")
                            else:
                                trace_logger.debug(f"No duration_ms in result: {result_data.keys()}")

                            # Log truncation info for debugging
                            if result_data.get('truncated'):
                                returned = result_data.get('data', {}).get('returned_count', '?')
                                total = result_data.get('total_count', '?')
                                trace_logger.info(f"Results truncated: showing {returned} of {total}")
                        except (json.JSONDecodeError, KeyError, TypeError) as e:
                            # Not all tools return JSON or have metrics
                            trace_logger.debug(f"Failed to parse tool metrics: {e}")
                            # Still mark tool end even if we couldn't parse metrics
                            metrics.mark_tool_end()

                        # Collect for indexing
                        tool_result_items.append(item)

                    elif item.type == "message_output_item":
                        # Extract text from ResponseOutputMessage content list
                        role = getattr(item.raw_item, 'role', 'unknown')
                        content_parts = getattr(item.raw_item, 'content', [])
                        if role == 'assistant' and content_parts:
                            # content is a list of ResponseOutputText objects
                            text_parts = [part.text for part in content_parts if hasattr(part, 'text')]
                            content = ''.join(text_parts)
                            if content:
                                trace_logger.debug(f"Assistant message: {content[:200]}...")
                                response_buffer = content
                                if content.strip():
                                    live.update(Markdown(content))
                    elif item.type == "reasoning_item":
                        # Reasoning items contain model thinking - skip for now
                        trace_logger.debug(f"Skipping reasoning item")
                    else:
                        trace_logger.warning(f"Unhandled run item type: {item.type}")

                # Check for text delta events for incremental updates
                elif event.type == "text_delta":
                    delta_text = getattr(event, 'delta', '')
                    response_buffer += delta_text
                    if response_buffer.strip():
                        live.update(Markdown(response_buffer))

        final_output = result.final_output

        # Mark query as complete and log structured metrics summary
        metrics.mark_complete(status="ok")
        trace_logger.info(f"✅ Done! ({time.time() - start_time:.2f}s)")

        # Generate query summary using LLM (async, non-blocking, post-processing)
        summarization_start = time.time()
        try:
            summary = await summarize_query(user_input, settings)
            metrics.query_summary = summary
            summarization_duration = int((time.time() - summarization_start) * 1000)
            metrics.set_summarization_time(summarization_duration)
            trace_logger.info(f"Generated query summary: {summary} ({summarization_duration}ms)")
        except Exception as e:
            # Fallback to truncation if summarization fails
            summarization_duration = int((time.time() - summarization_start) * 1000)
            metrics.set_summarization_time(summarization_duration)
            trace_logger.warning(f"Query summarization failed: {e}, using truncation")
            metrics.query_summary = user_input[:80].strip()

        # Log structured performance summary (WARN level if slow, INFO otherwise)
        log_level = logging.WARNING if metrics.should_alert() else logging.INFO
        trace_logger.log(log_level, f"Performance metrics: {metrics.to_json()}")

        # Persist metrics to database (non-blocking, fail gracefully)
        try:
            metrics_storage = MetricsStorage(db_path=settings.metrics_db_path)
            metrics_storage.save(metrics)
            trace_logger.debug(f"Metrics saved to database: {metrics.query_id}")
        except Exception as e:
            # Don't fail the query if metrics storage fails
            trace_logger.warning(f"Failed to save metrics to database: {e}")

        # Index new content in background (after agent completes)
        try:
            vector_memory = VectorMemory()
            trace_logger.debug(f"Processing {len(tool_result_items)} tool result items for indexing")

            if tool_result_items:
                # Convert items to dicts for indexer
                tool_results_dicts = []
                for idx, item in enumerate(tool_result_items):
                    # ToolCallOutputItem has an 'output' attribute containing the tool's return value
                    if hasattr(item, 'output'):
                        output = item.output
                        # Tools return strings (JSON), so we can use them directly
                        if isinstance(output, str):
                            tool_results_dicts.append({"output": output})
                        else:
                            trace_logger.warning(f"Item {idx}: output is not a string: {type(output)}")
                    else:
                        trace_logger.warning(f"Item {idx}: no output attribute")

                trace_logger.debug(f"Extracted {len(tool_results_dicts)} tool results from {len(tool_result_items)} items")

                if tool_results_dicts:
                    stats = index_tool_results(vector_memory, tool_results_dicts)
                    if stats["indexed"] > 0:
                        trace_logger.info(f"Indexed {stats['indexed']} new items into memory")
                    if stats["duplicates"] > 0:
                        trace_logger.debug(f"Skipped {stats['duplicates']} duplicates")

            # Index agent response if substantive
            if isinstance(final_output, str) and final_output.strip():
                indexed = index_agent_response(
                    vector_memory,
                    final_output,
                    session_id=session.session_id,
                    message_id=metrics.message_id
                )
                if indexed:
                    trace_logger.info(f"Indexed agent response into memory")

            # Index user query
            # DISABLED: User queries pollute search results with no value
            # index_user_query(vector_memory, user_input, session_id="default")

        except Exception as e:
            trace_logger.warning(f"Error indexing new content: {e}")

        # Show final output if not already displayed via streaming
        if isinstance(final_output, str) and final_output.strip():
            if final_output != response_buffer:
                console.print()
                console.print(Markdown(final_output))

        elapsed = time.time() - start_time

        # Display timing and token usage
        console.print()
        if hasattr(result, 'context_wrapper') and hasattr(result.context_wrapper, 'usage'):
            usage = result.context_wrapper.usage

            # Calculate total cached tokens across all requests
            cached_tokens = 0
            if usage.request_usage_entries:
                for entry in usage.request_usage_entries:
                    if hasattr(entry.input_tokens_details, 'cached_tokens') and entry.input_tokens_details.cached_tokens:
                        cached_tokens += entry.input_tokens_details.cached_tokens

            # Update session usage tracker
            if session_usage_tracker:
                session_usage_tracker.add_usage(
                    input_tokens=usage.input_tokens,
                    output_tokens=usage.output_tokens,
                    requests=usage.requests,
                    cached_tokens=cached_tokens
                )

            # Basic stats on same line as timing
            usage_info = f" | Tokens: {usage.input_tokens:,} in / {usage.output_tokens:,} out / {usage.total_tokens:,} total"

            # Add request count if multiple requests
            if usage.requests > 1:
                usage_info += f" ({usage.requests} requests)"

            console.print(f"[dim]Completed in {elapsed:.2f}s{usage_info}[/dim]")

            # Show per-request breakdown if multiple requests
            if usage.requests > 1 and usage.request_usage_entries:
                console.print("[dim]  Per-request breakdown:[/dim]")
                for i, entry in enumerate(usage.request_usage_entries, 1):
                    cached = entry.input_tokens_details.cached_tokens if hasattr(entry.input_tokens_details, 'cached_tokens') and entry.input_tokens_details.cached_tokens else 0
                    reasoning = entry.output_tokens_details.reasoning_tokens if hasattr(entry.output_tokens_details, 'reasoning_tokens') and entry.output_tokens_details.reasoning_tokens else 0

                    breakdown = f"[dim]    {i}. {entry.input_tokens:,} in"
                    if cached > 0:
                        breakdown += f" ({cached:,} cached)"
                    breakdown += f" / {entry.output_tokens:,} out"
                    if reasoning > 0:
                        breakdown += f" ({reasoning:,} reasoning)"
                    breakdown += f" = {entry.total_tokens:,} total[/dim]"
                    console.print(breakdown)
        else:
            console.print(f"[dim]Completed in {elapsed:.2f}s[/dim]")

        console.print()

    except KeyboardInterrupt:
        # Log metrics even for cancelled queries (if metrics was initialized)
        if 'metrics' in locals():
            metrics.mark_complete(status="cancelled")
            log_level = logging.WARNING if metrics.should_alert() else logging.INFO
            trace_logger.log(log_level, f"Query cancelled: {metrics.to_json()}")
        console.print("\n[yellow]Request cancelled.[/yellow]\n")
    except MaxTurnsExceeded:
        # Log metrics for queries that hit turn limit (if metrics was initialized)
        if 'metrics' in locals():
            metrics.mark_complete(status="max_turns", error_type="MaxTurnsExceeded", error_message=f"Hit {MAX_TURNS} turn limit")
            trace_logger.warning(f"Query hit max turns: {metrics.to_json()}")
        console.print(
            f"\n[bold yellow]Agent reached maximum turns limit ({MAX_TURNS}).[/bold yellow]\n"
            "The agent took too many steps to complete your request. This can happen when:\n"
            "  • The query is very broad or ambiguous\n"
            "  • Multiple search strategies were attempted\n"
            "  • No clear results were found\n\n"
            "Try rephrasing your query to be more specific (e.g., include specific keywords, "
            "channels, or users).\n"
        )
    except Exception as e:
        # Log metrics even for failed queries (if metrics was initialized)
        if 'metrics' in locals():
            error_type = type(e).__name__
            error_message = str(e)
            metrics.mark_complete(status="error", error_type=error_type, error_message=error_message)
            trace_logger.warning(f"Query failed: {metrics.to_json()}")
        console.print("\n[bold red]Error:[/bold red] ", end="")
        console.print(str(e), markup=False)
        console.print()
        if settings.log_level == "DEBUG":
            import traceback
            console.print(traceback.format_exc(), style="dim", markup=False)


def handle_command(command: str, settings: Settings = None, memory: VectorMemory = None) -> bool:
    """Handle special commands.

    Args:
        command: The command to handle (e.g., "/help", "/exit", "/model gpt-4o")
        settings: Application settings (optional, for /clear to redisplay header)
        memory: Vector memory manager (optional, for /clear to redisplay header)

    Returns:
        True if should exit, False otherwise
    """
    global current_model

    command_lower = command.lower().strip()
    parts = command_lower.split(maxsplit=1)
    cmd = parts[0]
    args = parts[1] if len(parts) > 1 else None

    if cmd in ["/exit", "/quit"]:
        return True
    elif cmd == "/help":
        print_help()
    elif cmd == "/clear":
        console.clear()
        # Redisplay banner and status after clearing
        if settings and memory:
            print_banner(settings.theme_mode)
            display_status_header(settings, memory)
    elif cmd == "/stats":
        # Performance metrics statistics
        from rich.table import Table

        try:
            storage = MetricsStorage(db_path=settings.metrics_db_path if settings else None)

            if args == "slow":
                # Show slowest queries
                console.print("[bold cyan]📊 Slowest Queries[/bold cyan]\n")
                queries = storage.get_slowest_queries(limit=10)

                if not queries:
                    console.print("[dim]No query data available yet.[/dim]\n")
                else:
                    table = Table(show_header=True, header_style="bold cyan")
                    table.add_column("Total", justify="right", style="yellow", width=9)
                    table.add_column("Query", style="white", overflow="fold", max_width=60)
                    table.add_column("Status", justify="center", width=6)
                    table.add_column("ID", style="dim", width=8)

                    for q in queries:
                        # Get query summary, fallback to query_id if not available
                        query_display = q.get('query_summary') or f"[Query {q['query_id']}]"

                        # Truncate to 60 chars for table display
                        if len(query_display) > 60:
                            query_display = query_display[:57] + "..."

                        table.add_row(
                            f"{q['total_ms']:,}ms",
                            query_display,
                            "✓" if q['status'] == 'ok' else "✗",
                            q['query_id']
                        )

                    console.print(table)
                    console.print(f"\n[dim]Tip: Use '/stats detail <ID>' for full query details[/dim]\n")

            elif args == "tools":
                # Show tool statistics
                console.print("[bold cyan]🔧 Tool Performance[/bold cyan]\n")
                stats = storage.get_tool_stats()

                if not stats:
                    console.print("[dim]No tool data available yet.[/dim]\n")
                else:
                    table = Table(show_header=True, header_style="bold cyan")
                    table.add_column("Tool", style="bold")
                    table.add_column("Count", justify="right")
                    table.add_column("Avg", justify="right", style="yellow")
                    table.add_column("Min", justify="right", style="green")
                    table.add_column("Max", justify="right", style="red")

                    for tool_name, tool_stats in stats.items():
                        table.add_row(
                            tool_name,
                            str(tool_stats['count']),
                            f"{tool_stats['avg_ms']:.0f}ms",
                            f"{tool_stats['min_ms']}ms",
                            f"{tool_stats['max_ms']}ms"
                        )

                    console.print(table)
                    console.print()

            elif args == "errors":
                # Show error statistics
                console.print("[bold cyan]⚠️  Error Statistics[/bold cyan]\n")
                error_rate = storage.get_error_rate()
                console.print(f"Overall error rate: [{'red' if error_rate > 10 else 'green'}]{error_rate:.1f}%[/]\n")

            elif args and args.startswith("detail "):
                # Show detailed information for a specific query
                query_id = args.split("detail ", 1)[1].strip()
                console.print(f"[bold cyan]📊 Query Details: {query_id}[/bold cyan]\n")

                # Get metrics for this query
                query = storage.get_by_query_id(query_id)
                if not query:
                    console.print(f"[yellow]No query found with ID: {query_id}[/yellow]\n")
                else:
                    # Display query summary
                    if query.get('query_summary'):
                        console.print(f"[bold]Summary:[/bold] {query['query_summary']}\n")

                    # Try to get full query text from conversation DB
                    try:
                        import sqlite3
                        conv_db_path = str(YADA_SESSIONS_DB)
                        if os.path.exists(conv_db_path) and query.get('message_id'):
                            conn = sqlite3.connect(conv_db_path)
                            cursor = conn.execute(
                                """
                                SELECT message_data FROM agent_messages
                                WHERE session_id = ? AND id = ?
                                """,
                                (query['session_id'], query['message_id'])
                            )
                            row = cursor.fetchone()
                            conn.close()

                            if row:
                                import json
                                message = json.loads(row[0])
                                if isinstance(message, dict) and 'content' in message:
                                    console.print(f"[bold]Full Query:[/bold]\n{message['content']}\n")
                    except Exception as e:
                        console.print(f"[dim]Could not retrieve full query: {e}[/dim]\n")

                    # Performance breakdown
                    console.print("[bold]Performance:[/bold]")
                    console.print(f"  Total:          {query['total_ms']:>8,}ms")
                    if query.get('pre_context_ms') is not None:
                        console.print(f"  Session Load:   {query['pre_context_ms']:>8,}ms")
                    if query.get('planner_ms'):
                        console.print(f"  Initial LLM:    {query['planner_ms']:>8,}ms")
                    if query.get('tools_total_ms') is not None:
                        console.print(f"  Tools:          {query['tools_total_ms']:>8,}ms")
                    if query.get('inter_tool_inference_ms'):
                        console.print(f"  Inter-Tool LLM: {query['inter_tool_inference_ms']:>8,}ms")
                    if query.get('synthesis_ms'):
                        console.print(f"  Synthesis:      {query['synthesis_ms']:>8,}ms")
                    console.print()

                    # Post-processing (not included in total)
                    if query.get('summarization_ms'):
                        console.print("[bold]Post-Processing:[/bold]")
                        console.print(f"  Summarization:  {query['summarization_ms']:>8,}ms [dim](not in total)[/dim]")
                        console.print()

                    # Tool execution details
                    tools = storage.get_tool_metrics(query_id)
                    if tools:
                        console.print("[bold]Tools Executed:[/bold]")
                        for i, tool in enumerate(tools, 1):
                            result_info = ""
                            if tool.get('result_count'):
                                result_info = f" - {tool['result_count']} results"
                            if tool.get('top_relevance'):
                                result_info += f" (relevance: {tool['top_relevance']:.2f})"

                            console.print(f"  {i}. {tool['tool_name']:<25s} ({tool['duration_ms']:>6,}ms){result_info}")

                            if tool.get('error'):
                                console.print(f"     [red]Error: {tool['error']}[/red]")
                        console.print()

                    # Status and metadata
                    console.print("[bold]Metadata:[/bold]")
                    console.print(f"  Status:       {query['status']}")
                    if query.get('model_name'):
                        console.print(f"  Model:        {query['model_name']}")
                    console.print(f"  Session ID:   {query['session_id']}")
                    console.print(f"  Message ID:   {query.get('message_id', 'N/A')}")
                    console.print(f"  Timestamp:    {query['timestamp']}")

                    if query.get('error_type'):
                        console.print(f"\n[bold red]Error:[/bold red]")
                        console.print(f"  Type:    {query['error_type']}")
                        console.print(f"  Message: {query['error_message']}")

                    console.print()

            else:
                # Default: show summary
                console.print("[bold cyan]📈 Performance Metrics Summary[/bold cyan]\n")

                # Slowest query
                slow = storage.get_slowest_queries(limit=1)
                if slow:
                    console.print(f"[yellow]Slowest query:[/yellow] {slow[0]['total_ms']:,}ms")

                # Error rate
                error_rate = storage.get_error_rate()
                console.print(f"[yellow]Error rate:[/yellow] {error_rate:.1f}%")

                # Tool count
                stats = storage.get_tool_stats()
                if stats:
                    console.print(f"[yellow]Tools tracked:[/yellow] {len(stats)}")

                console.print("\n[dim]Available commands:[/dim]")
                console.print("  [bold]/stats slow[/bold]           - Show slowest queries")
                console.print("  [bold]/stats tools[/bold]          - Show tool performance")
                console.print("  [bold]/stats errors[/bold]         - Show error statistics")
                console.print("  [bold]/stats detail <ID>[/bold]    - Show full details for a query")
                console.print()

        except Exception as e:
            console.print(f"[error]Failed to load metrics:[/error] {e}\n")
    elif cmd == "/usage":
        # Display session token usage
        if session_usage_tracker:
            stats = session_usage_tracker.get_stats()
            console.print("[bold cyan]📊 Session Token Usage[/bold cyan]\n")
            console.print(f"[bold]Model:[/bold] {stats['model']}")
            console.print(f"[bold]Queries:[/bold] {stats['queries']}")
            console.print(f"[bold]Requests:[/bold] {stats['requests']}\n")
            console.print("[bold]Tokens:[/bold]")
            console.print(f"  Input (total):     {stats['input_tokens']:>10,}")
            if stats['cached_tokens'] > 0:
                console.print(f"    Cached:          {stats['cached_tokens']:>10,} [dim]({stats['cache_hit_rate']:.1f}% cache hit)[/dim]")
                console.print(f"    Non-cached:      {stats['non_cached_input_tokens']:>10,}")
            console.print(f"  Output:            {stats['output_tokens']:>10,}")
            console.print(f"  [bold]Total:[/bold]            {stats['total_tokens']:>10,}")
            console.print()
        else:
            console.print("[yellow]Session usage tracking not initialized.[/yellow]\n")
    else:
        console.print(f"[yellow]Unknown command: {cmd}[/yellow]")
        console.print("Type [bold]/help[/bold] for available commands.\n")

    return False


async def start_repl_async(agent: Agent, settings: Settings) -> None:
    """Start the async REPL loop.

    Args:
        agent: The configured Agent instance
        settings: Application settings
    """
    # Initialize console with appropriate theme
    global console, current_model, session_usage_tracker
    console = get_console(settings.theme_mode)

    current_model = settings.model_configs.get("chat")

    # Initialize session usage tracker
    model_name = current_model.model if current_model else "unknown"
    session_usage_tracker = SessionUsageTracker(model_name=model_name)

    history_file = str(YADA_HISTORY_FILE)

    # Theme-aware prompt styling (Prompt Toolkit uses separate styling from Rich Console)
    if settings.theme_mode == "dark":
        # Dark mode: bright colors for visibility on dark background
        prompt_style = PromptStyle.from_dict({
            'prompt': 'bold ansibrightcyan',
            "frame.border": "#888888",
        })
    else:
        # Light mode: darker colors for contrast on light background
        prompt_style = PromptStyle.from_dict({
            'prompt': 'bold ansicyan',
            "frame.border": "#444444",
        })

    # Create key bindings for custom keyboard shortcuts
    key_bindings = KeyBindings()

    @key_bindings.add('c-u')
    def _(event):
        """Clear input buffer when Ctrl+U is pressed."""
        buffer = event.app.current_buffer
        buffer.text = ""
        buffer.cursor_position = 0

    prompt_session: PromptSession = PromptSession(
        history=FileHistory(history_file),
        multiline=True,  # Enter adds newlines, Meta+Enter (Esc then Enter) submits
        style=prompt_style,
        key_bindings=key_bindings,
        cursor=CursorShape.BLOCK,
        reserve_space_for_menu=0,  # Don't reserve extra vertical space, let frame auto-size
    )

    db_path = str(YADA_SESSIONS_DB)
    version_file = str(YADA_SESSION_VERSION)

    current_version = "0.4.0"
    if os.path.exists(version_file):
        with open(version_file, 'r') as f:
            stored_version = f.read().strip()
        if stored_version != current_version and os.path.exists(db_path):
            console.print(f"[yellow]Clearing session (SDK upgrade: {stored_version} → {current_version})[/yellow]")
            os.remove(db_path)

    with open(version_file, 'w') as f:
        f.write(current_version)

    conversation_session = SQLiteSession(session_id="default", db_path=db_path)

    # Initialize vector memory for status display
    vector_memory = VectorMemory()

    # Display banner
    print_banner(settings.theme_mode)

    while True:
        try:
            user_input = await prompt_session.prompt_async("> ", show_frame=True, complete_style=CompleteStyle.READLINE_LIKE)
            user_input = user_input.strip()
            if not user_input:
                continue

            # Handle "?" to show shortcuts
            if user_input == "?":
                print_help()
                continue

            # 1. FIRST: Check for exact known command or command with arguments
            user_input_lower = user_input.lower()
            is_command = (user_input_lower in KNOWN_COMMANDS or
                         any(user_input_lower.startswith(f"{cmd} ") for cmd in KNOWN_COMMANDS))
            if is_command:
                should_exit = handle_command(user_input, settings, vector_memory)
                if should_exit:
                    console.print("[dim]Goodbye![/dim]")
                    break
                continue

            # 2. SECOND: Try to extract file path from input
            file_path, query_text = extract_file_path(user_input)

            if file_path is not None:
                try:
                    # Check if it's an image file
                    if file_path.suffix.lower() in IMAGE_EXTENSIONS:
                        console.print(f"[cyan]Reading image:[/cyan] {file_path.name}")
                        image_data = read_image_file(file_path)

                        # If user provided query text, use it
                        if query_text:
                            await handle_query(agent, query_text, conversation_session, settings, image_data=image_data)
                        else:
                            # Otherwise, prompt user for what to do with the image
                            console.print("[dim]What would you like to know about this image?[/dim]")
                            query = await prompt_session.prompt_async("> ", show_frame=True, complete_style=CompleteStyle.READLINE_LIKE)
                            query = query.strip()
                            if query:
                                await handle_query(agent, query, conversation_session, settings, image_data=image_data)
                            else:
                                # If no query, use a default one
                                await handle_query(
                                    agent,
                                    "Please analyze this image and describe what you see.",
                                    conversation_session,
                                    settings,
                                    image_data=image_data
                                )
                    else:
                        # For non-image files, use the filesystem_read tool
                        console.print(f"[cyan]File detected:[/cyan] {file_path.name}")
                        if query_text:
                            # User provided specific query about the file
                            query = f"{query_text}\n\nFile path: {file_path}"
                        else:
                            query = f"Please read and analyze the file at: {file_path}"

                        await handle_query(agent, query, conversation_session, settings)
                except ValueError as e:
                    console.print(f"[yellow]Error reading file:[/yellow] {e}")
                    console.print()
                except Exception as e:
                    console.print(f"[red]Error processing file:[/red] {e}")
                    console.print()
                continue

            # 3. FINALLY: Treat as regular query (even if it starts with /)
            await handle_query(agent, user_input, conversation_session, settings)

        except KeyboardInterrupt:
            continue

        except EOFError:
            console.print("\n[dim]Goodbye![/dim]")
            break

        except Exception as e:
            console.print("\n[bold red]Unexpected error:[/bold red] ", end="")
            console.print(str(e), markup=False)
            console.print()
            if settings.log_level == "DEBUG":
                import traceback
                traceback.print_exc()


def start_repl(agent: Agent, settings: Settings) -> None:
    """Start the REPL interface.

    Args:
        agent: The configured Agent instance
        settings: Application settings
    """
    try:
        asyncio.run(start_repl_async(agent, settings))
    except KeyboardInterrupt:
        console.print("\n[dim]Goodbye![/dim]")
