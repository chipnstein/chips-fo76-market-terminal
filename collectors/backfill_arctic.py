import json
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from config import SUBREDDIT
from collectors.parser import parse_trade_post
from database.db_manager import DatabaseManager

ARCTIC_URL = "https://arctic-shift.photon-reddit.com/api/posts/search"


def backfill_days(days: int = 90) -> None:
    db = DatabaseManager()
    now = datetime.now(timezone.utc)
    cutoff_ts = int((now - timedelta(days=days)).timestamp())
    before_ts = int(now.timestamp())

    total_fetched = 0
    total_inserted = 0

    print(f"[Backfill] Pulling r/{SUBREDDIT} posts from the last {days} days...")

    while before_ts > cutoff_ts:
        params = urllib.parse.urlencode({
            "subreddit": SUBREDDIT,
            "after": cutoff_ts,
            "before": before_ts,
            "limit": 100,
            "sort": "desc",
            "fields": "id,title,link_flair_text,created_utc",
        })
        req = urllib.request.Request(
            f"{ARCTIC_URL}?{params}",
            headers={"User-Agent": "fo76-market-terminal-backfill/1.0"},
        )

        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
        except Exception as e:
            print(f"[Backfill] Request error ({e}), retrying in 5s...")
            time.sleep(5)
            continue

        posts = payload.get("data", [])
        if not posts:
            break

        batch_inserted = 0
        oldest_ts = before_ts

        for post in posts:
            created_epoch = int(post.get("created_utc", 0))
            if created_epoch < oldest_ts:
                oldest_ts = created_epoch

            created_iso = datetime.fromtimestamp(created_epoch, tz=timezone.utc).isoformat()
            raw_id = post.get("id", "")
            post_id = raw_id if raw_id.startswith("t3_") else f"t3_{raw_id}"

            parsed = parse_trade_post(
                post_id=post_id,
                title=post.get("title", ""),
                flair=post.get("link_flair_text") or "",
                created_utc=created_iso,
            )
            if parsed and db.insert_trade(parsed):
                batch_inserted += 1

        total_fetched += len(posts)
        total_inserted += batch_inserted
        oldest_date = datetime.fromtimestamp(oldest_ts, tz=timezone.utc).strftime("%Y-%m-%d %H:%M")
        print(f"  -> Reached {oldest_date} UTC | +{batch_inserted} trades (Total added: {total_inserted})")

        # Move cursor backwards; stop if cursor didn't advance
        if oldest_ts >= before_ts:
            break
        before_ts = oldest_ts - 1

        # Polite pause so we don't hammer the community archive
        time.sleep(1.0)

    print(
        f"[Backfill] Done! Scanned {total_fetched} posts, "
        f"inserted {total_inserted} new trades (DB total: {db.get_total_count()})."
    )


if __name__ == "__main__":
    days_arg = int(sys.argv[1]) if len(sys.argv) > 1 else 90
    backfill_days(days_arg)