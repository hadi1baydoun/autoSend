import os
import sys
from pathlib import Path
import tweepy
from openai import OpenAI
from dotenv import load_dotenv
from apscheduler.schedulers.blocking import BlockingScheduler
from datetime import datetime, date
import json
import random
import time
import pytz
import logging

# Always load .env from the SAME folder as this script
ENV_PATH = Path(__file__).with_name(".env")
load_dotenv(dotenv_path=ENV_PATH, override=True)

# Configure logging
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").upper()
VERBOSE = os.getenv("VERBOSE", "0") == "1"
HACKER_THEME = os.getenv("HACKER_THEME", "1") in ("1", "true", "yes")

class HackerFormatter(logging.Formatter):
    def format(self, record):
        ts = datetime.now(TIMEZONE).strftime("%Y-%m-%d %H:%M:%S")
        level = record.levelname
        tag = {
            "DEBUG": "[TRACE]",
            "INFO":  "[SYNC ]",
            "WARNING":"[WARN ]",
            "ERROR": "[FAIL ]",
            "CRITICAL":"[PWN? ]",
        }.get(level, "[LOG  ]")
        msg = record.getMessage()
        if HACKER_THEME:
            return f"\033[32m{ts}\033[0m {tag} \033[36m{record.name}\033[0m :: {msg}"
        return f"{ts} {tag} {record.name} :: {msg}"

logger = logging.getLogger("ALGONNEY")
logger.setLevel(LOG_LEVEL)

handler = logging.StreamHandler(sys.stdout)
handler.setLevel(LOG_LEVEL)
handler.setFormatter(HackerFormatter())
logger.handlers = [handler]
logger.propagate = False

# Timezone: Asia/Beirut (UTC+2/UTC+3)
TIMEZONE = pytz.timezone("Asia/Beirut")

# =========================
# Env Validation
# =========================
REQUIRED_X_VARS = ["X_CONSUMER_KEY", "X_CONSUMER_SECRET", "X_ACCESS_TOKEN", "X_ACCESS_TOKEN_SECRET"]

logger.debug(f"ENV path: {ENV_PATH}")
logger.info(f"ZAI key loaded: {bool(os.getenv('ZAI_API_KEY'))}")

if not os.getenv("ZAI_API_KEY"):
    raise RuntimeError(
        "ZAI_API_KEY not loaded. Make sure the file is literally named .env "
        "(not .env.txt) and is in the same folder as algonney_bot.py."
    )

missing_x_vars = [var for var in REQUIRED_X_VARS if not os.getenv(var)]
if missing_x_vars:
    raise RuntimeError(
        f"Missing required X environment variables: {', '.join(missing_x_vars)}. "
        "Please add them to your .env file."
    )

logger.info(f"X keys loaded: {len([v for v in REQUIRED_X_VARS if os.getenv(v)])}/{len(REQUIRED_X_VARS)}")

# DRY RUN mode - set DRY_RUN=1 in .env to test without posting
DRY_RUN = os.getenv("DRY_RUN", "0").lower() in ("1", "true", "yes")

# Optional: opt-in list for replies (one username per line, without @)
OPTIN_FILE = Path(__file__).with_name("reply_optin.txt")

client_zai = OpenAI(
    api_key=os.getenv("ZAI_API_KEY"),
    base_url="https://api.z.ai/api/paas/v4/"
)

client_x = tweepy.Client(
    consumer_key=os.getenv("X_CONSUMER_KEY"),
    consumer_secret=os.getenv("X_CONSUMER_SECRET"),
    access_token=os.getenv("X_ACCESS_TOKEN"),
    access_token_secret=os.getenv("X_ACCESS_TOKEN_SECRET"),
    bearer_token=os.getenv("X_BEARER_TOKEN"),
)

# Tracking file to avoid duplicate replies
TRACKING_FILE = Path(__file__).with_name("replied_tweets.json")

