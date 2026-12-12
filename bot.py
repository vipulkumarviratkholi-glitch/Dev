import os
import sqlite3
import asyncio
import threading
import logging

from datetime import datetime, timedelta

from dotenv import load_dotenv
from flask import Flask, jsonify
from werkzeug.serving import make_server

from telegram import (
    Update,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
)

from telegram.ext import (
    Application,
    CommandHandler,
    CallbackQueryHandler,
    MessageHandler,
    ChatMemberHandler,
    ChatJoinRequestHandler,
    ContextTypes,
    filters,
)

from telegram.error import (
    TelegramError,
    RetryAfter,
    Forbidden,
)

# ---------------- CONFIG ----------------

load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN")
OWNER_ID = os.getenv("OWNER_ID")
PORT = int(os.getenv("PORT", "10000"))
DB_NAME = os.getenv("DB_PATH", "users.db")

if not BOT_TOKEN:
    raise ValueError("BOT_TOKEN missing")

if not OWNER_ID or not OWNER_ID.isdigit():
    raise ValueError("OWNER_ID must be numeric")

OWNER_ID = int(OWNER_ID)

logging.basicConfig(
    format="%(asctime)s - %(levelname)s - %(message)s",
    level=logging.INFO
)

logger = logging.getLogger(__name__)

# ---------------- HTTP SERVER ----------------

web = Flask(__name__)


@web.get("/")
def home():
    return "Premium Telegram Bot Running!", 200


@web.get("/health")
def health():
    return jsonify({
        "status": "online",
        "bot": "running"
    }), 200


def start_http_server():
    server = make_server("0.0.0.0", PORT, web)
    server.serve_forever()


# ---------------- DATABASE ----------------

def db():
    conn = sqlite3.connect(DB_NAME, timeout=30)
    conn.execute("PRAGMA busy_timeout=30000")
    return conn


def init_db():

    folder = os.path.dirname(DB_NAME)

    if folder:
        os.makedirs(folder, exist_ok=True)

    with db() as conn:

        conn.execute("""
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                joined_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS channels (
                chat_id INTEGER PRIMARY KEY,
                title TEXT
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS broadcasts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                total INTEGER,
                success INTEGER,
                failed INTEGER,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
        """)

        defaults = {
            "join_enabled": "1",
            "leave_enabled": "1",
            "request_enabled": "1",
            "join_text": "Welcome! ❤️ Welcome to our channel.",
            "leave_text": "We noticed you left our channel. Take care! ❤️",
            "request_text": "Your channel join request has been received! ❤️",
            "join_video": "",
            "join_voice": "",
            "leave_video": "",
            "leave_voice": "",
            "request_video": "",
            "request_voice": "",
        }

        for key, value in defaults.items():

            conn.execute(
                "INSERT OR IGNORE INTO settings VALUES (?, ?)",
                (key, value)
            )


def save_user(user_id):

    with db() as conn:

        conn.execute(
            "INSERT OR IGNORE INTO users(user_id) VALUES(?)",
            (user_id,)
        )


def get_users():

    with db() as conn:

        rows = conn.execute(
            "SELECT user_id FROM users"
        ).fetchall()

    return [row[0] for row in rows]


def get_setting(key):

    with db() as conn:

        row = conn.execute(
            "SELECT value FROM settings WHERE key=?",
            (key,)
        ).fetchone()

    return row[0] if row else ""


def set_setting(key, value):

    with db() as conn:

        conn.execute(
            """
            INSERT INTO settings(key,value)
            VALUES(?,?)
            ON CONFLICT(key)
            DO UPDATE SET value=excluded.value
            """,
            (key, str(value))
        )


def get_stats():

    with db() as conn:

        total = conn.execute(
            "SELECT COUNT(*) FROM users"
        ).fetchone()[0]

        today = conn.execute(
            """
            SELECT COUNT(*) FROM users
            WHERE date(joined_at)=date('now')
            """
        ).fetchone()[0]

        campaigns = conn.execute(
            "SELECT COUNT(*) FROM broadcasts"
        ).fetchone()[0]

    return total, today, campaigns


