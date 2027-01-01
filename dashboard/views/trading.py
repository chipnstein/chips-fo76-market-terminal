import re
import sys
import json
from urllib.parse import quote
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import pandas as pd
import streamlit as st
from dashboard.icons import renderPageHeading
from dashboard.theme import isMobileRequest
from database.archive_db import ArchiveDB
from database.db_manager import DatabaseManager
from database.listings_db import ListingsDB

renderPageHeading(
    "trading",
    "Fallout 76 Market Terminal",
    "Unofficial Fallout 76 community trade analytics - not affiliated with Bethesda Softworks or ZeniMax Media.",
)

CATEGORY_RULES = [
    ("Plans & Recipes", [
        r"\bplans?\b", r"\brecipes?\b", r"weenie wagon", r"butter churn",
        r"water cooler", r"plushie", r"backpack", r"headlamp", r"dr\.?\s*bones",
    ]),
    ("Mods", [
        r"\bmods?\b", r"\b[1-4]\s*\*", r"pin-?pointers?", r"reflective",
        r"rangers?", r"rejuvenators?", r"limit-?breaking", r"conductors?",
        r"polished", r"pounders?", r"pyromaniacs?", r"aegis", r"scanners?",
        r"bruisers?", r"unyielding", r"overeat", r"powered", r"arms keeper",
        r"thru-?hikers?", r"sentinels?", r"vats optimized", r"aligned flamer",
        r"forceful stock", r"reflex sight", r"calibrated capacitor",
    ]),
    ("Apparel", [
        r"\btfj\b", r"tattered field", r"\btlc\b", r"\blc\b", r"leather coat",
        r"\bfcjs\b", r"forest camo", r"\bwpjs\b", r"\bbosjs\b", r"jumpsuit",
        r"asylum", r"\brf\b", r"responder", r"glowing", r"\bmasks?\b",
        r"\bloon\b", r"\bfiend\b", r"\bhag\b", r"\bdemon\b", r"\bbuffoon\b",
        r"\bbrahmin\b", r"\bdeathclaw\b", r"\braven\b", r"winter man",
        r"crazy guy", r"\busa\b", r"\bfsa\b", r"fasnacht", r"apparel",
        r"outfit", r"uniform", r"coat", r"dress",
    ]),
    ("Aid & Bobbles", [
        r"bobbles?", r"bobbleheads?", r"\bll[38]\b", r"\bbw6\b", r"\bts[79]\b",
        r"\bgb[35]\b", r"\bmags?\b", r"magazines?", r"mentats?", r"btats?",
        r"nuka", r"quantum", r"sugar bombs?", r"coffee", r"sunshine oil",
        r"stimpaks?", r"serums?", r"\bchems?\b", r"\baid\b", r"stealth boy",
    ]),
    ("Weapons", [
        r"fixer", r"handmade", r"\bhm\b", r"railway", r"\brw\b", r"\bepr\b",
        r"\bepf\b", r"enclave", r"holy fire", r"elder'?s? mark", r"gauss",
        r"minigun", r"gatling", r"plasma", r"laser", r"tesla", r"flamer",
        r"chainsaw", r"auto axe", r"pepper shaker", r"radium", r"cryolator",
        r"compound bow", r"\bbow\b", r"dragon", r"\blmg\b", r"\.?50\s*cal",
        r"rifle", r"pistol", r"shotgun", r"melee", r"gauntlet",
    ]),
    ("Armor & PA", [
        r"armou?r", r"\bpa\b", r"civil engineer", r"\bce\b", r"scout",
        r"marine", r"combat", r"trapper", r"excavator", r"ultracite",
        r"t-?(?:45|51|60)", r"x-?01", r"chest", r"torso",
        r"(?:left|right)\s+(?:arm|leg)",
    ]),
    ("Junk & Ammo", [
        r"\bjunk\b", r"\bscrap\b", r"\bflux\b", r"cobalt", r"crimson",
        r"fluorescent", r"violet", r"yellowcake", r"\bsteel\b", r"\blead\b",
        r"\bacid\b", r"\boil\b", r"copper", r"alumini?um", r"adhesive",
        r"screws?", r"springs?", r"gears?", r"ballistic fiber", r"\bammo\b",
        r"\bfuel\b", r"fusion cores?", r"plasma cores?", r"\.45\b", r"5\.56",
        r"2mm", r"cells?", r"shells?",
    ]),
]

