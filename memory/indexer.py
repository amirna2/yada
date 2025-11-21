"""Real-time indexing of agent interactions with deduplication."""

import json
import logging
from datetime import datetime

from memory.vector_memory import VectorMemory

logger = logging.getLogger(__name__)


def create_slack_message_id(channel: str, timestamp: str) -> str:
    """Create unique deterministic ID for a Slack message.

    Uses channel + timestamp as unique identifier. This prevents duplicates
    when the same message is retrieved multiple times.

    Args:
        channel: Channel name (e.g., "#eng-ai" or "eng-ai")
        timestamp: Message timestamp (e.g., "1761438849.340779")

    Returns:
        Unique ID like "slack_eng-ai_1761438849.340779"
    """
    # Clean channel name (remove # prefix, convert to lowercase)
    channel_clean = channel.replace("#", "").lower()
    # Use timestamp as-is (Slack guarantees uniqueness per channel)
    return f"slack_{channel_clean}_{timestamp}"


def index_slack_search_results(
    vector_memory: VectorMemory,
    search_output: dict
) -> dict[str, int]:
    """Index Slack search results into vector memory with deduplication.

    Args:
        vector_memory: VectorMemory instance
        search_output: Output from slack_search tool (parsed JSON)

    Returns:
        Dict with stats: {"indexed": N, "duplicates": M}
    """
    if search_output.get("type") != "slack_search_result":
        logger.warning(f"Expected slack_search_result, got {search_output.get('type')}")
        return {"indexed": 0, "duplicates": 0}

    # Messages are nested under 'data' object in ToolResponse format
    messages = search_output.get("data", {}).get("messages", [])
    if not messages:
        logger.debug("No messages to index from slack_search")
        return {"indexed": 0, "duplicates": 0}

    chunks_to_add = []
    for msg in messages:
        # Use thread_ts as the unique identifier (it's the message timestamp)
        timestamp = msg.get("thread_ts", msg.get("ts", ""))
        if not timestamp:
            logger.warning(f"Message missing timestamp: {msg}")
            continue

        chunk_id = create_slack_message_id(msg["channel"], timestamp)

        chunks_to_add.append({
            "id": chunk_id,
            "text": msg["text"],
            "metadata": {
                "source": "slack",
                "channel": msg["channel"],
                "user": msg["user"],
                "timestamp": msg["time"],
                "permalink": msg.get("permalink", ""),
                "indexed_at": datetime.now().isoformat(),
            }
        })

    if not chunks_to_add:
        return {"indexed": 0, "duplicates": 0}

    # Check which IDs already exist (ChromaDB does upsert, not error on duplicates)
    try:
        ids_to_check = [c["id"] for c in chunks_to_add]
        existing = vector_memory.collection.get(ids=ids_to_check)
        existing_ids = set(existing.get('ids', []))

        # Split into new and duplicate chunks
        new_chunks = [c for c in chunks_to_add if c["id"] not in existing_ids]
        duplicate_count = len(chunks_to_add) - len(new_chunks)

        if not new_chunks:
            logger.debug(f"All {duplicate_count} messages already indexed (duplicates)")
            return {"indexed": 0, "duplicates": duplicate_count}

        # Add only new chunks
        texts = [c["text"] for c in new_chunks]
        metadatas = [c["metadata"] for c in new_chunks]
        ids = [c["id"] for c in new_chunks]

        vector_memory.add_chunks(texts, metadatas, ids)

        logger.info(f"Indexed {len(new_chunks)} new Slack messages (skipped {duplicate_count} duplicates)")
        return {"indexed": len(new_chunks), "duplicates": duplicate_count}

    except Exception as e:
        logger.error(f"Error indexing messages: {e}")
        return {"indexed": 0, "duplicates": 0}


