from lib.config import ADMIN_ID
from lib import db
from lib.telegram_api import (
    send_message, send_photo, send_animation, send_video,
    answer_callback_query, inline_keyboard,
)


def get_order_mode() -> str:
    return db.get_setting("order_mode", "link_first")


def order_label(mode: str) -> str:
    return "মিডিয়া ➜ লিংক" if mode == "media_first" else "লিংক ➜ মিডিয়া"


def is_silent_mode() -> bool:
    return db.get_setting("silent_mode", "off") == "on"


def silent_label(enabled: bool) -> str:
    return "চালু 🔕" if enabled else "বন্ধ 🔔"


def build_main_menu() -> dict:
    mode = get_order_mode()
    silent = is_silent_mode()
    return inline_keyboard([
        [{"text": "➕ চ্যানেল যোগ", "callback_data": "add_channel"},
         {"text": "➖ চ্যানেল বাদ", "callback_data": "remove_channel"}],
        [{"text": "📋 চ্যানেল লিস্ট", "callback_data": "list_channels"},
         {"text": "📁 ক্যাটাগরি", "callback_data": "manage_categories"}],
        [{"text": "✏️ হেডার সেট", "callback_data": "set_header"},
         {"text": "✏️ ফুটার সেট", "callback_data": "set_footer"}],
        [{"text": "👁 হেডার/ফুটার দেখাও", "callback_data": "view_hf"}],
        [{"text": f"🔄 অর্ডার: {order_label(mode)}", "callback_data": "toggle_order"}],
        [{"text": f"🔕 সাইলেন্ট মোড: {silent_label(silent)}", "callback_data": "toggle_silent"}],
        [{"text": "❓ সাহায্য", "callback_data": "help"}],
    ])


VIDEO_CONFIRM = inline_keyboard([
    [{"text": "✅ পোস্ট করো", "callback_data": "confirm_video"},
     {"text": "❌ বাতিল", "callback_data": "cancel_video"}],
])


def help_text() -> str:
    mode = get_order_mode()
    silent = is_silent_mode()
    if mode == "link_first":
        steps = "১. আগে লিংক পাঠাও\n২. তারপর ছবি, GIF অথবা ভিডিও পাঠাও"
    else:
        steps = "১. আগে ছবি, GIF অথবা ভিডিও পাঠাও\n২. তারপর লিংক পাঠাও"
    return (
        f"বর্তমান মোড: {order_label(mode)}\n"
        f"সাইলেন্ট মোড: {silent_label(silent)}\n\n"
        "ব্যবহার:\n" + steps + "\n"
        "   - ক্যাটাগরি যোগ করা থাকলে পোস্ট করার আগে ক্যাটাগরি সিলেক্ট করতে পারবে\n"
        "   - ক্যাটাগরি না থাকলে ছবি/GIF সাথে সাথে পোস্ট হবে, ভিডিওতে কনফার্ম চাইবে\n\n"
        "মেনু থেকে অর্ডার, সাইলেন্ট মোড, ক্যাটাগরি, চ্যানেল, হেডার ও ফুটার ম্যানেজ করতে পারো।"
    )


def build_caption(link: str) -> str:
    header = db.get_setting("header", "")
    footer = db.get_setting("footer", "")
    parts = [p for p in [header, link, footer] if p]
    return "\n\n".join(parts)


def post_to_channels(admin_chat_id, file_id: str, link: str, media_type: str, category: str | None = None) -> None:
    caption = build_caption(link)
    channels = db.list_channels(category=category)
    if not channels:
        if category:
            send_message(admin_chat_id, f"📁 {category} ক্যাটাগরিতে কোনো চ্যানেল যোগ করা নেই।")
        else:
            send_message(admin_chat_id, "কোনো চ্যানেল যোগ করা নেই। মেনু থেকে চ্যানেল যোগ করো।")
        return

    silent = is_silent_mode()
    sender = {"photo": send_photo, "animation": send_animation, "video": send_video}[media_type]

    sent, failed = 0, []
    for ch in channels:
        result = sender(ch["chat_id"], file_id, caption, disable_notification=silent)
        if result.get("ok"):
            sent += 1
        else:
            failed.append(str(ch["chat_id"]))

    cat_part = f" (📁 {category})" if category else ""
    silent_part = " [সাইলেন্ট 🔕]" if silent else ""
    summary = f"পোস্ট করা হয়েছে {sent} চ্যানেলে{cat_part}{silent_part} ✅"
    if failed:
        summary += f"\nব্যর্থ: {', '.join(failed)}"
    send_message(admin_chat_id, summary)


