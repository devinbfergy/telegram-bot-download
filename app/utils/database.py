"""
SQLite-backed message store.

- All messages are persisted to a local SQLite file.
- Messages older than 24 hours are pruned on every write.
- `get_recent_messages` returns the last N minutes of history for a chat.
- All I/O is delegated to a thread pool via `asyncio.to_thread` so the event
  loop is never blocked.
"""

from __future__ import annotations

import asyncio
import logging
import sqlite3
import time
from typing import NamedTuple

logger = logging.getLogger(__name__)

MESSAGE_RETENTION_SECONDS = (
    7 * 24 * 60 * 60
)  # 7 days (guarantees last day of messages are kept)
EVENT_RETENTION_SECONDS = 90 * 24 * 60 * 60
DEFAULT_CONTEXT_MINUTES = 10


class StoredMessage(NamedTuple):
    username: str | None
    first_name: str | None
    message_text: str
    timestamp: float
    user_id: int | None = None
    chat_id: int | None = None


class UserMemory(NamedTuple):
    user_id: int
    username: str | None
    first_name: str | None
    memory: str
    updated_at: float
    chat_id: int = 0


class DownloadIssue(NamedTuple):
    chat_id: int
    url: str
    issue_type: str  # e.g. 'failed', 'incomplete_album'
    error_message: str | None = None
    total_items: int | None = None
    downloaded_items: int | None = None
    timestamp: float = 0.0
    user_id: int | None = None
    username: str | None = None
    first_name: str | None = None
    id: int | None = None


class EventMemory(NamedTuple):
    id: int
    chat_id: int
    title: str
    event_when: str | None
    location: str | None
    people: str | None
    items: str | None
    details: str | None
    updated_at: float


# ---------------------------------------------------------------------------
# Synchronous helpers (run inside a thread)
# ---------------------------------------------------------------------------


def init_db_sync(db_path: str) -> None:
    """Create tables and indexes if they do not already exist."""
    conn = sqlite3.connect(db_path)
    try:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS messages (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                chat_id      INTEGER NOT NULL,
                user_id      INTEGER,
                username     TEXT,
                first_name   TEXT,
                message_text TEXT    NOT NULL,
                timestamp    REAL    NOT NULL
            )
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_chat_timestamp
            ON messages (chat_id, timestamp)
        """)

        # Check existing user_memories schema for migration
        cols = [
            r[1] for r in conn.execute("PRAGMA table_info(user_memories)").fetchall()
        ]
        if cols and "chat_id" not in cols:
            conn.execute("ALTER TABLE user_memories RENAME TO old_user_memories")
            conn.execute("""
                CREATE TABLE user_memories (
                    chat_id      INTEGER NOT NULL DEFAULT 0,
                    user_id      INTEGER NOT NULL,
                    username     TEXT,
                    first_name   TEXT,
                    memory       TEXT NOT NULL DEFAULT '',
                    updated_at   REAL NOT NULL,
                    PRIMARY KEY (chat_id, user_id)
                )
            """)
            conn.execute("""
                INSERT INTO user_memories (chat_id, user_id, username, first_name, memory, updated_at)
                SELECT 0, user_id, username, first_name, memory, updated_at FROM old_user_memories
            """)
            conn.execute("DROP TABLE old_user_memories")
        else:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS user_memories (
                    chat_id      INTEGER NOT NULL DEFAULT 0,
                    user_id      INTEGER NOT NULL,
                    username     TEXT,
                    first_name   TEXT,
                    memory       TEXT NOT NULL DEFAULT '',
                    updated_at   REAL NOT NULL,
                    PRIMARY KEY (chat_id, user_id)
                )
            """)

        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_user_memories_updated
            ON user_memories (updated_at)
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS download_issues (
                id               INTEGER PRIMARY KEY AUTOINCREMENT,
                chat_id          INTEGER NOT NULL,
                user_id          INTEGER,
                username         TEXT,
                first_name       TEXT,
                url              TEXT    NOT NULL,
                issue_type       TEXT    NOT NULL,
                error_message    TEXT,
                total_items      INTEGER,
                downloaded_items INTEGER,
                timestamp        REAL    NOT NULL
            )
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_download_issues_chat_timestamp
            ON download_issues (chat_id, timestamp)
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_download_issues_timestamp
            ON download_issues (timestamp)
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS event_memories (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                chat_id      INTEGER NOT NULL,
                event_key    TEXT NOT NULL,
                title        TEXT NOT NULL,
                event_when   TEXT,
                location     TEXT,
                people       TEXT,
                items        TEXT,
                details      TEXT,
                updated_at   REAL NOT NULL,
                UNIQUE (chat_id, event_key)
            )
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_event_memories_chat_updated
            ON event_memories (chat_id, updated_at)
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS scheduled_messages (
                id               INTEGER PRIMARY KEY AUTOINCREMENT,
                chat_id          INTEGER NOT NULL,
                target_username  TEXT NOT NULL,
                message_text     TEXT NOT NULL,
                send_at          REAL NOT NULL,
                created_at       REAL NOT NULL,
                sent_at          REAL
            )
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_scheduled_messages_pending
            ON scheduled_messages (send_at, sent_at)
        """)
        conn.commit()
        logger.info("database.initialized db_path=%s", db_path)
    finally:
        conn.close()


def _store_message_sync(
    db_path: str,
    chat_id: int,
    user_id: int | None,
    username: str | None,
    first_name: str | None,
    message_text: str,
) -> None:
    now = time.time()
    cutoff = now - MESSAGE_RETENTION_SECONDS
    conn = sqlite3.connect(db_path)
    try:
        conn.execute(
            """
            INSERT INTO messages (chat_id, user_id, username, first_name, message_text, timestamp)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (chat_id, user_id, username, first_name, message_text, now),
        )
        # Prune messages older than retention window on every write to keep DB small.
        deleted = conn.execute(
            "DELETE FROM messages WHERE timestamp < ?", (cutoff,)
        ).rowcount
        conn.commit()
        if deleted:
            logger.debug("database.pruned rows=%d", deleted)
    finally:
        conn.close()


