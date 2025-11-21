"""Memory search tools using vector-based retrieval."""

import json
import logging

from agents import function_tool

from memory.vector_memory import VectorMemory
from tools.base import ToolResponse
from utils.config import YADA_VECTOR_DB
from utils.performance import timing

logger = logging.getLogger(__name__)

# Global instance (initialized once)
_vector_memory: VectorMemory | None = None


def get_vector_memory() -> VectorMemory:
    """Get or create the global VectorMemory instance.

    Returns:
        Singleton VectorMemory instance
    """
    global _vector_memory
    if _vector_memory is None:
        _vector_memory = VectorMemory(
            db_path=str(YADA_VECTOR_DB),
            collection_name="yada_memory"
        )
    return _vector_memory


def search_long_term_memory_impl(
    query: str,
    limit: int = 20,
    source: str | None = None,
    date_range: str | None = None
) -> str:
    """Implementation of long-term memory search.

    Args:
        query: What to search for (semantic search)
        limit: Number of relevant results to return (default: 20)
        source: Filter by data source (optional)
        date_range: Filter by time period (optional)

    Returns:
        JSON string with relevant chunks and metadata
    """
    with timing() as timer:
        try:
            vector_memory = get_vector_memory()

            # Build filters based on parameters
            filters = {}
            if source:
                filters["source"] = source

            # Perform search
            results = vector_memory.search(
                query=query,
                top_k=limit,
                filters=filters if filters else None
            )

            # Format results
            formatted_results = []
            for result in results:
                formatted_results.append({
                    "text": result.text,
                    "metadata": result.metadata,
                    "relevance_score": round(result.relevance_score, 3)
                })

            duration_ms = timer.elapsed_ms()
            logger.debug(f"Memory search for '{query}': {len(formatted_results)} results in {duration_ms}ms")

            return ToolResponse.success(
                tool_name="search_long_term_memory",
                data={
                    "query": query,
                    "total_results": len(formatted_results),
                    "results": formatted_results,
                },
                message=f"Found {len(formatted_results)} relevant memory chunks",
                duration_ms=duration_ms,
                truncated=False,  # Memory tool doesn't currently truncate
                total_count=len(formatted_results),
                result_type="memory_search_result"
            ).to_json()

        except Exception as e:
            duration_ms = timer.elapsed_ms()
            logger.error(f"Error searching memory: {e}")
            return ToolResponse.error(
                tool_name="search_long_term_memory",
                error=str(e),
                data={
                    "query": query,
                    "total_results": 0,
                    "results": [],
                },
                duration_ms=duration_ms
            ).to_json()

@function_tool
def search_long_term_memory(
    query: str,
    limit: int = 20,
    source: str | None = None,
    date_range: str | None = None
) -> str:
    """Search through long-term conversation memory for relevant context.

    Use this tool when you need to recall information from past conversations
    or retrieve context that is not in recent history.

    Args:
        query: What to search for (semantic search)
        limit: Number of relevant results to return (default: 20)
        source: Filter by data source (optional): "slack", "github", "jira", etc.
        date_range: Filter by time period (optional): "last_week", "last_month", etc.

    Returns:
        JSON string with relevant chunks and metadata

    Examples:
        search_long_term_memory("hackathon discussion")
        search_long_term_memory("Intel pilot deliverables", limit=3)
        search_long_term_memory("deployment issues", source="slack")
    """
    return search_long_term_memory_impl(query, limit, source, date_range)