COMPILED_RULES = [
    (cat, re.compile("|".join(patterns), re.IGNORECASE))
    for cat, patterns in CATEGORY_RULES
]

def classify_item(item_name: str) -> str:
    if not isinstance(item_name, str):
        return "Other"
    for category, pattern in COMPILED_RULES:
        if pattern.search(item_name):
            return category
    return "Other"

WIKI_CACHE_PATH = ROOT_DIR / "data" / "fandom_cache.json"

# Short slang map for Market76 abbreviations that aren't in the wiki cache
SLANG_ALIASES = {
    "coffee": "Canned Coffee",
    "canned coffee": "Canned Coffee",
    "tfj": "Tattered Field Jacket",
    "fcjs": "Forest Camo Jumpsuit",
    "tlc": "Traveling Leather Coat",
    "lc": "Leather Coat",
    "wpjs": "White Powder Jumpsuit",
    "bosjs": "Brotherhood of Steel Jumpsuit",
    "btats": "Berry Mentats",
    "ll3": "Live & Love 3",
    "ll8": "Live & Love 8",
    "bw6": "Backwoodsman 6",
}

def _clean_key(text: str) -> str:
    """Lowercase alphanumeric key so 'pin pointers' matches 'Pin-Pointer's'."""
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()

@st.cache_data(ttl=86400)
def load_wiki_lookup() -> dict[str, str]:
    """Loads fandom_cache.json and maps cleaned keys -> official item names."""
    lookup: dict[str, str] = {}
    if WIKI_CACHE_PATH.exists():
        raw = json.loads(WIKI_CACHE_PATH.read_text(encoding="utf-8"))
        for name in raw.keys():
            # Skip personal armor shorthand like "-Excav Arm L"
            if name.startswith("-"):
                continue
            # Strip leading '¬' star markers from legendary mods
            clean_name = name.lstrip("¬ ").strip()
            if clean_name:
                lookup[_clean_key(clean_name)] = clean_name
    return lookup

BUNDLE_PATTERN = re.compile(r",|\band\b|&", re.IGNORECASE)
RATIO_PATTERN = re.compile(
    r"(?:^|\s)(?:at\s+|@\s*)?(\d+(?:\.\d+)?)\s*(l|leaders?)?\s*:\s*(\d+(?:\.\d+)?)\s*(l|leaders?)?(?:\s+ratio)?(?=\s|$)",
    re.IGNORECASE,
)
QTY_PREFIX_PATTERN = re.compile(
    r"^x?(\d[\d,]*(?:\.\d+)?)\s*(k)?\s*x?\s+(?!cal\b|mm\b|star|\*|%)(.+)$",
    re.IGNORECASE,
)
QTY_PAREN_PATTERN = re.compile(
    r"^(.+?)\s*\(\s*x?(\d[\d,]*(?:\.\d+)?)\s*(k)?\s*x?\s*\)$",
    re.IGNORECASE,
)
QTY_SUFFIX_X_PATTERN = re.compile(
    r"^(.+?)\s+(?:x(\d[\d,]*(?:\.\d+)?)\s*(k)?|(\d[\d,]*(?:\.\d+)?)\s*(k)?x)$",
    re.IGNORECASE,
)