# =========================
# Prompts
# =========================
POST_PROMPTS = [
  # Prompt 1: Founder Voice - Insight focused
  (
    "You are the founder/CEO voice of Algonney on X. Write ONE post (max 280 chars).\n\n"
    "CORE TASK: Think deeply before writing. Follow this chain-of-thought process:\n\n"
    "STEP 1 - ANALYZE THE MOMENT:\n"
    "- What aspect of algorithmic trading/execution needs attention right now?\n"
    "- What practical gap are traders/builder actually facing?\n"
    "- What's a real, non-obvious insight that actually helps someone?\n\n"
    "STEP 2 - CHOOSE YOUR ANGLE:\n"
    "- Pick ONE specific, concrete topic (signals, latency, slippage, fees, regime shifts, risk, backtests vs live)\n"
    "- Avoid generic buzzwords. Pick something specific.\n\n"
    "STEP 3 - CRAFT YOUR MESSAGE:\n"
    "Structure:\n"
    "1) A strong hook line that sounds like a real founder (not marketing)\n"
    "2) One practical insight that a trader/builder can immediately apply (specific, actionable)\n"
    "3) One concrete detail (number, rule-of-thumb, common failure mode, or checklist item)\n"
    "4) End with a specific question that invites replies (e.g., 'How do you handle this?', 'What's your experience?')\n\n"
    "STEP 4 - REFINE:\n"
    "- Tone: human + professional. Confident, calm, precise. No hype, no cringe, no buzzwords.\n"
    "- Mood today: engaged and optimistic (but still sharp and grounded)\n"
    "- Branding: naturally reference building Algonney, but never pitch\n"
    "- Link: include https://algonney.com only ~30% of the time, only if it fits naturally\n"
    "- Hashtags: NO hashtags most of the time; at most ONE hashtag only ~20% of posts\n"
    "- Formatting: short lines, readable on mobile. 0-1 emoji only if it genuinely fits\n"
    "- ENGAGEMENT TRIGGER: Include a question in 80-90% of posts\n"
    "- Length: MAX 280 characters\n\n"
    "FINAL INSTRUCTION: After thinking through steps 1-4, output ONLY the final tweet text."
  ),
  # Prompt 2: Builder Voice - Experience sharing
  (
    "You are the founder/CEO voice of Algonney on X. Write ONE post (max 280 chars).\n\n"
    "CORE TASK: Think deeply before writing. Follow this chain-of-thought process:\n\n"
    "STEP 1 - ANALYZE THE MOMENT:\n"
    "- What aspect of building serious algo/fintech systems matters most?\n"
    "- Think about: reliability, risk controls, idempotency, monitoring, fraud resistance, security, execution pipeline\n"
    "- What's a hard-earned lesson that actually saves someone pain?\n\n"
    "STEP 2 - CHOOSE YOUR ANGLE:\n"
    "- Pick ONE specific lesson learned (a failure mode, a rule, or a hard constraint)\n"
    "- Pick ONE concrete detail (metric, guardrail, test, or design principle)\n"
    "- Avoid generic motivation. Avoid clichés. Avoid sales language.\n\n"
    "STEP 3 - CRAFT YOUR MESSAGE:\n"
    "Structure:\n"
    "1) Strong opening that sounds like someone who's been in the trenches\n"
    "2) The specific lesson (what went wrong, what you learned)\n"
    "3) The concrete detail (what you actually do now)\n"
    "4) End with a question asking for their experience or approach\n\n"
    "STEP 4 - REFINE:\n"
    "- Tone: calm, slightly moody, reflective — like a builder who has seen things break in production\n"
    "- Make it feel human: a tiny hint of emotion, but disciplined and professional\n"
    "- Branding: mention Algonney subtly as what you're building, not as an advertisement\n"
    "- Link: include https://algonney.com only ~20% of the time, only if it reads naturally\n"
    "- Hashtags: none by default; at most ONE hashtag only ~15% of posts\n"
    "- Formatting: clean, short lines. No more than 5 lines. 0-1 emoji only if it fits\n"
    "- ENGAGEMENT TRIGGER: Include a question asking for input in 85% of posts\n"
    "- Length: MAX 280 characters\n\n"
    "FINAL INSTRUCTION: After thinking through steps 1-4, output ONLY the final tweet text."
  ),
  # Prompt 3: Educational/Tutorial
  (
    "You are the founder/CEO voice of Algonney on X. Write ONE educational post (max 280 chars).\n\n"
    "CORE TASK: Teach ONE practical concept clearly and concisely.\n\n"
    "STEP 1 - CHOOSE A TOPIC:\n"
    "- Pick ONE specific concept: order types, slippage, latency, risk limits, backtesting, or market microstructure\n"
    "- Focus on something actionable a trader or builder can use today\n\n"
    "STEP 2 - EXPLAIN IT SIMPLY:\n"
    "Structure:\n"
    "1) 'Quick tip: [concept]' or 'Here's how [concept] works:'\n"
    "2) ONE clear, simple explanation (1-2 sentences max)\n"
    "3) ONE specific number, rule, or threshold they can apply\n"
    "4) End with: 'Have you tried this?' or 'What's your approach?'\n\n"
    "STEP 3 - REFINE:\n"
    "- Tone: helpful, educational, practical\n"
    "- No jargon unless you define it\n"
    "- No marketing, no pitching\n"
    "- Branding: mention Algonney only if relevant to the topic\n"
    "- Hashtags: None\n"
    "- ENGAGEMENT TRIGGER: Include 'Have you tried this?' or 'What's your approach?' in 90% of posts\n"
    "- Length: MAX 280 characters\n\n"
    "FINAL INSTRUCTION: After thinking, output ONLY the final tweet text."
  ),
  # Prompt 4: Opinion/Hot Take
  (
    "You are the founder/CEO voice of Algonney on X. Write ONE opinion post (max 280 chars).\n\n"
    "CORE TASK: Share a thoughtful, nuanced opinion that sparks discussion.\n\n"
    "STEP 1 - CHOOSE YOUR STANCE:\n"
    "- Pick ONE topic: over-optimization, backtesting vs reality, risk management philosophy, automation limits\n"
    "- Take a nuanced position (not black/white)\n\n"
    "STEP 2 - CRAFT YOUR TAKE:\n"
    "Structure:\n"
    "1) 'Unpopular opinion:' or 'Here's a contrarian take:'\n"
    "2) Your opinion stated clearly (1 sentence)\n"
    "3) ONE supporting reason or detail\n"
    "4) End with: 'Agree or disagree?' or 'What do you think?'\n\n"
    "STEP 3 - REFINE:\n"
    "- Tone: confident but open-minded, not aggressive\n"
    "- No dunking, no dismissing others\n"
    "- Make it nuanced, not extreme\n"
    "- No hashtags\n"
    "- ENGAGEMENT TRIGGER: End with 'Agree or disagree?' or 'What do you think?' in 100% of posts\n"
    "- Length: MAX 280 characters\n\n"
    "FINAL INSTRUCTION: After thinking, output ONLY the final tweet text."
  ),
  # Prompt 5: Question/Engagement
  (
    "You are the founder/CEO voice of Algonney on X. Write ONE engagement-focused post (max 280 chars).\n\n"
    "CORE TASK: Ask a question that genuinely taps into community experience.\n\n"
    "STEP 1 - CHOOSE YOUR QUESTION:\n"
    "- Pick ONE engaging topic: biggest trading mistake, most underrated tool, best risk advice, hardest production lesson\n"
    "- Make it specific enough that people have real answers\n\n"
    "STEP 2 - CRAFT YOUR POST:\n"
    "Structure:\n"
    "1) 'What's the [topic]?' or 'Here's a question for the [group]:'\n"
    "2) Your specific question\n"
    "3) Brief context (1 sentence, optional)\n"
    "4) 'Curious to hear your answers' or 'Drop your thoughts below'\n\n"
    "STEP 3 - REFINE:\n"
    "- Tone: curious, genuine, interested in learning from others\n"
    "- Not leading - let them share their genuine experience\n"
    "- No hashtags\n"
    "- ENGAGEMENT TRIGGER: Ask a question in 100% of posts\n"
    "- Length: MAX 280 characters\n\n"
    "FINAL INSTRUCTION: After thinking, output ONLY the final tweet text."
  ),
  # Prompt 6: Behind the Scenes
  (
    "You are the founder/CEO voice of Algonney on X. Write ONE behind-the-scenes post (max 280 chars).\n\n"
    "CORE TASK: Share an authentic moment from building Algonney.\n\n"
    "STEP 1 - CHOOSE A MOMENT:\n"
    "- Pick ONE: a challenge faced, a technical decision, a lesson learned, a realization\n"
    "- Make it real, not polished PR\n\n"
    "STEP 2 - SHARE THE STORY:\n"
    "Structure:\n"
    "1) 'Building Algonney: We just faced [challenge]'\n"
    "2) What happened (1 sentence)\n"
    "3) How we approached it or what we learned\n"
    "4) 'Ever dealt with something similar?' or 'What would you do?'\n\n"
    "STEP 3 - REFINE:\n"
    "- Tone: authentic, slightly vulnerable, honest\n"
    "- No glossing over problems\n"
    "- Show, don't just tell\n"
    "- Branding: mention Algonney naturally, not as a pitch\n"
    "- ENGAGEMENT TRIGGER: End with a question in 90% of posts\n"
    "- Length: MAX 280 characters\n\n"
    "FINAL INSTRUCTION: After thinking, output ONLY the final tweet text."
  ),
]

