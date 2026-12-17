import os

# --- Telegram ---
BOT_TOKEN = os.environ.get("BOT_TOKEN", "").strip()
TELEGRAM_API = f"https://api.telegram.org/bot{BOT_TOKEN}"

# Only this Telegram user ID is allowed to control the bot
ADMIN_ID = int(os.environ.get("ADMIN_ID", "0"))

# --- Render / Webhook ---
RENDER_EXTERNAL_URL = os.environ.get("RENDER_EXTERNAL_URL", "").strip().rstrip("/")
WEBHOOK_URL = os.environ.get("WEBHOOK_URL", "").strip().rstrip("/") or RENDER_EXTERNAL_URL

# --- Local built-in SQLite storage (no external database needed) ---
SQLITE_PATH = os.environ.get("SQLITE_PATH", "bot_data.db").strip() or "bot_data.db"
