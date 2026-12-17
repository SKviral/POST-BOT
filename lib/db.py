import psycopg2
from psycopg2.extras import RealDictCursor
from lib.config import DATABASE_URL

DEFAULT_CATEGORY = "সাধারণ"

_conn = None
_schema_initialized = False
_PENDING_COLUMNS = {"link", "file_id", "media_type", "state", "selected_category", "schedule_channel_id"}

_SCHEMA_SQL = f"""
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT
);

CREATE TABLE IF NOT EXISTS categories (
    id SERIAL PRIMARY KEY,
    name TEXT UNIQUE NOT NULL,
    created_at TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE IF NOT EXISTS channels (
    chat_id TEXT PRIMARY KEY,
    title TEXT,
    category TEXT DEFAULT '{DEFAULT_CATEGORY}',
    added_at TIMESTAMPTZ DEFAULT now()
);

ALTER TABLE channels ADD COLUMN IF NOT EXISTS category TEXT DEFAULT '{DEFAULT_CATEGORY}';

CREATE TABLE IF NOT EXISTS pending (
    chat_id TEXT PRIMARY KEY,
    link TEXT,
    file_id TEXT,
    media_type TEXT,
    state TEXT,
    selected_category TEXT,
    schedule_channel_id TEXT,
    updated_at TIMESTAMPTZ DEFAULT now()
);

ALTER TABLE pending ADD COLUMN IF NOT EXISTS selected_category TEXT;
ALTER TABLE pending ADD COLUMN IF NOT EXISTS schedule_channel_id TEXT;

CREATE TABLE IF NOT EXISTS channel_schedules (
    channel_id TEXT PRIMARY KEY,
    interval_minutes INTEGER NOT NULL DEFAULT 60,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    last_posted_at TIMESTAMPTZ,
    next_run_at TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS scheduled_posts (
    id SERIAL PRIMARY KEY,
    channel_id TEXT NOT NULL,
    file_id TEXT,
    media_type TEXT,
    link TEXT,
    status TEXT NOT NULL DEFAULT 'pending',
    created_at TIMESTAMPTZ DEFAULT now(),
    posted_at TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS idx_scheduled_posts_channel_status
    ON scheduled_posts (channel_id, status, id);

CREATE TABLE IF NOT EXISTS detected_channels (
    chat_id TEXT PRIMARY KEY,
    title TEXT,
    detected_at TIMESTAMPTZ DEFAULT now()
);
"""


def _close_conn() -> None:
    global _conn
    if _conn is not None:
        try:
            _conn.close()
        except Exception:
            pass
        _conn = None


def _get_conn():
    global _conn, _schema_initialized
    if not DATABASE_URL:
        raise RuntimeError("DATABASE_URL (POSTGRES_URL) is not set")
    if _conn is None or _conn.closed != 0:
        kwargs = {"connect_timeout": 10}
        if "sslmode=" not in DATABASE_URL:
            kwargs["sslmode"] = "require"
        _conn = psycopg2.connect(DATABASE_URL, **kwargs)
    if not _schema_initialized:
        with _conn.cursor() as cur:
            cur.execute(_SCHEMA_SQL)
        _conn.commit()
        _schema_initialized = True
    return _conn


def _run(fn, write: bool = False):
    """Execute fn(conn) reusing the persistent connection; auto-reconnect once if Neon closed it."""
    for attempt in range(2):
        conn = _get_conn()
        try:
            result = fn(conn)
            if write:
                conn.commit()
            return result
        except (psycopg2.OperationalError, psycopg2.InterfaceError):
            _close_conn()
            if attempt == 1:
                raise
        except Exception:
            try:
                conn.rollback()
            except Exception:
                _close_conn()
            raise


# ---------- settings (header / footer / order_mode / silent_mode) ----------

def get_settings() -> dict:
    def _q(conn):
        with conn.cursor() as cur:
            cur.execute("SELECT key, value FROM settings")
            return {k: v for k, v in cur.fetchall() if v is not None}
    return _run(_q)


def get_setting(key: str, default: str = "") -> str:
    def _q(conn):
        with conn.cursor() as cur:
            cur.execute("SELECT value FROM settings WHERE key = %s", (key,))
            row = cur.fetchone()
        return row[0] if row and row[0] is not None else default
    return _run(_q)