def index_github_search_results(
    vector_memory: VectorMemory,
    search_output: dict
) -> dict[str, int]:
    """Index GitHub issues/PRs from search results into vector memory.

    Args:
        vector_memory: VectorMemory instance
        search_output: Output from github_search_issues tool (parsed JSON)

    Returns:
        Dict with stats: {"indexed": N, "duplicates": M}
    """
    if search_output.get("type") != "github_search_result":
        logger.warning(f"Expected github_search_result, got {search_output.get('type')}")
        return {"indexed": 0, "duplicates": 0}

    # Issues are nested under 'data' object in ToolResponse format
    issues = search_output.get("data", {}).get("issues", [])
    if not issues:
        logger.debug("No issues to index from github_search_issues")
        return {"indexed": 0, "duplicates": 0}

    chunks_to_add = []
    for issue in issues:
        # Create deterministic ID: github_issue_<number>_<updated_at>
        chunk_id = f"github_issue_{issue['number']}_{issue['updated_at']}"

        # Format content for embedding
        issue_type = "Pull Request" if issue.get("is_pull_request") else "Issue"
        labels_str = ", ".join(issue['labels']) if issue['labels'] else "none"

        content = f"""GitHub {issue_type} #{issue['number']}: {issue['title']}

State: {issue['state']}
Author: {issue['author']}
Labels: {labels_str}
Comments: {issue.get('comments_count', 0)}

Created: {issue['created_at']}
Updated: {issue['updated_at']}

URL: {issue['html_url']}"""

        chunks_to_add.append({
            "id": chunk_id,
            "text": content,
            "metadata": {
                "source": "github",
                "type": "pull_request" if issue.get("is_pull_request") else "issue",
                "number": issue['number'],
                "state": issue['state'],
                "author": issue['author'],
                "indexed_at": datetime.now().isoformat(),
            }
        })

    if not chunks_to_add:
        return {"indexed": 0, "duplicates": 0}

    # Check for existing IDs
    try:
        ids_to_check = [c["id"] for c in chunks_to_add]
        existing = vector_memory.collection.get(ids=ids_to_check)
        existing_ids = set(existing.get('ids', []))

        new_chunks = [c for c in chunks_to_add if c["id"] not in existing_ids]
        duplicate_count = len(chunks_to_add) - len(new_chunks)

        if not new_chunks:
            logger.debug(f"All {duplicate_count} GitHub issues already indexed")
            return {"indexed": 0, "duplicates": duplicate_count}

        # Add new chunks
        texts = [c["text"] for c in new_chunks]
        metadatas = [c["metadata"] for c in new_chunks]
        ids = [c["id"] for c in new_chunks]

        vector_memory.add_chunks(texts, metadatas, ids)

        logger.info(f"Indexed {len(new_chunks)} new GitHub issues/PRs (skipped {duplicate_count} duplicates)")
        return {"indexed": len(new_chunks), "duplicates": duplicate_count}

    except Exception as e:
        logger.error(f"Error indexing GitHub issues: {e}")
        return {"indexed": 0, "duplicates": 0}


def index_github_pr_detail(
    vector_memory: VectorMemory,
    pr_detail: dict
) -> dict[str, int]:
    """Index detailed PR information into vector memory.

    Args:
        vector_memory: VectorMemory instance
        pr_detail: Output from github_get_pr tool (parsed JSON)

    Returns:
        Dict with stats: {"indexed": N, "duplicates": M}
    """
    if pr_detail.get("type") != "github_pr_detail":
        logger.warning(f"Expected github_pr_detail, got {pr_detail.get('type')}")
        return {"indexed": 0, "duplicates": 0}

    # PR data is nested under 'data' object in ToolResponse format
    pr_data = pr_detail.get("data", {})
    if not pr_data:
        logger.warning("No PR data found in github_pr_detail")
        return {"indexed": 0, "duplicates": 0}

    # Create deterministic ID
    chunk_id = f"github_pr_{pr_data['number']}_{pr_data['updated_at']}"

    # Check if already exists
    try:
        existing = vector_memory.collection.get(ids=[chunk_id])
        if existing.get('ids'):
            logger.debug(f"GitHub PR #{pr_data['number']} already indexed")
            return {"indexed": 0, "duplicates": 1}

        # Format detailed PR content
        reviewers_str = ", ".join(pr_data.get('requested_reviewers', [])) or "none"
        participants_str = ", ".join(pr_data.get('participants', [])) or "none"

        content = f"""GitHub Pull Request #{pr_data['number']}: {pr_data['title']}

{pr_data.get('body', '')}

State: {pr_data['state']}
Merged: {pr_data.get('is_merged', False)}
Author: {pr_data['author']}
Created: {pr_data['created_at']}
Updated: {pr_data['updated_at']}

Branch: {pr_data.get('head_branch', 'unknown')} → {pr_data.get('base_branch', 'unknown')}

Reviewers: {reviewers_str}
Participants: {participants_str}

Files changed: {pr_data.get('files_changed', 0)}
+{pr_data.get('additions', 0)} -{pr_data.get('deletions', 0)}

Comments: {pr_data.get('comments_count', 0)}
Commits: {pr_data.get('commits_count', 0)}

URL: {pr_data['html_url']}"""

        vector_memory.add_chunks(
            texts=[content],
            metadatas=[{
                "source": "github",
                "type": "pull_request",
                "number": pr_data['number'],
                "state": pr_data['state'],
                "author": pr_data['author'],
                "indexed_at": datetime.now().isoformat(),
            }],
            ids=[chunk_id]
        )

        logger.info(f"Indexed GitHub PR #{pr_data['number']} detail")
        return {"indexed": 1, "duplicates": 0}

    except Exception as e:
        logger.error(f"Error indexing GitHub PR detail: {e}")
        return {"indexed": 0, "duplicates": 0}


