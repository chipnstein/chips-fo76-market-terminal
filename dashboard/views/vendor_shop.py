# ==============================================================================
# OBSOLETE / DEPRECATED FEATURE (Archived for Reference Only)
# ------------------------------------------------------------------------------
# The Admin-only Vendor Shop prototype was superseded by the public My Stash &
# Trade Tracker (/stash) featuring multi-account/character inventory, PC mod &
# Screenshot OCR import, and WTS export. This view is no longer registered in
# dashboard/app.py and is retained in the repository solely for reference.
# ==============================================================================

from html import escape

import pandas as pd
import streamlit as st

from dashboard.auth import handle_discord_callback, isAdminUser
from dashboard.icons import getIconSVG, renderPageHeading
from dashboard.theme import buildPillHTML, isMobileRequest
from database.listings_db import ListingsDB
from database.vendor_shop_db import VendorShopDB
from utils.inventory_parser import (
    buildCleanLookupKey,
    loadCatalogLookup,
    parseInventoryExport,
)
from utils.price_guard import (
    buildMarketReferenceMap,
    evaluateDraftPricing,
    normalizePriceKey,
)

listingsDB = ListingsDB()
shopDB = VendorShopDB()
sessionUser = handle_discord_callback()

liveUser = listingsDB.getUserByID(sessionUser["discord_id"]) if sessionUser else None
if liveUser:
    st.session_state["discord_user"] = liveUser

# Strict Admin-only gate: hidden prototype not accessible to non-Admin users or regular Approvers
if not isAdminUser(liveUser):
    st.error("Access denied: Admin privileges are required to view this page.")
    st.stop()

ownerID = str(liveUser["discord_id"])

if "vendorSelectedStashIDs" not in st.session_state:
    st.session_state["vendorSelectedStashIDs"] = set()
if "vendorBatchNonce" not in st.session_state:
    st.session_state["vendorBatchNonce"] = 0


@st.cache_data(ttl=600)
def getCachedCatalog() -> tuple[dict[str, str], list[str]]:
    return loadCatalogLookup()


@st.cache_data(ttl=600)
def getCachedPriceRefMap(platformCode: str) -> dict:
    """Read-only 90-day market median/IQR reference map (never writes to Trading or Listings)."""
    return buildMarketReferenceMap(platformCode)


def _formatStarsPill(starCount: int) -> str:
    if int(starCount or 0) <= 0:
        return ""
    return buildPillHTML("★" * int(starCount), "bundle")


def _formatPriceDisplay(priceVal: float | None, currCode: str) -> str:
    if priceVal is None:
        return "N/A"
    roundedVal = round(float(priceVal), 2)
    if roundedVal.is_integer():
        return f"{int(roundedVal):,} {currCode}"
    return f"{roundedVal:,.2f}".rstrip("0").rstrip(".") + f" {currCode}"


def _lookupMedianForCurrency(
    itemName: str,
    platformCode: str,
    currCode: str,
) -> float | None:
    """Returns read-only 90-day median unit price for (itemName, platformCode, currCode)."""
    if currCode not in ("L", "c"):
        return None
    refMap = getCachedPriceRefMap(platformCode)
    normKey = normalizePriceKey(itemName)
    if not normKey:
        return None
    stats = refMap.get((normKey, currCode))
    if stats and stats.get("median"):
        return round(float(stats["median"]), 2)
    return None


def _lookupBestMedianSuggestion(itemName: str, platformCode: str) -> tuple[float | None, str]:
    """Returns (medianPrice, currency) preferring Leaders then Caps."""
    for currCode in ("L", "c"):
        medVal = _lookupMedianForCurrency(itemName, platformCode, currCode)
        if medVal is not None:
            return medVal, currCode
    return None, "L"


def _toggleStashSelection(stashRowID: int, widgetKey: str) -> None:
    selectedSet = set(st.session_state.get("vendorSelectedStashIDs") or set())
    if st.session_state.get(widgetKey):
        selectedSet.add(stashRowID)
    else:
        selectedSet.discard(stashRowID)
    st.session_state["vendorSelectedStashIDs"] = selectedSet


def _buildPublicTradeMarkdown(shopItems: list[dict]) -> str:
    """Generates clean copy-pasteable WTS markdown — intentionally omits private mule names."""
    activeRows = [row for row in shopItems if row["status"] == "ACTIVE"]
    if not activeRows:
        return ""

    grouped: dict[str, list[str]] = {}
    for row in activeRows:
        starsPrefix = f"[{'★' * int(row['star_count'])}] " if int(row.get("star_count") or 0) > 0 else ""
        priceParts: list[str] = []
        if row.get("price_each") is not None:
            priceParts.append(f"{_formatPriceDisplay(row['price_each'], row['currency'])} ea")
        if row.get("price_lot") is not None:
            priceParts.append(f"{_formatPriceDisplay(row['price_lot'], row['currency'])} lot")
        priceText = " / ".join(priceParts) if priceParts else row["currency"]
        lineStr = f"- {int(row['listed_qty']):,}x {starsPrefix}{row['display_name']} - {priceText}"
        if row.get("notes"):
            lineStr += f" ({row['notes']})"
        grouped.setdefault(row["item_type"], []).append(lineStr)

    outLines = ["**WTS - Personal Vendor Shop**", ""]
    for itemType in sorted(grouped.keys()):
        outLines.append(f"**{itemType}**")
        outLines.extend(grouped[itemType])
        outLines.append("")
    return "\n".join(outLines).strip()