# ---------------- HELPERS ----------------

def is_owner(user):

    return bool(user and user.id == OWNER_ID)


def main_keyboard():

    return InlineKeyboardMarkup([

        [
            InlineKeyboardButton(
                "📢 BROADCAST",
                callback_data="broadcast"
            ),
            InlineKeyboardButton(
                "📊 STATISTICS",
                callback_data="stats"
            )
        ],

        [
            InlineKeyboardButton(
                "🎬 JOIN SETTINGS",
                callback_data="join"
            ),
            InlineKeyboardButton(
                "👋 LEAVE SETTINGS",
                callback_data="leave"
            )
        ],

        [
            InlineKeyboardButton(
                "📩 REQUEST SETTINGS",
                callback_data="request"
            )
        ],

        [
            InlineKeyboardButton(
                "📺 CHANNELS",
                callback_data="channels"
            ),
            InlineKeyboardButton(
                "⚙️ SETTINGS",
                callback_data="settings"
            )
        ],

        [
            InlineKeyboardButton(
                "🔄 REFRESH",
                callback_data="dashboard"
            )
        ]

    ])


async def dashboard(update, context):

    total, today, campaigns = get_stats()

    text = (
        "👑 PREMIUM ADMIN DASHBOARD\n\n"
        "━━━━━━━━━━━━━━━━━━\n"
        "🤖 BOT STATUS: 🟢 ONLINE\n\n"
        f"👥 TOTAL USERS: {total}\n"
        f"📅 TODAY USERS: {today}\n"
        f"📢 CAMPAIGNS: {campaigns}\n\n"
        f"🎬 JOIN: {'ON' if get_setting('join_enabled') == '1' else 'OFF'}\n"
        f"👋 LEAVE: {'ON' if get_setting('leave_enabled') == '1' else 'OFF'}\n"
        f"📩 REQUEST: {'ON' if get_setting('request_enabled') == '1' else 'OFF'}\n\n"
        "━━━━━━━━━━━━━━━━━━\n"
        "Select your option below."
    )

    if update.callback_query:

        await update.callback_query.edit_message_text(
            text,
            reply_markup=main_keyboard()
        )

    else:

        await update.effective_message.reply_text(
            text,
            reply_markup=main_keyboard()
        )


# ---------------- START ----------------

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):

    user = update.effective_user
    chat = update.effective_chat

    if not user or not chat or chat.type != "private":
        return

    save_user(user.id)

    if is_owner(user):

        await dashboard(update, context)

    else:

        await update.effective_message.reply_text(
            "❤️ Welcome!\n\n"
            "You are connected to our bot."
        )


# ---------------- ADMIN CALLBACKS ----------------