def set_setting(key: str, value: str) -> None:
    def _q(conn):
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO settings (key, value)
                VALUES (%s, %s)
                ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value
                """,
                (key, value),
            )
    _run(_q, write=True)


# ---------- categories ----------

def list_categories() -> list:
    def _q(conn):
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SELECT id, name FROM categories ORDER BY id ASC")
            return [dict(row) for row in cur.fetchall()]
    return _run(_q)


def get_category_by_id(cat_id: int) -> dict | None:
    def _q(conn):
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SELECT id, name FROM categories WHERE id = %s", (cat_id,))
            row = cur.fetchone()
        return dict(row) if row else None
    return _run(_q)


def add_category(name: str) -> None:
    def _q(conn):
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO categories (name)
                VALUES (%s)
                ON CONFLICT (name) DO NOTHING
                """,
                (name.strip(),),
            )
    _run(_q, write=True)


def remove_category(cat_id: int) -> str | None:
    """Delete a category by id and move any channels in it back to DEFAULT_CATEGORY."""
    def _q(conn):
        with conn.cursor() as cur:
            cur.execute("SELECT name FROM categories WHERE id = %s", (cat_id,))
            row = cur.fetchone()
            if not row:
                return None
            name = row[0]
            cur.execute(
                "UPDATE channels SET category = %s WHERE category = %s",
                (DEFAULT_CATEGORY, name),
            )
            cur.execute("DELETE FROM categories WHERE id = %s", (cat_id,))
            return name
    return _run(_q, write=True)


# ---------- channels ----------

def list_channels(category: str | None = None) -> list:
    def _q(conn):
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            if category is not None:
                cur.execute(
                    """
                    SELECT chat_id, title, COALESCE(NULLIF(category, ''), %s) AS category
                    FROM channels
                    WHERE COALESCE(NULLIF(category, ''), %s) = %s
                    ORDER BY added_at ASC
                    """,
                    (DEFAULT_CATEGORY, DEFAULT_CATEGORY, category),
                )
            else:
                cur.execute(
                    """
                    SELECT chat_id, title, COALESCE(NULLIF(category, ''), %s) AS category
                    FROM channels
                    ORDER BY added_at ASC
                    """,
                    (DEFAULT_CATEGORY,),
                )
            return [dict(row) for row in cur.fetchall()]
    return _run(_q)


def get_channel(chat_id: str) -> dict | None:
    def _q(conn):
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                """
                SELECT chat_id, title, COALESCE(NULLIF(category, ''), %s) AS category
                FROM channels
                WHERE chat_id = %s
                """,
                (DEFAULT_CATEGORY, str(chat_id)),
            )
            row = cur.fetchone()
        return dict(row) if row else None
    return _run(_q)


def update_channel_title(chat_id: str, title: str) -> None:
    if not title:
        return

    def _q(conn):
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE channels SET title = %s WHERE chat_id = %s",
                (title.strip(), str(chat_id)),
            )
    _run(_q, write=True)


def add_channel(chat_id: str, title: str = "", category: str = DEFAULT_CATEGORY) -> None:
    cat = (category or DEFAULT_CATEGORY).strip() or DEFAULT_CATEGORY

    def _q(conn):
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO channels (chat_id, title, category)
                VALUES (%s, %s, %s)
                ON CONFLICT (chat_id) DO UPDATE SET
                    title = COALESCE(NULLIF(EXCLUDED.title, ''), channels.title),
                    category = EXCLUDED.category
                """,
                (str(chat_id), (title or "").strip(), cat),
            )
    _run(_q, write=True)


def remove_channel(chat_id: str) -> None:
    def _q(conn):
        with conn.cursor() as cur:
            cur.execute("DELETE FROM channels WHERE chat_id = %s", (str(chat_id),))
    _run(_q, write=True)


# ---------- auto-detected channels (when bot is made admin) ----------

def save_detected_channel(chat_id: str, title: str = "") -> None:
    def _q(conn):
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO detected_channels (chat_id, title, detected_at)
                VALUES (%s, %s, now())
                ON CONFLICT (chat_id) DO UPDATE SET
                    title = EXCLUDED.title,
                    detected_at = now()
                """,
                (str(chat_id), title or ""),
            )
    _run(_q, write=True)


