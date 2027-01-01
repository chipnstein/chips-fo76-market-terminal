from datetime import datetime, timezone
from html import escape
import re

import streamlit as st

from collectors.sync_seasons_calendar import (
    bethesdaSeasonsURL,
    buildEventICS,
    classifyEventWindow,
    loadSeasonsCalendar,
    seasonsCachePath,
)
from dashboard.icons import renderPageHeading
from dashboard.theme import buildPillHTML, isMobileRequest


# Clean Vault-Tec icons, category tags, and one-line summaries for recurring Fallout 76 events
eventMetaLookup: list[tuple[str, str, str, str]] = [
    (
        "double mutations",
        "🧬",
        "Daily Ops",
        "Daily Ops feature two enemy mutations at once with double rewards.",
    ),
    (
        "treasure hunter",
        "⛏️",
        "World Hunt",
        "Hunt Treasure Hunter Mole Miners across Appalachia for Mole Miner Pails.",
    ),
    (
        "murmrgh",
        "🎲",
        "Purveyor",
        "Discounted random 3-star legendary Mystery Picks at The Rusty Pick.",
    ),
    (
        "legendary sale",
        "⭐",
        "Purveyor",
        "25% off legendary weapons and armor from Purveyor Murmrgh.",
    ),
    (
        "caps-a-plenty",
        "💰",
        "Economy",
        "NPC Vendor bots carry double daily Caps (2,800 Caps/day).",
    ),
    (
        "double s.c.o.r.e",
        "🎯",
        "Season",
        "Earn double S.C.O.R.E. progress from Daily Challenges.",
    ),
    (
        "double xp",
        "⚡",
        "XP Boost",
        "Earn 2× XP across Adventure and Custom Worlds.",
    ),
    (
        "gold rush",
        "🪙",
        "Bullion",
        "Gold Press Machines carry double daily Gold Bullion (800/day).",
    ),
    (
        "scrip surplus",
        "🔧",
        "Scrip",
        "Legendary Exchange Machines carry double daily Scrip (1,000/day).",
    ),
    (
        "fish run",
        "🎣",
        "Seasonal",
        "Limited-time Seasonal Fish Run bonus event window.",
    ),
    (
        "big bloom",
        "🌸",
        "Seasonal Event",
        "Limited-time Fallout 76 seasonal public event.",
    ),
    (
        "fasnacht",
        "🎭",
        "Seasonal Event",
        "Hourly Fasnacht Day parade in Helvetia for rare masks and plans.",
    ),
    (
        "mothman",
        "🦋",
        "Seasonal Event",
        "Hourly Mothman Equinox public event in Point Pleasant.",
    ),
    (
        "meat week",
        "🍖",
        "Seasonal Event",
        "Grahm's Meat-Cook and Primal Cuts public events across Appalachia.",
    ),
    (
        "invaders",
        "🛸",
        "Seasonal Event",
        "Hourly Invaders from Beyond alien public events.",
    ),
    (
        "spooky",
        "🎃",
        "World Hunt",
        "Hunt Spooky Scorched for Treat Bags and seasonal plans.",
    ),
    (
        "holiday",
        "🎁",
        "World Hunt",
        "Hunt Holiday Scorched for Holiday Gifts and seasonal rewards.",
    ),
]


def getEventVisualMeta(eventTitle: str) -> tuple[str, str, str]:
    """Returns (iconEmoji, categoryTag, shortDescription) for a given Fallout 76 event title."""
    loweredTitle = (eventTitle or "").lower()
    for matchKey, iconEmoji, categoryTag, shortDesc in eventMetaLookup:
        if matchKey in loweredTitle:
            return iconEmoji, categoryTag, shortDesc
    return "📅", "Community Event", "Official Fallout 76 Community Calendar event."


@st.cache_data(ttl=1800)
def getCachedSeasonsCalendar(cacheMtime: float = 0.0) -> dict:
    """
    Reads daily cron-synced data/seasons_calendar.json in <1ms without blocking page loads
    on external HTTP requests (only fetches if the cache file is completely missing).
    """
    _ = cacheMtime
    return loadSeasonsCalendar(allowNetworkRefresh=not seasonsCachePath.exists(), maxAgeSeconds=86400)


from utils.timezone_helper import (
    formatLocalDailyResetTime,
    formatLocalDateRange,
    formatLocalDateTime,
    toUserLocal,
)


def formatEventWindowText(startUTC: datetime, endUTC: datetime) -> str:
    """Formats start/end dates concisely in the visitor's local 24-hour timezone."""
    return formatLocalDateRange(startUTC, endUTC, includeYear=True, includeTime=True)


def formatMonthBucket(startUTC: datetime) -> str:
    localDT = toUserLocal(startUTC) or startUTC
    return localDT.strftime("%b %Y")


def buildICSFilename(eventObj: dict) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", eventObj["title"].lower()).strip("-") or "event"
    return f"fo76-{eventObj['start_date']}-{slug}.ics"


