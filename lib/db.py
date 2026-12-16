import psycopg2
from psycopg2.extras import RealDictCursor
from lib.config import DATABASE_URL

_schema_initialized = False
_PENDING_COLUMNS = {"link", "file_id", "media_type", "state"}

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT
);

CREATE TABLE IF NOT EXISTS channels (
    chat_id TEXT PRIMARY KEY,
    title TEXT,
    added_at TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE IF NOT EXISTS pending (
    chat_id TEXT PRIMARY KEY,
    link TEXT,
    file_id TEXT,
    media_type TEXT,
    state TEXT,
    updated_at TIMESTAMPTZ DEFAULT now()
);
"""


def _connect():
    if not DATABASE_URL:
        raise RuntimeError("DATABASE_URL (POSTGRES_URL) is not set")
    kwargs = {}
    if "sslmode=" not in DATABASE_URL:
        kwargs["sslmode"] = "require"
    conn = psycopg2.connect(DATABASE_URL, **kwargs)
    _ensure_schema(conn)
    return conn


def _ensure_schema(conn) -> None:
    global _schema_initialized
    if _schema_initialized:
        return
    with conn.cursor() as cur:
        cur.execute(_SCHEMA_SQL)
    conn.commit()
    _schema_initialized = True


# ---------- settings (header / footer) ----------

def get_setting(key: str, default: str = "") -> str:
    conn = _connect()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT value FROM settings WHERE key = %s", (key,))
            row = cur.fetchone()
        return row[0] if row and row[0] is not None else default
    finally:
        conn.close()


def set_setting(key: str, value: str) -> None:
    conn = _connect()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO settings (key, value)
                VALUES (%s, %s)
                ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value
                """,
                (key, value),
            )
        conn.commit()
    finally:
        conn.close()


# ---------- channels ----------

def list_channels() -> list:
    conn = _connect()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SELECT chat_id, title FROM channels ORDER BY added_at ASC")
            return [dict(row) for row in cur.fetchall()]
    finally:
        conn.close()


def add_channel(chat_id: str, title: str = "") -> None:
    conn = _connect()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO channels (chat_id, title)
                VALUES (%s, %s)
                ON CONFLICT (chat_id) DO UPDATE SET title = EXCLUDED.title
                """,
                (str(chat_id), title),
            )
        conn.commit()
    finally:
        conn.close()


def remove_channel(chat_id: str) -> None:
    conn = _connect()
    try:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM channels WHERE chat_id = %s", (str(chat_id),))
        conn.commit()
    finally:
        conn.close()


# ---------- pending record (link, media, and menu "waiting for text" state) ----------

def get_pending(admin_chat_id: int) -> dict | None:
    conn = _connect()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                "SELECT * FROM pending WHERE chat_id = %s",
                (str(admin_chat_id),),
            )
            row = cur.fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def set_pending(admin_chat_id: int, **fields) -> None:
    """Upsert only the given fields; existing columns not passed are left untouched."""
    invalid = set(fields) - _PENDING_COLUMNS
    if invalid:
        raise ValueError(f"Invalid pending columns: {sorted(invalid)}")

    conn = _connect()
    try:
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
        conn.commit()
    finally:
        conn.close()


def clear_pending(admin_chat_id: int) -> None:
    conn = _connect()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "DELETE FROM pending WHERE chat_id = %s",
                (str(admin_chat_id),),
            )
        conn.commit()
    finally:
        conn.close()