def build_post_category_keyboard() -> dict:
    categories = db.list_categories()
    all_channels = db.list_channels()
    counts = {}
    for ch in all_channels:
        cat = ch.get("category") or db.DEFAULT_CATEGORY
        counts[cat] = counts.get(cat, 0) + 1

    rows = [
        [{"text": f"📢 সব চ্যানেলে পোস্ট করো ({len(all_channels)})", "callback_data": "post_cat:all"}]
    ]
    for cat in categories:
        cnt = counts.get(cat["name"], 0)
        rows.append([{"text": f"📁 {cat['name']} ({cnt})", "callback_data": f"post_cat:{cat['id']}"}])

    default_cnt = counts.get(db.DEFAULT_CATEGORY, 0)
    if default_cnt > 0:
        rows.append([{"text": f"📁 {db.DEFAULT_CATEGORY} ({default_cnt})", "callback_data": "post_cat:0"}])

    rows.append([{"text": "❌ বাতিল", "callback_data": "cancel_video"}])
    return inline_keyboard(rows)


def finalize_post(chat_id, link: str, file_id: str, media_type: str) -> None:
    """Both link and media are known — ask category if categories exist, otherwise post/confirm."""
    categories = db.list_categories()
    if categories:
        prompt = "কোন ক্যাটাগরিতে ভিডিও পোস্ট করবো?" if media_type == "video" else "কোন ক্যাটাগরিতে পোস্ট করবো?"
        send_message(chat_id, prompt, reply_markup=build_post_category_keyboard())
        return

    if media_type == "video":
        send_message(chat_id, "ভিডিও থাম্বেইল হিসেবে পোস্ট করবো?", reply_markup=VIDEO_CONFIRM)
        # keep the pending row as-is; confirm_video callback will use it
    else:
        post_to_channels(chat_id, file_id, link, media_type)
        db.clear_pending(chat_id)


def show_channels(chat_id) -> None:
    channels = db.list_channels()
    if not channels:
        send_message(chat_id, "কোনো চ্যানেল যোগ করা হয়নি।")
        return

    grouped = {}
    for c in channels:
        cat = c.get("category") or db.DEFAULT_CATEGORY
        grouped.setdefault(cat, []).append(c)

    blocks = []
    for cat, items in grouped.items():
        lines = [f"📁 {cat}:"]
        for c in items:
            title = f" ({c['title']})" if c.get("title") else ""
            lines.append(f"  - {c['chat_id']}{title}")
        blocks.append("\n".join(lines))

    send_message(chat_id, "যুক্ত চ্যানেলসমূহ:\n\n" + "\n\n".join(blocks))


def show_categories_menu(chat_id) -> None:
    categories = db.list_categories()
    all_channels = db.list_channels()
    counts = {}
    for ch in all_channels:
        cat = ch.get("category") or db.DEFAULT_CATEGORY
        counts[cat] = counts.get(cat, 0) + 1

    if categories:
        lines = [f"📁 {c['name']} ({counts.get(c['name'], 0)}টি চ্যানেল)" for c in categories]
        text = "ক্যাটাগরি লিস্ট:\n" + "\n".join(lines)
    else:
        text = "এখনো কোনো ক্যাটাগরি তৈরি করা হয়নি।"

    default_cnt = counts.get(db.DEFAULT_CATEGORY, 0)
    if default_cnt > 0:
        text += f"\n\n📁 {db.DEFAULT_CATEGORY}: {default_cnt}টি চ্যানেল"

    rows = [
        [{"text": "➕ নতুন ক্যাটাগরি যোগ", "callback_data": "add_category"}],
    ]
    if categories:
        rows.append([{"text": "➖ ক্যাটাগরি মুছুন", "callback_data": "delete_category_menu"}])
    rows.append([{"text": "🔙 মেইন মেনু", "callback_data": "main_menu"}])

    send_message(chat_id, text, reply_markup=inline_keyboard(rows))


