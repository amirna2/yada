"""Performance timing utilities for YADA tools.

Provides simple context managers for timing operations and converting to milliseconds.
"""

import json
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from typing import Generator, Optional


class Timer:
    """Simple timer for tracking elapsed time.

    Usage:
        timer = Timer()
        # ... do work ...
        duration_ms = timer.elapsed_ms()
    """

    def __init__(self):
        """Initialize timer with current timestamp."""
        self.start_time = time.time()

    def elapsed_ms(self) -> int:
        """Get elapsed time in milliseconds since timer creation.

        Returns:
            Elapsed time in milliseconds (rounded to nearest int)
        """
        elapsed = time.time() - self.start_time
        return int(elapsed * 1000)

    def elapsed_seconds(self) -> float:
        """Get elapsed time in seconds since timer creation.

        Returns:
            Elapsed time in seconds
        """
        return time.time() - self.start_time


@contextmanager
def timing() -> Generator[Timer, None, None]:
    """Context manager for timing a block of code.

    Usage:
        with timing() as timer:
            do_expensive_operation()

        duration_ms = timer.elapsed_ms()
        print(f"Operation took {duration_ms}ms")

    Yields:
        Timer instance that tracks elapsed time
    """
    timer = Timer()
    try:
        yield timer
    finally:
        pass


def time_function(func):
    """Decorator to time function execution and log results.

    Usage:
        @time_function
        def my_slow_function():
            time.sleep(1)
            return "done"

        # Logs: "my_slow_function took 1000ms"

    Args:
        func: Function to time

    Returns:
        Wrapped function that logs execution time
    """
    import functools
    import logging

    logger = logging.getLogger(func.__module__)

    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        with timing() as timer:
            result = func(*args, **kwargs)

        duration_ms = timer.elapsed_ms()
        logger.debug(f"{func.__name__} took {duration_ms}ms")
        return result

    return wrapper


@dataclass
class ToolMetrics:
    """Metrics for a single tool execution.

    Attributes:
        name: Tool name (e.g., "search_long_term_memory")
        start_ts: Unix timestamp when tool started
        duration_ms: Execution time in milliseconds
        result_count: Number of results returned (if applicable)
        top_relevance: Best relevance score (if applicable)
        error: Error message if tool failed
        query_start_ts: Query start timestamp (for calculating offsets)
    """
    name: str
    start_ts: float
    duration_ms: int
    result_count: Optional[int] = None
    top_relevance: Optional[float] = None
    error: Optional[str] = None
    query_start_ts: Optional[float] = None

    def to_dict(self) -> dict:
        """Convert to dictionary for JSON serialization with timeline offsets."""
        result = {
            "name": self.name,
            "duration_ms": self.duration_ms,
        }

        # Add timeline offsets for flamegraph-style visualization
        if self.query_start_ts:
            result["start_offset_ms"] = int((self.start_ts - self.query_start_ts) * 1000)
            result["end_offset_ms"] = result["start_offset_ms"] + self.duration_ms

        if self.result_count is not None:
            result["result_count"] = self.result_count
        if self.top_relevance is not None:
            result["top_relevance"] = round(self.top_relevance, 3)
        if self.error:
            result["error"] = self.error
        return result