def index_jira_issues_result(
    vector_memory: VectorMemory,
    search_output: dict
) -> dict[str, int]:
    """Index JIRA issue search results into vector memory with deduplication.

    Args:
        vector_memory: VectorMemory instance
        search_output: Output from jira_get_my_issues or jira_search_issues (parsed JSON)

    Returns:
        Dict with stats: {"indexed": N, "duplicates": M}
    """
    if search_output.get("type") != "jira_issues_result":
        logger.warning(f"Expected jira_issues_result, got {search_output.get('type')}")
        return {"indexed": 0, "duplicates": 0}

    # Issues are nested under 'data' object in ToolResponse format
    issues = search_output.get("data", {}).get("issues", [])
    if not issues:
        logger.debug("No issues to index from jira search")
        return {"indexed": 0, "duplicates": 0}

    chunks_to_add = []
    for issue in issues:
        # Create deterministic ID: jira_<key>_<updated>
        chunk_id = f"jira_{issue['key']}_{issue['updated']}"

        # Format issue content for embedding
        labels_str = ", ".join(issue.get('labels', [])) or "none"
        content = f"""JIRA Issue {issue['key']}: {issue['title']}

{issue.get('description', 'No description')}

Status: {issue['status']}
Type: {issue['type']}
Priority: {issue.get('priority', 'none')}
Assignee: {issue.get('assignee', 'Unassigned')}
Reporter: {issue.get('reporter', 'Unknown')}
Created: {issue['created']}
Updated: {issue['updated']}
Labels: {labels_str}

URL: {issue['url']}"""

        chunks_to_add.append({
            "id": chunk_id,
            "text": content,
            "metadata": {
                "source": "jira",
                "type": "issue",
                "key": issue['key'],
                "status": issue['status'],
                "assignee": issue.get('assignee', ''),
                "indexed_at": datetime.now().isoformat(),
            }
        })

    if not chunks_to_add:
        return {"indexed": 0, "duplicates": 0}

    # Check which IDs already exist
    try:
        ids_to_check = [c["id"] for c in chunks_to_add]
        existing = vector_memory.collection.get(ids=ids_to_check)
        existing_ids = set(existing.get('ids', []))

        # Filter out duplicates
        new_chunks = [c for c in chunks_to_add if c["id"] not in existing_ids]
        duplicate_count = len(chunks_to_add) - len(new_chunks)

        if not new_chunks:
            logger.debug(f"All {len(chunks_to_add)} JIRA issues already indexed")
            return {"indexed": 0, "duplicates": duplicate_count}

        # Add new chunks
        vector_memory.add_chunks(
            texts=[c["text"] for c in new_chunks],
            metadatas=[c["metadata"] for c in new_chunks],
            ids=[c["id"] for c in new_chunks]
        )

        logger.info(f"Indexed {len(new_chunks)} new JIRA issues (skipped {duplicate_count} duplicates)")
        return {"indexed": len(new_chunks), "duplicates": duplicate_count}

    except Exception as e:
        logger.error(f"Error indexing JIRA issues: {e}")
        return {"indexed": 0, "duplicates": 0}


