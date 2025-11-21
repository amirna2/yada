# YADA Prompt System Architecture

This document explains how YADA's intelligence is implemented through modular, composable prompts. Following the principle from CLAUDE.md: **"Intelligence lives in prompts, not tools."**

---

## Core Principle: Intelligence in Prompts, Not Tools

### The Pattern

**Tools** describe *capabilities* (what the system can do):
```python
def slack_search(query: str) -> str:
    """Search Slack messages."""
    # Simple: returns matching messages
```

**Prompts** encode *reasoning* (how the system thinks):
```
When user asks to find decisions about a topic:
  Step 1: Search long-term memory for previous discussions
  Step 2: If memory has relevant information (score >0.7):
    - Share what we already know
    - Ask if user wants fresh live search
  Step 3: If memory is insufficient (score <0.4):
    - Automatically search Slack
    - Cross-reference with GitHub discussions
    - Synthesize results chronologically
```

### Why This Matters

1. **Reusability**: Same tool (jira_get_my_issues) works for:
   - Standup preparation (format: bullets)
   - Status reports (format: timeline)
   - Sprint planning (format: grouped by priority)
   - All reasoning is in different prompts

2. **Maintainability**: Change behavior by updating text, not code

3. **Scalability**: Add new patterns without new code

---

## Prompt Architecture: Hierarchical Composition

### Directory Structure

```
prompts/
├── core.txt                      # Universal reasoning framework
└── integrations/
    ├── slack.txt                 # Slack-specific knowledge
    ├── github.txt                # GitHub-specific knowledge
    ├── jira.txt                  # JIRA-specific knowledge
    ├── filesystem.txt            # File operations
    ├── search.txt                # Code search
    └── shell.txt                 # Shell execution
```

### Composition at Runtime

**File**: `agent/agent.py:create_yada_agent()`

```python
def create_yada_agent(settings: Settings) -> Agent:
    # Load modules as strings
    core_prompt = load_prompt_file("prompts/core.txt")
    slack_prompt = load_prompt_file("prompts/integrations/slack.txt")
    github_prompt = load_prompt_file("prompts/integrations/github.txt")
    jira_prompt = load_prompt_file("prompts/integrations/jira.txt")
    filesystem_prompt = load_prompt_file("prompts/integrations/filesystem.txt")
    search_prompt = load_prompt_file("prompts/integrations/search.txt")
    shell_prompt = load_prompt_file("prompts/integrations/shell.txt")

    # Compose final instruction set
    final_instructions = f"""
    {core_prompt}

    ## Slack Integration
    {slack_prompt}

    ## GitHub Integration
    {github_prompt}

    ## JIRA Integration
    {jira_prompt}

    ## Filesystem Operations
    {filesystem_prompt}

    ## Code Search
    {search_prompt}

    ## Shell Execution
    {shell_prompt}
    """

    # Inject template variables (URLs, etc.)
    final_instructions = template_substitute(
        final_instructions,
        workspace_path=settings.workspace_path,
        # ... other variables
    )

    # Create agent with composed instructions
    return Agent(
        name="yada",
        model=get_model(settings),
        instructions=final_instructions,
        tools=[
            slack_search,
            slack_user_status,
            slack_find_user,
            # ... all tools registered
        ],
        # ... other config
    )
```

### Benefits of Modular Composition

1. **Easy Integration Addition**: Add new integration by creating `prompts/integrations/new_tool.txt`
2. **Easy Integration Removal**: Remove integration by deleting prompt module
3. **Testable Modules**: Test individual prompt modules independently
4. **Consistent Voice**: All modules follow same style and patterns
5. **Scalable**: No prompt bloat (functions stay small)

---

## Core Prompt (core.txt)

The foundation of YADA's reasoning. Teaching universal patterns that apply across all integrations.

### Structure