async def admin_callback(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    query = update.callback_query

    await query.answer()

    if not is_owner(query.from_user):

        await query.answer(
            "Access Denied!",
            show_alert=True
        )
        return

    data = query.data

    if data == "dashboard":

        await dashboard(update, context)
        return

    if data == "broadcast":

        context.user_data["state"] = "broadcast"

        await query.message.reply_text(
            "📢 Send your broadcast message.\n\n"
            "Text, Photo, Video, Voice or Document supported.\n\n"
            "Use /cancel to cancel."
        )
        return

    if data == "stats":

        total, today, campaigns = get_stats()

        await query.message.reply_text(
            "📊 BOT STATISTICS\n\n"
            f"👥 Total Users: {total}\n"
            f"📅 Today Users: {today}\n"
            f"📢 Campaigns: {campaigns}"
        )
        return

    if data in ("join", "leave", "request"):

        context.user_data["setting_type"] = data

        prefix = {
            "join": "join",
            "leave": "leave",
            "request": "request"
        }[data]

        keyboard = [

            [
                InlineKeyboardButton(
                    "🎬 SET VIDEO",
                    callback_data=f"set_{prefix}_video"
                )
            ],

            [
                InlineKeyboardButton(
                    "🎙️ SET VOICE",
                    callback_data=f"set_{prefix}_voice"
                )
            ],

            [
                InlineKeyboardButton(
                    "💬 SET MESSAGE",
                    callback_data=f"set_{prefix}_text"
                )
            ],

            [
                InlineKeyboardButton(
                    "🔙 BACK",
                    callback_data="dashboard"
                )
            ]

        ]

        await query.message.reply_text(
            f"⚙️ {data.upper()} SETTINGS\n\n"
            "Select what you want to update.",
            reply_markup=InlineKeyboardMarkup(keyboard)
        )
        return

    if data.startswith("set_"):

        parts = data.split("_")

        section = parts[1]
        media_type = parts[2]

        context.user_data["state"] = (
            f"set_{section}_{media_type}"
        )

        await query.message.reply_text(
            f"📩 Send your {media_type} now.\n\n"
            "Use /cancel to cancel."
        )
        return

    if data == "channels":

        with db() as conn:

            rows = conn.execute(
                "SELECT chat_id,title FROM channels"
            ).fetchall()

        text = "📺 CONNECTED CHANNELS\n\n"

        if rows:

            for chat_id, title in rows:

                text += f"• {title} ({chat_id})\n"

        else:

            text += "No channels added."

        text += "\nAdd channel using:\n/addchannel @channel"

        await query.message.reply_text(text)
        return

    if data == "settings":

        keyboard = [

            [
                InlineKeyboardButton(
                    "JOIN ON/OFF",
                    callback_data="toggle_join"
                )
            ],

            [
                InlineKeyboardButton(
                    "LEAVE ON/OFF",
                    callback_data="toggle_leave"
                )
            ],

            [
                InlineKeyboardButton(
                    "REQUEST ON/OFF",
                    callback_data="toggle_request"
                )
            ],

            [
                InlineKeyboardButton(
                    "🔙 BACK",
                    callback_data="dashboard"
                )
            ]

        ]

        await query.message.reply_text(
            "⚙️ AUTOMATION SETTINGS",
            reply_markup=InlineKeyboardMarkup(keyboard)
        )
        return

    if data.startswith("toggle_"):

        key = data.replace("toggle_", "") + "_enabled"

        current = get_setting(key)

        set_setting(
            key,
            "0" if current == "1" else "1"
        )

        await query.message.reply_text(
            f"✅ {key} updated."
        )

        return


# ---------------- CANCEL ----------------

async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):

    if not is_owner(update.effective_user):
        return

    context.user_data.clear()

    await update.effective_message.reply_text(
        "❌ Operation cancelled."
    )


# ---------------- CHANNEL MANAGEMENT ----------------

async def add_channel(update, context):

    if not is_owner(update.effective_user):
        return

    if not context.args:

        await update.effective_message.reply_text(
            "Usage: /addchannel @channel"
        )
        return

    try:

        chat = await context.bot.get_chat(context.args[0])

        with db() as conn:

            conn.execute(
                "INSERT OR REPLACE INTO channels VALUES (?,?)",
                (chat.id, chat.title or str(chat.id))
            )

        await update.effective_message.reply_text(
            f"✅ Channel Added!\n{chat.title}\n{chat.id}"
        )

    except TelegramError as error:

        await update.effective_message.reply_text(
            f"❌ Error: {error}"
        )


async def remove_channel(update, context):

    if not is_owner(update.effective_user):
        return

    if not context.args:

        await update.effective_message.reply_text(
            "Usage: /removechannel CHANNEL_ID"
        )
        return

    try:

        with db() as conn:

            conn.execute(
                "DELETE FROM channels WHERE chat_id=?",
                (int(context.args[0]),)
            )

        await update.effective_message.reply_text(
            "✅ Channel removed."
        )

    except ValueError:

        await update.effective_message.reply_text(
            "Invalid channel ID."
        )


