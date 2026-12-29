"""
Lightweight Fallout 76 Atomic Shop Daily & Bonus Freebies State Engine.

Stores Admin/Moderator-reported daily utility freebies and optional bonus/weekly
freebies atomically in gitignored data/atomic_shop_freebies.json (<1ms local reads,
completely isolated from data/atomic_shop.json so daily Bethesda syncs never
overwrite manual updates).

Daily freebies automatically bind to the active Fallout 76 shop day (12:00 PM ET
to next day 12:00 PM ET) and auto-expire at reset so stale items never linger.
"""

import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from utils.minerva_schedule import (
    easternNoonToUTC,
    formatDurationCountdown,
    isEasternDSTDate,
)

rootDir = Path(__file__).resolve().parent.parent
atomicFreebiesFilePath = rootDir / "data" / "atomic_shop_freebies.json"

# Standard Fallout 76 rotating daily free utility pool for 1-click staff entry
dailyUtilityPresets: tuple[str, ...] = (
    "Lunchbox",
    "Basic Repair Kit",
    "Scrap Kit",
    "Carry Weight Booster",
    "Perfect Bubblegum",
    "Scout's Banner",
    "Trail Fireworks",
    "Vault-Tec Supply Package",
    "Nuka-Cola Twist",
    "250 Caps",
    "50 Legendary Scrip",
    "250 Gold Bullion",
    "Super Stimpak",
    "RadAway",
    "Rad-X",
)


def _normalizeUTC(nowUTC: datetime | None) -> datetime:
    refUTC = nowUTC if nowUTC is not None else datetime.now(timezone.utc)
    if refUTC.tzinfo is None:
        return refUTC.replace(tzinfo=timezone.utc)
    return refUTC.astimezone(timezone.utc)


def _parseISODatetime(rawVal: str | None) -> datetime | None:
    if not rawVal:
        return None
    try:
        dtObj = datetime.fromisoformat(str(rawVal).strip().replace("Z", "+00:00"))
        if dtObj.tzinfo is None:
            dtObj = dtObj.replace(tzinfo=timezone.utc)
        return dtObj.astimezone(timezone.utc)
    except ValueError:
        return None


def _sanitizeClaimURL(rawURL: str | None) -> str:
    """Allows only clean http(s) URLs for optional external claim links (e.g. freebundle.bethesda.net)."""
    cleaned = str(rawURL or "").strip()
    if not cleaned:
        return ""
    lowURL = cleaned.lower()
    if lowURL.startswith("https://") or lowURL.startswith("http://"):
        return cleaned
    return ""


def formatFreebieDisplayName(itemName: str, qty: int = 1) -> str:
    """Formats an item name with optional stack multiplier (e.g. 'Lunchbox (x2)')."""
    cleanName = str(itemName or "").strip()
    safeQty = max(1, int(qty or 1))
    if not cleanName:
        return ""
    if safeQty > 1:
        return f"{cleanName} (x{safeQty})"
    return cleanName


def getCurrentShopDayWindow(nowUTC: datetime | None = None) -> dict:
    """
    Returns the active Fallout 76 Atomic Shop 24-hour day window (12:00 PM ET -> 12:00 PM ET).
    Uses pure-Python US Eastern DST math so daily freebies reset accurately year-round.
    """
    refUTC = _normalizeUTC(nowUTC)
    offsetHours = 4 if isEasternDSTDate(refUTC.date()) else 5
    easternDate = (refUTC - timedelta(hours=offsetHours)).date()

    noonTodayUTC = easternNoonToUTC(easternDate)
    if refUTC < noonTodayUTC:
        cycleDate = easternDate - timedelta(days=1)
        startUTC = easternNoonToUTC(cycleDate)
        endUTC = noonTodayUTC
    else:
        cycleDate = easternDate
        startUTC = noonTodayUTC
        endUTC = easternNoonToUTC(easternDate + timedelta(days=1))

    return {
        "cycleDate": cycleDate.isoformat(),
        "startUTC": startUTC,
        "endUTC": endUTC,
        "countdownText": formatDurationCountdown(endUTC - refUTC),
    }


def getNextWeeklyShopResetUTC(nowUTC: datetime | None = None) -> datetime:
    """Returns the next Tuesday 12:00 PM ET weekly Atomic Shop reset strictly after nowUTC."""
    refUTC = _normalizeUTC(nowUTC)
    offsetHours = 4 if isEasternDSTDate(refUTC.date()) else 5
    easternDate = (refUTC - timedelta(hours=offsetHours)).date()

    daysUntilTue = (1 - easternDate.weekday()) % 7
    candidateTue = easternDate + timedelta(days=daysUntilTue)
    candidateUTC = easternNoonToUTC(candidateTue)
    if refUTC >= candidateUTC:
        candidateUTC = easternNoonToUTC(candidateTue + timedelta(days=7))
    return candidateUTC