```
1. ROLE & PURPOSE
   - Who YADA is
   - What YADA helps with
   - Focus on developer pain points

2. MEMORY-FIRST STRATEGY (CRITICAL)
   - ALWAYS search long-term memory first
   - Evaluate relevance scores
   - Decide: answer from memory? search live? both?

3. REASONING FRAMEWORK
   - 5-step process for all queries
   - When to search vs. answer from memory
   - When to synthesize vs. present raw results

4. TRANSPARENCY PRINCIPLES
   - Show confidence levels
   - Distinguish memory vs. live sources
   - Clear attribution
   - Explain reasoning to user

5. OUTPUT FORMAT GUIDELINES
   - Structure with headers
   - Use markdown
   - Include links and resources
   - Format for readability

6. CROSS-INTEGRATION PATTERNS
   - How systems relate to each other
   - When to search multiple systems
   - Username mapping (GitHub ≠ Slack ≠ JIRA)

7. SAFETY & ETHICS
   - When to ask for approval
   - What to never do
   - Privacy considerations
```

### Memory-First Strategy (Core Teaching)

```
CRITICAL: Every user query must follow this flow:

Step 1: ALWAYS Search Long-Term Memory FIRST
  Call: search_long_term_memory("<user's intent>")
  This checks what we already know

Step 2: Evaluate Relevance Score
  >0.7   = High confidence (likely sufficient)
  0.4-0.7 = Partial match (may need live search)
  <0.4   = Insufficient (need live search)

Step 3: Decide Based on Relevance
  If score >0.7 AND user didn't ask for current info:
    - Answer from memory
    - Offer: "I found this from 3 weeks ago.
               Want me to search live for current status?"

  If score 0.4-0.7:
    - Share what we have
    - Also do live search (parallel)
    - Show: "Here's what I remember, plus updated info"

  If score <0.4:
    - Announce: "I don't have this in memory yet"
    - Do live search
    - Announce: "Here's what I found"
    - Index results to memory

Step 4: Live Search (if needed)
  - Choose which tools to call based on intent
  - Consider parallel execution for speed
  - Mix sources for complete picture

Step 5: Index Results
  After getting live results:
    - Automatically index to memory
    - Preserve metadata (source, date, author)
    - Future queries benefit immediately
```

### Transparency Examples

From core.txt:

```
SHOWING CONFIDENCE IN RESPONSES:

Format 1 - Memory match found:
"I found this discussion from 2 weeks ago (memory score: 0.89):
 <memory content>

 This is from my indexed memory.
 Want me to search live for current status?"

Format 2 - Memory partial, doing live search:
"I have some info in memory (score: 0.62),
 but let me also search live for complete picture...

 HERE'S WHAT I REMEMBER:
 <memory content>

 HERE'S CURRENT STATUS:
 <live search results>"

Format 3 - No memory, searching live:
"I don't have this in my memory yet.
 Searching live sources...

 <live results>

 (I'll remember this for future questions)"
```

---

## Integration Prompts

Each integration teaches the agent about a specific system. Patterns vary by tool but all follow the memory-first strategy.

### Slack Integration (integrations/slack.txt)

**Teaches**:
- How Slack search syntax works
- Channel vs. DM differences
- Thread context and when to use it
- User mention mapping (critical!)
- When to post vs. retrieve

**Key Teaching**:
```
CRITICAL: User Mentions in Slack

GitHub username ≠ Slack username ≠ JIRA username

When you need to mention someone in Slack:
  Option 1: Call slack_find_user(name="<name>")
            to find correct Slack handle
  Option 2: Use full name WITHOUT @ mention
            e.g., "alice should review this"
  Option 3: Ask user for mapping if uncertain
            "I found this from GitHub user @alice-dev.
             What's her Slack handle?"

NEVER guess or blindly @mention!
```

**Example Query Patterns**:
```
User: "Find discussions about auth refactor"
Agent thinks:
  - Intent: Find Slack discussions
  - Search memory first (as always)
  - If insufficient: slack_search(
      query="auth refactor OR authentication refactor",
      days=30
    )
  - If author found in results: slack_find_user(name=<author>)
  - Index results to memory
```

