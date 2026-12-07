from datetime import date, datetime, time, timedelta, timezone

# Verified live anchor: Block 3 starts Monday 2026-11-23 (List 9 at Foundation).
# Each 4-list block spans 35 days (5 weeks):
#   +0d..+2d  (Mon->Wed): Regular Sale #1 — Foundation
#   +7d..+9d  (Mon->Wed): Regular Sale #2 — The Crater
#   +14d..+16d (Mon->Wed): Regular Sale #3 — Fort Atlas
#   +24d..+28d (Thu->Mon): Big Sale #4    — The Whitespring Resort (combines prior 3 lists)
# 6 blocks * 35 days = 210-day (30-week) repeating cycle covering Lists 1..24.
anchorCycleStartDate = date(2026, 9, 14)  # Monday of List 1 (70 days / 2 blocks before 2026-11-23)
blockDurationDays = 35
fullCycleDays = 210

blockEventOffsets = (
    # (listOffsetInBlock, startDayOffset, endDayOffset, locationName, isBigSale)
    (1, 0, 2, "Foundation", False),
    (2, 7, 9, "The Crater", False),
    (3, 14, 16, "Fort Atlas", False),
    (4, 24, 28, "The Whitespring Resort", True),
)


def _nthSundayOfMonth(yearVal: int, monthVal: int, nth: int) -> date:
    firstDay = date(yearVal, monthVal, 1)
    daysUntilSunday = (6 - firstDay.weekday()) % 7
    return firstDay + timedelta(days=daysUntilSunday + 7 * (nth - 1))


def isEasternDSTDate(targetDate: date) -> bool:
    """
    Pure-Python US Eastern Daylight Saving check (2nd Sunday of March to 1st Sunday of November).
    Avoids OS/tzdata dependency differences across Windows and Linux hosts.
    """
    dstStart = _nthSundayOfMonth(targetDate.year, 3, 2)
    dstEnd = _nthSundayOfMonth(targetDate.year, 11, 1)
    return dstStart <= targetDate < dstEnd


def easternNoonToUTC(targetDate: date) -> datetime:
    """Converts 12:00 PM US Eastern on targetDate into a timezone-aware UTC datetime."""
    utcHour = 16 if isEasternDSTDate(targetDate) else 17
    return datetime.combine(targetDate, time(hour=utcHour, minute=0), tzinfo=timezone.utc)


def formatDurationCountdown(deltaObj: timedelta) -> str:
    """Formats a positive timedelta concisely (e.g. '2d 14h', '5h 18m', '42m')."""
    totalSeconds = max(0, int(deltaObj.total_seconds()))
    daysVal, remSeconds = divmod(totalSeconds, 86400)
    hoursVal, remSeconds = divmod(remSeconds, 3600)
    minsVal = remSeconds // 60

    if daysVal > 0:
        return f"{daysVal}d {hoursVal}h"
    if hoursVal > 0:
        return f"{hoursVal}h {minsVal}m"
    return f"{max(1, minsVal)}m"


def _buildEventForCycleIndex(cycleIndex: int, blockIdx: int, eventTuple: tuple) -> dict:
    listOffset, startDayOffset, endDayOffset, locationName, isBigSale = eventTuple
    cycleStart = anchorCycleStartDate + timedelta(days=cycleIndex * fullCycleDays)
    blockStart = cycleStart + timedelta(days=blockIdx * blockDurationDays)
    startDate = blockStart + timedelta(days=startDayOffset)
    endDate = blockStart + timedelta(days=endDayOffset)
    listNumber = blockIdx * 4 + listOffset

    return {
        "listNumber": listNumber,
        "location": locationName,
        "isBigSale": isBigSale,
        "saleLabel": f"Big Sale #{listNumber}" if isBigSale else f"List #{listNumber}",
        "startUTC": easternNoonToUTC(startDate),
        "endUTC": easternNoonToUTC(endDate),
    }


def _iterMinervaEventsAround(nowUTC: datetime) -> list[dict]:
    """Generates chronologically ordered Minerva events spanning the previous, current, and next cycles."""
    daysFromAnchor = (nowUTC.date() - anchorCycleStartDate).days
    baseCycleIdx = daysFromAnchor // fullCycleDays
    events: list[dict] = []
    for cycleIdx in (baseCycleIdx - 1, baseCycleIdx, baseCycleIdx + 1, baseCycleIdx + 2):
        for blockIdx in range(6):
            for eventTuple in blockEventOffsets:
                events.append(_buildEventForCycleIndex(cycleIdx, blockIdx, eventTuple))
    events.sort(key=lambda ev: ev["startUTC"])
    return events