def normalize_item_and_qty(
    item_name: str, wiki_lookup: dict[str, str]
) -> tuple[str, float, float | None]:
    """Returns (base_item, quantity, implied_unit_price) while leaving bundles untouched."""
    if not isinstance(item_name, str) or not item_name.strip():
        return "Unknown", 1.0, None

    cleaned = re.sub(r"[\u200b-\u200d\ufeff]", "", item_name)
    cleaned = " ".join(cleaned.strip().split())

    # Guardrail: do not strip quantities/ratios from multi-item bundles
    if BUNDLE_PATTERN.search(cleaned):
        return cleaned, 1.0, None

    # 1. Extract & strip ratio (e.g. '10:1', '1:10', '10:1L', '10:1 Leaders')
    implied_unit_price: float | None = None
    ratio_match = RATIO_PATTERN.search(cleaned)
    if ratio_match:
        left_val = float(ratio_match.group(1))
        left_is_l = bool(ratio_match.group(2))
        right_val = float(ratio_match.group(3))
        right_is_l = bool(ratio_match.group(4))

        if left_val > 0 and right_val > 0:
            if left_is_l and not right_is_l:
                implied_unit_price = left_val / right_val
            elif right_is_l and not left_is_l:
                implied_unit_price = right_val / left_val
            elif left_val != right_val:
                implied_unit_price = min(left_val, right_val) / max(left_val, right_val)

        cleaned = (cleaned[: ratio_match.start()] + " " + cleaned[ratio_match.end() :]).strip()
        cleaned = re.sub(r"\bratio\b", "", cleaned, flags=re.IGNORECASE)
        cleaned = " ".join(cleaned.split())

    # 2. Extract & strip quantity (leading '1,000 ...', '(400)', or trailing 'x400'/'400x')
    qty = 1.0
    match = QTY_PREFIX_PATTERN.match(cleaned)
    if match:
        num = float(match.group(1).replace(",", ""))
        if match.group(2):
            num *= 1000.0
        if num > 0:
            qty = num
            cleaned = match.group(3).strip()
    else:
        paren_match = QTY_PAREN_PATTERN.match(cleaned)
        if paren_match:
            num = float(paren_match.group(2).replace(",", ""))
            if paren_match.group(3):
                num *= 1000.0
            if num > 0:
                qty = num
                cleaned = paren_match.group(1).strip()
        else:
            suffix_match = QTY_SUFFIX_X_PATTERN.match(cleaned)
            if suffix_match:
                num_str = suffix_match.group(2) or suffix_match.group(4)
                has_k = suffix_match.group(3) or suffix_match.group(5)
                num = float(num_str.replace(",", ""))
                if has_k:
                    num *= 1000.0
                if num > 0:
                    qty = num
                    cleaned = suffix_match.group(1).strip()

    # 3. Map to canonical name (with simple plural fallback)
    key = _clean_key(cleaned)
    for candidate in (key, key[:-1] if key.endswith("s") else ""):
        if candidate in SLANG_ALIASES:
            return SLANG_ALIASES[candidate], qty, implied_unit_price
        if candidate in wiki_lookup:
            return wiki_lookup[candidate], qty, implied_unit_price

    return (cleaned.title() if cleaned else "Unknown"), qty, implied_unit_price

@st.cache_resource
def getSharedMarketDB() -> DatabaseManager:
    """Reuses one initialized DatabaseManager per process so SQLite DDL/PRAGMAs only run once."""
    return DatabaseManager()


@st.cache_resource
def getSharedArchiveDB() -> ArchiveDB:
    """Reuses one initialized ArchiveDB handle per process."""
    return ArchiveDB()


@st.cache_resource
def getSharedListingsDB() -> ListingsDB:
    """Reuses one initialized ListingsDB handle per process."""
    return ListingsDB(archiveDB=getSharedArchiveDB())


@st.cache_data(ttl=300)
def load_platform_data(platform_code: str) -> pd.DataFrame:
    db = getSharedMarketDB()
    trades = db.get_trades_by_platform(platform_code, limit=100_000)
    if not trades:
        return pd.DataFrame()
    df = pd.DataFrame(trades)
    df["created_utc"] = pd.to_datetime(df["created_utc"], format="ISO8601", utc=True)

    # Classify and normalize unique items once instead of row-by-row
    wiki_lookup = load_wiki_lookup()
    unique_items = df["item_name"].unique()
    cat_map = {name: classify_item(name) for name in unique_items}
    norm_map = {name: normalize_item_and_qty(name, wiki_lookup) for name in unique_items}
    baseItemMap = {name: vals[0] for name, vals in norm_map.items()}
    qtyMap = {name: vals[1] for name, vals in norm_map.items()}
    impliedPriceMap = {name: vals[2] for name, vals in norm_map.items()}

    df["category"] = df["item_name"].map(cat_map)
    df["base_item"] = df["item_name"].map(baseItemMap)
    df["qty"] = df["item_name"].map(qtyMap)
    df["implied_unit_price"] = df["item_name"].map(impliedPriceMap)

    # Use explicit price/qty first; fall back to ratio unit price for Leader listings
    df["unit_price"] = df["price"] / df["qty"]
    ratio_mask = df["unit_price"].isna() & (df["currency"] == "L")
    df.loc[ratio_mask, "unit_price"] = df.loc[ratio_mask, "implied_unit_price"]

    df["source"] = "Reddit"
    df["status"] = df["is_completed"].map(lambda v: "Completed" if int(v) == 1 else "Active")
    df["active_qty"] = df["qty"].where(df["is_completed"] == 0, 0.0)
    df["completed_qty"] = df["qty"].where(df["is_completed"] == 1, 0.0)
    df["poster_key"] = None
    return df