@st.dialog("Add Selected Items to Vendor Shop", width="large")
def batchAddToShopDialog(selectedRows: list[dict], defaultPlatform: str) -> None:
    """
    Listings-style batch editor pre-filled with selected stash items (auto-filled to max qty,
    blank Price Each / Price Lot inputs, 1-click 90d median fill, and live Trading IQR checks).
    """
    _, catalogNames = getCachedCatalog()
    openNonce = int(st.session_state.get("vendorBatchNonce", 0))

    colCurr, colPlat, colFill = st.columns([1.45, 1.15, 1.15], vertical_alignment="bottom")
    with colCurr:
        currencyLabel = (
            st.segmented_control(
                "Currency",
                options=["Leaders (L)", "Caps (c)", "Offer"],
                default="Leaders (L)",
                key=f"batchCurr_{openNonce}",
            )
            or "Leaders (L)"
        )
    with colPlat:
        platformCode = (
            st.segmented_control(
                "Platform (Price Check)",
                options=["PC", "PS", "XB"],
                default=defaultPlatform if defaultPlatform in ("PC", "PS", "XB") else "PC",
                key=f"batchPlat_{openNonce}",
            )
            or "PC"
        )

    currCode = "L" if "Leaders" in currencyLabel else ("c" if "Caps" in currencyLabel else "OFFER")

    with colFill:
        fillMediansClicked = st.button(
            "Fill 90d Medians",
            width="stretch",
            disabled=(currCode == "OFFER"),
            help="Auto-fills Price Each using 90-day Trading medians for the selected platform & currency",
            key=f"btnBatchFillMed_{openNonce}",
        )

    # Identify custom-renamed items & duplicates already in My Vendor Shop
    customNamesList = [r["clean_name"] for r in selectedRows if int(r.get("is_custom_name") or 0)]
    existingByStashID: dict[int, dict] = {}
    for row in selectedRows:
        existing = shopDB.findExistingShopItem(
            ownerDiscordID=ownerID,
            characterName=row["character_name"],
            itemKey=row["item_key"],
            displayName=row["clean_name"],
        )
        if existing:
            existingByStashID[int(row["id"])] = existing

    if customNamesList:
        previewCustom = ", ".join(f"`{name}`" for name in customNamesList[:6])
        moreTag = f" (+{len(customNamesList) - 6} more)" if len(customNamesList) > 6 else ""
        st.info(
            f"**Unrecognized / Custom Name(s):** {previewCustom}{moreTag}. "
            "Click their cell in the **Item** column below and start typing to pick the official catalog item "
            "(your max quantity is preserved).",
            icon="🔍",
        )

    if existingByStashID:
        dupPreview = ", ".join(
            f"**{ex['display_name']}** ({ex['character_name']})"
            for ex in list(existingByStashID.values())[:5]
        )
        st.warning(
            f"**Already in your Vendor Shop:** {dupPreview}. Saving will update quantity & price in place "
            "instead of creating duplicates.",
            icon="⚠️",
        )

    # Initialize or update editor seed DataFrame cleanly inside the open modal
    seedStateKey = f"batchSeedRows_{openNonce}"
    verStateKey = f"batchTableVer_{openNonce}"
    if seedStateKey not in st.session_state:
        initRows: list[dict] = []
        for row in selectedRows:
            sID = int(row["id"])
            existing = existingByStashID.get(sID)
            maxQty = int(row["total_qty"])
            # Auto-fill max qty for new items; keep saved prices on duplicates, blank (None) for new items
            initRows.append(
                {
                    "_stashID": sID,
                    "Item": existing["display_name"] if existing else row["clean_name"],
                    "Quantity": maxQty,
                    "Price Each": float(existing["price_each"]) if (existing and existing.get("price_each") is not None) else None,
                    "Price Lot": float(existing["price_lot"]) if (existing and existing.get("price_lot") is not None) else None,
                }
            )
        st.session_state[seedStateKey] = initRows
        st.session_state[verStateKey] = 0

    if fillMediansClicked and currCode in ("L", "c"):
        filledRows: list[dict] = []
        for rowDict in st.session_state[seedStateKey]:
            medVal = _lookupMedianForCurrency(str(rowDict.get("Item") or ""), platformCode, currCode)
            updatedRow = {**rowDict}
            if medVal is not None:
                updatedRow["Price Each"] = medVal
            filledRows.append(updatedRow)
        st.session_state[seedStateKey] = filledRows
        st.session_state[verStateKey] = int(st.session_state.get(verStateKey, 0)) + 1

    # Ensure every pre-filled item name exists in the SelectboxColumn options so nothing blanks out
    extraNames = [
        str(r["Item"])
        for r in st.session_state[seedStateKey]
        if r.get("Item") and str(r["Item"]) not in catalogNames
    ]
    itemOptions = sorted(set(extraNames), key=str.lower) + catalogNames

    # Attach live read-only 90d median hint column for the chosen platform & currency
    displayRows: list[dict] = []
    for rDict in st.session_state[seedStateKey]:
        medVal = _lookupMedianForCurrency(str(rDict.get("Item") or ""), platformCode, currCode)
        displayRows.append(
            {
                "Item": rDict["Item"],
                "Quantity": rDict["Quantity"],
                "90d Median": _formatPriceDisplay(medVal, currCode) if medVal is not None else "N/A",
                "Price Each": rDict["Price Each"],
                "Price Lot": rDict["Price Lot"],
            }
        )

    st.markdown(
        f"**Selected Items ({len(displayRows)})** "
        f"*(Prices in **{currCode}**; leave Price Each / Price Lot blank if not set)*"
    )
    tableVer = int(st.session_state.get(verStateKey, 0))
    editedDF = st.data_editor(
        pd.DataFrame(displayRows),
        num_rows="fixed",
        width="stretch",
        hide_index=True,
        disabled=["90d Median"],
        column_config={
            "Item": st.column_config.SelectboxColumn(
                "Item",
                options=itemOptions,
                help="Click and start typing to map custom names or adjust item",
                required=True,
            ),
            "Quantity": st.column_config.NumberColumn(
                "Qty",
                min_value=1,
                step=1,
                format="%d",
                help="Auto-filled to max available in your stash",
            ),
            "90d Median": st.column_config.TextColumn(
                "90d Median",
                help=f"Read-only 90-day {platformCode} median in {currCode} from Trading analytics",
            ),
            "Price Each": st.column_config.NumberColumn(
                "Price Each",
                min_value=0.0,
                step=0.5,
                help="Leave blank or click & type directly",
            ),
            "Price Lot": st.column_config.NumberColumn(
                "Price Lot",
                min_value=0.0,
                step=1.0,
                help="Optional bulk price for the full quantity",
            ),
        },
        key=f"batchShopEditor_{openNonce}_{tableVer}",
    )

    # Keep session seed aligned with edits so clicking 'Fill 90d Medians' preserves custom item/qty choices
    syncedSeed: list[dict] = []
    for idx, origRow in enumerate(st.session_state[seedStateKey]):
        if idx < len(editedDF):
            edRow = editedDF.iloc[idx]
            rawEach = edRow["Price Each"]
            rawLot = edRow["Price Lot"]
            syncedSeed.append(
                {
                    "_stashID": origRow["_stashID"],
                    "Item": str(edRow["Item"] or origRow["Item"]),
                    "Quantity": max(1, int(edRow["Quantity"])) if pd.notna(edRow["Quantity"]) else origRow["Quantity"],
                    "Price Each": None if pd.isna(rawEach) else float(rawEach),
                    "Price Lot": None if pd.isna(rawLot) else float(rawLot),
                }
            )
    st.session_state[seedStateKey] = syncedSeed

    # Live Totals Row (matching Create New Listing)
    qtySeries = pd.to_numeric(editedDF["Quantity"], errors="coerce").fillna(1)
    eachSeries = pd.to_numeric(editedDF["Price Each"], errors="coerce")
    lotSeries = pd.to_numeric(editedDF["Price Lot"], errors="coerce")

    totalQty = int(qtySeries.sum())
    totalEachVal = float((qtySeries * eachSeries.fillna(0.0)).sum())
    totalLotVal = float(lotSeries.fillna(0.0).sum())

    cTot1, cTot2, cTot3 = st.columns(3)
    cTot1.caption(f"**Total Qty:** {totalQty:,}")
    cTot2.caption(f"**Total (Qty × Each):** {totalEachVal:,.2f} {currCode}")
    cTot3.caption(f"**Total Lot:** {totalLotVal:,.2f} {currCode}")

    # Live Read-Only Trading Price Integrity Check (median / ±40% soft warnings / IQR Min-Max bounds)
    if currCode in ("L", "c"):
        pricedDraftRows = [
            {
                "Item": r["Item"],
                "Quantity": r["Quantity"],
                "Price Each": r["Price Each"],
                "Price Lot": r["Price Lot"],
            }
            for r in syncedSeed
            if (r["Price Each"] is not None and r["Price Each"] > 0)
            or (r["Price Lot"] is not None and r["Price Lot"] > 0)
        ]
        if pricedDraftRows:
            refMap = getCachedPriceRefMap(platformCode)
            priceCheck = evaluateDraftPricing(
                items=pricedDraftRows,
                platform=platformCode,
                currency=currCode,
                referenceMap=refMap,
            )
            if priceCheck["hardOutliers"]:
                outlierLines = "\n".join(f"- {o['message']}" for o in priceCheck["hardOutliers"])
                st.warning(
                    f"**Outside 90-Day {platformCode} IQR Range (Heads-Up):**\n\n{outlierLines}",
                    icon="🛡️",
                )
            elif priceCheck["softWarnings"]:
                warnLines = "\n".join(f"- {w['message']}" for w in priceCheck["softWarnings"])
                st.info(
                    f"**Price Check (±40% from 90-Day {platformCode} Median):**\n\n{warnLines}",
                    icon="⚠️",
                )
            else:
                st.caption(f"✅ Entered price(s) are within normal 90-day {platformCode} Trading ranges.")

    batchNotes = st.text_input(
        "Optional note applied to these items",
        value="",
        placeholder="e.g. Open to leader offers or bulk discount",
        key=f"batchNotes_{openNonce}",
    )

    st.divider()
    colCancel, colSave = st.columns(2)
    with colCancel:
        if st.button("Cancel", width="stretch", key=f"btnBatchCancel_{openNonce}"):
            st.rerun()
    with colSave:
        if st.button(
            f"Add {len(syncedSeed)} Item(s) to Vendor Shop",
            type="primary",
            width="stretch",
            key=f"btnBatchConfirm_{openNonce}",
        ):
            stashByID = {int(r["id"]): r for r in selectedRows}
            savedCount = 0
            for itemEntry in syncedSeed:
                origStash = stashByID.get(int(itemEntry["_stashID"]))
                if not origStash:
                    continue
                availQty = int(origStash["total_qty"])
                listedQty = max(1, min(int(itemEntry["Quantity"]), availQty))
                finalEach = (
                    None
                    if (currCode == "OFFER" or itemEntry["Price Each"] is None or itemEntry["Price Each"] <= 0)
                    else float(itemEntry["Price Each"])
                )
                finalLot = (
                    None
                    if (currCode == "OFFER" or itemEntry["Price Lot"] is None or itemEntry["Price Lot"] <= 0)
                    else float(itemEntry["Price Lot"])
                )
                shopDB.upsertShopItem(
                    ownerDiscordID=ownerID,
                    characterName=origStash["character_name"],
                    itemKey=origStash["item_key"],
                    displayName=str(itemEntry["Item"]).strip() or origStash["clean_name"],
                    itemType=origStash["item_type"],
                    starCount=int(origStash.get("star_count") or 0),
                    availableQty=availQty,
                    listedQty=listedQty,
                    currency=currCode,
                    priceEach=finalEach,
                    priceLot=finalLot,
                    status="ACTIVE",
                    notes=batchNotes,
                )
                savedCount += 1

            st.session_state["vendorSelectedStashIDs"] = set()
            st.toast(f"Saved {savedCount} item(s) to your Vendor Shop!")
            st.rerun()