def _record_user_interaction_sync(
    db_path: str,
    user_id: int,
    username: str | None,
    first_name: str | None,
    chat_id: int = 0,
) -> None:
    now = time.time()
    conn = sqlite3.connect(db_path)
    try:
        conn.execute(
            """
            INSERT INTO user_memories (chat_id, user_id, username, first_name, memory, updated_at)
            VALUES (?, ?, ?, ?, '', ?)
            ON CONFLICT(chat_id, user_id) DO UPDATE SET
                username = COALESCE(excluded.username, user_memories.username),
                first_name = COALESCE(excluded.first_name, user_memories.first_name)
            """,
            (chat_id, user_id, username, first_name, now),
        )
        conn.commit()
    finally:
        conn.close()


def _set_user_memory_sync(
    db_path: str,
    user_id: int,
    username: str | None,
    first_name: str | None,
    memory: str,
    chat_id: int = 0,
) -> None:
    now = time.time()
    conn = sqlite3.connect(db_path)
    try:
        conn.execute(
            """
            INSERT INTO user_memories (chat_id, user_id, username, first_name, memory, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(chat_id, user_id) DO UPDATE SET
                username = COALESCE(excluded.username, user_memories.username),
                first_name = COALESCE(excluded.first_name, user_memories.first_name),
                memory = excluded.memory,
                updated_at = excluded.updated_at
            """,
            (chat_id, user_id, username, first_name, memory, now),
        )
        conn.commit()
    finally:
        conn.close()


def _get_user_memory_sync(
    db_path: str, user_id: int, chat_id: int | None = None
) -> UserMemory | None:
    try:
        conn = sqlite3.connect(db_path)
    except sqlite3.Error as exc:
        logger.warning("database: could not connect to %s: %s", db_path, exc)
        return None
    try:
        if chat_id is not None:
            row = conn.execute(
                """
                SELECT user_id, username, first_name, memory, updated_at, chat_id
                FROM user_memories
                WHERE user_id = ? AND chat_id = ?
                """,
                (user_id, chat_id),
            ).fetchone()
        else:
            row = conn.execute(
                """
                SELECT user_id, username, first_name, memory, updated_at, chat_id
                FROM user_memories
                WHERE user_id = ?
                ORDER BY updated_at DESC LIMIT 1
                """,
                (user_id,),
            ).fetchone()
        return UserMemory(*row) if row else None
    except sqlite3.Error as exc:
        logger.warning("database: query failed in _get_user_memory_sync: %s", exc)
        return None
    finally:
        conn.close()


