import base64
import html
import json
import re
import sys
from datetime import date, datetime, timezone
from pathlib import Path

import requests

rootDir = Path(__file__).resolve().parent.parent
# Ensure direct cron execution (python /opt/market76/collectors/sync_seasons_calendar.py) finds utils/
if str(rootDir) not in sys.path:
    sys.path.insert(0, str(rootDir))

from utils.minerva_schedule import easternNoonToUTC, formatDurationCountdown

seasonsCachePath = rootDir / "data" / "seasons_calendar.json"
bethesdaSeasonsURL = "https://fallout.bethesda.net/en-EU/games/fallout-76/seasons"
seasonsRequestHeaders = {
    "User-Agent": "Terminal76Trade/1.12 (Seasons Calendar Sync; +https://terminal76.trade)"
}

latestSectionRegex = re.compile(
    r'<section[^>]*data-element=["\']latestModule["\'][^>]*>(.*?)</section>',
    re.IGNORECASE | re.DOTALL,
)
calendarSectionRegex = re.compile(
    r'<section[^>]*id=["\']community-calendar["\'][^>]*>(.*?)</section>',
    re.IGNORECASE | re.DOTALL,
)
eventCardRegex = re.compile(r"<event-card\b[^>]*>.*?</event-card>", re.IGNORECASE | re.DOTALL)
clientTimesRegex = re.compile(
    r"eventClientTimes\(\s*'(\d{4}-\d{2}-\d{2})[^']*'\s*,\s*'(\d{4}-\d{2}-\d{2})[^']*'",
    re.IGNORECASE,
)
icsBase64Regex = re.compile(
    r"data:text/calendar;charset=utf-8;base64,([A-Za-z0-9+/=]+)",
    re.IGNORECASE,
)
headingTagRegex = re.compile(r"<h[1-4][^>]*>(.*?)</h[1-4]>", re.IGNORECASE | re.DOTALL)
paragraphTagRegex = re.compile(r"<p[^>]*>(.*?)</p>", re.IGNORECASE | re.DOTALL)
h3TagRegex = re.compile(r"<h3[^>]*>(.*?)</h3>", re.IGNORECASE | re.DOTALL)
imgSrcRegex = re.compile(r'<img[^>]+src=["\']([^"\']+)["\']', re.IGNORECASE)
seasonNumberRegex = re.compile(r"\bSeason\s+(\d+)\b", re.IGNORECASE)


def _stripHTMLTags(rawFragment: str) -> str:
    """Strips HTML tags, unescapes entities, and normalizes whitespace."""
    plainText = re.sub(r"<[^>]+>", " ", rawFragment)
    return " ".join(html.unescape(plainText).split())


def _parseDatesFromICS(icsEncoded: str) -> tuple[str | None, str | None]:
    """Fallback date extractor using Bethesda's embedded Base64 iCalendar payload."""
    try:
        decodedText = base64.b64decode(icsEncoded).decode("utf-8", errors="replace")
    except (ValueError, UnicodeDecodeError):
        return None, None

    startMatch = re.search(r"DTSTART[^:]*:(\d{4})(\d{2})(\d{2})", decodedText)
    endMatch = re.search(r"DTEND[^:]*:(\d{4})(\d{2})(\d{2})", decodedText)
    if not startMatch or not endMatch:
        return None, None

    startISO = f"{startMatch.group(1)}-{startMatch.group(2)}-{startMatch.group(3)}"
    endISO = f"{endMatch.group(1)}-{endMatch.group(2)}-{endMatch.group(3)}"
    return startISO, endISO


def parseLatestSeasonHTML(htmlText: str) -> dict:
    """Extracts the active Fallout 76 Season title, number, blurb, and optional image URL."""
    sectionMatch = latestSectionRegex.search(htmlText)
    if not sectionMatch:
        return {
            "title": None,
            "season_number": None,
            "description": None,
            "image_url": None,
            "official_url": bethesdaSeasonsURL,
        }

    blockHTML = sectionMatch.group(1)
    seasonTitle: str | None = None
    for headingMatch in headingTagRegex.finditer(blockHTML):
        candidateText = _stripHTMLTags(headingMatch.group(1))
        if candidateText:
            seasonTitle = candidateText
            break

    seasonNumber: int | None = None
    if seasonTitle:
        numMatch = seasonNumberRegex.search(seasonTitle)
        if numMatch:
            seasonNumber = int(numMatch.group(1))

    seasonDescription: str | None = None
    for paraMatch in paragraphTagRegex.finditer(blockHTML):
        candidatePara = _stripHTMLTags(paraMatch.group(1))
        # Skip the tiny "Latest!" eyebrow label so we capture the real season summary
        if candidatePara and candidatePara.lower() not in ("latest!", "latest"):
            seasonDescription = candidatePara
            break

    imgMatch = imgSrcRegex.search(blockHTML)
    imageURL = html.unescape(imgMatch.group(1)) if imgMatch else None

    return {
        "title": seasonTitle,
        "season_number": seasonNumber,
        "description": seasonDescription,
        "image_url": imageURL,
        "official_url": bethesdaSeasonsURL,
    }


