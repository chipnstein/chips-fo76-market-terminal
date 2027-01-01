"""
Browser-Local Timezone Formatting Utility for Terminal76.trade.

All backend caches, collectors, and SQLite/JSON timestamps remain strictly in UTC.
At render time, these lightweight stdlib (`zoneinfo`) helpers resolve the visitor's
browser timezone from Streamlit's native `st.context.timezone` (with automatic
`st.context.timezone_offset` and `UTC` fallbacks) and format all reset windows,
schedules, and timestamps cleanly in 24-hour local time.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone, tzinfo
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import streamlit as st

from utils.minerva_schedule import easternNoonToUTC, isEasternDSTDate


def getUserTimezone() -> tzinfo:
    """
    Resolves the current visitor's timezone from Streamlit's browser context.
    Priority:
      1. `st.context.timezone` (IANA name, e.g. 'Europe/London', 'America/New_York')
      2. `st.context.timezone_offset` (JS getTimezoneOffset minutes: UTC - local, so negated)
      3. `timezone.utc` fallback
    """
    try:
        ctx = getattr(st, "context", None)
        if ctx is not None:
            tzName = getattr(ctx, "timezone", None)
            if isinstance(tzName, str) and tzName.strip():
                try:
                    return ZoneInfo(tzName.strip())
                except (ZoneInfoNotFoundError, ValueError):
                    pass

            tzOffsetMin = getattr(ctx, "timezone_offset", None)
            if tzOffsetMin is not None and not isinstance(tzOffsetMin, bool):
                try:
                    # JS Date.getTimezoneOffset() returns (UTC - local) in minutes, so negate it
                    return timezone(timedelta(minutes=-int(tzOffsetMin)))
                except (ValueError, TypeError):
                    pass
    except Exception:
        pass
    return timezone.utc


def formatTimezoneLabel(dtLocal: datetime) -> str:
    """
    Returns a compact, human-friendly timezone abbreviation (e.g. 'GMT', 'BST', 'EST',
    'CET', 'JST') or a clean 'UTC+H' / 'UTC+H:MM' offset when IANA provides a numeric code.
    """
    rawName = str(dtLocal.tzname() or "").strip()
    if rawName and rawName.isalpha() and 2 <= len(rawName) <= 5:
        return rawName

    offsetDelta = dtLocal.utcoffset()
    if offsetDelta is None:
        return "UTC"
    totalMinutes = int(offsetDelta.total_seconds() // 60)
    if totalMinutes == 0:
        return "UTC"
    signChar = "+" if totalMinutes > 0 else "-"
    absMinutes = abs(totalMinutes)
    hoursVal, minsVal = divmod(absMinutes, 60)
    if minsVal == 0:
        return f"UTC{signChar}{hoursVal}"
    return f"UTC{signChar}{hoursVal}:{minsVal:02d}"


def getCurrentTimezoneLabel(
    refUTC: datetime | None = None,
    userTZ: tzinfo | None = None,
) -> str:
    """Returns the visitor's active timezone abbreviation at refUTC (e.g. 'GMT', 'EST', 'UTC')."""
    baseUTC = parseUTCDatetime(refUTC) or datetime.now(timezone.utc)
    resolvedTZ = userTZ if userTZ is not None else getUserTimezone()
    return formatTimezoneLabel(baseUTC.astimezone(resolvedTZ))


def parseUTCDatetime(rawVal: datetime | str | None) -> datetime | None:
    """Parses a UTC-aware/naive datetime or ISO-8601 timestamp string into UTC-aware datetime."""
    if rawVal is None:
        return None
    if isinstance(rawVal, datetime):
        if rawVal.tzinfo is None:
            return rawVal.replace(tzinfo=timezone.utc)
        return rawVal.astimezone(timezone.utc)
    textVal = str(rawVal).strip()
    if not textVal:
        return None
    try:
        parsed = datetime.fromisoformat(textVal.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)
    except ValueError:
        return None


def toUserLocal(
    rawVal: datetime | str | None,
    userTZ: tzinfo | None = None,
) -> datetime | None:
    """Converts a UTC datetime or ISO string into the visitor's local timezone."""
    dtUTC = parseUTCDatetime(rawVal)
    if dtUTC is None:
        return None
    resolvedTZ = userTZ if userTZ is not None else getUserTimezone()
    return dtUTC.astimezone(resolvedTZ)


def formatLocalDateTime(
    rawVal: datetime | str | None,
    fmt: str = "%b %d, %H:%M",
    *,
    includeTZ: bool = True,
    userTZ: tzinfo | None = None,
    fallback: str = "N/A",
) -> str:
    """Formats a UTC datetime or ISO string in visitor-local 24-hour time."""
    dtLocal = toUserLocal(rawVal, userTZ=userTZ)
    if dtLocal is None:
        return fallback
    formatted = dtLocal.strftime(fmt)
    if includeTZ:
        return f"{formatted} {formatTimezoneLabel(dtLocal)}"
    return formatted


