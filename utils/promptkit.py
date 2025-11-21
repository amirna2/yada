"""Simple prompt template rendering utility.

This module provides utilities for rendering prompt templates with variable substitution.
Variables in templates are specified using curly braces: {variable_name} or {obj.attribute}.
"""

import re
from pathlib import Path

_pat = re.compile(r"\{([a-zA-Z0-9_\.]+)\}")


def _get(ctx, path):
    """Get a value from context using dot notation.

    Args:
        ctx: Context object or dictionary
        path: Dot-separated path to the value (e.g., "settings.slack_username")

    Returns:
        The value at the specified path

    Raises:
        AttributeError: If the path doesn't exist in the context
        KeyError: If a key doesn't exist in a dictionary
    """
    cur = ctx
    for p in path.split("."):
        cur = cur[p] if isinstance(cur, dict) else getattr(cur, p)
    return cur


def render(path, vars):
    """Render a prompt template with variable substitution.

    Args:
        path: Path to the template file (relative or absolute)
        vars: Context object or dictionary containing variable values

    Returns:
        Rendered template string with variables substituted

    Example:
        >>> render("prompts/greeting.txt", {"name": "Alice"})
        "Hello, Alice!"
    """
    txt = Path(path).read_text(encoding="utf-8")
    return _pat.sub(lambda m: str(_get(vars, m.group(1))), txt)


def load_prompt_modules(module_files: list[str], template_vars: dict = None) -> str:
    """Load and compose prompt from multiple module files.

    This function implements the modular prompt system where prompts are split into:
    - core.txt: Universal reasoning principles
    - integrations/*.txt: Integration-specific patterns and knowledge

    Args:
        module_files: List of module file paths relative to prompts/ directory
                     Example: ["core.txt", "integrations/slack.txt"]
        template_vars: Optional dict of variables to inject into the prompt
                      Example: {"common_channels": "eng, product, design"}

    Returns:
        Composed prompt string with all modules joined and variables injected

    Raises:
        FileNotFoundError: If a module file doesn't exist

    Example:
        >>> load_prompt_modules(
        ...     ["core.txt", "integrations/slack.txt"],
        ...     {"common_channels": "eng, product"}
        ... )
        "<role>You are YADA...</role>\\n\\n<slack_integration>..."
    """
    # Get base prompts directory (relative to this file's location)
    base_path = Path(__file__).parent.parent / "prompts"

    sections = []
    for file in module_files:
        file_path = base_path / file

        if not file_path.exists():
            raise FileNotFoundError(f"Prompt module not found: {file_path}")

        content = file_path.read_text(encoding='utf-8').strip()
        sections.append(content)

    # Compose all sections with double newlines between them
    composed_prompt = "\n\n".join(sections)

    # Apply template variables if provided
    if template_vars:
        composed_prompt = _pat.sub(
            lambda m: str(_get(template_vars, m.group(1))),
            composed_prompt
        )

    return composed_prompt
