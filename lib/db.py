import sqlite3
import threading
import time
from lib.config import SQLITE_PATH

DEFAULT_CATEGORY = "সাধারণ"

_lock = threading.RLock()
_conn = None
_PENDING_COLUMNS = {"link", "file_id", "media_type", "state", "selected_category", "schedule_channel_id"}

_SCHEMA_SQL = f"""
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT
);

CREATE TABLE IF NOT EXISTS categories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT UNIQUE NOT NULL,
    created_at REAL DEFAULT (strftime('%s','now'))
);

CREATE TABLE IF NOT EXISTS channels (
    chat_id TEXT PRIMARY KEY,
    title TEXT DEFAULT '',
    category TEXT DEFAULT '{DEFAULT_CATEGORY}',
    added_at REAL DEFAULT (strftime('%s','now'))
);

CREATE TABLE IF NOT EXISTS pending (
    chat_id TEXT PRIMARY KEY,
    link TEXT,
    file_id TEXT,
    media_type TEXT,
    state TEXT,
    selected_category TEXT,
    schedule_channel_id TEXT,
    updated_at REAL DEFAULT (strftime('%s','now'))
);

CREATE TABLE IF NOT EXISTS channel_schedules (
    channel_id TEXT PRIMARY KEY,
    interval_minutes INTEGER NOT NULL DEFAULT 60,
    is_active INTEGER NOT NULL DEFAULT 1,
    last_posted_at REAL,
    next_run_at REAL
);

CREATE TABLE IF NOT EXISTS scheduled_posts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    channel_id TEXT NOT NULL,
    file_id TEXT,
    media_type TEXT,
    link TEXT,
    status TEXT NOT NULL DEFAULT 'pending',
    created_at REAL DEFAULT (strftime('%s','now')),
    posted_at REAL
);

CREATE INDEX IF NOT EXISTS idx_scheduled_posts_channel_status
    ON scheduled_posts (channel_id, status, id);

CREATE TABLE IF NOT EXISTS detected_channels (
    chat_id TEXT PRIMARY KEY,
    title TEXT DEFAULT '',
    detected_at REAL DEFAULT (strftime('%s','now'))
);
"""


def _get_conn() -> sqlite3.Connection:
    global _conn
    if _conn is None:
        conn = sqlite3.connect(SQLITE_PATH, check_same_thread=False, timeout=15)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.executescript(_SCHEMA_SQL)
        conn.commit()
        _conn = conn
    return _conn


# ---------- settings (header / footer / order_mode / silent_mode) ----------

def get_settings() -> dict:
    with _lock:
        conn = _get_conn()
        rows = conn.execute("SELECT key, value FROM settings").fetchall()
        return {r["key"]: r["value"] for r in rows if r["value"] is not None}


def get_setting(key: str, default: str = "") -> str:
    with _lock:
        conn = _get_conn()
        row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        return row["value"] if row and row["value"] is not None else default


def set_setting(key: str, value: str) -> None:
    with _lock:
        conn = _get_conn()
        conn.execute(
            """
            INSERT INTO settings (key, value)
            VALUES (?, ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value
            """,
            (key, value),
        )
        conn.commit()


# ---------- categories ----------

def list_categories() -> list:
    with _lock:
        conn = _get_conn()
        rows = conn.execute("SELECT id, name FROM categories ORDER BY id ASC").fetchall()
        return [dict(r) for r in rows]


def get_category_by_id(cat_id: int) -> dict | None:
    with _lock:
        conn = _get_conn()
        row = conn.execute("SELECT id, name FROM categories WHERE id = ?", (int(cat_id),)).fetchone()
        return dict(row) if row else None


def add_category(name: str) -> None:
    with _lock:
        conn = _get_conn()
        conn.execute(
            "INSERT OR IGNORE INTO categories (name) VALUES (?)",
            (name.strip(),),
        )
        conn.commit()


