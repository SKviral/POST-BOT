import psycopg2
from psycopg2.extras import RealDictCursor
from lib.config import DATABASE_URL

DEFAULT_CATEGORY = "সাধারণ"

_schema_initialized = False
_PENDING_COLUMNS = {"link", "file_id", "media_type", "state", "selected_category"}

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
    updated_at TIMESTAMPTZ DEFAULT now()
);

ALTER TABLE pending ADD COLUMN IF NOT EXISTS selected_category TEXT;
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


# ---------- settings (header / footer / order_mode / silent_mode) ----------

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


# ---------- categories ----------

def list_categories() -> list:
    conn = _connect()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SELECT id, name FROM categories ORDER BY id ASC")
            return [dict(row) for row in cur.fetchall()]
    finally:
        conn.close()


def get_category_by_id(cat_id: int) -> dict | None:
    conn = _connect()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SELECT id, name FROM categories WHERE id = %s", (cat_id,))
            row = cur.fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def add_category(name: str) -> None:
    conn = _connect()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO categories (name)
                VALUES (%s)
                ON CONFLICT (name) DO NOTHING
                """,
                (name.strip(),),
            )
        conn.commit()
    finally:
        conn.close()


def remove_category(cat_id: int) -> str | None:
    """Delete a category by id and move any channels in it back to DEFAULT_CATEGORY."""
    conn = _connect()
    try:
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
        conn.commit()
        return name
    finally:
        conn.close()


# ---------- channels ----------

def list_channels(category: str | None = None) -> list:
    conn = _connect()
    try:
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
    finally:
        conn.close()


def add_channel(chat_id: str, title: str = "", category: str = DEFAULT_CATEGORY) -> None:
    cat = (category or DEFAULT_CATEGORY).strip() or DEFAULT_CATEGORY
    conn = _connect()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO channels (chat_id, title, category)
                VALUES (%s, %s, %s)
                ON CONFLICT (chat_id) DO UPDATE SET
                    title = EXCLUDED.title,
                    category = EXCLUDED.category
                """,
                (str(chat_id), title, cat),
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