def get_detected_channel(chat_id: str) -> dict | None:
    def _q(conn):
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                "SELECT chat_id, title FROM detected_channels WHERE chat_id = %s",
                (str(chat_id),),
            )
            row = cur.fetchone()
        return dict(row) if row else None
    return _run(_q)


def delete_detected_channel(chat_id: str) -> None:
    def _q(conn):
        with conn.cursor() as cur:
            cur.execute(
                "DELETE FROM detected_channels WHERE chat_id = %s",
                (str(chat_id),),
            )
    _run(_q, write=True)


# ---------- scheduled posts & channel schedules ----------

def get_channel_schedule(channel_id: str) -> dict | None:
    def _q(conn):
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                "SELECT * FROM channel_schedules WHERE channel_id = %s",
                (str(channel_id),),
            )
            row = cur.fetchone()
        return dict(row) if row else None
    return _run(_q)


def list_channel_schedules() -> dict:
    """Return {channel_id: schedule_dict}."""
    def _q(conn):
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SELECT * FROM channel_schedules")
            return {row["channel_id"]: dict(row) for row in cur.fetchall()}
    return _run(_q)


def set_channel_schedule_interval(channel_id: str, interval_minutes: int, activate: bool = True) -> None:
    mins = int(interval_minutes)

    def _q(conn):
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO channel_schedules (channel_id, interval_minutes, is_active, next_run_at)
                VALUES (%s, %s, %s, now() + (%s * interval '1 minute'))
                ON CONFLICT (channel_id) DO UPDATE SET
                    interval_minutes = EXCLUDED.interval_minutes,
                    is_active = EXCLUDED.is_active,
                    next_run_at = now() + (%s * interval '1 minute')
                """,
                (str(channel_id), mins, activate, mins, mins),
            )
    _run(_q, write=True)


def toggle_channel_schedule(channel_id: str) -> bool:
    """Toggle is_active for a channel schedule; creates default 60m schedule if missing. Returns new is_active."""
    def _q(conn):
        with conn.cursor() as cur:
            cur.execute(
                "SELECT is_active, interval_minutes FROM channel_schedules WHERE channel_id = %s",
                (str(channel_id),),
            )
            row = cur.fetchone()
            if not row:
                cur.execute(
                    """
                    INSERT INTO channel_schedules (channel_id, interval_minutes, is_active, next_run_at)
                    VALUES (%s, 60, TRUE, now() + interval '60 minutes')
                    """,
                    (str(channel_id),),
                )
                return True
            new_state = not row[0]
            interval_mins = row[1]
            if new_state:
                cur.execute(
                    """
                    UPDATE channel_schedules
                    SET is_active = TRUE,
                        next_run_at = COALESCE(
                            CASE WHEN next_run_at IS NOT NULL AND next_run_at > now() THEN next_run_at END,
                            now() + (%s * interval '1 minute')
                        )
                    WHERE channel_id = %s
                    """,
                    (interval_mins, str(channel_id)),
                )
            else:
                cur.execute(
                    "UPDATE channel_schedules SET is_active = FALSE WHERE channel_id = %s",
                    (str(channel_id),),
                )
            return new_state
    return _run(_q, write=True)


def add_scheduled_post(channel_id: str, file_id: str | None, media_type: str, link: str) -> int:
    """Add a post to the channel's queue and return the new pending count for that channel."""
    def _q(conn):
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO scheduled_posts (channel_id, file_id, media_type, link, status)
                VALUES (%s, %s, %s, %s, 'pending')
                """,
                (str(channel_id), file_id, media_type, link),
            )
            cur.execute(
                "SELECT COUNT(*) FROM scheduled_posts WHERE channel_id = %s AND status = 'pending'",
                (str(channel_id),),
            )
            return cur.fetchone()[0]
    return _run(_q, write=True)


def count_pending_scheduled_posts(channel_id: str | None = None) -> dict | int:
    def _q(conn):
        with conn.cursor() as cur:
            if channel_id is not None:
                cur.execute(
                    "SELECT COUNT(*) FROM scheduled_posts WHERE channel_id = %s AND status = 'pending'",
                    (str(channel_id),),
                )
                return cur.fetchone()[0]
            cur.execute(
                """
                SELECT channel_id, COUNT(*)
                FROM scheduled_posts
                WHERE status = 'pending'
                GROUP BY channel_id
                """
            )
            return {row[0]: row[1] for row in cur.fetchall()}
    return _run(_q)


def clear_scheduled_posts(channel_id: str) -> int:
    def _q(conn):
        with conn.cursor() as cur:
            cur.execute(
                "DELETE FROM scheduled_posts WHERE channel_id = %s AND status = 'pending'",
                (str(channel_id),),
            )
            return cur.rowcount
    return _run(_q, write=True)


def get_due_schedules() -> list:
    """Return active channel schedules whose next_run_at has arrived and have at least 1 pending post."""
    def _q(conn):
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                """
                SELECT cs.*
                FROM channel_schedules cs
                WHERE cs.is_active = TRUE
                  AND (cs.next_run_at IS NULL OR cs.next_run_at <= now())
                  AND EXISTS (
                      SELECT 1 FROM scheduled_posts sp
                      WHERE sp.channel_id = cs.channel_id AND sp.status = 'pending'
                  )
                """
            )
            return [dict(row) for row in cur.fetchall()]
    return _run(_q)


def get_next_scheduled_post(channel_id: str) -> dict | None:
    def _q(conn):
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                """
                SELECT * FROM scheduled_posts
                WHERE channel_id = %s AND status = 'pending'
                ORDER BY id ASC
                LIMIT 1
                """,
                (str(channel_id),),
            )
            row = cur.fetchone()
        return dict(row) if row else None
    return _run(_q)


def mark_scheduled_post_done(post_id: int, channel_id: str, ok: bool) -> None:
    """Mark a queued post sent/failed and advance the channel schedule's next_run_at."""
    status = "sent" if ok else "failed"

    def _q(conn):
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE scheduled_posts
                SET status = %s, posted_at = now()
                WHERE id = %s
                """,
                (status, int(post_id)),
            )
            cur.execute(
                """
                UPDATE channel_schedules
                SET last_posted_at = now(),
                    next_run_at = now() + (interval_minutes * interval '1 minute')
                WHERE channel_id = %s
                """,
                (str(channel_id),),
            )
    _run(_q, write=True)


# ---------- pending record (link, media, and menu "waiting for text" state) ----------

def get_pending(admin_chat_id: int) -> dict | None:
    def _q(conn):
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                "SELECT * FROM pending WHERE chat_id = %s",
                (str(admin_chat_id),),
            )
            row = cur.fetchone()
        return dict(row) if row else None
    return _run(_q)


def set_pending(admin_chat_id: int, **fields) -> None:
    """Upsert only the given fields; existing columns not passed are left untouched."""
    invalid = set(fields) - _PENDING_COLUMNS
    if invalid:
        raise ValueError(f"Invalid pending columns: {sorted(invalid)}")

    def _q(conn):
        with conn.cursor() as cur:
            if not fields:
                cur.execute(
                    """
                    INSERT INTO pending (chat_id, updated_at)
                    VALUES (%s, now())
                    ON CONFLICT (chat_id) DO NOTHING
                    """,
                    (str(admin_chat_id),),
                )
            else:
                cols = list(fields.keys())
                vals = [fields[c] for c in cols]
                col_list = ", ".join(["chat_id", *cols, "updated_at"])
                placeholders = ", ".join(["%s"] * (1 + len(cols)) + ["now()"])
                updates = ", ".join(
                    [f"{c} = EXCLUDED.{c}" for c in cols] + ["updated_at = now()"]
                )
                cur.execute(
                    f"""
                    INSERT INTO pending ({col_list})
                    VALUES ({placeholders})
                    ON CONFLICT (chat_id) DO UPDATE SET {updates}
                    """,
                    [str(admin_chat_id), *vals],
                )
    _run(_q, write=True)


def clear_pending(admin_chat_id: int) -> None:
    def _q(conn):
        with conn.cursor() as cur:
            cur.execute(
                "DELETE FROM pending WHERE chat_id = %s",
                (str(admin_chat_id),),
            )
    _run(_q, write=True)
