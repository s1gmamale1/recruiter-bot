import logging
import os
import re
import json
from datetime import datetime
import pytz
from telegram import Update
from telegram.ext import (
    Application, MessageHandler, CommandHandler,
    ContextTypes, filters, ConversationHandler
)
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from sheets import append_report_row, get_submitted_today
from dotenv import load_dotenv

load_dotenv()

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

TASHKENT = pytz.timezone("Asia/Tashkent")
BOT_TOKEN = os.getenv("BOT_TOKEN")
GROUP_CHAT_ID = int(os.getenv("GROUP_CHAT_ID", "0"))

# Conversation state for registration
WAITING_FOR_NAME = 1

# In-memory recruiter registry {telegram_id: full_name}
# Persisted to recruiters.json
REGISTRY_FILE = "recruiters.json"

def load_registry() -> dict:
    if os.path.exists(REGISTRY_FILE):
        with open(REGISTRY_FILE) as f:
            return json.load(f)
    return {}

def save_registry(registry: dict):
    with open(REGISTRY_FILE, "w") as f:
        json.dump(registry, f, indent=2)

registry = load_registry()

# ── Report parser ──────────────────────────────────────────────────────────────

MUST_FIELDS = [
    ("date",           r"#(\d{2}/\d{2}/\d{4})"),
    ("leads_am",       r"Leads Received AM\s*[-–]\s*(.+)"),
    ("leads_pm",       r"Leads Received PM\s*[-–]\s*(.+)"),
    ("total_leads",    r"Total Number of Leads\s*[-–]\s*(.+)"),
    ("total_incoming", r"Total Incoming Candidates\s*[-–]\s*(.+)"),
    ("submissions",    r"Number of submissions:\s*(.+)"),
]

OPTIONAL_FIELDS = [
    ("dqp",  r"(?:✔️|✔)?\s*DQP[^:]*:\s*(.*)"),
    ("dq",   r"(?:🚫)?\s*DQ from DQP\s*:\s*(.*)"),
    ("hire", r"(?:👑)?\s*Hire\s*:\s*(.*)"),
]

DRIVER_BLOCK_RE = re.compile(
    r"Number of submissions:.*?\n(.*?)(?=(?:✔️|✔|🚫|👑|DQP|DQ from|Hire)|$)",
    re.DOTALL | re.IGNORECASE
)

def parse_report(text: str) -> tuple:
    data, missing = {}, []
    for key, pattern in MUST_FIELDS:
        m = re.search(pattern, text, re.IGNORECASE)
        if m:
            data[key] = m.group(1).strip()
        else:
            missing.append(key.replace("_", " ").title())
    if missing:
        return None, missing
    driver_match = DRIVER_BLOCK_RE.search(text)
    data["driver_names"] = driver_match.group(1).strip() if driver_match else ""
    for key, pattern in OPTIONAL_FIELDS:
        m = re.search(pattern, text, re.IGNORECASE)
        data[key] = m.group(1).strip() if m and m.group(1).strip() else ""
    return data, []

# ── Registration handlers ──────────────────────────────────────────────────────

async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = str(update.effective_user.id)
    if user_id in registry:
        await update.message.reply_text(
            f"✅ You are already registered as: {registry[user_id]}\n"
            f"You can submit your daily report anytime!"
        )
        return ConversationHandler.END
    await update.message.reply_text(
        "👋 Welcome! To register, please reply with your full name.\n"
        "(Example: John Smith)"
    )
    return WAITING_FOR_NAME