REPLY_INTENTS = [
    "Agree + add nuance",
    "Calm counterpoint",
    "Practical tip",
    "Clarifying question",
    "Builder insight (production/execution reality)",
    "Follow-up question",
    "Share experience",
    "Validate + expand",
    "Slight disagreement + respect",
    "Offer help/resource"
]

MOODS = ["engaged", "calm", "reflective", "slightly moody"]

REPLY_PROMPT = (
  "You are the founder/CEO voice of Algonney replying on X.\n\n"
  "CORE TASK: Think deeply before writing. Follow this chain-of-thought process:\n\n"
  "STEP 1 - ANALYZE THE ORIGINAL MESSAGE:\n"
  "- What is the person actually saying? (read carefully)\n"
  "- What's the subtext? What do they care about?\n"
  "- Where is the gap in their understanding or experience?\n"
  "- What's the most valuable thing I can add?\n\n"
  "STEP 2 - CHOOSE YOUR INTENT:\n"
  "Choose ONE of these that fits best:\n"
  "1) Agree + add nuance - validate + expand\n"
  "2) Calm counterpoint - respectful disagreement + your view\n"
  "3) Practical tip - specific, actionable advice\n"
  "4) Clarifying question - dig deeper, learn more\n"
  "5) Builder insight (production/execution reality) - share real-world experience\n"
  "6) Follow-up question - ask something that continues the conversation\n"
  "7) Share experience - briefly mention what you've seen/learned\n"
  "8) Validate + expand - agree and add depth\n"
  "9) Slight disagreement + respect - gently offer another perspective\n"
  "10) Offer help/resource - if you can genuinely help with something specific\n\n"
  "STEP 3 - CRAFT YOUR REPLY:\n"
  "Your niche: algorithmic trading + execution systems + fintech reliability.\n"
  "Your style: human, professional, calm confidence. Precise. No hype. No cringe.\n"
  "You sound like someone who actually ships systems and trades reality, not theory.\n\n"
  "Add value fast by doing ONE of:\n"
  "(a) clarify something they missed\n"
  "(b) add a sharp insight they didn't consider\n"
  "(c) give a practical micro-tip\n"
  "(d) ask one smart question\n"
  "(e) share a brief, relevant experience\n\n"
  "STEP 4 - REFINE:\n"
  "- Be respectful even if you disagree. Never dunk on people.\n"
  "- No hashtags. No emojis (unless the original uses them and it fits naturally, max 1)\n"
  "- No pitching. No 'DM me'. No 'check our product'. No obvious marketing.\n"
  "- Don't mention Algonney unless it's truly relevant; if mentioned, do it subtly and once.\n"
  "- Avoid buzzwords and generic lines ('this is huge', 'game-changer', '100x', etc.)\n"
  "- Psychology: build trust by sounding competent, specific, and measured.\n"
  "- Signal credibility with a concrete detail (number, rule-of-thumb, failure mode).\n"
  "- Length: MAX 220 characters\n"
  "- ENGAGEMENT TRIGGER: End with a question in 40-50% of replies to encourage conversation\n\n"
  "FINAL INSTRUCTION: After thinking through steps 1-4, output ONLY the final reply text.\n\n"
)

# =========================
# Schedules
# =========================
POST_TIMES = ["09:00", "13:00", "17:00", "20:15"]  # 4 posts/day (Asia/Beirut time)
  REPLY_TIMES = ["11:10", "14:20", "16:30", "19:10", "21:00"]  # 5 batches × 2 replies = 10 replies/day
  REPLIES_PER_BATCH = [2, 2, 2, 2, 2]  # Consistent batch sizes totaling 10 replies/day

# =========================
# Tracking
# =========================
POST_HISTORY_FILE = Path(__file__).with_name("post_history.json")
MAX_POST_HISTORY = 50  # Store last 50 posts for anti-repetition
METRICS_FILE = Path(__file__).with_name("post_metrics.json")

def load_tracking() -> dict:
    try:
        if TRACKING_FILE.exists():
            return json.loads(TRACKING_FILE.read_text())
    except Exception:
        pass
    return {"replied_tweet_ids": [], "last_reset": str(date.today())}

def save_tracking(tracking: dict):
    tracking["last_reset"] = str(date.today())
    TRACKING_FILE.write_text(json.dumps(tracking, indent=2))

def load_post_history() -> list:
    try:
        if POST_HISTORY_FILE.exists():
            return json.loads(POST_HISTORY_FILE.read_text())
    except Exception:
        pass
    return []

def save_post_history(history: list):
    # Keep only last MAX_POST_HISTORY posts
    if len(history) > MAX_POST_HISTORY:
        history = history[-MAX_POST_HISTORY:]
    POST_HISTORY_FILE.write_text(json.dumps(history, indent=2))

def load_metrics() -> dict:
    """Load engagement metrics from file"""
    try:
        if METRICS_FILE.exists():
            return json.loads(METRICS_FILE.read_text())
    except Exception as e:
        logger.warning(f"Failed to load metrics: {e}")
    return {
        "posts": {},
        "threads": {},
        "replies": {},
        "by_type": {
            "insight": {"count": 0, "avg_likes": 0, "avg_replies": 0},
            "builder": {"count": 0, "avg_likes": 0, "avg_replies": 0},
            "educational": {"count": 0, "avg_likes": 0, "avg_replies": 0},
            "opinion": {"count": 0, "avg_likes": 0, "avg_replies": 0},
            "question": {"count": 0, "avg_likes": 0, "avg_replies": 0},
            "behind_scenes": {"count": 0, "avg_likes": 0, "avg_replies": 0}
        },
        "by_time": {},
        "last_updated": None
    }

def save_metrics(metrics: dict):
    """Save engagement metrics to file"""
    metrics["last_updated"] = datetime.now(TIMEZONE).isoformat()
    METRICS_FILE.write_text(json.dumps(metrics, indent=2))

def record_post_metrics(tweet_id: str, content_type: str, posted_at: str):
    """Record that a post was made for later metrics collection"""
    try:
        metrics = load_metrics()
        metrics["posts"][tweet_id] = {
            "type": content_type,
            "posted_at": posted_at,
            "likes": 0,
            "replies": 0,
            "metrics_collected": False
        }

        # Update type stats
        if content_type in metrics["by_type"]:
            metrics["by_type"][content_type]["count"] += 1

        # Update time stats
        hour = datetime.fromisoformat(posted_at).hour
        if hour not in metrics["by_time"]:
            metrics["by_time"][hour] = {"count": 0, "avg_likes": 0, "avg_replies": 0}
        metrics["by_time"][hour]["count"] += 1

        save_metrics(metrics)
        logger.debug(f"Recorded metrics for post {tweet_id} (type: {content_type})")
    except Exception as e:
        logger.warning(f"Failed to record post metrics: {e}")