def formatLocalTimeOnly(
    rawVal: datetime | str | None,
    *,
    includeTZ: bool = True,
    userTZ: tzinfo | None = None,
    fallback: str = "N/A",
) -> str:
    """Formats just the 24-hour clock time (e.g. '17:00 GMT')."""
    return formatLocalDateTime(rawVal, fmt="%H:%M", includeTZ=includeTZ, userTZ=userTZ, fallback=fallback)


def formatLocalWeekdayTime(
    rawVal: datetime | str | None,
    *,
    includeTZ: bool = True,
    userTZ: tzinfo | None = None,
    fallback: str = "N/A",
) -> str:
    """Formats weekday + 24-hour clock time (e.g. 'Tue 00:00 GMT' or 'Mon 19:00 EST')."""
    return formatLocalDateTime(rawVal, fmt="%a %H:%M", includeTZ=includeTZ, userTZ=userTZ, fallback=fallback)


def formatLocalDateRange(
    startUTC: datetime,
    endUTC: datetime,
    *,
    includeYear: bool = True,
    includeTime: bool = True,
    userTZ: tzinfo | None = None,
) -> str:
    """
    Formats a start->end UTC window in the visitor's local timezone (24-hour).
    Handles cross-day shifts (e.g. Asia/Australia) and DST boundary transitions cleanly.
    """
    resolvedTZ = userTZ if userTZ is not None else getUserTimezone()
    sLoc = toUserLocal(startUTC, userTZ=resolvedTZ)
    eLoc = toUserLocal(endUTC, userTZ=resolvedTZ)
    if sLoc is None or eLoc is None:
        return "N/A"

    if includeYear:
        if sLoc.year == eLoc.year:
            startDateStr = sLoc.strftime("%a %b %d")
            endDateStr = eLoc.strftime("%a %b %d, %Y")
        else:
            startDateStr = sLoc.strftime("%a %b %d, %Y")
            endDateStr = eLoc.strftime("%a %b %d, %Y")
    else:
        startDateStr = sLoc.strftime("%a %b %d")
        endDateStr = eLoc.strftime("%a %b %d")

    if not includeTime:
        return f"{startDateStr} - {endDateStr}"

    startTimeStr = f"{sLoc.strftime('%H:%M')} {formatTimezoneLabel(sLoc)}"
    endTimeStr = f"{eLoc.strftime('%H:%M')} {formatTimezoneLabel(eLoc)}"
    if startTimeStr == endTimeStr:
        return f"{startDateStr} - {endDateStr} ({startTimeStr})"
    return f"{startDateStr} ({startTimeStr}) - {endDateStr} ({endTimeStr})"


def formatLocalDailyResetTime(
    refUTC: datetime | None = None,
    *,
    userTZ: tzinfo | None = None,
) -> str:
    """Converts Fallout 76's active 12:00 PM ET daily reset into visitor-local 24-hour time."""
    baseUTC = parseUTCDatetime(refUTC) or datetime.now(timezone.utc)
    offsetHours = 4 if isEasternDSTDate(baseUTC.date()) else 5
    easternDate = (baseUTC - timedelta(hours=offsetHours)).date()
    nextResetUTC = easternNoonToUTC(easternDate)
    if baseUTC >= nextResetUTC:
        nextResetUTC = easternNoonToUTC(easternDate + timedelta(days=1))
    return formatLocalTimeOnly(nextResetUTC, includeTZ=True, userTZ=userTZ)


def formatLocalWeeklyResetTime(
    refUTC: datetime | None = None,
    *,
    userTZ: tzinfo | None = None,
) -> str:
    """Converts Fallout 76's next Tuesday 12:00 PM ET weekly reset into visitor-local weekday + 24h time."""
    baseUTC = parseUTCDatetime(refUTC) or datetime.now(timezone.utc)
    offsetHours = 4 if isEasternDSTDate(baseUTC.date()) else 5
    easternDate = (baseUTC - timedelta(hours=offsetHours)).date()
    daysUntilTue = (1 - easternDate.weekday()) % 7
    candidateTue = easternDate + timedelta(days=daysUntilTue)
    candidateUTC = easternNoonToUTC(candidateTue)
    if baseUTC >= candidateUTC:
        candidateUTC = easternNoonToUTC(candidateTue + timedelta(days=7))
    return formatLocalWeekdayTime(candidateUTC, includeTZ=True, userTZ=userTZ)