@st.dialog("Edit Vendor Shop Item", width="medium")
def editShopItemDialog(shopRow: dict) -> None:
    maxQty = max(int(shopRow["available_qty"]), int(shopRow["listed_qty"]), 1)
    st.caption(
        f"**{shopRow['display_name']}** • Character (private): **{shopRow['character_name']}** • "
        f"In Stash: **{int(shopRow['available_qty']):,}**"
    )

    colQty, colCurr, colStat = st.columns([1.0, 1.0, 1.0])
    with colQty:
        newQty = st.number_input(
            "Listed Quantity",
            min_value=1,
            max_value=max(maxQty, 999999),
            value=int(shopRow["listed_qty"]),
            step=1,
            key=f"editShopQty_{shopRow['id']}",
        )
    with colCurr:
        currOptions = ["L", "c", "OFFER"]
        currIdx = currOptions.index(shopRow["currency"]) if shopRow["currency"] in currOptions else 0
        newCurr = st.selectbox(
            "Currency",
            options=currOptions,
            index=currIdx,
            key=f"editShopCurr_{shopRow['id']}",
        )
    with colStat:
        statOptions = ["ACTIVE", "PAUSED"]
        statIdx = statOptions.index(shopRow["status"]) if shopRow["status"] in statOptions else 0
        newStatus = st.selectbox(
            "Status",
            options=statOptions,
            index=statIdx,
            key=f"editShopStat_{shopRow['id']}",
        )

    colEach, colLot = st.columns(2)
    with colEach:
        newEach = st.number_input(
            "Price Each",
            min_value=0.0,
            value=float(shopRow["price_each"]) if shopRow.get("price_each") is not None else None,
            step=0.5,
            placeholder="Leave blank or type price...",
            disabled=(newCurr == "OFFER"),
            key=f"editShopEach_{shopRow['id']}",
        )
    with colLot:
        newLot = st.number_input(
            "Bulk / Price Lot",
            min_value=0.0,
            value=float(shopRow["price_lot"]) if shopRow.get("price_lot") is not None else None,
            step=1.0,
            placeholder="Optional bulk total...",
            disabled=(newCurr == "OFFER"),
            key=f"editShopLot_{shopRow['id']}",
        )

    newNotes = st.text_input(
        "Optional note",
        value=str(shopRow.get("notes") or ""),
        key=f"editShopNotes_{shopRow['id']}",
    )

    if st.button("Save Changes", type="primary", width="stretch", key=f"btnSaveEditShop_{shopRow['id']}"):
        shopDB.updateShopItem(
            shopItemID=int(shopRow["id"]),
            ownerDiscordID=ownerID,
            listedQty=int(newQty),
            currency=newCurr,
            priceEach=None if (newCurr == "OFFER" or newEach is None or newEach <= 0) else float(newEach),
            priceLot=None if (newCurr == "OFFER" or newLot is None or newLot <= 0) else float(newLot),
            status=newStatus,
            notes=newNotes,
        )
        st.toast("Shop item updated!")
        st.rerun()


