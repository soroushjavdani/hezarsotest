# bot.py
import logging
import sqlite3
from datetime import datetime, timedelta
from apscheduler.schedulers.background import BackgroundScheduler
from telegram import Poll, Update
from telegram.constants import ParseMode
from telegram.ext import (
    ApplicationBuilder,
    CommandHandler,
    MessageHandler,
    PollHandler,
    ContextTypes,
    filters,
)

# ========== CONFIG ==========
TOKEN = "8261002012:AAHyPp5izL56SjOBa1WGg4tpgUtbeE9OHIY"
GROUP_ID = -1002208393970
THREAD_PROPOSE = 1204
THREAD_TOP = 1206
DB_PATH = "botdata.sqlite"
VOTE_HOURS = 48
ADMINS = {487161038, 6017100813}
# ============================

logging.basicConfig(
    format="%(asctime)s - %(levelname)s - %(message)s", level=logging.INFO
)
logger = logging.getLogger(__name__)

# ---------- DATABASE ----------
def init_db():
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS proposals (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            chatmessageid INTEGER,
            user_id INTEGER,
            file_id TEXT,
            caption TEXT,
            status TEXT,
            poll_id TEXT,
            pollmessageid INTEGER,
            created_at TEXT,
            vote_deadline TEXT,
            upvotes INTEGER DEFAULT 0,
            downvotes INTEGER DEFAULT 0
        )
    """)
    conn.commit()
    conn.close()


def save_proposal(chatmessageid, user_id, file_id, caption, poll_id, pollmessageid, deadline):
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute("""
        INSERT INTO proposals
        (chatmessageid, user_id, file_id, caption, status, poll_id, pollmessageid, created_at, vote_deadline)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        chatmessageid,
        user_id,
        file_id,
        caption,
        "pending",
        poll_id,
        pollmessageid,
        datetime.utcnow().isoformat(),
        deadline.isoformat()
    ))
    conn.commit()
    conn.close()


def update_proposal_result(poll_id, up, down):
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    status = "approved" if up > down else "rejected"
    cur.execute("""
        UPDATE proposals SET upvotes=?, downvotes=?, status=? WHERE poll_id=?
    """, (up, down, status, poll_id))
    conn.commit()
    conn.close()
    return status


def get_proposal_by_poll(poll_id):
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute("""
        SELECT id, file_id, caption, pollmessageid FROM proposals WHERE poll_id=?
    """, (poll_id,))
    row = cur.fetchone()
    conn.close()
    return row


def get_pending_deadlines():
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute("SELECT poll_id, vote_deadline FROM proposals WHERE status='pending'")
    rows = cur.fetchall()
    conn.close()
    return rows


def list_pending():
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute("""
        SELECT id, chatmessageid, user_id, caption, vote_deadline 
        FROM proposals WHERE status='pending' ORDER BY created_at DESC LIMIT 50
    """)
    rows = cur.fetchall()
    conn.close()
    return rows


# ---------- HELPERS ----------
def is_admin(user_id: int):
    return user_id in ADMINS


# ---------- BOT HANDLERS ----------
async def start_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.effective_message.reply_text(
        "ربات آرشیو لری آماده است. آهنگ ها را در تاپیک پیشنهادی ارسال کنید."
    )


async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = (
        "دستورها:\n"
        "/start - شروع\n"
        "/help - همین راهنما\n"
        "ادمین‌ها:\n"
        "/setvotehours <hours>\n"
        "/list_pending\n"
        "/approve <proposal_id>\n"
        "/reject <proposal_id>\n"
    )
    await update.effective_message.reply_text(text)


async def handle_group_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.effective_message
    if msg.chat.id != GROUP_ID:
        return

    if getattr(msg, "message_thread_id", None) != THREAD_PROPOSE:
        return

    file_id = None
    caption = msg.caption or (msg.text or "")
    if msg.audio:
        file_id = msg.audio.file_id
    elif msg.voice:
        file_id = msg.voice.file_id
    elif msg.document:
        file_id = msg.document.file_id
    elif msg.video:
        file_id = msg.video.file_id
    else:
        await msg.reply_text("لطفاً فایل صوتی یا لینک آهنگ را در این تاپیک ارسال کنید.")
        return

    question = "آیا این آهنگ وارد بهترین آثار شود؟"
    options = ["✅ تأیید", "❌ رد"]
    poll_message = await context.bot.send_poll(
        chat_id=GROUP_ID,
        question=question,
        options=options,
        is_anonymous=False,
        allows_multiple_answers=False,
        message_thread_id=THREAD_PROPOSE,
    )

    poll_id = poll_message.poll.id
    deadline = datetime.utcnow() + timedelta(hours=VOTE_HOURS)
    save_proposal(msg.message_id, msg.from_user.id, file_id, caption, poll_id, poll_message.message_id, deadline)
    await msg.reply_text(f"نظرسنجی ایجاد شد؛ نتیجه پس از {VOTE_HOURS} ساعت بررسی می‌شود.")


