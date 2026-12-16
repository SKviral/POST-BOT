import os

# --- Telegram ---
BOT_TOKEN = os.environ.get("BOT_TOKEN", "")
TELEGRAM_API = f"https://api.telegram.org/bot{BOT_TOKEN}"

# Only this Telegram user ID is allowed to control the bot
ADMIN_ID = int(os.environ.get("ADMIN_ID", "0"))

# --- Database (Neon / Vercel Postgres) ---
DATABASE_URL = (
    os.environ.get("POSTGRES_URL")
    or os.environ.get("DATABASE_URL")
    or os.environ.get("POSTGRES_URL_NON_POOLING")
    or ""
)
