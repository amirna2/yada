"""Domain specialist agent configurations."""

# TODO: This is really ugly - refactor to use factory pattern or something cleaner to
# account for different model providers settings requirements.
# Tools, ModelSettings are not uniform across different model providers.
# For example Gemini 3.0 does not support reasoning settings currently, but Gemini 2.5 requires it.
# Some hugging face models may not support certain features.
# It probably makes sense to have a separate AgentFactory class that can handle
# different model providers and their specific settings and tool compatibilities.
# In addition, the config..yaml could specify generic model parameters such as max tokens, temperature, reasoning effort, etc.

import logging

import litellm
from agents import Agent, ModelSettings
from agents.extensions.models.litellm_model import LitellmModel

# Drop unsupported params for providers like Ollama that don't support all OpenAI features
litellm.drop_params = True

from tools.slack import (
    slack_search,
    slack_post_message,
    slack_user_status,
    slack_find_user,
    COMMON_SLACK_CHANNELS,
)
from tools.github import (
    github_search_issues,
    github_get_pr,
    github_search_code,
    github_list_commits,
    github_get_user_activity,
)
from tools.jira import (
    jira_get_my_issues,
    jira_get_issue,
    jira_get_issue_activity,
    jira_search_issues,
)
from tools.memory import search_long_term_memory
from tools.filesystem import (
    filesystem_write,
    filesystem_read,
    filesystem_read_pdf,
    filesystem_append,
    filesystem_list,
    filesystem_info,
)
from tools.search import (
    code_search,
    file_find,
)
from tools.shell import bash_execute
from tools.git import code_lineage
from utils.config import Settings, YADA_WORKSPACE
from utils.promptkit import load_prompt_modules

logger = logging.getLogger(__name__)

def _create_huggingface_agent(settings: Settings, instructions: str, tools: list) -> Agent:
    """Create and configure main YADA agent using HuggingFace model.

    Args:
        settings: Application settings including Slack username and GitHub config
    Returns:
        Agent configured with modular prompts and appropriate tools.
    """

    # Build model string for HuggingFace Agent SDK
    model_name = settings.model_configs.get("chat").model
    base_url = settings.model_configs.get("chat").base_url
    api_key = settings.model_configs.get("chat").api_key
    temperature = settings.model_configs.get("chat").temperature
    reasoning = settings.model_configs.get("chat").reasoning
    max_output = settings.model_configs.get("chat").max_output

    model_string = f"huggingface/{model_name}"
    model=LitellmModel(model=model_string, api_key=api_key, base_url=base_url)

    # Build ModelSettings with only present parameters
    model_settings_kwargs = {
        "parallel_tool_calls": True,
        "verbosity": "medium",
        "include_usage": True,  # Enable token usage tracking
    }
    if reasoning is not None:
        model_settings_kwargs["reasoning"] = {"effort": reasoning}
    if temperature is not None:
        model_settings_kwargs["temperature"] = temperature
    if max_output is not None:
        model_settings_kwargs["max_output_tokens"] = max_output

    model_settings = ModelSettings(**model_settings_kwargs)

    agent = Agent(
        name="yada",
        model=model,
        model_settings=model_settings,
        instructions=instructions,
        tools=tools,
    )

    logger.info(f"Created HuggingFace agent with model {model_name} wihth reasoning={reasoning}, max_output={max_output}, temperature={temperature}")

    return agent

