# YADA Architecture & Core Design

## Overview

YADA (Yet Another Developer Assistant) is a **single-agent system** designed to solve a fundamental developer problem: **information fragmentation**. Critical context is scattered across Slack conversations, GitHub PRs/issues, JIRA tickets, code repositories, and past discussions. YADA unifies this fragmented context into a single, intelligent interface.

## Core Purpose

YADA handles everything "**around**" coding—not the coding itself, but the supporting activities that consume developer time:

- **Knowledge Retrieval**: "What did we decide about authentication last month?"
- **Software Archeology**: "Find all discussions about the auth refactor across Slack and GitHub"
- **Context Synthesis**: "Show me this PR with relevant Slack discussions and JIRA details"
- **Summarization**: "Draft my standup from JIRA activity"
- **Team Communication**: "Post a message to #engineering about the rollout status"

## Value Propositions

| Problem | YADA Solution |
|---------|---------------|
| Context switching between tools | Unified search across Slack, GitHub, JIRA, memory |
| Information scattered across time | Semantic search finds relevant older discussions |
| Cross-tool relationships hidden | Connects GitHub PR → Slack discussion → JIRA ticket |
| Time spent searching instead of working | Memory-first architecture enables fast responses |
| Disconnected team context | Long-term memory preserves decisions and discussions |

---

## System Architecture

### Single-Agent Design with Modular Prompts

YADA uses a **monolithic agent** with **modular prompt composition** rather than multiple specialized agents.

```
┌─────────────────────────────────────────────────────┐
│                   YADA Agent                        │
│                                                     │
│  Single OpenAI Agents SDK Agent with:               │
│  - Core reasoning framework (prompts/core.txt)      │
│  - Integration-specific knowledge modules           │
│  - All tools (Slack, GitHub, JIRA, Memory, etc.)    │
│  - Parallel tool execution capability               │
└─────────────────────────────────────────────────────┘
           ↓                ↓                ↓
    ┌──────────────┐  ┌──────────────┐  ┌──────────────┐
    │ Slack Tools  │  │ GitHub Tools │  │ JIRA Tools   │
    └──────────────┘  └──────────────┘  └──────────────┘
           ↓                ↓                ↓
    ┌──────────────────────────────────────────────────┐
    │         Vector Memory (ChromaDB)                 │
    │  Semantic search + relevance scoring             │
    └──────────────────────────────────────────────────┘
           ↓                ↓                ↓
    ┌──────────────┐  ┌──────────────┐  ┌──────────────┐
    │ Slack API    │  │ GitHub API   │  │ JIRA API     │
    └──────────────┘  └──────────────┘  └──────────────┘
```

**Why single agent?**

1. **Unified reasoning** - Agent understands cross-integration patterns from core prompt
2. **Simpler state management** - One conversation history, one memory context
3. **Better learning** - Memory indexes improve over time for all queries
4. **Modular intelligence** - Add/remove integrations via prompt modules, not new agents

### Memory-First Architecture (Core Pattern)

Every query follows this flow:

```
User Query
    ↓
┌───────────────────────────────────┐
│ ALWAYS Search Long-Term Memory    │
│ (Semantic search via ChromaDB)    │
└───────────────────────────────────┘
    ↓
┌───────────────────────────────────┐
│ Evaluate Relevance Score          │
│ - >0.7 = High confidence          │
│ - 0.4-0.7 = Partial match         │
│ - <0.4 = Insufficient             │
└───────────────────────────────────┘
    ↓
┌───────────────────────────────────┐
│ Decide: Answer from memory?       │
│ Search live sources?              │
│ Both?                             │
└───────────────────────────────────┘
    ↓
┌───────────────────────────────────┐
│ Execute Live Searches (if needed) │
│ (Parallel tool calls)             │
└───────────────────────────────────┘
    ↓
┌───────────────────────────────────┐
│ Synthesize Results                │
│ - Distinguish memory vs. live     │
│ - Show confidence levels          │
│ - Clear attribution               │
└───────────────────────────────────┘
    ↓
┌───────────────────────────────────┐
│ Index Results to Long-Term Memory │
│ (Automatic on tool results)       │
└───────────────────────────────────┘
    ↓
Response to User
```

