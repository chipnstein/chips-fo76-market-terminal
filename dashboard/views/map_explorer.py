"""
Interactive Appalachia Map & Curated Spawn Finder (/map).

Lets Fallout 76 players search curated enemies, collectibles, challenge staples,
all 37 scrap components, flora/flux, ore deposits, and all 463 named POIs on the
Burning Springs map with ranked Top Farming Spots and click-to-fly focus.

Supports both SPA deep-links (`st.session_state["mapDeepLinkRequest"]`) and shareable
URL query params (`/map?poi=The+Whitespring+Resort` or `/map?entity=enemy_super_mutant`).
"""

from __future__ import annotations

from html import escape
import streamlit as st

from dashboard.auth import getActiveThemeKey
from dashboard.icons import renderPageHeading
from dashboard.map_component import (
    getMapAssetAvailability,
    renderAppalachiaMap,
    stage1CalibrationLandmarks,
)
from dashboard.theme import buildPillHTML, isMobileRequest, resolveThemeTokens
from database.map_spawns_db import MapSpawnsDB


activeThemeKey = getActiveThemeKey()
themeTokens = resolveThemeTokens(activeThemeKey)
isMobile = isMobileRequest()


@st.cache_resource
def getMapSpawnsDB() -> MapSpawnsDB:
    return MapSpawnsDB()


@st.cache_data(ttl=300)
def getCachedMapDBSnapshot() -> dict:
    db = getMapSpawnsDB()
    if not db.isAvailable():
        return {"available": False, "meta": {}, "categories": []}
    return {
        "available": True,
        "meta": db.getMetadata(),
        "categories": db.listCategories(),
    }


def _buildClusterMarker(clusterRow: dict, entityName: str, entityCategory: str) -> dict:
    """Converts a spawn_clusters DB row into a Leaflet marker dict for map_component."""
    isInterior = bool(clusterRow.get("is_interior"))
    spawnCnt = int(clusterRow.get("spawn_count") or 1)
    guarCnt = int(clusterRow.get("guaranteed_count") or 0)
    maxChance = float(clusterRow.get("max_chance") or 1.0)
    poiLabel = str(clusterRow.get("nearest_poi") or clusterRow.get("space_name") or "Appalachia")

    if entityCategory == "Scrap Component":
        countLabel = f"~{spawnCnt:,} scrap yield"
    else:
        countLabel = f"{spawnCnt:,} {'spawn' if spawnCnt == 1 else 'spawns'}"

    if guarCnt > 0:
        chanceText = f"{guarCnt:,} guaranteed" if guarCnt < spawnCnt else "Guaranteed"
    else:
        chanceText = f"Up to {int(round(maxChance * 100))}% chance"

    locTag = f"Interior ({clusterRow['space_name']})" if isInterior else f"Near {poiLabel}"
    badgeText = "INTERIOR" if isInterior else ("GUARANTEED" if guarCnt > 0 else "CHANCE SPAWN")

    return {
        "id": f"cl_{clusterRow['id']}",
        "label": poiLabel,
        "pixelX": float(clusterRow["pixel_x"]),
        "pixelY": float(clusterRow["pixel_y"]),
        "count": spawnCnt,
        "category": "Minerva Camp" if isInterior else entityCategory,
        "subtitle": f"{entityName}: {countLabel} ({chanceText}) • {locTag}",
        "badge": badgeText,
        "color": themeTokens["wtsColor"] if isInterior else themeTokens["accent"],
    }


def _buildLocationMarker(locRow: dict, isHighlighted: bool = False) -> dict:
    """Converts a locations DB row into a Leaflet marker dict."""
    isMinerva = bool(locRow.get("is_minerva_camp"))
    badgeText = "MINERVA CAMP" if isMinerva else "LOCATION"
    subText = "Minerva Emporium Camp Location" if isMinerva else "Appalachia Fast-Travel Point"
    return {
        "id": f"loc_{locRow['id']}",
        "label": str(locRow["label"]),
        "pixelX": float(locRow["pixel_x"]),
        "pixelY": float(locRow["pixel_y"]),
        "count": 1,
        "radiusPx": 26 if (isHighlighted or isMinerva) else 14,
        "category": "Minerva Camp" if isMinerva else "Location",
        "subtitle": subText,
        "badge": badgeText,
        "color": themeTokens["wtsColor"] if (isMinerva or isHighlighted) else themeTokens["wtbColor"],
    }


renderPageHeading(
    "map",
    "Appalachia Map & Spawn Finder",
    "Search curated Fallout 76 enemies, collectibles, challenge items, scrap spots, flora, and locations.",
)

