import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

rootDir = Path(__file__).resolve().parent.parent
nukeCodesCachePath = rootDir / "data" / "nuke_codes.json"
nukaKnightsCodesURL = "https://nukaknights.com/fallout-76-nuke-codes"
nukaRequestHeaders = {
    "User-Agent": "Market76TradeTerminal/1.3 (Weekly Nuke Codes Sync; +https://market76.trade)"
}

siloCodeRegex = re.compile(
    r"\b(alpha|bravo|charlie)\b[^0-9]{0,120}([0-9](?:[0-9\s]{6,12})[0-9])",
    re.IGNORECASE,
)


def getNextNukeResetUTC(nowUTC: datetime | None = None) -> datetime:
    """
    Fallout 76 nuclear silo launch codes reset weekly on Tuesday 00:00 UTC
    (Monday 7:00 PM EST / 8:00 PM EDT). Returns the upcoming reset timestamp in UTC.
    """
    refUTC = nowUTC if nowUTC is not None else datetime.now(timezone.utc)
    if refUTC.tzinfo is None:
        refUTC = refUTC.replace(tzinfo=timezone.utc)

    daysUntilTuesday = (1 - refUTC.weekday()) % 7
    if daysUntilTuesday == 0:
        daysUntilTuesday = 7
    nextTuesdayDate = (refUTC + timedelta(days=daysUntilTuesday)).date()
    return datetime(
        nextTuesdayDate.year, nextTuesdayDate.month, nextTuesdayDate.day, 0, 0, tzinfo=timezone.utc
    )


def getCurrentWeekStartUTC(nowUTC: datetime | None = None) -> datetime:
    """Returns Tuesday 00:00 UTC of the current nuke code week."""
    refUTC = nowUTC if nowUTC is not None else datetime.now(timezone.utc)
    if refUTC.tzinfo is None:
        refUTC = refUTC.replace(tzinfo=timezone.utc)
    daysSinceTuesday = (refUTC.weekday() - 1) % 7
    tuesdayDate = (refUTC - timedelta(days=daysSinceTuesday)).date()
    return datetime(tuesdayDate.year, tuesdayDate.month, tuesdayDate.day, 0, 0, tzinfo=timezone.utc)


def formatNukeCode(codeStr: str | None) -> str:
    """Formats an 8-digit silo code as 'XXXX XXXX' for easy reading in-game."""
    if not codeStr:
        return "Decrypting..."
    digitsOnly = re.sub(r"\D", "", str(codeStr))
    if len(digitsOnly) != 8:
        return "Decrypting..."
    return f"{digitsOnly[:4]} {digitsOnly[4:]}"


def parseNukeCodesHTML(htmlText: str) -> dict[str, str] | None:
    """Extracts 8-digit Alpha, Bravo, and Charlie codes while preserving leading zeros."""
    foundCodes: dict[str, str] = {}
    for matchObj in siloCodeRegex.finditer(htmlText):
        siloKey = matchObj.group(1).lower()
        digitsOnly = re.sub(r"\D", "", matchObj.group(2))
        if len(digitsOnly) == 8 and siloKey not in foundCodes:
            foundCodes[siloKey] = digitsOnly
        if len(foundCodes) == 3:
            break

    if set(foundCodes.keys()) == {"alpha", "bravo", "charlie"}:
        return foundCodes
    return None


def fetchAndSaveNukeCodes(timeoutSeconds: int = 8) -> dict | None:
    """
    Fetches live weekly silo codes from Nuka Knights (synced from NukaCrypt) and
    writes them atomically to data/nuke_codes.json. Returns the saved payload or None on error.
    """
    try:
        resp = requests.get(
            nukaKnightsCodesURL,
            headers=nukaRequestHeaders,
            timeout=timeoutSeconds,
        )
        resp.raise_for_status()
        parsedCodes = parseNukeCodesHTML(resp.text)
        if not parsedCodes:
            return None
    except requests.RequestException:
        return None

    nowUTC = datetime.now(timezone.utc)
    payload = {
        "alpha": parsedCodes["alpha"],
        "bravo": parsedCodes["bravo"],
        "charlie": parsedCodes["charlie"],
        "fetched_at": nowUTC.isoformat(),
        "reset_at": getNextNukeResetUTC(nowUTC).isoformat(),
        "source": "NukaCrypt via Nuka Knights",
    }

    nukeCodesCachePath.parent.mkdir(parents=True, exist_ok=True)
    tmpPath = nukeCodesCachePath.with_suffix(".tmp")
    tmpPath.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    tmpPath.replace(nukeCodesCachePath)
    return payload


def loadNukeCodes(allowNetworkRefresh: bool = True, maxAgeSeconds: int = 7200) -> dict:
    """
    Reads local data/nuke_codes.json in <1ms. If missing, older than maxAgeSeconds,
    or fetched before this week's Monday 00:00 UTC reset, attempts a quick refresh
    and degrades gracefully if offline or mid-reset.
    """
    nowUTC = datetime.now(timezone.utc)
    weekStartUTC = getCurrentWeekStartUTC(nowUTC)
    cachedData: dict | None = None

    if nukeCodesCachePath.exists():
        try:
            cachedData = json.loads(nukeCodesCachePath.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            cachedData = None

    needsRefresh = True
    isStaleWeek = False
    if cachedData and cachedData.get("fetched_at"):
        try:
            fetchedDT = datetime.fromisoformat(cachedData["fetched_at"])
            if fetchedDT.tzinfo is None:
                fetchedDT = fetchedDT.replace(tzinfo=timezone.utc)
            isStaleWeek = fetchedDT < weekStartUTC
            ageSeconds = (nowUTC - fetchedDT).total_seconds()
            needsRefresh = isStaleWeek or (ageSeconds > maxAgeSeconds)
        except ValueError:
            needsRefresh = True

    if needsRefresh and allowNetworkRefresh:
        freshData = fetchAndSaveNukeCodes(timeoutSeconds=5)
        if freshData:
            return freshData

    if cachedData and not isStaleWeek:
        return cachedData

    return {
        "alpha": None,
        "bravo": None,
        "charlie": None,
        "fetched_at": None,
        "reset_at": getNextNukeResetUTC(nowUTC).isoformat(),
        "source": "NukaCrypt",
    }


if __name__ == "__main__":
    resultData = fetchAndSaveNukeCodes(timeoutSeconds=12)
    if resultData:
        print(
            f"[OK] Saved weekly nuke codes -> "
            f"Alpha: {formatNukeCode(resultData['alpha'])} | "
            f"Bravo: {formatNukeCode(resultData['bravo'])} | "
            f"Charlie: {formatNukeCode(resultData['charlie'])}"
        )
    else:
        print("[Warn] Could not fetch nuke codes right now.")