@st.dialog("Add Manual Shop Item", width="medium")
def addManualItemDialog(existingChars: list[str], platformCode: str) -> None:
    _, catalogNames = getCachedCatalog()
    charChoices = existingChars if existingChars else ["Main"]

    colChar, colType, colStars = st.columns([1.1, 1.0, 0.8])
    with colChar:
        charName = st.selectbox("Character / Mule (private)", options=charChoices, key="manChar")
    with colType:
        itemType = st.selectbox(
            "Category",
            options=["MODS", "NOTES", "APPAREL", "AID", "WEAPON", "ARMOR", "JUNK", "AMMO", "MISC"],
            key="manType",
        )
    with colStars:
        starCount = st.selectbox(
            "Stars",
            options=[0, 1, 2, 3, 4],
            format_func=lambda s: "None" if s == 0 else "★" * s,
            key="manStars",
        )

    itemName = st.selectbox(
        "Select item from catalog",
        options=catalogNames if catalogNames else ["Custom Item"],
        key="manItemName",
    )
    suggestedMed, suggestedCurr = _lookupBestMedianSuggestion(itemName, platformCode)
    if suggestedMed is not None:
        st.caption(
            f"💡 90-day {platformCode} median reference: **{_formatPriceDisplay(suggestedMed, suggestedCurr)} each**"
        )

    colQty, colCurr = st.columns(2)
    with colQty:
        qtyVal = st.number_input("Quantity", min_value=1, value=1, step=1, key="manQty")
    with colCurr:
        currOptions = ["L", "c", "OFFER"]
        currCode = st.selectbox(
            "Currency",
            options=currOptions,
            index=currOptions.index(suggestedCurr) if suggestedCurr in currOptions else 0,
            key="manCurr",
        )

    colEach, colLot = st.columns(2)
    with colEach:
        priceEach = st.number_input(
            "Price Each",
            min_value=0.0,
            value=None,
            step=0.5,
            placeholder=(f"e.g. {suggestedMed:g}" if suggestedMed is not None else "Type unit price..."),
            disabled=(currCode == "OFFER"),
            key="manEach",
        )
    with colLot:
        priceLot = st.number_input(
            "Bulk / Price Lot",
            min_value=0.0,
            value=None,
            step=1.0,
            placeholder="Optional bulk total...",
            disabled=(currCode == "OFFER"),
            key="manLot",
        )

    notesText = st.text_input("Optional note", key="manNotes")

    if st.button("Add to Shop", type="primary", width="stretch", key="btnSaveManualShop"):
        manualKey = f"manual|{buildCleanLookupKey(itemName)}|{itemType}|{starCount}"
        shopDB.upsertShopItem(
            ownerDiscordID=ownerID,
            characterName=charName,
            itemKey=manualKey,
            displayName=itemName,
            itemType=itemType,
            starCount=int(starCount),
            availableQty=int(qtyVal),
            listedQty=int(qtyVal),
            currency=currCode,
            priceEach=None if (currCode == "OFFER" or priceEach is None or priceEach <= 0) else float(priceEach),
            priceLot=None if (currCode == "OFFER" or priceLot is None or priceLot <= 0) else float(priceLot),
            status="ACTIVE",
            notes=notesText,
        )
        st.toast(f"Added {int(qtyVal):,}x {itemName} to your Vendor Shop!")
        st.rerun()