def _get_user_memories_sync(
    db_path: str, user_ids: list[int], chat_id: int | None = None
) -> dict[int, UserMemory]:
    if not user_ids:
        return {}
    try:
        conn = sqlite3.connect(db_path)
    except sqlite3.Error as exc:
        logger.warning("database: could not connect to %s: %s", db_path, exc)
        return {}
    try:
        placeholders = ",".join("?" for _ in user_ids)
        result: dict[int, UserMemory] = {}
        if chat_id is not None:
            params = list(user_ids) + [chat_id]
            rows = conn.execute(
                f"""
                SELECT user_id, username, first_name, memory, updated_at, chat_id
                FROM user_memories
                WHERE user_id IN ({placeholders}) AND chat_id = ?
                """,
                params,
            ).fetchall()
            for row in rows:
                result[row[0]] = UserMemory(*row)
        else:
            rows = conn.execute(
                f"""
                SELECT user_id, username, first_name, memory, updated_at, chat_id
                FROM user_memories
                WHERE user_id IN ({placeholders})
                ORDER BY updated_at DESC
                """,
                user_ids,
            ).fetchall()
            for row in rows:
                if row[0] not in result:
                    result[row[0]] = UserMemory(*row)
        return result
    except sqlite3.Error as exc:
        logger.warning("database: query failed in _get_user_memories_sync: %s", exc)
        return {}
    finally:
        conn.close()


def _get_all_user_memories_sync(db_path: str) -> list[UserMemory]:
    try:
        conn = sqlite3.connect(db_path)
    except sqlite3.Error as exc:
        logger.warning("database: could not connect to %s: %s", db_path, exc)
        return []
    try:
        rows = conn.execute(
            """
            SELECT user_id, username, first_name, memory, updated_at
            FROM user_memories
            ORDER BY updated_at DESC
            """
        ).fetchall()
        return [UserMemory(*row) for row in rows]
    except sqlite3.Error as exc:
        logger.warning("database: query failed in _get_all_user_memories_sync: %s", exc)
        return []
    finally:
        conn.close()


def _get_messages_for_last_day_sync(
    db_path: str, hours: float = 24.0
) -> list[StoredMessage]:
    cutoff = time.time() - (hours * 3600)
    try:
        conn = sqlite3.connect(db_path)
    except sqlite3.Error as exc:
        logger.warning("database: could not connect to %s: %s", db_path, exc)
        return []
    try:
        rows = conn.execute(
            """
            SELECT username, first_name, message_text, timestamp, user_id, chat_id
            FROM messages
            WHERE timestamp >= ? AND user_id IS NOT NULL
            ORDER BY timestamp ASC
            """,
            (cutoff,),
        ).fetchall()
        return [StoredMessage(*row) for row in rows]
    except sqlite3.Error as exc:
        logger.warning(
            "database: query failed in _get_messages_for_last_day_sync: %s", exc
        )
        return []
    finally:
        conn.close()


def _get_recent_messages_sync(
    db_path: str,
    chat_id: int,
    minutes: int = DEFAULT_CONTEXT_MINUTES,
) -> list[StoredMessage]:
    cutoff = time.time() - (minutes * 60)
    conn = sqlite3.connect(db_path)
    try:
        rows = conn.execute(
            """
            SELECT username, first_name, message_text, timestamp, user_id, chat_id
            FROM messages
            WHERE chat_id = ? AND timestamp > ?
            ORDER BY timestamp ASC
            """,
            (chat_id, cutoff),
        ).fetchall()
        return [StoredMessage(*row) for row in rows]
    finally:
        conn.close()


