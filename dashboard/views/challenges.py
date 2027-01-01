"""
Daily & Weekly Fallout 76 S.C.O.R.E. Challenges Page (/challenges).

Features:
- Live Daily (12:00 PM ET) and Weekly (Tue 12:00 PM ET) reset countdowns + Daily Ops strip.
- Auto-resetting updating banner whenever reset has passed and today's list is pending upstream.
- 100% browser-local auto-resetting checklist stored in localStorage keyed by reset cycle ID.
- Pure-Python smart intent & entity detector making mappable challenges clickable to update
  the embedded interactive Appalachia map with glowing spawn circles and Top 5 fastest spots.
"""

from __future__ import annotations

from datetime import datetime, timezone
from html import escape
import json
from pathlib import Path
import secrets

import streamlit as st

from collectors.sync_challenges import (
    challengesCachePath,
    getDailyResetWindow,
    getWeeklyResetWindow,
)
from dashboard.auth import getActiveThemeKey
from dashboard.icons import renderPageHeading
from dashboard.map_component import renderAppalachiaMap
from dashboard.theme import buildPillHTML, isMobileRequest, resolveThemeTokens
from dashboard.views.lifetime_challenges_panel import renderLifetimeChallengesTab
from database.map_spawns_db import MapSpawnsDB
from utils.challenge_detector import analyzeChallenge
from utils.minerva_schedule import formatDurationCountdown
from utils.timezone_helper import formatLocalTimeOnly, formatLocalWeekdayTime


activeThemeKey = getActiveThemeKey()
themeTokens = resolveThemeTokens(activeThemeKey)
isMobile = isMobileRequest()
checklistStorageKey = "terminal76_challenges_checklist_v1"

# Tiny browser localStorage bridge so ticked challenges persist across refreshes and auto-reset per cycle
challengeChecklistBridgeJS = f"""
export default function(component) {{
    const {{ data, setTriggerValue }} = component;
    if (!data) return;
    const keyName = {json.dumps(checklistStorageKey)};

    if (data.writeNonce && window.__t76LastChalWrite !== data.writeNonce) {{
        window.__t76LastChalWrite = data.writeNonce;
        try {{
            window.localStorage.setItem(keyName, data.payload || "{{}}");
        }} catch (_err) {{}}
        return;
    }}

    if (data.readNonce && window.__t76LastChalRead !== data.readNonce) {{
        window.__t76LastChalRead = data.readNonce;
        let rawVal = "";
        try {{
            rawVal = window.localStorage.getItem(keyName) || "";
        }} catch (_err) {{}}
        // Only trigger a Streamlit hydration rerun when saved ticks exist for the active cycle
        // so first-time and post-reset visits avoid a redundant second render & layout shift.
        if (!rawVal) return;
        try {{
            const parsed = JSON.parse(rawVal);
            const hasDaily =
                parsed &&
                parsed.dailyCycleID === data.dailyCycleID &&
                Array.isArray(parsed.dailyDone) &&
                parsed.dailyDone.length > 0;
            const hasWeekly =
                parsed &&
                parsed.weeklyCycleID === data.weeklyCycleID &&
                Array.isArray(parsed.weeklyDone) &&
                parsed.weeklyDone.length > 0;
            if (!hasDaily && !hasWeekly) return;
        }} catch (_err) {{
            return;
        }}
        setTriggerValue("loadedChecklist", {{ nonce: data.readNonce, rawJSON: rawVal }});
    }}
}}
"""

challengeChecklistBridge = st.components.v2.component(
    "terminal76_challenge_checklist",
    js=challengeChecklistBridgeJS,
)


@st.cache_resource
def getMapSpawnsDB() -> MapSpawnsDB:
    return MapSpawnsDB()


@st.cache_data(ttl=300)
def getCachedEntityCatalog() -> list[dict]:
    db = getMapSpawnsDB()
    if not db.isAvailable():
        return []
    return db.searchEntities(query="", category="All", limit=500)


