"""
Multi-source Fallout 76 Daily & Weekly Challenges collector for Terminal76.trade.

Anchored to Fallout 76's official 12:00 PM US Eastern (America/New_York) daily reset
and Tuesday 12:00 PM ET weekly reset (automatically DST-safe).

Sources (races both and accepts whichever publishes today's update first):
  1. Lemmy JSON API: https://lemmy.world/api/v3/user?username=snooptodd
  2. Reddit r/fo76 via Arctic Shift JSON API (author: u/sn00pt0dd)

Writes atomically to gitignored `data/challenges.json`.
"""

from __future__ import annotations

import argparse
from datetime import datetime, time as dtTime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import re
import sys
import urllib.parse
import urllib.request
from zoneinfo import ZoneInfo


rootDir = Path(__file__).resolve().parent.parent
challengesCachePath = rootDir / "data" / "challenges.json"
easternTZ = ZoneInfo("America/New_York")

userAgentHeader = "Terminal76-ChallengeSync/1.0 (+https://terminal76.trade)"
lemmySnooptoddURL = "https://lemmy.world/api/v3/user?username=snooptodd&limit=10&sort=New"
arcticShiftPostsURL = "https://arctic-shift.photon-reddit.com/api/posts/search"
resetGraceMinutes = 15  # Allow posts published up to 15 min before exact noon ET boundary


def getDailyResetWindow(nowUTC: datetime | None = None) -> dict:
    """Computes the active Fallout 76 daily reset cycle (12:00 PM ET -> next 12:00 PM ET)."""
    nowRef = (nowUTC or datetime.now(timezone.utc)).astimezone(timezone.utc)
    nowET = nowRef.astimezone(easternTZ)
    todayNoonET = datetime.combine(nowET.date(), dtTime(12, 0), tzinfo=easternTZ)
    if nowET >= todayNoonET:
        cycleStartET = todayNoonET
    else:
        cycleStartET = datetime.combine(nowET.date() - timedelta(days=1), dtTime(12, 0), tzinfo=easternTZ)
    nextResetET = datetime.combine(cycleStartET.date() + timedelta(days=1), dtTime(12, 0), tzinfo=easternTZ)
    return {
        "cycleID": cycleStartET.strftime("%Y-%m-%d"),
        "startUTC": cycleStartET.astimezone(timezone.utc),
        "nextResetUTC": nextResetET.astimezone(timezone.utc),
    }


def getWeeklyResetWindow(nowUTC: datetime | None = None) -> dict:
    """Computes the active Fallout 76 weekly reset cycle (Tuesday 12:00 PM ET -> next Tuesday 12:00 PM ET)."""
    nowRef = (nowUTC or datetime.now(timezone.utc)).astimezone(timezone.utc)
    nowET = nowRef.astimezone(easternTZ)
    # Tuesday is weekday() == 1
    daysSinceTue = (nowET.weekday() - 1) % 7
    candidateTueDate = nowET.date() - timedelta(days=daysSinceTue)
    candidateTueNoonET = datetime.combine(candidateTueDate, dtTime(12, 0), tzinfo=easternTZ)
    if nowET < candidateTueNoonET:
        cycleStartET = datetime.combine(candidateTueDate - timedelta(days=7), dtTime(12, 0), tzinfo=easternTZ)
    else:
        cycleStartET = candidateTueNoonET
    nextResetET = datetime.combine(cycleStartET.date() + timedelta(days=7), dtTime(12, 0), tzinfo=easternTZ)
    return {
        "cycleID": cycleStartET.strftime("%Y-%m-%d"),
        "startUTC": cycleStartET.astimezone(timezone.utc),
        "nextResetUTC": nextResetET.astimezone(timezone.utc),
    }


def _fetchJSON(urlStr: str, timeoutSec: int = 18) -> dict:
    req = urllib.request.Request(urlStr, headers={"User-Agent": userAgentHeader})
    with urllib.request.urlopen(req, timeout=timeoutSec) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def _parseISOTimestampUTC(rawVal: str | int | float | None) -> datetime | None:
    if rawVal is None or rawVal == "":
        return None
    if isinstance(rawVal, (int, float)):
        return datetime.fromtimestamp(float(rawVal), tz=timezone.utc)
    txt = str(rawVal).strip()
    if txt.isdigit():
        return datetime.fromtimestamp(float(txt), tz=timezone.utc)
    try:
        dtObj = datetime.fromisoformat(txt.replace("Z", "+00:00"))
        if dtObj.tzinfo is None:
            dtObj = dtObj.replace(tzinfo=timezone.utc)
        return dtObj.astimezone(timezone.utc)
    except ValueError:
        return None