def remove_category(cat_id: int) -> str | None:
    """Delete a category by id and move any channels in it back to DEFAULT_CATEGORY."""
    with _lock:
        conn = _get_conn()
        row = conn.execute("SELECT name FROM categories WHERE id = ?", (int(cat_id),)).fetchone()
        if not row:
            return None
        name = row["name"]
        conn.execute("UPDATE channels SET category = ? WHERE category = ?", (DEFAULT_CATEGORY, name))
        conn.execute("DELETE FROM categories WHERE id = ?", (int(cat_id),))
        conn.commit()
        return name


# ---------- channels ----------

def list_channels(category: str | None = None) -> list:
    with _lock:
        conn = _get_conn()
        if category is not None:
            rows = conn.execute(
                """
                SELECT chat_id, title, COALESCE(NULLIF(category, ''), ?) AS category
                FROM channels
                WHERE COALESCE(NULLIF(category, ''), ?) = ?
                ORDER BY added_at ASC, rowid ASC
                """,
                (DEFAULT_CATEGORY, DEFAULT_CATEGORY, category),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT chat_id, title, COALESCE(NULLIF(category, ''), ?) AS category
                FROM channels
                ORDER BY added_at ASC, rowid ASC
                """,
                (DEFAULT_CATEGORY,),
            ).fetchall()
        return [dict(r) for r in rows]


def get_channel(chat_id: str) -> dict | None:
    with _lock:
        conn = _get_conn()
        row = conn.execute(
            """
            SELECT chat_id, title, COALESCE(NULLIF(category, ''), ?) AS category
            FROM channels
            WHERE chat_id = ?
            """,
            (DEFAULT_CATEGORY, str(chat_id)),
        ).fetchone()
        return dict(row) if row else None


def update_channel_title(chat_id: str, title: str) -> None:
    if not title:
        return
    with _lock:
        conn = _get_conn()
        conn.execute(
            "UPDATE channels SET title = ? WHERE chat_id = ?",
            (title.strip(), str(chat_id)),
        )
        conn.commit()


def add_channel(chat_id: str, title: str = "", category: str = DEFAULT_CATEGORY) -> None:
    cat = (category or DEFAULT_CATEGORY).strip() or DEFAULT_CATEGORY
    clean_title = (title or "").strip()
    with _lock:
        conn = _get_conn()
        conn.execute(
            """
            INSERT INTO channels (chat_id, title, category, added_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(chat_id) DO UPDATE SET
                title = COALESCE(NULLIF(excluded.title, ''), channels.title),
                category = excluded.category
            """,
            (str(chat_id), clean_title, cat, time.time()),
        )
        conn.commit()


def remove_channel(chat_id: str) -> None:
    with _lock:
        conn = _get_conn()
        conn.execute("DELETE FROM channels WHERE chat_id = ?", (str(chat_id),))
        conn.commit()


# ---------- auto-detected channels (when bot is made admin) ----------

def save_detected_channel(chat_id: str, title: str = "") -> None:
    with _lock:
        conn = _get_conn()
        conn.execute(
            """
            INSERT INTO detected_channels (chat_id, title, detected_at)
            VALUES (?, ?, ?)
            ON CONFLICT(chat_id) DO UPDATE SET
                title = excluded.title,
                detected_at = excluded.detected_at
            """,
            (str(chat_id), title or "", time.time()),
        )
        conn.commit()


def get_detected_channel(chat_id: str) -> dict | None:
    with _lock:
        conn = _get_conn()
        row = conn.execute(
            "SELECT chat_id, title FROM detected_channels WHERE chat_id = ?",
            (str(chat_id),),
        ).fetchone()
        return dict(row) if row else None


def delete_detected_channel(chat_id: str) -> None:
    with _lock:
        conn = _get_conn()
        conn.execute("DELETE FROM detected_channels WHERE chat_id = ?", (str(chat_id),))
        conn.commit()


# ---------- scheduled posts & channel schedules ----------

def _schedule_dict(row) -> dict:
    d = dict(row)
    d["is_active"] = bool(d["is_active"])
    return d


def get_channel_schedule(channel_id: str) -> dict | None:
    with _lock:
        conn = _get_conn()
        row = conn.execute(
            "SELECT * FROM channel_schedules WHERE channel_id = ?",
            (str(channel_id),),
        ).fetchone()
        return _schedule_dict(row) if row else None


def list_channel_schedules() -> dict:
    """Return {channel_id: schedule_dict}."""
    with _lock:
        conn = _get_conn()
        rows = conn.execute("SELECT * FROM channel_schedules").fetchall()
        return {r["channel_id"]: _schedule_dict(r) for r in rows}


def set_channel_schedule_interval(channel_id: str, interval_minutes: int, activate: bool = True) -> None:
    mins = int(interval_minutes)
    next_run = time.time() + mins * 60
    with _lock:
        conn = _get_conn()
        conn.execute(
            """
            INSERT INTO channel_schedules (channel_id, interval_minutes, is_active, next_run_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(channel_id) DO UPDATE SET
                interval_minutes = excluded.interval_minutes,
                is_active = excluded.is_active,
                next_run_at = excluded.next_run_at
            """,
            (str(channel_id), mins, 1 if activate else 0, next_run),
        )
        conn.commit()


def toggle_channel_schedule(channel_id: str) -> bool:
    """Toggle is_active for a channel schedule; creates default 60m schedule if missing. Returns new is_active."""
    now = time.time()
    with _lock:
        conn = _get_conn()
        row = conn.execute(
            "SELECT is_active, interval_minutes, next_run_at FROM channel_schedules WHERE channel_id = ?",
            (str(channel_id),),
        ).fetchone()
        if not row:
            conn.execute(
                """
                INSERT INTO channel_schedules (channel_id, interval_minutes, is_active, next_run_at)
                VALUES (?, 60, 1, ?)
                """,
                (str(channel_id), now + 3600),
            )
            conn.commit()
            return True

        new_state = not bool(row["is_active"])
        if new_state:
            existing_next = row["next_run_at"]
            next_run = existing_next if (existing_next and existing_next > now) else (now + row["interval_minutes"] * 60)
            conn.execute(
                "UPDATE channel_schedules SET is_active = 1, next_run_at = ? WHERE channel_id = ?",
                (next_run, str(channel_id)),
            )
        else:
            conn.execute(
                "UPDATE channel_schedules SET is_active = 0 WHERE channel_id = ?",
                (str(channel_id),),
            )
        conn.commit()
        return new_state


def add_scheduled_post(channel_id: str, file_id: str | None, media_type: str, link: str) -> int:
    """Add a post to the channel's queue and return the new pending count for that channel."""
    with _lock:
        conn = _get_conn()
        conn.execute(
            """
            INSERT INTO scheduled_posts (channel_id, file_id, media_type, link, status, created_at)
            VALUES (?, ?, ?, ?, 'pending', ?)
            """,
            (str(channel_id), file_id, media_type, link, time.time()),
        )
        count = conn.execute(
            "SELECT COUNT(*) FROM scheduled_posts WHERE channel_id = ? AND status = 'pending'",
            (str(channel_id),),
        ).fetchone()[0]
        conn.commit()
        return count


def count_pending_scheduled_posts(channel_id: str | None = None) -> dict | int:
    with _lock:
        conn = _get_conn()
        if channel_id is not None:
            return conn.execute(
                "SELECT COUNT(*) FROM scheduled_posts WHERE channel_id = ? AND status = 'pending'",
                (str(channel_id),),
            ).fetchone()[0]
        rows = conn.execute(
            """
            SELECT channel_id, COUNT(*) AS cnt
            FROM scheduled_posts
            WHERE status = 'pending'
            GROUP BY channel_id
            """
        ).fetchall()
        return {r["channel_id"]: r["cnt"] for r in rows}


def clear_scheduled_posts(channel_id: str) -> int:
    with _lock:
        conn = _get_conn()
        cur = conn.execute(
            "DELETE FROM scheduled_posts WHERE channel_id = ? AND status = 'pending'",
            (str(channel_id),),
        )
        conn.commit()
        return cur.rowcount


def get_due_schedules() -> list:
    """Return active channel schedules whose next_run_at has arrived and have at least 1 pending post."""
    now = time.time()
    with _lock:
        conn = _get_conn()
        rows = conn.execute(
            """
            SELECT cs.*
            FROM channel_schedules cs
            WHERE cs.is_active = 1
              AND (cs.next_run_at IS NULL OR cs.next_run_at <= ?)
              AND EXISTS (
                  SELECT 1 FROM scheduled_posts sp
                  WHERE sp.channel_id = cs.channel_id AND sp.status = 'pending'
              )
            """,
            (now,),
        ).fetchall()
        return [_schedule_dict(r) for r in rows]


def get_next_scheduled_post(channel_id: str) -> dict | None:
    with _lock:
        conn = _get_conn()
        row = conn.execute(
            """
            SELECT * FROM scheduled_posts
            WHERE channel_id = ? AND status = 'pending'
            ORDER BY id ASC
            LIMIT 1
            """,
            (str(channel_id),),
        ).fetchone()
        return dict(row) if row else None


def claim_next_scheduled_post(channel_id: str) -> dict | None:
    """Atomically claim the oldest pending post for a channel so concurrent runs never double-post."""
    with _lock:
        conn = _get_conn()
        row = conn.execute(
            """
            SELECT * FROM scheduled_posts
            WHERE channel_id = ? AND status = 'pending'
            ORDER BY id ASC
            LIMIT 1
            """,
            (str(channel_id),),
        ).fetchone()
        if not row:
            return None
        conn.execute(
            "UPDATE scheduled_posts SET status = 'processing' WHERE id = ?",
            (row["id"],),
        )
        conn.commit()
        return dict(row)


def mark_scheduled_post_done(post_id: int, channel_id: str, ok: bool) -> None:
    """Mark a queued post sent/failed and advance the channel schedule's next_run_at."""
    status = "sent" if ok else "failed"
    now = time.time()
    with _lock:
        conn = _get_conn()
        conn.execute(
            "UPDATE scheduled_posts SET status = ?, posted_at = ? WHERE id = ?",
            (status, now, int(post_id)),
        )
        row = conn.execute(
            "SELECT interval_minutes FROM channel_schedules WHERE channel_id = ?",
            (str(channel_id),),
        ).fetchone()
        if row:
            next_run = now + row["interval_minutes"] * 60
            conn.execute(
                """
                UPDATE channel_schedules
                SET last_posted_at = ?, next_run_at = ?
                WHERE channel_id = ?
                """,
                (now, next_run, str(channel_id)),
            )
        conn.commit()


# ---------- pending record (link, media, and menu "waiting for text" state) ----------

def get_pending(admin_chat_id: int) -> dict | None:
    with _lock:
        conn = _get_conn()
        row = conn.execute(
            "SELECT * FROM pending WHERE chat_id = ?",
            (str(admin_chat_id),),
        ).fetchone()
        return dict(row) if row else None


def set_pending(admin_chat_id: int, **fields) -> None:
    """Upsert only the given fields; existing columns not passed are left untouched."""
    invalid = set(fields) - _PENDING_COLUMNS
    if invalid:
        raise ValueError(f"Invalid pending columns: {sorted(invalid)}")

    now = time.time()
    with _lock:
        conn = _get_conn()
        if not fields:
            conn.execute(
                """
                INSERT OR IGNORE INTO pending (chat_id, updated_at)
                VALUES (?, ?)
                """,
                (str(admin_chat_id), now),
            )
        else:
            cols = list(fields.keys())
            vals = [fields[c] for c in cols]
            col_list = ", ".join(["chat_id", *cols, "updated_at"])
            placeholders = ", ".join(["?"] * (2 + len(cols)))
            updates = ", ".join(
                [f"{c} = excluded.{c}" for c in cols] + ["updated_at = excluded.updated_at"]
            )
            conn.execute(
                f"""
                INSERT INTO pending ({col_list})
                VALUES ({placeholders})
                ON CONFLICT(chat_id) DO UPDATE SET {updates}
                """,
                [str(admin_chat_id), *vals, now],
            )
        conn.commit()


def clear_pending(admin_chat_id: int) -> None:
    with _lock:
        conn = _get_conn()
        conn.execute("DELETE FROM pending WHERE chat_id = ?", (str(admin_chat_id),))
        conn.commit()