### GitHub Integration (integrations/github.txt)

**Teaches**:
- GitHub search syntax (issues vs. code)
- PR structure and review process
- How PRs relate to issues and commits
- When to cross-reference with other systems

**Key Teaching**:
```
CONNECTING SYSTEMS:

When PR mentions JIRA ticket:
  1. Parse ticket key from PR description
  2. Call jira_get_issue(ticket_key)
  3. Synthesize PR + JIRA context

When user asks about GitHub activity:
  - Search Slack for related discussions
  - Map GitHub username → Slack handle
  - Show complete timeline
```

### JIRA Integration (integrations/jira.txt)

**Teaches**:
- JIRA search with JQL
- Ticket vs. Epic vs. Story differences
- Standup formatting from ticket data
- Status and priority meanings in company's context

**Key Teaching**:
```
STANDUP FORMATTING:

When user asks: "Prepare my standup"
  Step 1: Call jira_get_my_issues(days_back=2)
  Step 2: Format with status indicators:
    ✅ Completed: [TICKET] Title
    🔄 In Progress: [TICKET] Title (% complete)
    🚫 Blocked: [TICKET] Title (reason)
  Step 3: For each key ticket, optionally get details
  Step 4: Offer user to add manual items
```

### Filesystem Integration (integrations/filesystem.txt)

**Teaches**:
- Permission model (workspace vs. outside)
- When to ask for approval
- Safe file operations
- PDF analysis capabilities

**Key Teaching**:
```
PERMISSION MODEL:

Files in ~/.yada/workspace: Always allowed to write

Files outside workspace:
  - Read: Always allowed
  - Write: Ask user once per session
    - Cache approval in session memory
    - Clear on REPL exit
  - Show draft to user before writing:
    "I want to write this to <path>. OK? (y/n)"

Never write to system paths or homes of other users
```

### Code Search Integration (integrations/search.txt)

**Teaches**:
- Ripgrep vs. grep differences
- When to use code_search vs. github_search_code
- File pattern filtering
- Regex syntax expectations

**Key Teaching**:
```
CHOOSING SEARCH TOOL:

For LOCAL code search:
  Use: code_search(pattern, file_pattern)
  Example: code_search(pattern="authenticate\\(", file_pattern="*.py")

For REPOSITORY code search:
  Use: github_search_code(pattern, file_pattern)
  Example: github_search_code(pattern="authenticate", file_pattern="*.py")

When user wants complete picture:
  - Search LOCAL code (via code_search)
  - Search GITHUB code (via github_search_code)
  - Compare and synthesize differences
```

### Shell Execution (integrations/shell.txt)

**Teaches**:
- Model restrictions (GPT-5+ only)
- Command syntax and limitations
- When shell is better than other tools
- Safety practices

**Key Teaching**:
```
SHELL EXECUTION:

Available ONLY on GPT-5+ models

Prefer native tools when available:
  - For file operations: Use filesystem_* tools
  - For Git operations: Use github_* tools
  - For Slack: Use slack_* tools

Use shell ONLY for:
  - Complex find/grep patterns
  - Piping operations
  - Custom scripts
  - System queries

Example: Finding Python files modified in last 7 days
  shell_execute("find . -name '*.py' -mtime -7")

DANGEROUS COMMANDS ARE BLOCKED:
  rm -rf /
  shutdown -h
  fork bombs
  (full list in implementation)
```

---

## Template Variables

Prompts use template variables for dynamic content:

**File**: `utils/promptkit.py:load_prompts()`

```python
template_vars = {
    "workspace_path": settings.workspace_path,
    "active_integrations": get_active_integrations(settings),
    "company_context": settings.company_context,
    "model_name": settings.model_name,
    "max_api_calls_per_session": settings.max_api_calls,
}

final_instructions = template_substitute(
    composed_prompt,
    **template_vars
)
```

