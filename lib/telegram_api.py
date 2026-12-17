import requests
from lib.config import TELEGRAM_API, BOT_TOKEN

_session = requests.Session()


def send_message(chat_id, text: str, reply_markup: dict = None, disable_notification: bool = False) -> dict:
    payload = {
        "chat_id": chat_id,
        "text": text,
        "disable_web_page_preview": False,
        "disable_notification": disable_notification,
    }
    if reply_markup:
        payload["reply_markup"] = reply_markup
    r = _session.post(f"{TELEGRAM_API}/sendMessage", json=payload, timeout=10)
    result = r.json()
    if not result.get("ok"):
        print("TELEGRAM sendMessage FAILED:", result, "| token_len:", len(BOT_TOKEN))
    return result


def send_photo(chat_id, file_id: str, caption: str, disable_notification: bool = False) -> dict:
    r = _session.post(
        f"{TELEGRAM_API}/sendPhoto",
        json={
            "chat_id": chat_id,
            "photo": file_id,
            "caption": caption,
            "disable_notification": disable_notification,
        },
        timeout=15,
    )
    return r.json()


def send_animation(chat_id, file_id: str, caption: str, disable_notification: bool = False) -> dict:
    r = _session.post(
        f"{TELEGRAM_API}/sendAnimation",
        json={
            "chat_id": chat_id,
            "animation": file_id,
            "caption": caption,
            "disable_notification": disable_notification,
        },
        timeout=15,
    )
    return r.json()


def send_video(chat_id, file_id: str, caption: str, disable_notification: bool = False) -> dict:
    r = _session.post(
        f"{TELEGRAM_API}/sendVideo",
        json={
            "chat_id": chat_id,
            "video": file_id,
            "caption": caption,
            "disable_notification": disable_notification,
        },
        timeout=20,
    )
    return r.json()


def get_chat_title(chat_id) -> str:
    try:
        r = _session.post(f"{TELEGRAM_API}/getChat", json={"chat_id": chat_id}, timeout=5)
        data = r.json()
        if data.get("ok"):
            chat = data.get("result") or {}
            return (chat.get("title") or chat.get("username") or "").strip()
    except Exception as e:
        print("TELEGRAM getChat FAILED:", e)
    return ""


def answer_callback_query(callback_query_id: str, text: str = None) -> None:
    payload = {"callback_query_id": callback_query_id}
    if text:
        payload["text"] = text
    try:
        _session.post(f"{TELEGRAM_API}/answerCallbackQuery", json=payload, timeout=5)
    except Exception as e:
        print("TELEGRAM answerCallbackQuery FAILED:", e)


def set_webhook(url: str) -> dict:
    try:
        r = _session.post(
            f"{TELEGRAM_API}/setWebhook",
            json={
                "url": url,
                "allowed_updates": ["message", "callback_query", "my_chat_member"],
            },
            timeout=10,
        )
        data = r.json()
        print("TELEGRAM setWebhook:", data)
        return data
    except Exception as e:
        print("TELEGRAM setWebhook FAILED:", e)
        return {"ok": False, "error": str(e)}


def inline_keyboard(rows: list) -> dict:
    """rows: list of lists of {'text': ..., 'callback_data': ...}"""
    return {"inline_keyboard": rows}