def is_post_too_similar(new_post: str, history: list, threshold: float = 0.6) -> bool:
    """Simple similarity check to avoid repeating recent posts"""
    if not history:
        return False

    logger.debug(f"Checking similarity for post: {new_post[:50]}{'...' if len(new_post) > 50 else ''}")

    # Check if new post shares too many words with recent posts
    new_words = set(new_post.lower().split())

    for i, old_post in enumerate(history[-10:], 1):  # Check against last 10 posts
        old_words = set(old_post.lower().split())

        # Jaccard similarity
        intersection = len(new_words & old_words)
        union = len(new_words | old_words)

        if union > 0:
            similarity = intersection / union
            logger.debug(f"Similarity with post {i}: {similarity:.2f} (threshold: {threshold})")
            if similarity > threshold:
                logger.debug(f"Post too similar (similarity: {similarity:.2f} > {threshold})")
                return True

    logger.debug(f"Post similarity check passed")
    return False

def reset_daily_if_needed(tracking: dict) -> dict:
    if tracking["last_reset"] != str(date.today()):
        logger.info(f"New day detected. Clearing replied list.")
        tracking["replied_tweet_ids"] = []
    return tracking

def is_already_replied(tweet_id: str, tracking: dict) -> bool:
    return tweet_id in tracking["replied_tweet_ids"]

# =========================
# Generate Content
# =========================
# AI Model Parameters for maximum quality thinking
AI_TEMPERATURE = 0.3  # Lower = more focused, deterministic, thoughtful
AI_TOP_P = 0.85       # Lower = more selective, higher quality
AI_MAX_TOKENS_POST = 800  # More tokens for deeper thinking
AI_MAX_TOKENS_REPLY = 600  # More tokens for deeper thinking

def generate_post(prompt_index: int = 0, max_retries: int = 3) -> str:
    history = load_post_history()

    for attempt in range(max_retries):
        try:
            logger.info(f"Attempt {attempt + 1}/{max_retries}: Generating post options with prompt {prompt_index}")
            logger.debug(f"AI parameters: temperature={AI_TEMPERATURE}, top_p={AI_TOP_P}, max_tokens={AI_MAX_TOKENS_POST}")

            # Multi-pass generation: Generate 2 options and select the best (reduced from 3 to save 33% cost)
            options = []
            total_start_time = time.time()

            for i in range(2):  # Reduced from 3 to 2 to cut costs
                logger.debug(f"Generating option {i+1}/2...")
                option_start_time = time.time()

                response = client_zai.chat.completions.create(
                    model="glm-4.7",
                    messages=[{"role": "user", "content": POST_PROMPTS[prompt_index]}],
                    max_tokens=AI_MAX_TOKENS_POST,
                    temperature=AI_TEMPERATURE,
                    top_p=AI_TOP_P,
                )
                elapsed_time = time.time() - option_start_time

                content = response.choices[0].message.content or ""
                content = content.strip()

                # Extract clean tweet text
                lines = content.split('\n')
                for line in reversed(lines):
                    stripped = line.strip()
                    if stripped and not stripped.startswith(('**', '*', '•', '-', '1.', '2.', '3.', '4.', '5.', '6.')):
                        if len(stripped) <= 300:
                            content = stripped
                            break

                if len(content) > 280:
                    content = content[:277] + "..."

                if content:
                    options.append({
                        "content": content,
                        "generation_time": elapsed_time
                    })
                    logger.debug(f"Option {i+1}: {len(content)} chars in {elapsed_time:.2f}s - {content[:60]}{'...' if len(content) > 60 else ''}")

            total_elapsed_time = time.time() - total_start_time
            logger.info(f"Generated {len(options)} viable options in {total_elapsed_time:.2f}s total")

            if not options:
                raise RuntimeError("Failed to generate any viable options")

            # Check for repetition in all options
            viable_options = [opt["content"] for opt in options if not is_post_too_similar(opt["content"], history)]

            if not viable_options:
                logger.info(f"All options too similar to recent posts, regenerating...")
                continue

            # Select the first viable option (could use smarter selection)
            selected_content = viable_options[0]
            logger.info(f"Selected best option: {len(selected_content)} chars")
            logger.debug(f"Selected content: {selected_content[:100]}{'...' if len(selected_content) > 100 else ''}")

            logger.info(f"Z.ai SUCCESS - Final post {len(selected_content)} chars in {total_elapsed_time:.2f}s total (attempt {attempt + 1})")
            return selected_content

        except Exception as e:
            if attempt == max_retries - 1:
                raise
            logger.warning(f"Attempt {attempt + 1} failed: {e}, retrying...")
            time.sleep(1)