async def receive_name(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = str(update.effective_user.id)
    name = update.message.text.strip()
    if len(name) < 2 or len(name) > 60:
        await update.message.reply_text("Please enter a valid full name (2-60 characters).")
        return WAITING_FOR_NAME
    registry[user_id] = name
    save_registry(registry)
    await update.message.reply_text(
        f"✅ Registered! Welcome, {name}!\n\n"
        f"You can now submit your daily report. Use /template to get the format."
    )
    return ConversationHandler.END

async def cmd_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("Registration cancelled.")
    return ConversationHandler.END

# ── Report handler ─────────────────────────────────────────────────────────────

async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.message
    if not msg or not msg.text:
        return
    text = msg.text.strip()
    if not re.match(r"#\d{2}/\d{2}/\d{4}", text):
        return

    user_id = str(msg.from_user.id)

    # Must be registered
    if user_id not in registry:
        await msg.reply_text(
            "⚠️ You are not registered yet!\n"
            "Please send /start first to register your name."
        )
        return

    recruiter_name = registry[user_id]
    data, missing = parse_report(text)

    if missing:
        fields_list = "\n".join(f"  • {f}" for f in missing)
        await msg.reply_text(
            f"❌ {recruiter_name}, your report is missing required fields:\n\n"
            f"{fields_list}\n\n"
            f"Please fix and resubmit. Use /template to see the full format."
        )
        return

    try:
        append_report_row(recruiter_name, int(user_id), data)
    except Exception as e:
        logger.error(f"Sheets error: {e}")
        await msg.reply_text("⚠️ Report received but failed to save to Google Sheets. Please contact admin.")
        return

    optional_lines = []
    if data.get("dqp"):   optional_lines.append(f"  ✔️ DQP: {data['dqp']}")
    if data.get("dq"):    optional_lines.append(f"  🚫 DQ: {data['dq']}")
    if data.get("hire"):  optional_lines.append(f"  👑 Hire: {data['hire']}")
    extras = ("\n" + "\n".join(optional_lines)) if optional_lines else ""

    await msg.reply_text(
        f"✅ Report saved! Great work, {recruiter_name}.\n\n"
        f"📊 {data['date']} summary:\n"
        f"  Leads AM: {data['leads_am']}\n"
        f"  Leads PM: {data['leads_pm']}\n"
        f"  Total Leads: {data['total_leads']}\n"
        f"  Candidates: {data['total_incoming']}\n"
        f"  Submissions: {data['submissions']}"
        f"{extras}"
    )

# ── Commands ───────────────────────────────────────────────────────────────────

async def cmd_template(update: Update, context: ContextTypes.DEFAULT_TYPE):
    today = datetime.now(TASHKENT).strftime("%m/%d/%Y")
    template = (
        f"📋 Daily Report Template:\n\n"
        f"#{today}\n"
        f"Leads Received AM - \n"
        f"Leads Received PM - \n"
        f"Total Number of Leads - \n"
        f"Total Incoming Candidates - \n"
        f"Number of submissions:\n"
        f"(Names of the drivers and the carrier submitted for)\n\n"
        f"✔️DQP (Name) :\n"
        f"🚫DQ from DQP : \n"
        f"👑 Hire :"
    )
    await update.message.reply_text(template)

async def cmd_status(update: Update, context: ContextTypes.DEFAULT_TYPE):
    submitted = get_submitted_today()
    total = len(registry)
    if submitted:
        names = "\n".join(f"  ✅ {n}" for n in submitted)
        not_yet = total - len(submitted)
        await update.message.reply_text(
            f"📊 Reports today ({len(submitted)}/{total}):\n{names}\n\n"
            f"{'⏳ ' + str(not_yet) + ' recruiter(s) still pending.' if not_yet > 0 else '🎉 Everyone submitted!'}"
        )
    else:
        await update.message.reply_text(f"No reports submitted yet today (0/{total}).")

async def cmd_recruiters(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not registry:
        await update.message.reply_text("No recruiters registered yet.")
        return
    names = "\n".join(f"  {i+1}. {name}" for i, name in enumerate(registry.values()))
    await update.message.reply_text(f"👥 Registered recruiters ({len(registry)}):\n{names}")

# ── Reminders ──────────────────────────────────────────────────────────────────

async def send_reminder(app, is_first: bool = False):
    submitted = get_submitted_today()
    submitted_ids = set()
    try:
        from sheets import _get_sheet
        sheet = _get_sheet()
        today_str = datetime.now(TASHKENT).strftime("%m/%d/%Y")
        rows = sheet.get_all_values()
        submitted_ids = {r[2] for r in rows[1:] if r and r[0] == today_str}
    except Exception:
        pass

    if is_first:
        await app.bot.send_message(
            chat_id=GROUP_CHAT_ID,
            text=(
                "⏰ Shift is over! Time to submit your daily report.\n\n"
                "Please send your report in this group now.\n"
                "Use /template to get the format.\n\n"
                "📌 The first 5 fields are REQUIRED."
            )
        )
    else:
        # Tag unregistered or non-submitted recruiters
        pending = [
            (uid, name) for uid, name in registry.items()
            if uid not in submitted_ids
        ]
        if not pending:
            return  # Everyone submitted, no reminder needed
        mentions = ", ".join(name for _, name in pending)
        await app.bot.send_message(
            chat_id=GROUP_CHAT_ID,
            text=f"🔔 Reminder — please submit your report:\n{mentions}\n\nUse /template for the format."
        )

# ── Main ───────────────────────────────────────────────────────────────────────

def main():
    app = Application.builder().token(BOT_TOKEN).build()

    # Registration conversation
    conv = ConversationHandler(
        entry_points=[CommandHandler("start", cmd_start)],
        states={ WAITING_FOR_NAME: [MessageHandler(filters.TEXT & ~filters.COMMAND, receive_name)] },
        fallbacks=[CommandHandler("cancel", cmd_cancel)],
    )
    app.add_handler(conv)
    app.add_handler(CommandHandler("template", cmd_template))
    app.add_handler(CommandHandler("status", cmd_status))
    app.add_handler(CommandHandler("recruiters", cmd_recruiters))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))

    scheduler = AsyncIOScheduler(timezone=TASHKENT)

    # First reminder at 15:00
    scheduler.add_job(
        lambda: app.create_task(send_reminder(app, is_first=True)),
        trigger="cron", hour=15, minute=0
    )
    # Every 30 min from 15:30 until 23:30
    for offset in range(1, 18):
        h = 15 + (offset * 30) // 60
        m = (offset * 30) % 60
        if h > 23: break
        scheduler.add_job(
            lambda: app.create_task(send_reminder(app, is_first=False)),
            trigger="cron", hour=h, minute=m
        )

    scheduler.start()
    logger.info("Bot started.")
    app.run_polling(drop_pending_updates=True)

if __name__ == "__main__":
    main()
