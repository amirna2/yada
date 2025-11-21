"""Query summarization using cheap LLM calls.

Generates short, meaningful one-line summaries of user queries
for display in performance metrics.
"""

import asyncio
import logging

from openai import AsyncOpenAI

from utils.config import Settings

logger = logging.getLogger(__name__)


async def summarize_query(user_input: str, settings: Settings, timeout: float = 10.0) -> str:
    """Generate a short one-line summary of a user query.

    Uses a cheap model (configured via models.summarizer or falls back to models.chat)
    to create a concise summary suitable for display in metrics tables.
    Falls back to simple truncation if LLM call fails or capability not configured.

    Args:
        user_input: The user's original query text
        settings: Application settings (kept for backward compatibility, not used)
        timeout: Maximum time to wait for LLM response in seconds (default: 10.0)

    Returns:
        Short summary string (max 80 characters). Falls back to truncated
        input if LLM call fails or times out.

    Examples:
        >>> summarize_query("Can you search Slack for all mentions of the authentication bug?", settings)
        "Search Slack for authentication bug mentions"

        >>> summarize_query("What are the GitHub issues from last week?", settings)
        "Get GitHub issues from last week"
    """
    # If input is already short, just return it
    if len(user_input) <= 80:
        return user_input.strip()

    try:
        # Get model from settings (use summarizer if configured, else fall back to chat)
        client = None
        model_name = None

        if "summarizer" in settings.model_configs:
            summarizer_config = settings.model_configs["summarizer"]
            client_kwargs = {"api_key": summarizer_config.api_key}
            if summarizer_config.base_url:
                client_kwargs["base_url"] = summarizer_config.base_url
            client = AsyncOpenAI(**client_kwargs)
            model_name = summarizer_config.model
        elif "chat" in settings.model_configs:
            # Fallback to chat model if summarizer not configured
            # Note: This may be expensive if chat model is a large model
            chat_config = settings.model_configs["chat"]
            client_kwargs = {"api_key": chat_config.api_key}
            if chat_config.base_url:
                client_kwargs["base_url"] = chat_config.base_url
            client = AsyncOpenAI(**client_kwargs)
            model_name = chat_config.model
            logger.debug("Summarizer not configured, falling back to chat model")
        else:
            # No model available, use truncation fallback
            logger.warning("No suitable model for summarization, using truncation")
            return _truncate_fallback(user_input)

        # Create summarization prompt
        system_prompt = (
            "You are a query summarizer. Summarize the user's query into ONE short sentence. "
            "Maximum 10 words. Be concise and direct. Keep the core intent."
        )

        # Call LLM with timeout
        # Note: Cheap models like gpt-5-nano have VERY limited parameter support
        # Only model and messages are supported - no temperature, no max_tokens, etc.
        async def call_llm():
            response = await client.chat.completions.create(
                model=model_name,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": f"Summarize: {user_input}"}
                ],
                # Cheap models may not support: temperature, max_tokens, max_completion_tokens
                # They will respect the system prompt to keep it short
            )
            return response.choices[0].message.content.strip()

        # Execute with timeout
        summary = await asyncio.wait_for(call_llm(), timeout=timeout)

        # Truncate to 80 chars if needed (cheap models may not respect max length)
        if len(summary) > 80:
            summary = summary[:77] + "..."

        logger.debug(f"Generated summary: {summary[:50]}...")
        return summary

    except asyncio.TimeoutError:
        logger.warning(f"Query summarization timed out after {timeout}s, using truncation")
        return _truncate_fallback(user_input)

    except Exception as e:
        logger.warning(f"Query summarization failed: {e}, using truncation")
        return _truncate_fallback(user_input)


def _truncate_fallback(text: str, max_length: int = 80) -> str:
    """Fallback: intelligently truncate text if LLM summarization fails.

    Args:
        text: Text to truncate
        max_length: Maximum length (default: 80)

    Returns:
        Truncated text with ellipsis if needed
    """
    text = text.strip()

    if len(text) <= max_length:
        return text

    # Truncate at word boundary if possible
    truncated = text[:max_length - 3]

    # Find last space to avoid cutting words
    last_space = truncated.rfind(' ')
    if last_space > max_length * 0.7:  # Only use word boundary if we keep most of the text
        truncated = truncated[:last_space]

    return truncated + "..."
