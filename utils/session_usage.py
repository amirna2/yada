"""Session-level token usage tracking for YADA.

Tracks cumulative token usage across all queries in a REPL session.
"""


class SessionUsageTracker:
    """Track cumulative token usage across an entire REPL session.

    Usage:
        tracker = SessionUsageTracker(model_name="gpt-4o")
        tracker.add_usage(input_tokens=1000, output_tokens=200, requests=2)
        stats = tracker.get_stats()
    """

    def __init__(self, model_name: str = "unknown"):
        """Initialize session usage tracker.

        Args:
            model_name: Name of the model being used
        """
        self.model_name = model_name
        self.total_input_tokens = 0
        self.total_cached_tokens = 0
        self.total_output_tokens = 0
        self.total_requests = 0
        self.query_count = 0

    def add_usage(self, input_tokens: int, output_tokens: int, requests: int = 1, cached_tokens: int = 0) -> None:
        """Add usage data from a completed query.

        Args:
            input_tokens: Number of input tokens used (total, including cached)
            output_tokens: Number of output tokens used
            requests: Number of API requests made (default: 1)
            cached_tokens: Number of cached input tokens (default: 0)
        """
        self.total_input_tokens += input_tokens
        self.total_cached_tokens += cached_tokens
        self.total_output_tokens += output_tokens
        self.total_requests += requests
        self.query_count += 1

    def get_total_tokens(self) -> int:
        """Get total tokens (input + output)."""
        return self.total_input_tokens + self.total_output_tokens

    def get_stats(self) -> dict:
        """Get current session statistics.

        Returns:
            Dictionary with session usage stats
        """
        non_cached_input = self.total_input_tokens - self.total_cached_tokens
        cache_hit_rate = (self.total_cached_tokens / self.total_input_tokens * 100) if self.total_input_tokens > 0 else 0.0

        return {
            "model": self.model_name,
            "queries": self.query_count,
            "requests": self.total_requests,
            "input_tokens": self.total_input_tokens,
            "cached_tokens": self.total_cached_tokens,
            "non_cached_input_tokens": non_cached_input,
            "output_tokens": self.total_output_tokens,
            "total_tokens": self.get_total_tokens(),
            "cache_hit_rate": cache_hit_rate,
        }