db = getMapSpawnsDB()
dbSnap = getCachedMapDBSnapshot()
assetInfo = getMapAssetAvailability()

# Fallback gracefully if appalachia_spawns.db has not been generated yet on this host
if not dbSnap["available"]:
    st.info(
        "The curated spawn database (`data/appalachia_spawns.db`) has not been synced on this host yet. "
        "Run `python collectors/sync_map_spawns.py` to populate all 222 curated spawn groups and 463 locations. "
        "Showing core calibration landmarks below in the meantime."
    )
    renderAppalachiaMap(
        stage1CalibrationLandmarks,
        mapHeightPx=470 if isMobile else 640,
        defaultStyle="classic",
        themeKey=activeThemeKey,
        componentKey="t76MapExplorerFallback",
    )
    st.stop()

# --- Handle Incoming Deep-Links (SPA session state or URL ?poi= / ?entity= query params) ---
incomingDeepLink = st.session_state.pop("mapDeepLinkRequest", None)
if not incomingDeepLink:
    qpPOI = str(st.query_params.get("poi") or "").strip()
    qpEntity = str(st.query_params.get("entity") or "").strip()
    qpSig = f"poi:{qpPOI}|ent:{qpEntity}"
    if (qpPOI or qpEntity) and st.session_state.get("mapLastConsumedQP") != qpSig:
        st.session_state["mapLastConsumedQP"] = qpSig
        if qpPOI:
            incomingDeepLink = {"poi": qpPOI}
        elif qpEntity:
            incomingDeepLink = {"entity": qpEntity}

if isinstance(incomingDeepLink, dict):
    if incomingDeepLink.get("poi"):
        targetPOI = db.getLocationByLabel(str(incomingDeepLink["poi"]))
        if targetPOI:
            st.session_state["mapCategorySelect"] = "Locations / POIs"
            st.session_state["mapSearchInput"] = targetPOI["label"]
            st.session_state["mapFocusPixel"] = (float(targetPOI["pixel_x"]), float(targetPOI["pixel_y"]))
            st.session_state["mapFocusZoom"] = -0.25
            st.session_state["mapFocusNonce"] = f"dl_poi_{targetPOI['id']}"
    elif incomingDeepLink.get("entity"):
        targetEnt = db.getEntityBySlug(str(incomingDeepLink["entity"]))
        if targetEnt:
            st.session_state["mapCategorySelect"] = "All Spawns"
            st.session_state["mapSearchInput"] = targetEnt["display_name"]
            st.session_state["mapSelectedEntitySlug"] = targetEnt["slug"]
            st.session_state.pop("mapFocusPixel", None)

# --- Search & Category Filter Controls ---
orderedCategories = [
    "All Spawns",
    "Enemy / Creature",
    "Challenge Item",
    "Collectible",
    "Food / Drink / Chem",
    "Scrap Component",
    "Flora / Flux",
    "Ore / Resource",
    "Locations / POIs",
]

curCat = st.session_state.get("mapCategorySelect", "All Spawns")
if curCat not in orderedCategories:
    curCat = "All Spawns"

colSearch, colCat = st.columns([2.2, 1.3], vertical_alignment="bottom")
with colSearch:
    searchQuery = st.text_input(
        "Search spawns, scrap, enemies, or locations",
        placeholder="e.g. Super Mutant, Burnt Book, Soap, Bobblehead, Screw, Nuka-Cherry, West Tek...",
        type="search",
        live="300ms",
        key="mapSearchInput",
    )
with colCat:
    selectedCategory = st.selectbox(
        "Category",
        options=orderedCategories,
        index=orderedCategories.index(curCat),
        key="mapCategorySelect",
    )

isLocationMode = selectedCategory == "Locations / POIs"
markersToRender: list[dict] = []
topSpotsList: list[dict] = []
activeHeading = ""
activeStatsCaption = ""
selectedEntityRow: dict | None = None

