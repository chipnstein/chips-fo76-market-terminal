from contextlib import closing
from datetime import datetime, timezone
from html import escape
import json
from pathlib import Path
import sqlite3

import streamlit as st

from dashboard.icons import renderPageHeading
from dashboard.theme import buildPillHTML
from database.builds_db import BuildsDB
from database.kitchen_db import KitchenDB
from database.map_spawns_db import MapSpawnsDB
from collectors.sync_nuke_codes import getNextNukeResetUTC
from utils.maintenance import (
    bethesdaStatusURL,
    bethesdaSupportURL,
    getNextTuesdayPatchWindow,
    loadMaintenanceState,
)
from utils.timezone_helper import (
    formatLocalDailyResetTime,
    formatLocalDateTime,
    formatLocalTimeOnly,
    formatLocalWeekdayTime,
)
from utils.minerva_schedule import formatDurationCountdown

rootDir = Path(__file__).resolve().parent.parent.parent
dataDir = rootDir / "data"


def _formatAgeText(dtObj: datetime | None, nowUTC: datetime) -> str:
    if dtObj is None:
        return "Unknown"
    if dtObj.tzinfo is None:
        dtObj = dtObj.replace(tzinfo=timezone.utc)
    delta = nowUTC - dtObj
    if delta.total_seconds() < 60:
        return "just now"
    return f"{formatDurationCountdown(delta)} ago"