def fetchLemmyPosts() -> list[dict]:
    """Fetches recent Fallout 76 Daily Update posts from lemmy.world/u/snooptodd."""
    payload = _fetchJSON(lemmySnooptoddURL)
    postsOut: list[dict] = []
    for item in payload.get("posts") or []:
        p = item.get("post") or {}
        title = str(p.get("name") or "").strip()
        body = str(p.get("body") or "").strip()
        if "daily update" not in title.lower() and "daily challenges" not in body.lower():
            continue
        pubUTC = _parseISOTimestampUTC(p.get("published"))
        if not pubUTC or not body:
            continue
        postID = p.get("id")
        postURL = str(p.get("ap_id") or (f"https://lemmy.world/post/{postID}" if postID else "https://lemmy.world/u/snooptodd"))
        postsOut.append(
            {
                "sourceKey": "lemmy_snooptodd",
                "sourceName": "snooptodd (Lemmy)",
                "sourceURL": postURL,
                "publishedUTC": pubUTC,
                "title": title,
                "body": body,
            }
        )
    return postsOut


def fetchRedditBackupPosts(nowUTC: datetime) -> list[dict]:
    """Fetches recent r/fo76 Daily Update posts by u/sn00pt0dd via Arctic Shift."""
    afterTS = int((nowUTC - timedelta(days=10)).timestamp())
    queryStr = urllib.parse.urlencode(
        {
            "author": "sn00pt0dd",
            "after": afterTS,
            "limit": 10,
            "sort": "desc",
            "fields": "id,author,title,created_utc,selftext",
        }
    )
    payload = _fetchJSON(f"{arcticShiftPostsURL}?{queryStr}")
    postsOut: list[dict] = []
    for p in payload.get("data") or []:
        title = str(p.get("title") or "").strip()
        body = str(p.get("selftext") or "").strip()
        if "daily update" not in title.lower() and "daily challenges" not in body.lower():
            continue
        pubUTC = _parseISOTimestampUTC(p.get("created_utc"))
        if not pubUTC or not body:
            continue
        postID = str(p.get("id") or "").strip()
        postURL = f"https://www.reddit.com/r/fo76/comments/{postID}/" if postID else "https://www.reddit.com/r/fo76/"
        postsOut.append(
            {
                "sourceKey": "reddit_sn00pt0dd",
                "sourceName": "u/sn00pt0dd (r/fo76)",
                "sourceURL": postURL,
                "publishedUTC": pubUTC,
                "title": title,
                "body": body,
            }
        )
    return postsOut


def _extractMarkdownSection(bodyText: str, sectionHeadingRegex: str) -> list[str]:
    """Extracts bullet lines immediately following a bold/header markdown section title."""
    lines = bodyText.splitlines()
    collecting = False
    collected: list[str] = []
    headingPat = re.compile(sectionHeadingRegex, re.IGNORECASE)
    nextHeadingPat = re.compile(r"^\s*(\*\*[^*]+\*\*|#{1,4}\s+\S)")

    for rawLine in lines:
        stripped = rawLine.strip()
        if not collecting:
            if headingPat.search(stripped):
                collecting = True
            continue
        if not stripped:
            if collected:
                break
            continue
        if nextHeadingPat.match(stripped) and not stripped.startswith(("*", "-", "•")):
            break
        if stripped.startswith(("*", "-", "•")):
            collected.append(stripped.lstrip("*-•").strip())
        elif collected:
            break
    return collected


