import os
import threading
import time
import traceback
from flask import Flask, request, jsonify

from lib.config import BOT_TOKEN, ADMIN_ID, WEBHOOK_URL
from lib.handlers import handle_update, process_due_schedules
from lib.telegram_api import set_webhook

app = Flask(__name__)

_bg_started = False
_bg_lock = threading.Lock()


def _scheduler_loop() -> None:
    """Check due scheduled posts every 30 seconds in the background."""
    while True:
        try:
            summary = process_due_schedules()
            if summary.get("count"):
                print("SCHEDULER POSTED:", summary)
        except Exception:
            print("scheduler error:\n", traceback.format_exc())
        time.sleep(30)


def _auto_configure_webhook() -> None:
    """Automatically register Telegram webhook on Render using RENDER_EXTERNAL_URL."""
    if not BOT_TOKEN or not WEBHOOK_URL:
        print("AUTO WEBHOOK SKIPPED -> BOT_TOKEN set:", bool(BOT_TOKEN), "| WEBHOOK_URL:", WEBHOOK_URL)
        return
    target = f"{WEBHOOK_URL}/api/webhook"
    print("AUTO SETTING WEBHOOK ->", target)
    set_webhook(target)


def start_background_services() -> None:
    global _bg_started
    with _bg_lock:
        if _bg_started:
            return
        _bg_started = True
        threading.Thread(target=_auto_configure_webhook, daemon=True).start()
        threading.Thread(target=_scheduler_loop, daemon=True).start()


@app.route("/", methods=["GET"])
@app.route("/health", methods=["GET"])
def health():
    return jsonify({"status": "ok", "bot": "alive"})


@app.route("/api/webhook", methods=["GET"])
def webhook_health():
    return jsonify({"status": "bot is alive"})


@app.route("/api/webhook", methods=["POST"])
def webhook():
    update = request.get_json(force=True, silent=True) or {}
    try:
        handle_update(update)
    except Exception:
        print("handler error:\n", traceback.format_exc())
    return jsonify({"ok": True})


@app.route("/api/cron", methods=["GET", "POST"])
def cron():
    try:
        summary = process_due_schedules()
        print("CRON RESULT:", summary)
        return jsonify(summary)
    except Exception:
        print("cron error:\n", traceback.format_exc())
        return jsonify({"ok": False, "error": "cron failed"}), 500


# Start background scheduler & auto-webhook when loaded under Gunicorn on Render
if os.environ.get("DISABLE_BACKGROUND_SERVICES", "").lower() != "true":
    start_background_services()


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "10000"))
    print("Starting Render bot server on port", port, "| ADMIN_ID:", ADMIN_ID)
    app.run(host="0.0.0.0", port=port)