def _readJSONTimestamp(jsonPath: Path, timestampKey: str = "fetched_at") -> tuple[dict | None, datetime | None]:
    if not jsonPath.exists():
        return None, None
    try:
        payload = json.loads(jsonPath.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None, None

    rawTS = payload.get(timestampKey)
    if rawTS:
        try:
            dtObj = datetime.fromisoformat(str(rawTS))
            if dtObj.tzinfo is None:
                dtObj = dtObj.replace(tzinfo=timezone.utc)
            return payload, dtObj.astimezone(timezone.utc)
        except ValueError:
            pass
    mtimeDT = datetime.fromtimestamp(jsonPath.stat().st_mtime, tz=timezone.utc)
    return payload, mtimeDT


def _checkMarketHistoryFeed(nowUTC: datetime) -> dict:
    dbPath = dataDir / "market_history.db"
    if not dbPath.exists():
        return {"name": "Market History Feed", "variant": "cancelled", "badge": "OFFLINE", "detail": "Database file not found."}
    try:
        with closing(sqlite3.connect(f"file:{dbPath}?mode=ro", uri=True, timeout=5.0)) as conn:
            row = conn.execute("SELECT COUNT(*), MAX(created_utc) FROM trades").fetchone()
            totalCount = int(row[0] or 0) if row else 0
            latestRaw = row[1] if row else None
        latestDT = None
        if latestRaw:
            latestDT = datetime.fromisoformat(str(latestRaw).replace("Z", "+00:00"))
            if latestDT.tzinfo is None:
                latestDT = latestDT.replace(tzinfo=timezone.utc)
        ageStr = _formatAgeText(latestDT, nowUTC)
        isStale = latestDT is not None and (nowUTC - latestDT).total_seconds() > 6 * 3600
        return {
            "name": "Market History Feed (Reddit)",
            "variant": "partial" if isStale else "completed",
            "badge": "DELAYED" if isStale else "OPERATIONAL",
            "detail": f"{totalCount:,} indexed records • Latest entry {ageStr}.",
        }
    except (sqlite3.Error, ValueError) as err:
        return {"name": "Market History Feed (Reddit)", "variant": "cancelled", "badge": "DEGRADED", "detail": f"Read check failed: {err}"}


def _checkItemCatalogFeed(nowUTC: datetime) -> dict:
    """Checks the merged Fallout Wiki + FWDekker/fo76-dumps item catalog files."""
    fandomPath = dataDir / "fandom_cache.json"
    supplementPath = dataDir / "game_catalog_supplement.json"

    wikiItems: dict = {}
    suppItems: dict = {}
    timestampsUTC: list[datetime] = []

    if fandomPath.exists():
        try:
            rawWiki = json.loads(fandomPath.read_text(encoding="utf-8"))
            if isinstance(rawWiki, dict):
                wikiItems = rawWiki
            timestampsUTC.append(datetime.fromtimestamp(fandomPath.stat().st_mtime, tz=timezone.utc))
        except (OSError, json.JSONDecodeError) as err:
            return {
                "name": "Item Catalog (Wiki + Game Dumps)",
                "variant": "cancelled",
                "badge": "DEGRADED",
                "detail": f"Failed reading wiki catalog: {err}",
            }

    if supplementPath.exists():
        try:
            rawSupp = json.loads(supplementPath.read_text(encoding="utf-8"))
            if isinstance(rawSupp, dict):
                if isinstance(rawSupp.get("items"), dict):
                    suppItems = rawSupp["items"]
                suppMeta = rawSupp.get("meta") if isinstance(rawSupp.get("meta"), dict) else {}
                syncedRaw = suppMeta.get("synced_at")
                parsedSuppDT = None
                if syncedRaw:
                    try:
                        parsedSuppDT = datetime.fromisoformat(str(syncedRaw).replace("Z", "+00:00"))
                        if parsedSuppDT.tzinfo is None:
                            parsedSuppDT = parsedSuppDT.replace(tzinfo=timezone.utc)
                        parsedSuppDT = parsedSuppDT.astimezone(timezone.utc)
                    except ValueError:
                        parsedSuppDT = None
                timestampsUTC.append(
                    parsedSuppDT or datetime.fromtimestamp(supplementPath.stat().st_mtime, tz=timezone.utc)
                )
        except (OSError, json.JSONDecodeError):
            pass

    if not wikiItems and not suppItems:
        return {
            "name": "Item Catalog (Wiki + Game Dumps)",
            "variant": "partial",
            "badge": "UNCACHED",
            "detail": "Awaiting catalog sync.",
        }

    # Count unique item names across both catalogs so overlapping keys are never double-counted
    mergedCount = len(set(wikiItems.keys()) | set(suppItems.keys()))
    wikiCount = len(wikiItems)
    suppCount = len(suppItems)
    latestDT = max(timestampsUTC) if timestampsUTC else None

    if suppCount > 0:
        detailText = (
            f"{mergedCount:,} items ({wikiCount:,} wiki + {suppCount:,} game dumps) • "
            f"Updated {_formatAgeText(latestDT, nowUTC)}."
        )
    else:
        detailText = (
            f"{wikiCount:,} wiki items (game dumps uncached) • "
            f"Updated {_formatAgeText(latestDT, nowUTC)}."
        )

    return {
        "name": "Item Catalog (Wiki + Game Dumps)",
        "variant": "completed",
        "badge": "OPERATIONAL",
        "detail": detailText,
    }


def _collectFeedHealthCards(nowUTC: datetime) -> list[dict]:
    cards: list[dict] = [_checkMarketHistoryFeed(nowUTC), _checkItemCatalogFeed(nowUTC)]

    nukeData, nukeDT = _readJSONTimestamp(dataDir / "nuke_codes.json", "fetched_at")
    if nukeData:
        hasCodes = all(nukeData.get(silo) for silo in ("alpha", "bravo", "charlie"))
        nukeResetLocal = formatLocalWeekdayTime(getNextNukeResetUTC(nowUTC), includeTZ=True)
        cards.append(
            {
                "name": "Weekly Nuke Codes",
                "variant": "completed" if hasCodes else "partial",
                "badge": "OPERATIONAL" if hasCodes else "PENDING RESET",
                "detail": f"Synced {_formatAgeText(nukeDT, nowUTC)} • Resets {nukeResetLocal}.",
            }
        )
    else:
        cards.append({"name": "Weekly Nuke Codes", "variant": "partial", "badge": "UNCACHED", "detail": "Awaiting next sync."})

    seasonsData, seasonsDT = _readJSONTimestamp(dataDir / "seasons_calendar.json", "fetched_at")
    if seasonsData:
        evCount = len(seasonsData.get("events") or [])
        seasonNum = (seasonsData.get("season") or {}).get("season_number")
        seasonTag = f"Season {seasonNum} • " if seasonNum else ""
        cards.append(
            {
                "name": "Seasons & Community Events",
                "variant": "completed",
                "badge": "OPERATIONAL",
                "detail": f"{seasonTag}{evCount} scheduled events • Synced {_formatAgeText(seasonsDT, nowUTC)}.",
            }
        )
    else:
        cards.append({"name": "Seasons & Community Events", "variant": "partial", "badge": "UNCACHED", "detail": "Awaiting next daily sync."})

    shopData, shopDT = _readJSONTimestamp(dataDir / "atomic_shop.json", "fetched_at")
    if shopData:
        wkCount = len(shopData.get("weeks") or [])
        cards.append(
            {
                "name": "Atomic Shop Schedule",
                "variant": "completed",
                "badge": "OPERATIONAL",
                "detail": f"{wkCount} synced weeks • Synced {_formatAgeText(shopDT, nowUTC)}.",
            }
        )
    else:
        cards.append({"name": "Atomic Shop Schedule", "variant": "partial", "badge": "UNCACHED", "detail": "Awaiting next daily sync."})

    minervaData, minervaDT = _readJSONTimestamp(dataDir / "minerva_lists.json", "fetched_at")
    if minervaData:
        listsDict = minervaData.get("lists") if isinstance(minervaData, dict) else None
        planCount = sum(len(v) for v in listsDict.values()) if isinstance(listsDict, dict) else 0
        cards.append(
            {
                "name": "Minerva Emporium Catalog",
                "variant": "completed",
                "badge": "OPERATIONAL",
                "detail": f"{planCount:,} plans across 24 lists • Updated {_formatAgeText(minervaDT, nowUTC)}.",
            }
        )
    else:
        cards.append({"name": "Minerva Emporium Catalog", "variant": "partial", "badge": "UNCACHED", "detail": "Awaiting catalog sync."})

    challengesData, challengesDT = _readJSONTimestamp(dataDir / "challenges.json", "fetched_at")
    if challengesData:
        dailyCount = len(challengesData.get("daily") or [])
        weeklyCount = len(challengesData.get("weekly") or [])
        dailyStat = str(challengesData.get("daily_status") or "PENDING_UPDATE").upper()
        nextResetRaw = challengesData.get("daily_next_reset_utc")
        isPastReset = False
        if nextResetRaw:
            try:
                nextResetDT = datetime.fromisoformat(str(nextResetRaw).replace("Z", "+00:00"))
                if nextResetDT.tzinfo is None:
                    nextResetDT = nextResetDT.replace(tzinfo=timezone.utc)
                isPastReset = nowUTC >= nextResetDT.astimezone(timezone.utc)
            except ValueError:
                pass
        isAwaiting = (dailyStat != "CURRENT") or isPastReset or dailyCount == 0
        srcLabel = str(challengesData.get("daily_source_name") or "").strip()
        srcTag = f" via {srcLabel}" if srcLabel else ""
        cards.append(
            {
                "name": "Daily & Weekly Challenges",
                "variant": "partial" if isAwaiting else "completed",
                "badge": "UPDATING" if isAwaiting else "OPERATIONAL",
                "detail": (
                    f"Reset passed; awaiting new daily list • {weeklyCount} weekly cached."
                    if isAwaiting
                    else f"{dailyCount} daily & {weeklyCount} weekly{srcTag} • Synced {_formatAgeText(challengesDT, nowUTC)}."
                ),
            }
        )
    else:
        cards.append({"name": "Daily & Weekly Challenges", "variant": "partial", "badge": "UNCACHED", "detail": "Awaiting next sync."})

    mapDB = MapSpawnsDB()
    if mapDB.isAvailable():
        mapMeta = mapDB.getMetadata()
        cards.append(
            {
                "name": "Appalachia Map & Spawn DB",
                "variant": "completed",
                "badge": "OPERATIONAL",
                "detail": (
                    f"Game {mapMeta.get('game_version', 'N/A')} ({mapMeta.get('release_tag', 'N/A')}) • "
                    f"{mapMeta.get('entity_count', '0')} spawn groups & {mapMeta.get('location_count', '0')} POIs."
                ),
            }
        )
    else:
        cards.append({"name": "Appalachia Map & Spawn DB", "variant": "partial", "badge": "UNCACHED", "detail": "Run sync_map_spawns.py to build."})

    buildsDB = BuildsDB()
    if buildsDB.isAvailable():
        bMeta = buildsDB.getMetadata()
        cards.append(
            {
                "name": "Builds & Synergy Mechanics DB",
                "variant": "completed",
                "badge": "OPERATIONAL",
                "detail": (
                    f"Game {bMeta.get('game_version', 'N/A')} • "
                    f"{bMeta.get('perks_count', '0')} perks, {bMeta.get('legendary_mods_count', '0')} legendary mods & "
                    f"{bMeta.get('weapons_count', '0')} weapons."
                ),
            }
        )
    else:
        cards.append({"name": "Builds & Synergy Mechanics DB", "variant": "partial", "badge": "UNCACHED", "detail": "Run sync_builds_db.py to build."})

    kitchenDB = KitchenDB()
    if kitchenDB.isAvailable():
        kMeta = kitchenDB.getMetadata()
        cards.append(
            {
                "name": "Wasteland Kitchen Recipes DB",
                "variant": "completed",
                "badge": "OPERATIONAL",
                "detail": (
                    f"Game {kMeta.get('game_version', 'N/A')} • "
                    f"{kMeta.get('recipes_count', '0')} buff recipes & "
                    f"{kMeta.get('mapped_ingredients_count', '0')}/{kMeta.get('ingredients_count', '0')} map-linked ingredients."
                ),
            }
        )
    else:
        cards.append({"name": "Wasteland Kitchen Recipes DB", "variant": "partial", "badge": "UNCACHED", "detail": "Run sync_kitchen_db.py to build."})

    return cards


renderPageHeading(
    "status",
    "Server & Service Status",
    "Fallout 76 official status links, active maintenance notices, and live Terminal76.trade feed health.",
)

nowUTC = datetime.now(timezone.utc)
maintState = loadMaintenanceState(nowUTC=nowUTC)

# --- Section 1: Fallout 76 Server Status & Active Notice ---
with st.container(border=True):
    colStatusInfo, colStatusLinks = st.columns([2.2, 1.3], vertical_alignment="center")
    with colStatusInfo:
        if maintState["isVisible"]:
            pillVariant = {
                "maintenance": "partial",
                "outage": "cancelled",
                "info": "wtb",
            }.get(maintState["level"], "partial")
            badgeText = maintState["badge"]
            if maintState["state"] == "scheduled":
                badgeText = f"UPCOMING • {badgeText}"

            windowParts: list[str] = []
            if maintState["startsAtUTC"]:
                windowParts.append(
                    f"Starts: {formatLocalDateTime(maintState['startsAtUTC'], fmt='%b %d, %H:%M', includeTZ=True)}"
                )
            if maintState["endsAtUTC"]:
                windowParts.append(
                    f"Est. End: {formatLocalDateTime(maintState['endsAtUTC'], fmt='%b %d, %H:%M', includeTZ=True)}"
                )
            if maintState["countdownText"]:
                prefix = "Starts in" if maintState["state"] == "scheduled" else "Est. ends in"
                windowParts.append(f"{prefix} {maintState['countdownText']}")

            windowHTML = (
                f"<div style='opacity:0.78; font-size:0.86rem; margin-top:0.35rem;'>"
                f"{escape(' • '.join(windowParts))}</div>"
                if windowParts
                else ""
            )
            st.markdown(
                f"<div style='margin-bottom:1rem;'>"
                f"<div style='margin-bottom:0.4rem;'>{buildPillHTML(badgeText, pillVariant)}</div>"
                f"<div style='font-size:1.22rem; font-weight:700; margin-bottom:0.2rem;'>"
                f"{escape(maintState['title'])}</div>"
                f"<div style='opacity:0.88; font-size:0.92rem;'>{escape(maintState['message'])}</div>"
                f"{windowHTML}"
                f"</div>",
                unsafe_allow_html=True,
            )
        else:
            dailyResetLocal = formatLocalDailyResetTime(nowUTC)
            tuePatchStart, tuePatchEnd = getNextTuesdayPatchWindow(nowUTC=nowUTC)
            patchStartLocal = formatLocalWeekdayTime(tuePatchStart, includeTZ=False)
            patchEndLocal = formatLocalTimeOnly(tuePatchEnd, includeTZ=True)
            st.markdown(
                f"<div style='margin-bottom:1rem;'>"
                f"<div style='margin-bottom:0.4rem;'>{buildPillHTML('NO ACTIVE NOTICE', 'completed')}</div>"
                f"<div style='font-size:1.22rem; font-weight:700; margin-bottom:0.2rem;'>"
                f"No Active Fallout 76 Maintenance Notice</div>"
                f"<div style='opacity:0.84; font-size:0.9rem;'>"
                f"Daily/weekly in-game resets happen at <strong>{escape(dailyResetLocal)}</strong> without downtime. "
                f"Scheduled patch maintenance typically runs <strong>{escape(patchStartLocal)} - {escape(patchEndLocal)}</strong>. "
                f"For real-time official server status, check Bethesda directly via the links on the right.</div>"
                f"</div>",
                unsafe_allow_html=True,
            )

    with colStatusLinks:
        st.link_button(
            "Bethesda.net Status Portal ↗",
            bethesdaStatusURL,
            width="stretch",
            type="primary",
        )
        st.link_button(
            "@BethesdaSupport Updates ↗",
            bethesdaSupportURL,
            width="stretch",
        )

st.divider()

# --- Section 2: Terminal76.trade Live Feed & Data Health ---
st.subheader("Terminal76.trade Live Feed Health")
st.caption(
    f"Live read-only snapshot as of {formatLocalDateTime(nowUTC, fmt='%Y-%m-%d %H:%M', includeTZ=True)}."
)

healthCards = _collectFeedHealthCards(nowUTC)
for rowStart in range(0, len(healthCards), 2):
    rowCols = st.columns(2)
    for colIdx, cardItem in enumerate(healthCards[rowStart : rowStart + 2]):
        with rowCols[colIdx]:
            with st.container(border=True, height="stretch"):
                st.markdown(
                    f"<div style='margin-bottom:1rem;'>"
                    f"<div style='display:flex; flex-wrap:wrap; align-items:center; justify-content:space-between; "
                    f"gap:0.45rem; margin-bottom:0.35rem;'>"
                    f"<span style='font-weight:700; font-size:1.0rem;'>{escape(cardItem['name'])}</span>"
                    f"{buildPillHTML(cardItem['badge'], cardItem['variant'])}"
                    f"</div>"
                    f"<div style='opacity:0.82; font-size:0.88rem;'>{escape(cardItem['detail'])}</div>"
                    f"</div>",
                    unsafe_allow_html=True,
                )