async def poll_update(update: Update, context: ContextTypes.DEFAULT_TYPE):
    poll: Poll = update.poll
    if not poll:
        return
    up = poll.options[0].voter_count if len(poll.options) > 0 else 0
    down = poll.options[1].voter_count if len(poll.options) > 1 else 0

    status = update_proposal_result(poll.id, up, down)
    logger.info("Poll %s updated -> up=%s down=%s status=%s", poll.id, up, down, status)

    if status == "approved":
        row = get_proposal_by_poll(poll.id)
        if row:
            _, file_id, caption, _ = row
            text = f"🏆 آهنگ منتخب:\n{caption}\n\n(آراء ✅: {up} — ❌: {down})"
            try:
                await context.bot.send_audio(
                    chat_id=GROUP_ID,
                    audio=file_id,
                    caption=text,
                    message_thread_id=THREAD_TOP,
                    parse_mode=ParseMode.HTML,
                )
            except Exception as e:
                logger.exception("خطا در ارسال آهنگ به تاپیک برتر: %s", e)


# ---------- ADMIN COMMANDS ----------
async def set_vote_hours_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if not is_admin(user.id):
        await update.effective_message.reply_text("فقط ادمین‌ها می‌توانند این دستور را اجرا کنند.")
        return
    try:
        hours = int(context.args[0])
    except Exception:
        await update.effective_message.reply_text("مثال: /setvotehours 48")
        return
    global VOTE_HOURS
    VOTE_HOURS = hours
    await update.effective_message.reply_text(f"زمان رأی‌گیری روی {hours} ساعت تنظیم شد.")


async def list_pending_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if not is_admin(user.id):
        await update.effective_message.reply_text("فقط ادمین‌ها دسترسی دارند.")
        return
    rows = list_pending()
    if not rows:
        await update.effective_message.reply_text("در حال حاضر پیشنهادی در صف وجود ندارد.")
        return
    lines = []
    for r in rows:
        pid, chatmsgid, user_id, caption, deadline = r
        lines.append(f"ID {pid} — از کاربر {user_id} — message_id:{chatmsgid}\n{(caption[:80]+'...' if caption and len(caption)>80 else caption)}\nتا: {deadline}\n")
    text = "\n\n".join(lines)
    await update.effective_message.reply_text(text or "خالی", parse_mode=ParseMode.MARKDOWN)


async def approve_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if not is_admin(user.id):
        await update.effective_message.reply_text("فقط ادمین‌ها دسترسی دارند.")
        return
    try:
        pid = int(context.args[0])
    except Exception:
        await update.effective_message.reply_text("مثال: /approve 12  (ID پیشنهادی از /list_pending)")
        return
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute("SELECT file_id, caption FROM proposals WHERE id=?", (pid,))
    row = cur.fetchone()
    if not row:
        await update.effective_message.reply_text("پیشنهادی یافت نشد.")
        conn.close()
        return
    file_id, caption = row
    cur.execute("UPDATE proposals SET status='approved', upvotes=1, downvotes=0 WHERE id=?", (pid,))
    conn.commit()
    conn.close()
    await update.effective_message.reply_text("پیشنهادی تایید شد و به تاپیک آثار برتر ارسال می‌شود.")
    try:
        await context.bot.send_audio(
            chat_id=GROUP_ID,
            audio=file_id,
            caption=f"🏆 آهنگ منتخب (تایید دستی):\n{caption}",
            message_thread_id=THREAD_TOP,
        )
    except Exception as e:
        logger.exception("خطا در ارسال فایل تایید دستی: %s", e)


async def reject_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if not is_admin(user.id):
        await update.effective_message.reply_text("فقط ادمین‌ها دسترسی دارند.")
        return
    try:
        pid = int(context.args[0])
    except Exception:
        await update.effective_message.reply_text("مثال: /reject 12")
        return
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute("UPDATE proposals SET status='rejected' WHERE id=?", (pid,))
    conn.commit()
    conn.close()
    await update.effective_message.reply_text("پیشنهادی رد شد.")


# ---------- SCHEDULER ----------
def check_deadlines(app):
    rows = get_pending_deadlines()
    now = datetime.utcnow()
    for poll_id, vote_deadline in rows:
        try:
            deadline = datetime.fromisoformat(vote_deadline)
        except Exception:
            continue
        if now >= deadline:
            logger.info("Deadline passed for poll %s", poll_id)
            # می‌توانید اینجا تایید یا رد خودکار اضافه کنید


# ---------- MAIN ----------
async def main():
    init_db()
    app = ApplicationBuilder().token(TOKEN).build()

    # Command handlers
    app.add_handler(CommandHandler("start", start_cmd))
    app.add_handler(CommandHandler("help", help_cmd))
    app.add_handler(CommandHandler("setvotehours", set_vote_hours_cmd))
    app.add_handler(CommandHandler("list_pending", list_pending_cmd))
    app.add_handler(CommandHandler("approve", approve_cmd))
    app.add_handler(CommandHandler("reject", reject_cmd))

    # Message & Poll handlers
    app.add_handler(MessageHandler(filters.Chat(GROUP_ID) & filters.ALL, handle_group_message))
    app.add_handler(PollHandler(poll_update))

    # Scheduler
    sched = BackgroundScheduler()
    sched.add_job(lambda: check_deadlines(app), "interval", minutes=5)
    sched.start()

    logger.info("Bot is starting...")
    await app.run_polling()


if __name__ == "_main_":
    import asyncio
    asyncio.run(main())