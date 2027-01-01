import json
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

import pandas as pd
import streamlit as st

from dashboard.icons import renderPageHeading
from utils.minerva_schedule import (
    getLocationForSale,
    getMinervaStatus,
    getNextSaleForList,
    getSoonestSaleForBaseList,
    getSourceListsForSale,
    getUpcomingMinervaSchedule,
)
from utils.timezone_helper import (
    formatLocalDateRange,
    formatLocalDateTime,
    getCurrentTimezoneLabel,
)

rootDir = Path(__file__).resolve().parent.parent.parent
minervaListsPath = rootDir / "data" / "minerva_lists.json"


@st.cache_data(ttl=86400)
def loadMinervaCatalog() -> dict:
    """Loads the local static Minerva 24-list inventory JSON (zero network cost at runtime)."""
    if not minervaListsPath.exists():
        return {"synced_at": None, "lists": {}}
    return json.loads(minervaListsPath.read_text(encoding="utf-8"))


def buildWikiItemURL(wikiTitle: str, displayName: str) -> str:
    """Builds a direct fallout.wiki link carrying displayName in the URL fragment for LinkColumn."""
    encodedTitle = quote(wikiTitle.replace(" ", "_"), safe=":_/()")
    return f"https://fallout.wiki/wiki/{encodedTitle}#{displayName}"


def formatSaleWindow(startUTC: datetime, endUTC: datetime) -> str:
    return formatLocalDateRange(startUTC, endUTC, includeYear=True, includeTime=False)