**Implications**:
- First query about topic may be slower (searches live sources)
- Subsequent queries about same topic are fast (served from memory)
- System self-improves: more usage = better memory = faster responses
- Reduces API load (memory hits don't require API calls)

### Agent Lifecycle & Execution Flow

```
1. User launches YADA
   ↓
2. Load configuration (config.yaml)
   - API credentials
   - Integration settings (Slack, GitHub, JIRA)
   - Model preferences
   ↓
3. Initialize Agent
   - Compose prompts from modules
   - Register all tools
   - Configure LiteLLM for provider selection
   ↓
4. Start REPL Session
   - SQLite persistence for history
   - Prompt Toolkit for interactive CLI
   ↓
5. User enters query
   ↓
6. Agent Processing (OpenAI Agents SDK)
   ├─ Parse intent and reasoning requirements
   ├─ Call search_long_term_memory (ALWAYS)
   ├─ Evaluate relevance
   ├─ Call live tools as needed (parallel when possible)
   ├─ Stream response back to user
   └─ Index results to vector memory
   ↓
7. Loop: Wait for next query
   ↓
8. On exit: Persist history and session data
```

**File locations**:
- Agent creation: `agent/agent.py:create_yada_agent()`
- REPL loop: `ui/ui.py:start_repl()`
- Tool execution: `agent/tools_registry.py`

---

## Core Architectural Patterns

### 1. Tool Implementation Pattern: Business Logic Separation

All tools follow a **two-layer pattern** that separates business logic from SDK decorators:

```python
# Layer 1: Business Logic (testable, reusable)
def slack_search_impl(query: str, channels: List[str] = None) -> str:
    """Core implementation of Slack message search."""
    client = get_slack_client()
    results = client.conversations_history(...)
    return format_results(results)

# Layer 2: SDK Wrapper (decorator, registry binding)
@function_tool
def slack_search(query: str, channels: List[str] = None) -> str:
    """Search Slack messages for keywords and topics.

    Args:
        query: Search terms (supports Slack syntax)
        channels: Optional list of channels to search in
    """
    return slack_search_impl(query, channels)

# Registry mapping for fast-path execution
TOOLS_REGISTRY = {
    "slack_search": slack_search_impl,
    # ...
}
```

**Benefits**:
- **Testability**: Test `_impl` functions without SDK decorators
- **Direct invocation**: Tools can call other tools directly via registry
- **Clean separation**: Business logic decoupled from OpenAI SDK
- **Reusability**: `_impl` functions can be called from other contexts

**File**: `agent/tools_registry.py` maintains master mapping

### 2. Cross-Integration Intelligence

The agent understands system boundaries and relationships through the prompts:

**Key Rules Taught in Prompts**:

1. **Username Mapping**:
   - GitHub username ≠ Slack username ≠ JIRA username
   - Use `slack_find_user()` to map external → Slack username
   - Never blindly @mention without verification

2. **Reference Patterns**:
   - GitHub PR #123 can be mentioned in Slack
   - JIRA ticket PROJ-123 can be linked in GitHub PR
   - Author of GitHub PR might have different Slack handle

3. **Workflow Synthesis**:
   - GitHub PR description mentions JIRA ticket
   - Search Slack for discussions about that JIRA ticket
   - Connect timeline: decision → implementation → review

**Example from prompts/integrations/slack.txt**:
```
When user mentions a GitHub PR in Slack context:
  1. Note the PR number and title
  2. Call github_get_pr() to get full details
  3. Search Slack for discussions:
     - PR number (#123)
     - PR title keywords
     - Author name (via slack_find_user)
  4. Synthesize timeline showing PR + Slack context
```

### 3. Modular Prompt Architecture

Prompts are composed at runtime from modules, enabling:

**Directory Structure**:
```
prompts/
├── core.txt                   # Universal reasoning (5-step framework)
└── integrations/
    ├── slack.txt              # Slack-specific knowledge
    ├── github.txt             # GitHub-specific knowledge
    ├── jira.txt               # JIRA-specific knowledge
    ├── filesystem.txt         # Filesystem operations & permissions
    ├── search.txt             # Code search with ripgrep
    └── shell.txt              # Shell command execution
```

**Composition at Runtime**:
```python
def create_yada_agent(settings: Settings) -> Agent:
    # Load modules
    core_prompt = load_prompt("core.txt")
    slack_prompt = load_prompt("integrations/slack.txt")
    github_prompt = load_prompt("integrations/github.txt")
    # ... etc

    # Compose final instruction set
    final_instructions = f"""
    {core_prompt}

    ## Slack Integration
    {slack_prompt}

    ## GitHub Integration
    {github_prompt}

    ...
    """

    return Agent(
        instructions=final_instructions,
        tools=[...all_tools...],
        ...
    )
```

**Benefits**:
- Add/remove integrations without touching core reasoning
- Test individual modules independently
- Maintain consistency across integrations
- Scale without prompt bloat

### 4. Session-Based Permission Caching

Filesystem write operations outside workspace require user confirmation, with **session-scoped caching**:

```python
class FilesystemSession:
    def __init__(self):
        self.approved_paths = {}  # Cached approvals

    def write_file(path: str, content: str):
        if is_outside_workspace(path):
            if path not in self.approved_paths:
                # Ask user (once per session)
                if not user_approves():
                    return error
                self.approved_paths[path] = True

        # Write to disk
        return write(path, content)

    def on_repl_exit(self):
        self.approved_paths.clear()  # Clear on exit
```

**Properties**:
- User confirms each destination path once per session
- No persistent permission storage (security)
- Convenient for batch operations
- Clears on REPL restart

**File**: `tools/filesystem.py:FilesystemSession`

### 5. Tools Registry for Fast-Path Execution

Master registry maps tool names to `_impl` functions for direct invocation:

```python
TOOLS_REGISTRY = {
    # Slack
    "slack_search": slack_search_impl,
    "slack_user_status": slack_user_status_impl,
    "slack_post_message": slack_post_message_impl,
    "slack_find_user": slack_find_user_impl,

    # GitHub
    "github_search_issues": github_search_issues_impl,
    "github_get_pr": github_get_pr_impl,
    "github_search_code": github_search_code_impl,
    "github_list_commits": github_list_commits_impl,
    "github_get_user_activity": github_get_user_activity_impl,

    # JIRA
    "jira_get_my_issues": jira_get_my_issues_impl,
    "jira_get_issue": jira_get_issue_impl,
    "jira_get_issue_activity": jira_get_issue_activity_impl,
    "jira_search_issues": jira_search_issues_impl,

    # Memory & Indexing
    "search_long_term_memory": search_long_term_memory_impl,
    "index_to_memory": index_to_memory_impl,

    # Filesystem
    "filesystem_write": filesystem_write_impl,
    "filesystem_read": filesystem_read_impl,
    "filesystem_append": filesystem_append_impl,
    "filesystem_list": filesystem_list_impl,

    # Search & Shell
    "code_search": code_search_impl,
    "file_find": file_find_impl,
    "shell_execute": shell_execute_impl,
}
```

**Used By**:
- Agent for tool execution
- Post-processing for fallback implementations
- Testing for isolated function calls

---

## Vector Memory System

### Architecture

```
┌─────────────────────────────────────────┐
│      User Query or Tool Result          │
└─────────────────────────────────────────┘
               ↓
┌─────────────────────────────────────────┐
│  OpenAI text-embedding-3-small          │
│  (Embed text into 1536-dim vectors)     │
└─────────────────────────────────────────┘
               ↓
┌─────────────────────────────────────────┐
│      ChromaDB Vector Store              │
│  - Persistent in ~/.yada/vector_db      │
│  - Cosine similarity search             │
│  - Metadata preservation                │
└─────────────────────────────────────────┘
               ↓
┌─────────────────────────────────────────┐
│   Relevance Scoring (0.0 - 1.0)         │
│   >0.7 = High confidence                │
│   0.4-0.7 = Partial match               │
│   <0.4 = Insufficient                   │
└─────────────────────────────────────────┘
```

### Data Flow

**On Tool Result**:
1. Tool returns ToolResponse with content
2. Indexer extracts text chunks (preserves metadata: source, channel, date, author)
3. Embeddings generated via OpenAI
4. Stored in ChromaDB with metadata

**On User Query**:
1. Query embedded using same model
2. ChromaDB searches stored embeddings (cosine similarity)
3. Returns top-K results with relevance scores
4. Agent evaluates scores → decides memory vs. live search

### Key Features

- **Self-Learning**: More queries = more indexed content = better future searches
- **Semantic Understanding**: Finds relevant discussions even with different wording
- **Metadata Tracking**: Remembers source (Slack/GitHub/JIRA), channel, author, date
- **Session Persistence**: Survives REPL restarts (stored in ~/.yada/vector_db)
- **Cost Reduction**: Memory hits avoid API calls to live services

**File**: `memory/vector_memory.py:VectorMemory`

---

## Configuration System

### Single Source of Truth: ~/.yada/config.yaml

No environment variables or .env files. All configuration in YAML:

```yaml
providers:
  openai:
    api_key: your-openai-key
    default_model: gpt-5.1
    pdf_analysis_model: gpt-4o-mini

  anthropic:
    api_key: your-anthropic-key
    default_model: claude-haiku-4-5-20251001

active_provider: openai  # Which provider to use for main agent

integrations:
  slack:
    user_token: xoxp-...
    username: ""  # Auto-detected from token

  github:
    token: ghp-...
    repo: owner/repo  # Auto-detected from git remote

  jira:
    server: https://domain.atlassian.net
    email: user@example.com
    api_token: token
    project: PROJECT_KEY

app:
  log_level: INFO
  cache_ttl: 300
  theme_mode: dark

filesystem:
  max_read_mb: 10
  max_write_mb: 50

paths:
  workspace: workspace  # ~/.yada/workspace
  vector_db: vector_db  # ~/.yada/vector_db
  history_file: history
  sessions_db: sessions.db
```

**File**: `utils/config.py:Settings` (dataclass)

**Auto-Detection**:
- Slack username from API token
- GitHub repo from git remote (if not specified)
- Sensible defaults for all paths

---

## Design Philosophy: Intelligence in Prompts

From CLAUDE.md, the guiding principle:

> **Intelligence lives in prompts, not tools. Keep logic in the system prompt.**

### Application in YADA

**Tools provide CAPABILITIES**:
```python
def slack_search(query: str) -> str:
    """Search Slack messages."""
    # Simple: returns matching messages

def github_get_pr(number: int) -> str:
    """Get PR details."""
    # Simple: returns PR info
```

**Prompts provide REASONING**:
```
## Standup Creation Workflow

When user asks for standup:
  Step 1: Understand scope (days_back=1-2)
  Step 2: Call jira_get_my_issues() with days_back parameter
  Step 3: For key tickets, call jira_get_issue_activity()
  Step 4: Format as bullets with status emojis:
    ✅ Completed: [TICKET-123] Title
    🔄 In Progress: [TICKET-124] Title
    🚫 Blocked: [TICKET-125] Reason
  Step 5: Ask if user wants to add manual items
```

### Why This Matters

1. **Reusability**: Same tool (jira_get_my_issues) used in standups, status reports, sprint planning
2. **Maintainability**: Change behavior by updating prompt, not code
3. **Learning Framework**: Teaches agent reasoning steps, not specific cases
4. **Flexibility**: Agent adapts approach based on context from prompts

---

## Key Technologies

| Component | Technology |
|-----------|-----------|
| Agent Framework | OpenAI Agents SDK v0.5.1 |
| Multi-Provider | LiteLLM |
| Slack | Slack SDK v3.37.0 |
| GitHub | PyGithub v2.8.1 |
| JIRA | JIRA v3.10.5 |
| Vector Memory | ChromaDB v1.2.2 + OpenAI text-embedding-3-small |
| Interactive CLI | Prompt Toolkit v3.0.52 + Rich v13.7.0 |
| Code Search | ripgrep (or grep fallback) |
| Database | SQLite (session history) |
| Runtime | Python 3.10+ with uv package manager |

---

## Security & Safety

### Principle: Read Freely, Write Carefully

**Read Operations** (Always Allowed):
- Slack message search
- GitHub issue/PR/code search
- JIRA ticket search
- Local file reading

**Write Operations** (Confirm Before):
- Slack message posting (agent shows draft, waits for approval)
- File writing outside workspace (confirms path once per session)
- Shell commands (GPT-5+ models only, dangerous commands blocked)

### Dangerous Command Blocking

Shell execution prevents:
- `rm -rf /` and similar destructive patterns
- `shutdown -h` and system termination
- Fork bombs and resource exhaustion
- Network-based attacks

**File**: `tools/shell.py:is_safe_command()`

---

## File Structure

```
yada/
├── yada.py                      # Main entry point
├── config.yaml.template         # Config template
├── pyproject.toml               # Dependencies
├── CLAUDE.md                    # Dev guidelines
├── README.md                    # User guide
│
├── agent/
│   ├── agent.py                 # Agent creation & configuration
│   └── tools_registry.py        # Tool name → impl mapping
│
├── tools/                       # Integration tools
│   ├── slack.py                 # Slack integration
│   ├── github.py                # GitHub integration
│   ├── jira.py                  # JIRA integration
│   ├── filesystem.py            # File operations
│   ├── search.py                # Code search
│   ├── shell.py                 # Shell execution
│   └── memory.py                # Memory interface
│
├── memory/
│   ├── vector_memory.py         # ChromaDB abstraction
│   └── indexer.py               # Result indexing
│
├── ui/
│   └── ui.py                    # REPL interface
│
├── utils/
│   ├── config.py                # Config management
│   ├── formatting.py            # Output formatting
│   ├── promptkit.py             # Prompt loading
│   └── performance.py           # Metrics tracking
│
└── prompts/                     # System prompts
    ├── core.txt                 # Universal reasoning
    └── integrations/
        ├── slack.txt
        ├── github.txt
        ├── jira.txt
        ├── filesystem.txt
        ├── search.txt
        └── shell.txt
```

---

## Summary

YADA is a **mature, production-grade agentic AI system** that demonstrates:

1. **Clean Architecture**: Single agent, modular prompts, testable tool implementations
2. **User-Centric Design**: Read freely, write carefully; session-based permissions
3. **Intelligence in Prompts**: Reasoning frameworks, not hardcoded logic
4. **Memory-First Strategy**: Self-improving system through semantic indexing
5. **Cross-Integration Mastery**: Connects information across Slack, GitHub, JIRA

The system solves a real developer problem: **reclaiming time lost to information fragmentation** by unifying context across scattered systems into one powerful interface.