@dataclass
class QueryMetrics:
    """Comprehensive metrics for a single query execution.

    Tracks timing breakdowns across all phases:
    - Pre-context: sliding window load + planning/tool selection
    - Tools: individual tool execution times
    - Synthesis: post-tool response generation

    Usage:
        metrics = QueryMetrics()
        metrics.mark_window_loaded(messages_loaded=16, total_messages=426)
        metrics.mark_tool_start("search_memory")
        metrics.mark_tool_end(duration_ms=1354, result_count=10, top_relevance=0.846)
        metrics.mark_complete()
        logger.info(metrics.to_json())
    """

    query_id: str = field(default_factory=lambda: str(uuid.uuid4())[:8])
    start_ts: float = field(default_factory=time.time)

    # Link to conversation history
    session_id: str = ""
    message_id: Optional[int] = None
    query_summary: str = ""  # Short one-line summary of user query
    model_name: str = ""  # Model used for this query (e.g., "gpt-5", "gpt-5-mini")

    # Phase timestamps (absolute)
    window_loaded_ts: Optional[float] = None
    runner_started_ts: Optional[float] = None  # When Runner.run_streamed was called
    first_tool_ts: Optional[float] = None
    last_tool_ts: Optional[float] = None
    complete_ts: Optional[float] = None

    # Sliding window info
    messages_loaded: Optional[int] = None
    total_messages: Optional[int] = None
    turns_loaded: Optional[int] = None

    # Tool tracking
    tools: list[ToolMetrics] = field(default_factory=list)
    current_tool_name: Optional[str] = None
    current_tool_start: Optional[float] = None

    # Status tracking
    status: str = "ok"  # "ok", "error", "cancelled", "max_turns"
    error_type: Optional[str] = None
    error_message: Optional[str] = None

    # Model usage (if capturable)
    prompt_tokens: Optional[int] = None
    completion_tokens: Optional[int] = None

    # Post-processing metrics (not included in total query time)
    summarization_ms: Optional[int] = None

    def mark_window_loaded(self, messages_loaded: int, total_messages: int, turns_loaded: int = 3) -> None:
        """Mark sliding window as loaded."""
        self.window_loaded_ts = time.time()
        self.messages_loaded = messages_loaded
        self.total_messages = total_messages
        self.turns_loaded = turns_loaded

    def mark_runner_started(self) -> None:
        """Mark when Runner.run_streamed was called."""
        self.runner_started_ts = time.time()

    def mark_tool_start(self, tool_name: str) -> None:
        """Mark the start of a tool execution."""
        self.current_tool_name = tool_name
        self.current_tool_start = time.time()
        if self.first_tool_ts is None:
            self.first_tool_ts = self.current_tool_start

    def mark_tool_end(
        self,
        duration_ms: Optional[int] = None,
        result_count: Optional[int] = None,
        top_relevance: Optional[float] = None,
        error: Optional[str] = None
    ) -> None:
        """Mark the end of a tool execution and record metrics."""
        if self.current_tool_name is None:
            return

        # Calculate duration if not provided
        if duration_ms is None and self.current_tool_start is not None:
            duration_ms = int((time.time() - self.current_tool_start) * 1000)

        tool_metrics = ToolMetrics(
            name=self.current_tool_name,
            start_ts=self.current_tool_start or time.time(),
            duration_ms=duration_ms or 0,
            result_count=result_count,
            top_relevance=top_relevance,
            error=error,
            query_start_ts=self.start_ts  # Pass query start for offset calculation
        )
        self.tools.append(tool_metrics)
        self.last_tool_ts = time.time()

        # Reset current tool tracking
        self.current_tool_name = None
        self.current_tool_start = None

    def mark_complete(self, status: str = "ok", error_type: Optional[str] = None, error_message: Optional[str] = None) -> None:
        """Mark query as complete with optional error details.

        Args:
            status: "ok", "error", "cancelled", "max_turns"
            error_type: Type of error if status is "error"
            error_message: Error message if applicable
        """
        self.complete_ts = time.time()
        self.status = status
        self.error_type = error_type
        self.error_message = error_message

    def set_summarization_time(self, duration_ms: int) -> None:
        """Set the query summarization time (post-processing).

        This is separate from the main query timing as it happens after
        the user receives their response.

        Args:
            duration_ms: Time taken to summarize the query in milliseconds
        """
        self.summarization_ms = duration_ms

    def get_breakdown_ms(self) -> dict:
        """Calculate timing breakdown by phase with fine-grained details.

        Returns:
            Dictionary with distinct phases:
            - pre_context_ms: session/sliding window loading time only
            - planner_ms: initial LLM inference before first tool
            - tools_total_ms: sum of all tool execution times
            - inter_tool_inference_ms: LLM thinking between tool calls
            - synthesis_ms: final LLM response generation
            - summarization_ms: post-processing (not in total)
        """
        breakdown = {}

        # Pre-context: Just the sliding window/session loading time
        if self.window_loaded_ts:
            breakdown["pre_context_ms"] = int((self.window_loaded_ts - self.start_ts) * 1000)
        else:
            breakdown["pre_context_ms"] = 0

        # Planner: Initial LLM inference from window loaded to first tool
        if self.first_tool_ts:
            planner_start = self.runner_started_ts or self.window_loaded_ts or self.start_ts
            breakdown["planner_ms"] = int((self.first_tool_ts - planner_start) * 1000)
        elif self.complete_ts:
            # No tools called - all time after window load is LLM inference
            if self.window_loaded_ts:
                breakdown["planner_ms"] = int((self.complete_ts - self.window_loaded_ts) * 1000)
            else:
                breakdown["planner_ms"] = int((self.complete_ts - self.start_ts) * 1000)
            breakdown["tools_total_ms"] = 0
            breakdown["inter_tool_inference_ms"] = 0
            breakdown["synthesis_ms"] = 0
            return breakdown

        # Tools: sum of all tool durations
        tools_total = sum(tool.duration_ms for tool in self.tools)
        breakdown["tools_total_ms"] = tools_total

        # Synthesis: from last tool to completion
        if self.last_tool_ts and self.complete_ts:
            breakdown["synthesis_ms"] = int((self.complete_ts - self.last_tool_ts) * 1000)
        else:
            breakdown["synthesis_ms"] = 0

        # Inter-tool inference: LLM time between tools
        # Calculate as: total - pre_context - planner - tools - synthesis
        # This captures all LLM calls that happen between tool executions
        if self.complete_ts:
            total_ms = self.get_total_ms()
            pre_context = breakdown.get("pre_context_ms", 0)
            planner = breakdown.get("planner_ms", 0)
            synthesis = breakdown.get("synthesis_ms", 0)
            inter_tool = total_ms - pre_context - planner - tools_total - synthesis
            # Only set if positive (avoid negative due to timing precision issues)
            breakdown["inter_tool_inference_ms"] = max(0, inter_tool)
        else:
            breakdown["inter_tool_inference_ms"] = 0

        # Post-processing time (NOT included in total)
        if self.summarization_ms is not None:
            breakdown["summarization_ms"] = self.summarization_ms

        return breakdown

    def get_total_ms(self) -> int:
        """Get total query execution time in milliseconds."""
        if self.complete_ts:
            return int((self.complete_ts - self.start_ts) * 1000)
        return int((time.time() - self.start_ts) * 1000)

    def should_alert(self, total_ms_threshold: int = 10000, pre_context_ms_threshold: int = 5000) -> bool:
        """Determine if this query should be logged at WARN level.

        Args:
            total_ms_threshold: Total time threshold in ms (default: 10s)
            pre_context_ms_threshold: Pre-context time threshold in ms (default: 5s)

        Returns:
            True if query exceeds thresholds and should be logged as WARN
        """
        total_ms = self.get_total_ms()
        breakdown = self.get_breakdown_ms()
        pre_context_ms = breakdown.get("pre_context_ms", 0)

        return total_ms > total_ms_threshold or pre_context_ms > pre_context_ms_threshold

    def to_dict(self) -> dict:
        """Convert to structured dictionary for logging.

        Returns:
            Dictionary matching YADA's suggested format
        """
        result = {
            "event": "query_completed",
            "query_id": self.query_id,
            "timestamp": datetime.fromtimestamp(self.complete_ts or time.time()).isoformat() + "Z",
            "status": self.status,
            "total_ms": self.get_total_ms(),
            "breakdown_ms": self.get_breakdown_ms(),
        }

        # Add conversation linkage if available
        if self.session_id:
            result["session_id"] = self.session_id
        if self.message_id is not None:
            result["message_id"] = self.message_id
        if self.query_summary:
            result["query_summary"] = self.query_summary
        if self.model_name:
            result["model_name"] = self.model_name

        # Add error details if present
        if self.error_type:
            result["error"] = {
                "type": self.error_type,
                "message": self.error_message
            }

        # Add sliding window info if available
        if self.messages_loaded is not None:
            result["sliding_window"] = {
                "loaded": self.messages_loaded,
                "total": self.total_messages,
                "turns": self.turns_loaded
            }

        # Add tool metrics
        if self.tools:
            result["tools"] = [tool.to_dict() for tool in self.tools]

        # Add model usage if available
        if self.prompt_tokens is not None or self.completion_tokens is not None:
            result["tokens"] = {}
            if self.prompt_tokens is not None:
                result["tokens"]["prompt"] = self.prompt_tokens
            if self.completion_tokens is not None:
                result["tokens"]["completion"] = self.completion_tokens
            if self.prompt_tokens and self.completion_tokens:
                result["tokens"]["total"] = self.prompt_tokens + self.completion_tokens

        return result

    def to_json(self) -> str:
        """Convert to JSON string for logging.

        Returns:
            JSON string representation
        """
        return json.dumps(self.to_dict(), indent=None)