def _record_download_issue_sync(
    db_path: str,
    chat_id: int,
    url: str,
    issue_type: str,
    error_message: str | None = None,
    total_items: int | None = None,
    downloaded_items: int | None = None,
    user_id: int | None = None,
    username: str | None = None,
    first_name: str | None = None,
) -> None:
    now = time.time()
    cutoff = now - MESSAGE_RETENTION_SECONDS
    conn = sqlite3.connect(db_path)
    try:
        conn.execute(
            """
            INSERT INTO download_issues (
                chat_id, user_id, username, first_name, url,
                issue_type, error_message, total_items, downloaded_items, timestamp
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                chat_id,
                user_id,
                username,
                first_name,
                url,
                issue_type,
                error_message,
                total_items,
                downloaded_items,
                now,
            ),
        )
        conn.execute("DELETE FROM download_issues WHERE timestamp < ?", (cutoff,))
        conn.commit()
    finally:
        conn.close()


def _get_recent_download_issues_sync(
    db_path: str,
    chat_id: int | None = None,
    hours: float = 24.0,
    limit: int = 10,
) -> list[DownloadIssue]:
    cutoff = time.time() - (hours * 3600)
    try:
        conn = sqlite3.connect(db_path)
    except sqlite3.Error as exc:
        logger.warning("database: could not connect to %s: %s", db_path, exc)
        return []
    try:
        if chat_id is not None:
            rows = conn.execute(
                """
                SELECT chat_id, url, issue_type, error_message, total_items, downloaded_items, timestamp, user_id, username, first_name, id
                FROM download_issues
                WHERE chat_id = ? AND timestamp >= ?
                ORDER BY timestamp DESC
                LIMIT ?
                """,
                (chat_id, cutoff, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT chat_id, url, issue_type, error_message, total_items, downloaded_items, timestamp, user_id, username, first_name, id
                FROM download_issues
                WHERE timestamp >= ?
                ORDER BY timestamp DESC
                LIMIT ?
                """,
                (cutoff, limit),
            ).fetchall()
        return [DownloadIssue(*row) for row in rows]
    except sqlite3.Error as exc:
        logger.warning(
            "database: query failed in _get_recent_download_issues_sync: %s", exc
        )
        return []
    finally:
        conn.close()


def _upsert_event_memory_sync(
    db_path: str,
    chat_id: int,
    event_key: str,
    title: str,
    event_when: str | None,
    location: str | None,
    people: str | None,
    items: str | None,
    details: str | None,
) -> None:
    now = time.time()
    conn = sqlite3.connect(db_path)
    try:
        conn.execute(
            """
            INSERT INTO event_memories
                (chat_id, event_key, title, event_when, location, people, items, details, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(chat_id, event_key) DO UPDATE SET
                title = excluded.title,
                event_when = excluded.event_when,
                location = excluded.location,
                people = excluded.people,
                items = excluded.items,
                details = excluded.details,
                updated_at = excluded.updated_at
            """,
            (
                chat_id,
                event_key,
                title,
                event_when,
                location,
                people,
                items,
                details,
                now,
            ),
        )
        conn.execute(
            "DELETE FROM event_memories WHERE updated_at < ?",
            (now - EVENT_RETENTION_SECONDS,),
        )
        conn.commit()
    finally:
        conn.close()


def _get_recent_event_memories_sync(
    db_path: str, chat_id: int, days: float = 90.0, limit: int = 20
) -> list[EventMemory]:
    cutoff = time.time() - (days * 24 * 60 * 60)
    try:
        conn = sqlite3.connect(db_path)
    except sqlite3.Error as exc:
        logger.warning("database: could not connect to %s: %s", db_path, exc)
        return []
    try:
        rows = conn.execute(
            """
            SELECT id, chat_id, title, event_when, location, people, items, details, updated_at
            FROM event_memories
            WHERE chat_id = ? AND updated_at >= ?
            ORDER BY updated_at DESC
            LIMIT ?
            """,
            (chat_id, cutoff, limit),
        ).fetchall()
        return [EventMemory(*row) for row in rows]
    except sqlite3.Error as exc:
        logger.warning(
            "database: query failed in _get_recent_event_memories_sync: %s", exc
        )
        return []
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Async public API
# ---------------------------------------------------------------------------