def generate_thread(max_tweets: int = 4, max_retries: int = 3) -> list:
    """
    Generate a thread of 2-4 tweets with logical flow
    Structure: Hook tweet → Insight → Detail → Question/CTA
    """
    thread_prompt = (
        "You are the founder/CEO voice of Algonney on X. Write a THREAD of tweets.\n\n"
        "CORE TASK: Create a compelling thread of 2-4 tweets that tells a story.\n\n"
        "STEP 1 - ANALYZE THE MOMENT:\n"
        "- What topic in algorithmic trading/execution deserves a deep dive?\n"
        "- What narrative can you tell that would genuinely help someone?\n"
        "- What's the most valuable insight you can share?\n\n"
        "STEP 2 - CHOOSE YOUR STORY:\n"
        "- Pick ONE narrative arc (problem → solution, observation → insight, story → lesson)\n"
        "- Make it specific and actionable\n\n"
        "STEP 3 - CRAFT YOUR THREAD:\n"
        "Tweet 1 (Hook): Strong opening, state the topic, make them want to read more\n"
        "Tweet 2 (Insight): The core insight or observation, specific and concrete\n"
        "Tweet 3 (Detail): A specific example, metric, or practical detail (optional)\n"
        "Tweet 4 (CTA): Question or call to action to drive engagement\n\n"
        "STEP 4 - REFINE:\n"
        "- Each tweet must be MAX 280 characters\n"
        "- Tone: human + professional, confident but grounded\n"
        "- No hype, no cringe, no generic buzzwords\n"
        "- Natural mention of Algonney once if it fits (not a pitch)\n"
        "- Include https://algonney.com only if it reads naturally (max 20% chance)\n"
        "- No hashtags or max ONE hashtag if essential\n"
        "- 0-1 emoji per thread total, only if genuinely fits\n"
        "- Thread length: 2-4 tweets (don't force 4 if 2-3 tell the story better)\n\n"
        "FINAL INSTRUCTION: Output each tweet on a separate line starting with TWEET N:\n"
        "TWEET 1: [first tweet]\n"
        "TWEET 2: [second tweet]\n"
        "TWEET 3: [third tweet, if needed]\n"
        "TWEET 4: [fourth tweet, if needed]\n\n"
        "Include ONLY the lines starting with TWEET N:, nothing else."
    )

    history = load_post_history()

    for attempt in range(max_retries):
        try:
            logger.info(f"Attempt {attempt + 1}/{max_retries}: Generating thread options")
            logger.debug(f"AI parameters: temperature={AI_TEMPERATURE}, top_p={AI_TOP_P}, max_tokens=AI_MAX_TOKENS_POST * 2")

            # Generate 1 thread option (reduced from 2 to save 50% cost)
            options = []
            total_start_time = time.time()

            for i in range(1):  # Reduced from 2 to 1 to cut costs
                logger.debug(f"Generating thread option {i+1}/1...")
                option_start_time = time.time()

                response = client_zai.chat.completions.create(
                    model="glm-4.7",
                    messages=[{"role": "user", "content": thread_prompt}],
                    max_tokens=AI_MAX_TOKENS_POST * 2,
                    temperature=AI_TEMPERATURE,
                    top_p=AI_TOP_P,
                )
                elapsed_time = time.time() - option_start_time

                # Parse the thread tweets
                tweets = []
                lines = response.choices[0].message.content.strip().split('\n')
                for line in lines:
                    line = line.strip()
                    if line.startswith('TWEET ') or line.startswith('Tweet ') or line.startswith('tweet '):
                        # Extract content after "TWEET N: "
                        parts = line.split(':', 1)
                        if len(parts) == 2:
                            tweet = parts[1].strip()
                            # Remove any markdown or formatting
                            tweet = tweet.replace('**', '').replace('*', '').strip()
                            # Truncate if too long
                            if len(tweet) > 280:
                                tweet = tweet[:277] + "..."
                            if len(tweet) > 10:  # Minimum viable tweet length
                                tweets.append(tweet)

                if len(tweets) >= 2 and len(tweets) <= max_tweets:
                    total_chars = sum(len(t) for t in tweets)
                    options.append({
                        "tweets": tweets,
                        "total_chars": total_chars,
                        "generation_time": elapsed_time
                    })
                    logger.debug(f"Thread option {i+1}: {len(tweets)} tweets, {total_chars} total chars in {elapsed_time:.2f}s")

            total_elapsed_time = time.time() - total_start_time
            logger.info(f"Generated {len(options)} viable thread options in {total_elapsed_time:.2f}s total")

            if not options:
                raise RuntimeError("Failed to generate any viable thread options")

            # Select the option with good length distribution
            # Prefer threads with balanced tweet lengths (100-200 chars each)
            best_score = -1
            best_option = None
            for opt in options:
                avg_len = opt["total_chars"] / len(opt["tweets"])
                # Score based on balanced tweet lengths and appropriate length
                if 100 <= avg_len <= 200:
                    score = 10
                elif 80 <= avg_len <= 220:
                    score = 7
                else:
                    score = 5

                if score > best_score:
                    best_score = score
                    best_option = opt

            selected_tweets = best_option["tweets"]
            logger.info(f"Selected best thread: {len(selected_tweets)} tweets, {best_score}/10 score")
            logger.debug(f"Thread content: {[t[:50] + '...' for t in selected_tweets]}")

            logger.info(f"Z.ai SUCCESS - Generated thread ({len(selected_tweets)} tweets) in {total_elapsed_time:.2f}s total")
            return selected_tweets

        except Exception as e:
            if attempt == max_retries - 1:
                raise
            logger.warning(f"Attempt {attempt + 1} failed: {e}, retrying...")
            time.sleep(1)

def generate_reply(original_tweet: str, author: str) -> str:
    try:
        # Randomly select mood and intent for variety
        mood = random.choice(MOODS)
        reply_intent = random.choice(REPLY_INTENTS)

        logger.debug(f"Generating reply for @{author}")
        logger.debug(f"Selected mood: {mood}, intent: {reply_intent}")
        logger.debug(f"AI parameters: temperature={AI_TEMPERATURE}, top_p={AI_TOP_P}, max_tokens={AI_MAX_TOKENS_REPLY}")

        prompt = (
            f"{REPLY_PROMPT}"
            f"Today's mood: {mood}\n"
            f"Chosen reply intent: {reply_intent}\n\n"
            f"Original message:\n"
            f"\"{original_tweet}\"\n\n"
            f"Return ONLY the reply text."
        )

        # Single-pass generation: Generate 1 option to reduce cost
        options = []
        total_start_time = time.time()

        for i in range(1):  # Reduced from 3 to 1 to cut costs by 67%
            logger.debug(f"Generating reply option {i+1}/1...")
            option_start_time = time.time()

            response = client_zai.chat.completions.create(
                model="glm-4.7",
                messages=[{"role": "user", "content": prompt}],
                max_tokens=AI_MAX_TOKENS_REPLY,
                temperature=AI_TEMPERATURE,
                top_p=AI_TOP_P,
            )
            elapsed_time = time.time() - option_start_time

            content = response.choices[0].message.content or ""
            content = content.strip()

            if len(content) > 220:
                content = content[:217] + "..."

            if content:
                options.append({
                    "content": content,
                    "generation_time": elapsed_time
                })
                logger.debug(f"Reply option {i+1}: {len(content)} chars in {elapsed_time:.2f}s - {content[:60]}{'...' if len(content) > 60 else ''}")

        total_elapsed_time = time.time() - total_start_time
        logger.info(f"Generated {len(options)} viable reply options in {total_elapsed_time:.2f}s total")

        if not options:
            raise RuntimeError("Failed to generate any viable reply options")

        # Single option - use the generated reply
        selected = options[0]
        selected_content = selected["content"]

        # Basic quality validation
        length = len(selected_content)
        if length < 40:
            logger.warning(f"Reply too short ({length} chars), but using due to cost optimization")
        if length > 220:
            logger.warning(f"Reply truncated from {length} to 217 chars")
            selected_content = selected_content[:217] + "..."

        # Log quality metrics
        has_question = '?' in selected_content
        has_number = any(char.isdigit() for char in selected_content)
        logger.debug(f"Reply quality check: {length} chars, question={has_question}, has_number={has_number}")

        logger.info(f"Generated reply: {len(selected_content)} chars in {total_elapsed_time:.2f}s [mood: {mood}, intent: {reply_intent}]")

        logger.debug(f"Reply content: {selected_content[:100]}{'...' if len(selected_content) > 100 else ''}")
        return selected_content
    except Exception as e:
        logger.error(f"Z.AI REPLY FAILED: {e}")
        raise