def _resolveNativeBaseItem(itemName: str, wikiLookup: dict[str, str]) -> str:
    """Maps a structured native listing item name to its canonical Market Summary key."""
    cleanKey = _clean_key(itemName)
    for candidateKey in (cleanKey, cleanKey[:-1] if cleanKey.endswith("s") else ""):
        if candidateKey in SLANG_ALIASES:
            return SLANG_ALIASES[candidateKey]
        if candidateKey in wikiLookup:
            return wikiLookup[candidateKey]
    return itemName.strip() or "Unknown"


@st.cache_data(ttl=3600)
def loadNativeListingsData(platformCode: str) -> pd.DataFrame:
    """
    Loads historical active/archived native Terminal76.trade rows from listings.db and
    listings_archive.db. Native public listings are deprecated, so a 1-hour TTL avoids
    repeated SQLite queries and DataFrame merges on every visitor hit.
    """
    archiveDB = getSharedArchiveDB()
    listingsDB = getSharedListingsDB()
    wikiLookup = load_wiki_lookup()

    activeItemRows = listingsDB.getActiveListingItemsForTrading(platformCode)
    activeSaleRows = listingsDB.getActiveListingSalesForTrading(platformCode)
    archivedSaleRows = archiveDB.getArchivedSalesForTrading(platformCode)

    directionMap = {"WTS": "SELL", "WTB": "BUY"}
    nativeRecords: list[dict] = []

    # 1. Active (unsold) quantities from listings.db
    for row in activeItemRows:
        itemName = row["item_name"]
        activeQty = float(row["active_qty"])
        posterName = row.get("global_name") or row.get("username") or "Unknown"
        tradeType = row["trade_type"]
        nativeRecords.append(
            {
                "created_utc": row["created_utc"],
                "platform": row["platform"],
                "direction": directionMap.get(tradeType, "SELL"),
                "item_name": itemName,
                "price": row.get("total_price"),
                "currency": row["currency"],
                "raw_title": f"[{tradeType}] {int(activeQty):,}x {itemName} (by {posterName})",
                "is_completed": 0,
                "category": classify_item(itemName),
                "base_item": _resolveNativeBaseItem(itemName, wikiLookup),
                "qty": activeQty,
                "unit_price": row.get("unit_price"),
                "source": "Terminal76.trade",
                "status": "Active",
                "active_qty": activeQty,
                "completed_qty": 0.0,
                "poster_key": str(row.get("username") or posterName).lower(),
            }
        )

    # 2. In-flight partial/item completions (listings.db) + finalized verified sales (listings_archive.db)
    # Note: cancelled-without-sale listings have zero rows in archived_sales and are excluded naturally.
    for saleRow in activeSaleRows + archivedSaleRows:
        itemName = saleRow["item_name"]
        soldQty = float(saleRow["sold_qty"])
        posterName = saleRow.get("global_name") or saleRow.get("username") or "Unknown"
        tradeType = saleRow["trade_type"]
        pricingMode = saleRow.get("pricing_mode", "")
        nativeRecords.append(
            {
                "created_utc": saleRow["created_utc"],
                "platform": saleRow["platform"],
                "direction": directionMap.get(tradeType, "SELL"),
                "item_name": itemName,
                "price": saleRow.get("total_price"),
                "currency": saleRow["currency"],
                "raw_title": (
                    f"[{tradeType} • Completed/{pricingMode}] {int(soldQty):,}x {itemName} (by {posterName})"
                ),
                "is_completed": 1,
                "category": classify_item(itemName),
                "base_item": _resolveNativeBaseItem(itemName, wikiLookup),
                "qty": soldQty,
                "unit_price": saleRow.get("unit_price"),
                "source": "Terminal76.trade",
                "status": "Completed",
                "active_qty": 0.0,
                "completed_qty": soldQty,
                "poster_key": str(saleRow.get("username") or posterName).lower(),
            }
        )

    if not nativeRecords:
        return pd.DataFrame()

    nativeDF = pd.DataFrame(nativeRecords)
    nativeDF["created_utc"] = pd.to_datetime(nativeDF["created_utc"], format="ISO8601", utc=True)
    nativeDF["price"] = pd.to_numeric(nativeDF["price"], errors="coerce")
    nativeDF["unit_price"] = pd.to_numeric(nativeDF["unit_price"], errors="coerce")
    return nativeDF