def index_jira_issue_detail(
    vector_memory: VectorMemory,
    issue_detail: dict
) -> dict[str, int]:
    """Index detailed JIRA issue information into vector memory.

    Args:
        vector_memory: VectorMemory instance
        issue_detail: Output from jira_get_issue tool (parsed JSON)

    Returns:
        Dict with stats: {"indexed": N, "duplicates": M}
    """
    if issue_detail.get("type") != "jira_issue_detail":
        logger.warning(f"Expected jira_issue_detail, got {issue_detail.get('type')}")
        return {"indexed": 0, "duplicates": 0}

    # Issue data is nested under 'data' object in ToolResponse format
    issue = issue_detail.get("data", {})
    if not issue:
        logger.warning("No issue data found in jira_issue_detail")
        return {"indexed": 0, "duplicates": 0}

    # Create deterministic ID
    chunk_id = f"jira_{issue['key']}_{issue['updated']}"

    # Check if already exists
    try:
        existing = vector_memory.collection.get(ids=[chunk_id])
        if existing.get('ids'):
            logger.debug(f"JIRA issue {issue['key']} already indexed")
            return {"indexed": 0, "duplicates": 1}

        # Format detailed issue content
        labels_str = ", ".join(issue.get('labels', [])) or "none"
        content = f"""JIRA Issue {issue['key']}: {issue['title']}

{issue.get('description', 'No description')}

Status: {issue['status']}
Type: {issue['type']}
Priority: {issue.get('priority', 'none')}
Assignee: {issue.get('assignee', 'Unassigned')}
Reporter: {issue.get('reporter', 'Unknown')}
Created: {issue['created']}
Updated: {issue['updated']}
Labels: {labels_str}
Comments: {issue.get('comment_count', 0)}

URL: {issue['url']}"""

        vector_memory.add_chunks(
            texts=[content],
            metadatas=[{
                "source": "jira",
                "type": "issue",
                "key": issue['key'],
                "status": issue['status'],
                "assignee": issue.get('assignee', ''),
                "indexed_at": datetime.now().isoformat(),
            }],
            ids=[chunk_id]
        )

        logger.info(f"Indexed JIRA issue {issue['key']} detail")
        return {"indexed": 1, "duplicates": 0}

    except Exception as e:
        logger.error(f"Error indexing JIRA issue detail: {e}")
        return {"indexed": 0, "duplicates": 0}


def index_tool_results(vector_memory: VectorMemory, tool_results: list[dict]) -> dict[str, int]:
    """Index all tool results from an agent run.

    Processes different types of tool results:
    - slack_search_result: Index Slack messages
    - github_search_result: Index GitHub issues/PRs
    - github_pr_detail: Index detailed PR information
    - jira_issues_result: Index JIRA issue search results
    - jira_issue_detail: Index detailed JIRA issue information
    - slack_user_status: Skip (not useful for retrieval)
    - slack_post_result: Skip (agent's own posts)
    - memory_search_result: Skip (already indexed)

    Args:
        vector_memory: VectorMemory instance
        tool_results: List of tool result items from agent run

    Returns:
        Dict with stats: {"indexed": N, "duplicates": M}
    """
    total_stats = {"indexed": 0, "duplicates": 0}

    for result in tool_results:
        try:
            output_str = result.get("output", "")
            if not output_str:
                continue

            output = json.loads(output_str)
            result_type = output.get("type")

            if result_type == "slack_search_result":
                stats = index_slack_search_results(vector_memory, output)
                total_stats["indexed"] += stats["indexed"]
                total_stats["duplicates"] += stats["duplicates"]

            elif result_type == "github_search_result":
                stats = index_github_search_results(vector_memory, output)
                total_stats["indexed"] += stats["indexed"]
                total_stats["duplicates"] += stats["duplicates"]

            elif result_type == "github_pr_detail":
                stats = index_github_pr_detail(vector_memory, output)
                total_stats["indexed"] += stats["indexed"]
                total_stats["duplicates"] += stats["duplicates"]

            elif result_type == "jira_issues_result":
                stats = index_jira_issues_result(vector_memory, output)
                total_stats["indexed"] += stats["indexed"]
                total_stats["duplicates"] += stats["duplicates"]

            elif result_type == "jira_issue_detail":
                stats = index_jira_issue_detail(vector_memory, output)
                total_stats["indexed"] += stats["indexed"]
                total_stats["duplicates"] += stats["duplicates"]

            # Add more handlers as needed for other result types

        except json.JSONDecodeError:
            # Some tools (e.g., shell) return plain text instead of JSON.
            # These outputs are not indexed yet, so just skip them quietly.
            # TODO: Implement indexing for shell command outputs (if we use JSON output format)
            logger.debug(f"Skipping non-JSON tool output (not indexable): {output_str[:100]}...")
            continue
        except Exception as e:
            logger.error(f"Error processing tool result: {e}")
            continue

    return total_stats


