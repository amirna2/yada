# YADA Tools Reference

Complete documentation of all tools available to the YADA agent. Tools are organized by integration category.

---

## Slack Tools

Tools for searching, reading, and posting Slack messages. All read operations are allowed; posting requires approval.

### slack_search

Search for messages across Slack channels and direct messages.

**Parameters**:
- `query` (required, str): Search terms. Supports Slack search syntax:
  - `in:#channel` - Search in specific channel
  - `from:@user` - Search messages from specific user
  - `during:month` - Search within timeframe (day, week, month, year)
  - `authentication` - Simple keyword search
  - Complex: `authentication OR OAuth from:@alice during:month`

- `channels` (optional, list[str]): Limit search to specific channels. If not provided, searches all accessible channels.
- `from_user` (optional, str): Filter messages from specific user (Slack handle).
- `days` (optional, int): Limit search to last N days. Default: 30.

**Returns**: JSON with matching messages including:
- Message text
- Author name
- Channel name
- Timestamp (formatted)
- Thread context (if in thread)
- Permalink

**Example**:
```python
slack_search(
    query="database migration",
    channels=["engineering", "devops"],
    days=7
)
```

**Use Cases**:
- Find discussions about specific topics
- Understand team decisions and reasoning
- Track when decisions were made
- Find who's working on what

---

### slack_user_status

Get a Slack user's current status and custom status message.

**Parameters**:
- `user` (required, str): Slack username or user ID

**Returns**: JSON with:
- User name and handle
- Online status (active, away, offline)
- Custom status message
- Last activity timestamp

**Example**:
```python
slack_user_status(user="alice")
# Returns: alice is active, status "🚀 Shipping features"
```

**Use Cases**:
- Check if user is available before mentioning them
- Understand user context (on vacation, in meeting, etc.)
- Populate status reports

---

### slack_find_user

Find Slack user by name. Critical for cross-integration mapping.

**Parameters**:
- `name` (required, str): User name or partial name to search for

**Returns**: JSON with matching users:
- Slack username (handle)
- Display name
- Real name
- User ID

**Important**: GitHub username ≠ Slack username. Use this tool to map between systems.

**Example**:
```python
slack_find_user(name="alice")
# Returns: @alice (display: "Alice Smith")

slack_find_user(name="alice.smith")
# Also matches if that's email or display name
```

**Use Cases**:
- Map GitHub usernames to Slack handles
- Map JIRA usernames to Slack handles
- Find correct user before @mentioning in Slack
- Avoid mentioning wrong person

---

### slack_post_message

Post a message to a Slack channel or direct message.

