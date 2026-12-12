"""
Lightweight Site-Wide Maintenance & Incident Banner State Engine.

Stores active/scheduled maintenance or outage notices atomically in gitignored
data/maintenance.json (<1ms local reads, zero external dependencies). Supports
automatic expiry once ends_at passes so banners never stay stuck on screen.
"""

import json
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

from utils.minerva_schedule import formatDurationCountdown, isEasternDSTDate

rootDir = Path(__file__).resolve().parent.parent
maintenanceFilePath = rootDir / "data" / "maintenance.json"

bethesdaStatusURL = "https://status.bethesda.net/en"
bethesdaSupportURL = "https://x.com/BethesdaSupport"
validBannerLevels = ("maintenance", "outage", "info")

levelDefaults: dict[str, dict[str, str]] = {
    "maintenance": {
        "badge": "SCHEDULED MAINTENANCE",
        "title": "Fallout 76 Server Maintenance",
        "message": "Fallout 76 game servers are undergoing scheduled maintenance. Check Bethesda's Status Portal for live updates.",
    },
    "outage": {
        "badge": "SERVER ISSUE / OUTAGE",
        "title": "Fallout 76 Server Disruption Reported",
        "message": "Players are reporting login or server connectivity issues. Check Bethesda's Status Portal and @BethesdaSupport for live updates.",
    },
    "info": {
        "badge": "SYSTEM NOTICE",
        "title": "Terminal76.trade Notice",
        "message": "Heads up from the Terminal76.trade team.",
    },
}


def easternTimeToUTC(targetDate: date, hourET: int, minuteET: int = 0) -> datetime:
    """Converts a US Eastern wall-clock time on targetDate into a timezone-aware UTC datetime."""
    offsetHours = 4 if isEasternDSTDate(targetDate) else 5
    localNaive = datetime.combine(targetDate, time(hour=hourET, minute=minuteET))
    return (localNaive + timedelta(hours=offsetHours)).replace(tzinfo=timezone.utc)


def getNextTuesdayPatchWindow(nowUTC: datetime | None = None) -> tuple[datetime, datetime]:
    """
    Returns (startUTC, endUTC) for Bethesda's typical Tuesday patch window (10:00 AM – 2:00 PM ET).
    If today is Tuesday and 2:00 PM ET has not passed yet, returns today's window;
    otherwise returns next Tuesday's window.
    """
    refUTC = nowUTC if nowUTC is not None else datetime.now(timezone.utc)
    if refUTC.tzinfo is None:
        refUTC = refUTC.replace(tzinfo=timezone.utc)

    # Convert reference UTC to approximate Eastern date so late-Monday UTC doesn't skip Tuesday
    offsetHours = 4 if isEasternDSTDate(refUTC.date()) else 5
    easternDate = (refUTC - timedelta(hours=offsetHours)).date()

    daysUntilTue = (1 - easternDate.weekday()) % 7
    candidateTue = easternDate + timedelta(days=daysUntilTue)
    candStart = easternTimeToUTC(candidateTue, 10, 0)
    candEnd = easternTimeToUTC(candidateTue, 14, 0)

    if refUTC >= candEnd:
        nextTue = candidateTue + timedelta(days=7)
        return easternTimeToUTC(nextTue, 10, 0), easternTimeToUTC(nextTue, 14, 0)
    return candStart, candEnd


def _parseISODatetime(rawVal: str | None) -> datetime | None:
    if not rawVal:
        return None
    try:
        dtObj = datetime.fromisoformat(str(rawVal).strip())
        if dtObj.tzinfo is None:
            dtObj = dtObj.replace(tzinfo=timezone.utc)
        return dtObj.astimezone(timezone.utc)
    except ValueError:
        return None


