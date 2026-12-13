from pathlib import Path
from playwright.sync_api import sync_playwright
from config import BASE_DIR, SUBREDDIT
from collectors.parser import parse_trade_post
from database.db_manager import DatabaseManager

PROFILE_DIR = BASE_DIR / "reddit_profile"
SUBREDDIT_URL = f"https://www.reddit.com/r/{SUBREDDIT}/new/"


def collect_latest_trades(db: DatabaseManager, limit: int = 50, headless: bool = True) -> int:
    """
    Loads r/Market76/new in a persistent Chromium session, extracts <shreddit-post>
    elements, parses them, and inserts new records into SQLite.
    """
    PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    posts = []

    with sync_playwright() as p:
        context = p.chromium.launch_persistent_context(
            user_data_dir=str(PROFILE_DIR),
            headless=headless,
            viewport={"width": 1280, "height": 900},
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/131.0.0.0 Safari/537.36"
            ),
        )
        page = context.pages[0] if context.pages else context.new_page()

        try:
            page.goto(SUBREDDIT_URL, wait_until="domcontentloaded", timeout=30000)
            page.wait_for_selector("shreddit-post", timeout=15000)

            # Scroll down a couple of times to load ~30-50 newest posts
            for _ in range(3):
                page.mouse.wheel(0, 2500)
                page.wait_for_timeout(1500)

            posts = page.evaluate("""() => {
                const nodes = document.querySelectorAll('shreddit-post');
                const out = [];
                for (const post of nodes) {
                    const id = post.getAttribute('id') || '';
                    const title = post.getAttribute('post-title') || '';
                    const created = post.getAttribute('created-timestamp') || '';
                    const author = post.getAttribute('author') || '';
                    const flairEl = post.querySelector('shreddit-post-flair');
                    const flair = flairEl ? flairEl.innerText.trim() : '';

                    // Grab platform emoji alt text from the author's karma flair (e.g. "emoji:PC")
                    const emojiImgs = Array.from(post.querySelectorAll('img[alt*="emoji:"]'));
                    const authorFlair = emojiImgs.map(img => img.getAttribute('alt') || '').join(' ');

                    if (id && title) {
                        out.push({ id, title, created, flair, authorFlair, author });
                    }
                }
                return out;
            }""")
        finally:
            context.close()

    inserted_count = 0
    for post in posts[:limit]:
        # If the post is now marked "Trade Completed", update any existing DB row first
        # so it keeps its original PC/PS/XB platform.
        if "trade completed" in post["flair"].lower():
            db.mark_post_completed(post["id"])

        parsed = parse_trade_post(
            post_id=post["id"],
            title=post["title"],
            flair=post["flair"],
            created_utc=post["created"] or None,
            author_flair=post["authorFlair"],
            author=post.get("author") or None,
        )
        if parsed and db.insert_trade(parsed):
            inserted_count += 1

    return inserted_count