**Parameters**:
- `channel` (required, str): Channel name (with #) or user ID
- `message` (required, str): Message text. Supports Slack formatting (bold, links, etc.)
- `thread_ts` (optional, str): Timestamp to reply in thread instead of channel

**Returns**: Confirmation with message timestamp and permalink

**Important**: Agent will show draft message and wait for user approval before posting. Posts cannot be posted to channels outside workspace for safety.

**Example**:
```python
slack_post_message(
    channel="#engineering",
    message="Status update: Auth refactor complete ✓"
)
```

**Use Cases**:
- Share findings and summaries with team
- Post status updates
- Reply in threads with context

---

### slack_get_thread

Get all messages in a Slack thread.

**Parameters**:
- `channel` (required, str): Channel name or ID
- `thread_ts` (required, str): Thread timestamp

**Returns**: JSON with all messages in thread, chronologically ordered:
- Message text
- Author
- Timestamp
- Reactions

**Use Cases**:
- Get full discussion context on a topic
- Find decision rationale (often in threads)
- Understand how decision evolved

---

## GitHub Tools

Tools for searching and exploring GitHub repositories. All operations are read-only.

### github_search_issues

Search for GitHub issues and pull requests.

**Parameters**:
- `query` (required, str): Search terms. Examples:
  - `"authentication"` - Simple keyword
  - `"OAuth"` - Another keyword
  - Complex: `"authentication" label:bug state:open`

- `state` (optional, str): Filter by state. Values:
  - `"all"` (default) - Open and closed
  - `"open"` - Open issues/PRs only
  - `"closed"` - Closed issues/PRs only

- `labels` (optional, list[str]): Filter by labels (e.g., `["bug", "high-priority"]`)
- `author` (optional, str): Filter by issue author (GitHub username)
- `limit` (optional, int): Max results to return. Default: 20.

**Returns**: JSON with matching issues:
- Title
- Number (ID)
- Author
- State (open/closed)
- Labels
- Created date, updated date
- URL/permalink

**Example**:
```python
github_search_issues(
    query="auth",
    state="open",
    labels=["bug"]
)
```

**Use Cases**:
- Find open bugs related to topic
- Understand feature requests
- Track history of issues
- Find similar past issues

---

### github_get_pr

Get detailed information about a specific pull request.

**Parameters**:
- `number` (required, int): PR number

**Returns**: Comprehensive PR data:
- Title and description
- Author and creation date
- Current status (open/merged/closed)
- Reviewers and their status (approved/requested changes/commented)
- Number of commits and files changed
- Linked issues (mentioned in description)
- Comments summary
- Merge status and date (if merged)
- URL/permalink

**Example**:
```python
github_get_pr(number=456)
# Returns full PR context for review
```

**Use Cases**:
- Understand PR purpose and design
- See reviewer feedback and status
- Find related issues and discussions
- Check merge status

---

### github_search_code

Search for code patterns in repository.

**Parameters**:
- `pattern` (required, str): Search pattern. Examples:
  - `"authenticate"` - Function name
  - `"class.*Auth"` - Regex pattern for classes
  - `"def.*authenticate"` - Function definitions
  - Regex syntax: Full regex pattern support

- `file_pattern` (optional, str): Filter by file glob. Examples:
  - `"*.py"` - Python files
  - `"auth*"` - Files starting with auth
  - `"src/**/*.ts"` - TypeScript in src/

- `case_sensitive` (optional, bool): Case-sensitive search. Default: false.

**Returns**: JSON with matching code locations:
- File path
- Line number
- Code snippet with context
- Match count in file

**Example**:
```python
github_search_code(
    pattern="authenticate\\(",
    file_pattern="*.py"
)
```

**Use Cases**:
- Find all usages of function
- Discover code patterns and implementations
- Understand codebase structure
- Find related code scattered across files

---

### github_list_commits

List recent commits in repository.

**Parameters**:
- `author` (optional, str): Filter by commit author
- `since` (optional, str): Filter commits since date (ISO format: "2025-11-01")
- `until` (optional, str): Filter commits until date
- `limit` (optional, int): Max commits to return. Default: 20.

**Returns**: JSON with commits:
- Commit hash (short and full)
- Author and date
- Commit message
- Files changed count

**Example**:
```python
github_list_commits(
    author="alice",
    since="2025-11-01",
    limit=10
)
```

**Use Cases**:
- Understand recent activity by author
- Find when changes were made
- Track implementation timeline
- Find related commits

---

### github_get_user_activity

Get user's recent activity (PRs, issues, reviews).

**Parameters**:
- `user` (required, str): GitHub username
- `limit` (optional, int): Max items per category. Default: 10.

**Returns**: JSON with recent activity:
- Recent PRs (opened/commented/reviewed)
- Recent issues (opened/commented)
- Pull request reviews given

**Example**:
```python
github_get_user_activity(user="alice")
```

**Use Cases**:
- Understand what user is working on
- Get summary of contributions
- Track team productivity
- Find experts on topics (who's touched that code?)

---

## JIRA Tools

Tools for querying JIRA tickets, status, and activity. All operations are read-only.

### jira_get_my_issues

Get issues assigned to current user.

**Parameters**:
- `status_filter` (optional, str): Filter by status. Examples:
  - `"In Progress"` - Currently being worked on
  - `"Done"` - Completed
  - `"Open"` - Not started
  - `"Blocked"` - Blocked by dependencies

- `days_back` (optional, int): Limit to issues updated in last N days. Default: 7.
- `project_filter` (optional, str): Limit to specific project key (e.g., "AUTH")

**Returns**: JSON with issues:
- Ticket key (e.g., AUTH-123)
- Title
- Status
- Priority
- Story points
- Last updated timestamp
- Permalink

**Example**:
```python
jira_get_my_issues(
    status_filter="In Progress",
    days_back=2
)
```

**Use Cases**:
- Prepare daily standup
- Track current work
- Identify blocked work
- Generate status reports

---

### jira_get_issue

Get detailed information about a specific JIRA ticket.

**Parameters**:
- `ticket_key` (required, str): Ticket key (e.g., "AUTH-123")

**Returns**: Comprehensive ticket data:
- Summary (title)
- Description (full requirements)
- Status and transitions (what states it can move to)
- Assignee and reporter
- Priority and type (bug, story, task, etc.)
- Story points
- Labels and components
- Custom fields (if configured)
- Acceptance criteria
- Linked issues and epics
- URL/permalink

**Example**:
```python
jira_get_issue("AUTH-123")
```

**Use Cases**:
- Understand ticket requirements
- Check acceptance criteria
- See dependencies and linked work
- Get full context for implementation

---

### jira_get_issue_activity

Get recent activity and comments on a JIRA ticket.

**Parameters**:
- `ticket_key` (required, str): Ticket key

**Returns**: JSON with activity:
- Comments (full text, author, date)
- Status changes (transitions with timestamps)
- Assignment changes
- Field updates

**Example**:
```python
jira_get_issue_activity("AUTH-123")
```

**Use Cases**:
- Understand ticket evolution
- See team discussion and decisions
- Check recent progress
- Find blockers and dependencies

---

### jira_search_issues

Search for JIRA issues using JQL (JIRA Query Language).

**Parameters**:
- `jql` (required, str): JQL query. Examples:
  - `"project = AUTH"` - All issues in AUTH project
  - `"status = 'In Progress'"` - All in-progress work
  - Complex: `"project = AUTH AND type = Bug AND status = Open"`
  - With time: `"project = AUTH AND updated >= -7d"` (last 7 days)

**Returns**: JSON with matching issues (same format as jira_get_my_issues)

**Example**:
```python
jira_search_issues(
    jql="project = INFRA AND type = Bug AND priority = High"
)
```

**Use Cases**:
- Find all high-priority bugs
- Track work across projects
- Find issues meeting specific criteria
- Generate reports by status

---

## Memory & Indexing Tools

### search_long_term_memory

Search the vector memory for semantically relevant past conversations and indexed results.

**Parameters**:
- `query` (required, str): Search query in natural language
- `top_k` (optional, int): Number of results to return. Default: 5.
- `source_filter` (optional, str): Filter by source. Values:
  - `"slack"` - Only Slack discussions
  - `"github"` - Only GitHub references
  - `"jira"` - Only JIRA references
  - None (default) - All sources

- `relevance_threshold` (optional, float): Only return results with relevance score above this. Range: 0.0-1.0. Default: 0.3.

**Returns**: JSON with semantically relevant memories:
- Text snippet
- Relevance score (0.0-1.0)
  - >0.7 = High confidence
  - 0.4-0.7 = Partial match
  - <0.4 = Weak match
- Source (slack, github, jira)
- Metadata (channel, date, author, etc.)
- Timestamp

**CRITICAL**: This is called FIRST for every query. Core strategy of YADA.

**Example**:
```python
search_long_term_memory("authentication refactor")
# Returns: Slack discussion from 2 weeks ago about auth refactoring
```

**Use Cases**:
- Check what we already know before searching live
- Avoid repeated searches
- Find institutional memory
- Improve response speed

---

### index_to_memory

Index new information to long-term memory (called automatically after tool results).

**Parameters**:
- `content` (required, str): Text content to index
- `source` (required, str): Source type (slack, github, jira, filesystem)
- `metadata` (optional, dict): Additional metadata:
  - `author` - Person who created this
  - `channel` - Slack channel
  - `date` - When this was created
  - `url` - Link to original
  - `ticket_key` - JIRA ticket if relevant

**Returns**: Confirmation with number of chunks indexed

**Automatic**: Called automatically after every tool result, so users don't need to call this directly.

**Example** (automatic):
```python
# When slack_search returns results, automatically:
index_to_memory(
    content="<search results>",
    source="slack",
    metadata={
        "channel": "engineering",
        "date": "2025-11-17"
    }
)
```

---

## Filesystem Tools

Tools for reading and writing files. Read operations are always allowed. Write operations outside workspace require approval.

### filesystem_read

Read a text file or analyze a PDF.

**Parameters**:
- `path` (required, str): File path (absolute or relative to current directory)

**Returns**: File contents:
- Text files: Full content
- PDF files: Text extracted + analysis using vision AI
- Error if file not found or too large

**Size Limits**:
- Text files: 10MB max
- PDF files: 50MB max, 100 pages max

**Example**:
```python
filesystem_read("/Users/nathoo/project/auth.py")
```

**Use Cases**:
- Read code for understanding
- Read documentation
- Analyze PDF documents with vision AI
- Get file contents for synthesis

---

### filesystem_write

Write content to a file (create or overwrite).

**Parameters**:
- `path` (required, str): File path (absolute or relative)
- `content` (required, str): Content to write
- `overwrite` (optional, bool): Overwrite if exists? Default: false (error if exists)

**Returns**: Confirmation with path written and size

**Permissions**:
- **Workspace** (~/.yada/workspace): Always allowed
- **Outside workspace**: Requires user approval once per session
- **All**: Cannot write to system-critical paths

**Size Limit**: 50MB max

**Example**:
```python
filesystem_write(
    path="~/.yada/workspace/status_report.md",
    content="# Status Report\n..."
)
```

**Use Cases**:
- Save generated reports
- Create documentation
- Export data in formats (CSV, JSON, etc.)
- Store analysis results

---

### filesystem_append

Append content to existing file.

**Parameters**:
- `path` (required, str): File path
- `content` (required, str): Content to append

**Returns**: Confirmation with new file size

**Permissions**: Same as filesystem_write

**Example**:
```python
filesystem_append(
    path="~/.yada/workspace/log.txt",
    content="New log entry\n"
)
```

**Use Cases**:
- Add to logs
- Append findings to reports
- Build up documentation incrementally

---

### filesystem_list

List files in directory.

**Parameters**:
- `path` (required, str): Directory path
- `pattern` (optional, str): File glob pattern (*.py, *.md, etc.)

**Returns**: JSON with files:
- Filename
- Type (file, directory)
- Size
- Last modified date

**Example**:
```python
filesystem_list(
    path="/Users/nathoo/project",
    pattern="*.py"
)
```

**Use Cases**:
- Explore directory structure
- Find files matching pattern
- List available reports or exports

---

### filesystem_info

Get metadata about a file or directory.

**Parameters**:
- `path` (required, str): File or directory path

**Returns**: JSON with:
- Type (file, directory, symlink)
- Size
- Permissions
- Creation date
- Last modified date
- Owner

**Example**:
```python
filesystem_info("/Users/nathoo/project/auth.py")
```

**Use Cases**:
- Check if file exists
- Get file size before reading
- Understand file structure

---

## Search & Shell Tools

### code_search

Search code in current directory using ripgrep (or grep fallback).

**Parameters**:
- `pattern` (required, str): Search pattern. Regex syntax:
  - `"authenticate"` - Simple keyword
  - `"def.*authenticate"` - Regex for function definitions
  - `"class Auth"` - Class definitions
  - Case insensitive by default

- `file_pattern` (optional, str): Filter by file glob
  - `"*.py"` - Python files
  - `"auth*"` - Files starting with auth
  - `"**/*.ts"` - TypeScript files recursively

- `case_sensitive` (optional, bool): Case-sensitive search. Default: false.

**Returns**: JSON with matches:
- File path
- Line number
- Line content
- Context (lines before/after)

**Example**:
```python
code_search(
    pattern="authenticate\\(",
    file_pattern="*.py"
)
```

**Use Cases**:
- Find function usages in local code
- Discover code patterns
- Search local project files

---

### file_find

Find files by name pattern.

**Parameters**:
- `pattern` (required, str): File pattern/name to search for
  - `"auth.py"` - Exact name
  - `"*auth*"` - Contains "auth"
  - `"*.config"` - Files with extension

- `path` (optional, str): Search in specific directory. Default: current.

**Returns**: JSON with matching files:
- Full path
- Type (file, directory)
- Size
- Last modified

**Example**:
```python
file_find(pattern="*.config")
```

**Use Cases**:
- Find configuration files
- Locate specific files in large projects
- Discover related files by naming patterns

---

### shell_execute

Execute shell commands.

**Parameters**:
- `command` (required, str): Shell command to execute
- `timeout` (optional, int): Timeout in seconds. Default: 30.

**Returns**: Command output (stdout) or error (stderr)

**Restrictions**:
- **Model restriction**: GPT-5+ models only (not available in GPT-4 or earlier)
- **Command blocking**: Dangerous commands blocked (rm -rf /, shutdown, fork bombs, etc.)
- **Timeout**: 30-second default, enforced
- **Output limit**: 50KB max output, truncated if longer

**Example**:
```python
shell_execute(
    command="find . -name '*.py' -mtime -7",
    timeout=10
)
```

**Use Cases**:
- Complex file operations
- Git operations (git log, git show, etc.)
- Custom analysis scripts
- Any shell-based workflow

---

## Tool Registry Quick Reference

All tools are registered in `agent/tools_registry.py` with mapping from tool name to `_impl` function:

```python
TOOLS_REGISTRY = {
    "slack_search": slack_search_impl,
    "slack_user_status": slack_user_status_impl,
    "slack_find_user": slack_find_user_impl,
    "slack_post_message": slack_post_message_impl,
    "slack_get_thread": slack_get_thread_impl,

    "github_search_issues": github_search_issues_impl,
    "github_get_pr": github_get_pr_impl,
    "github_search_code": github_search_code_impl,
    "github_list_commits": github_list_commits_impl,
    "github_get_user_activity": github_get_user_activity_impl,

    "jira_get_my_issues": jira_get_my_issues_impl,
    "jira_get_issue": jira_get_issue_impl,
    "jira_get_issue_activity": jira_get_issue_activity_impl,
    "jira_search_issues": jira_search_issues_impl,

    "search_long_term_memory": search_long_term_memory_impl,
    "index_to_memory": index_to_memory_impl,

    "filesystem_read": filesystem_read_impl,
    "filesystem_write": filesystem_write_impl,
    "filesystem_append": filesystem_append_impl,
    "filesystem_list": filesystem_list_impl,
    "filesystem_info": filesystem_info_impl,

    "code_search": code_search_impl,
    "file_find": file_find_impl,

    "shell_execute": shell_execute_impl,
}
```

---

## Tool Implementation Details

### Two-Layer Pattern

All tools follow the pattern:

```python
# Layer 1: Business logic (_impl function)
def tool_name_impl(param1: str, param2: int = 0) -> str:
    """Actual implementation of the tool."""
    # ... do work ...
    return json.dumps(result)

# Layer 2: SDK decorator and wrapper
@function_tool
def tool_name(param1: str, param2: int = 0) -> str:
    """User-facing tool description."""
    return tool_name_impl(param1, param2)
```

Benefits:
- Testable without SDK
- Reusable in other contexts
- Registered in tools_registry for direct calls

### Return Format

All tools return JSON strings (not Python dicts) because OpenAI Agents SDK expects string returns:

```python
return json.dumps({
    "status": "success",
    "data": {...},
    "message": "Human-readable summary"
})
```

---

## Error Handling

Tools return error information in consistent format:

```json
{
    "status": "error",
    "error": "Specific error message",
    "suggestion": "How to fix or what to try instead"
}
```

Agent handles errors gracefully and suggests retry with different parameters.

---

## Performance Considerations

1. **Memory-First**: Always call `search_long_term_memory` first (CRITICAL)
2. **Parallel Calls**: Agent executes independent tools in parallel when possible
3. **Caching**: Some results cached per session (Slack user cache, etc.)
4. **API Limits**: Respect rate limits of each integration (handled transparently)

---

## Tool Selection Guide

| Goal | Recommended Tool |
|------|-----------------|
| Find discussions about topic | slack_search |
| Get PR details and context | github_get_pr |
| Find code usages | github_search_code + code_search |
| Understand ticket requirements | jira_get_issue |
| Check previous knowledge | search_long_term_memory |
| Generate reports | jira_search_issues + github_search_issues |
| Share findings with team | slack_post_message |
| Save results for later | filesystem_write |
| Complex operations | shell_execute |

---

See [USE_CASES.md](USE_CASES.md) for real-world examples of how these tools are used together.
