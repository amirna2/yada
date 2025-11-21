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
        print(f"[ERROR] Configuration file not found: {YADA_CONFIG_FILE}")
        print(f"\nPlease create a config.yaml file with your API keys and settings.")
        print(f"You can use config.yaml.template as a reference.")
        print(f"\nTo use a different location, run: ./yada.sh --config /path/to/config.yaml")
        sys.exit(1)

    try:
        with open(YADA_CONFIG_FILE, 'r', encoding='utf-8') as f:
            config = yaml.safe_load(f)

        if config is None:
            print(f"[ERROR] Configuration file is empty: {YADA_CONFIG_FILE}")
            print(f"Please add your API keys and settings to {YADA_CONFIG_FILE}")
            sys.exit(1)

        return config
    except yaml.YAMLError as e:
        print(f"[ERROR] Failed to parse YAML configuration: {YADA_CONFIG_FILE}")
        print(f"YAML Error: {e}")
        sys.exit(1)
    except Exception as e:
        print(f"[ERROR] Failed to read configuration file: {YADA_CONFIG_FILE}")
        print(f"Error: {e}")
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
    shell_tool_enabled: bool = False

@dataclass
class Settings:
    """Application settings loaded from config.yaml.

    Uses capability-based model configuration.
    """

    # Slack integration (REQUIRED)
    slack_user_token: str
    slack_username: str = ""
    slack_use_deep_links: bool = False

    # GitHub integration (OPTIONAL)
    github_token: str = ""
    github_repo: str = ""
    github_username: str = ""

    # JIRA integration (OPTIONAL)
    jira_server: str = ""
    jira_email: str = ""
    jira_api_token: str = ""
    jira_project: str = ""

    # Application settings
    log_level: str = "INFO"
    cache_ttl: int = 300
    max_search_results: int = 20
    console_trace: bool = False
    theme_mode: str = "dark"  # "dark" or "light"
    trace_file: str = ""
    metrics_db_path: str = ""  # Defaults to ~/.yada/metrics.db

    # Filesystem configuration
    filesystem_workspace: str = ""  # Defaults to ~/.yada/workspace
    filesystem_max_read_mb: int = 10
    filesystem_max_write_mb: int = 50

    # Shell/operational codegen security controls
    shell_enabled: bool = True
    shell_working_dir: str = "."
    shell_deny_patterns: list = field(default_factory=list)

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
        return bool(self.slack_user_token and "chat" in self.model_configs)

    @property
    def is_github_configured(self) -> bool:
        """Check if GitHub integration is configured."""
        return bool(self.github_token and self.github_repo)

    @property
    def is_jira_configured(self) -> bool:
        """Check if JIRA integration is configured."""
        return bool(self.jira_server and self.jira_api_token)

    @property
    def is_shell_tool_enabled(self) -> bool:
        """Check if shell tool is enabled in settings."""

        return self.shell_enabled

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
        print(f"[ERROR] 'models' section is required in config.yaml")
        sys.exit(1)

    if "chat" not in models_config:
        print(f"[ERROR] 'models.chat' is required - this is the main agent model")
        sys.exit(1)

    # Build ModelConfig objects for each capability
    model_configs = {}
    for capability, config in models_config.items():
        if not isinstance(config, dict):
            print(f"[ERROR] models.{capability} must be a dictionary with provider and model")
            sys.exit(1)

        provider = config.get("provider")
        model = config.get("model")
        base_url = config.get("base_url", "")
        reasoning = config.get("reasoning", None)
        max_output = config.get("max_output", None)
        temperature = config.get("temperature", None)
        shell_tool_enabled = config.get("shell_tool_enabled", False)

        if not provider or not model:
            print(f"[ERROR] models.{capability} must have 'provider' and 'model'")
            sys.exit(1)

        # Get API key: priority order:
        # 1. Explicit api_key in config (not recommended - store in .env instead)
        # 2. key_name in config (REQUIRED) - specifies which env var to read
        api_key = config.get("api_key", "")
        key_name = config.get("key_name", "")

        if not api_key:
            if not key_name:
                print(f"[ERROR] models.{capability} must have 'key_name' field")
                print(f"       Provider: {provider}")
                print(f"       Please add 'key_name' to specify which environment variable contains the API key")
                print(f"       Example: key_name: OPENAI_API_KEY")
                sys.exit(1)

            # Read API key from environment using the specified key_name
            api_key = os.getenv(key_name, "")

        if not api_key:
            print(f"[ERROR] No API key found for models.{capability}")
            print(f"       Provider: {provider}")
            print(f"       Environment variable '{key_name}' is not set")
            print(f"       Please add {key_name}=your-key-here to your .env file")
            sys.exit(1)

        model_configs[capability] = ModelConfig(
            provider=provider,
            model=model,
            api_key=api_key,
            base_url=base_url,
            reasoning=reasoning,
            max_output=max_output,
            temperature=temperature,
            shell_tool_enabled=shell_tool_enabled,
        )

    # Integration configurations
    integrations = yaml_config.get("integrations", {})

    # Slack integration
    slack_config = integrations.get("slack", {})
    slack_user_token = get_value(slack_config, "user_token", "")
    if not slack_user_token:
        print(f"[ERROR] 'integrations.slack.user_token' is required in {YADA_CONFIG_FILE}")
        sys.exit(1)

    slack_username = get_value(slack_config, "username", "")
    if not slack_username:
        slack_username = _get_slack_username(slack_user_token)
    slack_use_deep_links = get_bool(slack_config, "use_deep_links", False)

    # GitHub integration
    github_config = integrations.get("github", {})
    github_token = get_value(github_config, "token", "")
    github_repo = get_value(github_config, "repo", "") or _detect_github_repo()
    github_username = get_value(github_config, "username", "")

    # JIRA integration
    jira_config = integrations.get("jira", {})
    jira_server = get_value(jira_config, "server", "")
    jira_email = get_value(jira_config, "email", "")
    jira_api_token = get_value(jira_config, "api_token", "")
    jira_project = get_value(jira_config, "project", "")

    # Application settings
    app = yaml_config.get("app", {})
    log_level = get_value(app, "log_level", "INFO").upper()
    cache_ttl = get_int(app, "cache_ttl", 300)
    max_search_results = get_int(app, "max_search_results", 20)
    console_trace = get_bool(app, "console_trace", False)
    theme_mode = get_value(app, "theme_mode", "dark").lower()

    if theme_mode not in ("dark", "light"):
        theme_mode = "dark"

    # Shell configuration
    shell = yaml_config.get("shell", {})
    shell_enabled = get_bool(shell, "enabled", True)
    shell_working_dir = get_value(shell, "working_dir", ".")
    shell_deny_patterns = shell.get("deny_patterns", [])

    # Codegen configuration
    codegen = yaml_config.get("codegen", {})
    codegen_mode = get_value(codegen, "mode", "operational-only")
    codegen_allowed_paths = codegen.get("allowed_paths", [])

    if codegen_mode not in ("operational-only", "disabled"):
        print(f"[ERROR] Invalid codegen.mode '{codegen_mode}'. Must be: operational-only or disabled")
        sys.exit(1)

    # Filesystem configuration
    filesystem = yaml_config.get("filesystem", {})
    filesystem_max_read_mb = get_int(filesystem, "max_read_mb", 10)
    filesystem_max_write_mb = get_int(filesystem, "max_write_mb", 50)

    # Paths
    paths = yaml_config.get("paths", {})
    trace_file = str(YADA_DIR / paths.get("traces_log", "traces.log"))
    filesystem_workspace = paths.get("filesystem_workspace", str(YADA_WORKSPACE))
    metrics_db_path = str(YADA_DIR / paths.get("metrics_db", "metrics.db"))

    return Settings(
        # Slack
        slack_user_token=slack_user_token,
        slack_username=slack_username,
        slack_use_deep_links=slack_use_deep_links,
        # GitHub
        github_token=github_token,
        github_repo=github_repo,
        github_username=github_username,
        # JIRA
        jira_server=jira_server,
        jira_email=jira_email,
        jira_api_token=jira_api_token,
        jira_project=jira_project,
        # Application settings
        log_level=log_level,
        cache_ttl=cache_ttl,
        max_search_results=max_search_results,
        console_trace=console_trace,
        theme_mode=theme_mode,
        trace_file=trace_file,
        metrics_db_path=metrics_db_path,
        # Filesystem
        filesystem_workspace=filesystem_workspace,
        filesystem_max_read_mb=filesystem_max_read_mb,
        filesystem_max_write_mb=filesystem_max_write_mb,
        # Shell/Codegen
        shell_enabled=shell_enabled,
        shell_working_dir=shell_working_dir,
        shell_deny_patterns=shell_deny_patterns,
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