def parseCommunityCalendarHTML(htmlText: str) -> list[dict]:
    """
    Parses Bethesda's server-rendered <section id="community-calendar"> into sorted,
    deduplicated event dicts. Cross-month events appear under both month tabs with
    different UIDs on Bethesda's page, so deduplication keys on (start, end, title).
    """
    calMatch = calendarSectionRegex.search(htmlText)
    if not calMatch:
        return []

    calHTML = calMatch.group(1)
    seenEventKeys: set[tuple[str, str, str]] = set()
    parsedEvents: list[dict] = []

    for cardMatch in eventCardRegex.finditer(calHTML):
        rawCard = cardMatch.group(0)
        unescapedCard = html.unescape(rawCard)

        titleMatch = h3TagRegex.search(rawCard)
        eventTitle = _stripHTMLTags(titleMatch.group(1)) if titleMatch else ""
        if not eventTitle:
            continue

        startDateStr: str | None = None
        endDateStr: str | None = None

        timesMatch = clientTimesRegex.search(unescapedCard)
        if timesMatch:
            startDateStr = timesMatch.group(1)
            endDateStr = timesMatch.group(2)
        else:
            icsMatch = icsBase64Regex.search(rawCard)
            if icsMatch:
                startDateStr, endDateStr = _parseDatesFromICS(icsMatch.group(1))

        if not startDateStr or not endDateStr:
            continue

        # Validate ISO dates before accepting the row
        try:
            date.fromisoformat(startDateStr)
            date.fromisoformat(endDateStr)
        except ValueError:
            continue

        dedupeKey = (startDateStr, endDateStr, eventTitle.lower())
        if dedupeKey in seenEventKeys:
            continue
        seenEventKeys.add(dedupeKey)

        imgMatch = imgSrcRegex.search(rawCard)
        imageURL = html.unescape(imgMatch.group(1)) if imgMatch else None

        parsedEvents.append(
            {
                "title": eventTitle,
                "start_date": startDateStr,
                "end_date": endDateStr,
                "image_url": imageURL,
            }
        )

    parsedEvents.sort(key=lambda item: (item["start_date"], item["end_date"], item["title"].lower()))
    return parsedEvents


def classifyEventWindow(eventItem: dict, nowUTC: datetime | None = None) -> dict:
    """
    Computes live Active / Upcoming / Concluded status for a Fallout 76 calendar event.
    In-game events start and end at 12:00 PM US Eastern (DST-aware) on their listed dates.
    """
    refUTC = nowUTC if nowUTC is not None else datetime.now(timezone.utc)
    if refUTC.tzinfo is None:
        refUTC = refUTC.replace(tzinfo=timezone.utc)

    startDateObj = date.fromisoformat(eventItem["start_date"])
    endDateObj = date.fromisoformat(eventItem["end_date"])
    startUTC = easternNoonToUTC(startDateObj)
    endUTC = easternNoonToUTC(endDateObj)

    if startUTC <= refUTC < endUTC:
        stateLabel = "active"
        countdownText = formatDurationCountdown(endUTC - refUTC)
    elif refUTC < startUTC:
        stateLabel = "upcoming"
        countdownText = formatDurationCountdown(startUTC - refUTC)
    else:
        stateLabel = "concluded"
        countdownText = ""

    return {
        "title": eventItem["title"],
        "start_date": eventItem["start_date"],
        "end_date": eventItem["end_date"],
        "image_url": eventItem.get("image_url"),
        "startUTC": startUTC,
        "endUTC": endUTC,
        "state": stateLabel,
        "countdownText": countdownText,
    }