def renderHighlightCard(eventObj: dict, isLive: bool) -> None:
    """Renders a compact highlight card for the Active Now or Starting Next strip."""
    iconEmoji, categoryTag, shortDesc = getEventVisualMeta(eventObj["title"])
    statusPill = (
        buildPillHTML("● LIVE NOW", "completed")
        if isLive
        else buildPillHTML("UPCOMING", "currency")
    )
    catPill = buildPillHTML(categoryTag, "platform")
    windowText = formatEventWindowText(eventObj["startUTC"], eventObj["endUTC"])
    timingLabel = (
        f"Ends in <strong>{escape(eventObj['countdownText'])}</strong>"
        if isLive
        else f"Starts in <strong>{escape(eventObj['countdownText'])}</strong>"
    )
    timingColor = "#52ee8d" if isLive else "#f6d57a"

    with st.container(border=True):
        st.markdown(
            f"<div class='m76-event-badges'>{statusPill} {catPill}</div>"
            f"<div class='m76-event-title'>{iconEmoji} {escape(eventObj['title'])}</div>"
            f"<div class='m76-event-desc'>{escape(shortDesc)}</div>"
            f"<div class='m76-event-dates'>{escape(windowText)}</div>"
            f"<div class='m76-event-countdown' style='color:{timingColor};'>{timingLabel}</div>",
            unsafe_allow_html=True,
        )


# --- Page Entry ---
nowUTC = datetime.now(timezone.utc)
dailyResetLocalLabel = formatLocalDailyResetTime(nowUTC)
renderPageHeading(
    "events",
    "Seasons & Community Events",
    f"Live Fallout 76 Season overview and official Community Calendar synced daily from Bethesda. "
    f"All in-game events start and end at {dailyResetLocalLabel}.",
)

seasonsCacheMtime = seasonsCachePath.stat().st_mtime if seasonsCachePath.exists() else 0.0
calendarData = getCachedSeasonsCalendar(seasonsCacheMtime)
seasonInfo = calendarData.get("season") or {}
rawEvents = calendarData.get("events") or []
fetchedAtRaw = calendarData.get("fetched_at")

classifiedEvents = [classifyEventWindow(ev, nowUTC=nowUTC) for ev in rawEvents]

# --- 1. Active Season Hero Card ---
with st.container(border=True):
    colSeasonInfo, colSeasonAction = st.columns([3.6, 1.4], vertical_alignment="center")
    with colSeasonInfo:
        seasonTitle = seasonInfo.get("title") or "Fallout 76 Current Season"
        seasonDesc = (
            seasonInfo.get("description")
            or "Official Fallout 76 seasonal rewards and upcoming community event schedule."
        )
        seasonNum = seasonInfo.get("season_number")
        seasonPillLabel = f"★ ACTIVE SEASON • S{seasonNum}" if seasonNum else "★ ACTIVE SEASON"
        seasonPill = buildPillHTML(seasonPillLabel, "bundle")
        st.markdown(
            f"<div class='m76-event-badges'>{seasonPill}</div>"
            f"<div class='m76-season-heading'>{escape(seasonTitle)}</div>"
            f"<div class='m76-season-blurb'>{escape(seasonDesc)}</div>",
            unsafe_allow_html=True,
        )
    with colSeasonAction:
        st.link_button(
            "🔗 Official Seasons Page",
            seasonInfo.get("official_url") or bethesdaSeasonsURL,
            type="primary",
            width="stretch",
        )
        if fetchedAtRaw:
            syncedLabel = formatLocalDateTime(fetchedAtRaw, fmt="%Y-%m-%d %H:%M", includeTZ=True)
            st.caption(f"Last synced: {syncedLabel}")
        else:
            st.caption("Waiting for initial calendar sync.")

if not classifiedEvents:
    st.info(
        "No Community Calendar events are cached yet. Run "
        "`python -m collectors.sync_seasons_calendar` to sync the latest schedule from Bethesda."
    )
    st.stop()

# --- 2. Live Now & Starting Next Highlights ---
activeEvents = [ev for ev in classifiedEvents if ev["state"] == "active"]
upcomingEvents = [ev for ev in classifiedEvents if ev["state"] == "upcoming"]

if activeEvents:
    st.subheader("🟢 Active Right Now")
    liveCols = st.columns(min(len(activeEvents), 3))
    for idx, liveEv in enumerate(activeEvents):
        with liveCols[idx % len(liveCols)]:
            renderHighlightCard(liveEv, isLive=True)

if upcomingEvents:
    nextStartDate = upcomingEvents[0]["start_date"]
    startingNextEvents = [ev for ev in upcomingEvents if ev["start_date"] == nextStartDate]
    st.subheader("⏳ Starting Next")
    nextCols = st.columns(min(len(startingNextEvents), 3))
    for idx, nextEv in enumerate(startingNextEvents):
        with nextCols[idx % len(nextCols)]:
            renderHighlightCard(nextEv, isLive=False)

st.divider()

# --- 3. Interactive Community Calendar ---
st.subheader("📅 Community Calendar")

# Preserve chronological order of unique month buckets present in the synced schedule
monthBuckets: list[str] = []
for ev in classifiedEvents:
    bucketLabel = formatMonthBucket(ev["startUTC"])
    if bucketLabel not in monthBuckets:
        monthBuckets.append(bucketLabel)

