"""Configuration management using YAML config files."""

import logging
import os
import ssl
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict

import certifi
import yaml
from dotenv import load_dotenv
from slack_sdk import WebClient

# Load environment variables from .env file
load_dotenv()

logger = logging.getLogger(__name__)

# Centralized YADA data directory
YADA_DIR = Path.home() / ".yada"

# Config file location (can be overridden via YADA_CONFIG_FILE env var)
_config_path_from_env = os.getenv("YADA_CONFIG_FILE")
if _config_path_from_env:
    YADA_CONFIG_FILE = Path(_config_path_from_env).expanduser().resolve()
else:
    YADA_CONFIG_FILE = YADA_DIR / "config.yaml"

# File and folder paths within .yada/
YADA_HISTORY_FILE = YADA_DIR / "history"
YADA_SESSIONS_DB = YADA_DIR / "sessions.db"
YADA_SESSION_VERSION = YADA_DIR / "session_version"
YADA_SLACK_CACHE = YADA_DIR / "slack_users.json"
YADA_WORKSPACE = YADA_DIR / "workspace"
YADA_METRICS_DB = YADA_DIR / "metrics.db"
YADA_VECTOR_DB = YADA_DIR / "vector_db"
YADA_TRACES_LOG = YADA_DIR / "traces.log"


def ensure_yada_dir() -> None:
    """Ensure the .yada directory exists."""
    YADA_DIR.mkdir(parents=True, exist_ok=True)


def _load_yaml_config() -> Dict[str, Any]:
    """Load configuration from YAML file.

    Returns:
        Dictionary of configuration values

    Raises:
        FileNotFoundError: If config.yaml does not exist
        yaml.YAMLError: If config.yaml cannot be parsed
        SystemExit: If config cannot be loaded
    """
    ensure_yada_dir()

    if not YADA_CONFIG_FILE.exists():
        logger.error("Configuration file not found: %s", YADA_CONFIG_FILE)
        logger.error("Please create a config.yaml file with your API keys and settings.")
        logger.error("You can use config.yaml.template as a reference.")
        logger.error("To use a different location, run: ./yada.sh --config /path/to/config.yaml")
        sys.exit(1)

    try:
        with open(YADA_CONFIG_FILE, 'r', encoding='utf-8') as f:
            config = yaml.safe_load(f)

        if config is None:
            logger.error("Configuration file is empty: %s", YADA_CONFIG_FILE)
            logger.error("Please add your API keys and settings to %s", YADA_CONFIG_FILE)
            sys.exit(1)

        return config
    except yaml.YAMLError as e:
        logger.error("Failed to parse YAML configuration: %s", YADA_CONFIG_FILE)
        logger.error("YAML Error: %s", e)
        sys.exit(1)
    except Exception as e:
        logger.error("Failed to read configuration file: %s", YADA_CONFIG_FILE)
        logger.error("Error: %s", e)
        sys.exit(1)


@dataclass
class ModelConfig:
    """Model configuration for a specific capability."""

    provider: str
    model: str
    api_key: str
    base_url: str | None = None
    reasoning: str | None = None
    max_output: int | None = None
    temperature: float | None = None


@dataclass
class SlackConfig:
    """Slack integration configuration."""
    enabled: bool = True
    user_token: str = ""
    username: str = ""
    use_deep_links: bool = False


@dataclass
class GitHubConfig:
    """GitHub integration configuration."""
    enabled: bool = True
    token: str = ""
    username: str = ""
    repos: list[str] = field(default_factory=list)  # List of "owner/repo" strings
    default_repo: str = ""  # Default repo when not specified in tool calls


@dataclass
class JiraConfig:
    """JIRA integration configuration."""
    enabled: bool = True
    server: str = ""
    email: str = ""
    api_token: str = ""
    project: str = ""


@dataclass
class FilesystemConfig:
    """Filesystem integration configuration."""
    enabled: bool = True
    max_read_mb: int = 10
    max_write_mb: int = 50


@dataclass
class SearchConfig:
    """Search integration configuration."""
    enabled: bool = True


@dataclass
class ShellConfig:
    """Shell integration configuration."""
    enabled: bool = True
    working_dir: str = "."
    deny_patterns: list[str] = field(default_factory=list)


@dataclass
class IntegrationsConfig:
    """All integration configurations."""
    slack: SlackConfig
    github: GitHubConfig
    jira: JiraConfig
    filesystem: FilesystemConfig
    search: SearchConfig
    shell: ShellConfig


