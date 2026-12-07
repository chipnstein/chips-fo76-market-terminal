import argparse
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from config import SUBREDDIT
from database.db_manager import DatabaseManager

ARCTIC_COMMENTS_URL = "https://arctic-shift.photon-reddit.com/api/comments/search"


def backfill_signal(
    db: DatabaseManager,
    label: str,
    query_extra: dict,
    match_phrase: str,
    days: int,
) -> int:
    now = datetime.now(timezone.utc)
    cutoff_ts = int((now - timedelta(days=days)).timestamp())
    before_ts = int(now.timestamp())

    total_scanned = 0
    total_marked = 0
    seen_post_ids: set[str] = set()
    consecutive_errors = 0

    print(f"\n[Completed Backfill] Scanning {label} (last {days} days)...")

    while before_ts > cutoff_ts:
        params_dict = {
            "subreddit": SUBREDDIT,
            "after": cutoff_ts,
            "before": before_ts,
            "limit": 100,
            "sort": "desc",
            "fields": "link_id,body,created_utc",
            **query_extra,
        }
        params = urllib.parse.urlencode(params_dict)
        req = urllib.request.Request(
            f"{ARCTIC_COMMENTS_URL}?{params}",
            headers={"User-Agent": "fo76-market-terminal-completed-backfill/1.0"},
        )

        try:
            with urllib.request.urlopen(req, timeout=25) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
            consecutive_errors = 0
        except urllib.error.HTTPError as e:
            err_body = e.read().decode("utf-8", errors="ignore")[:200]
            consecutive_errors += 1
            print(f"  [!] HTTP {e.code} ({err_body}) — retry {consecutive_errors}/5 in 5s...")
            if consecutive_errors >= 5:
                print("  [!] Too many consecutive HTTP errors, stopping this pass.")
                break
            time.sleep(5)
            continue
        except Exception as e:
            consecutive_errors += 1
            print(f"  [!] Request error ({e}) — retry {consecutive_errors}/5 in 5s...")
            if consecutive_errors >= 5:
                break
            time.sleep(5)
            continue

        comments = payload.get("data", [])
        if not comments:
            break

        batch_marked = 0
        oldest_ts = before_ts

        for comment in comments:
            created_epoch = int(comment.get("created_utc", 0))
            if created_epoch < oldest_ts:
                oldest_ts = created_epoch

            body = (comment.get("body") or "").lower()
            if match_phrase not in body:
                continue

            raw_link_id = comment.get("link_id") or ""
            if not raw_link_id:
                continue

            post_id = raw_link_id if raw_link_id.startswith("t3_") else f"t3_{raw_link_id}"
            if post_id in seen_post_ids:
                continue
            seen_post_ids.add(post_id)

            updated = db.mark_post_completed(post_id)
            if updated > 0:
                batch_marked += updated

        total_scanned += len(comments)
        total_marked += batch_marked
        oldest_date = datetime.fromtimestamp(oldest_ts, tz=timezone.utc).strftime("%Y-%m-%d %H:%M")
        print(f"  -> Reached {oldest_date} UTC | +{batch_marked} trades marked completed (Pass total: {total_marked})")

        if oldest_ts >= before_ts:
            break
        before_ts = oldest_ts - 1

        time.sleep(1.5)

    print(f"[Completed Backfill] Finished {label}: scanned {total_scanned} comments, marked {total_marked} trades.")
    return total_marked


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Backfill completed trade flags from Arctic Shift.")
    parser.add_argument("days", type=int, nargs="?", default=90, help="Number of days to backfill (default: 90)")
    parser.add_argument("--only-close", action="store_true", help="Skip FistoBot76 and only run the Trade Completed pass")
    args = parser.parse_args()

    db = DatabaseManager()
    grand_total = 0

    if not args.only_close:
        grand_total += backfill_signal(
            db,
            label="u/FistoBot76 ('awarded karma')",
            query_extra={"author": "FistoBot76"},
            match_phrase="awarded karma",
            days=args.days,
        )

    grand_total += backfill_signal(
        db,
        label="AutoMod '-close' confirmations",
        query_extra={"body": "your post is now marked as"},
        match_phrase="trade completed",
        days=args.days,
    )

    print(f"\n[Done] Newly marked {grand_total} historical trades as completed.")