scopeOptions = ["All Upcoming"] + monthBuckets
selectedScope = (
    st.segmented_control(
        "Calendar Month",
        options=scopeOptions,
        default="All Upcoming",
        key="eventsMonthScope",
        label_visibility="collapsed",
    )
    or "All Upcoming"
)

eventTypeOptions = ["All Events"] + sorted({ev["title"] for ev in classifiedEvents})

curEventType = st.session_state.get("eventsTypeFilter", "All Events")
curShowConcluded = bool(st.session_state.get("eventsShowConcluded", False))
filterTags: list[str] = []
if curEventType != "All Events":
    filterTags.append(curEventType)
if curShowConcluded:
    filterTags.append("Including Concluded")

expanderSummary = (
    f"🎛️ Filters ({len(filterTags)} active)  •  {' • '.join(filterTags)}"
    if filterTags
    else "🎛️ Filters  •  All Events"
)

with st.expander(
    expanderSummary,
    expanded=not isMobileRequest(),
    key="eventsFiltersExpander",
):
    colEventType, colConcluded = st.columns([2.2, 1.2], vertical_alignment="bottom")
    with colEventType:
        selectedEventType = st.selectbox(
            "Event Type",
            options=eventTypeOptions,
            key="eventsTypeFilter",
        )
    with colConcluded:
        showConcluded = st.checkbox(
            "Show concluded events",
            value=False,
            key="eventsShowConcluded",
        )

# Apply selected filters
visibleEvents: list[dict] = []
hiddenConcludedCount = 0
for ev in classifiedEvents:
    if selectedEventType != "All Events" and ev["title"] != selectedEventType:
        continue

    if selectedScope == "All Upcoming":
        if ev["state"] == "concluded":
            hiddenConcludedCount += 1
            if not showConcluded:
                continue
    else:
        evStartMonth = formatMonthBucket(ev["startUTC"])
        evEndMonth = formatMonthBucket(ev["endUTC"])
        # Keep cross-month events visible in both months they span (e.g. Dec 31 – Jan 4)
        if selectedScope not in (evStartMonth, evEndMonth):
            continue
        if ev["state"] == "concluded":
            hiddenConcludedCount += 1
            if not showConcluded:
                continue

    visibleEvents.append(ev)

if not visibleEvents:
    if hiddenConcludedCount > 0 and not showConcluded:
        st.info(
            f"All **{hiddenConcludedCount}** matching event(s) in **{selectedScope}** have concluded. "
            "Enable **Show concluded events** above to view past dates."
        )
    else:
        st.warning("No calendar events match your current filter.")
else:
    captionNote = f"Showing **{len(visibleEvents)}** event(s)"
    if hiddenConcludedCount > 0 and not showConcluded:
        captionNote += f" • *{hiddenConcludedCount} concluded event(s) hidden*"
    st.caption(captionNote)

    for idx, ev in enumerate(visibleEvents):
        iconEmoji, categoryTag, shortDesc = getEventVisualMeta(ev["title"])
        if ev["state"] == "active":
            statePill = buildPillHTML("● LIVE NOW", "completed")
            countdownHTML = (
                f"<span class='m76-event-countdown-inline' style='color:#52ee8d;'>"
                f"Ends in {escape(ev['countdownText'])}</span>"
            )
        elif ev["state"] == "upcoming":
            statePill = buildPillHTML("UPCOMING", "currency")
            countdownHTML = (
                f"<span class='m76-event-countdown-inline' style='color:#f6d57a;'>"
                f"Starts in {escape(ev['countdownText'])}</span>"
            )
        else:
            statePill = buildPillHTML("CONCLUDED", "platform")
            countdownHTML = ""

        catPill = buildPillHTML(categoryTag, "platform")
        windowText = formatEventWindowText(ev["startUTC"], ev["endUTC"])
        rowFadeClass = " m76-item-done" if ev["state"] == "concluded" else ""

        with st.container(border=True):
            colDetails, colDownload = st.columns([5.2, 1.15], vertical_alignment="center")
            with colDetails:
                st.markdown(
                    f"<div class='{rowFadeClass.strip()}'>"
                    f"<div class='m76-event-badges'>{statePill} {catPill}</div>"
                    f"<div class='m76-event-title'>{iconEmoji} {escape(ev['title'])}</div>"
                    f"<div class='m76-event-dates'>{escape(windowText)}"
                    f"{(' &nbsp;•&nbsp; ' + countdownHTML) if countdownHTML else ''}</div>"
                    f"<div class='m76-event-desc'>{escape(shortDesc)}</div>"
                    f"</div>",
                    unsafe_allow_html=True,
                )
            with colDownload:
                st.download_button(
                    "📅 .ics",
                    data=buildEventICS(ev),
                    file_name=buildICSFilename(ev),
                    mime="text/calendar",
                    help=f"Download calendar invite (.ics) aligned to {dailyResetLocalLabel}",
                    width="stretch",
                    key=f"btnICS_{ev['start_date']}_{ev['end_date']}_{idx}",
                )