@st.cache_data(ttl=300)
def loadCombinedPlatformData(platformCode: str) -> pd.DataFrame:
    """Merges cached Reddit market history with archived native Terminal76.trade data."""
    redditDF = load_platform_data(platformCode)
    nativeDF = loadNativeListingsData(platformCode)

    if redditDF.empty and nativeDF.empty:
        return pd.DataFrame()
    if redditDF.empty:
        return nativeDF.sort_values("created_utc", ascending=False).reset_index(drop=True)
    if nativeDF.empty:
        return redditDF

    mergedDF = pd.concat([redditDF, nativeDF], ignore_index=True)
    return mergedDF.sort_values("created_utc", ascending=False).reset_index(drop=True)


@st.cache_data(ttl=300, max_entries=64)
def computeTradingAnalyticsBundle(
    platformCode: str,
    timeframe: str,
    searchQuery: str,
    sourceFilter: str,
    categoryFilter: str,
    currencyFilter: str,
    completedOnly: bool,
    filterOutliers: bool,
) -> dict:
    """
    Computes and caches KPI totals, Top 25 Market Summary table, and Daily Median Price
    Trend for a given filter tuple so repeat visits and reruns skip heavy pandas groupbys.
    """
    sourceDF = loadCombinedPlatformData(platformCode)
    if sourceDF.empty:
        return {"isEmptySource": True, "isEmptyFiltered": True}

    filteredDF = sourceDF
    if timeframe != "All Time":
        daysMap = {"Last 7 Days": 7, "Last 30 Days": 30, "Last 90 Days": 90}
        cutoffTS = pd.Timestamp.now(tz="UTC") - pd.Timedelta(days=daysMap[timeframe])
        filteredDF = filteredDF[filteredDF["created_utc"] >= cutoffTS]

    if searchQuery:
        filteredDF = filteredDF[
            filteredDF["item_name"].str.contains(searchQuery, case=False, na=False)
            | filteredDF["base_item"].str.contains(searchQuery, case=False, na=False)
        ]
    if sourceFilter != "All":
        filteredDF = filteredDF[filteredDF["source"] == sourceFilter]
    if categoryFilter != "All":
        filteredDF = filteredDF[filteredDF["category"] == categoryFilter]
    if currencyFilter != "All":
        filteredDF = filteredDF[filteredDF["currency"] == currencyFilter]
    if completedOnly:
        filteredDF = filteredDF[filteredDF["is_completed"] == 1]

    if filteredDF.empty:
        return {"isEmptySource": False, "isEmptyFiltered": True}

    totalTrades = len(filteredDF)
    buyCount = int((filteredDF["direction"] == "BUY").sum())
    sellCount = int((filteredDF["direction"] == "SELL").sum())
    ratioStr = f"{buyCount / sellCount:.2f}" if sellCount > 0 else "∞"

    cleanedUnitPrices, excludedPriceCount = cleanTradingAnalyticsPrices(
        filteredDF,
        filterOutliers=filterOutliers,
    )

    summaryWorkDF = filteredDF.assign(
        clean_unit_price=cleanedUnitPrices,
        buy_price=cleanedUnitPrices.where(filteredDF["direction"] == "BUY"),
        sell_price=cleanedUnitPrices.where(filteredDF["direction"] == "SELL"),
        is_buy=(filteredDF["direction"] == "BUY").astype(int),
        is_sell=(filteredDF["direction"] == "SELL").astype(int),
    )
    summaryDF = (
        summaryWorkDF.groupby(["base_item", "currency"], as_index=False)
        .agg(
            **{
                "Buy Count (W:)": ("is_buy", "sum"),
                "Sell Count (H:)": ("is_sell", "sum"),
                "Median Buy": ("buy_price", "median"),
                "Median Sell": ("sell_price", "median"),
                "Min": ("clean_unit_price", "min"),
                "Max": ("clean_unit_price", "max"),
                "Mentions": ("direction", "size"),
                "Active Qty": ("active_qty", "sum"),
                "Completed Qty": ("completed_qty", "sum"),
            }
        )
        .rename(columns={"base_item": "Item", "currency": "Currency"})
    )

    for qtyCol in ["Active Qty", "Completed Qty"]:
        summaryDF[qtyCol] = summaryDF[qtyCol].round().astype(int)

    if searchQuery:
        qLow = searchQuery.strip().lower()
        qCanonical = SLANG_ALIASES.get(_clean_key(qLow), "").lower()

        def _matchRank(itemVal: str) -> int:
            lowVal = str(itemVal).lower()
            if lowVal == qLow or (qCanonical and lowVal == qCanonical):
                return 0
            isBundle = bool(BUNDLE_PATTERN.search(itemVal))
            if not isBundle and lowVal.startswith(qLow):
                return 1
            if not isBundle:
                return 2
            return 3

        summaryDF["_rank"] = summaryDF["Item"].map(_matchRank)
        summaryDF = (
            summaryDF.sort_values(["_rank", "Mentions"], ascending=[True, False])
            .drop(columns=["_rank"])
            .head(25)
        )
    else:
        summaryDF = summaryDF.sort_values("Mentions", ascending=False).head(25)

    for colName in ["Median Buy", "Median Sell", "Min", "Max"]:
        summaryDF[colName] = summaryDF[colName].round(2)

    summaryDF["Item"] = summaryDF["Item"].map(
        lambda itemVal: f"https://fallout.wiki/wiki/Special:Search?search={quote(str(itemVal))}&go=Go#{itemVal}"
    )

    pricedDF = filteredDF.dropna(subset=["price"])
    chartDF = pd.DataFrame()
    if len(pricedDF) >= 2:
        trendWorkDF = pricedDF[["created_utc", "direction", "price"]].copy()
        trendWorkDF["date"] = trendWorkDF["created_utc"].dt.tz_localize(None).dt.floor("D")
        chartDF = (
            trendWorkDF.groupby(["date", "direction"], as_index=False)["price"]
            .median()
            .sort_values("date")
        )

    return {
        "isEmptySource": False,
        "isEmptyFiltered": False,
        "filteredDF": filteredDF,
        "totalTrades": totalTrades,
        "buyCount": buyCount,
        "sellCount": sellCount,
        "ratioStr": ratioStr,
        "excludedPriceCount": excludedPriceCount,
        "summaryDF": summaryDF,
        "pricedRowCount": len(pricedDF),
        "chartDF": chartDF,
    }