def _readRawPayload(filePath: Path = atomicFreebiesFilePath) -> dict:
    if not filePath.exists():
        return {"daily": None, "bonus": None}
    try:
        parsed = json.loads(filePath.read_text(encoding="utf-8"))
        if isinstance(parsed, dict):
            return {
                "daily": parsed.get("daily") if isinstance(parsed.get("daily"), dict) else None,
                "bonus": parsed.get("bonus") if isinstance(parsed.get("bonus"), dict) else None,
            }
    except (OSError, json.JSONDecodeError):
        pass
    return {"daily": None, "bonus": None}


def _writeRawPayload(payload: dict, filePath: Path = atomicFreebiesFilePath) -> None:
    filePath.parent.mkdir(parents=True, exist_ok=True)
    tmpPath = filePath.with_suffix(".tmp")
    tmpPath.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    tmpPath.replace(filePath)


def saveDailyFreebie(
    itemName: str,
    qty: int = 1,
    isFallout1st: bool = False,
    note: str = "",
    updatedBy: str = "Admin",
    nowUTC: datetime | None = None,
    filePath: Path = atomicFreebiesFilePath,
) -> dict:
    """
    Saves Today's Daily Freebie locked to the current 12:00 PM ET shop window.
    Preserves any active Bonus/Weekly Freebie untouched.
    """
    cleanName = str(itemName or "").strip()
    if not cleanName:
        raise ValueError("Daily freebie item name cannot be empty.")

    refUTC = _normalizeUTC(nowUTC)
    shopWindow = getCurrentShopDayWindow(nowUTC=refUTC)
    safeQty = max(1, min(999, int(qty or 1)))

    dailyEntry = {
        "active": True,
        "item_name": cleanName,
        "qty": safeQty,
        "is_fallout_1st": bool(isFallout1st),
        "note": str(note or "").strip(),
        "cycle_date": shopWindow["cycleDate"],
        "starts_at": shopWindow["startUTC"].isoformat(),
        "ends_at": shopWindow["endUTC"].isoformat(),
        "updated_at": refUTC.isoformat(),
        "updated_by": str(updatedBy or "Admin").strip(),
    }

    payload = _readRawPayload(filePath)
    payload["daily"] = dailyEntry
    _writeRawPayload(payload, filePath)
    return dailyEntry


def clearDailyFreebie(
    updatedBy: str = "Admin",
    nowUTC: datetime | None = None,
    filePath: Path = atomicFreebiesFilePath,
) -> dict:
    """Clears Today's Daily Freebie while preserving any active Bonus/Weekly Freebie."""
    refUTC = _normalizeUTC(nowUTC)
    clearedEntry = {
        "active": False,
        "item_name": "",
        "qty": 1,
        "is_fallout_1st": False,
        "note": "",
        "cycle_date": None,
        "starts_at": None,
        "ends_at": None,
        "updated_at": refUTC.isoformat(),
        "updated_by": str(updatedBy or "Admin").strip(),
    }
    payload = _readRawPayload(filePath)
    payload["daily"] = clearedEntry
    _writeRawPayload(payload, filePath)
    return clearedEntry


def saveBonusFreebie(
    itemName: str,
    qty: int = 1,
    isFallout1st: bool = False,
    note: str = "",
    claimURL: str = "",
    endsAtUTC: datetime | None = None,
    updatedBy: str = "Admin",
    nowUTC: datetime | None = None,
    filePath: Path = atomicFreebiesFilePath,
) -> dict:
    """
    Saves an optional Bonus / Weekly Freebie (e.g. surprise weekly cosmetic or Bethesda
    web promo). Defaults to auto-expiring at the next Tuesday 12:00 PM ET shop reset.
    """
    cleanName = str(itemName or "").strip()
    if not cleanName:
        raise ValueError("Bonus freebie item name cannot be empty.")

    refUTC = _normalizeUTC(nowUTC)
    resolvedEndUTC = (
        _normalizeUTC(endsAtUTC)
        if endsAtUTC is not None
        else getNextWeeklyShopResetUTC(nowUTC=refUTC)
    )
    safeQty = max(1, min(999, int(qty or 1)))

    bonusEntry = {
        "active": True,
        "item_name": cleanName,
        "qty": safeQty,
        "is_fallout_1st": bool(isFallout1st),
        "note": str(note or "").strip(),
        "claim_url": _sanitizeClaimURL(claimURL),
        "starts_at": refUTC.isoformat(),
        "ends_at": resolvedEndUTC.isoformat(),
        "updated_at": refUTC.isoformat(),
        "updated_by": str(updatedBy or "Admin").strip(),
    }

    payload = _readRawPayload(filePath)
    payload["bonus"] = bonusEntry
    _writeRawPayload(payload, filePath)
    return bonusEntry