def parseChallengeBullet(rawLine: str, kind: str) -> dict | None:
    """
    Parses a single snooptodd challenge bullet into structured metadata:
      e.g. '1ˢᵗ  Eat Pre-war Food (x5) 250'
      e.g. '⭐ Gold Star: Complete a Daily Challenge (x6) 1000'
      e.g. '🔁 Repeatable Under Rank 100: Gain XP (x10000) 100'
    """
    work = str(rawLine or "").strip()
    if not work:
        return None

    # Normalize markdown bold wrappers
    work = work.replace("**", "").strip()

    isFallout1st = False
    if "1ˢᵗ" in work or re.match(r"^(?:1st|fo1st)\b", work, re.IGNORECASE):
        isFallout1st = True
        work = work.replace("1ˢᵗ", "").strip()
        work = re.sub(r"^(?:1st|fo1st)\b[:\-\s]*", "", work, flags=re.IGNORECASE).strip()

    isGoldStar = False
    if "⭐" in work or "gold star" in work.lower():
        isGoldStar = True
        work = work.replace("⭐", "").strip()

    isRepeatable = False
    if "🔁" in work or work.lower().startswith("repeatable"):
        isRepeatable = True
        work = work.replace("🔁", "").strip()

    # Extract trailing S.C.O.R.E. points (e.g. '250', '1000', '- 250 S.C.O.R.E.')
    scoreVal: int | None = None
    scoreMatch = re.search(r"(?:[\-\u2013\u2014]\s*)?(\d{2,5})\s*(?:s\.?c\.?o\.?r\.?e\.?)?\s*$", work, re.IGNORECASE)
    if scoreMatch:
        scoreVal = int(scoreMatch.group(1))
        work = work[: scoreMatch.start()].strip()

    # Extract target count '(x5)' or '(x10000)'
    targetCount: int | None = None
    cntMatch = re.search(r"\(\s*[x×]\s*(\d+)\s*\)\s*$", work, re.IGNORECASE)
    if cntMatch:
        targetCount = int(cntMatch.group(1))
        work = work[: cntMatch.start()].strip()

    cleanText = re.sub(r"\s+", " ", work).strip(" -:\t")
    if not cleanText:
        return None

    stableID = hashlib.sha1(f"{kind}:{cleanText.lower()}:{targetCount or 0}".encode("utf-8")).hexdigest()[:12]
    return {
        "id": f"{kind}_{stableID}",
        "text": cleanText,
        "count": targetCount,
        "score": scoreVal,
        "is_fallout_1st": isFallout1st,
        "is_gold_star": isGoldStar,
        "is_repeatable": isRepeatable,
    }


def parseDailyOpsFromBody(bodyText: str) -> dict | None:
    """Extracts the bonus Daily Ops summary (mode, location, enemy faction, mutations)."""
    modeMatch = re.search(r"\*\*Daily\s+OPS?\s*:\s*([^*]+)\*\*", bodyText, re.IGNORECASE)
    bullets = _extractMarkdownSection(bodyText, r"^\*\*Daily\s+OPS?\b")
    if not modeMatch and not bullets:
        return None
    opsInfo: dict = {
        "mode": modeMatch.group(1).strip() if modeMatch else "",
        "location": "",
        "enemy_faction": "",
        "mutations": [],
    }
    for line in bullets:
        low = line.lower()
        if low.startswith("location:"):
            opsInfo["location"] = line.split(":", 1)[1].strip()
        elif low.startswith("enemy faction:"):
            opsInfo["enemy_faction"] = line.split(":", 1)[1].strip()
        elif low.startswith("enemy mutations:") or low.startswith("mutations:"):
            rawMuts = line.split(":", 1)[1].strip()
            opsInfo["mutations"] = [m.strip() for m in rawMuts.split(",") if m.strip()]
    return opsInfo


def parseChallengesFromPost(postDict: dict) -> dict:
    """Parses Daily Challenges, Weekly Challenges, and Daily Ops from a normalized post."""
    body = postDict.get("body") or ""
    dailyBullets = _extractMarkdownSection(body, r"^\*\*Daily\s+Challenges\*\*")
    weeklyBullets = _extractMarkdownSection(body, r"^\*\*Weekly\s+Challenges\*\*")

    dailyItems = [c for b in dailyBullets if (c := parseChallengeBullet(b, "daily"))]
    # Omit permanent repeatable XP / Public Event entries from Weekly Challenges
    weeklyItems = [
        c
        for b in weeklyBullets
        if (c := parseChallengeBullet(b, "weekly")) and not c.get("is_repeatable")
    ]
    dailyOps = parseDailyOpsFromBody(body)

    return {
        "daily": dailyItems,
        "weekly": weeklyItems,
        "daily_ops": dailyOps,
    }


