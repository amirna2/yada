"""Persistent storage for performance metrics.

This module provides database storage for query and tool metrics,
enabling historical analysis and performance tracking.
"""

import os
import sqlite3
import threading
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

from .performance import QueryMetrics


class MetricsStorage:
    """Persistent storage for performance metrics.

    Stores query and tool metrics in a SQLite database, enabling
    historical analysis, trend tracking, and performance debugging.

    Usage:
        storage = MetricsStorage()
        storage.save(metrics)
        slow_queries = storage.get_slowest_queries(limit=10)
    """

    def __init__(self, db_path: str = "~/.yada/metrics.db"):
        """Initialize metrics storage.

        Args:
            db_path: Path to SQLite database file. Supports both absolute
                    and tilde-expanded paths. Use ":memory:" for in-memory
                    database (primarily for testing).
        """
        # Expand tilde and resolve path
        if db_path != ":memory:":
            db_path = os.path.expanduser(db_path)
            db_path = str(Path(db_path).resolve())

        self.db_path = db_path
        self._local = threading.local()
        self._lock = threading.Lock()

        # For in-memory databases, use shared connection to avoid thread isolation
        self._is_memory_db = db_path == ":memory:"
        if self._is_memory_db:
            self._shared_connection = sqlite3.connect(":memory:", check_same_thread=False)
            self._shared_connection.execute("PRAGMA journal_mode=WAL")
            self._init_schema(self._shared_connection)
        else:
            # For file databases, initialize schema once
            init_conn = sqlite3.connect(db_path, check_same_thread=False)
            init_conn.execute("PRAGMA journal_mode=WAL")
            self._init_schema(init_conn)
            init_conn.close()

    def _get_connection(self) -> sqlite3.Connection:
        """Get a database connection (thread-safe)."""
        if self._is_memory_db:
            return self._shared_connection
        else:
            # Use thread-local connections for file databases
            if not hasattr(self._local, "connection"):
                self._local.connection = sqlite3.connect(
                    self.db_path,
                    check_same_thread=False,
                )
                self._local.connection.execute("PRAGMA journal_mode=WAL")
            return self._local.connection

    def _init_schema(self, conn: sqlite3.Connection) -> None:
        """Initialize database schema.

        Creates query_metrics and tool_metrics tables with appropriate
        indexes for common query patterns.
        """
        # Query metrics table
        conn.execute("""
            CREATE TABLE IF NOT EXISTS query_metrics (
                query_id TEXT PRIMARY KEY,
                session_id TEXT NOT NULL,
                message_id INTEGER,
                timestamp TEXT NOT NULL,
                status TEXT NOT NULL,
                total_ms INTEGER NOT NULL,
                pre_context_ms INTEGER,
                planner_ms INTEGER,
                tools_total_ms INTEGER,
                inter_tool_inference_ms INTEGER,
                synthesis_ms INTEGER,
                summarization_ms INTEGER,
                messages_loaded INTEGER,
                total_messages INTEGER,
                turns_loaded INTEGER,
                error_type TEXT,
                error_message TEXT,
                query_summary TEXT,
                model_name TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # Migration: Add inter_tool_inference_ms column if it doesn't exist
        try:
            conn.execute("""
                ALTER TABLE query_metrics ADD COLUMN inter_tool_inference_ms INTEGER
            """)
            conn.commit()
        except sqlite3.OperationalError:
            # Column already exists, ignore
            pass

        # Migration: Add summarization_ms column if it doesn't exist
        try:
            conn.execute("""
                ALTER TABLE query_metrics ADD COLUMN summarization_ms INTEGER
            """)
            conn.commit()
        except sqlite3.OperationalError:
            # Column already exists, ignore
            pass

        # Migration: Add model_name column if it doesn't exist
        try:
            conn.execute("""
                ALTER TABLE query_metrics ADD COLUMN model_name TEXT
            """)
            conn.commit()
        except sqlite3.OperationalError:
            # Column already exists, ignore
            pass

        # Tool metrics table
        conn.execute("""
            CREATE TABLE IF NOT EXISTS tool_metrics (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                query_id TEXT NOT NULL,
                tool_name TEXT NOT NULL,
                duration_ms INTEGER NOT NULL,
                start_offset_ms INTEGER,
                end_offset_ms INTEGER,
                result_count INTEGER,
                top_relevance REAL,
                error TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (query_id) REFERENCES query_metrics(query_id) ON DELETE CASCADE
            )
        """)

        # Indexes for common query patterns
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_query_metrics_timestamp
            ON query_metrics(timestamp)
        """)

        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_query_metrics_session
            ON query_metrics(session_id, message_id)
        """)

        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_query_metrics_status
            ON query_metrics(status)
        """)

        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_query_metrics_total_ms
            ON query_metrics(total_ms)
        """)

        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_tool_metrics_query
            ON tool_metrics(query_id)
        """)

        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_tool_metrics_tool
            ON tool_metrics(tool_name)
        """)

        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_tool_metrics_duration
            ON tool_metrics(duration_ms)
        """)

        conn.commit()

    def save(self, metrics: QueryMetrics) -> None:
        """Save query metrics to database.

        Persists both query-level and tool-level metrics in a single
        transaction. Fails gracefully if query_id already exists.

        Args:
            metrics: QueryMetrics instance to persist

        Raises:
            sqlite3.IntegrityError: If query_id already exists
            sqlite3.Error: For other database errors
        """
        conn = self._get_connection()

        with self._lock if self._is_memory_db else threading.Lock():
            try:
                # Extract timing breakdown
                breakdown = metrics.get_breakdown_ms()

                # Insert query metrics
                conn.execute("""
                    INSERT INTO query_metrics (
                        query_id, session_id, message_id, timestamp, status,
                        total_ms, pre_context_ms, planner_ms, tools_total_ms,
                        inter_tool_inference_ms, synthesis_ms, summarization_ms,
                        messages_loaded, total_messages, turns_loaded,
                        error_type, error_message, query_summary, model_name
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    metrics.query_id,
                    metrics.session_id,
                    metrics.message_id,
                    datetime.fromtimestamp(metrics.complete_ts or metrics.start_ts).isoformat(),
                    metrics.status,
                    metrics.get_total_ms(),
                    breakdown.get("pre_context_ms"),
                    breakdown.get("planner_ms"),
                    breakdown.get("tools_total_ms"),
                    breakdown.get("inter_tool_inference_ms"),
                    breakdown.get("synthesis_ms"),
                    breakdown.get("summarization_ms"),
                    metrics.messages_loaded,
                    metrics.total_messages,
                    metrics.turns_loaded,
                    metrics.error_type,
                    metrics.error_message,
                    metrics.query_summary,
                    metrics.model_name,
                ))

                # Insert tool metrics
                if metrics.tools:
                    # Use query timestamp for tool metrics to maintain historical accuracy
                    query_timestamp = datetime.fromtimestamp(metrics.complete_ts or metrics.start_ts).isoformat()

                    tool_data = [
                        (
                            metrics.query_id,
                            tool.name,
                            tool.duration_ms,
                            int((tool.start_ts - metrics.start_ts) * 1000) if tool.start_ts else None,
                            int((tool.start_ts - metrics.start_ts) * 1000) + tool.duration_ms if tool.start_ts else None,
                            tool.result_count,
                            tool.top_relevance,
                            tool.error,
                            query_timestamp,  # Set created_at to match query timestamp
                        )
                        for tool in metrics.tools
                    ]

                    conn.executemany("""
                        INSERT INTO tool_metrics (
                            query_id, tool_name, duration_ms, start_offset_ms,
                            end_offset_ms, result_count, top_relevance, error, created_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """, tool_data)

                conn.commit()

            except sqlite3.Error as e:
                conn.rollback()
                raise

    def get_by_query_id(self, query_id: str) -> Optional[Dict]:
        """Retrieve metrics for a specific query.

        Args:
            query_id: Query ID to retrieve

        Returns:
            Dictionary with query metrics, or None if not found
        """
        conn = self._get_connection()

        with self._lock if self._is_memory_db else threading.Lock():
            cursor = conn.execute("""
                SELECT query_id, session_id, message_id, timestamp, status,
                       total_ms, pre_context_ms, planner_ms, tools_total_ms,
                       inter_tool_inference_ms, synthesis_ms, summarization_ms,
                       messages_loaded, total_messages, turns_loaded,
                       error_type, error_message, query_summary, model_name
                FROM query_metrics
                WHERE query_id = ?
            """, (query_id,))

            row = cursor.fetchone()
            if not row:
                return None

            return {
                "query_id": row[0],
                "session_id": row[1],
                "message_id": row[2],
                "timestamp": row[3],
                "status": row[4],
                "total_ms": row[5],
                "pre_context_ms": row[6],
                "planner_ms": row[7],
                "tools_total_ms": row[8],
                "inter_tool_inference_ms": row[9],
                "synthesis_ms": row[10],
                "summarization_ms": row[11],
                "messages_loaded": row[12],
                "total_messages": row[13],
                "turns_loaded": row[14],
                "error_type": row[15],
                "error_message": row[16],
                "query_summary": row[17],
                "model_name": row[18],
            }

    def get_tool_metrics(self, query_id: str) -> List[Dict]:
        """Retrieve tool metrics for a specific query.

        Args:
            query_id: Query ID to retrieve tool metrics for

        Returns:
            List of dictionaries with tool metrics
        """
        conn = self._get_connection()

        with self._lock if self._is_memory_db else threading.Lock():
            cursor = conn.execute("""
                SELECT tool_name, duration_ms, start_offset_ms, end_offset_ms,
                       result_count, top_relevance, error
                FROM tool_metrics
                WHERE query_id = ?
                ORDER BY start_offset_ms
            """, (query_id,))

            results = []
            for row in cursor.fetchall():
                results.append({
                    "tool_name": row[0],
                    "duration_ms": row[1],
                    "start_offset_ms": row[2],
                    "end_offset_ms": row[3],
                    "result_count": row[4],
                    "top_relevance": row[5],
                    "error": row[6],
                })

            return results

    def get_slowest_queries(self, limit: int = 10, since: Optional[datetime] = None) -> List[Dict]:
        """Get slowest queries by total execution time.

        Args:
            limit: Maximum number of queries to return
            since: Optional datetime to filter queries after this time

        Returns:
            List of dictionaries with query metrics, ordered by total_ms DESC
        """
        conn = self._get_connection()

        with self._lock if self._is_memory_db else threading.Lock():
            if since:
                cursor = conn.execute("""
                    SELECT query_id, session_id, message_id, timestamp, status,
                           total_ms, pre_context_ms, tools_total_ms, synthesis_ms, query_summary
                    FROM query_metrics
                    WHERE timestamp >= ?
                    ORDER BY total_ms DESC
                    LIMIT ?
                """, (since.isoformat(), limit))
            else:
                cursor = conn.execute("""
                    SELECT query_id, session_id, message_id, timestamp, status,
                           total_ms, pre_context_ms, tools_total_ms, synthesis_ms, query_summary
                    FROM query_metrics
                    ORDER BY total_ms DESC
                    LIMIT ?
                """, (limit,))

            results = []
            for row in cursor.fetchall():
                results.append({
                    "query_id": row[0],
                    "session_id": row[1],
                    "message_id": row[2],
                    "timestamp": row[3],
                    "status": row[4],
                    "total_ms": row[5],
                    "pre_context_ms": row[6],
                    "tools_total_ms": row[7],
                    "synthesis_ms": row[8],
                    "query_summary": row[9],
                })

            return results

    def get_tool_stats(self, since: Optional[datetime] = None) -> Dict[str, Dict]:
        """Get aggregated statistics by tool.

        Args:
            since: Optional datetime to filter tool executions after this time

        Returns:
            Dictionary mapping tool names to their statistics:
            {
                "tool_name": {
                    "count": int,
                    "avg_ms": float,
                    "max_ms": int,
                    "min_ms": int
                }
            }
        """
        conn = self._get_connection()

        with self._lock if self._is_memory_db else threading.Lock():
            if since:
                cursor = conn.execute("""
                    SELECT tool_name, COUNT(*) as count,
                           AVG(duration_ms) as avg_ms,
                           MAX(duration_ms) as max_ms,
                           MIN(duration_ms) as min_ms
                    FROM tool_metrics
                    WHERE created_at >= ?
                    GROUP BY tool_name
                    ORDER BY avg_ms DESC
                """, (since.isoformat(),))
            else:
                cursor = conn.execute("""
                    SELECT tool_name, COUNT(*) as count,
                           AVG(duration_ms) as avg_ms,
                           MAX(duration_ms) as max_ms,
                           MIN(duration_ms) as min_ms
                    FROM tool_metrics
                    GROUP BY tool_name
                    ORDER BY avg_ms DESC
                """)

            stats = {}
            for row in cursor.fetchall():
                stats[row[0]] = {
                    "count": row[1],
                    "avg_ms": round(row[2], 2) if row[2] else 0,
                    "max_ms": row[3],
                    "min_ms": row[4],
                }

            return stats

    def get_error_rate(self, since: Optional[datetime] = None) -> float:
        """Calculate error rate as percentage of failed queries.

        Args:
            since: Optional datetime to filter queries after this time

        Returns:
            Error rate as percentage (0.0 to 100.0)
        """
        conn = self._get_connection()

        with self._lock if self._is_memory_db else threading.Lock():
            if since:
                cursor = conn.execute("""
                    SELECT
                        COUNT(*) as total,
                        SUM(CASE WHEN status = 'error' THEN 1 ELSE 0 END) as errors
                    FROM query_metrics
                    WHERE timestamp >= ?
                """, (since.isoformat(),))
            else:
                cursor = conn.execute("""
                    SELECT
                        COUNT(*) as total,
                        SUM(CASE WHEN status = 'error' THEN 1 ELSE 0 END) as errors
                    FROM query_metrics
                """)

            row = cursor.fetchone()
            if not row or row[0] == 0:
                return 0.0

            total = row[0]
            errors = row[1] or 0
            return round((errors / total) * 100, 2)

    def close(self) -> None:
        """Close database connections.

        Should be called when shutting down to cleanly close connections.
        """
        if self._is_memory_db and hasattr(self, "_shared_connection"):
            self._shared_connection.close()
        elif hasattr(self._local, "connection"):
            self._local.connection.close()