if isLocationMode:
    matchedLocations = db.searchLocations(query=searchQuery, limit=80)
    if not matchedLocations:
        st.warning("No Appalachia locations matched your search.")
    else:
        locLabels = [r["label"] for r in matchedLocations]
        pickedLocLabel = st.selectbox(
            "Select Location / Fast-Travel Point",
            options=locLabels,
            index=0,
            key="mapPickedLocationLabel",
        )
        pickedLocRow = next((r for r in matchedLocations if r["label"] == pickedLocLabel), matchedLocations[0])

        # When browsing all locations without a filter, show Minerva's camps + selected POI cleanly
        if searchQuery.strip():
            markersToRender = [
                _buildLocationMarker(r, isHighlighted=(r["id"] == pickedLocRow["id"]))
                for r in matchedLocations[:60]
            ]
        else:
            minervaRows = [r for r in matchedLocations if r.get("is_minerva_camp")]
            shownRows = list(minervaRows)
            if all(r["id"] != pickedLocRow["id"] for r in shownRows):
                shownRows.insert(0, pickedLocRow)
            markersToRender = [
                _buildLocationMarker(r, isHighlighted=(r["id"] == pickedLocRow["id"]))
                for r in shownRows
            ]

        activeHeading = pickedLocRow["label"]
        activeStatsCaption = (
            "Minerva Emporium Camp Location"
            if pickedLocRow.get("is_minerva_camp")
            else f"Showing {len(markersToRender)} matching Appalachia location(s)"
        )
        topSpotsList = [
            {
                "id": f"loc_{r['id']}",
                "title": r["label"],
                "detail": "Minerva Camp" if r.get("is_minerva_camp") else "Fast-Travel POI",
                "badge": "MINERVA" if r.get("is_minerva_camp") else "POI",
                "pixelX": float(r["pixel_x"]),
                "pixelY": float(r["pixel_y"]),
                "isInterior": False,
            }
            for r in matchedLocations[:15]
        ]

        # Focus automatically when user picks a specific location via selectbox
        prevLocID = st.session_state.get("mapLastPickedLocID")
        if prevLocID != pickedLocRow["id"]:
            st.session_state["mapLastPickedLocID"] = pickedLocRow["id"]
            st.session_state["mapFocusPixel"] = (float(pickedLocRow["pixel_x"]), float(pickedLocRow["pixel_y"]))
            st.session_state["mapFocusZoom"] = -0.25
            st.session_state["mapFocusNonce"] = f"pick_loc_{pickedLocRow['id']}"
else:
    catParam = "All" if selectedCategory == "All Spawns" else selectedCategory
    matchedEntities = db.searchEntities(query=searchQuery, category=catParam, limit=100)

    if not matchedEntities:
        st.warning("No curated spawns matched your filter. Try switching Category to **All Spawns** or **Locations / POIs**.")
    else:
        slugList = [e["slug"] for e in matchedEntities]
        entBySlug = {e["slug"]: e for e in matchedEntities}

        # Preserve previously selected entity if still present; otherwise default to Super Mutant on initial load
        preferredSlug = st.session_state.get("mapSelectedEntitySlug")
        if preferredSlug not in entBySlug:
            preferredSlug = "enemy_super_mutant" if (not searchQuery.strip() and "enemy_super_mutant" in entBySlug) else slugList[0]

        colPicker, colGuar, colInt, colMax = st.columns([2.2, 1.0, 1.0, 0.85], vertical_alignment="bottom")
        with colPicker:
            selectedSlug = st.selectbox(
                f"Target ({len(matchedEntities)} matched)",
                options=slugList,
                index=slugList.index(preferredSlug),
                format_func=lambda s: (
                    f"{entBySlug[s]['display_name']}  ({entBySlug[s]['total_spawns']:,} • {entBySlug[s]['category']})"
                ),
                key="mapTargetEntityPicker",
            )
            st.session_state["mapSelectedEntitySlug"] = selectedSlug
        with colGuar:
            guaranteedOnly = st.toggle(
                "Guaranteed Only",
                value=False,
                help="Show only clusters with at least one 100% fixed/guaranteed spawn",
                key="mapGuaranteedToggle",
            )
        with colInt:
            includeInteriors = st.toggle(
                "Include Interiors",
                value=True,
                help="Include door-linked interior cells such as West Tek or Watoga High School",
                key="mapInteriorsToggle",
            )
        with colMax:
            maxSpots = st.selectbox(
                "Max Spots",
                options=[40, 80, 160],
                index=1,
                key="mapMaxSpotsSelect",
            )

        selectedEntityRow = entBySlug[selectedSlug]
        prevEntSlug = st.session_state.get("mapLastRenderedSlug")
        if prevEntSlug != selectedSlug:
            st.session_state["mapLastRenderedSlug"] = selectedSlug
            # Clear single-spot focus so switching target shows the full map distribution
            st.session_state.pop("mapFocusPixel", None)

        clusterRows = db.getClustersForEntity(
            int(selectedEntityRow["id"]),
            guaranteedOnly=guaranteedOnly,
            includeInteriors=includeInteriors,
            maxClusters=int(maxSpots),
        )

        markersToRender = [
            _buildClusterMarker(c, selectedEntityRow["display_name"], selectedEntityRow["category"])
            for c in clusterRows
        ]

        activeHeading = selectedEntityRow["display_name"]
        shownSpawnsTotal = sum(int(c["spawn_count"]) for c in clusterRows)
        unitLabel = "scrap yield" if selectedEntityRow["category"] == "Scrap Component" else "spawns"
        activeStatsCaption = (
            f"{selectedEntityRow['category']} • Showing **{len(clusterRows)}** spot(s) "
            f"(**{shownSpawnsTotal:,}** {unitLabel})"
        )
        topSpotsList = [
            {
                "id": f"cl_{c['id']}",
                "title": str(c["nearest_poi"] or c["space_name"]),
                "detail": (
                    f"{int(c['spawn_count']):,} {'yield' if selectedEntityRow['category'] == 'Scrap Component' else 'spawns'} • "
                    + ("Interior" if c["is_interior"] else "Exterior")
                    + (
                        f" • {int(c['guaranteed_count']):,} fixed"
                        if int(c["guaranteed_count"]) > 0
                        else f" • {int(round(float(c['max_chance']) * 100))}% chance"
                    )
                ),
                "badge": "INT" if c["is_interior"] else "EXT",
                "pixelX": float(c["pixel_x"]),
                "pixelY": float(c["pixel_y"]),
                "isInterior": bool(c["is_interior"]),
            }
            for c in clusterRows[:15]
        ]