async def init_db(db_path: str) -> None:
    """Async wrapper – initialise the database (create tables/indexes)."""
    await asyncio.to_thread(init_db_sync, db_path)


async def store_message(
    db_path: str,
    chat_id: int,
    user_id: int | None,
    username: str | None,
    first_name: str | None,
    message_text: str,
) -> None:
    """Persist a single message and prune records older than the retention window."""
    await asyncio.to_thread(
        _store_message_sync,
        db_path,
        chat_id,
        user_id,
        username,
        first_name,
        message_text,
    )


async def record_user_interaction(
    db_path: str,
    user_id: int,
    username: str | None,
    first_name: str | None,
    chat_id: int = 0,
) -> None:
    """Record that a user spoke to us, registering them in user_memories if not present."""
    await asyncio.to_thread(
        _record_user_interaction_sync,
        db_path,
        user_id,
        username,
        first_name,
        chat_id,
    )


async def set_user_memory(
    db_path: str,
    user_id: int,
    username: str | None,
    first_name: str | None,
    memory: str,
    chat_id: int = 0,
) -> None:
    """Save or update memory for a user in a specific chat."""
    await asyncio.to_thread(
        _set_user_memory_sync,
        db_path,
        user_id,
        username,
        first_name,
        memory,
        chat_id,
    )


async def get_user_memory(
    db_path: str,
    user_id: int,
    chat_id: int | None = None,
) -> UserMemory | None:
    """Retrieve memory record for a specific user ID (optionally scoped to a chat)."""
    return await asyncio.to_thread(_get_user_memory_sync, db_path, user_id, chat_id)


async def get_user_memories(
    db_path: str,
    user_ids: list[int],
    chat_id: int | None = None,
) -> dict[int, UserMemory]:
    """Retrieve memory records for a list of user IDs (optionally scoped to a chat)."""
    return await asyncio.to_thread(_get_user_memories_sync, db_path, user_ids, chat_id)


async def get_all_user_memories(
    db_path: str,
) -> list[UserMemory]:
    """Retrieve all stored user memories."""
    return await asyncio.to_thread(_get_all_user_memories_sync, db_path)


async def get_messages_for_last_day(
    db_path: str,
    hours: float = 24.0,
) -> list[StoredMessage]:
    """Retrieve all messages from the last N hours that have a non-null user_id."""
    return await asyncio.to_thread(_get_messages_for_last_day_sync, db_path, hours)


async def get_recent_messages(
    db_path: str,
    chat_id: int,
    minutes: int = DEFAULT_CONTEXT_MINUTES,
) -> list[StoredMessage]:
    """Return all messages in *chat_id* from the last *minutes* minutes."""
    return await asyncio.to_thread(_get_recent_messages_sync, db_path, chat_id, minutes)


async def record_download_issue(
    db_path: str,
    chat_id: int,
    url: str,
    issue_type: str,
    error_message: str | None = None,
    total_items: int | None = None,
    downloaded_items: int | None = None,
    user_id: int | None = None,
    username: str | None = None,
    first_name: str | None = None,
) -> None:
    """Record a failed or incomplete download issue."""
    await asyncio.to_thread(
        _record_download_issue_sync,
        db_path,
        chat_id,
        url,
        issue_type,
        error_message,
        total_items,
        downloaded_items,
        user_id,
        username,
        first_name,
    )


async def get_recent_download_issues(
    db_path: str,
    chat_id: int | None = None,
    hours: float = 24.0,
    limit: int = 10,
) -> list[DownloadIssue]:
    """Retrieve recent download issues (optionally scoped to a chat)."""
    return await asyncio.to_thread(
        _get_recent_download_issues_sync, db_path, chat_id, hours, limit
    )


async def upsert_event_memory(
    db_path: str,
    chat_id: int,
    event_key: str,
    title: str,
    event_when: str | None = None,
    location: str | None = None,
    people: str | None = None,
    items: str | None = None,
    details: str | None = None,
) -> None:
    """Create or update one event in a specific chat."""
    await asyncio.to_thread(
        _upsert_event_memory_sync,
        db_path,
        chat_id,
        event_key,
        title,
        event_when,
        location,
        people,
        items,
        details,
    )