def buildInventoryRows(
    catalogData: dict,
    scopeSelection: str,
    currentStatus: dict,
    nowUTC: datetime,
) -> list[dict]:
    """Builds flattened inventory rows for the chosen sale scope (Current/Next, All 24, or specific List #)."""
    listsMap = catalogData.get("lists", {})
    rowsList: list[dict] = []

    if scopeSelection == "All 24 Lists":
        # Show every item with its soonest upcoming appearance (regular sale OR its block's Big Sale)
        for baseListKey, items in listsMap.items():
            baseListNum = int(baseListKey)
            soonestEv = getSoonestSaleForBaseList(baseListNum, nowUTC=nowUTC)
            bigSaleNum = ((baseListNum - 1) // 4 + 1) * 4
            for itemObj in items:
                rowsList.append(
                    {
                        "Item": buildWikiItemURL(itemObj["wiki_title"], itemObj["name"]),
                        "itemNamePlain": itemObj["name"],
                        "Minerva (GB)": itemObj.get("minerva_price"),
                        "Regular (GB)": itemObj.get("base_price"),
                        "Sale List": f"List #{baseListNum} (Big #{bigSaleNum})",
                        "Next Appearance": soonestEv["saleLabel"],
                        "Location": soonestEv["location"],
                        "Next Sale Window": formatSaleWindow(soonestEv["startUTC"], soonestEv["endUTC"]),
                        "_sortStartUTC": soonestEv["startUTC"],
                    }
                )
        return rowsList

    if scopeSelection.startswith("Current / Next"):
        targetSaleNum = int(currentStatus["listNumber"])
        targetEvent = currentStatus
    else:
        # Format: "List #11 - Fort Atlas" or "Big Sale #12 - The Whitespring Resort"
        numToken = scopeSelection.split("#", 1)[1].split(" ", 1)[0]
        targetSaleNum = int(numToken)
        targetEvent = getNextSaleForList(targetSaleNum, nowUTC=nowUTC)

    sourceListNums = getSourceListsForSale(targetSaleNum)
    for srcNum in sourceListNums:
        for itemObj in listsMap.get(str(srcNum), []):
            rowsList.append(
                {
                    "Item": buildWikiItemURL(itemObj["wiki_title"], itemObj["name"]),
                    "itemNamePlain": itemObj["name"],
                    "Minerva (GB)": itemObj.get("minerva_price"),
                    "Regular (GB)": itemObj.get("base_price"),
                    "Sale List": (
                        f"Big Sale #{targetSaleNum} (List #{srcNum})"
                        if targetSaleNum % 4 == 0
                        else f"List #{srcNum}"
                    ),
                    "Next Appearance": targetEvent["saleLabel"],
                    "Location": targetEvent["location"],
                    "Next Sale Window": formatSaleWindow(targetEvent["startUTC"], targetEvent["endUTC"]),
                    "_sortStartUTC": targetEvent["startUTC"],
                }
            )
    return rowsList


renderPageHeading(
    "minerva",
    "Minerva Tracker",
    "Live Fallout 76 Gold Bullion rotation, countdown timer, and 25%-off plan catalog.",
)

nowUTC = datetime.now(timezone.utc)
minervaStatus = getMinervaStatus(nowUTC)
catalogData = loadMinervaCatalog()

# --- Live Status Hero Banner ---
with st.container(border=True):
    colStatus, colLoc, colSale, colTimer = st.columns([1.2, 1.4, 1.2, 1.3])
    with colStatus:
        st.metric(
            "Status",
            "🟢 Active Now" if minervaStatus["isActive"] else "🟡 Away",
        )
    with colLoc:
        st.metric(
            "Current Location" if minervaStatus["isActive"] else "Next Location",
            minervaStatus["location"],
        )
    with colSale:
        saleTypeLabel = "Big Sale (5 Days)" if minervaStatus["isBigSale"] else "Regular (3 Days)"
        st.metric(minervaStatus["saleLabel"], saleTypeLabel)
    with colTimer:
        timerLabel = "Leaves In" if minervaStatus["isActive"] else "Arrives In"
        st.metric(timerLabel, minervaStatus["countdownText"])

    colWindowNote, colMapLink = st.columns([3.0, 1.3], vertical_alignment="center")
    with colWindowNote:
        heroWindowLocal = formatLocalDateRange(
            minervaStatus["startUTC"],
            minervaStatus["endUTC"],
            includeYear=True,
            includeTime=True,
        )
        st.caption(f"Sale window: **{heroWindowLocal}**")
    with colMapLink:
        mapExplorerPage = st.session_state.get("mapExplorerPage")
        if mapExplorerPage is not None:
            if st.button(
                f"🗺️ View {minervaStatus['location']} on Map",
                width="stretch",
                key="btnMinervaViewOnMap",
            ):
                st.session_state["mapDeepLinkRequest"] = {"poi": minervaStatus["location"]}
                st.switch_page(mapExplorerPage)

# --- Upcoming Rotation Preview ---
with st.expander("📅 Upcoming Minerva Schedule (Next 6 Visits)", expanded=False):
    upcomingVisits = getUpcomingMinervaSchedule(count=6, nowUTC=nowUTC)
    tzLabel = getCurrentTimezoneLabel(nowUTC)
    scheduleRows = [
        {
            "Sale": ev["saleLabel"],
            "Type": "Big Sale (Combined)" if ev["isBigSale"] else "Regular Emporium",
            "Location": ev["location"],
            f"Starts ({tzLabel})": formatLocalDateTime(
                ev["startUTC"], fmt="%a %b %d, %Y %H:%M", includeTZ=False
            ),
            f"Ends ({tzLabel})": formatLocalDateTime(
                ev["endUTC"], fmt="%a %b %d, %Y %H:%M", includeTZ=False
            ),
        }
        for ev in upcomingVisits
    ]
    st.dataframe(pd.DataFrame(scheduleRows), width="stretch", hide_index=True)

st.divider()

if not catalogData.get("lists"):
    st.warning(
        "Minerva inventory data (`data/minerva_lists.json`) has not been synced yet. "
        "Run `python collectors/sync_minerva_lists.py` to populate it."
    )
    st.stop()

# --- Inventory Explorer Filters ---
currentOptionLabel = (
    f"Current / Next ({minervaStatus['saleLabel']} - {minervaStatus['location']})"
)
specificSaleOptions = [
    (
        f"Big Sale #{num} - {getLocationForSale(num)}"
        if num % 4 == 0
        else f"List #{num} - {getLocationForSale(num)}"
    )
    for num in range(1, 25)
]
scopeOptions = [currentOptionLabel, "All 24 Lists"] + specificSaleOptions

colSearch, colScope, colLocFilter, colSort = st.columns([2.2, 2.0, 1.3, 1.4])
with colSearch:
    itemSearchQuery = st.text_input(
        "Search plans",
        placeholder="e.g. Secret Service, Plasma, Gauss, T-65, Solar...",
        type="search",
        live="300ms",
        key="minervaItemSearch",
    )
with colScope:
    selectedScope = st.selectbox(
        "Inventory Scope",
        options=scopeOptions,
        index=0,
        key="minervaScopeSelect",
    )
with colLocFilter:
    locationFilter = st.selectbox(
        "Location",
        options=["All", "Foundation", "The Crater", "Fort Atlas", "The Whitespring Resort"],
        key="minervaLocationFilter",
    )
with colSort:
    sortOption = st.selectbox(
        "Sort by",
        options=[
            "Soonest Sale",
            "Gold Bullion: Low → High",
            "Gold Bullion: High → Low",
            "Item Name A → Z",
        ],
        key="minervaSortOption",
    )

inventoryRows = buildInventoryRows(catalogData, selectedScope, minervaStatus, nowUTC)
inventoryDF = pd.DataFrame(inventoryRows)

if itemSearchQuery.strip():
    qClean = itemSearchQuery.strip()
    inventoryDF = inventoryDF[
        inventoryDF["itemNamePlain"].str.contains(qClean, case=False, na=False)
    ]

if locationFilter != "All":
    inventoryDF = inventoryDF[inventoryDF["Location"] == locationFilter]

if inventoryDF.empty:
    if selectedScope != "All 24 Lists":
        st.info(
            "No plans in this sale list match your current filters. "
            "Switch **Inventory Scope** to **All 24 Lists** to search Minerva's entire rotation."
        )
    else:
        st.warning("No Minerva plans match your current filters.")
else:
    if sortOption == "Soonest Sale":
        inventoryDF = inventoryDF.sort_values(
            ["_sortStartUTC", "itemNamePlain"], ascending=[True, True]
        )
    elif sortOption == "Gold Bullion: Low → High":
        inventoryDF = inventoryDF.sort_values(
            ["Minerva (GB)", "itemNamePlain"], ascending=[True, True], na_position="last"
        )
    elif sortOption == "Gold Bullion: High → Low":
        inventoryDF = inventoryDF.sort_values(
            ["Minerva (GB)", "itemNamePlain"], ascending=[False, True], na_position="last"
        )
    else:
        inventoryDF = inventoryDF.sort_values("itemNamePlain", ascending=True)

    totalBullion = int(inventoryDF["Minerva (GB)"].dropna().sum())
    st.caption(
        f"Showing **{len(inventoryDF):,}** plan(s) • Combined Minerva cost: **{totalBullion:,} Gold Bullion** "
        f"*(25% off regular bullion vendors)*"
    )

    displayCols = [
        "Item",
        "Minerva (GB)",
        "Regular (GB)",
        "Sale List",
        "Location",
        "Next Sale Window",
    ]
    st.dataframe(
        inventoryDF[displayCols],
        width="stretch",
        hide_index=True,
        column_config={
            "Item": st.column_config.LinkColumn("Item", display_text=r"#(.+)$"),
            "Minerva (GB)": st.column_config.NumberColumn("Minerva (GB)", format="%d"),
            "Regular (GB)": st.column_config.NumberColumn("Regular (GB)", format="%d"),
        },
    )