# --- Main Split View: Interactive Map + Ranked Top Farming Spots ---
focusCenter = st.session_state.get("mapFocusPixel")
focusZoom = st.session_state.get("mapFocusZoom", -0.25)
focusNonce = st.session_state.get("mapFocusNonce", "")

if isMobile:
    mapHost = st.container()
    spotsHost = st.container()
else:
    mapHost, spotsHost = st.columns([2.55, 1.15], vertical_alignment="top")

with mapHost:
    clickedMarker = renderAppalachiaMap(
        markersToRender,
        mapHeightPx=460 if isMobile else 660,
        defaultStyle="classic",
        centerPixel=focusCenter,
        initialZoom=focusZoom if focusCenter is not None else None,
        focusNonce=focusNonce,
        showGridOverlay=False,
        themeKey=activeThemeKey,
        componentKey="t76MapExplorerLive",
    )

with spotsHost:
    with st.container(border=True):
        st.markdown(f"#### {escape(activeHeading) if activeHeading else 'Top Spots'}")
        if activeStatsCaption:
            st.caption(activeStatsCaption)

        if not topSpotsList:
            st.info("No spots match the current filters (try turning off **Guaranteed Only**).")
        else:
            st.caption("Click any location below to zoom directly to it on the map:")
            for rankIdx, spot in enumerate(topSpotsList, start=1):
                badgeIcon = "🏢" if spot["isInterior"] else "📍"
                btnLabel = f"#{rankIdx} {badgeIcon} {spot['title']}"
                if st.button(
                    btnLabel,
                    help=spot["detail"],
                    width="stretch",
                    key=f"btnMapSpotFocus_{spot['id']}_{rankIdx}",
                ):
                    st.session_state["mapFocusPixel"] = (spot["pixelX"], spot["pixelY"])
                    st.session_state["mapFocusZoom"] = 0.0
                    st.session_state["mapFocusNonce"] = f"spot_{spot['id']}_{rankIdx}"
                    st.rerun()
                st.markdown(
                    f"<div style='font-size:0.78rem; opacity:0.76; margin:-0.55rem 0 0.45rem 0.25rem;'>"
                    f"{escape(spot['detail'])}</div>",
                    unsafe_allow_html=True,
                )

# Compact legend & DB metadata footer
dbMeta = dbSnap["meta"]
legendHTML = (
    f"{buildPillHTML('GOLD CIRCLE', 'currency')} Exterior spawn cluster &nbsp; "
    f"{buildPillHTML('GREEN CIRCLE', 'wts')} Interior entrance / Minerva camp &nbsp; "
    f"<span style='opacity:0.74; font-size:0.82rem;'>"
    f"DB: Game {escape(dbMeta.get('game_version', 'N/A'))} (Release {escape(dbMeta.get('release_tag', 'N/A'))}) • "
    f"{escape(dbMeta.get('entity_count', '0'))} curated groups • {escape(dbMeta.get('location_count', '0'))} POIs"
    f"</span>"
)
st.markdown(f"<div style='margin-top:0.35rem;'>{legendHTML}</div>", unsafe_allow_html=True)