def buildEventICS(eventItem: dict) -> str:
    """Generates a clean RFC 5545 .ics calendar invite aligned to Fallout 76's 12:00 PM ET reset."""
    startUTC = easternNoonToUTC(date.fromisoformat(eventItem["start_date"]))
    endUTC = easternNoonToUTC(date.fromisoformat(eventItem["end_date"]))
    nowStamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    dtStart = startUTC.strftime("%Y%m%dT%H%M%SZ")
    dtEnd = endUTC.strftime("%Y%m%dT%H%M%SZ")

    slugTitle = re.sub(r"[^a-z0-9]+", "-", eventItem["title"].lower()).strip("-") or "event"
    uidVal = f"{eventItem['start_date']}-{slugTitle}@terminal76.trade"
    safeSummary = eventItem["title"].replace("\\", "\\\\").replace(",", "\\,").replace(";", "\\;")

    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//Terminal76.trade//Fallout 76 Events Calendar//EN",
        "CALSCALE:GREGORIAN",
        "BEGIN:VEVENT",
        f"UID:{uidVal}",
        f"DTSTAMP:{nowStamp}",
        f"DTSTART:{dtStart}",
        f"DTEND:{dtEnd}",
        f"SUMMARY:Fallout 76: {safeSummary}",
        "DESCRIPTION:Fallout 76 Community Calendar event (12:00 PM ET start/end). Synced via Terminal76.trade.",
        f"URL:{bethesdaSeasonsURL}",
        "END:VEVENT",
        "END:VCALENDAR",
        "",
    ]
    return "\r\n".join(lines)


def fetchAndSaveSeasonsCalendar(timeoutSeconds: int = 12) -> dict | None:
    """
    Fetches Bethesda's Fallout 76 Seasons page and writes parsed Season + Community Calendar
    data atomically to data/seasons_calendar.json. Returns saved payload or None on failure.
    """
    try:
        resp = requests.get(
            bethesdaSeasonsURL,
            headers=seasonsRequestHeaders,
            timeout=timeoutSeconds,
        )
        resp.raise_for_status()
        seasonInfo = parseLatestSeasonHTML(resp.text)
        eventsList = parseCommunityCalendarHTML(resp.text)
        if not seasonInfo.get("title") and not eventsList:
            return None
    except requests.RequestException:
        return None

    nowUTC = datetime.now(timezone.utc)
    payload = {
        "fetched_at": nowUTC.isoformat(),
        "source_url": bethesdaSeasonsURL,
        "season": seasonInfo,
        "events": eventsList,
    }

    seasonsCachePath.parent.mkdir(parents=True, exist_ok=True)
    tmpPath = seasonsCachePath.with_suffix(".tmp")
    tmpPath.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    tmpPath.replace(seasonsCachePath)
    return payload


def loadSeasonsCalendar(allowNetworkRefresh: bool = True, maxAgeSeconds: int = 86400) -> dict:
    """
    Reads local data/seasons_calendar.json in <1ms. If missing or older than maxAgeSeconds,
    attempts a single lightweight refresh and degrades gracefully if offline.
    """
    nowUTC = datetime.now(timezone.utc)
    cachedData: dict | None = None

    if seasonsCachePath.exists():
        try:
            cachedData = json.loads(seasonsCachePath.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            cachedData = None

    needsRefresh = True
    if cachedData and cachedData.get("fetched_at"):
        try:
            fetchedDT = datetime.fromisoformat(cachedData["fetched_at"])
            if fetchedDT.tzinfo is None:
                fetchedDT = fetchedDT.replace(tzinfo=timezone.utc)
            ageSeconds = (nowUTC - fetchedDT).total_seconds()
            needsRefresh = ageSeconds > maxAgeSeconds
        except ValueError:
            needsRefresh = True

    if needsRefresh and allowNetworkRefresh:
        freshData = fetchAndSaveSeasonsCalendar(timeoutSeconds=8)
        if freshData:
            return freshData

    if cachedData:
        return cachedData

    return {
        "fetched_at": None,
        "source_url": bethesdaSeasonsURL,
        "season": {
            "title": None,
            "season_number": None,
            "description": None,
            "image_url": None,
            "official_url": bethesdaSeasonsURL,
        },
        "events": [],
    }


if __name__ == "__main__":
    resultData = fetchAndSaveSeasonsCalendar(timeoutSeconds=15)
    if resultData:
        seasonName = resultData["season"].get("title") or "Unknown Season"
        eventCount = len(resultData.get("events", []))
        print(f"Synced {seasonName} + {eventCount} community calendar event(s) -> {seasonsCachePath}")
    else:
        print("Warning: Could not sync Fallout 76 Seasons calendar from Bethesda.")
        raise SystemExit(1)
