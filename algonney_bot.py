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
    "4) End with a soft, intelligent question that invites replies\n\n"
    "STEP 4 - REFINE:\n"
    "- Tone: human + professional. Confident, calm, precise. No hype, no cringe, no buzzwords.\n"
    "- Mood today: engaged and optimistic (but still sharp and grounded)\n"
    "- Branding: naturally reference building Algonney, but never pitch\n"
    "- Link: include https://algonney.com only ~30% of the time, only if it fits naturally\n"
    "- Hashtags: NO hashtags most of the time; at most ONE hashtag only ~20% of posts\n"
    "- Formatting: short lines, readable on mobile. 0-1 emoji only if it genuinely fits\n"
    "- Length: MAX 280 characters\n\n"
    "FINAL INSTRUCTION: After thinking through steps 1-4, output ONLY the final tweet text."
  ),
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
    "4) End with a soft question that pulls other builders in\n\n"
    "STEP 4 - REFINE:\n"
    "- Tone: calm, slightly moody, reflective — like a builder who has seen things break in production\n"
    "- Make it feel human: a tiny hint of emotion, but disciplined and professional\n"
    "- Branding: mention Algonney subtly as what you're building, not as an advertisement\n"
    "- Link: include https://algonney.com only ~20% of the time, only if it reads naturally\n"
    "- Hashtags: none by default; at most ONE hashtag only ~15% of posts\n"
    "- Formatting: clean, short lines. No more than 5 lines. 0-1 emoji only if it fits\n"
    "- Length: MAX 280 characters\n\n"
    "FINAL INSTRUCTION: After thinking through steps 1-4, output ONLY the final tweet text."
  ),
]

REPLY_INTENTS = [
    "Agree + add nuance",
    "Calm counterpoint",
    "Practical tip",
    "Clarifying question",
    "Builder insight (production/execution reality)"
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
  "5) Builder insight (production/execution reality) - share real-world experience\n\n"
  "STEP 3 - CRAFT YOUR REPLY:\n"
  "Your niche: algorithmic trading + execution systems + fintech reliability.\n"
  "Your style: human, professional, calm confidence. Precise. No hype. No cringe.\n"
  "You sound like someone who actually ships systems and trades reality, not theory.\n\n"
  "Add value fast by doing ONE of:\n"
  "(a) clarify something they missed\n"
  "(b) add a sharp insight they didn't consider\n"
  "(c) give a practical micro-tip\n"
  "(d) ask one smart question\n\n"
  "STEP 4 - REFINE:\n"
  "- Be respectful even if you disagree. Never dunk on people.\n"
  "- No hashtags. No emojis (unless the original uses them and it fits naturally, max 1)\n"
  "- No pitching. No 'DM me'. No 'check our product'. No obvious marketing.\n"
  "- Don't mention Algonney unless it's truly relevant; if mentioned, do it subtly and once.\n"
  "- Avoid buzzwords and generic lines ('this is huge', 'game-changer', '100x', etc.)\n"
  "- Psychology: build trust by sounding competent, specific, and measured.\n"
  "- Signal credibility with a concrete detail (number, rule-of-thumb, failure mode).\n"
  "- Length: MAX 220 characters\n\n"
  "FINAL INSTRUCTION: After thinking through steps 1-4, output ONLY the final reply text.\n\n"
)

# =========================
# Schedules
# =========================
POST_TIMES = ["10:00", "17:00"]  # 2 posts/day (Asia/Beirut time)
REPLY_TIMES = ["09:20", "11:10", "13:40", "15:30", "18:30"]  # 5 batches × 2 = 10 replies/day
REPLIES_PER_BATCH = 2