def show_add_channel_category_picker(chat_id) -> None:
    categories = db.list_categories()
    rows = []
    for cat in categories:
        rows.append([{"text": f"📁 {cat['name']}", "callback_data": f"pick_add_cat:{cat['id']}"}])
    rows.append([{"text": f"📁 {db.DEFAULT_CATEGORY} (ক্যাটাগরি ছাড়া)", "callback_data": "pick_add_cat:0"}])
    rows.append([{"text": "➕ নতুন ক্যাটাগরি তৈরি", "callback_data": "add_category"}])
    rows.append([{"text": "🔙 মেইন মেনু", "callback_data": "main_menu"}])

    send_message(chat_id, "নতুন চ্যানেলটি কোন ক্যাটাগরিতে যোগ করতে চাও?", reply_markup=inline_keyboard(rows))


def show_header_footer(chat_id) -> None:
    header = db.get_setting("header", "(খালি)")
    footer = db.get_setting("footer", "(খালি)")
    send_message(chat_id, f"হেডার:\n{header}\n\nফুটার:\n{footer}")


def handle_callback(cq: dict) -> None:
    chat_id = cq["message"]["chat"]["id"]
    from_id = cq["from"]["id"]
    data = cq.get("data", "")
    cq_id = cq["id"]

    if from_id != ADMIN_ID:
        answer_callback_query(cq_id, "এই বটটি ব্যক্তিগত ব্যবহারের জন্য।")
        return

    answer_callback_query(cq_id)  # stop the button's loading spinner

    if data == "main_menu":
        db.set_pending(chat_id, state=None, selected_category=None)
        send_message(chat_id, help_text(), reply_markup=build_main_menu())

    elif data == "add_channel":
        show_add_channel_category_picker(chat_id)

    elif data.startswith("pick_add_cat:"):
        raw_id = data.split(":", 1)[1]
        if raw_id == "0":
            cat_name = db.DEFAULT_CATEGORY
        else:
            cat = db.get_category_by_id(int(raw_id))
            if not cat:
                send_message(chat_id, "ক্যাটাগরি পাওয়া যায়নি।", reply_markup=build_main_menu())
                return
            cat_name = cat["name"]
        db.set_pending(chat_id, state="awaiting_channel_add", selected_category=cat_name)
        send_message(
            chat_id,
            f"ক্যাটাগরি: 📁 {cat_name}\n\n"
            "এখন চ্যানেলের numeric ID পাঠাও (যেমন -1001234567890)।\n"
            "বটকে ওই চ্যানেলে অবশ্যই admin বানাতে হবে।",
        )

    elif data == "remove_channel":
        db.set_pending(chat_id, state="awaiting_channel_remove")
        send_message(chat_id, "যে চ্যানেল বাদ দিতে চাও তার ID পাঠাও।")

    elif data == "list_channels":
        show_channels(chat_id)

    elif data == "manage_categories":
        show_categories_menu(chat_id)

    elif data == "add_category":
        db.set_pending(chat_id, state="awaiting_category_add")
        send_message(chat_id, "নতুন ক্যাটাগরির নাম পাঠাও (যেমন: মুভি, নাটক, নিউজ)।")

    elif data == "delete_category_menu":
        categories = db.list_categories()
        if not categories:
            send_message(chat_id, "মুছে ফেলার মতো কোনো ক্যাটাগরি নেই।", reply_markup=build_main_menu())
            return
        rows = [
            [{"text": f"🗑️ {c['name']}", "callback_data": f"del_cat:{c['id']}"}]
            for c in categories
        ]
        rows.append([{"text": "🔙 ফিরে যাও", "callback_data": "manage_categories"}])
        send_message(
            chat_id,
            "যে ক্যাটাগরি মুছে ফেলতে চাও তা সিলেক্ট করো (ওই ক্যাটাগরির চ্যানেলগুলো 'সাধারণ'-এ চলে যাবে):",
            reply_markup=inline_keyboard(rows),
        )

    elif data.startswith("del_cat:"):
        cat_id = int(data.split(":", 1)[1])
        deleted_name = db.remove_category(cat_id)
        if deleted_name:
            send_message(chat_id, f"ক্যাটাগরি মুছে ফেলা হয়েছে: 📁 {deleted_name} ✅")
        else:
            send_message(chat_id, "ক্যাটাগরি পাওয়া যায়নি।")
        show_categories_menu(chat_id)

    elif data == "set_header":
        db.set_pending(chat_id, state="awaiting_header")
        send_message(chat_id, "নতুন হেডার টেক্সট পাঠাও।")

    elif data == "set_footer":
        db.set_pending(chat_id, state="awaiting_footer")
        send_message(chat_id, "নতুন ফুটার টেক্সট পাঠাও।")

    elif data == "view_hf":
        show_header_footer(chat_id)

    elif data == "toggle_order":
        current = get_order_mode()
        new_mode = "media_first" if current == "link_first" else "link_first"
        db.set_setting("order_mode", new_mode)
        db.clear_pending(chat_id)  # avoid confusion with a half-finished post in the old mode
        send_message(chat_id, f"অর্ডার পরিবর্তন হয়েছে ✅\nএখন থেকে: {order_label(new_mode)}",
                     reply_markup=build_main_menu())

    elif data == "toggle_silent":
        new_silent = not is_silent_mode()
        db.set_setting("silent_mode", "on" if new_silent else "off")
        status_msg = (
            "সাইলেন্ট মোড চালু হয়েছে 🔕\nএখন থেকে চ্যানেলে পোস্ট করলে কোনো নোটিফিকেশন সাউন্ড যাবে না।"
            if new_silent
            else "সাইলেন্ট মোড বন্ধ করা হয়েছে 🔔\nএখন থেকে চ্যানেলে সাধারণভাবে নোটিফিকেশনসহ পোস্ট যাবে।"
        )
        send_message(chat_id, status_msg, reply_markup=build_main_menu())

    elif data == "help":
        send_message(chat_id, help_text(), reply_markup=build_main_menu())

    elif data == "confirm_video":
        pending = db.get_pending(chat_id)
        if pending and pending.get("file_id") and pending.get("link"):
            post_to_channels(chat_id, pending["file_id"], pending["link"], "video")
            db.clear_pending(chat_id)
        else:
            send_message(chat_id, "কিছু পাওয়া যায়নি, আবার প্রথম থেকে পাঠাও।")

    elif data.startswith("post_cat:"):
        target = data.split(":", 1)[1]
        pending = db.get_pending(chat_id)
        if not (pending and pending.get("file_id") and pending.get("link") and pending.get("media_type")):
            send_message(chat_id, "কিছু পাওয়া যায়নি, আবার প্রথম থেকে পাঠাও।")
            return

        if target == "all":
            category = None
        elif target == "0":
            category = db.DEFAULT_CATEGORY
        else:
            cat = db.get_category_by_id(int(target))
            if not cat:
                send_message(chat_id, "ক্যাটাগরি পাওয়া যায়নি।")
                return
            category = cat["name"]

        post_to_channels(chat_id, pending["file_id"], pending["link"], pending["media_type"], category=category)
        db.clear_pending(chat_id)

    elif data == "cancel_video":
        db.clear_pending(chat_id)
        send_message(chat_id, "বাতিল করা হয়েছে।")