def create_yada_agent(settings: Settings) -> Agent:
    """Create and configure main YADA agent with modular prompt system.

    This uses the hierarchical modular prompts architecture:
    - core.txt: Universal reasoning principles (memory-first, cross-integration)
    - integrations/slack.txt: Slack-specific patterns and knowledge
    - integrations/github.txt: GitHub-specific patterns and knowledge
    - integrations/jira.txt: JIRA-specific patterns and knowledge
    - integrations/filesystem.txt: File operations and permission model
    - integrations/search.txt: Code search strategies
    - integrations/shell.txt: Shell execution patterns
    - integrations/debugging.txt: Root cause analysis framework and investigation patterns

    See: docs/architecture/modular-prompts-design.md

    Args:
        settings: Application settings constructed from environment and config files

    Returns:
        Agent configured with modular prompts and appropriate tools.
    """

    # Validate settings first
    if settings is None or not settings.is_configured:
        raise ValueError("Settings are not properly configured or missing.")

    # Get chat model configuration and integrations config
    chat_model = settings.model_configs.get("chat")
    integrations = settings.integrations

    # Dynamic tool list and prompt modules
    tools = []
    prompt_modules = ["core.txt"]

    # Slack integration
    if integrations.slack.enabled:
        tools.extend([
            slack_search,
            slack_user_status,
            slack_post_message,
            slack_find_user,
        ])
        prompt_modules.append("integrations/slack.txt")
        logger.info("Slack tools enabled")

    # GitHub integration
    if integrations.github.enabled:
        tools.extend([
            github_search_issues,
            github_get_pr,
            github_search_code,
            github_list_commits,
            github_get_user_activity,
        ])
        prompt_modules.append("integrations/github.txt")
        logger.info("GitHub tools enabled")

    # JIRA integration
    if integrations.jira.enabled:
        tools.extend([
            jira_get_my_issues,
            jira_get_issue,
            jira_get_issue_activity,
            jira_search_issues,
        ])
        prompt_modules.append("integrations/jira.txt")
        logger.info("JIRA tools enabled")

    # Memory (always enabled - core capability)
    tools.append(search_long_term_memory)
    logger.info("Memory tools enabled (always on)")

    # Filesystem integration
    if integrations.filesystem.enabled:
        tools.extend([
            filesystem_write,
            filesystem_read,
            filesystem_read_pdf,
            filesystem_append,
            filesystem_list,
            filesystem_info,
        ])
        prompt_modules.append("integrations/filesystem.txt")
        logger.info("Filesystem tools enabled")

    # Search integration
    if integrations.search.enabled:
        tools.extend([
            code_search,
            file_find,
        ])
        prompt_modules.append("integrations/search.txt")
        logger.info("Search tools enabled")

    # Shell integration
    if integrations.shell.enabled:
        tools.append(bash_execute)
        tools.append(code_lineage)
        prompt_modules.append("integrations/bash.txt")
        logger.info("Shell tools enabled")

    # Debugging (always last)
    prompt_modules.append("integrations/debugging.txt")

    # Build enabled integrations list for prompts
    enabled_integrations = []
    if integrations.slack.enabled:
        enabled_integrations.append("Slack")
    if integrations.github.enabled:
        enabled_integrations.append("GitHub")
    if integrations.jira.enabled:
        enabled_integrations.append("JIRA")
    if integrations.filesystem.enabled:
        enabled_integrations.append("Filesystem")
    if integrations.search.enabled:
        enabled_integrations.append("Code Search")
    if integrations.shell.enabled:
        enabled_integrations.append("Shell")

    integrations_text = ", ".join(enabled_integrations) if enabled_integrations else "memory"

    # Template variables
    github_repos_str = ", ".join(settings.github_repos) if settings.github_repos else "not configured"
    template_vars = {
        "common_channels": ", ".join(COMMON_SLACK_CHANNELS) if integrations.slack.enabled else "",
        "slack_username": settings.slack_username,
        "github_repo": settings.github_repo or "not configured",  # Default/first repo for backward compat
        "github_repos": github_repos_str,  # All configured repos
        "jira_project": settings.jira_project or "not configured",
        "filesystem_workspace": str(settings.filesystem_workspace) if settings.filesystem_workspace else str(YADA_WORKSPACE),
        "enabled_integrations": integrations_text,
    }

    # Compose final prompt with variable injection
    instructions = load_prompt_modules(prompt_modules, template_vars)

    model_provider = chat_model.provider
    model_name = chat_model.model
    temperature = chat_model.temperature
    reasoning = chat_model.reasoning
    max_output = chat_model.max_output

    model_settings = None
    agent = None

    # Build ModelSettings with only present parameters
    model_settings_kwargs = {
        "parallel_tool_calls": True,
        "verbosity": "medium",
        "include_usage": True,  # Enable token usage tracking
    }
    if reasoning is not None:
        if model_provider == "openrouter":
            # OpenRouter expects reasoning in request body, not as reasoning_effort param
            # See: https://openrouter.ai/docs/guides/best-practices/reasoning-tokens
            #model_settings_kwargs["extra_body"] = {"reasoning": {"effort": reasoning}}
            #model_settings_kwargs["extra_body"] = {"reasoning": True}
            model_settings_kwargs["extra_body"] = {"provider": {"sort": "latency"}}
        else:
            model_settings_kwargs["reasoning"] = {"effort": reasoning}
    if temperature is not None:
        model_settings_kwargs["temperature"] = temperature
    if max_output is not None:
        model_settings_kwargs["max_output_tokens"] = max_output

    model_settings = ModelSettings(**model_settings_kwargs)

    if model_provider == "openai":
        # Use native OpenAI provider (supports Responses API for ShellTool with GPT-5+)
        agent = Agent(
            name="yada",
            model=model_name,
            model_settings=model_settings,
            instructions=instructions,
            tools=tools
        )
        logger.info(f"Created openAI agent with model {model_name} with reasoning={reasoning}, max_output={max_output}, temperature={temperature}")
        return agent

    if model_provider == "huggingface":
        agent = _create_huggingface_agent(settings, instructions, tools)
        return agent

    # Ollama requires ollama_chat prefix for chat completions API
    if model_provider == "ollama":
        model_string = f"litellm/ollama_chat/{model_name}"
    else:
        # other providers with litellm prefix
        model_string = f"litellm/{model_provider}/{model_name}"

    agent = Agent(
        name="yada",
        model=model_string,
        model_settings=model_settings,
        instructions=instructions,
        tools=tools,
    )

    logger.info(f"Created agent with model {model_name} wihth reasoning={reasoning}, max_output={max_output}, temperature={temperature}")

    return agent