# =========================
# Tracking
# =========================
POST_HISTORY_FILE = Path(__file__).with_name("post_history.json")
MAX_POST_HISTORY = 50  # Store last 50 posts for anti-repetition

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

            # Multi-pass generation: Generate 3 options and select the best
            options = []
            total_start_time = time.time()

            for i in range(3):
                logger.debug(f"Generating option {i+1}/3...")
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

        # Multi-pass generation: Generate 3 options and select the best
        options = []
        total_start_time = time.time()

        for i in range(3):
            logger.debug(f"Generating reply option {i+1}/3...")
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

        # Select the option with the best length (not too short, not too long)
        # Ideally 100-180 characters is the sweet spot
        scored_options = []
        for opt in options:
            length = len(opt["content"])
            # Score based on length (prefer 100-180 chars)
            if 100 <= length <= 180:
                score = 10
            elif 80 <= length <= 200:
                score = 7
            elif 60 <= length <= 220:
                score = 5
            else:
                score = 1
            scored_options.append((score, opt))

        # Sort by score descending, then pick the best
        scored_options.sort(key=lambda x: x[0], reverse=True)
        selected = scored_options[0][1]
        selected_content = selected["content"]

        logger.info(f"Selected best reply: {len(selected_content)} chars (score: {scored_options[0][0]}/10)")
        logger.info(f"Z.ai SUCCESS - Generated reply ({len(selected_content)} chars) in {total_elapsed_time:.2f}s total [mood: {mood}, intent: {reply_intent}]")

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
def post_tweet(content: str):
    if DRY_RUN:
        logger.info(f"[DRY RUN] Would post: {content}")
        return None

    try:
        logger.debug(f"Posting tweet: {content[:100]}{'...' if len(content) > 100 else ''}")
        result = post_with_retry(client_x.create_tweet, text=content)
        tweet_id = result.data['id']
        logger.info(f"Posted tweet ID: {tweet_id}")

        # Save to history
        history = load_post_history()
        history.append({
            "id": tweet_id,
            "content": content,
            "timestamp": datetime.now(TIMEZONE).isoformat()
        })
        save_post_history(history)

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

# =========================
# Scheduled Jobs
# =========================
def job_post(prompt_index: int):
    now = datetime.now(TIMEZONE)
    logger.info(f"\n{'='*60}")
    logger.info(f"Running post job at {now.strftime('%Y-%m-%d %H:%M:%S')} ({TIMEZONE.zone})")
    logger.info(f"{'='*60}")

    try:
        content = generate_post(prompt_index)
        logger.info(f"\nGenerating reply… mood=reflective intent=Practical tip")
        logger.info(content)
        post_tweet(content)
    except Exception as e:
        logger.error(f"Post job failed: {e}")

def job_replies():
    now = datetime.now(TIMEZONE)
    logger.info(f"\n{'='*60}")
    logger.info(f"Running reply job at {now.strftime('%Y-%m-%d %H:%M:%S')} ({TIMEZONE.zone})")
    logger.info(f"{'='*60}")

    tracking = load_tracking()
    tracking = reset_daily_if_needed(tracking)

    try:
        targets = get_reply_targets(REPLIES_PER_BATCH, tracking)
        if not targets:
            logger.info("No targets found for replies")
            return

        logger.info(f"Pulling mention targets… limit={REPLIES_PER_BATCH * 2}")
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
    logger.info(f"Replies per batch: {REPLIES_PER_BATCH} | Total/day: {len(REPLY_TIMES) * REPLIES_PER_BATCH}")
    logger.info(f"Reply policy: mentions_only (search disabled)")
    logger.info("="*60)

    # Check for opt-in file
    if OPTIN_FILE.exists():
        optin_count = len([l for l in OPTIN_FILE.read_text().splitlines() if l.strip()])
        logger.info(f"Opt-in list: {optin_count} users loaded")
    else:
        logger.info(f"No opt-in list (create {OPTIN_FILE.name} if needed)")

    scheduler = BlockingScheduler(timezone=TIMEZONE)

    # Schedule posts - alternate between two prompts
    for i, time_str in enumerate(POST_TIMES):
        prompt_idx = i % len(POST_PROMPTS)
        hour, minute = map(int, time_str.split(":"))
        scheduler.add_job(job_post, 'cron', hour=hour, minute=minute, args=[prompt_idx], id=f'post_{time_str}')
        logger.debug(f"Scheduled post at {time_str} with prompt_{prompt_idx}")

    # Schedule reply batches
    for time_str in REPLY_TIMES:
        hour, minute = map(int, time_str.split(":"))
        scheduler.add_job(job_replies, 'cron', hour=hour, minute=minute, id=f'reply_{time_str}')
        logger.debug(f"Scheduled reply batch at {time_str}")

    logger.info("\n[SCHEDULER] Starting… Press Ctrl+C to stop\n")

    try:
        scheduler.start()
    except (KeyboardInterrupt, SystemExit):
        logger.info("\n[SCHEDULER] Stopped by user")
        scheduler.shutdown()

if __name__ == "__main__":
    main()