@st.cache_data(ttl=60)
def loadCachedChallengesPayload(cachePathStr: str, mtimeKey: float) -> dict:
    """Reads data/challenges.json cleanly (invalidated immediately when file mtime changes)."""
    _ = mtimeKey
    p = Path(cachePathStr)
    if not p.exists():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def _syncChecklistWithBrowser(dailyCycleID: str, weeklyCycleID: str) -> tuple[set[str], set[str]]:
    """
    Hydrates ticked daily/weekly challenge IDs from browser localStorage and discards any
    stale cycle IDs automatically when 12:00 PM ET (or Tuesday weekly reset) rolls over.
    """
    if "chalChecklistState" not in st.session_state:
        st.session_state["chalChecklistState"] = {
            "dailyCycleID": dailyCycleID,
            "weeklyCycleID": weeklyCycleID,
            "dailyDone": set(),
            "weeklyDone": set(),
            "hydrated": False,
            "readNonce": secrets.token_hex(6),
            "pendingWrite": None,
        }

    stObj = st.session_state["chalChecklistState"]
    # Auto-reset immediately in memory if the active reset cycle rolled over mid-session
    if stObj["dailyCycleID"] != dailyCycleID:
        stObj["dailyCycleID"] = dailyCycleID
        stObj["dailyDone"] = set()
    if stObj["weeklyCycleID"] != weeklyCycleID:
        stObj["weeklyCycleID"] = weeklyCycleID
        stObj["weeklyDone"] = set()

    bridgePayload: dict = {}
    if stObj.get("pendingWrite"):
        bridgePayload = stObj.pop("pendingWrite")
    elif not stObj.get("hydrated"):
        bridgePayload = {
            "readNonce": stObj["readNonce"],
            "dailyCycleID": dailyCycleID,
            "weeklyCycleID": weeklyCycleID,
        }

    compRes = challengeChecklistBridge(
        data=bridgePayload,
        key="t76ChallengeChecklistBridge",
        on_loadedChecklist_change=lambda: None,
    )
    loadedEvent = getattr(compRes, "loadedChecklist", None) if compRes else None
    if (
        isinstance(loadedEvent, dict)
        and loadedEvent.get("nonce") == stObj["readNonce"]
        and not stObj.get("hydrated")
    ):
        stObj["hydrated"] = True
        rawStr = str(loadedEvent.get("rawJSON") or "").strip()
        if rawStr:
            try:
                parsed = json.loads(rawStr)
                if parsed.get("dailyCycleID") == dailyCycleID:
                    stObj["dailyDone"] = set(parsed.get("dailyDone") or [])
                if parsed.get("weeklyCycleID") == weeklyCycleID:
                    stObj["weeklyDone"] = set(parsed.get("weeklyDone") or [])
            except (ValueError, TypeError):
                pass

    return stObj["dailyDone"], stObj["weeklyDone"]


def _queueChecklistWrite(dailyCycleID: str, weeklyCycleID: str, dailyDone: set[str], weeklyDone: set[str]) -> None:
    stObj = st.session_state["chalChecklistState"]
    stObj["hydrated"] = True
    stObj["dailyDone"] = dailyDone
    stObj["weeklyDone"] = weeklyDone
    serialized = json.dumps(
        {
            "dailyCycleID": dailyCycleID,
            "weeklyCycleID": weeklyCycleID,
            "dailyDone": sorted(dailyDone),
            "weeklyDone": sorted(weeklyDone),
        }
    )
    stObj["pendingWrite"] = {
        "writeNonce": secrets.token_hex(6),
        "payload": serialized,
    }