# --- Page Header ---
renderPageHeading(
    "vendor",
    "Vendor Shop (Admin Prototype)",
    "Private personal storefront & Invent-O-Matic-Stash inventory sync, completely isolated from public Listings & Trading.",
)

adminBadgeHTML = (
    f"<span class='m76-pill m76-pill-bundle'>{getIconSVG('admin', 14)}<span>ADMIN-ONLY SANDBOX</span></span> "
    f"{buildPillHTML('ISOLATED DB', 'platform')}"
)
st.markdown(f"<div style='margin-bottom:0.85rem;'>{adminBadgeHTML}</div>", unsafe_allow_html=True)

charImports = shopDB.listCharacterImports(ownerID)
savedCharNames = [c["character_name"] for c in charImports]
allShopItems = shopDB.listShopItems(ownerID)

colTabs, colPlatRef = st.columns([2.6, 1.0], vertical_alignment="center")
with colTabs:
    activeSection = (
        st.segmented_control(
            "Vendor Shop Section",
            options=[f"My Vendor Shop ({len(allShopItems)})", "Stash & Import"],
            default=f"My Vendor Shop ({len(allShopItems)})" if allShopItems else "Stash & Import",
            key="vendorShopSectionCtrl",
            label_visibility="collapsed",
        )
        or "Stash & Import"
    )
with colPlatRef:
    priceRefPlatform = st.selectbox(
        "Price suggestion platform",
        options=["PC", "PS", "XB"],
        index=0,
        key="vendorShopRefPlatform",
        label_visibility="collapsed",
        help="Read-only platform used for 90-day median & IQR price checks",
    )

st.divider()