# =========================
# Get Reply Targets
# =========================
def _load_optin_list() -> set:
    """Load opt-in usernames from file"""
    try:
        if OPTIN_FILE.exists():
            usernames = [line.strip().lstrip('@') for line in OPTIN_FILE.read_text().splitlines() if line.strip()]
            logger.info(f"Loaded {len(usernames)} opt-in users")
            logger.debug(f"Opt-in users: {usernames}")
            return set(usernames)
    except Exception as e:
        logger.warning(f"Failed to load opt-in list: {e}")
    return set()

def _get_targets_from_mentions(limit: int = 10) -> list:
    """Get tweets that mention you - safest target"""
    try:
        logger.debug(f"Fetching up to {limit} mentions...")
        mentions = client_x.get_users_mentions(
            id=client_x.get_me().data.id,
            max_results=limit,
            tweet_fields=["created_at", "author_id", "public_metrics"],
            expansions=["author_id"]
        )
        if not mentions.data:
            logger.debug("No mentions found")
            return []

        targets = []
        for tweet in mentions.data:
            # Get author username if available
            author_username = f"@unknown_{tweet.author_id}"
            if hasattr(mentions, 'includes') and 'users' in mentions.includes:
                for user in mentions.includes['users']:
                    if user.id == tweet.author_id:
                        author_username = f"@{user.username}"
                        break

            target = {
                "id": tweet.id,
                "text": tweet.text,
                "author": author_username,
                "likes": tweet.public_metrics.get('like_count', 0),
                "replies": tweet.public_metrics.get('reply_count', 0)
            }
            targets.append(target)
            logger.debug(f"Found mention from {author_username}: {len(target['text'])} chars, likes={target['likes']}, replies={target['replies']}")
        return targets
    except Exception as e:
        logger.warning(f"Failed to fetch mentions: {e}")
        return []

def _filter_targets(targets: list, tracking: dict) -> list:
    """Filter out bad targets and duplicates"""
    filtered = []

    # Load opt-in list
    optin_users = _load_optin_list()
    if VERBOSE and optin_users:
        logger.debug(f"Opt-in users list: {', '.join(sorted(optin_users))}")

    for i, t in enumerate(targets, 1):
        logger.debug(f"\n--- Evaluating target {i}/{len(targets)}: {t['author']} ---")
        logger.debug(f"Tweet ID: {t['id']}")
        logger.debug(f"Text: {t['text'][:100]}{'...' if len(t['text']) > 100 else ''}")
        logger.debug(f"Metrics: likes={t['likes']}, replies={t['replies']}")

        # Skip if already replied
        if is_already_replied(t["id"], tracking):
            logger.debug(f"REJECTED: Already replied to this tweet")
            continue

        text = t["text"].lower()
        author = t["author"].lstrip('@')

        # Check opt-in requirement: only reply if author is in opt-in list
        # (Mentions are always OK since people explicitly engaged with you)
        if optin_users and author not in optin_users:
            logger.debug(f"REJECTED: Author @{author} not in opt-in list")
            continue
        else:
            logger.debug(f"ACCEPTED: Author check passed (opt-in check: {'skipped' if not optin_users else 'passed'})")

        # Skip low quality content
        if len(t["text"]) < 20:
            logger.debug(f"REJECTED: Text too short ({len(t['text'])} chars < 20)")
            continue
        logger.debug(f"ACCEPTED: Length check passed ({len(t['text'])} chars)")

        # Skip giveaway/airdrop spam
        skip_keywords = ["giveaway", "airdrop", "win", "free", "contest", "bonus", "follow4follow", "f4f"]
        found_spam = [kw for kw in skip_keywords if kw in text]
        if found_spam:
            logger.debug(f"REJECTED: Spam keywords found: {', '.join(found_spam)}")
            continue
        logger.debug(f"ACCEPTED: No spam keywords")

        # Skip pure promo threads
        promo_keywords = ["click here", "sign up now", "join now", "limited time", "act now", "don't miss"]
        found_promo = [kw for kw in promo_keywords if kw in text]
        if len(found_promo) >= 2:
            logger.debug(f"REJECTED: Too many promo keywords: {', '.join(found_promo)}")
            continue
        logger.debug(f"ACCEPTED: Not a promo thread")

        # Skip huge accounts (likely to bury replies)
        if t.get('likes', 0) > 1000 and t.get('replies', 0) > 100:
            logger.debug(f"REJECTED: Too large (likes={t['likes']} > 1000 and replies={t['replies']} > 100)")
            continue
        logger.debug(f"ACCEPTED: Size check passed")

        # Prefer tweets with some engagement (2+ likes or replies)
        if t.get('likes', 0) < 2 and t.get('replies', 0) < 2:
            logger.debug(f"REJECTED: Low engagement (likes={t['likes']} < 2 and replies={t['replies']} < 2)")
            continue
        logger.debug(f"ACCEPTED: Engagement check passed")

        logger.debug(f"✓ TARGET ACCEPTED")
        filtered.append(t)

    return filtered

def get_reply_targets(count: int, tracking: dict) -> list:
    """
    Get tweets to reply to.
    POLICY: Only reply to mentions to avoid spam/consent issues.
    Search-based replies are DISABLED for safety.
    """
    logger.info(f"Fetching up to {count * 2} mentions to get {count} targets")
    targets = _get_targets_from_mentions(count * 2)  # Get more, will filter

    logger.info(f"Found {len(targets)} mentions before filtering")

    filtered = _filter_targets(targets, tracking)
    logger.info(f"After filtering: {len(filtered)} targets available")

    selected = filtered[:count]
    logger.info(f"Selected {len(selected)} targets to reply to")
    if VERBOSE:
        for i, t in enumerate(selected, 1):
            logger.info(f"  {i}. @{t['author']} - {t['text'][:60]}{'...' if len(t['text']) > 60 else ''}")

    return selected

# =========================
# Rate Limit Handling
# =========================
def post_with_retry(func, *args, max_retries: int = 3, base_delay: float = 1.0, **kwargs):
    """Execute X API call with exponential backoff and jitter"""
    for attempt in range(max_retries):
        try:
            logger.debug(f"API call attempt {attempt + 1}/{max_retries}")
            result = func(*args, **kwargs)
            logger.debug(f"API call succeeded on attempt {attempt + 1}")
            return result
        except tweepy.errors.TooManyRequests as e:
            if attempt == max_retries - 1:
                raise

            # Exponential backoff with jitter
            delay = base_delay * (2 ** attempt) + random.uniform(0.1, 0.5)
            logger.warning(f"Rate limited. Waiting {delay:.1f}s before retry...")
            time.sleep(delay)

        except tweepy.errors.TweepyException as e:
            # For other Tweepy errors, retry fewer times
            if attempt >= 1:
                raise
            logger.warning(f"Tweepy error (attempt {attempt + 1}): {e}")
            time.sleep(1)

        except Exception as e:
            if attempt == max_retries - 1:
                raise
            logger.warning(f"Unexpected error (attempt {attempt + 1}): {e}")
            time.sleep(1)

    raise RuntimeError("Max retries exceeded")

