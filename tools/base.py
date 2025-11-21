"""Base classes and utilities for YADA tools.

This module provides standardized response patterns for all tools,
ensuring consistent error handling, status reporting, and data formatting.

"""

import json
from dataclasses import dataclass, field, asdict
from typing import Any, Optional
from enum import Enum


class ToolStatus(str, Enum):
    """Standard tool execution statuses."""
    SUCCESS = "success"
    ERROR = "error"
    NEEDS_CONFIRMATION = "needs_confirmation"
    PARTIAL = "partial"  # Partial success (e.g., some results but with warnings)


@dataclass
class ToolResponse:
    """Standardized response from all YADA tools.

    This class ensures consistent return format across all tools:
    - memory_tools: search_long_term_memory
    - github_tools: github_search_issues, github_get_issue, etc.
    - slack_tools: slack_search_messages, slack_send_message, etc.
    - filesystem_tools: filesystem_read, filesystem_write, etc.
    - search_tools: web_search, fetch_url

    Example usage:
        ```python
        @function_tool
        def my_tool(query: str) -> str:
            try:
                results = do_search(query)
                return ToolResponse(
                    tool_name="my_tool",
                    status=ToolStatus.SUCCESS,
                    data=results,
                    message=f"Found {len(results)} results"
                ).to_json()
            except Exception as e:
                return ToolResponse(
                    tool_name="my_tool",
                    status=ToolStatus.ERROR,
                    data=None,
                    error=str(e)
                ).to_json()
        ```

    Attributes:
        tool_name: Name of the tool that generated this response
        status: Execution status (success, error, needs_confirmation, partial)
        data: Primary response data (results, content, etc.)
        message: Optional human-readable message about the operation
        error: Error message if status is ERROR
        metadata: Additional metadata (e.g., query params, timestamps, counts)
        needs_confirmation: Whether user confirmation is needed before proceeding
    """

    tool_name: str
    status: ToolStatus
    data: Any
    message: str = ""
    error_message: Optional[str] = None
    metadata: dict = field(default_factory=dict)
    requires_confirmation: bool = False

    # Performance metrics
    duration_ms: Optional[int] = None      # Execution time in milliseconds
    truncated: bool = False                 # Whether results were limited
    total_count: Optional[int] = None      # Full result count if truncated

    def to_dict(self) -> dict:
        """Convert to dictionary format.

        Returns:
            Dictionary with all fields, excluding None values
        """
        result = {
            "tool": self.tool_name,
            "status": self.status.value,
            "data": self.data,
        }

        if self.message:
            result["message"] = self.message

        if self.error_message:
            result["error"] = self.error_message

        if self.metadata:
            result["metadata"] = self.metadata
            # Hoist result_type to top level for indexer compatibility
            # Indexer expects output.get("type") but we store it in metadata
            if "result_type" in self.metadata:
                result["type"] = self.metadata["result_type"]

        if self.requires_confirmation:
            result["needs_confirmation"] = self.requires_confirmation

        # Performance metrics
        if self.duration_ms is not None:
            result["duration_ms"] = self.duration_ms

        if self.truncated:
            result["truncated"] = self.truncated

        if self.total_count is not None:
            result["total_count"] = self.total_count

        return result

    def to_json(self) -> str:
        """Convert to JSON string for returning from tools.

        Returns:
            JSON string representation
        """
        return json.dumps(self.to_dict())

    @classmethod
    def success(
        cls,
        tool_name: str,
        data: Any,
        message: str = "",
        duration_ms: Optional[int] = None,
        truncated: bool = False,
        total_count: Optional[int] = None,
        **metadata
    ) -> "ToolResponse":
        """Create a successful response.

        Args:
            tool_name: Name of the tool
            data: Response data
            message: Optional success message
            duration_ms: Execution time in milliseconds
            truncated: Whether results were limited
            total_count: Full result count if truncated
            **metadata: Additional metadata fields

        Returns:
            ToolResponse with SUCCESS status
        """
        return cls(
            tool_name=tool_name,
            status=ToolStatus.SUCCESS,
            data=data,
            message=message,
            duration_ms=duration_ms,
            truncated=truncated,
            total_count=total_count,
            metadata=metadata
        )

    @classmethod
    def error(
        cls,
        tool_name: str,
        error: str,
        data: Any = None,
        duration_ms: Optional[int] = None,
        **metadata
    ) -> "ToolResponse":
        """Create an error response.

        Args:
            tool_name: Name of the tool
            error: Error message
            data: Optional partial data
            duration_ms: Execution time in milliseconds (even for errors)
            **metadata: Additional metadata fields

        Returns:
            ToolResponse with ERROR status
        """
        return cls(
            tool_name=tool_name,
            status=ToolStatus.ERROR,
            data=data,
            error_message=error,
            duration_ms=duration_ms,
            metadata=metadata
        )

    @classmethod
    def needs_confirmation(
        cls,
        tool_name: str,
        data: Any,
        message: str,
        **metadata
    ) -> "ToolResponse":
        """Create a confirmation-needed response.

        Args:
            tool_name: Name of the tool
            data: Data to be confirmed
            message: Message explaining what needs confirmation
            **metadata: Additional metadata fields

        Returns:
            ToolResponse with NEEDS_CONFIRMATION status
        """
        return cls(
            tool_name=tool_name,
            status=ToolStatus.NEEDS_CONFIRMATION,
            data=data,
            message=message,
            requires_confirmation=True,
            metadata=metadata
        )

    @classmethod
    def partial(
        cls,
        tool_name: str,
        data: Any,
        message: str,
        **metadata
    ) -> "ToolResponse":
        """Create a partial success response.

        Args:
            tool_name: Name of the tool
            data: Partial results
            message: Warning or explanation of partial success
            **metadata: Additional metadata fields

        Returns:
            ToolResponse with PARTIAL status
        """
        return cls(
            tool_name=tool_name,
            status=ToolStatus.PARTIAL,
            data=data,
            message=message,
            metadata=metadata
        )
