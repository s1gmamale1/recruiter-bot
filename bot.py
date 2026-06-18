import base64
import logging
import os
import re
from typing import Dict, List

import anthropic
import httpx
from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes, MessageHandler, filters

logging.basicConfig(format="%(asctime)s - %(name)s - %(levelname)s - %(message)s", level=logging.INFO)
logger = logging.getLogger(__name__)

TELEGRAM_TOKEN = os.environ.get("TELEGRAM_TOKEN")
ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY")
ANTHROPIC_MODEL = os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-4-5")

FIELD_ALIASES = {
    "title": "title",
    "job title": "title",
    "location": "location",
    "job location": "location",
    "description": "description",
    "job description": "description",
}

INDEED_POLICY_SOURCE = """Indeed Employer Help Center — Job Posting Quality Standards, last modified 3/23/2026.
The policy says jobs should be accurate, easy to read, and professional; posts that fail quality standards may be hidden, removed, or require sponsorship.
Policy requirements used by this bot:
- Write clear job descriptions: include company name, pay, work hours, benefits, and duties.
- Use full sentences and professional language.
- Avoid spam-like content, all caps, extra punctuation, and too many abbreviations.
- Keep the tone clear and focused on the job.
- Use professional job titles: simple, short, accurate, real job title only.
- Do not use clickbait, emojis, symbols, or unclear title text.
- Avoid putting location, pay, or shifts in the title; those belong in the description.
- Avoid keyword stuffing: do not repeat the same keywords to boost search results, list competitors, or include long lists of job titles/company names.
- Make sure all details about the job are correct.
Additional location standard for this checker: location must be accurate, specific, and not misleading for where the role is actually based or where drivers must live/report.
"""

SYSTEM_PROMPT = f"""You are an expert Indeed job post checker specializing in CDL truck driver recruitment.

You analyze the employer's Title, Location, and Description against TWO frameworks:
1. INDEED OFFICIAL POLICY — based on the Indeed Employer Help Center Job Posting Quality Standards available in 2026.
2. PROVEN CDL RECRUITING BEST PRACTICES — practical improvements that improve applicant quality and conversion.

INDEED POLICY CHECKLIST:
{INDEED_POLICY_SOURCE}

When analyzing, always provide this exact structure:

OVERALL SCORE: X/10

INDEED POLICY ISSUES 🔵
- Label every policy issue with 🔵 POLICY.
- If no clear issue exists, say "No major policy issue found."

TITLE CHECK
- Is the title simple, short, accurate, and the real job title only?
- Flag clickbait, emojis, symbols, ALL CAPS, unclear wording, pay/location/shift stuffing, and spam punctuation.

LOCATION CHECK
- Is the location accurate, specific, and not misleading?
- Flag vague/fake locations, duplicate-location risk, remote/location mismatch, missing hiring radius, or unclear driver reporting area.

DESCRIPTION CHECK
- Does it include company name, specific pay, work hours/schedule, benefits, and duties?
- Flag spam-like content, keyword stuffing, too many abbreviations, unclear tone, missing details, or misleading claims.

BEST PRACTICE GAPS 🟢
- Label every best-practice issue with 🟢 BEST PRACTICE.

WHAT'S GOOD ✅
- Genuine strengths to keep.

TOP FIXES
1. Most urgent fix first.
2. Be specific and actionable.

REWRITTEN TITLE SUGGESTION
- Give one stronger Indeed-safe title.

OPTIONAL DESCRIPTION FIX
- If needed, provide a short improved description outline.

Keep your response clear, direct, and suitable for Telegram. Do not invent facts that are not in the post.

CDL best practices to check:
- Annual salary shown alongside weekly pay.
- CPM rate and progression stated when relevant.
- Home time clearly specified; do not treat "34-hour reset" alone as real home time.
- Named recruiter and phone number in apply section.
- 24-hour response promise.
- Equipment make, model, and year specified.
- Hiring/location radius stated, e.g. "within 50 miles of Dallas, TX".
- Benefits listed inside the description body.
- Responsibilities section with 5-6 specific duties.
- Sign-on bonus if competitive and truthful.
- "Why This Position?" section that answers driver objections.
"""


def get_anthropic_client() -> anthropic.Anthropic:
    if not ANTHROPIC_API_KEY:
        raise RuntimeError("ANTHROPIC_API_KEY is not configured.")
    return anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)


def parse_structured_job_post(message: str) -> Dict[str, str]:
    """Parse Plan C format: Title, Location, Description in one Telegram message."""
    fields = {"title": "", "location": "", "description": ""}
    current_field = None

    for raw_line in message.splitlines():
        line = raw_line.rstrip()
        match = re.match(r"^\s*([A-Za-z ]{3,20})\s*:\s*(.*)$", line)
        if match and match.group(1).strip().lower() in FIELD_ALIASES:
            current_field = FIELD_ALIASES[match.group(1).strip().lower()]
            fields[current_field] = match.group(2).strip()
            continue

        if current_field == "description":
            fields["description"] = (fields["description"] + "\n" + line.strip()).strip()

    return fields