def should_index_response(response: str) -> bool:
    """Decide if agent response is substantive enough to index.

    Uses simple heuristics to filter out noise while keeping valuable content.
    Vector search naturally filters irrelevant content, so we err on the side
    of indexing.

    Args:
        response: Agent's response text

    Returns:
        True if response should be indexed, False otherwise
    """
    # Skip if too short (filters out acknowledgments and greetings)
    if len(response.strip()) < 200:
        return False

    # Skip explicit "found nothing" responses that are short
    if "found nothing" in response.lower() and len(response) < 300:
        return False

    return True


def index_agent_response(
    vector_memory: VectorMemory,
    response: str,
    session_id: str = "default",
    message_id: int | None = None
) -> bool:
    """Index agent's response into long-term memory.

    Only substantive responses are indexed. Simple acknowledgments and
    greetings are filtered out by should_index_response().

    Args:
        vector_memory: VectorMemory instance
        response: Agent's response text
        session_id: Session identifier
        message_id: Message ID from conversation database

    Returns:
        True if indexed successfully, False otherwise
    """
    if not should_index_response(response):
        logger.debug("Skipping response indexing (too short or not substantive)")
        return False

    try:
        # Create deterministic ID based on session + message + timestamp
        timestamp = datetime.now().timestamp()
        if message_id is not None:
            chunk_id = f"response_{session_id}_{message_id}_{int(timestamp)}"
        else:
            chunk_id = f"response_{session_id}_{int(timestamp)}"

        # Check if already indexed (shouldn't happen, but be safe)
        existing = vector_memory.collection.get(ids=[chunk_id])
        if existing.get('ids'):
            logger.debug(f"Response already indexed: {chunk_id}")
            return False

        vector_memory.add_chunks(
            texts=[response],
            metadatas=[{
                "source": "agent_response",
                "session_id": session_id,
                "message_id": message_id,
                "indexed_at": datetime.now().isoformat(),
            }],
            ids=[chunk_id]
        )

        logger.info(f"Indexed agent response ({len(response)} chars)")
        return True

    except Exception as e:
        logger.error(f"Error indexing agent response: {e}")
        return False


def index_user_query(vector_memory: VectorMemory, query: str, session_id: str = "default") -> bool:
    """Index a user query for future retrieval.

    Useful for finding past questions the user asked.

    Args:
        vector_memory: VectorMemory instance
        query: User's query text
        session_id: Session identifier

    Returns:
        True if indexed successfully, False otherwise
    """
    if not query or len(query.strip()) < 10:
        # Skip very short queries
        return False

    try:
        # Create ID based on timestamp + hash of query
        query_hash = str(hash(query))[-8:]  # Last 8 chars of hash
        chunk_id = f"query_{session_id}_{datetime.now().timestamp()}_{query_hash}"

        vector_memory.add_chunks(
            texts=[query],
            metadatas=[{
                "source": "user_query",
                "session_id": session_id,
                "indexed_at": datetime.now().isoformat(),
            }],
            ids=[chunk_id]
        )

        logger.debug(f"Indexed user query: {query[:50]}...")
        return True

    except Exception as e:
        logger.error(f"Error indexing user query: {e}")
        return False
