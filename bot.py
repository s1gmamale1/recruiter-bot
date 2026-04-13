import os
import logging
import anthropic
import base64
import httpx
from telegram import Update
from telegram.ext import Application, CommandHandler, MessageHandler, filters, ContextTypes

logging.basicConfig(format='%(asctime)s - %(name)s - %(levelname)s - %(message)s', level=logging.INFO)
logger = logging.getLogger(__name__)

TELEGRAM_TOKEN = os.environ.get("TELEGRAM_TOKEN")
ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY")

client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)

SYSTEM_PROMPT = """You are an expert Indeed job post analyzer specializing in CDL truck driver recruitment. 

You analyze job posts against TWO frameworks:
1. INDEED OFFICIAL POLICY (from indeed.com/hire - January 2026) - rules Indeed enforces
2. PROVEN BEST PRACTICES - from real-world analysis of top-performing CDL posts

When analyzing a job post, always provide:

**OVERALL SCORE: X/10**

**INDEED POLICY ISSUES** (label each with 🔵 POLICY):
- Things that violate Indeed's official rules and can get posts removed/suppressed

**BEST PRACTICE GAPS** (label each with 🟢 BEST PRACTICE):
- Things that top-performing posts do that this post is missing

**WHAT'S GOOD** ✅:
- Genuine strengths to keep

**TOP FIXES** (numbered, most urgent first):
- Specific actionable changes

**REWRITTEN TITLE SUGGESTION**:
- A stronger title following best practices

Keep your response clear, direct, and actionable. Use plain text formatting suitable for Telegram.

Key Indeed policies to check:
- Title must be clear, no clickbait, no ALL CAPS, no special characters like $$$
- Pay must be shown as a specific range (not "competitive pay")
- No duplicate content across locations
- Location must be accurate
- No discriminatory language
- One role per post (multiple roles requires sponsorship)
- No keyword stuffing

Key best practices to check:
- Annual salary shown alongside weekly pay
- CPM rate and progression stated
- Home time clearly specified (NOT "34-hour reset" as home time)
- Named recruiter + phone number in apply section
- 24-hour response promise
- Equipment make, model, year specified
- Location radius stated (e.g. "within 50 miles of X")
- Benefits listed IN the description body
- Responsibilities section with 5-6 specific duties
- Sign-on bonus if competitive
- "Why This Position?" section addressing driver objections"""

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    welcome = """👋 Welcome to the Indeed Job Post Analyzer!

I analyze CDL job posts against:
🔵 Indeed's Official Policies
🟢 Proven Best Practices from real post data

**How to use me:**
Simply paste your job post text and I'll give you:
• Overall score (out of 10)
• Policy violations to fix
• Best practice gaps
• What's working well
• Rewritten title suggestion

You can also send a screenshot of a job post!

Send me a job post to get started. 🚀"""
    await update.message.reply_text(welcome, parse_mode='Markdown')

async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    help_text = """📋 **How to use this bot:**

1. **Paste job post text** — Copy the full job description and send it
2. **Send a screenshot** — Take a photo of the job post and send it

**What you'll get:**
• Score out of 10
• 🔵 Indeed policy issues (can get post removed)
• 🟢 Best practice gaps (hurts performance)
• ✅ What's already good
• Top fixes in priority order
• Suggested title rewrite

**Commands:**
/start — Welcome message
/help — This help message

Questions? Contact your admin."""
    await update.message.reply_text(help_text, parse_mode='Markdown')

async def analyze_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    job_post = update.message.text
    if len(job_post) < 50:
        await update.message.reply_text("That looks too short to be a job post. Please paste the full job description.")
        return
    
    thinking_msg = await update.message.reply_text("🔍 Analyzing your job post... please wait.")
    
    try:
        response = client.messages.create(
            model="claude-sonnet-4-6",
            max_tokens=1500,
            system=SYSTEM_PROMPT,
            messages=[
                {"role": "user", "content": f"Please analyze this job post:\n\n{job_post}"}
            ]
        )
        analysis = response.content[0].text
        await thinking_msg.delete()
        
        # Split if too long for Telegram (4096 char limit)
        if len(analysis) > 4000:
            parts = [analysis[i:i+4000] for i in range(0, len(analysis), 4000)]
            for part in parts:
                await update.message.reply_text(part)
        else:
            await update.message.reply_text(analysis)
            
    except Exception as e:
        await thinking_msg.delete()
        await update.message.reply_text(f"❌ Error analyzing post: {str(e)}\nPlease try again.")

async def analyze_photo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    thinking_msg = await update.message.reply_text("📸 Reading your screenshot... please wait.")
    
    try:
        photo = update.message.photo[-1]
        file = await context.bot.get_file(photo.file_id)
        
        async with httpx.AsyncClient() as http_client:
            response = await http_client.get(file.file_path)
            image_data = base64.standard_b64encode(response.content).decode("utf-8")
        
        caption = update.message.caption or "Please analyze this job post screenshot."
        
        api_response = client.messages.create(
            model="claude-sonnet-4-6",
            max_tokens=1500,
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
                            "text": f"Please analyze this job post screenshot: {caption}"
                        }
                    ],
                }
            ],
        )
        
        analysis = api_response.content[0].text
        await thinking_msg.delete()
        
        if len(analysis) > 4000:
            parts = [analysis[i:i+4000] for i in range(0, len(analysis), 4000)]
            for part in parts:
                await update.message.reply_text(part)
        else:
            await update.message.reply_text(analysis)
            
    except Exception as e:
        await thinking_msg.delete()
        await update.message.reply_text(f"❌ Error reading screenshot: {str(e)}\nTry sending the text instead.")

def main():
    app = Application.builder().token(TELEGRAM_TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", help_command))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, analyze_text))
    app.add_handler(MessageHandler(filters.PHOTO, analyze_photo))
    logger.info("Bot is running...")
    app.run_polling(allowed_updates=Update.ALL_TYPES)

if __name__ == "__main__":
    main()