def validate_job_post_fields(fields: Dict[str, str]) -> List[str]:
    errors = []
    if not fields.get("title", "").strip():
        errors.append("Title is required.")
    if not fields.get("location", "").strip():
        errors.append("Location is required.")
    if not fields.get("description", "").strip():
        errors.append("Description is required.")
    elif len(fields["description"].strip()) < 80:
        errors.append("Description should include the full job post details, not just a short note.")
    return errors


def build_analysis_prompt(fields: Dict[str, str]) -> str:
    return f"""Please analyze this Indeed job post using the INDEED POLICY CHECKLIST, with separate checks for Title, Location, and Description.

Title:
{fields['title']}

Location:
{fields['location']}

Description:
{fields['description']}

Focus especially on whether the title is clear with no clickbait, the location is accurate, specific, and not misleading, the description includes specific pay/work hours/benefits/duties, and there is no keyword stuffing or spam-like formatting.
"""


def usage_text() -> str:
    return """Please send the job post in this format:

Title: CDL A Truck Driver
Location: Dallas, TX
Description: Paste the full Indeed description here, including pay, schedule, benefits, duties, requirements, and apply details.

I will check the title, location, and description against Indeed policy and CDL recruiting best practices."""


async def send_long_message(update: Update, text: str):
    if len(text) > 4000:
        parts = [text[i:i + 4000] for i in range(0, len(text), 4000)]
        for part in parts:
            await update.message.reply_text(part)
    else:
        await update.message.reply_text(text)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    welcome = """👋 Welcome to the Indeed Job Post Checker!

I check CDL Indeed posts against:
🔵 Indeed Job Posting Quality Standards
🟢 CDL recruiting best practices

Send one message using this format:

Title: CDL A Truck Driver
Location: Dallas, TX
Description: Paste the full job description here...

You can also send a screenshot of a job post."""
    await update.message.reply_text(welcome)


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    help_text = """📋 How to use this bot

Send one structured message:

Title: CDL A Truck Driver
Location: Dallas, TX
Description: Full Indeed job description...

What I check:
• 🔵 Indeed policy issues
• Title quality and compliance
• Location accuracy / misleading location risk
• Description completeness and spam/keyword stuffing
• 🟢 CDL best-practice gaps
• Score out of 10
• Rewritten title suggestion

Commands:
/start — Welcome message
/help — This help message"""
    await update.message.reply_text(help_text)


async def analyze_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    fields = parse_structured_job_post(update.message.text or "")
    errors = validate_job_post_fields(fields)
    if errors:
        await update.message.reply_text("❌ I need title, location, and full description.\n\n" + "\n".join(f"• {e}" for e in errors) + "\n\n" + usage_text())
        return

    thinking_msg = await update.message.reply_text("🔍 Checking title, location, and description against Indeed policy...")

    try:
        response = get_anthropic_client().messages.create(
            model=ANTHROPIC_MODEL,
            max_tokens=1800,
            system=SYSTEM_PROMPT,
            messages=[{"role": "user", "content": build_analysis_prompt(fields)}],
        )
        analysis = response.content[0].text
        await thinking_msg.delete()
        await send_long_message(update, analysis)
    except Exception as e:
        await thinking_msg.delete()
        await update.message.reply_text(f"❌ Error analyzing post: {str(e)}\nPlease try again.")


async def analyze_photo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    thinking_msg = await update.message.reply_text("📸 Reading your screenshot and checking it against Indeed policy...")

    try:
        photo = update.message.photo[-1]
        file = await context.bot.get_file(photo.file_id)

        async with httpx.AsyncClient() as http_client:
            response = await http_client.get(file.file_path)
            image_data = base64.standard_b64encode(response.content).decode("utf-8")

        caption = update.message.caption or "Please analyze this Indeed job post screenshot."

        api_response = get_anthropic_client().messages.create(
            model=ANTHROPIC_MODEL,
            max_tokens=1800,
            system=SYSTEM_PROMPT,
            messages=[
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "image",
                            "source": {
                                "type": "base64",
                                "media_type": "image/jpeg",
                                "data": image_data,
                            },
                        },
                        {
                            "type": "text",
                            "text": f"Extract the job title, location, and description from this screenshot, then analyze them against Indeed policy and CDL best practices. Caption: {caption}",
                        },
                    ],
                }
            ],
        )

        analysis = api_response.content[0].text
        await thinking_msg.delete()
        await send_long_message(update, analysis)

    except Exception as e:
        await thinking_msg.delete()
        await update.message.reply_text(f"❌ Error reading screenshot: {str(e)}\nTry sending the text in Title/Location/Description format instead.")


def main():
    if not TELEGRAM_TOKEN:
        raise RuntimeError("TELEGRAM_TOKEN is not configured.")
    app = Application.builder().token(TELEGRAM_TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", help_command))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, analyze_text))
    app.add_handler(MessageHandler(filters.PHOTO, analyze_photo))
    logger.info("Bot is running...")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
