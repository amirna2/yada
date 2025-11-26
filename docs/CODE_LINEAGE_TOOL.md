# code_lineage Tool Design

A tool for software archaeology that reveals the historical context behind any line of code.

---

## Overview

The `code_lineage` tool combines `git blame` and `git show` to provide comprehensive historical context for a specific line of code. It answers the fundamental question: **"Why does this line exist?"**

## Use Cases

- **Root Cause Analysis**: Quickly link a problematic line to its originating change
- **Software Archaeology**: Understand the evolution and intent of code
- **Design Decision Discovery**: Find the rationale behind specific implementations
- **Author Identification**: Identify who to consult for further context
- **Code Review Context**: Understand the history before suggesting changes

---

## Tool Interface

### code_lineage

Get historical context for a specific line of code.

**Parameters**:
- `file_path` (required, str): Path to the file (absolute or relative to working directory)
- `line_number` (required, int): The line number to investigate (1-indexed)

**Returns**: JSON with commit metadata and the full commit message.

**Example**:
```python
code_lineage(
    file_path="ui/ui.py",
    line_number=466
)
```

**Output**:
```json
{
  "tool": "code_lineage",
  "status": "success",
  "type": "code_lineage_result",
  "data": {
    "file_path": "/Users/nathoo/dev/ai/agents/yada/ui/ui.py",
    "line_number": 466,
    "line_content": "metrics.mark_window_loaded(messages_loaded=0, total_messages=0, turns_loaded=max_turns)",
    "commit_hash": "ab0ab2b6238c992f53288f2cbfdf2e178f5203db",
    "uncommitted": false,
    "author": "Amir Nathoo <amirna2@users.noreply.github.com>",
    "author_date": "Thu Nov 21 09:39:47 2025 -0800",
    "committer": "Amir Nathoo <amirna2@users.noreply.github.com>",
    "committer_date": "Thu Nov 21 09:39:47 2025 -0800",
    "commit_subject": "initial commit",
    "commit_body": "Signed-off-by: Amir Nathoo <amirna2@users.noreply.github.com>"
  },
  "message": "Retrieved lineage for ui.py:466",
  "duration_ms": 45
}
```

---

## Error Handling

| Condition | Response |
|-----------|----------|
| File not found | `error: "File not found: {path}"` |
| Not a file | `error: "Not a file: {path}"` |
| Line number < 1 | `error: "Line number must be >= 1"` |
| Not a git repo | `error: "Not a git repository"` |
| File not tracked | `error: "File not tracked by git"` |
| Line out of range | `error: "Line {n} out of range"` |
| Uncommitted changes | Success with `uncommitted: true`, null metadata |

---

## Uncommitted Changes

When a line has uncommitted changes, `git blame` returns all zeros for the commit hash. In this case, the tool returns:

```json
{
  "data": {
    "file_path": "/path/to/file.py",
    "line_number": 42,
    "line_content": "# This is new uncommitted code",
    "commit_hash": null,
    "uncommitted": true,
    "author": null,
    "author_date": null,
    "committer": null,
    "committer_date": null,
    "commit_subject": null,
    "commit_body": null
  },
  "message": "Line 42 contains uncommitted changes"
}
```

---

## Implementation Details

### Git Commands Used

1. **git blame** (porcelain format for reliable parsing):
   ```bash
   git blame -L <line>,<line> --porcelain <file>
   ```

2. **git show** (metadata only, no diff):
   ```bash
   git show <commit_hash> --format=fuller --no-patch
   ```

### Design Decisions

- **Metadata only**: No diff included to keep output concise. Users can request the full diff separately via `bash_execute` if needed.
- **Tied to shell integration**: Enabled only when `integrations.shell.enabled` is true.
- **Separate module**: Lives in `tools/git.py` for better organization and future extensibility.

### Two-Layer Pattern

Follows the standard YADA tool pattern:

```python
def code_lineage_impl(file_path: str, line_number: int) -> str:
    """Implementation with error handling and git operations."""
    ...

@function_tool
def code_lineage(file_path: str, line_number: int) -> str:
    """User-facing tool with docstring for LLM guidance."""
    return code_lineage_impl(file_path, line_number)
```

---

## Integration

### Registration

The tool is registered in `agent/agent.py` alongside other shell tools:

```python
if integrations.shell.enabled:
    tools.append(bash_execute)
    tools.append(code_lineage)
    prompt_modules.append("integrations/bash.txt")
```

### Status Message

Status displayed during execution:
```
📜 Retrieving code lineage...
```

---

## Future Extensions

The `tools/git.py` module can be extended with additional git-related tools:

- `git_blame_range`: Blame for a range of lines
- `git_file_history`: History of changes to a file
- `git_contributors`: Who has contributed to a file
- `git_recent_changes`: Recent changes in the repo

---

## Related Tools

| Tool | When to Use |
|------|-------------|
| `code_lineage` | Understand why a specific line exists |
| `github_list_commits` | See recent commits in the repo |
| `github_get_pr` | Get PR details including diff |
| `bash_execute` | Run `git show <hash>` for full diff |