@st.fragment
def render_recent_listings(source_df: pd.DataFrame, platform_code: str) -> None:
    st.subheader("Recent Listings (Latest 100)")
    listing_search = st.text_input(
        "Quick-filter listings...",
        type="search",
        live="300ms",
        key="recent_search",
    )
    display_cols = [
        "created_utc",
        "source",
        "status",
        "direction",
        "qty",
        "item_name",
        "price",
        "currency",
        "raw_title",
    ]
    view_df = source_df
    if listing_search:
        view_df = view_df[
            view_df["item_name"].str.contains(listing_search, case=False, na=False)
            | view_df["raw_title"].str.contains(listing_search, case=False, na=False)
        ]
    st.dataframe(view_df[display_cols].head(100), width="stretch", hide_index=True)


def cleanTradingAnalyticsPrices(
    sourceDF: pd.DataFrame,
    filterOutliers: bool = True,
    maxPerUserPerDay: int = 2,
) -> tuple[pd.Series, int]:
    """
    Returns (cleanedUnitPrices, excludedCount) for Market Summary price statistics:
    1. Caps native Terminal76.trade price contributions to maxPerUserPerDay per (user, item, currency, day)
       so one account cannot flood an item's median.
    2. When filterOutliers=True, applies vectorized Tukey 1.5*IQR bounds per (base_item, currency)
       for groups with >= 5 priced entries so extreme troll/typo numbers cannot skew Min/Max/Median.
    """
    cleanPrices = pd.to_numeric(sourceDF["unit_price"], errors="coerce").copy()
    cleanPrices = cleanPrices.where(cleanPrices > 0)
    initialValidCount = int(cleanPrices.notna().sum())

    # 1. Per-user daily contribution cap on native Terminal76.trade rows
    if "poster_key" in sourceDF.columns and maxPerUserPerDay > 0:
        hasPosterMask = sourceDF["poster_key"].notna() & cleanPrices.notna()
        if bool(hasPosterMask.any()):
            utcDay = sourceDF.loc[hasPosterMask, "created_utc"].dt.strftime("%Y-%m-%d")
            userRanks = (
                sourceDF.loc[hasPosterMask]
                .assign(_utc_day=utcDay)
                .groupby(["poster_key", "base_item", "currency", "_utc_day"], sort=False)
                .cumcount()
            )
            overCapIdx = userRanks[userRanks >= maxPerUserPerDay].index
            if len(overCapIdx) > 0:
                cleanPrices.loc[overCapIdx] = float("nan")

    # 2. Vectorized Tukey 1.5*IQR outlier filtering per (base_item, currency)
    if filterOutliers and int(cleanPrices.notna().sum()) >= 5:
        workDF = pd.DataFrame(
            {
                "base_item": sourceDF["base_item"],
                "currency": sourceDF["currency"],
                "uprice": cleanPrices,
            }
        )
        pricedOnly = workDF.dropna(subset=["uprice"])
        grpCounts = pricedOnly.groupby(["base_item", "currency"], sort=False)["uprice"].transform("count")
        eligibleDF = pricedOnly.loc[grpCounts >= 5]
        if not eligibleDF.empty:
            # Compute Q1/Median/Q3 only on groups with >= 5 samples via native Cython
            # groupby aggregations instead of per-group Python lambdas in transform().
            eligibleGrp = eligibleDF.groupby(["base_item", "currency"], sort=False)["uprice"]
            groupStatsDF = pd.DataFrame(
                {
                    "q1": eligibleGrp.quantile(0.25),
                    "med": eligibleGrp.median(),
                    "q3": eligibleGrp.quantile(0.75),
                }
            )
            statsAligned = eligibleDF[["base_item", "currency"]].join(
                groupStatsDF,
                on=["base_item", "currency"],
            )
            iqrSeries = statsAligned["q3"] - statsAligned["q1"]
            positiveIQR = iqrSeries > 0
            zeroIQR = iqrSeries == 0

            lowBound = (statsAligned["q1"] - 1.5 * iqrSeries).clip(lower=0.0)
            highBound = statsAligned["q3"] + 1.5 * iqrSeries

            isOutlier = (
                (positiveIQR & ((eligibleDF["uprice"] < lowBound) | (eligibleDF["uprice"] > highBound)))
                | (
                    zeroIQR
                    & (
                        (eligibleDF["uprice"] < statsAligned["med"] * 0.25)
                        | (eligibleDF["uprice"] > statsAligned["med"] * 4.0)
                    )
                )
            )
            outlierIdx = eligibleDF.index[isOutlier]
            if len(outlierIdx) > 0:
                cleanPrices.loc[outlierIdx] = float("nan")

    excludedCount = max(0, initialValidCount - int(cleanPrices.notna().sum()))
    return cleanPrices, excludedCount