def handle_link_first_text(chat_id, text: str) -> None:
    db.set_pending(chat_id, link=text.strip(), file_id=None, media_type=None, state=None)
    send_message(chat_id, "লিংক সেভ হয়েছে। এখন ছবি, GIF অথবা ভিডিও পাঠাও।")


def handle_media_first_text(chat_id, text: str, pending: dict) -> None:
    file_id = pending.get("file_id") if pending else None
    media_type = pending.get("media_type") if pending else None
    if not file_id:
        send_message(chat_id, "আগে ছবি, GIF অথবা ভিডিও পাঠাও, তারপর লিংক দাও।", reply_markup=build_main_menu())
        return
    link = text.strip()
    db.set_pending(chat_id, link=link)
    finalize_post(chat_id, link, file_id, media_type)


def handle_media(chat_id, file_id: str, media_type: str, pending: dict, mode: str) -> None:
    if mode == "link_first":
        link = pending.get("link") if pending else None
        if not link:
            send_message(chat_id, "আগে একটি লিংক পাঠাও, তারপর ছবি/GIF/ভিডিও দাও।", reply_markup=build_main_menu())
            return
        db.set_pending(chat_id, file_id=file_id, media_type=media_type)
        finalize_post(chat_id, link, file_id, media_type)
    else:  # media_first
        db.set_pending(chat_id, file_id=file_id, media_type=media_type, link=None, state=None)
        send_message(chat_id, "মিডিয়া সেভ হয়েছে। এখন লিংক পাঠাও।")