async def get_recent_event_memories(
    db_path: str, chat_id: int, days: float = 90.0, limit: int = 20
) -> list[EventMemory]:
    """Retrieve event memories belonging only to ``chat_id``."""
    return await asyncio.to_thread(
        _get_recent_event_memories_sync, db_path, chat_id, days, limit
    )


def format_event_memories(events: list[EventMemory]) -> str:
    """Format shared event facts for an AI prompt."""
    if not events:
        return "(no remembered events)"
    lines: list[str] = []
    for event in events:
        parts = [f"- {event.title}"]
        if event.event_when:
            parts.append(f"when: {event.event_when}")
        if event.location:
            parts.append(f"where: {event.location}")
        if event.people:
            parts.append(f"people: {event.people}")
        if event.items:
            parts.append(f"bringing: {event.items}")
        if event.details:
            parts.append(event.details)
        lines.append("; ".join(parts))
    return "\n".join(lines)


def format_download_issues(issues: list[DownloadIssue]) -> str:
    """Format a list of DownloadIssue tuples into a readable string block for prompts."""
    if not issues:
        return "(no recent download issues)"
    lines: list[str] = []
    for issue in issues:
        sender = (
            issue.first_name
            or (f"@{issue.username}" if issue.username else None)
            or "user"
        )
        if issue.issue_type == "incomplete_album":
            details = f"Only downloaded {issue.downloaded_items or 0} of {issue.total_items or '?'} photos/items"
            if issue.error_message:
                details += f" ({issue.error_message})"
            lines.append(
                f"- [Incomplete Album] {issue.url} (requested by {sender}): {details}"
            )
        else:
            err = issue.error_message or "Download failed"
            lines.append(
                f"- [Failed Download] {issue.url} (requested by {sender}): {err}"
            )
    return "\n".join(lines)


class ScheduledMessage(NamedTuple):
    id: int
    chat_id: int
    target_username: str
    message_text: str
    send_at: float


def _create_scheduled_message_sync(
    db_path: str,
    chat_id: int,
    target_username: str,
    message_text: str,
    send_at: float,
) -> int:
    conn = sqlite3.connect(db_path)
    try:
        cursor = conn.execute(
            """
            INSERT INTO scheduled_messages
                (chat_id, target_username, message_text, send_at, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (chat_id, target_username, message_text, send_at, time.time()),
        )
        conn.commit()
        return int(cursor.lastrowid)
    finally:
        conn.close()


def _get_pending_scheduled_messages_sync(
    db_path: str,
) -> list[ScheduledMessage]:
    conn = sqlite3.connect(db_path)
    try:
        rows = conn.execute(
            """
            SELECT id, chat_id, target_username, message_text, send_at
            FROM scheduled_messages
            WHERE sent_at IS NULL
            ORDER BY send_at
            """
        ).fetchall()
        return [ScheduledMessage(*row) for row in rows]
    finally:
        conn.close()


def _mark_scheduled_message_sent_sync(db_path: str, message_id: int) -> None:
    conn = sqlite3.connect(db_path)
    try:
        conn.execute(
            "UPDATE scheduled_messages SET sent_at = ? WHERE id = ?",
            (time.time(), message_id),
        )
        conn.commit()
    finally:
        conn.close()


async def create_scheduled_message(
    db_path: str,
    chat_id: int,
    target_username: str,
    message_text: str,
    send_at: float,
) -> int:
    return await asyncio.to_thread(
        _create_scheduled_message_sync,
        db_path,
        chat_id,
        target_username,
        message_text,
        send_at,
    )


def get_pending_scheduled_messages(db_path: str) -> list[ScheduledMessage]:
    """Return pending messages synchronously during application startup."""
    return _get_pending_scheduled_messages_sync(db_path)


async def mark_scheduled_message_sent(db_path: str, message_id: int) -> None:
    await asyncio.to_thread(_mark_scheduled_message_sent_sync, db_path, message_id)