def is_connected_channel(chat_id):

    with db() as conn:

        row = conn.execute(
            "SELECT 1 FROM channels WHERE chat_id=?",
            (chat_id,)
        ).fetchone()

    return row is not None


# ---------------- MEDIA SENDING ----------------

async def send_automation(bot, user_id, prefix):

    if prefix == "join":

        keys = ["join_text", "join_video", "join_voice"]

    elif prefix == "leave":

        keys = ["leave_text", "leave_video", "leave_voice"]

    else:

        keys = ["request_text", "request_video", "request_voice"]

    text = get_setting(keys[0])
    video = get_setting(keys[1])
    voice = get_setting(keys[2])

    try:

        if text:

            await bot.send_message(
                chat_id=user_id,
                text=text
            )

        if video:

            await bot.send_video(
                chat_id=user_id,
                video=video
            )

        if voice:

            await bot.send_voice(
                chat_id=user_id,
                voice=voice
            )

    except Forbidden:

        logger.info(
            "Cannot DM user %s. User may not have started bot.",
            user_id
        )

    except TelegramError as error:

        logger.warning(
            "Automation failed for %s: %s",
            user_id,
            error
        )


# ---------------- JOIN REQUEST ----------------

async def join_request(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    request = update.chat_join_request

    if not request:
        return

    if not is_connected_channel(request.chat.id):
        return

    if get_setting("request_enabled") != "1":
        return

    await send_automation(
        context.bot,
        request.from_user.id,
        "request"
    )


# ---------------- JOIN / LEAVE DETECTION ----------------

async def member_update(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    member = update.chat_member

    if not member:
        return

    chat_id = member.chat.id

    if not is_connected_channel(chat_id):
        return

    old = member.old_chat_member
    new = member.new_chat_member

    old_status = old.status
    new_status = new.status

    active_statuses = {
        "member",
        "administrator",
        "creator"
    }

    was_member = (
        old_status in active_statuses
        or (
            old_status == "restricted"
            and getattr(old, "is_member", False)
        )
    )

    is_member = (
        new_status in active_statuses
        or (
            new_status == "restricted"
            and getattr(new, "is_member", False)
        )
    )

    user_id = member.new_chat_member.user.id

    if not was_member and is_member:

        if get_setting("join_enabled") == "1":

            await send_automation(
                context.bot,
                user_id,
                "join"
            )

    elif was_member and not is_member:

        if get_setting("leave_enabled") == "1":

            await send_automation(
                context.bot,
                user_id,
                "leave"
            )


# ---------------- BROADCAST ----------------

async def broadcast_message(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    user = update.effective_user
    message = update.effective_message
    chat = update.effective_chat

    if not is_owner(user):
        return

    if not message or not chat or chat.type != "private":
        return

    state = context.user_data.get("state")

    if not state:
        return

    if state.startswith("set_"):

        parts = state.split("_")

        section = parts[1]
        media_type = parts[2]

        key = f"{section}_{media_type}"

        if media_type == "text":

            if not message.text:

                await message.reply_text(
                    "Please send a text message."
                )
                return

            set_setting(key, message.text)

        elif media_type == "video" and message.video:

            set_setting(key, message.video.file_id)

        elif media_type == "voice" and message.voice:

            set_setting(key, message.voice.file_id)

        else:

            await message.reply_text(
                f"Please send a valid {media_type}."
            )
            return

        context.user_data.pop("state", None)

        await message.reply_text(
            f"✅ {section.upper()} {media_type.upper()} saved!"
        )

        return

    if state != "broadcast":
        return

    context.user_data.pop("state", None)

    users = get_users()

    if not users:

        await message.reply_text(
            "No registered users."
        )
        return

    keyboard = InlineKeyboardMarkup([

        [
            InlineKeyboardButton(
                "✅ CONFIRM",
                callback_data="confirm_broadcast"
            )
        ],

        [
            InlineKeyboardButton(
                "❌ CANCEL",
                callback_data="cancel_broadcast"
            )
        ]

    ])

    context.user_data["broadcast_message_id"] = message.message_id
    context.user_data["broadcast_chat_id"] = chat.id

    await message.reply_text(
        f"📢 BROADCAST PREVIEW\n\n"
        f"👥 Total Users: {len(users)}\n\n"
        "Confirm broadcast?",
        reply_markup=keyboard
    )


async def broadcast_confirmation(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    query = update.callback_query

    await query.answer()

    if not is_owner(query.from_user):
        return

    if query.data == "cancel_broadcast":

        context.user_data.pop("broadcast_message_id", None)
        context.user_data.pop("broadcast_chat_id", None)

        await query.edit_message_text(
            "❌ Broadcast cancelled."
        )
        return

    message_id = context.user_data.get(
        "broadcast_message_id"
    )

    chat_id = context.user_data.get(
        "broadcast_chat_id"
    )

    if not message_id or not chat_id:

        await query.edit_message_text(
            "❌ Broadcast data not found."
        )
        return

    users = get_users()

    status = await query.edit_message_text(
        f"⏳ BROADCAST STARTED\n\n"
        f"Total Users: {len(users)}"
    )

    success = 0
    failed = 0

    for user_id in users:

        try:

            while True:

                try:

                    await context.bot.copy_message(
                        chat_id=user_id,
                        from_chat_id=chat_id,
                        message_id=message_id
                    )

                    success += 1
                    break

                except RetryAfter as error:

                    delay = error.retry_after

                    if isinstance(delay, timedelta):
                        delay = delay.total_seconds()

                    await asyncio.sleep(
                        float(delay) + 1
                    )

        except Forbidden:

            failed += 1

        except TelegramError as error:

            failed += 1

            logger.warning(
                "Broadcast failed for %s: %s",
                user_id,
                error
            )

    with db() as conn:

        conn.execute(
            """
            INSERT INTO broadcasts(total,success,failed)
            VALUES(?,?,?)
            """,
            (len(users), success, failed)
        )

    context.user_data.pop("broadcast_message_id", None)
    context.user_data.pop("broadcast_chat_id", None)

    await status.edit_text(
        "✅ BROADCAST COMPLETED\n\n"
        f"📨 Successful: {success}\n"
        f"❌ Failed: {failed}\n"
        f"👥 Total: {len(users)}"
    )


# ---------------- MY ID ----------------

async def myid(update, context):

    await update.effective_message.reply_text(
        f"Your Telegram ID: {update.effective_user.id}"
    )


# ---------------- ERROR HANDLER ----------------

async def error_handler(update, context):

    logger.error(
        "Telegram error: %s",
        context.error,
        exc_info=context.error
    )


# ---------------- MAIN ----------------

def main():

    init_db()

    threading.Thread(
        target=start_http_server,
        daemon=True
    ).start()

    app = (
        Application.builder()
        .token(BOT_TOKEN)
        .concurrent_updates(False)
        .build()
    )

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("cancel", cancel))
    app.add_handler(CommandHandler("myid", myid))

    app.add_handler(CommandHandler("addchannel", add_channel))
    app.add_handler(CommandHandler("removechannel", remove_channel))

    app.add_handler(
        CallbackQueryHandler(
            broadcast_confirmation,
            pattern="^(confirm_broadcast|cancel_broadcast)$"
        )
    )

    app.add_handler(
        CallbackQueryHandler(admin_callback)
    )

    app.add_handler(
        ChatJoinRequestHandler(join_request)
    )

    app.add_handler(
        ChatMemberHandler(
            member_update,
            ChatMemberHandler.CHAT_MEMBER
        )
    )

    app.add_handler(
        MessageHandler(
            filters.ChatType.PRIVATE
            & filters.ALL
            & ~filters.COMMAND,
            broadcast_message
        )
    )

    app.add_error_handler(error_handler)

    print("PREMIUM BOT STARTED")
    print("HTTP SERVER RUNNING")

    app.run_polling(
        allowed_updates=Update.ALL_TYPES,
        drop_pending_updates=False
    )


if __name__ == "__main__":
    main()