def saveMaintenanceBanner(
    active: bool,
    level: str = "maintenance",
    title: str = "",
    message: str = "",
    startsAtUTC: datetime | None = None,
    endsAtUTC: datetime | None = None,
    updatedBy: str = "Admin",
    filePath: Path = maintenanceFilePath,
) -> dict:
    """Atomically persists the maintenance/incident banner configuration to data/maintenance.json."""
    cleanLevel = level.strip().lower() if level else "maintenance"
    if cleanLevel not in validBannerLevels:
        cleanLevel = "maintenance"

    defaults = levelDefaults[cleanLevel]
    nowUTC = datetime.now(timezone.utc)
    payload = {
        "active": bool(active),
        "level": cleanLevel,
        "title": title.strip() or defaults["title"],
        "message": message.strip() or defaults["message"],
        "starts_at": startsAtUTC.astimezone(timezone.utc).isoformat() if startsAtUTC else None,
        "ends_at": endsAtUTC.astimezone(timezone.utc).isoformat() if endsAtUTC else None,
        "updated_at": nowUTC.isoformat(),
        "updated_by": str(updatedBy or "Admin").strip(),
    }

    filePath.parent.mkdir(parents=True, exist_ok=True)
    tmpPath = filePath.with_suffix(".tmp")
    tmpPath.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    tmpPath.replace(filePath)
    return payload


def clearMaintenanceBanner(
    updatedBy: str = "Admin",
    filePath: Path = maintenanceFilePath,
) -> dict:
    """Disables any active or scheduled banner cleanly."""
    return saveMaintenanceBanner(
        active=False,
        level="maintenance",
        title="",
        message="",
        startsAtUTC=None,
        endsAtUTC=None,
        updatedBy=updatedBy,
        filePath=filePath,
    )


def loadMaintenanceState(
    nowUTC: datetime | None = None,
    filePath: Path = maintenanceFilePath,
) -> dict:
    """
    Reads data/maintenance.json in <1ms and computes live display state:
      - 'active': currently live (shows 'Ends in ...' if ends_at is set)
      - 'scheduled': upcoming window (shows 'Starts in ...')
      - 'expired': ends_at passed -> automatically hidden (isVisible=False)
      - 'inactive': disabled or no file -> hidden (isVisible=False)
    """
    refUTC = nowUTC if nowUTC is not None else datetime.now(timezone.utc)
    if refUTC.tzinfo is None:
        refUTC = refUTC.replace(tzinfo=timezone.utc)

    baseInactive = {
        "state": "inactive",
        "isVisible": False,
        "level": "maintenance",
        "badge": "",
        "title": "",
        "message": "",
        "startsAtUTC": None,
        "endsAtUTC": None,
        "countdownText": "",
        "updatedAt": None,
        "updatedBy": None,
    }

    if not filePath.exists():
        return baseInactive

    try:
        rawData = json.loads(filePath.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return baseInactive

    if not rawData.get("active"):
        return {
            **baseInactive,
            "updatedAt": rawData.get("updated_at"),
            "updatedBy": rawData.get("updated_by"),
        }

    levelKey = str(rawData.get("level") or "maintenance").strip().lower()
    if levelKey not in validBannerLevels:
        levelKey = "maintenance"
    defaults = levelDefaults[levelKey]

    startDT = _parseISODatetime(rawData.get("starts_at"))
    endDT = _parseISODatetime(rawData.get("ends_at"))

    if endDT is not None and refUTC >= endDT:
        return {
            **baseInactive,
            "state": "expired",
            "level": levelKey,
            "title": str(rawData.get("title") or defaults["title"]),
            "message": str(rawData.get("message") or defaults["message"]),
            "startsAtUTC": startDT,
            "endsAtUTC": endDT,
            "updatedAt": rawData.get("updated_at"),
            "updatedBy": rawData.get("updated_by"),
        }

    if startDT is not None and refUTC < startDT:
        return {
            "state": "scheduled",
            "isVisible": True,
            "level": levelKey,
            "badge": defaults["badge"],
            "title": str(rawData.get("title") or defaults["title"]),
            "message": str(rawData.get("message") or defaults["message"]),
            "startsAtUTC": startDT,
            "endsAtUTC": endDT,
            "countdownText": formatDurationCountdown(startDT - refUTC),
            "updatedAt": rawData.get("updated_at"),
            "updatedBy": rawData.get("updated_by"),
        }

    countdownText = formatDurationCountdown(endDT - refUTC) if endDT is not None else ""
    return {
        "state": "active",
        "isVisible": True,
        "level": levelKey,
        "badge": defaults["badge"],
        "title": str(rawData.get("title") or defaults["title"]),
        "message": str(rawData.get("message") or defaults["message"]),
        "startsAtUTC": startDT,
        "endsAtUTC": endDT,
        "countdownText": countdownText,
        "updatedAt": rawData.get("updated_at"),
        "updatedBy": rawData.get("updated_by"),
    }