@dataclass
class Settings:
    """Application settings loaded from config.yaml.

    Uses capability-based model configuration.
    """

    # Integrations
    integrations: IntegrationsConfig

    # Application settings
    log_level: str = "INFO"
    cache_ttl: int = 300
    max_search_results: int = 20
    console_trace: bool = False
    theme_mode: str = "dark"  # "dark" or "light"
    trace_file: str = ""
    metrics_db_path: str = ""  # Defaults to ~/.yada/metrics.db
    filesystem_workspace: str = ""  # Defaults to ~/.yada/workspace

    # Codegen controls
    codegen_mode: str = "operational-only"  # operational-only | disabled
    codegen_allowed_paths: list = field(default_factory=list)

    # V3: Model configurations (capability-based)
    # Maps capability name -> ModelConfig
    # Example: {"chat": ModelConfig(...), "embeddings": ModelConfig(...)}
    model_configs: Dict[str, "ModelConfig"] = field(default_factory=dict)

    @property
    def is_configured(self) -> bool:
        """Check if all required configurations are set."""
        return bool(self.integrations.slack.user_token and "chat" in self.model_configs)

    @property
    def is_github_configured(self) -> bool:
        """Check if GitHub integration is configured."""
        return bool(self.integrations.github.token and self.integrations.github.repos)

    @property
    def is_jira_configured(self) -> bool:
        """Check if JIRA integration is configured."""
        return bool(self.integrations.jira.server and self.integrations.jira.api_token)

    # Legacy properties for compatibility with existing code
    @property
    def slack_user_token(self) -> str:
        return self.integrations.slack.user_token

    @property
    def slack_username(self) -> str:
        return self.integrations.slack.username

    @property
    def github_token(self) -> str:
        return self.integrations.github.token

    @property
    def github_repo(self) -> str:
        """Return default repo or first repo for backward compatibility."""
        gh = self.integrations.github
        if gh.default_repo:
            return gh.default_repo
        return gh.repos[0] if gh.repos else ""

    @property
    def github_repos(self) -> list[str]:
        """Return list of configured GitHub repos."""
        return self.integrations.github.repos

    @property
    def github_username(self) -> str:
        return self.integrations.github.username

    @property
    def jira_server(self) -> str:
        return self.integrations.jira.server

    @property
    def jira_email(self) -> str:
        return self.integrations.jira.email

    @property
    def jira_api_token(self) -> str:
        return self.integrations.jira.api_token

    @property
    def jira_project(self) -> str:
        return self.integrations.jira.project

def _get_slack_username(token: str) -> str:
    """Get the authenticated user's username from Slack.

    Args:
        token: Slack user token

    Returns:
        Username of the authenticated user, or "user" if detection fails
    """
    try:
        ssl_context = ssl.create_default_context(cafile=certifi.where())
        client = WebClient(token=token, ssl=ssl_context)
        response = client.auth_test()
        return response.get("user", "user")
    except Exception:
        return "user"


def _detect_github_repo() -> str:
    """Attempt to detect GitHub repo from git remote.

    Returns:
        Repository in "owner/repo" format, or empty string if detection fails
    """
    try:
        import subprocess
        result = subprocess.run(
            ["git", "remote", "get-url", "origin"],
            capture_output=True,
            text=True,
            timeout=2
        )
        if result.returncode == 0:
            # Parse github.com:owner/repo.git or https://github.com/owner/repo.git
            url = result.stdout.strip()
            if "github.com" in url:
                # Extract owner/repo
                parts = url.split("github.com")[-1]
                parts = parts.strip(":/").replace(".git", "")
                return parts
    except Exception:
        pass

    return ""