def getMinervaStatus(nowUTC: datetime | None = None) -> dict:
    """
    Returns Minerva's live status (active or upcoming), location, sale list #,
    exact UTC start/end timestamps, and a ready-to-display countdown string.
    """
    refUTC = nowUTC if nowUTC is not None else datetime.now(timezone.utc)
    if refUTC.tzinfo is None:
        refUTC = refUTC.replace(tzinfo=timezone.utc)

    for ev in _iterMinervaEventsAround(refUTC):
        if ev["startUTC"] <= refUTC < ev["endUTC"]:
            countdownText = formatDurationCountdown(ev["endUTC"] - refUTC)
            return {
                **ev,
                "isActive": True,
                "countdownText": countdownText,
                "headerSummary": (
                    f"🟢 **Minerva @ {ev['location']}** ({ev['saleLabel']}) "
                    f"• Leaves in **{countdownText}**"
                ),
            }
        if ev["startUTC"] > refUTC:
            countdownText = formatDurationCountdown(ev["startUTC"] - refUTC)
            return {
                **ev,
                "isActive": False,
                "countdownText": countdownText,
                "headerSummary": (
                    f"🟡 **Minerva next @ {ev['location']}** ({ev['saleLabel']}) "
                    f"• Arrives in **{countdownText}**"
                ),
            }

    raise RuntimeError("Could not resolve Minerva schedule window.")


def getUpcomingMinervaSchedule(count: int = 8, nowUTC: datetime | None = None) -> list[dict]:
    """Returns the current (if active) plus upcoming Minerva sales."""
    refUTC = nowUTC if nowUTC is not None else datetime.now(timezone.utc)
    if refUTC.tzinfo is None:
        refUTC = refUTC.replace(tzinfo=timezone.utc)

    upcoming = [ev for ev in _iterMinervaEventsAround(refUTC) if ev["endUTC"] > refUTC]
    return upcoming[:count]


def getSourceListsForSale(listNumber: int) -> list[int]:
    """
    Returns the base list number(s) stocked during listNumber (1..24).
    Big Sales (4, 8, 12, 16, 20, 24) combine the 3 preceding regular lists.
    """
    numVal = int(listNumber)
    if not (1 <= numVal <= 24):
        raise ValueError("listNumber must be between 1 and 24.")
    if numVal % 4 == 0:
        return [numVal - 3, numVal - 2, numVal - 1]
    return [numVal]


def getLocationForSale(listNumber: int) -> str:
    """Returns Minerva's fixed location for any sale list 1..24."""
    numVal = int(listNumber)
    if not (1 <= numVal <= 24):
        raise ValueError("listNumber must be between 1 and 24.")
    posInBlock = (numVal - 1) % 4
    return blockEventOffsets[posInBlock][3]


def getNextSaleForList(listNumber: int, nowUTC: datetime | None = None) -> dict:
    """Returns the current or next scheduled occurrence of a specific Minerva List # (1..24)."""
    if not (1 <= int(listNumber) <= 24):
        raise ValueError("listNumber must be between 1 and 24.")
    refUTC = nowUTC if nowUTC is not None else datetime.now(timezone.utc)
    if refUTC.tzinfo is None:
        refUTC = refUTC.replace(tzinfo=timezone.utc)

    for ev in _iterMinervaEventsAround(refUTC):
        if ev["listNumber"] == int(listNumber) and ev["endUTC"] > refUTC:
            return ev
    raise RuntimeError(f"Could not find upcoming occurrence for List #{listNumber}.")


def getSoonestSaleForBaseList(
    baseListNumber: int, nowUTC: datetime | None = None
) -> dict:
    """
    Returns whichever active/upcoming sale arrives sooner for an item in baseListNumber:
    its regular sale OR its block's combined Big Sale (e.g., List #9 -> Big Sale #12).
    """
    numVal = int(baseListNumber)
    if not (1 <= numVal <= 24) or numVal % 4 == 0:
        raise ValueError("baseListNumber must be a regular sale list (1..23, not divisible by 4).")

    bigSaleNum = ((numVal - 1) // 4 + 1) * 4
    regularEvent = getNextSaleForList(numVal, nowUTC=nowUTC)
    bigSaleEvent = getNextSaleForList(bigSaleNum, nowUTC=nowUTC)
    return regularEvent if regularEvent["startUTC"] <= bigSaleEvent["startUTC"] else bigSaleEvent