def _resolveMarkersAndTopSpots(analysis: dict, db: MapSpawnsDB) -> tuple[list[dict], list[dict]]:
    """Queries data/appalachia_spawns.db for the selected challenge and builds Leaflet markers + Top 5 spots."""
    if not analysis.get("isMappable") or not db.isAvailable():
        return [], []

    markers: list[dict] = []
    topSpots: list[dict] = []

    if analysis["matchMode"] == "region_pois":
        for idx, poiName in enumerate(analysis.get("regionPOIs") or []):
            loc = db.getLocationByLabel(poiName)
            if not loc:
                continue
            markers.append(
                {
                    "id": f"reg_{loc['id']}",
                    "label": loc["label"],
                    "pixelX": float(loc["pixel_x"]),
                    "pixelY": float(loc["pixel_y"]),
                    "count": 10,
                    "radiusPx": 22,
                    "category": "Region Hotspot",
                    "subtitle": f"{analysis['targetLabel']} • High-density enemy location",
                    "badge": "HOTSPOT",
                    "color": themeTokens["accent"],
                }
            )
            topSpots.append(
                {
                    "id": f"reg_{loc['id']}",
                    "title": loc["label"],
                    "detail": "High-density regional enemy hotspot",
                    "pixelX": float(loc["pixel_x"]),
                    "pixelY": float(loc["pixel_y"]),
                    "isInterior": False,
                }
            )
        return markers, topSpots[:6]

    entRows = db.getEntitiesBySlugs(analysis.get("targetSlugs") or [])
    if not entRows:
        return [], []

    entIDs = [int(e["id"]) for e in entRows]
    clusters = db.getClustersForEntities(
        entIDs,
        guaranteedOnly=False,
        includeInteriors=bool(analysis.get("includeInteriors", True)),
        maxClusters=80,
    )

    for c in clusters:
        isInt = bool(c.get("is_interior"))
        spawnCnt = int(c.get("spawn_count") or 1)
        guarCnt = int(c.get("guaranteed_count") or 0)
        maxChance = float(c.get("max_chance") or 1.0)
        poiLabel = str(c.get("nearest_poi") or c.get("space_name") or "Appalachia")
        entName = str(c.get("entity_name") or analysis["targetLabel"])
        entCat = str(c.get("entity_category") or "")

        unitTxt = f"~{spawnCnt:,} scrap yield" if entCat == "Scrap Component" else f"{spawnCnt:,} {'spawn' if spawnCnt == 1 else 'spawns'}"
        chanceTxt = f"{guarCnt:,} guaranteed" if guarCnt > 0 else f"Up to {int(round(maxChance * 100))}% chance"
        locTxt = f"Interior ({c['space_name']})" if isInt else f"Near {poiLabel}"

        markers.append(
            {
                "id": f"ccl_{c['id']}",
                "label": poiLabel,
                "pixelX": float(c["pixel_x"]),
                "pixelY": float(c["pixel_y"]),
                "count": spawnCnt,
                "category": "Minerva Camp" if isInt else entCat,
                "subtitle": f"{entName}: {unitTxt} ({chanceTxt}) • {locTxt}",
                "badge": "INTERIOR" if isInt else ("GUARANTEED" if guarCnt > 0 else "CHANCE"),
                "color": themeTokens["wtsColor"] if isInt else themeTokens["accent"],
            }
        )

    for c in clusters[:6]:
        isInt = bool(c.get("is_interior"))
        poiLabel = str(c.get("nearest_poi") or c.get("space_name") or "Appalachia")
        entCat = str(c.get("entity_category") or "")
        spawnCnt = int(c.get("spawn_count") or 1)
        topSpots.append(
            {
                "id": f"ccl_{c['id']}",
                "title": poiLabel,
                "detail": (
                    f"{spawnCnt:,} {'yield' if entCat == 'Scrap Component' else 'spawns'} • "
                    + ("Interior" if isInt else "Exterior")
                    + f" • {c.get('entity_name', '')}"
                ),
                "pixelX": float(c["pixel_x"]),
                "pixelY": float(c["pixel_y"]),
                "isInterior": isInt,
            }
        )
    return markers, topSpots


