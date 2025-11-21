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

from agents import Agent, ModelSettings
from agents.extensions.models.litellm_model import LitellmModel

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
from tools.shell import shell_tool, bash_execute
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

    # Get chat model configuration early to determine which prompt modules to load
    chat_model = settings.model_configs.get("chat")

    # Load modular prompts - conditionally include shell.txt based on model capabilities
    prompt_modules = [
        "core.txt",
        "integrations/slack.txt",
        "integrations/github.txt",
        "integrations/jira.txt",
        "integrations/filesystem.txt",
        "integrations/search.txt",
        "integrations/debugging.txt",
    ]

    # Only load shell.txt if the model supports OpenAI's native ShellTool
    if chat_model.shell_tool_enabled:
        prompt_modules.insert(-1, "integrations/shell.txt")  # Insert before debugging.txt

    # Always load bash.txt for our custom bash_execute tool (works with all models)
    prompt_modules.insert(-1, "integrations/bash.txt")  # Insert before debugging.txt

    # Prepare template variables
    template_vars = {
        "common_channels": ", ".join(COMMON_SLACK_CHANNELS),
        "slack_username": settings.slack_username,
        "github_repo": settings.github_repo or "not configured",
        "jira_project": settings.jira_project or "not configured",
        "filesystem_workspace": str(settings.filesystem_workspace) if hasattr(settings, 'filesystem_workspace') and settings.filesystem_workspace else str(YADA_WORKSPACE),
    }

    # Compose final prompt with variable injection
    instructions = load_prompt_modules(prompt_modules, template_vars)

    # All tools (Slack + GitHub + JIRA + Memory + Filesystem + Search + Shell + Bash)
    tools = [
        # Slack
        slack_search,       # Search messages by keywords, user, channel
        slack_user_status,  # Get user presence/status
        slack_post_message, # Post messages with attribution
        slack_find_user,    # Find Slack user by name (for cross-integration)
        # GitHub
        github_search_issues,     # Search issues and PRs
        github_get_pr,            # Get detailed PR information
        github_search_code,       # Search code in repository
        github_list_commits,      # List recent commits
        github_get_user_activity, # Get user's GitHub activity
        # JIRA
        jira_get_my_issues,       # Get issues assigned to current user
        jira_get_issue,           # Get detailed issue information
        jira_get_issue_activity,  # Get recent comments and changes
        jira_search_issues,       # Advanced JQL search
        # Memory
        search_long_term_memory,  # Search long-term vector memory
        # Filesystem
        filesystem_write,    # Write/create files in workspace
        filesystem_read,     # Read text files from workspace
        filesystem_read_pdf, # Read and analyze PDF files with vision AI
        filesystem_append,   # Append to existing files
        filesystem_list,     # List directory contents
        filesystem_info,     # Get file/directory metadata
        # Search
        code_search,         # Search file contents with rg/grep
        file_find,           # Find files by name pattern
        # Bash execution (works with all models)
        bash_execute,        # Execute shell commands (git, system, etc.)
    ]

    # Add shell tool if enabled for this specific model
    if chat_model.shell_tool_enabled:
        print(f"Shell tool enabled for agent model {chat_model.model}")
        tools.append(shell_tool)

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

    # other providers with litellm prefix for now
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