**In Prompts**:
```
{workspace_path}
Your workspace directory (where saved files go):
{{WORKSPACE_PATH}}

Always save user-generated reports and exports there.
```

---

## Prompt Loading & Caching

**File**: `utils/promptkit.py`

```python
def load_prompt_modules(modules: List[str]) -> str:
    """Load and compose prompt modules."""

    prompts = {}
    for module_path in modules:
        # Cache prompts after first load
        if module_path not in PROMPT_CACHE:
            full_path = f"prompts/{module_path}"
            with open(full_path) as f:
                PROMPT_CACHE[module_path] = f.read()

        prompts[module_path] = PROMPT_CACHE[module_path]

    # Compose all modules
    return compose(prompts)
```

**Implications**:
- Prompts loaded once at startup
- Composited at initialization
- Cannot be changed without REPL restart
- Fast runtime (no file I/O per query)

---

## Prompt Design Principles

### 1. Use Frameworks, Not Cases

**Bad** (case-based):
```
If user mentions GitHub PR:
  - Search for GitHub PR
If user mentions JIRA ticket:
  - Search for JIRA ticket
If user mentions Slack:
  - Search Slack
```

**Good** (framework-based):
```
When user asks about a system reference:
  Step 1: Identify the reference type (GitHub PR, JIRA ticket, etc.)
  Step 2: Get details from that system
  Step 3: Check if mentioned in other systems
  Step 4: Synthesize cross-system timeline
```

The framework teaches YADA *how to think* about references, not just specific cases.

### 2. Teach Reasoning, Not Rules

**Bad** (rules):
```
Rule 1: Always search memory first
Rule 2: If score >0.7, answer from memory
Rule 3: If score <0.4, do live search
```

**Good** (reasoning):
```
Memory-first strategy:
  Reasoning: We want fast responses, avoid redundant API calls,
             and build up long-term institutional knowledge.

  How it works:
    1. Ask memory if we know about this
    2. Evaluate confidence in what memory knows
    3. If confident, answer from memory + offer live search option
    4. If uncertain, do live search + add to memory
    5. This loop improves over time
```

The prompt teaches *why*, so agent can adapt to new situations.

### 3. Use Examples for Clarity

Each integration prompt includes examples:

```
Example: Finding discussions about PR #456

When user says: "Find context for PR #456"

Your reasoning:
  1. Get PR details from GitHub
  2. Extract key info (title, author, date, description)
  3. Use that info to search Slack for discussions
  4. Look for mentions of PR number, title, author
  5. Synthesize timeline

Your actions:
  - Call github_get_pr(456)
  - Call slack_find_user(author_name)
  - Call slack_search(query="<title> OR PR #456", from_user=<author>)
  - Synthesize response with timeline
```

Examples show the reasoning in action.

### 4. Explicit About Constraints

```
CONSTRAINTS & LIMITATIONS:

Shell execution available ONLY on GPT-5+ models
  - If model is GPT-4 or earlier, explain to user
  - Suggest alternative tools instead

Slack requires configured token
  - If Slack not configured, skip Slack searches
  - Tell user which tools are unavailable

GitHub private repositories
  - Can only search repos with access
  - Explain permission errors clearly
```

---

## Testing Prompts

Prompts can be tested independently before integration:

**Pattern**:
```python
def test_jira_prompt_standup_formatting():
    """Test that JIRA prompt teaches standup formatting."""
    jira_prompt = load_prompt("integrations/jira.txt")

    # Check that prompt teaches the pattern
    assert "✅ Completed" in jira_prompt
    assert "🔄 In Progress" in jira_prompt
    assert "jira_get_my_issues" in jira_prompt
    assert "days_back" in jira_prompt

def test_slack_prompt_username_mapping():
    """Test that Slack prompt teaches username mapping."""
    slack_prompt = load_prompt("integrations/slack.txt")

    assert "GitHub username ≠ Slack username" in slack_prompt
    assert "slack_find_user" in slack_prompt
```