def _parse_config(yaml_config: Dict[str, Any]) -> Settings:
    """Parse capability-based config format.

    Args:
        yaml_config: Loaded YAML configuration dictionary

    Returns:
        Settings instance populated from config

    Raises:
        SystemExit: If required settings are missing or invalid
    """
    # Helper functions
    def get_value(obj: Dict[str, Any], key: str, default: Any = "") -> Any:
        return obj.get(key, default)

    def get_bool(obj: Dict[str, Any], key: str, default: bool = False) -> bool:
        val = obj.get(key, default)
        if isinstance(val, bool):
            return val
        if isinstance(val, str):
            return val.lower() in ("true", "1", "yes")
        return default

    def get_int(obj: Dict[str, Any], key: str, default: int) -> int:
        val = obj.get(key, default)
        return int(val) if val is not None else default

    # Parse model configurations
    models_config = yaml_config.get("models", {})
    if not models_config:
        logger.error("'models' section is required in config.yaml")
        sys.exit(1)

    if "chat" not in models_config:
        logger.error("'models.chat' is required - this is the main agent model")
        sys.exit(1)

    # Build ModelConfig objects for each capability
    model_configs = {}
    for capability, config in models_config.items():
        if not isinstance(config, dict):
            logger.error("models.%s must be a dictionary with provider and model", capability)
            sys.exit(1)

        provider = config.get("provider")
        model = config.get("model")
        base_url = config.get("base_url", "")
        reasoning = config.get("reasoning", None)
        max_output = config.get("max_output", None)
        temperature = config.get("temperature", None)

        if not provider or not model:
            logger.error("models.%s must have 'provider' and 'model'", capability)
            sys.exit(1)

        # Get API key: priority order:
        # 1. Explicit api_key in config (not recommended - store in .env instead)
        # 2. key_name in config (REQUIRED) - specifies which env var to read
        api_key = config.get("api_key", "")
        key_name = config.get("key_name", "")

        if not api_key:
            if not key_name:
                logger.error("models.%s must have 'key_name' field", capability)
                logger.error("Provider: %s", provider)
                logger.error("Please add 'key_name' to specify which environment variable contains the API key")
                logger.error("Example: key_name: OPENAI_API_KEY")
                sys.exit(1)

            # Read API key from environment using the specified key_name
            api_key = os.getenv(key_name, "")

        if not api_key:
            logger.error("No API key found for models.%s", capability)
            logger.error("Provider: %s", provider)
            logger.error("Environment variable '%s' is not set", key_name)
            logger.error("Please add %s=your-key-here to your .env file", key_name)
            sys.exit(1)

        model_configs[capability] = ModelConfig(
            provider=provider,
            model=model,
            api_key=api_key,
            base_url=base_url,
            reasoning=reasoning,
            max_output=max_output,
            temperature=temperature,
        )

    # Integration configurations
    integrations_dict = yaml_config.get("integrations", {})

    # Slack integration
    slack_dict = integrations_dict.get("slack", {})
    slack_enabled = get_bool(slack_dict, "enabled", True)
    slack_user_token = get_value(slack_dict, "user_token", "") or os.getenv("SLACK_USER_TOKEN", "")
    if slack_enabled and not slack_user_token:
        logger.error("Slack is enabled but no user token provided.")
        logger.error("Set integrations.slack.user_token or SLACK_USER_TOKEN in your environment.")
        sys.exit(1)

    slack_username = get_value(slack_dict, "username", "")
    if slack_enabled and not slack_username:
        slack_username = _get_slack_username(slack_user_token)
    slack_use_deep_links = get_bool(slack_dict, "use_deep_links", False)

    slack_config = SlackConfig(
        enabled=slack_enabled,
        user_token=slack_user_token,
        username=slack_username,
        use_deep_links=slack_use_deep_links,
    )

    # GitHub integration
    github_dict = integrations_dict.get("github", {})
    github_enabled = get_bool(github_dict, "enabled", True)
    github_token = get_value(github_dict, "token", "") or os.getenv("GITHUB_TOKEN", "")
    github_username = get_value(github_dict, "username", "") or os.getenv("GITHUB_USERNAME", "")

    # Parse repos: support list in config, comma-separated env var, legacy single repo, or auto-detect
    github_repos: list[str] = []
    github_default_repo = get_value(github_dict, "default_repo", "")

    # Priority 1: repos list from config
    config_repos = github_dict.get("repos", [])
    if config_repos and isinstance(config_repos, list):
        github_repos = [r.strip() for r in config_repos if r and isinstance(r, str)]

    # Priority 2: GITHUB_REPOS env var (comma-separated)
    if not github_repos:
        env_repos = os.getenv("GITHUB_REPOS", "")
        if env_repos:
            github_repos = [r.strip() for r in env_repos.split(",") if r.strip()]

    # Priority 3: Legacy single repo from config
    if not github_repos:
        legacy_repo = get_value(github_dict, "repo", "")
        if legacy_repo:
            github_repos = [legacy_repo]

    # Priority 4: Auto-detect from git remote
    if not github_repos:
        detected = _detect_github_repo()
        if detected:
            github_repos = [detected]

    github_config = GitHubConfig(
        enabled=github_enabled,
        token=github_token,
        username=github_username,
        repos=github_repos,
        default_repo=github_default_repo,
    )

    # JIRA integration
    jira_dict = integrations_dict.get("jira", {})
    jira_enabled = get_bool(jira_dict, "enabled", True)
    jira_server = get_value(jira_dict, "server", "") or os.getenv("JIRA_SERVER", "")
    jira_email = get_value(jira_dict, "email", "") or os.getenv("JIRA_EMAIL", "")
    jira_api_token = get_value(jira_dict, "api_token", "") or os.getenv("JIRA_API_TOKEN", "")
    jira_project = get_value(jira_dict, "project", "") or os.getenv("JIRA_PROJECT", "")

    jira_config = JiraConfig(
        enabled=jira_enabled,
        server=jira_server,
        email=jira_email,
        api_token=jira_api_token,
        project=jira_project,
    )

    # Filesystem integration
    filesystem_dict = integrations_dict.get("filesystem", {})
    filesystem_enabled = get_bool(filesystem_dict, "enabled", True)
    filesystem_max_read_mb = get_int(filesystem_dict, "max_read_mb", 10)
    filesystem_max_write_mb = get_int(filesystem_dict, "max_write_mb", 50)

    filesystem_config = FilesystemConfig(
        enabled=filesystem_enabled,
        max_read_mb=filesystem_max_read_mb,
        max_write_mb=filesystem_max_write_mb,
    )

    # Search integration
    search_dict = integrations_dict.get("search", {})
    search_enabled = get_bool(search_dict, "enabled", True)

    search_config = SearchConfig(enabled=search_enabled)

    # Shell integration
    shell_dict = integrations_dict.get("shell", {})
    shell_enabled = get_bool(shell_dict, "enabled", True)
    shell_working_dir = get_value(shell_dict, "working_dir", ".")
    shell_deny_patterns = shell_dict.get("deny_patterns", [])

    shell_config = ShellConfig(
        enabled=shell_enabled,
        working_dir=shell_working_dir,
        deny_patterns=shell_deny_patterns,
    )

    # Build integrations config
    integrations = IntegrationsConfig(
        slack=slack_config,
        github=github_config,
        jira=jira_config,
        filesystem=filesystem_config,
        search=search_config,
        shell=shell_config,
    )

    # Application settings
    app = yaml_config.get("app", {})
    log_level = get_value(app, "log_level", "INFO").upper()
    cache_ttl = get_int(app, "cache_ttl", 300)
    max_search_results = get_int(app, "max_search_results", 20)
    console_trace = get_bool(app, "console_trace", False)
    theme_mode = get_value(app, "theme_mode", "dark").lower()

    if theme_mode not in ("dark", "light"):
        theme_mode = "dark"

    # Codegen configuration
    codegen = yaml_config.get("codegen", {})
    codegen_mode = get_value(codegen, "mode", "operational-only")
    codegen_allowed_paths = codegen.get("allowed_paths", [])

    if codegen_mode not in ("operational-only", "disabled"):
        logger.error("Invalid codegen.mode '%s'. Must be: operational-only or disabled", codegen_mode)
        sys.exit(1)

    # Paths
    paths = yaml_config.get("paths", {})
    trace_file = str(YADA_DIR / paths.get("traces_log", "traces.log"))
    filesystem_workspace = paths.get("filesystem_workspace", str(YADA_WORKSPACE))
    metrics_db_path = str(YADA_DIR / paths.get("metrics_db", "metrics.db"))

    return Settings(
        # Integrations
        integrations=integrations,
        # Application settings
        log_level=log_level,
        cache_ttl=cache_ttl,
        max_search_results=max_search_results,
        console_trace=console_trace,
        theme_mode=theme_mode,
        trace_file=trace_file,
        metrics_db_path=metrics_db_path,
        filesystem_workspace=filesystem_workspace,
        # Codegen
        codegen_mode=codegen_mode,
        codegen_allowed_paths=codegen_allowed_paths,
        # Models
        model_configs=model_configs,
    )


def get_settings() -> Settings:
    """Get application settings from YAML config and .env file.

    Configuration is read from:
    1. .env file (for API keys and secrets)
    2. ~/.yada/config.yaml (for application settings)

    Each model configuration MUST specify 'key_name' to indicate which
    environment variable contains the API key. For example:

    models:
      chat:
        provider: openai
        model: gpt-5.1
        key_name: OPENAI_API_KEY

    Common key_name values:
    - OPENAI_API_KEY
    - ANTHROPIC_API_KEY
    - GEMINI_API_KEY
    - HF_TOKEN (for HuggingFace)

    Uses capability-based model configuration format.

    Returns:
        Settings instance populated from YAML config and environment.

    Raises:
        SystemExit: If required settings are missing or config cannot be loaded.
    """
    yaml_config = _load_yaml_config()
    return _parse_config(yaml_config)