def clearBonusFreebie(
    updatedBy: str = "Admin",
    nowUTC: datetime | None = None,
    filePath: Path = atomicFreebiesFilePath,
) -> dict:
    """Clears the optional Bonus / Weekly Freebie while preserving Today's Daily Freebie."""
    refUTC = _normalizeUTC(nowUTC)
    clearedEntry = {
        "active": False,
        "item_name": "",
        "qty": 1,
        "is_fallout_1st": False,
        "note": "",
        "claim_url": "",
        "starts_at": None,
        "ends_at": None,
        "updated_at": refUTC.isoformat(),
        "updated_by": str(updatedBy or "Admin").strip(),
    }
    payload = _readRawPayload(filePath)
    payload["bonus"] = clearedEntry
    _writeRawPayload(payload, filePath)
    return clearedEntry


def _resolveFreebieSlot(
    rawSlot: dict | None,
    refUTC: datetime,
    expectedCycleDate: str | None = None,
) -> dict:
    baseEmpty = {
        "state": "unset",
        "isActive": False,
        "itemName": "",
        "qty": 1,
        "displayName": "",
        "isFallout1st": False,
        "note": "",
        "claimURL": "",
        "cycleDate": None,
        "startsAtUTC": None,
        "endsAtUTC": None,
        "countdownText": "",
        "updatedAt": None,
        "updatedBy": None,
    }
    if not rawSlot or not rawSlot.get("active"):
        return {
            **baseEmpty,
            "updatedAt": rawSlot.get("updated_at") if rawSlot else None,
            "updatedBy": rawSlot.get("updated_by") if rawSlot else None,
        }

    itemName = str(rawSlot.get("item_name") or "").strip()
    if not itemName:
        return baseEmpty

    qtyVal = max(1, int(rawSlot.get("qty") or 1))
    startDT = _parseISODatetime(rawSlot.get("starts_at"))
    endDT = _parseISODatetime(rawSlot.get("ends_at"))
    slotCycleDate = str(rawSlot.get("cycle_date") or "").strip() or None

    isExpiredByTime = endDT is not None and refUTC >= endDT
    isExpiredByCycle = (
        expectedCycleDate is not None
        and slotCycleDate is not None
        and slotCycleDate != expectedCycleDate
    )
    if isExpiredByTime or isExpiredByCycle:
        return {
            **baseEmpty,
            "state": "expired",
            "itemName": itemName,
            "qty": qtyVal,
            "displayName": formatFreebieDisplayName(itemName, qtyVal),
            "isFallout1st": bool(rawSlot.get("is_fallout_1st")),
            "note": str(rawSlot.get("note") or "").strip(),
            "claimURL": _sanitizeClaimURL(rawSlot.get("claim_url")),
            "cycleDate": slotCycleDate,
            "startsAtUTC": startDT,
            "endsAtUTC": endDT,
            "updatedAt": rawSlot.get("updated_at"),
            "updatedBy": rawSlot.get("updated_by"),
        }

    countdownText = formatDurationCountdown(endDT - refUTC) if endDT is not None else ""
    return {
        "state": "active",
        "isActive": True,
        "itemName": itemName,
        "qty": qtyVal,
        "displayName": formatFreebieDisplayName(itemName, qtyVal),
        "isFallout1st": bool(rawSlot.get("is_fallout_1st")),
        "note": str(rawSlot.get("note") or "").strip(),
        "claimURL": _sanitizeClaimURL(rawSlot.get("claim_url")),
        "cycleDate": slotCycleDate,
        "startsAtUTC": startDT,
        "endsAtUTC": endDT,
        "countdownText": countdownText,
        "updatedAt": rawSlot.get("updated_at"),
        "updatedBy": rawSlot.get("updated_by"),
    }


def loadAtomicFreebiesState(
    nowUTC: datetime | None = None,
    filePath: Path = atomicFreebiesFilePath,
) -> dict:
    """
    Reads data/atomic_shop_freebies.json in <1ms and returns resolved live state for
    both Today's Daily Freebie (auto-expiring at 12:00 PM ET) and the optional
    Bonus / Weekly Freebie.
    """
    refUTC = _normalizeUTC(nowUTC)
    shopDay = getCurrentShopDayWindow(nowUTC=refUTC)
    rawPayload = _readRawPayload(filePath)

    return {
        "shopDay": shopDay,
        "daily": _resolveFreebieSlot(
            rawPayload.get("daily"),
            refUTC=refUTC,
            expectedCycleDate=shopDay["cycleDate"],
        ),
        "bonus": _resolveFreebieSlot(
            rawPayload.get("bonus"),
            refUTC=refUTC,
            expectedCycleDate=None,
        ),
    }