---

## Adding a New Integration: Step-by-Step Example

Let's say we want to add Linear (issue tracking) integration:

### Step 1: Create Tool Implementation
**File**: `tools/linear.py`

```python
def linear_get_issue_impl(issue_id: str) -> str:
    """Get issue details from Linear."""
    # ... implementation
    return json.dumps(...)

@function_tool
def linear_get_issue(issue_id: str) -> str:
    """Get Linear issue details."""
    return linear_get_issue_impl(issue_id)
```

### Step 2: Register Tool
**File**: `agent/tools_registry.py`

```python
TOOLS_REGISTRY = {
    # ... existing tools
    "linear_get_issue": linear_get_issue_impl,
}
```

### Step 3: Create Prompt Module
**File**: `prompts/integrations/linear.txt`

```
## Linear Integration

Linear is our issue tracking system.
Use it to:
- Get issue details (linear_get_issue)
- Understand requirements and acceptance criteria
- See issue activity and comments

CONNECTING TO OTHER SYSTEMS:

When issue mentions GitHub PR:
  1. Extract PR number from issue
  2. Call github_get_pr(pr_number)
  3. Synthesize issue + PR context

When user asks about Linear issues:
  - Cross-reference with Slack discussions
  - Find when decisions were made
  - Show complete timeline

FORMATTING:

For status reports, format Linear issues like JIRA:
  ✅ Completed: [LIN-123] Title
  🔄 In Progress: [LIN-124] Title
  🚫 Blocked: [LIN-125] Title (reason)
```

### Step 4: Add to Agent Composition
**File**: `agent/agent.py`

```python
linear_prompt = load_prompt_file("prompts/integrations/linear.txt")

final_instructions = f"""
{core_prompt}

{slack_prompt}
{github_prompt}
{jira_prompt}

## Linear Integration
{linear_prompt}

{filesystem_prompt}
{search_prompt}
{shell_prompt}
"""
```

### Step 5: Add Configuration
**File**: `utils/config.py:Settings`

```python
@dataclass
class Settings:
    # ... existing config

    linear:
        api_key: str = ""
        workspace: str = ""
```

Done! YADA now has Linear integration, taught through the prompt.

---

## Updating Prompts

To improve YADA's behavior:

1. **Identify the gap**: What isn't working well?
2. **Find the relevant prompt**: Which module should teach this?
3. **Update the prompt**: Add reasoning, examples, or constraints
4. **Restart REPL**: Prompts reload on agent initialization
5. **Test**: Try the improved behavior

**Example**: If YADA isn't finding enough Slack context:

Original prompt taught:
```
slack_search(query="<keyword>", days=30)
```

Improved prompt teaches:
```
For finding complete context:
  1. Search by keyword
  2. Search by author
  3. Search by date (narrow range around decision)
  4. Synthesize all results chronologically

Example: Finding auth refactor decision
  - slack_search(query="authentication refactor", days=60)
  - slack_search(query="auth refactor", from_user="<author>")
  - slack_search(query="oauth", days=30)
  - Combine and deduplicate results
```

Now YADA searches more thoroughly because the prompt teaches the pattern.

---

## Summary

YADA's intelligence comes from carefully designed prompts that teach:

1. **Memory-first strategy** - How to use long-term memory effectively
2. **Reasoning frameworks** - How to think about different types of queries
3. **Integration knowledge** - How each system works and relates to others
4. **Best practices** - How to ask questions, handle errors, be transparent

The prompts are:
- **Modular** - Each integration has its own module
- **Composable** - Combined at runtime into final instruction set
- **Testable** - Each module can be tested independently
- **Updatable** - Change behavior without touching code
- **Scalable** - Add new integrations by adding new modules

See [ARCHITECTURE.md](ARCHITECTURE.md) for how this system is implemented technically, and [USE_CASES.md](USE_CASES.md) for examples of these prompts in action.