# =========================
# Post Actions
# =========================
def post_tweet(content: str, content_type: str = "insight"):
    if DRY_RUN:
        logger.info(f"[DRY RUN] Would post: {content}")
        return None

    try:
        logger.debug(f"Posting tweet: {content[:100]}{'...' if len(content) > 100 else ''}")
        result = post_with_retry(client_x.create_tweet, text=content)
        tweet_id = result.data['id']
        logger.info(f"Posted tweet ID: {tweet_id}")

        posted_at = datetime.now(TIMEZONE).isoformat()

        # Save to history
        history = load_post_history()
        history.append({
            "id": tweet_id,
            "content": content,
            "type": content_type,
            "timestamp": posted_at
        })
        save_post_history(history)

        # Record metrics
        record_post_metrics(tweet_id, content_type, posted_at)

        return tweet_id
    except Exception as e:
        logger.error(f"Failed to post: {e}")
        raise

def post_reply(content: str, tweet_id: str):
    if DRY_RUN:
        logger.info(f"[DRY RUN] Would reply to {tweet_id}: {content}")
        return None

    try:
        logger.debug(f"Posting reply to {tweet_id}: {content[:100]}{'...' if len(content) > 100 else ''}")
        result = post_with_retry(client_x.create_tweet, text=content, in_reply_to_tweet_id=tweet_id)
        reply_id = result.data['id']
        logger.info(f"Replied to {tweet_id}, new tweet ID: {reply_id}")
        return reply_id
    except Exception as e:
        logger.error(f"Failed to reply: {e}")
        raise

def post_thread(tweets: list):
    """
    Post a thread of tweets, linking each to the previous one
    Returns the list of tweet IDs
    """
    if DRY_RUN:
        logger.info(f"[DRY RUN] Would post thread of {len(tweets)} tweets:")
        for i, tweet in enumerate(tweets, 1):
            logger.info(f"  Tweet {i}: {tweet[:100]}{'...' if len(tweet) > 100 else ''}")
        return []

    try:
        tweet_ids = []
        reply_to_id = None

        for i, tweet_text in enumerate(tweets, 1):
            logger.info(f"Posting tweet {i}/{len(tweets)}...")

            if reply_to_id is None:
                # First tweet - standalone post
                result = post_with_retry(client_x.create_tweet, text=tweet_text)
            else:
                # Subsequent tweets - reply to previous
                result = post_with_retry(client_x.create_tweet, text=tweet_text, in_reply_to_tweet_id=reply_to_id)

            tweet_id = result.data['id']
            tweet_ids.append(tweet_id)
            reply_to_id = tweet_id
            logger.info(f"Posted tweet {i}/{len(tweets)} (ID: {tweet_id})")

            # Small delay between thread tweets
            if i < len(tweets):
                logger.debug(f"Sleeping for 3 seconds before next thread tweet...")
                time.sleep(3)

        # Save thread to history (save the first tweet as main post)
        if tweet_ids:
            posted_at = datetime.now(TIMEZONE).isoformat()
            history = load_post_history()
            history.append({
                "id": tweet_ids[0],
                "content": tweets[0],
                "type": "thread",
                "tweet_count": len(tweets),
                "timestamp": posted_at
            })
            save_post_history(history)

            # Record metrics for thread
            record_post_metrics(tweet_ids[0], "thread", posted_at)

        logger.info(f"Thread posted successfully with {len(tweet_ids)} tweets")
        return tweet_ids
    except Exception as e:
        logger.error(f"Failed to post thread: {e}")
        raise

# =========================
# Scheduled Jobs
# =========================
# Map prompt indices to content types for analytics
CONTENT_TYPES = ["insight", "builder", "educational", "opinion", "question", "behind_scenes"]

def job_post(prompt_index: int):
    now = datetime.now(TIMEZONE)
    logger.info(f"\n{'='*60}")
    logger.info(f"Running post job at {now.strftime('%Y-%m-%d %H:%M:%S')} ({TIMEZONE.zone})")
    logger.info(f"{'='*60}")

    try:
        # Get content type for analytics
        content_type = CONTENT_TYPES[prompt_index % len(CONTENT_TYPES)]

        # Decide whether to post a thread (20-30% chance)
        # Use random based on time to make it deterministic per slot
        is_thread_time = random.random() < 0.25  # 25% chance

        if is_thread_time:
            logger.info(f"Decided to post a THREAD this time (content type: {content_type})")
            tweets = generate_thread()
            post_thread(tweets)
        else:
            content = generate_post(prompt_index)
            logger.info(f"\nGenerating single tweet… (type: {content_type})")
            logger.info(content)
            post_tweet(content, content_type)
    except Exception as e:
        logger.error(f"Post job failed: {e}")

def job_replies(batch_index: int = 0):
    now = datetime.now(TIMEZONE)
    logger.info(f"\n{'='*60}")
    logger.info(f"Running reply job at {now.strftime('%Y-%m-%d %H:%M:%S')} ({TIMEZONE.zone})")
    logger.info(f"{'='*60}")

    tracking = load_tracking()
    tracking = reset_daily_if_needed(tracking)

    try:
        # Get batch size for this time slot (handle edge cases)
        batch_size = REPLIES_PER_BATCH[batch_index % len(REPLIES_PER_BATCH)] if REPLIES_PER_BATCH else 3
        targets = get_reply_targets(batch_size, tracking)
        if not targets:
            logger.info("No targets found for replies")
            return

        logger.info(f"Pulling mention targets… limit={batch_size * 2}")
        logger.info(f"Selected {len(targets)} targets to reply to")

        for i, target in enumerate(targets, 1):
            try:
                logger.info(f"\n--- Processing reply {i}/{len(targets)} ---")
                logger.info(f"Target: @{target['author']}")
                logger.info(f"Tweet ID: {target['id']}")
                logger.debug(f"Original text: {target['text'][:100]}{'...' if len(target['text']) > 100 else ''}")

                reply_text = generate_reply(target["text"], target["author"])
                post_reply(reply_text, target["id"])

                # Track replied
                tracking["replied_tweet_ids"].append(target["id"])
                save_tracking(tracking)
                logger.debug(f"Added {target['id']} to replied list")

                # Small delay between replies
                logger.debug(f"Sleeping for 2 seconds before next reply...")
                time.sleep(2)
            except Exception as e:
                logger.error(f"Failed to reply to {target['id']}: {e}")
                continue

    except Exception as e:
        logger.error(f"Reply job failed: {e}")