def handle_update(update: dict) -> None:
    if "callback_query" in update:
        handle_callback(update["callback_query"])
        return

    message = update.get("message")
    if not message:
        return

    chat_id = message["chat"]["id"]

    if chat_id != ADMIN_ID:
        send_message(chat_id, "এই বটটি ব্যক্তিগত ব্যবহারের জন্য।")
        return

    text = message.get("text", "")

    if text.startswith("/start"):
        send_message(chat_id, help_text(), reply_markup=build_main_menu())
        return

    pending = db.get_pending(chat_id)
    state = pending.get("state") if pending else None

    # ---------- menu-driven text replies ----------
    if state == "awaiting_category_add" and text:
        cat_name = text.strip()
        db.add_category(cat_name)
        db.set_pending(chat_id, state=None)
        send_message(chat_id, f"ক্যাটাগরি যোগ হয়েছে: 📁 {cat_name} ✅")
        show_categories_menu(chat_id)
        return

    if state == "awaiting_channel_add" and text:
        cat_name = (pending.get("selected_category") if pending else None) or db.DEFAULT_CATEGORY
        db.add_channel(text.strip(), category=cat_name)
        db.set_pending(chat_id, state=None, selected_category=None)
        send_message(
            chat_id,
            f"চ্যানেল যোগ হয়েছে ✅\nID: {text.strip()}\nক্যাটাগরি: 📁 {cat_name}",
            reply_markup=build_main_menu(),
        )
        return

    if state == "awaiting_channel_remove" and text:
        db.remove_channel(text.strip())
        db.set_pending(chat_id, state=None)
        send_message(chat_id, f"চ্যানেল বাদ দেওয়া হয়েছে: {text.strip()}", reply_markup=build_main_menu())
        return

    if state == "awaiting_header" and text:
        db.set_setting("header", text.strip())
        db.set_pending(chat_id, state=None)
        send_message(chat_id, "হেডার সেট হয়েছে ✅", reply_markup=build_main_menu())
        return

    if state == "awaiting_footer" and text:
        db.set_setting("footer", text.strip())
        db.set_pending(chat_id, state=None)
        send_message(chat_id, "ফুটার সেট হয়েছে ✅", reply_markup=build_main_menu())
        return

    mode = get_order_mode()

    # ---------- link / media, in whichever order the current mode expects ----------
    if text:
        if mode == "link_first":
            handle_link_first_text(chat_id, text)
        else:
            handle_media_first_text(chat_id, text, pending or {})
        return

    photo = message.get("photo")
    animation = message.get("animation")
    video = message.get("video")

    if photo:
        handle_media(chat_id, photo[-1]["file_id"], "photo", pending or {}, mode)
        return

    if animation:
        handle_media(chat_id, animation["file_id"], "animation", pending or {}, mode)
        return

    if video:
        handle_media(chat_id, video["file_id"], "video", pending or {}, mode)
        return