def isExistingCacheAlreadyCurrent(cachePath: Path, nowUTC: datetime) -> bool:
    """Returns True when data/challenges.json already holds CURRENT daily & weekly lists for this cycle."""
    if not cachePath.exists():
        return False
    try:
        cached = json.loads(cachePath.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False

    dailyWin = getDailyResetWindow(nowUTC)
    weeklyWin = getWeeklyResetWindow(nowUTC)
    return (
        cached.get("daily_cycle_id") == dailyWin["cycleID"]
        and cached.get("daily_status") == "CURRENT"
        and bool(cached.get("daily"))
        and cached.get("weekly_cycle_id") == weeklyWin["cycleID"]
        and cached.get("weekly_status") == "CURRENT"
        and bool(cached.get("weekly"))
    )


def syncChallenges(
    cachePath: Path = challengesCachePath,
    *,
    skipIfCurrent: bool = False,
    nowUTC: datetime | None = None,
) -> dict:
    """
    Polls Lemmy (primary) and Reddit via Arctic Shift (backup), picks the newest valid
    Daily and Weekly lists matching the active 12:00 PM ET reset windows, and saves atomically.
    """
    nowRef = (nowUTC or datetime.now(timezone.utc)).astimezone(timezone.utc)
    if skipIfCurrent and isExistingCacheAlreadyCurrent(cachePath, nowRef):
        print("[challenges] Cache already current for active daily & weekly cycles; skipping fetch.")
        return json.loads(cachePath.read_text(encoding="utf-8"))

    dailyWin = getDailyResetWindow(nowRef)
    weeklyWin = getWeeklyResetWindow(nowRef)
    dailyCutoffUTC = dailyWin["startUTC"] - timedelta(minutes=resetGraceMinutes)
    weeklyCutoffUTC = weeklyWin["startUTC"] - timedelta(minutes=resetGraceMinutes)

    allPosts: list[dict] = []
    sourceErrors: list[str] = []

    for label, fetchFn in (
        ("Lemmy (snooptodd)", fetchLemmyPosts),
        ("Reddit via Arctic Shift (u/sn00pt0dd)", lambda: fetchRedditBackupPosts(nowRef)),
    ):
        try:
            fetched = fetchFn()
            allPosts.extend(fetched)
            print(f"[challenges] Fetched {len(fetched)} post(s) from {label}")
        except Exception as err:
            sourceErrors.append(f"{label}: {err}")
            print(f"[challenges] Warning - {label} failed: {err}", file=sys.stderr)

    # Sort newest first across all sources (Lemmy preferred on equal timestamp)
    allPosts.sort(
        key=lambda p: (p["publishedUTC"], 1 if p["sourceKey"] == "lemmy_snooptodd" else 0),
        reverse=True,
    )

    chosenDailyPost: dict | None = None
    chosenDailyItems: list[dict] = []
    chosenDailyOps: dict | None = None

    chosenWeeklyPost: dict | None = None
    chosenWeeklyItems: list[dict] = []

    for post in allPosts:
        parsed = parseChallengesFromPost(post)
        pubUTC: datetime = post["publishedUTC"]

        if chosenDailyPost is None and pubUTC >= dailyCutoffUTC and parsed["daily"]:
            chosenDailyPost = post
            chosenDailyItems = parsed["daily"]
            chosenDailyOps = parsed["daily_ops"]

        if chosenWeeklyPost is None and pubUTC >= weeklyCutoffUTC and parsed["weekly"]:
            chosenWeeklyPost = post
            chosenWeeklyItems = parsed["weekly"]

        if chosenDailyPost is not None and chosenWeeklyPost is not None:
            break

    # Preserve existing weekly challenges if still in the same weekly cycle and upstream fetch missed Tuesday
    existingCache: dict = {}
    if cachePath.exists():
        try:
            existingCache = json.loads(cachePath.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            existingCache = {}

    if chosenWeeklyPost is None and existingCache.get("weekly_cycle_id") == weeklyWin["cycleID"] and existingCache.get("weekly"):
        chosenWeeklyItems = existingCache["weekly"]
        weeklyStatus = "CURRENT"
        weeklyMeta = {
            "source_name": existingCache.get("weekly_source_name", ""),
            "source_url": existingCache.get("weekly_source_url", ""),
            "published_at": existingCache.get("weekly_published_at", ""),
        }
    elif chosenWeeklyPost is not None:
        weeklyStatus = "CURRENT"
        weeklyMeta = {
            "source_name": chosenWeeklyPost["sourceName"],
            "source_url": chosenWeeklyPost["sourceURL"],
            "published_at": chosenWeeklyPost["publishedUTC"].isoformat(),
        }
    else:
        weeklyStatus = "PENDING_UPDATE"
        weeklyMeta = {"source_name": "", "source_url": "", "published_at": ""}

    if chosenDailyPost is not None:
        dailyStatus = "CURRENT"
        dailyMeta = {
            "source_name": chosenDailyPost["sourceName"],
            "source_url": chosenDailyPost["sourceURL"],
            "published_at": chosenDailyPost["publishedUTC"].isoformat(),
        }
    elif existingCache.get("daily_cycle_id") == dailyWin["cycleID"] and existingCache.get("daily"):
        chosenDailyItems = existingCache["daily"]
        chosenDailyOps = existingCache.get("daily_ops")
        dailyStatus = "CURRENT"
        dailyMeta = {
            "source_name": existingCache.get("daily_source_name", ""),
            "source_url": existingCache.get("daily_source_url", ""),
            "published_at": existingCache.get("daily_published_at", ""),
        }
    else:
        dailyStatus = "PENDING_UPDATE"
        dailyMeta = {"source_name": "", "source_url": "", "published_at": ""}

    outputPayload = {
        "fetched_at": nowRef.isoformat(),
        "daily_cycle_id": dailyWin["cycleID"],
        "daily_reset_start_utc": dailyWin["startUTC"].isoformat(),
        "daily_next_reset_utc": dailyWin["nextResetUTC"].isoformat(),
        "daily_status": dailyStatus,
        "daily_source_name": dailyMeta["source_name"],
        "daily_source_url": dailyMeta["source_url"],
        "daily_published_at": dailyMeta["published_at"],
        "daily": chosenDailyItems,
        "daily_ops": chosenDailyOps,
        "weekly_cycle_id": weeklyWin["cycleID"],
        "weekly_reset_start_utc": weeklyWin["startUTC"].isoformat(),
        "weekly_next_reset_utc": weeklyWin["nextResetUTC"].isoformat(),
        "weekly_status": weeklyStatus,
        "weekly_source_name": weeklyMeta["source_name"],
        "weekly_source_url": weeklyMeta["source_url"],
        "weekly_published_at": weeklyMeta["published_at"],
        "weekly": chosenWeeklyItems,
        "source_errors": sourceErrors,
    }

    cachePath.parent.mkdir(parents=True, exist_ok=True)
    tmpPath = cachePath.with_suffix(".json.tmp")
    tmpPath.write_text(json.dumps(outputPayload, indent=2, ensure_ascii=False), encoding="utf-8")
    tmpPath.replace(cachePath)

    print(
        f"[challenges] Saved {cachePath.name}: "
        f"daily={len(chosenDailyItems)} ({dailyStatus}, cycle {dailyWin['cycleID']}, src={dailyMeta['source_name'] or 'none'}) | "
        f"weekly={len(chosenWeeklyItems)} ({weeklyStatus}, cycle {weeklyWin['cycleID']}, src={weeklyMeta['source_name'] or 'none'})"
    )
    return outputPayload


def main() -> int:
    parser = argparse.ArgumentParser(description="Sync Fallout 76 Daily & Weekly Challenges for Terminal76.trade")
    parser.add_argument(
        "-s",
        "--skip-if-current",
        action="store_true",
        help="Exit immediately without network calls if today's daily & weekly challenges are already cached",
    )
    args = parser.parse_args()
    try:
        syncChallenges(skipIfCurrent=bool(args.skip_if_current))
        return 0
    except Exception as err:
        print(f"[challenges] Sync failed: {err}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