# ==============================================================================
# TAB 1: MY VENDOR SHOP (Persistent Storefront)
# ==============================================================================
if activeSection.startswith("My Vendor Shop"):
    colHdrLeft, colHdrRight = st.columns([3.2, 1.2], vertical_alignment="center")
    with colHdrLeft:
        st.caption(
            "Character / Mule badges are **private to you** so you know which character holds each item "
            "(omitted automatically when copying your public trade list)."
        )
    with colHdrRight:
        if st.button("+ Add Manual Item", type="primary", width="stretch", key="btnAddManualVendorItem"):
            addManualItemDialog(savedCharNames, priceRefPlatform)

    if not allShopItems:
        st.info(
            "Your Vendor Shop is empty. Switch to **Stash & Import** to upload an `itemsmod.ini` export "
            "(or click **+ Add Manual Item** above)."
        )
    else:
        shopSearch = st.text_input(
            "Search your Vendor Shop",
            placeholder="Search by item name or notes...",
            type="search",
            live="300ms",
            key="vendorShopSearch",
        ).strip().lower()

        colFChar, colFType, colFStat = st.columns([1.2, 1.1, 1.0])
        with colFChar:
            shopCharFilter = st.selectbox(
                "Character / Mule",
                options=["All Characters"] + sorted({r["character_name"] for r in allShopItems}),
                key="vendorShopCharFilter",
            )
        with colFType:
            shopTypeFilter = st.selectbox(
                "Category",
                options=["All"] + sorted({r["item_type"] for r in allShopItems}),
                key="vendorShopTypeFilter",
            )
        with colFStat:
            shopStatFilter = st.selectbox(
                "Status",
                options=["All", "ACTIVE", "PAUSED"],
                key="vendorShopStatFilter",
            )

        filteredShop = [
            row
            for row in allShopItems
            if (shopCharFilter == "All Characters" or row["character_name"] == shopCharFilter)
            and (shopTypeFilter == "All" or row["item_type"] == shopTypeFilter)
            and (shopStatFilter == "All" or row["status"] == shopStatFilter)
            and (
                not shopSearch
                or shopSearch in row["display_name"].lower()
                or shopSearch in str(row.get("notes") or "").lower()
            )
        ]

        st.caption(f"Showing **{len(filteredShop):,}** of **{len(allShopItems):,}** shop item(s).")

        for sRow in filteredShop:
            sID = int(sRow["id"])
            isActive = sRow["status"] == "ACTIVE"
            statPill = buildPillHTML("ACTIVE", "wts") if isActive else buildPillHTML("PAUSED", "partial")
            typePill = buildPillHTML(sRow["item_type"], "platform")
            starsPill = _formatStarsPill(int(sRow.get("star_count") or 0))
            mulePill = buildPillHTML(f"Mule: {sRow['character_name']}", "currency")

            eachStr = _formatPriceDisplay(sRow.get("price_each"), sRow["currency"])
            lotStr = _formatPriceDisplay(sRow.get("price_lot"), sRow["currency"]) if sRow.get("price_lot") is not None else "N/A"
            notesHTML = (
                f"<div style='opacity:0.76; font-size:0.84rem; margin-top:0.2rem;'>Note: {escape(sRow['notes'])}</div>"
                if sRow.get("notes")
                else ""
            )

            with st.container(border=True):
                colInfo, colQtyBtns, colActions = st.columns([3.0, 1.15, 1.35], vertical_alignment="center")
                with colInfo:
                    st.markdown(
                        f"<div style='margin-bottom:0.85rem;'>"
                        f"<div style='display:flex; flex-wrap:wrap; gap:0.3rem; margin-bottom:0.35rem;'>"
                        f"{statPill} {typePill} {starsPill} {mulePill}</div>"
                        f"<div style='font-size:1.05rem; font-weight:700;'>"
                        f"{int(sRow['listed_qty']):,}x {escape(sRow['display_name'])}</div>"
                        f"<div style='opacity:0.84; font-size:0.88rem; margin-top:0.15rem;'>"
                        f"Each: <strong>{escape(eachStr)}</strong> • Bulk: <strong>{escape(lotStr)}</strong> • "
                        f"In Stash: <strong>{int(sRow['available_qty']):,}</strong></div>"
                        f"{notesHTML}"
                        f"</div>",
                        unsafe_allow_html=True,
                    )
                with colQtyBtns:
                    bMinus, bPlus = st.columns(2)
                    with bMinus:
                        if st.button("−1", width="stretch", disabled=int(sRow["listed_qty"]) <= 1, key=f"btnQtyMinus_{sID}"):
                            shopDB.updateShopItem(
                                sID, ownerID, int(sRow["listed_qty"]) - 1, sRow["currency"],
                                sRow.get("price_each"), sRow.get("price_lot"), sRow["status"], sRow.get("notes") or "",
                            )
                            st.rerun()
                    with bPlus:
                        if st.button("+1", width="stretch", key=f"btnQtyPlus_{sID}"):
                            shopDB.updateShopItem(
                                sID, ownerID, int(sRow["listed_qty"]) + 1, sRow["currency"],
                                sRow.get("price_each"), sRow.get("price_lot"), sRow["status"], sRow.get("notes") or "",
                            )
                            st.rerun()
                with colActions:
                    bEdit, bDel = st.columns(2)
                    with bEdit:
                        if st.button("Edit", width="stretch", key=f"btnEditShop_{sID}"):
                            editShopItemDialog(sRow)
                    with bDel:
                        if st.button("Remove", width="stretch", key=f"btnDelShop_{sID}"):
                            shopDB.deleteShopItem(sID, ownerID)
                            st.toast(f"Removed {sRow['display_name']} from shop.")
                            st.rerun()

        with st.expander("📋 Export Public Trade List (Markdown, Character/Mule Names Stripped)", expanded=False):
            exportMD = _buildPublicTradeMarkdown(filteredShop)
            if exportMD:
                st.code(exportMD, language="markdown")
            else:
                st.caption("No ACTIVE items in the current filter to export.")