def _renderDailyWeeklyChallengesTab(db: MapSpawnsDB, entityCatalog: list[dict]) -> None:
    nowUTC = datetime.now(timezone.utc)
    dailyWin = getDailyResetWindow(nowUTC)
    weeklyWin = getWeeklyResetWindow(nowUTC)
    dailyCountdown = formatDurationCountdown(dailyWin["nextResetUTC"] - nowUTC)
    weeklyCountdown = formatDurationCountdown(weeklyWin["nextResetUTC"] - nowUTC)
    dailyResetLocal = formatLocalTimeOnly(dailyWin["nextResetUTC"], includeTZ=True)
    weeklyResetLocal = formatLocalWeekdayTime(weeklyWin["nextResetUTC"], includeTZ=True)

    cacheMtime = challengesCachePath.stat().st_mtime if challengesCachePath.exists() else 0.0
    chalData = loadCachedChallengesPayload(str(challengesCachePath), cacheMtime)

    # Determine live freshness strictly against the current 12:00 PM ET reset windows
    isDailyCurrent = (
        chalData.get("daily_cycle_id") == dailyWin["cycleID"]
        and chalData.get("daily_status") == "CURRENT"
        and bool(chalData.get("daily"))
    )
    isWeeklyCurrent = (
        chalData.get("weekly_cycle_id") == weeklyWin["cycleID"]
        and chalData.get("weekly_status") == "CURRENT"
        and bool(chalData.get("weekly"))
    )

    dailyItems = chalData.get("daily") or [] if isDailyCurrent else []
    weeklyItems = (
        [w for w in (chalData.get("weekly") or []) if not w.get("is_repeatable")]
        if isWeeklyCurrent
        else []
    )
    dailyOpsInfo = chalData.get("daily_ops") if isDailyCurrent else None

    dailyDoneSet, weeklyDoneSet = _syncChecklistWithBrowser(dailyWin["cycleID"], weeklyWin["cycleID"])

    # --- Top Status Hero: Daily Reset, Weekly Reset, and Today's Daily Ops ---
    with st.container(border=True):
        colDReset, colWReset, colOps = st.columns([1.15, 1.15, 1.7], vertical_alignment="center")
        with colDReset:
            st.metric(
                f"Daily Reset ({dailyResetLocal})",
                f"In {dailyCountdown}",
                help=f"Active cycle {dailyWin['cycleID']} • Resets every day at {dailyResetLocal} (12:00 PM US Eastern).",
            )
        with colWReset:
            st.metric(
                f"Weekly Reset ({weeklyResetLocal})",
                f"In {weeklyCountdown}",
                help=f"Active cycle {weeklyWin['cycleID']} • Resets every week at {weeklyResetLocal} (Tue 12:00 PM US Eastern).",
            )
        with colOps:
            if dailyOpsInfo and (dailyOpsInfo.get("mode") or dailyOpsInfo.get("location")):
                mutsText = ", ".join(dailyOpsInfo.get("mutations") or []) or "N/A"
                st.markdown(
                    f"<div style='margin-bottom:0.3rem;'>{buildPillHTML('DAILY OPS', 'wtb')} "
                    f"<strong>{escape(dailyOpsInfo.get('mode') or 'Daily Op')}</strong> • "
                    f"{escape(dailyOpsInfo.get('location') or 'N/A')}</div>"
                    f"<div style='font-size:0.86rem; opacity:0.84;'>"
                    f"<strong>Faction:</strong> {escape(dailyOpsInfo.get('enemy_faction') or 'N/A')} • "
                    f"<strong>Mutations:</strong> {escape(mutsText)}</div>",
                    unsafe_allow_html=True,
                )
            else:
                st.markdown(
                    f"<div style='margin-bottom:0.25rem;'>{buildPillHTML('DAILY OPS', 'platform')}</div>"
                    f"<div style='font-size:0.86rem; opacity:0.78;'>Awaiting today's Daily Ops update after {escape(dailyResetLocal)} reset.</div>",
                    unsafe_allow_html=True,
                )

    # Analyze all live challenges once (fast in-memory pass, <2ms total)

    analyzedDaily = [
        {"item": item, "analysis": analyzeChallenge(item, db, entityCatalog=entityCatalog)}
        for item in dailyItems
    ]
    analyzedWeekly = [
        {"item": item, "analysis": analyzeChallenge(item, db, entityCatalog=entityCatalog)}
        for item in weeklyItems
    ]

    # Tab switcher: Daily vs Weekly (using segmented_control so the embedded map updates cleanly beside either list)
    dailyDoneCount = sum(1 for x in dailyItems if x["id"] in dailyDoneSet)
    weeklyDoneCount = sum(1 for x in weeklyItems if x["id"] in weeklyDoneSet)
    dailyTabLabel = f"Daily ({dailyDoneCount}/{len(dailyItems)})" if isDailyCurrent else "Daily (Updating...)"
    weeklyTabLabel = f"Weekly ({weeklyDoneCount}/{len(weeklyItems)})" if isWeeklyCurrent else "Weekly (Updating...)"

    colTabCtrl, colHideDone = st.columns([2.2, 1.2], vertical_alignment="bottom")
    with colTabCtrl:
        activeBucket = st.segmented_control(
            "Challenge List",
            options=["daily", "weekly"],
            default="daily",
            format_func=lambda v: dailyTabLabel if v == "daily" else weeklyTabLabel,
            key="chalActiveBucketSeg",
        ) or "daily"
    with colHideDone:
        hideCompleted = st.toggle(
            "Hide Completed",
            value=False,
            help=f"Hide challenges you have ticked off (saved locally in this browser; auto-resets at {dailyResetLocal})",
            key="chalHideDoneToggle",
        )

    isCurrentBucketReady = isDailyCurrent if activeBucket == "daily" else isWeeklyCurrent
    activeAnalyzedList = analyzedDaily if activeBucket == "daily" else analyzedWeekly
    activeDoneSet = dailyDoneSet if activeBucket == "daily" else weeklyDoneSet
    activeCycleID = dailyWin["cycleID"] if activeBucket == "daily" else weeklyWin["cycleID"]

    # Ensure a valid mappable challenge is selected by default so the embedded map loads alive
    selectedChalID = st.session_state.get("chalSelectedMapID")
    allMappableByID = {
        entry["item"]["id"]: entry
        for entry in (analyzedDaily + analyzedWeekly)
        if entry["analysis"]["isMappable"]
    }
    bucketMappableIDs = [
        entry["item"]["id"]
        for entry in activeAnalyzedList
        if entry["analysis"]["isMappable"]
    ]

    if selectedChalID not in bucketMappableIDs:
        selectedChalID = bucketMappableIDs[0] if bucketMappableIDs else None
        st.session_state["chalSelectedMapID"] = selectedChalID
        st.session_state.pop("chalMapFocusPixel", None)

    selectedEntry = allMappableByID.get(selectedChalID) if selectedChalID else None

    # ==============================================================================
    # MAIN SPLIT LAYOUT: CHALLENGE CHECKLIST (LEFT) + LIVE EMBEDDED MAP (RIGHT)
    # ==============================================================================
    if isMobile:
        colListHost = st.container()
        colMapHost = st.container()
    else:
        colListHost, colMapHost = st.columns([1.3, 1.5], vertical_alignment="top")

    with colListHost:
        if not isCurrentBucketReady:
            resetKind = "Daily" if activeBucket == "daily" else "Weekly"
            resetTimeLabel = dailyResetLocal if activeBucket == "daily" else weeklyResetLocal
            with st.container(border=True):
                st.markdown(
                    f"<div style='margin-bottom:0.45rem;'>{buildPillHTML('UPDATING NEW LIST', 'partial')}</div>"
                    f"<div style='font-size:1.12rem; font-weight:700; margin-bottom:0.35rem;'>"
                    f"{resetKind} Challenges Just Reset ({escape(resetTimeLabel)})</div>"
                    f"<div style='opacity:0.86; font-size:0.92rem; line-height:1.45;'>"
                    f"The new {resetKind.lower()} S.C.O.R.E. list for <strong>{escape(activeCycleID)}</strong> is currently being "
                    f"updated from our community feeds (<code>snooptodd</code> on Lemmy &amp; r/fo76). "
                    f"This page refreshes automatically as soon as the new list is published, usually within 5 to 30 minutes after reset.</div>",
                    unsafe_allow_html=True,
                )
        else:
            shownEntries = [
                entry
                for entry in activeAnalyzedList
                if not (hideCompleted and entry["item"]["id"] in activeDoneSet)
            ]
            if not shownEntries:
                st.success("All challenges in this list are ticked off! Toggle **Hide Completed** off to review them.")
            else:
                for entry in shownEntries:
                    cItem = entry["item"]
                    cAnal = entry["analysis"]
                    cID = cItem["id"]
                    isDone = cID in activeDoneSet
                    isSelectedOnMap = cID == selectedChalID

                    pills: list[str] = [buildPillHTML(cAnal["actionLabel"], cAnal["actionVariant"])]
                    if cItem.get("is_fallout_1st"):
                        pills.append(buildPillHTML("1ST", "currency"))
                    if cItem.get("is_gold_star"):
                        pills.append(buildPillHTML("GOLD STAR", "bundle"))
                    if cItem.get("is_repeatable"):
                        pills.append(buildPillHTML("REPEATABLE", "wtb"))
                    if cItem.get("score"):
                        pills.append(buildPillHTML(f"{int(cItem['score']):,} SCORE", "platform"))

                    countSuffix = f" (x{int(cItem['count']):,})" if cItem.get("count") else ""
                    titleStyle = "text-decoration:line-through; opacity:0.55;" if isDone else ""

                    with st.container(border=True):
                        cChkCol, cTxtCol, cBtnCol = st.columns([0.28, 2.35, 0.92], vertical_alignment="center")
                        with cChkCol:
                            newChecked = st.checkbox(
                                "Done",
                                value=isDone,
                                label_visibility="collapsed",
                                key=f"chkChal_{activeCycleID}_{cID}",
                            )
                            if newChecked != isDone:
                                nextDaily = set(dailyDoneSet)
                                nextWeekly = set(weeklyDoneSet)
                                targetSet = nextDaily if activeBucket == "daily" else nextWeekly
                                if newChecked:
                                    targetSet.add(cID)
                                else:
                                    targetSet.discard(cID)
                                _queueChecklistWrite(dailyWin["cycleID"], weeklyWin["cycleID"], nextDaily, nextWeekly)
                                st.rerun()

                        with cTxtCol:
                            targetSubHTML = (
                                f"<div style='font-size:0.78rem; opacity:0.76; margin-top:0.2rem;'>"
                                f"Target: <strong>{escape(cAnal['targetLabel'])}</strong></div>"
                                if cAnal["isMappable"]
                                else ""
                            )
                            st.markdown(
                                f"<div style='margin-bottom:0.22rem; display:flex; flex-wrap:wrap; gap:0.25rem;'>"
                                f"{' '.join(pills)}</div>"
                                f"<div style='font-size:0.98rem; font-weight:700; {titleStyle}'>"
                                f"{escape(cItem['text'])}{escape(countSuffix)}</div>"
                                f"{targetSubHTML}",
                                unsafe_allow_html=True,
                            )

                        with cBtnCol:
                            if cAnal["isMappable"]:
                                if st.button(
                                    "📍 Showing" if isSelectedOnMap else "🗺️ Map",
                                    type="primary" if isSelectedOnMap else "secondary",
                                    width="stretch",
                                    help=f"Highlight {cAnal['targetLabel']} spawn circles on the map",
                                    key=f"btnMapChal_{cID}",
                                ):
                                    st.session_state["chalSelectedMapID"] = cID
                                    st.session_state.pop("chalMapFocusPixel", None)
                                    st.rerun()
                            else:
                                st.markdown(
                                    "<div style='text-align:center; font-size:0.74rem; opacity:0.55;'>No map pin</div>",
                                    unsafe_allow_html=True,
                                )

            # Source attribution footer under the active list
            srcName = chalData.get("daily_source_name" if activeBucket == "daily" else "weekly_source_name") or ""
            srcURL = chalData.get("daily_source_url" if activeBucket == "daily" else "weekly_source_url") or ""
            if srcName and srcURL:
                st.caption(
                    f"List synced from [{srcName}]({srcURL}) • Checklist ticks are saved locally in your browser and auto-reset at {dailyResetLocal}."
                )

    with colMapHost:
        with st.container(border=True):
            if selectedEntry is not None:
                selItem = selectedEntry["item"]
                selAnal = selectedEntry["analysis"]
                mapMarkers, topSpots = _resolveMarkersAndTopSpots(selAnal, db)

                colMapTitle, colOpenFull = st.columns([2.4, 1.0], vertical_alignment="center")
                with colMapTitle:
                    st.markdown(f"#### 🗺️ {escape(selAnal['targetLabel'])}")
                    st.caption(f"For challenge: **{selItem['text']}** ({len(mapMarkers)} spawn circle(s) shown)")
                with colOpenFull:
                    mapExplorerPage = st.session_state.get("mapExplorerPage")
                    firstSlug = (selAnal.get("targetSlugs") or [""])[0]
                    if mapExplorerPage is not None and firstSlug:
                        if st.button("Full Map ↗", width="stretch", key="btnChalOpenFullMap"):
                            st.session_state["mapDeepLinkRequest"] = {"entity": firstSlug}
                            st.switch_page(mapExplorerPage)

                if selAnal.get("tip"):
                    st.info(selAnal["tip"], icon="💡")

                chalFocusPixel = st.session_state.get("chalMapFocusPixel")
                chalFocusNonce = st.session_state.get("chalMapFocusNonce", "")

                renderAppalachiaMap(
                    mapMarkers,
                    mapHeightPx=420 if isMobile else 520,
                    defaultStyle="classic",
                    centerPixel=chalFocusPixel,
                    initialZoom=0.0 if chalFocusPixel is not None else None,
                    focusNonce=chalFocusNonce,
                    showGridOverlay=False,
                    themeKey=activeThemeKey,
                    componentKey="t76ChallengesEmbeddedMap",
                )

                if topSpots:
                    st.markdown("**Top Fastest Spots** *(click to zoom)*")
                    spotCols = st.columns(2 if not isMobile else 1)
                    for sIdx, spot in enumerate(topSpots):
                        with spotCols[sIdx % len(spotCols)]:
                            iconStr = "🏢" if spot["isInterior"] else "📍"
                            if st.button(
                                f"#{sIdx + 1} {iconStr} {spot['title']}",
                                help=spot["detail"],
                                width="stretch",
                                key=f"btnChalSpotZoom_{selectedChalID}_{spot['id']}_{sIdx}",
                            ):
                                st.session_state["chalMapFocusPixel"] = (spot["pixelX"], spot["pixelY"])
                                st.session_state["chalMapFocusNonce"] = f"cs_{spot['id']}_{sIdx}"
                                st.rerun()
                            st.markdown(
                                f"<div style='font-size:0.75rem; opacity:0.74; margin:-0.55rem 0 0.4rem 0.2rem;'>"
                                f"{escape(spot['detail'])}</div>",
                                unsafe_allow_html=True,
                            )
            else:
                st.markdown("#### 🗺️ Interactive Challenge Map")
                st.caption("Select any mappable challenge on the left to highlight spawn circles across Appalachia.")
                renderAppalachiaMap(
                    [],
                    mapHeightPx=400 if isMobile else 500,
                    defaultStyle="classic",
                    themeKey=activeThemeKey,
                    componentKey="t76ChallengesEmbeddedMapEmpty",
                )


# ==============================================================================
# PAGE HEADER & TOP-LEVEL MODE SWITCHER (DAILY & WEEKLY | LIFETIME TRACKER)
# ==============================================================================
renderPageHeading(
    "challenges",
    "Fallout 76 Challenges",
    "Daily & Weekly S.C.O.R.E. checklists plus Lifetime & Scouts progress tracking with actionable steps and live Appalachia map pins.",
)

db = getMapSpawnsDB()
entityCatalog = getCachedEntityCatalog()

activeChallengeMode = st.segmented_control(
    "Challenge View",
    options=["daily_weekly", "lifetime"],
    default="daily_weekly",
    format_func=lambda v: "Daily & Weekly (S.C.O.R.E.)" if v == "daily_weekly" else "Lifetime Tracker (xScal Import)",
    label_visibility="collapsed",
    key="chalPageMode",
) or "daily_weekly"

if activeChallengeMode == "lifetime":
    renderLifetimeChallengesTab(
        db=db,
        entityCatalog=entityCatalog,
        themeTokens=themeTokens,
        activeThemeKey=activeThemeKey,
        isMobile=isMobile,
    )
else:
    _renderDailyWeeklyChallengesTab(db, entityCatalog)