def render_platform_tab(platform_code: str, label: str) -> None:
    # --- Search Bar (always visible) + Collapsible Filters (open on Desktop, collapsed on Mobile) ---
    search_query = st.text_input(
        "Filter by item name",
        placeholder="e.g. Glowing, Pin-Pointers, Weenie Wagon, TFJ...",
        type="search",
        live="300ms",
        key="filter_search",
    )

    activeFilterTags: list[str] = []
    curSource = st.session_state.get("filterSource", "All")
    curCategory = st.session_state.get("filter_cat", "All")
    curCurrency = st.session_state.get("filter_curr", "All")
    curTimeframe = st.session_state.get("filter_time", "Last 90 Days")
    curCompleted = bool(st.session_state.get("filter_comp", False))
    curFilterOutliers = bool(st.session_state.get("filterIQR", True))
    if curSource != "All":
        activeFilterTags.append(curSource)
    if curCategory != "All":
        activeFilterTags.append(curCategory)
    if curCurrency != "All":
        activeFilterTags.append(curCurrency)
    if curCompleted:
        activeFilterTags.append("Completed Only")
    if not curFilterOutliers:
        activeFilterTags.append("Raw Prices")

    activeCount = len(activeFilterTags) + (1 if curTimeframe != "Last 90 Days" else 0)
    summaryParts = activeFilterTags + [curTimeframe]
    filterExpanderLabel = (
        f"🎛️ Filters ({activeCount} active)  •  {' • '.join(summaryParts)}"
        if activeCount > 0
        else f"🎛️ Filters  •  {curTimeframe}"
    )

    with st.expander(
        filterExpanderLabel,
        expanded=not isMobileRequest(),
        key="tradingFiltersExpander",
    ):
        colSource, col_cat, col_curr, col_time, col_comp, colIQR = st.columns(
            [1.1, 1.15, 0.85, 1.05, 0.95, 1.05],
            vertical_alignment="bottom",
        )
        with colSource:
            sourceFilter = st.selectbox(
                "Source",
                options=["All", "Terminal76.trade", "Reddit", "Discord"],
                key="filterSource",
            )
        with col_cat:
            categories = ["All"] + [cat for cat, _ in CATEGORY_RULES] + ["Other"]
            category_filter = st.selectbox(
                "Category",
                options=categories,
                key="filter_cat",
            )
        with col_curr:
            currency_filter = st.selectbox(
                "Currency",
                options=["All", "L", "c", "OFFER"],
                key="filter_curr",
            )
        with col_time:
            timeframe = st.selectbox(
                "Timeframe",
                options=["Last 7 Days", "Last 30 Days", "Last 90 Days", "All Time"],
                index=2,
                key="filter_time",
            )
        with col_comp:
            completed_only = st.checkbox(
                "Completed Only",
                value=False,
                key="filter_comp",
            )
        with colIQR:
            filterOutliers = st.checkbox(
                "Filter Outliers",
                value=True,
                help="Excludes extreme IQR outlier prices & caps per-user daily flooding from Market Summary stats",
                key="filterIQR",
            )

    analyticsBundle = computeTradingAnalyticsBundle(
        platformCode=platform_code,
        timeframe=timeframe,
        searchQuery=search_query,
        sourceFilter=sourceFilter,
        categoryFilter=category_filter,
        currencyFilter=currency_filter,
        completedOnly=completed_only,
        filterOutliers=filterOutliers,
    )

    if analyticsBundle["isEmptySource"]:
        st.info(f"No {label} trades recorded in the database yet.")
        return

    if analyticsBundle["isEmptyFiltered"]:
        st.warning("No trades match your current filter.")
        return

    # --- Top KPIs ---
    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Total Listings", f"{analyticsBundle['totalTrades']:,}")
    k2.metric("Buy Demand (W:)", f"{analyticsBundle['buyCount']:,}")
    k3.metric("Sell Supply (H:)", f"{analyticsBundle['sellCount']:,}")
    k4.metric("Buy / Sell Ratio", analyticsBundle["ratioStr"])

    st.divider()

    # --- Vectorized Item Summary Table (Top 25) ---
    st.subheader("Market Summary by Item (Top 25 by Mentions)")
    excludedPriceCount = analyticsBundle["excludedPriceCount"]
    if excludedPriceCount > 0:
        st.caption(
            f"🛡️ Price protection active: **{excludedPriceCount:,}** extreme outlier / over-cap "
            "price point(s) excluded from Medians and Min/Max."
        )

    st.dataframe(
        analyticsBundle["summaryDF"],
        width="stretch",
        hide_index=True,
        column_config={
            "Item": st.column_config.LinkColumn("Item", display_text=r"#(.+)$"),
        },
    )

    # --- Daily Median Price Trend Chart ---
    if analyticsBundle["pricedRowCount"] >= 2:
        st.subheader("Daily Median Price Trend")
        chartDF = analyticsBundle["chartDF"]
        if not chartDF.empty and chartDF["date"].nunique() >= 2:
            st.line_chart(chartDF, x="date", y="price", color="direction")
        else:
            st.info("Need priced listings across at least 2 different days to plot a trend.")

    render_recent_listings(analyticsBundle["filteredDF"], platform_code)


# Only load & render the active platform (3x lighter on mobile browsers)
PLATFORMS = {"PC": "PC", "PlayStation (PS)": "PS", "Xbox (XB)": "XB"}
selected_label = st.segmented_control(
    "Platform",
    options=list(PLATFORMS.keys()),
    default="PC",
    key="tradingPlatformSelector",
    label_visibility="collapsed",
)
active_label = selected_label or "PC"
render_platform_tab(PLATFORMS[active_label], active_label)