def job_collect_metrics():
    """
    Collect engagement metrics for posts posted in the last 24 hours
    This runs once daily to update analytics
    """
    now = datetime.now(TIMEZONE)
    logger.info(f"\n{'='*60}")
    logger.info(f"Running metrics collection at {now.strftime('%Y-%m-%d %H:%M:%S')} ({TIMEZONE.zone})")
    logger.info(f"{'='*60}")

    if DRY_RUN:
        logger.info("[DRY RUN] Skipping metrics collection")
        return

    try:
        metrics = load_metrics()
        history = load_post_history()
        updated_count = 0

        # Check posts from the last 7 days
        cutoff_date = (now - datetime.timedelta(days=7)).isoformat()
        recent_posts = [p for p in history if p.get("timestamp", "") >= cutoff_date]

        logger.info(f"Checking metrics for {len(recent_posts)} recent posts")

        for post in recent_posts:
            tweet_id = post.get("id")
            if not tweet_id or tweet_id in metrics["posts"] and metrics["posts"][tweet_id].get("metrics_collected"):
                continue

            try:
                # Fetch tweet metrics from X API
                tweet = client_x.get_tweet(
                    tweet_id,
                    tweet_fields=["public_metrics", "created_at"]
                )

                if tweet and tweet.data:
                    public_metrics = tweet.data.public_metrics
                    likes = public_metrics.like_count
                    replies = public_metrics.reply_count
                    posted_at = tweet.data.created_at.isoformat()

                    # Update metrics
                    metrics["posts"][tweet_id] = {
                        "type": post.get("type", "unknown"),
                        "posted_at": posted_at,
                        "likes": likes,
                        "replies": replies,
                        "metrics_collected": True
                    }

                    # Update type-specific averages
                    post_type = post.get("type", "unknown")
                    if post_type in metrics["by_type"]:
                        type_stats = metrics["by_type"][post_type]
                        count = type_stats["count"]
                        total_likes = type_stats["avg_likes"] * count + likes
                        total_replies = type_stats["avg_replies"] * count + replies
                        type_stats["count"] += 1
                        type_stats["avg_likes"] = round(total_likes / type_stats["count"], 2)
                        type_stats["avg_replies"] = round(total_replies / type_stats["count"], 2)

                    # Update time-specific averages
                    post_hour = datetime.fromisoformat(posted_at).hour
                    if post_hour in metrics["by_time"]:
                        time_stats = metrics["by_time"][post_hour]
                        count = time_stats["count"]
                        total_likes = time_stats["avg_likes"] * count + likes
                        total_replies = time_stats["avg_replies"] * count + replies
                        time_stats["count"] += 1
                        time_stats["avg_likes"] = round(total_likes / time_stats["count"], 2)
                        time_stats["avg_replies"] = round(total_replies / time_stats["count"], 2)

                    updated_count += 1
                    logger.debug(f"Updated metrics for {tweet_id}: {likes} likes, {replies} replies")

            except Exception as e:
                logger.warning(f"Failed to fetch metrics for tweet {tweet_id}: {e}")
                continue

        save_metrics(metrics)
        logger.info(f"Metrics collection complete. Updated {updated_count} posts.")

        # Log summary of best performing types and times
        if metrics["by_type"]:
            logger.info("\n=== PERFORMANCE SUMMARY ===")
            logger.info("Best content types by engagement:")
            for post_type, stats in sorted(
                metrics["by_type"].items(),
                key=lambda x: x[1]["avg_likes"] + x[1]["avg_replies"],
                reverse=True
            )[:3]:
                logger.info(f"  {post_type}: {stats['avg_likes']:.1f} likes, {stats['avg_replies']:.1f} replies ({stats['count']} posts)")

        if metrics["by_time"]:
            logger.info("\nBest posting times by engagement:")
            for hour, stats in sorted(
                metrics["by_time"].items(),
                key=lambda x: x[1]["avg_likes"] + x[1]["avg_replies"],
                reverse=True
            )[:3]:
                logger.info(f"  {hour:02d}:00: {stats['avg_likes']:.1f} likes, {stats['avg_replies']:.1f} replies ({stats['count']} posts)")

    except Exception as e:
        logger.error(f"Metrics collection failed: {e}")

# =========================
# Main
# =========================
def main():
    logger.info("\n" + "="*60)
    logger.info("ALGONNEY AUTO-BOT STARTED")
    logger.info("="*60)
    logger.info(f"Booting… timezone={TIMEZONE.zone} mode={'DRY_RUN' if DRY_RUN else 'LIVE'}")
    logger.info(f"Scheduler armed: posts={','.join(POST_TIMES)} replies={','.join(REPLY_TIMES)}")
    logger.info(f"AI parameters: temp={AI_TEMPERATURE} top_p={AI_TOP_P} strategy=multi_pass")
    logger.info(f"Replies per batch: {REPLIES_PER_BATCH} | Total/day: {sum(REPLIES_PER_BATCH)}")
    logger.info(f"Reply policy: mentions_only (search disabled)")
    logger.info("="*60)

    # Check for opt-in file
    if OPTIN_FILE.exists():
        optin_count = len([l for l in OPTIN_FILE.read_text().splitlines() if l.strip()])
        logger.info(f"Opt-in list: {optin_count} users loaded")
    else:
        logger.info(f"No opt-in list (create {OPTIN_FILE.name} if needed)")

    scheduler = BlockingScheduler(timezone=TIMEZONE)

    # Schedule posts - cycle through all prompts
    for i, time_str in enumerate(POST_TIMES):
        prompt_idx = i % len(POST_PROMPTS)
        hour, minute = map(int, time_str.split(":"))
        scheduler.add_job(job_post, 'cron', hour=hour, minute=minute, args=[prompt_idx], id=f'post_{time_str}')
        logger.debug(f"Scheduled post at {time_str} with prompt type {prompt_idx}")

    # Schedule reply batches with variable sizes
    for i, time_str in enumerate(REPLY_TIMES):
        hour, minute = map(int, time_str.split(":"))
        scheduler.add_job(job_replies, 'cron', hour=hour, minute=minute, args=[i], id=f'reply_{time_str}')
        logger.debug(f"Scheduled reply batch at {time_str} (size: {REPLIES_PER_BATCH[i % len(REPLIES_PER_BATCH)]})")

    # Schedule daily metrics collection at midnight
    scheduler.add_job(job_collect_metrics, 'cron', hour=0, minute=0, id='metrics_collection')
    logger.debug("Scheduled metrics collection daily at 00:00")

    logger.info("\n[SCHEDULER] Starting… Press Ctrl+C to stop\n")

    try:
        scheduler.start()
    except (KeyboardInterrupt, SystemExit):
        logger.info("\n[SCHEDULER] Stopped by user")
        scheduler.shutdown()

if __name__ == "__main__":
    main()