# ==============================================================================
# TAB 2: STASH & IMPORT (Invent-O-Matic-Stash Upload & Multi-Select Browser)
# ==============================================================================
else:
    with st.container(border=True):
        st.markdown("#### Upload Invent-O-Matic-Stash Export (`itemsmod.ini` / `.csv` / `.json`)")
        st.caption(
            "Auto-detects **JSON** or **CSV/INI** (`,`, `;`, tab, `|`). Re-uploading to the same character slot "
            "updates quantities and automatically drops items no longer in your inventory (qty 0)."
        )

        colCharInput, colFileUpload = st.columns([1.2, 2.2], vertical_alignment="bottom")
        with colCharInput:
            targetCharName = st.text_input(
                "Character / Mule Label (private to you)",
                value=savedCharNames[0] if savedCharNames else "Main",
                placeholder="e.g. Main, Heavy Mule, Mod Mule...",
                key="stashUploadCharName",
            )
        with colFileUpload:
            uploadedFile = st.file_uploader(
                "Choose itemsmod.ini, CSV, or JSON export",
                type=["ini", "csv", "json", "txt"],
                key="stashFileUploader",
            )

        if uploadedFile is not None:
            if st.button("Sync Character Stash", type="primary", key="btnRunStashImport"):
                try:
                    catalogMap, _ = getCachedCatalog()
                    parsedResult = parseInventoryExport(uploadedFile.getvalue(), catalogLookup=catalogMap)
                    if not parsedResult["items"]:
                        st.warning("No non-zero items were found in that export file.")
                    else:
                        chosenChar = targetCharName.strip() or parsedResult.get("detectedCharacter") or "Main"
                        syncStats = shopDB.replaceCharacterStash(
                            ownerDiscordID=ownerID,
                            characterName=chosenChar,
                            parsedItems=parsedResult["items"],
                            sourceFilename=uploadedFile.name,
                            detectedFormat=parsedResult["format"],
                            rawRowCount=parsedResult["rawRowCount"],
                        )
                        st.session_state["vendorSelectedStashIDs"] = set()
                        delimInfo = (
                            f"CSV ({repr(parsedResult['delimiter'])})"
                            if parsedResult["format"] == "csv"
                            else "JSON"
                        )
                        st.toast(
                            f"Synced {syncStats['importedCount']:,} items for {chosenChar} ({delimInfo}) • "
                            f"{syncStats['updatedShopCount']} shop updated • {syncStats['droppedShopCount']} sold-out dropped!"
                        )
                        st.rerun()
                except ValueError as err:
                    st.error(str(err))

    # Saved character slots overview
    if charImports:
        st.markdown("#### Synced Character Slots (Private)")
        slotCols = st.columns(min(3, len(charImports)))
        for idx, slotInfo in enumerate(charImports):
            with slotCols[idx % len(slotCols)]:
                with st.container(border=True, height="stretch"):
                    cName = slotInfo["character_name"]
                    impDate = str(slotInfo.get("imported_at") or "")[:16].replace("T", " ") + " UTC"
                    st.markdown(
                        f"<div style='margin-bottom:0.75rem;'>"
                        f"<div style='font-weight:700; font-size:1.0rem;'>{escape(cName)}</div>"
                        f"<div style='opacity:0.8; font-size:0.84rem;'>"
                        f"<strong>{int(slotInfo['item_count']):,}</strong> unique items "
                        f"({int(slotInfo['raw_row_count']):,} raw rows • {escape(str(slotInfo.get('detected_format') or 'csv').upper())})<br/>"
                        f"Synced {escape(impDate)}</div>"
                        f"</div>",
                        unsafe_allow_html=True,
                    )
                    if st.button("Delete Slot", width="stretch", key=f"btnDelSlot_{cName}"):
                        shopDB.deleteCharacterSlot(ownerID, cName)
                        st.session_state["vendorSelectedStashIDs"] = set()
                        st.toast(f"Deleted character slot '{cName}'.")
                        st.rerun()

    # Browse parsed stash items & multi-select into Vendor Shop
    allStashItems = shopDB.listStashItems(ownerID)
    if not allStashItems:
        st.info("No stash data imported yet. Upload an `itemsmod.ini` file above to get started.")
    else:
        # Auto-prune any stale selection IDs after slot deletion/re-sync
        validStashByID = {int(r["id"]): r for r in allStashItems}
        activeSelectedIDs = {
            sid for sid in (st.session_state.get("vendorSelectedStashIDs") or set())
            if sid in validStashByID and int(validStashByID[sid].get("is_tradable") or 0)
        }
        st.session_state["vendorSelectedStashIDs"] = activeSelectedIDs

        st.divider()
        colBrowseHdr, colClearSel = st.columns([3.4, 1.1], vertical_alignment="center")
        with colBrowseHdr:
            st.subheader("Browse Synced Inventory")
            st.caption(
                "Tick **Select** on as many items as you want (persists across searches & pages), "
                "then click the floating **Add to Shop** button in the bottom-right corner."
            )
        with colClearSel:
            if activeSelectedIDs:
                if st.button(
                    f"Clear Selection ({len(activeSelectedIDs)})",
                    width="stretch",
                    key="btnClearStashSelection",
                ):
                    st.session_state["vendorSelectedStashIDs"] = set()
                    st.rerun()

        stashSearch = st.text_input(
            "Filter inventory by item name",
            placeholder="e.g. Aegis, Arms Keeper, Serum, Plan, Marine Wetsuit, Backwoodsman...",
            type="search",
            live="300ms",
            key="stashBrowseSearch",
        ).strip().lower()

        with st.expander(
            "Inventory Filters",
            expanded=not isMobileRequest(),
            key="stashFiltersExpander",
        ):
            cChar, cType, cStars, cTrad, cCust = st.columns(
                [1.1, 1.0, 0.85, 0.95, 1.05],
                vertical_alignment="bottom",
            )
            with cChar:
                fChar = st.selectbox(
                    "Character",
                    options=["All Characters"] + sorted({r["character_name"] for r in allStashItems}),
                    key="stashFilterChar",
                )
            with cType:
                fType = st.selectbox(
                    "Category",
                    options=["All"] + sorted({r["item_type"] for r in allStashItems}),
                    key="stashFilterType",
                )
            with cStars:
                fStars = st.selectbox(
                    "Stars",
                    options=["All", "★1", "★2", "★3", "★4", "Non-Legendary"],
                    key="stashFilterStars",
                )
            with cTrad:
                tradableOnly = st.checkbox("Tradable Only", value=True, key="stashFilterTradable")
            with cCust:
                customOnly = st.checkbox("Custom / Unmatched", value=False, key="stashFilterCustom")

        filteredStash = []
        for row in allStashItems:
            if fChar != "All Characters" and row["character_name"] != fChar:
                continue
            if fType != "All" and row["item_type"] != fType:
                continue
            sCnt = int(row.get("star_count") or 0)
            if fStars == "Non-Legendary" and sCnt != 0:
                continue
            elif fStars.startswith("★") and sCnt != int(fStars[1:]):
                continue
            if tradableOnly and not int(row.get("is_tradable") or 0):
                continue
            if customOnly and not int(row.get("is_custom_name") or 0):
                continue
            if stashSearch and stashSearch not in row["clean_name"].lower() and stashSearch not in row["raw_name"].lower():
                continue
            filteredStash.append(row)

        shopByCharKey = {
            (r["character_name"], r["item_key"]): r for r in allShopItems
        }

        pageSize = 35
        totalPages = max(1, (len(filteredStash) + pageSize - 1) // pageSize)
        colCount, colPage = st.columns([3.0, 1.0], vertical_alignment="center")
        with colCount:
            st.caption(
                f"Showing **{len(filteredStash):,}** matching item(s)"
                + (f" • **{len(activeSelectedIDs)}** selected" if activeSelectedIDs else "")
            )
        with colPage:
            pageNum = (
                st.number_input("Page", min_value=1, max_value=totalPages, value=1, step=1, key="stashPageNum")
                if totalPages > 1
                else 1
            )

        startIdx = (int(pageNum) - 1) * pageSize
        pageSlice = filteredStash[startIdx : startIdx + pageSize]

        for row in pageSlice:
            rowID = int(row["id"])
            isTrad = bool(int(row.get("is_tradable") or 0))
            isListed = (row["character_name"], row["item_key"]) in shopByCharKey
            typePill = buildPillHTML(row["item_type"], "platform")
            starsPill = _formatStarsPill(int(row.get("star_count") or 0))
            charPill = buildPillHTML(row["character_name"], "currency")
            customPill = buildPillHTML("⚠ CUSTOM NAME", "partial") if int(row.get("is_custom_name") or 0) else ""
            nonTradPill = buildPillHTML("NON-TRADABLE", "cancelled") if not isTrad else ""
            listedPill = buildPillHTML("✓ IN SHOP", "completed") if isListed else ""

            medPrice, medCurr = _lookupBestMedianSuggestion(row["clean_name"], priceRefPlatform)
            medHint = (
                f" • {priceRefPlatform} 90d median: <strong>{escape(_formatPriceDisplay(medPrice, medCurr))}</strong>"
                if medPrice is not None
                else ""
            )

            locParts: list[str] = []
            if int(row.get("inv_qty") or 0) > 0:
                locParts.append(f"{int(row['inv_qty']):,} Inv")
            if int(row.get("stash_qty") or 0) > 0:
                locParts.append(f"{int(row['stash_qty']):,} Stash")
            locBreakdown = " + ".join(locParts) or f"{int(row['total_qty']):,} total"

            with st.container(border=True):
                cLeft, cRight = st.columns([4.4, 1.0], vertical_alignment="center")
                with cLeft:
                    st.markdown(
                        f"<div style='margin-bottom:0.85rem;'>"
                        f"<div style='display:flex; flex-wrap:wrap; gap:0.3rem; margin-bottom:0.3rem;'>"
                        f"{typePill} {starsPill} {charPill} {listedPill} {customPill} {nonTradPill}</div>"
                        f"<div style='font-size:1.0rem; font-weight:700;'>"
                        f"{int(row['total_qty']):,}x {escape(row['clean_name'])}</div>"
                        f"<div style='opacity:0.78; font-size:0.84rem;'>{escape(locBreakdown)}{medHint}</div>"
                        f"</div>",
                        unsafe_allow_html=True,
                    )
                with cRight:
                    chkKey = f"chkSelectStash_{rowID}"
                    st.checkbox(
                        "Select",
                        value=(rowID in activeSelectedIDs),
                        disabled=not isTrad,
                        key=chkKey,
                        on_change=_toggleStashSelection,
                        args=(rowID, chkKey),
                    )

        # Floating bottom-right action pill (only shown when 1+ items are selected)
        if activeSelectedIDs:
            selectedRowsList = [
                validStashByID[sid]
                for sid in sorted(activeSelectedIDs)
                if sid in validStashByID
            ]
            if st.button(
                f"Add to Shop ({len(selectedRowsList)})",
                type="primary",
                key="btnFloatingAddToShop",
            ):
                st.session_state["vendorBatchNonce"] = int(st.session_state.get("vendorBatchNonce", 0)) + 1
                batchAddToShopDialog(selectedRowsList, priceRefPlatform)
