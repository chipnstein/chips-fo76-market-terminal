from datetime import datetime, timezone
from html import escape
import io
import json
import math

import pandas as pd
from PIL import Image
import streamlit as st

from dashboard.auth import (
    handle_discord_callback,
    logout_discord,
    renderDiscordLoginButton,
)
from dashboard.icons import getIconSVG, renderPageHeading
from dashboard.theme import buildPillHTML, buildPlatformPillHTML, isMobileRequest
from database.listings_db import ListingsDB
from database.personal_stash_db import (
    maxAccountSlots,
    maxAskingPrice,
    maxCharacterSlots,
    sanitizeAskingCurrency,
    sanitizeAskingPrice,
    validCurrencies,
    validPlatforms,
    validTradeTypes,
)
from utils.inventory_parser import loadCatalogLookup, parseInventoryExport
from utils.price_guard import buildMarketReferenceMap, normalizePriceKey
from utils.screenshot_ocr import (
    findTesseractBinary,
    hudModeLabels,
    loadOCRCatalogIndex,
    maxScreenshotsPerBatch,
    ocrUIPresets,
    preprocessScreenshot,
    renderCropOverlayPreview,
    scanScreenshotBatch,
    thresholdModeLabels,
)
from utils.stash_storage import (
    StashStore,
    pumpBrowserStashBridge,
    queueClearBrowserStash,
    syncRedditAutoMatches,
)
from utils.timezone_helper import formatLocalDateTime

itemCategories = [
    "Apparel",
    "Legendary Mod",
    "Plan / Recipe",
    "Weapon",
    "Armor / PA",
    "Bobblehead / Magazine",
    "Aid / Food / Chem",
    "Junk / Flux",
    "Ammo",
    "Misc / Collectibles",
    "Other",
]

currencyLabels = {
    "L": "Leaders (L)",
    "c": "Caps (c)",
    "OTHER": "Item / Other",
}


@st.cache_data(ttl=600)
def getCachedCatalogData() -> tuple[dict[str, str], list[str]]:
    return loadCatalogLookup()


@st.cache_data(ttl=600)
def getCachedOCRCatalogIndex() -> dict:
    return loadOCRCatalogIndex()


def getCachedCatalogNames() -> list[str]:
    _, sortedNames = getCachedCatalogData()
    return sortedNames


def mapParserTypeToStashCategory(parserType: str, itemName: str = "") -> str:
    """Maps Invent-O-Matic-Stash itemType codes into My Stash display categories."""
    upperType = str(parserType or "").upper()
    inferred = inferItemCategory(itemName)
    if inferred in ("Plan / Recipe", "Bobblehead / Magazine"):
        return inferred
    typeMap = {
        "APPAREL": "Apparel",
        "MODS": "Legendary Mod",
        "NOTES": "Plan / Recipe",
        "WEAPON": "Weapon",
        "ARMOR": "Armor / PA",
        "AID": "Aid / Food / Chem",
        "FOOD_WATER": "Aid / Food / Chem",
        "JUNK": "Junk / Flux",
        "AMMO": "Ammo",
        "MISC": "Misc / Collectibles",
        "HOLO": "Misc / Collectibles",
    }
    return typeMap.get(upperType, inferred)


def buildWTSTradeListMarkdown(
    itemsList: list[dict],
    platformCode: str,
    formatMode: str = "reddit",
    wantText: str = "Leaders / Offers",
    includeMedians: bool = False,
) -> str:
    """
    Formats stash items into a clean copy-ready Reddit (r/Market76) or Discord WTS post.
    Always strips private character/account names and merges identical items across characters.
    """
    if not itemsList:
        return ""

    # Consolidate duplicate (item_name, star_count) across character tabs so private mules stay hidden
    mergedByKey: dict[tuple[str, int], dict] = {}
    for it in itemsList:
        name = str(it.get("item_name") or "").strip()
        if not name:
            continue
        stars = max(0, min(4, int(it.get("star_count") or 0)))
        qty = max(1, int(it.get("qty") or 1))
        cat = str(it.get("item_type") or "Other").strip() or "Other"
        askingVal = sanitizeAskingPrice(it.get("asking_price"))
        askingCurr = sanitizeAskingCurrency(it.get("asking_currency"))
        key = (name.lower(), stars)
        if key in mergedByKey:
            mergedByKey[key]["qty"] += qty
            prevAsking = mergedByKey[key]["askingPrice"]
            if askingVal is not None and (prevAsking is None or askingVal > prevAsking):
                mergedByKey[key]["askingPrice"] = askingVal
                mergedByKey[key]["askingCurrency"] = askingCurr
        else:
            mergedByKey[key] = {
                "name": name,
                "stars": stars,
                "qty": qty,
                "category": cat,
                "askingPrice": askingVal,
                "askingCurrency": askingCurr,
            }

    consolidated = sorted(
        mergedByKey.values(),
        key=lambda r: (r["category"].lower(), r["name"].lower(), -r["stars"]),
    )
    cleanWant = str(wantText or "Leaders / Offers").strip() or "Leaders / Offers"

    # Group cleanly by category
    grouped: dict[str, list[dict]] = {}
    for rec in consolidated:
        grouped.setdefault(rec["category"], []).append(rec)

    lines: list[str] = []
    if formatMode == "discord":
        lines.append("WTS")
        lines.append("")
        for catName, catItems in grouped.items():
            lines.append(f"__**{catName}**__")
            for rec in catItems:
                starTag = f" ({'★' * rec['stars']})" if rec["stars"] > 0 else ""
                qtyTag = f"{rec['qty']:,}x " if rec["qty"] > 1 else ""
                priceSuffix = ""
                if rec["askingPrice"] is not None:
                    priceSuffix = f" - {rec['askingPrice']}{rec['askingCurrency']} ea"
                elif includeMedians:
                    medVal, _, currCode = lookupItemMedianMax(rec["name"], platformCode)
                    if medVal is not None and currCode:
                        priceSuffix = f" *(~{_formatCompactNumber(medVal)} {currCode} ea)*"
                lines.append(f"• {qtyTag}{rec['name']}{starTag}{priceSuffix}")
            lines.append("")
    else:
        lines.append(f"[{platformCode}] H: Trade List ({len(consolidated)} items) W: {cleanWant}")
        lines.append("")
        for catName, catItems in grouped.items():
            lines.append(f"**{catName}**")
            for rec in catItems:
                starTag = f" ({'★' * rec['stars']})" if rec["stars"] > 0 else ""
                qtyTag = f"{rec['qty']:,}x " if rec["qty"] > 1 else ""
                priceSuffix = ""
                if rec["askingPrice"] is not None:
                    priceSuffix = f" - {rec['askingPrice']}{rec['askingCurrency']} ea"
                elif includeMedians:
                    medVal, _, currCode = lookupItemMedianMax(rec["name"], platformCode)
                    if medVal is not None and currCode:
                        priceSuffix = f" - ~{_formatCompactNumber(medVal)} {currCode} ea"
                lines.append(f"- {qtyTag}{rec['name']}{starTag}{priceSuffix}")
            lines.append("")

    return "\n".join(lines).strip()


@st.cache_data(ttl=600)
def getCachedPriceRefMap(platformCode: str) -> dict:
    """Read-only 90-day Trading reference stats (never writes to Trading or Listings)."""
    return buildMarketReferenceMap(platformCode)


def inferItemCategory(itemName: str) -> str:
    lowerName = str(itemName or "").lower()
    if lowerName.startswith("plan:") or lowerName.startswith("recipe:"):
        return "Plan / Recipe"
    if "bobblehead" in lowerName or any(
        mag in lowerName
        for mag in ("live & love", "backwoodsman", "guns and bullets", "tesla science", "grognak", "astoundingly", "tumblers", "unstoppables", "scouts' life", "u.s. covert")
    ):
        return "Bobblehead / Magazine"
    if any(k in lowerName for k in ("mask", "jumpsuit", "coat", "dress", "uniform", "hat", "hood", "outfit", "asylum", "jacket", "apparel", "suit")):
        return "Apparel"
    if any(k in lowerName for k in ("flux", "scrap", "junk", "adhesive", "lead", "acid", "oil", "steel", "copper", "aluminum")):
        return "Junk / Flux"
    if any(k in lowerName for k in ("ammo", "cell", "cartridge", "fuel", "core", ".45", ".50", "5.56", "2mm", "spike")):
        return "Ammo"
    if any(k in lowerName for k in ("mentats", "coffee", "nuka", "stimpak", "radaway", "sunshine", "honey", "serum", "stealth boy", "psychobuff", "overdrive")):
        return "Aid / Food / Chem"
    return "Other"


def _formatCompactNumber(val: float | None) -> str:
    if val is None:
        return "N/A"
    rounded = round(float(val), 2)
    if rounded.is_integer():
        return f"{int(rounded):,}"
    return f"{rounded:,.2f}".rstrip("0").rstrip(".")


def lookupItemMedianMax(itemName: str, platformCode: str) -> tuple[float | None, float | None, str | None]:
    """
    Returns (medianUnitPrice, maxUnitPrice, currencyCode) from Trading's 90-day IQR stats,
    preferring Leaders ('L') then Caps ('c'). Strictly read-only.
    """
    refMap = getCachedPriceRefMap(platformCode)
    normKey = normalizePriceKey(itemName)
    if not normKey:
        return None, None, None
    for currCode in ("L", "c"):
        stats = refMap.get((normKey, currCode))
        if stats and stats.get("median"):
            medVal = float(stats["median"])
            maxVal = float(stats.get("safeMax") or stats.get("rawMax") or medVal)
            return medVal, maxVal, currCode
    return None, None, None


def formatMedianMaxCell(medVal: float | None, maxVal: float | None, currCode: str | None) -> str:
    if medVal is None or not currCode:
        return "N/A"
    return f"{_formatCompactNumber(medVal)} / {_formatCompactNumber(maxVal)} {currCode}"


def computeStashTotals(itemsList: list[dict], platformCode: str) -> dict:
    """Computes total entries, total quantity, and potential Median/Max value totals in L and c."""
    totalUnits = 0
    leadersMed = 0.0
    leadersMax = 0.0
    capsMed = 0.0
    capsMax = 0.0
    pricedEntries = 0

    for it in itemsList:
        qty = max(1, int(it.get("qty") or 1))
        totalUnits += qty
        medVal, maxVal, currCode = lookupItemMedianMax(it["item_name"], platformCode)
        if medVal is not None and currCode == "L":
            leadersMed += medVal * qty
            leadersMax += (maxVal or medVal) * qty
            pricedEntries += 1
        elif medVal is not None and currCode == "c":
            capsMed += medVal * qty
            capsMax += (maxVal or medVal) * qty
            pricedEntries += 1

    return {
        "uniqueItems": len(itemsList),
        "totalUnits": totalUnits,
        "pricedEntries": pricedEntries,
        "leadersMed": leadersMed,
        "leadersMax": leadersMax,
        "capsMed": capsMed,
        "capsMax": capsMax,
    }


def _formatStarsBadge(starCount: int) -> str:
    stars = max(0, min(4, int(starCount or 0)))
    if stars <= 0:
        return ""
    return buildPillHTML("★" * stars, "bundle")


@st.fragment
def renderItemPriceCurrencyFragment(
    stashStore: StashStore,
    itemIDInt: int,
    itemName: str,
    initialAskingVal: int | None,
    initialAskingCurr: str,
    askScopeTag: str,
) -> None:
    """
    Isolated per-row fragment for My Price + Currency controls so editing a price
    or toggling Leaders/Caps persists to SQLite without refreshing the rest of the page.
    """
    askWidgetKey = f"stashAskInput_{askScopeTag}_{itemIDInt}"
    validStateKey = f"stashAskValid_{askScopeTag}_{itemIDInt}"
    currStateKey = f"stashAskCurr_{askScopeTag}_{itemIDInt}"

    if askWidgetKey not in st.session_state:
        st.session_state[askWidgetKey] = "" if initialAskingVal is None else str(initialAskingVal)
    if validStateKey not in st.session_state:
        st.session_state[validStateKey] = "" if initialAskingVal is None else str(initialAskingVal)
    if currStateKey not in st.session_state:
        st.session_state[currStateKey] = sanitizeAskingCurrency(initialAskingCurr)

    # Flush Guest Mode browser cache safely outside widget callbacks when needed
    if st.session_state.pop("_stashGuestNeedsBridgeFlush", False):
        st.rerun(scope="app")

    def _onPriceEdit() -> None:
        rawInput = str(st.session_state.get(askWidgetKey) or "").strip()
        if rawInput == "":
            stashStore.updateItemAskingPrice(itemIDInt, None)
            st.session_state[validStateKey] = ""
            if not stashStore.isCloudSynced:
                st.session_state["_stashGuestNeedsBridgeFlush"] = True
            return
        if not rawInput.isdigit():
            # Strictly whole numbers (0..40000) only - restore last valid value
            st.session_state[askWidgetKey] = str(st.session_state.get(validStateKey) or "")
            st.toast(f"Enter whole numbers only (0–{maxAskingPrice:,}).")
            return
        parsedVal = int(rawInput)
        if parsedVal > maxAskingPrice:
            parsedVal = maxAskingPrice
            st.session_state[askWidgetKey] = str(maxAskingPrice)
            st.toast(f"Max expected price is {maxAskingPrice:,}.")
        else:
            # Normalize leading zeros (e.g. "0050" -> "50", "00" -> "0")
            st.session_state[askWidgetKey] = str(parsedVal)
        st.session_state[validStateKey] = st.session_state[askWidgetKey]
        stashStore.updateItemAskingPrice(itemIDInt, parsedVal)
        if not stashStore.isCloudSynced:
            st.session_state["_stashGuestNeedsBridgeFlush"] = True

    def _onCurrencyToggle() -> None:
        nextCurrVal = "c" if sanitizeAskingCurrency(st.session_state.get(currStateKey)) == "L" else "L"
        st.session_state[currStateKey] = nextCurrVal
        stashStore.updateItemAskingCurrency(itemIDInt, nextCurrVal)
        if not stashStore.isCloudSynced:
            st.session_state["_stashGuestNeedsBridgeFlush"] = True

    curAskCurr = sanitizeAskingCurrency(st.session_state.get(currStateKey))
    colInp, colBtn = st.columns([0.88, 0.82], vertical_alignment="center")
    with colInp:
        st.text_input(
            f"My Price for {itemName}",
            label_visibility="collapsed",
            placeholder="0–40000",
            max_chars=5,
            key=askWidgetKey,
            on_change=_onPriceEdit,
        )
    with colBtn:
        currBtnLabel = "Leaders" if curAskCurr == "L" else "Caps"
        st.button(
            currBtnLabel,
            width="stretch",
            help="Click to switch between Leaders (L) and Caps (c)",
            key=f"stCurr_{askScopeTag}_{itemIDInt}",
            on_click=_onCurrencyToggle,
        )


# --- Auth & Dual Storage Boot ---
sessionUser = handle_discord_callback()
listingsDB = ListingsDB()
liveUser = listingsDB.getUserByID(sessionUser["discord_id"]) if sessionUser else None
if liveUser:
    st.session_state["discord_user"] = liveUser

ownerDiscordID = str(liveUser["discord_id"]) if liveUser else None
# Keep the invisible localStorage bridge inside a permanent container so unmounting it
# after hydration never shifts sibling element indices (e.g. resetting st.tabs on first rerun).
with st.container(key="t76StashBridgeSlot"):
    unsyncedBrowserSnap = pumpBrowserStashBridge(isSignedIn=bool(ownerDiscordID))
store = StashStore(ownerDiscordID=ownerDiscordID)
userSettings = store.getSettings()

# Initialize active platform / account / character selections cleanly
if "stashActivePlatform" not in st.session_state:
    savedPlat = userSettings.get("default_platform") or "PC"
    st.session_state["stashActivePlatform"] = savedPlat if savedPlat in validPlatforms else "PC"
if "stashActiveAccount" not in st.session_state:
    st.session_state["stashActiveAccount"] = 1
if "stashActiveCharSlot" not in st.session_state:
    st.session_state["stashActiveCharSlot"] = "ALL"


# --- Dialogs ---
@st.dialog("Sync Browser Stash to Your Account", width="small")
def syncBrowserStashDialog(browserSnapshot: dict) -> None:
    itemCount = len(browserSnapshot.get("items") or [])
    tradeCount = len(browserSnapshot.get("trades") or [])
    st.markdown(
        f"We found **{itemCount} stash item(s)** and **{tradeCount} logged trade(s)** saved in "
        "this browser's local cache from before you signed in."
    )
    st.caption(
        "You can merge them into your Discord-synced account right now, or keep the sync button "
        "visible in the header to do it later."
    )
    colMerge, colLater = st.columns(2)
    with colMerge:
        if st.button("Merge Into Account", type="primary", width="stretch", key="btnDlgMergeLocal"):
            summary = store.importSnapshotJSON(
                json.dumps(browserSnapshot),
                replaceExisting=False,
            )
            queueClearBrowserStash()
            st.toast(
                f"Synced {summary['items']} item(s) and {summary['trades']} trade(s) to your account!"
            )
            st.rerun()
    with colLater:
        if st.button("Maybe Later", width="stretch", key="btnDlgLaterLocal"):
            st.session_state["stashBrowserSyncPromptDismissed"] = True
            st.rerun()
    if st.button("Discard Browser Cache Copy", width="stretch", key="btnDlgDiscardLocal"):
        queueClearBrowserStash()
        st.toast("Cleared local browser stash cache.")
        st.rerun()


@st.dialog("Import JSON Backup", width="small")
def importBackupDialog() -> None:
    st.markdown("Restore or merge a previously exported **Terminal76.trade** stash JSON backup.")
    uploadedBackup = st.file_uploader(
        "Choose backup .json file",
        type=["json"],
        key="stashBackupUploader",
    )
    replaceMode = st.checkbox(
        "Replace my current stash & trade history (unchecked = merge safely)",
        value=False,
        key="stashBackupReplaceCheck",
    )
    if uploadedBackup is not None:
        if st.button("Import Backup", type="primary", width="stretch", key="btnRunBackupImport"):
            try:
                rawJSON = uploadedBackup.getvalue().decode("utf-8")
                res = store.importSnapshotJSON(rawJSON, replaceExisting=replaceMode)
                st.toast(
                    f"Backup imported: {res['items']} item(s), {res['trades']} trade(s)!"
                )
                st.rerun()
            except Exception as err:
                st.error(f"Could not import backup: {err}")


@st.dialog("Clear Character Data", width="small")
def clearCharacterDialog(
    platformCode: str,
    accountSlot: int,
    charSlot: int,
    charName: str,
    itemCount: int,
    totalUnits: int,
) -> None:
    st.markdown(
        f"**Target:** {escape(platformCode)} • Account {accountSlot} • "
        f"**{escape(charName)}** (Slot {charSlot})"
    )
    st.error(
        f"Warning: This will permanently delete **{itemCount:,} item(s)** ({totalUnits:,} total qty), "
        "including all custom asking prices and notes saved on this character. "
        "**This action cannot be undone.**"
    )
    st.caption(
        "Other characters, other accounts, and your Trade Tracker history will not be affected."
    )

    removeTabChoice = False
    if charSlot > 1:
        removeTabChoice = st.checkbox(
            f"Also remove the '{charName}' character tab (Slot {charSlot})",
            value=False,
            key=f"chkClearRemoveTab_{platformCode}_{accountSlot}_{charSlot}",
        )

    confirmedClear = st.checkbox(
        f"I understand this permanently clears {charName}'s inventory and cannot be undone",
        value=False,
        key=f"chkConfirmClearChar_{platformCode}_{accountSlot}_{charSlot}",
    )

    colConfirm, colCancel = st.columns(2)
    with colConfirm:
        if st.button(
            "Permanently Clear",
            type="primary",
            disabled=not confirmedClear,
            width="stretch",
            key=f"btnConfirmClearChar_{platformCode}_{accountSlot}_{charSlot}",
        ):
            clearRes = store.clearCharacterItems(
                platform=platformCode,
                accountSlot=accountSlot,
                charSlot=charSlot,
                removeCharTab=removeTabChoice,
            )
            st.session_state["stashSelectedExportIDs"] = set()
            st.session_state["stashInventoryPage"] = 1
            if clearRes.get("removedTab"):
                st.session_state["stashActiveCharSlot"] = "ALL"
                st.toast(
                    f"Cleared {clearRes['deletedItems']:,} item(s) and removed character tab '{charName}'."
                )
            else:
                st.toast(f"Cleared {clearRes['deletedItems']:,} item(s) from '{charName}'.")
            st.rerun()
    with colCancel:
        if st.button("Cancel", width="stretch", key=f"btnCancelClearChar_{platformCode}_{accountSlot}_{charSlot}"):
            st.rerun()


@st.dialog("Rename Character Tab", width="small")
def renameCharacterDialog(platformCode: str, accountSlot: int, charSlot: int, currentName: str) -> None:
    st.caption(f"{platformCode} • Account {accountSlot} • Slot {charSlot}")
    newNameInput = st.text_input(
        "Character / Mule Name",
        value=currentName,
        max_chars=32,
        placeholder="e.g. Main, Heavy Gunner, Plan Mule...",
        key=f"renameCharInput_{platformCode}_{accountSlot}_{charSlot}",
    )
    colSave, colCancel = st.columns(2)
    with colSave:
        if st.button("Save Name", type="primary", width="stretch", key="btnSaveCharRename"):
            if not newNameInput.strip():
                st.error("Character name cannot be blank.")
            else:
                store.renameCharacter(platformCode, accountSlot, charSlot, newNameInput.strip())
                st.toast(f"Renamed Slot {charSlot} to {newNameInput.strip()}!")
                st.rerun()
    with colCancel:
        if st.button("Cancel", width="stretch", key="btnCancelCharRename"):
            st.rerun()


@st.dialog("Add Item to Stash", width="medium")
def addStashItemDialog(
    platformCode: str,
    accountSlot: int,
    charactersList: list[dict],
    defaultCharSlot: int,
) -> None:
    catalogNames = getCachedCatalogNames()
    charOptions = [int(c["char_slot"]) for c in charactersList]
    charLabelMap = {int(c["char_slot"]): f"{c['char_name']} (Slot {c['char_slot']})" for c in charactersList}
    defaultIdx = charOptions.index(defaultCharSlot) if defaultCharSlot in charOptions else 0

    useCustom = st.checkbox(
        "Enter custom item name (not in catalog)",
        value=False,
        key="stashAddUseCustom",
    )
    if useCustom:
        chosenName = st.text_input(
            "Item Name",
            placeholder="e.g. Enclave Plasma Rifle (Aligned Auto / Reflex)",
            key="stashAddCustomName",
        )
    else:
        chosenName = st.selectbox(
            "Search Fallout 76 Catalog",
            options=catalogNames,
            index=None,
            placeholder=f"Type to search {len(catalogNames):,} Fallout 76 items...",
            key="stashAddCatalogSelect",
        )

    # Show read-only 90-day Median / Max preview as soon as an item is picked
    if chosenName:
        medPreview, maxPreview, currPreview = lookupItemMedianMax(chosenName, platformCode)
        st.caption(
            f"90-day {platformCode} Market Reference (Median / Max): "
            f"**{formatMedianMaxCell(medPreview, maxPreview, currPreview)}**"
        )

    colQty, colStars, colChar = st.columns([0.9, 1.0, 1.4])
    with colQty:
        qtyVal = st.number_input("Quantity", min_value=1, max_value=1000000, value=1, step=1, key="stashAddQty")
    with colStars:
        starVal = st.selectbox(
            "Legendary Stars",
            options=[0, 1, 2, 3, 4],
            format_func=lambda s: "None" if s == 0 else "★" * s,
            key="stashAddStars",
        )
    with colChar:
        targetChar = st.selectbox(
            "Character Tab",
            options=charOptions,
            index=defaultIdx,
            format_func=lambda slot: charLabelMap[slot],
            key="stashAddChar",
        )

    colCat, colAsk, colAskCurr = st.columns([1.3, 0.9, 0.85])
    with colCat:
        inferredCat = inferItemCategory(chosenName or "")
        catIdx = itemCategories.index(inferredCat) if inferredCat in itemCategories else len(itemCategories) - 1
        catVal = st.selectbox("Category", options=itemCategories, index=catIdx, key="stashAddCat")
    with colAsk:
        askRawInput = st.text_input(
            "Expected Price (0–40000)",
            placeholder="e.g. 450",
            max_chars=5,
            key="stashAddAskingPrice",
        )
    with colAskCurr:
        askCurrVal = st.selectbox(
            "Currency",
            options=["L", "c"],
            index=0,
            format_func=lambda c: "Leaders" if c == "L" else "Caps",
            key="stashAddAskingCurr",
        )
    notesVal = st.text_input("Notes (optional)", placeholder="Rolls, location, reserve note...", key="stashAddNotes")

    if st.button("Add to Stash", type="primary", width="stretch", key="btnConfirmAddStashItem"):
        cleanedAskText = askRawInput.strip()
        if not chosenName or not str(chosenName).strip():
            st.error("Please select or enter an item name.")
        elif cleanedAskText and (not cleanedAskText.isdigit() or int(cleanedAskText) > maxAskingPrice):
            st.error(f"Expected Price must be a whole number between 0 and {maxAskingPrice:,} (or left blank).")
        else:
            parsedAsk = int(cleanedAskText) if cleanedAskText else None
            store.addOrMergeStashItem(
                platform=platformCode,
                accountSlot=accountSlot,
                charSlot=targetChar,
                itemName=str(chosenName).strip(),
                qty=int(qtyVal),
                itemType=catVal,
                starCount=int(starVal),
                notes=notesVal,
                askingPrice=parsedAsk,
                askingCurrency=askCurrVal,
            )
            st.toast(f"Added {int(qtyVal)}x {str(chosenName).strip()} to {charLabelMap[targetChar]}!")
            st.rerun()


@st.dialog("Edit Stash Item", width="small")
def editStashItemDialog(itemRow: dict) -> None:
    st.markdown(f"**{escape(itemRow['item_name'])}**")
    colQty, colStars = st.columns(2)
    with colQty:
        newQty = st.number_input(
            "Quantity (0 deletes)",
            min_value=0,
            max_value=1000000,
            value=int(itemRow["qty"]),
            step=1,
            key=f"editStashQty_{itemRow['id']}",
        )
    with colStars:
        curStars = max(0, min(4, int(itemRow.get("star_count") or 0)))
        newStars = st.selectbox(
            "Legendary Stars",
            options=[0, 1, 2, 3, 4],
            index=curStars,
            format_func=lambda s: "None" if s == 0 else "★" * s,
            key=f"editStashStars_{itemRow['id']}",
        )
    curType = itemRow.get("item_type") or "Other"
    catIdx = itemCategories.index(curType) if curType in itemCategories else len(itemCategories) - 1
    newType = st.selectbox("Category", options=itemCategories, index=catIdx, key=f"editStashCat_{itemRow['id']}")
    curAsk = sanitizeAskingPrice(itemRow.get("asking_price"))
    curAskCurr = sanitizeAskingCurrency(itemRow.get("asking_currency"))
    colEditAsk, colEditCurr = st.columns([1.25, 0.85])
    with colEditAsk:
        newAskRaw = st.text_input(
            "Expected Price (0–40000)",
            value="" if curAsk is None else str(curAsk),
            max_chars=5,
            placeholder="0–40000",
            key=f"editStashAsk_{itemRow['id']}",
        )
    with colEditCurr:
        newAskCurr = st.selectbox(
            "Currency",
            options=["L", "c"],
            index=0 if curAskCurr == "L" else 1,
            format_func=lambda c: "Leaders" if c == "L" else "Caps",
            key=f"editStashCurr_{itemRow['id']}",
        )
    newNotes = st.text_input("Notes", value=str(itemRow.get("notes") or ""), key=f"editStashNotes_{itemRow['id']}")

    colSave, colDel = st.columns(2)
    with colSave:
        if st.button("Save Changes", type="primary", width="stretch", key=f"btnSaveEdit_{itemRow['id']}"):
            cleanedAskText = newAskRaw.strip()
            if cleanedAskText and (not cleanedAskText.isdigit() or int(cleanedAskText) > maxAskingPrice):
                st.error(f"Expected Price must be a whole number between 0 and {maxAskingPrice:,} (or left blank).")
            else:
                parsedAsk = int(cleanedAskText) if cleanedAskText else None
                store.updateStashItem(
                    itemRow["id"],
                    int(newQty),
                    int(newStars),
                    newType,
                    newNotes,
                    askingPrice=parsedAsk,
                    updateAskingPrice=True,
                    askingCurrency=newAskCurr,
                )
                # Keep inline row price & currency fragment synced immediately on rerun
                askScopeTag = "cloud" if ownerDiscordID else "guest"
                askStr = "" if parsedAsk is None else str(parsedAsk)
                st.session_state[f"stashAskInput_{askScopeTag}_{itemRow['id']}"] = askStr
                st.session_state[f"stashAskValid_{askScopeTag}_{itemRow['id']}"] = askStr
                st.session_state[f"stashAskCurr_{askScopeTag}_{itemRow['id']}"] = newAskCurr
                st.toast("Stash item updated!")
                st.rerun()
    with colDel:
        if st.button("Remove Item", width="stretch", key=f"btnDelEdit_{itemRow['id']}"):
            store.deleteStashItem(itemRow["id"])
            st.toast("Item removed from stash.")
            st.rerun()


@st.dialog("Move Item to Another Character / Account", width="small")
def moveStashItemDialog(itemRow: dict) -> None:
    plat = itemRow["platform"]
    curAcc = int(itemRow["account_slot"])
    curChar = int(itemRow["char_slot"])
    curQty = int(itemRow["qty"])
    st.markdown(f"**{escape(itemRow['item_name'])}** (Current Qty: **{curQty:,}**)")

    targetAcc = st.selectbox(
        "Destination Account",
        options=list(range(1, maxAccountSlots + 1)),
        index=curAcc - 1,
        format_func=lambda a: f"Account {a}",
        key=f"moveAcc_{itemRow['id']}",
    )
    destChars = store.getCharacters(plat, targetAcc)
    destCharMap = {int(c["char_slot"]): c["char_name"] for c in destChars}
    slotChoices = list(range(1, maxCharacterSlots + 1))
    defaultSlotIdx = curChar - 1 if targetAcc == curAcc else 0
    targetChar = st.selectbox(
        "Destination Character Slot",
        options=slotChoices,
        index=defaultSlotIdx,
        format_func=lambda s: f"{destCharMap.get(s, f'Character {s} (new)')} (Slot {s})",
        key=f"moveChar_{itemRow['id']}",
    )
    qtyToMove = st.number_input(
        "Quantity to Move",
        min_value=1,
        max_value=curQty,
        value=curQty,
        step=1,
        key=f"moveQty_{itemRow['id']}",
    )
    if st.button("Move Item", type="primary", width="stretch", key=f"btnConfirmMove_{itemRow['id']}"):
        if targetAcc == curAcc and targetChar == curChar:
            st.warning("Pick a different destination character or account.")
        else:
            store.moveStashItem(itemRow["id"], targetAcc, targetChar, moveQty=int(qtyToMove))
            destLabel = destCharMap.get(targetChar, f"Character {targetChar}")
            st.toast(f"Moved {int(qtyToMove)}x {itemRow['item_name']} → Account {targetAcc} / {destLabel}!")
            st.rerun()


@st.dialog("Log Sale from Stash", width="small")
def sellFromStashDialog(itemRow: dict) -> None:
    plat = itemRow["platform"]
    curQty = int(itemRow["qty"])
    medVal, maxVal, currCode = lookupItemMedianMax(itemRow["item_name"], plat)

    st.markdown(f"**{escape(itemRow['item_name'])}** (In Stash: **{curQty:,}**)")
    st.caption(
        f"90-day {plat} Reference (Median / Max): **{formatMedianMaxCell(medVal, maxVal, currCode)}** • "
        "Logging a sale automatically updates your Stash quantity."
    )

    colQty, colCurr = st.columns([1.0, 1.2])
    with colQty:
        soldQty = st.number_input(
            "Quantity Sold",
            min_value=1,
            max_value=curQty,
            value=1,
            step=1,
            key=f"sellQty_{itemRow['id']}",
        )
    with colCurr:
        defaultCurrIdx = 0 if currCode != "c" else 1
        saleCurrency = st.selectbox(
            "Currency",
            options=list(validCurrencies),
            index=defaultCurrIdx,
            format_func=lambda c: currencyLabels[c],
            key=f"sellCurr_{itemRow['id']}",
        )

    salePriceTotal = st.number_input(
        "Total Sale Price (leave blank if item swap / unspecified)",
        min_value=0.0,
        value=None,
        step=1.0,
        placeholder="e.g. 600",
        key=f"sellPrice_{itemRow['id']}",
    )
    buyerHandle = st.text_input(
        "Buyer IGN / Reddit / Discord (optional)",
        placeholder="e.g. u/VaultTrader76",
        key=f"sellBuyer_{itemRow['id']}",
    )
    saleNotes = st.text_input(
        "Notes (optional)",
        placeholder="e.g. Sold via r/Market76",
        key=f"sellNotes_{itemRow['id']}",
    )

    if st.button("Confirm Sale & Update Stash", type="primary", width="stretch", key=f"btnConfirmSell_{itemRow['id']}"):
        ok, remaining = store.sellFromStash(
            itemID=itemRow["id"],
            soldQty=int(soldQty),
            priceTotal=salePriceTotal,
            currency=saleCurrency,
            counterparty=buyerHandle,
            notes=saleNotes,
        )
        if ok:
            remMsg = "removed from stash (0 left)" if remaining <= 0 else f"{remaining:,} left in stash"
            st.toast(f"Logged sale of {int(soldQty)}x {itemRow['item_name']} ({remMsg})!")
            st.rerun()
        else:
            st.error("Could not locate that stash item. Please refresh and try again.")


@st.dialog("Log Manual Trade", width="medium")
def logManualTradeDialog(platformCode: str, accountSlot: int) -> None:
    catalogNames = getCachedCatalogNames()
    colType, colAcc = st.columns(2)
    with colType:
        tradeType = st.selectbox(
            "Trade Type",
            options=list(validTradeTypes),
            format_func=lambda t: {"SOLD": "Sold", "BOUGHT": "Bought", "SWAPPED": "Swapped"}[t],
            key="manualTradeType",
        )
    with colAcc:
        accVal = st.selectbox(
            "Account",
            options=list(range(1, maxAccountSlots + 1)),
            index=accountSlot - 1,
            format_func=lambda a: f"Account {a}",
            key="manualTradeAcc",
        )

    useCustom = st.checkbox("Enter custom item name", value=False, key="manualTradeCustomChk")
    if useCustom:
        itemName = st.text_input("Item Name", placeholder="e.g. Glowing Unicorn Mask", key="manualTradeCustomItem")
    else:
        itemName = st.selectbox(
            "Item",
            options=catalogNames,
            index=None,
            placeholder="Type to search catalog...",
            key="manualTradeCatItem",
        )

    colQty, colPrice, colCurr = st.columns([0.85, 1.15, 1.15])
    with colQty:
        qtyVal = st.number_input("Quantity", min_value=1, max_value=1000000, value=1, step=1, key="manualTradeQty")
    with colPrice:
        priceTotal = st.number_input(
            "Total Price",
            min_value=0.0,
            value=None,
            step=1.0,
            placeholder="e.g. 500",
            key="manualTradePrice",
        )
    with colCurr:
        currVal = st.selectbox(
            "Currency",
            options=list(validCurrencies),
            format_func=lambda c: currencyLabels[c],
            key="manualTradeCurr",
        )

    counterparty = st.text_input("Counterparty IGN / Handle (optional)", key="manualTradeParty")
    notesVal = st.text_input("Notes (optional)", key="manualTradeNotes")

    if st.button("Save Trade to Ledger", type="primary", width="stretch", key="btnSaveManualTrade"):
        if not itemName or not str(itemName).strip():
            st.error("Please select or enter an item name.")
        else:
            store.logTrade(
                platform=platformCode,
                accountSlot=int(accVal),
                tradeType=tradeType,
                itemName=str(itemName).strip(),
                qty=int(qtyVal),
                priceTotal=priceTotal,
                currency=currVal,
                counterparty=counterparty,
                source="MANUAL",
                notes=notesVal,
            )
            st.toast(f"Logged {tradeType.title()} trade: {int(qtyVal)}x {str(itemName).strip()}!")
            st.rerun()


@st.dialog("Export Reddit / Discord Trade List", width="medium")
def exportWTSDialog(
    platformCode: str,
    selectedItems: list[dict],
) -> None:
    st.caption(
        f"Exporting **{len(selectedItems):,} selected item(s)** into a clean copy-paste WTS list. "
        "Private character/mule names are automatically stripped, duplicate stacks are combined, "
        "and any **My Price** entries are included inline as `- xxxL ea` / `- xxxc ea`."
    )
    colFmt, colWant = st.columns([1.4, 2.0], vertical_alignment="bottom")
    with colFmt:
        fmtChoice = st.segmented_control(
            "Format",
            options=["reddit", "discord"],
            default="reddit",
            format_func=lambda v: "Reddit (r/Market76)" if v == "reddit" else "Discord (Compact)",
            key="wtsExportFmt",
        ) or "reddit"
    with colWant:
        wantInput = st.text_input(
            "Looking For (W:) - Reddit title",
            value="Leaders / Offers",
            placeholder="e.g. Leaders, Rare Apparel, Offers",
            disabled=(fmtChoice == "discord"),
            key="wtsExportWant",
        )

    includeMedians = st.checkbox(
        "Include 90-day median reference hints (for items without a custom price)",
        value=False,
        key="wtsExportIncludeMedians",
    )

    if not selectedItems:
        st.info("Select at least one item in My Stash to export.")
        return

    renderedMD = buildWTSTradeListMarkdown(
        selectedItems,
        platformCode=platformCode,
        formatMode=fmtChoice,
        wantText=wantInput,
        includeMedians=includeMedians,
    )
    st.code(renderedMD, language="markdown")
    st.caption("Click the copy icon in the top-right corner of the box above to copy to clipboard.")


# --- Page Heading (clean text only; nav bar & My Stash tab carry the Stash Box SVG) ---
st.markdown(
    "<h1 class='m76-page-heading'><span>My Stash &amp; Trade Tracker</span></h1>",
    unsafe_allow_html=True,
)
st.caption(
    "Track your private Fallout 76 inventory across accounts & characters, view live 90-day values, and log personal trades."
)

# Offer one-time sync popup immediately after a guest signs in with Discord
if (
    ownerDiscordID
    and unsyncedBrowserSnap
    and not st.session_state.get("stashBrowserSyncPromptDismissed", False)
):
    syncBrowserStashDialog(unsyncedBrowserSnap)

# --- Storage & Account Banner ---
with st.container(border=True):
    if ownerDiscordID and liveUser:
        colStatus, colSyncBtn, colExp, colImp, colOut = st.columns(
            [2.4, 1.5, 0.95, 0.95, 0.75],
            vertical_alignment="center",
        )
        with colStatus:
            displayName = liveUser.get("global_name") or liveUser.get("username") or "Vault Dweller"
            st.markdown(
                f"<div style='margin-bottom:0.2rem;'>{buildPillHTML('CLOUD SYNCED', 'completed')} "
                f"<strong>{escape(displayName)}</strong> "
                f"<span style='opacity:0.72; font-size:0.88rem;'>(synced across devices via Discord • private to you)</span></div>",
                unsafe_allow_html=True,
            )
        with colSyncBtn:
            if unsyncedBrowserSnap:
                bItems = len(unsyncedBrowserSnap.get("items") or [])
                bTrades = len(unsyncedBrowserSnap.get("trades") or [])
                if st.button(
                    f"⬆ Sync Browser ({bItems}i / {bTrades}t)",
                    type="primary",
                    width="stretch",
                    key="btnPersistentSyncBrowser",
                ):
                    syncBrowserStashDialog(unsyncedBrowserSnap)
        with colExp:
            st.download_button(
                "⬇ Export",
                data=store.exportSnapshotJSON(),
                file_name=f"terminal76_stash_{datetime.now(timezone.utc).strftime('%Y%m%d')}.json",
                mime="application/json",
                width="stretch",
                key="btnExportJSONSignedIn",
            )
        with colImp:
            if st.button("⬆ Restore", width="stretch", key="btnImportJSONSignedIn"):
                importBackupDialog()
        with colOut:
            if st.button("Log out", width="stretch", key="btnStashLogout"):
                logout_discord()
    else:
        colWarn, colLogin, colExp, colImp = st.columns(
            [2.7, 1.5, 0.9, 0.9],
            vertical_alignment="center",
        )
        with colWarn:
            st.markdown(
                f"<div style='margin-bottom:0.2rem;'>{buildPillHTML('BROWSER CACHE ONLY', 'partial')} "
                "<strong>Guest Mode</strong> - saved locally in this browser only. "
                "<span style='opacity:0.84; font-size:0.88rem;'>Clearing browser cache/data will erase your stash. "
                "Sign in with Discord to sync across devices, or export a JSON backup anytime.</span></div>",
                unsafe_allow_html=True,
            )
        with colLogin:
            renderDiscordLoginButton(
                "🔐 Sign in with Discord",
                fullWidth=True,
                returnTarget="stash",
            )
        with colExp:
            st.download_button(
                "⬇ Export",
                data=store.exportSnapshotJSON(),
                file_name=f"terminal76_stash_{datetime.now(timezone.utc).strftime('%Y%m%d')}.json",
                mime="application/json",
                width="stretch",
                key="btnExportJSONGuest",
            )
        with colImp:
            if st.button("⬆ Restore", width="stretch", key="btnImportJSONGuest"):
                importBackupDialog()

# --- Global Platform Selector ---
colPlatSelect, colPlatNote = st.columns([1.4, 3.6], vertical_alignment="bottom")
with colPlatSelect:
    selectedPlatform = st.segmented_control(
        "Platform",
        options=list(validPlatforms),
        default=st.session_state["stashActivePlatform"],
        key="stashPlatformSeg",
    )
    if selectedPlatform in validPlatforms:
        st.session_state["stashActivePlatform"] = selectedPlatform
    else:
        selectedPlatform = st.session_state["stashActivePlatform"]

with colPlatNote:
    st.markdown(
        f"<div style='min-height:2.5rem; margin-bottom:1rem; display:flex; align-items:center; gap:0.45rem; opacity:0.82; font-size:0.88rem;'>"
        f"{buildPlatformPillHTML(selectedPlatform)} "
        f"<span>Private stash &amp; trade tracker never alter public Trading data.</span></div>",
        unsafe_allow_html=True,
    )

# --- 3 Main Tabs (wrapped in keyed container so .st-key-stashMainTabsWrap injects custom duotone SVGs cleanly) ---
stashTabsHost = st.container(key="stashMainTabsWrap")
with stashTabsHost:
    tabStash, tabTracker, tabImport = st.tabs(
        ["Inventory", "Trade Tracker", "Import (PC / OCR)"],
        key="stashMainTabs",
    )

# ==============================================================================
# TAB 1: INVENTORY
# ==============================================================================
with tabStash:
    colAccSelect, colAccNote = st.columns([1.2, 3.8], vertical_alignment="bottom")
    with colAccSelect:
        selectedAccountSlot = st.selectbox(
            "Game Account",
            options=list(range(1, maxAccountSlots + 1)),
            index=int(st.session_state["stashActiveAccount"]) - 1,
            format_func=lambda a: f"Account {a}",
            key="stashAccountSelect",
        )
        if int(selectedAccountSlot) != int(st.session_state["stashActiveAccount"]):
            st.session_state["stashActiveAccount"] = int(selectedAccountSlot)
            st.session_state["stashActiveCharSlot"] = "ALL"
    with colAccNote:
        st.markdown(
            f"<div style='min-height:2.5rem; margin-bottom:1rem; display:flex; align-items:center; opacity:0.82; font-size:0.88rem;'>"
            f"<span><strong>Account {selectedAccountSlot}</strong> • Up to {maxCharacterSlots} character tabs per account</span></div>",
            unsafe_allow_html=True,
        )

    charactersList = store.getCharacters(selectedPlatform, selectedAccountSlot)
    charNameBySlot = {int(c["char_slot"]): c["char_name"] for c in charactersList}
    activeCharSlot = st.session_state.get("stashActiveCharSlot", "ALL")
    if activeCharSlot != "ALL" and int(activeCharSlot) not in charNameBySlot:
        activeCharSlot = "ALL"
        st.session_state["stashActiveCharSlot"] = "ALL"

    # Character Tabs Bar: All (default) + up to 5 Character Tabs (each with top-right ✏️ rename pencil)
    st.caption(
        f"Characters ({len(charactersList)}/{maxCharacterSlots} slots for {selectedPlatform} • Account {selectedAccountSlot}) - click ✏️ to rename any character:"
    )
    canAddChar = len(charactersList) < maxCharacterSlots
    slotColCount = 1 + len(charactersList) + (1 if canAddChar else 0)
    charCols = st.columns(slotColCount, vertical_alignment="center")

    with charCols[0]:
        isAllActive = activeCharSlot == "ALL"
        if st.button(
            "All",
            type="primary" if isAllActive else "secondary",
            width="stretch",
            key="btnCharTab_ALL",
        ):
            st.session_state["stashActiveCharSlot"] = "ALL"
            st.rerun()

    for idx, ch in enumerate(charactersList):
        cSlot = int(ch["char_slot"])
        cName = ch["char_name"]
        isActive = activeCharSlot == cSlot
        with charCols[idx + 1]:
            with st.container(key=f"charTabWrap_{selectedPlatform}_{selectedAccountSlot}_{cSlot}"):
                if st.button(
                    cName,
                    type="primary" if isActive else "secondary",
                    width="stretch",
                    key=f"btnCharTab_{selectedPlatform}_{selectedAccountSlot}_{cSlot}",
                ):
                    st.session_state["stashActiveCharSlot"] = cSlot
                    st.rerun()
                if st.button(
                    "✏️",
                    help=f"Rename '{cName}'",
                    key=f"btnRenameChar_{selectedPlatform}_{selectedAccountSlot}_{cSlot}",
                ):
                    renameCharacterDialog(selectedPlatform, selectedAccountSlot, cSlot, cName)

    if canAddChar:
        with charCols[-1]:
            if st.button(
                "+ Character",
                width="stretch",
                help="Add another character/mule slot (up to 5 per account)",
                key=f"btnAddChar_{selectedPlatform}_{selectedAccountSlot}",
            ):
                createdChar = store.addCharacter(selectedPlatform, selectedAccountSlot)
                if createdChar:
                    st.session_state["stashActiveCharSlot"] = int(createdChar["char_slot"])
                    st.toast(f"Added {createdChar['char_name']}!")
                    st.rerun()

    # Load full account items (for pruning persistent selections) and current character-scoped items
    fullAccountStashItems = store.listStashItems(
        selectedPlatform,
        accountSlot=selectedAccountSlot,
        charSlot=None,
    )
    fullAccountItemMap = {int(it["id"]): it for it in fullAccountStashItems}
    scopedCharFilter = None if activeCharSlot == "ALL" else int(activeCharSlot)
    allAccountItems = (
        fullAccountStashItems
        if scopedCharFilter is None
        else [it for it in fullAccountStashItems if int(it["char_slot"]) == scopedCharFilter]
    )

    # Maintain WTS export selection set cleanly per (Platform, Account)
    selScopeKey = (selectedPlatform, int(selectedAccountSlot))
    if st.session_state.get("stashSelectedScopeKey") != selScopeKey:
        st.session_state["stashSelectedScopeKey"] = selScopeKey
        st.session_state["stashSelectedExportIDs"] = set()
    selectedExportIDs: set[int] = st.session_state.setdefault("stashSelectedExportIDs", set())
    selectedExportIDs.intersection_update(fullAccountItemMap.keys())

    # Search, Category filter, Export WTS, + Add Item, and optional Clear Character toolbar
    isSingleCharSelected = activeCharSlot != "ALL"
    if isSingleCharSelected:
        colSearch, colCatFilter, colExportWTS, colAddBtn, colClearBtn = st.columns(
            [1.8, 1.05, 1.0, 0.9, 0.95], vertical_alignment="bottom"
        )
    else:
        colSearch, colCatFilter, colExportWTS, colAddBtn = st.columns(
            [2.0, 1.15, 1.1, 0.95], vertical_alignment="bottom"
        )
        colClearBtn = None
    with colSearch:
        stashSearch = st.text_input(
            "Search your stash",
            placeholder="Filter by item name or notes...",
            type="search",
            live="300ms",
            key="stashSearchInput",
        )
    with colCatFilter:
        availableCats = ["All"] + sorted({it.get("item_type") or "Other" for it in allAccountItems})
        stashCatFilter = st.selectbox("Category", options=availableCats, key="stashCatSelect")

    filteredStashItems = allAccountItems
    if stashSearch.strip():
        qLower = stashSearch.strip().lower()
        filteredStashItems = [
            it
            for it in filteredStashItems
            if qLower in it["item_name"].lower() or qLower in str(it.get("notes") or "").lower()
        ]
    if stashCatFilter != "All":
        filteredStashItems = [it for it in filteredStashItems if (it.get("item_type") or "Other") == stashCatFilter]

    selectedCount = len(selectedExportIDs)
    exportBtnLabel = f"📋 Export WTS ({selectedCount})" if selectedCount > 0 else "📋 Export WTS"
    with colExportWTS:
        if st.button(
            exportBtnLabel,
            width="stretch",
            disabled=(selectedCount == 0),
            help=(
                "Select one or more items below (or click the Select All box) to generate a clean Reddit / Discord WTS list."
                if selectedCount == 0
                else f"Export {selectedCount} selected item(s) as a clean Reddit / Discord WTS post (mule names stripped)"
            ),
            key="btnOpenExportWTS",
        ):
            chosenExportItems = [
                fullAccountItemMap[iid]
                for iid in fullAccountItemMap
                if iid in selectedExportIDs
            ]
            exportWTSDialog(selectedPlatform, chosenExportItems)
    with colAddBtn:
        if st.button("+ Add Item", type="primary", width="stretch", key="btnOpenAddStashItem"):
            defaultChar = 1 if activeCharSlot == "ALL" else int(activeCharSlot)
            addStashItemDialog(selectedPlatform, selectedAccountSlot, charactersList, defaultChar)
    if colClearBtn is not None and isSingleCharSelected:
        activeCharInt = int(activeCharSlot)
        activeCharLabel = charNameBySlot.get(activeCharInt, f"Character {activeCharInt}")
        charTotalUnits = sum(max(1, int(it.get("qty") or 1)) for it in allAccountItems)
        canClearChar = bool(allAccountItems) or activeCharInt > 1
        with colClearBtn:
            if st.button(
                "Clear Char",
                width="stretch",
                disabled=not canClearChar,
                help=(
                    f"Permanently clear all inventory items on '{activeCharLabel}'"
                    if canClearChar
                    else f"'{activeCharLabel}' has no items to clear"
                ),
                key=f"btnOpenClearChar_{selectedPlatform}_{selectedAccountSlot}_{activeCharInt}",
            ):
                clearCharacterDialog(
                    selectedPlatform,
                    selectedAccountSlot,
                    activeCharInt,
                    activeCharLabel,
                    len(allAccountItems),
                    charTotalUnits,
                )

    # Potential Value Totals Strip (Median / Max) across all matching items
    totals = computeStashTotals(filteredStashItems, selectedPlatform)
    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Items Shown", f"{totals['uniqueItems']:,}")
    k2.metric("Total Quantity", f"{totals['totalUnits']:,}")
    k3.metric(
        "Potential Value - Leaders (Med / Max)",
        f"{_formatCompactNumber(totals['leadersMed'])} / {_formatCompactNumber(totals['leadersMax'])} L"
        if totals["leadersMed"] > 0
        else "N/A",
    )
    k4.metric(
        "Potential Value - Caps (Med / Max)",
        f"{_formatCompactNumber(totals['capsMed'])} / {_formatCompactNumber(totals['capsMax'])} c"
        if totals["capsMed"] > 0
        else "N/A",
    )

    if not filteredStashItems:
        with st.container(border=True):
            if not allAccountItems:
                tabLabel = "All characters" if activeCharSlot == "ALL" else charNameBySlot.get(int(activeCharSlot), "this character")
                st.info(
                    f"No items in **{tabLabel}** ({selectedPlatform} • Account {selectedAccountSlot}) yet. "
                    "Click **+ Add Item** above to log items manually, or restore a JSON backup."
                )
            else:
                st.info("No stash items match your current search/category filter.")
    else:
        # Pagination state (keeps DOM light & responsive when full exports contain hundreds of items)
        isMobileView = isMobileRequest()
        perPageOptions = [25, 50, 100]
        defaultPerPage = 25
        if "stashItemsPerPage" not in st.session_state:
            st.session_state["stashItemsPerPage"] = defaultPerPage

        colPageMeta, colPerPage, colTopPager = st.columns([2.2, 0.85, 1.45], vertical_alignment="center")
        with colPerPage:
            pageSize = st.selectbox(
                "Per page",
                options=perPageOptions,
                index=perPageOptions.index(st.session_state["stashItemsPerPage"])
                if st.session_state["stashItemsPerPage"] in perPageOptions
                else 0,
                label_visibility="collapsed",
                format_func=lambda n: f"{n} / page",
                key="stashPerPageSelect",
            )
            st.session_state["stashItemsPerPage"] = int(pageSize)

        stashFilterSig = (
            selectedPlatform,
            int(selectedAccountSlot),
            str(activeCharSlot),
            stashSearch.strip().lower(),
            stashCatFilter,
            int(pageSize),
        )
        if st.session_state.get("stashLastFilterSig") != stashFilterSig:
            st.session_state["stashLastFilterSig"] = stashFilterSig
            st.session_state["stashInventoryPage"] = 1

        totalFiltered = len(filteredStashItems)
        totalPages = max(1, math.ceil(totalFiltered / int(pageSize)))
        curPage = max(1, min(totalPages, int(st.session_state.get("stashInventoryPage", 1))))
        st.session_state["stashInventoryPage"] = curPage

        startIdx = (curPage - 1) * int(pageSize)
        endIdx = min(totalFiltered, startIdx + int(pageSize))
        pageItems = filteredStashItems[startIdx:endIdx]

        selNote = f" • **{selectedCount} selected for WTS export**" if selectedCount > 0 else " • Tick items (or Select All) to enable **Export WTS**"
        with colPageMeta:
            st.caption(
                f"Showing **{startIdx + 1}-{endIdx}** of **{totalFiltered:,}** item(s){selNote}. "
                f"Static **Median / Max** shows read-only 90-day {selectedPlatform} unit values; "
                f"**My Price** (0–40,000) & **Currency** (`Leaders` / `Caps`) feed into **Export WTS**."
            )
        with colTopPager:
            if totalPages > 1:
                pPrevTop, pLblTop, pNextTop = st.columns([1.0, 1.25, 1.0], vertical_alignment="center")
                with pPrevTop:
                    if st.button("Prev", disabled=(curPage <= 1), width="stretch", key="btnStashPrevTop"):
                        st.session_state["stashInventoryPage"] = curPage - 1
                        st.rerun()
                with pLblTop:
                    st.markdown(
                        f"<div style='text-align:center; font-size:0.84rem; opacity:0.84;'>Page {curPage}/{totalPages}</div>",
                        unsafe_allow_html=True,
                    )
                with pNextTop:
                    if st.button("Next", disabled=(curPage >= totalPages), width="stretch", key="btnStashNextTop"):
                        st.session_state["stashInventoryPage"] = curPage + 1
                        st.rerun()

        visibleItemIDs = [int(it["id"]) for it in pageItems]
        masterSelKey = f"stashSelectAll_{selectedPlatform}_{selectedAccountSlot}_{activeCharSlot}_{curPage}"
        allVisibleChecked = bool(visibleItemIDs) and all(vid in selectedExportIDs for vid in visibleItemIDs)
        # Keep master checkbox visual state synchronized when filters/tabs/pages change
        st.session_state[masterSelKey] = allVisibleChecked

        def _onToggleAllVisible(vIDs: list[int], mKey: str) -> None:
            checkAll = bool(st.session_state.get(mKey, False))
            selSet = st.session_state.setdefault("stashSelectedExportIDs", set())
            for vid in vIDs:
                if checkAll:
                    selSet.add(vid)
                else:
                    selSet.discard(vid)
                st.session_state[f"stashSelItem_{vid}"] = checkAll

        def _onToggleSingleItem(itemID: int, wKey: str, vIDs: list[int], mKey: str) -> None:
            isChecked = bool(st.session_state.get(wKey, False))
            selSet = st.session_state.setdefault("stashSelectedExportIDs", set())
            if isChecked:
                selSet.add(itemID)
            else:
                selSet.discard(itemID)
            st.session_state[mKey] = bool(vIDs) and all(vid in selSet for vid in vIDs)

        # Column headers with master Select All checkbox (Desktop & Mobile)
        headerColWidths = [0.38, 2.38, 0.56, 1.16, 0.88, 0.82, 1.72]
        rowColWidths = [0.38, 2.38, 0.56, 1.16, 1.70, 1.72]
        if not isMobileView:
            hSel, hItem, hQty, hPrice, hMyPrice, hCurr, hAct = st.columns(headerColWidths, vertical_alignment="center")
            with hSel:
                st.checkbox(
                    "All",
                    label_visibility="collapsed",
                    help="Select / deselect all items on this page for WTS export",
                    key=masterSelKey,
                    on_change=_onToggleAllVisible,
                    args=(visibleItemIDs, masterSelKey),
                )
            hItem.markdown("<div class='m76-grid-hdr'>Item</div>", unsafe_allow_html=True)
            hQty.markdown("<div class='m76-grid-hdr'>Qty</div>", unsafe_allow_html=True)
            hPrice.markdown("<div class='m76-grid-hdr'>Median / Max</div>", unsafe_allow_html=True)
            hMyPrice.markdown("<div class='m76-grid-hdr'>My Price</div>", unsafe_allow_html=True)
            hCurr.markdown("<div class='m76-grid-hdr'>Currency</div>", unsafe_allow_html=True)
            hAct.markdown("<div class='m76-grid-hdr'>Actions</div>", unsafe_allow_html=True)
        else:
            st.checkbox(
                f"Select all on this page ({len(visibleItemIDs)})",
                key=masterSelKey,
                on_change=_onToggleAllVisible,
                args=(visibleItemIDs, masterSelKey),
            )

        askScopeTag = "cloud" if ownerDiscordID else "guest"
        for it in pageItems:
            itemIDInt = int(it["id"])
            rowSelKey = f"stashSelItem_{itemIDInt}"
            st.session_state[rowSelKey] = itemIDInt in selectedExportIDs

            curAskingVal = sanitizeAskingPrice(it.get("asking_price"))
            curAskingCurr = sanitizeAskingCurrency(it.get("asking_currency"))

            medVal, maxVal, currCode = lookupItemMedianMax(it["item_name"], selectedPlatform)
            medMaxText = formatMedianMaxCell(medVal, maxVal, currCode)
            starsHTML = _formatStarsBadge(it.get("star_count") or 0)
            charBadgeHTML = (
                buildPillHTML(charNameBySlot.get(int(it["char_slot"]), f"Slot {it['char_slot']}"), "platform")
                if activeCharSlot == "ALL"
                else ""
            )
            catBadgeHTML = buildPillHTML(it.get("item_type") or "Other", "wtb")
            notesLine = (
                f"<div class='m76-muted-note'>{escape(str(it['notes']))}</div>"
                if it.get("notes")
                else ""
            )

            with st.container(border=True):
                cSel, cItem, cQty, cVal, cPriceCtrl, cAct = st.columns(
                    rowColWidths, vertical_alignment="center"
                )
                with cSel:
                    st.checkbox(
                        f"Select {it['item_name']}",
                        label_visibility="collapsed",
                        key=rowSelKey,
                        on_change=_onToggleSingleItem,
                        args=(itemIDInt, rowSelKey, visibleItemIDs, masterSelKey),
                    )
                with cItem:
                    st.markdown(
                        f"<div style='margin-bottom:0.2rem;'>"
                        f"<strong>{escape(it['item_name'])}</strong> "
                        f"{starsHTML} {charBadgeHTML} {catBadgeHTML}"
                        f"{notesLine}</div>",
                        unsafe_allow_html=True,
                    )
                with cQty:
                    st.markdown(
                        f"<div style='font-size:1.02rem; font-weight:700; font-variant-numeric:tabular-nums;'>"
                        f"×{int(it['qty']):,}</div>",
                        unsafe_allow_html=True,
                    )
                with cVal:
                    st.markdown(
                        f"<div style='font-variant-numeric:tabular-nums; font-weight:600;' "
                        f"title='Read-only 90-day {selectedPlatform} Median / Max unit price'>"
                        f"{escape(medMaxText)}</div>",
                        unsafe_allow_html=True,
                    )
                with cPriceCtrl:
                    renderItemPriceCurrencyFragment(
                        store,
                        itemIDInt,
                        it["item_name"],
                        curAskingVal,
                        curAskingCurr,
                        askScopeTag,
                    )
                with cAct:
                    bSell, bMove, bEdit = st.columns([1.0, 1.0, 0.9], gap="small")
                    with bSell:
                        if st.button("Sell", type="primary", width="stretch", key=f"stSell_{it['id']}"):
                            sellFromStashDialog(it)
                    with bMove:
                        if st.button("Move", width="stretch", key=f"stMove_{it['id']}"):
                            moveStashItemDialog(it)
                    with bEdit:
                        if st.button("Edit", width="stretch", key=f"stEdit_{it['id']}"):
                            editStashItemDialog(it)

        # Bottom pagination bar so users don't have to scroll back up after browsing a page
        if totalPages > 1:
            bSpacer, bPager = st.columns([2.8, 1.5], vertical_alignment="center")
            with bSpacer:
                st.caption(f"Page {curPage} of {totalPages} • Showing items {startIdx + 1}-{endIdx} of {totalFiltered:,}")
            with bPager:
                pPrevBot, pLblBot, pNextBot = st.columns([1.0, 1.25, 1.0], vertical_alignment="center")
                with pPrevBot:
                    if st.button("Prev", disabled=(curPage <= 1), width="stretch", key="btnStashPrevBot"):
                        st.session_state["stashInventoryPage"] = curPage - 1
                        st.rerun()
                with pLblBot:
                    st.markdown(
                        f"<div style='text-align:center; font-size:0.84rem; opacity:0.84;'>Page {curPage}/{totalPages}</div>",
                        unsafe_allow_html=True,
                    )
                with pNextBot:
                    if st.button("Next", disabled=(curPage >= totalPages), width="stretch", key="btnStashNextBot"):
                        st.session_state["stashInventoryPage"] = curPage + 1
                        st.rerun()


# ==============================================================================
# TAB 2: TRADE TRACKER (Linked to My Stash, scoped by Platform + Account / All)
# ==============================================================================
with tabTracker:
    # Scope bar: Account Filter (Selected Account vs All Accounts) + Opt-In Reddit Auto-Match
    colTrScope, colTrType, colManualBtn = st.columns([1.4, 1.2, 1.1], vertical_alignment="bottom")
    with colTrScope:
        trackerAccountChoice = st.selectbox(
            "Account Filter",
            options=["ALL", 1, 2, 3],
            index=0,
            format_func=lambda v: "All Accounts" if v == "ALL" else f"Account {v}",
            key="trackerAccountScope",
        )
    with colTrType:
        trackerTypeFilter = st.selectbox(
            "Trade Type",
            options=["ALL", "SOLD", "BOUGHT", "SWAPPED"],
            format_func=lambda v: {"ALL": "All Trades", "SOLD": "Sold", "BOUGHT": "Bought", "SWAPPED": "Swapped"}[v],
            key="trackerTypeFilter",
        )
    with colManualBtn:
        if st.button("+ Log Manual Trade", type="primary", width="stretch", key="btnOpenManualTrade"):
            logManualTradeDialog(selectedPlatform, selectedAccountSlot)

    # Opt-In Reddit Completed Trade Auto-Matching Toggle
    with st.container(border=True):
        defaultRedditHandle = userSettings.get("reddit_username") or (
            str(liveUser.get("reddit_username") or "") if liveUser else ""
        )
        colToggle, colRedditInput, colCheckBtn = st.columns([1.8, 1.5, 1.0], vertical_alignment="bottom")
        with colToggle:
            autoTrackEnabled = st.toggle(
                "Auto-match completed r/Market76 Reddit trades",
                value=bool(userSettings.get("reddit_auto_track", False)),
                help="Opt-in: matches your Reddit username against cached 'Trade Completed' posts from r/Market76 and adds them to your personal confirmed trade ledger.",
                key="toggleRedditAutoTrack",
            )
        with colRedditInput:
            redditHandleInput = st.text_input(
                "Your Reddit Username (optional)",
                value=defaultRedditHandle,
                placeholder="e.g. Chipnstein (no u/ needed)",
                disabled=not autoTrackEnabled,
                key="inputStashRedditUser",
            )
        with colCheckBtn:
            syncNowClicked = st.button(
                "Check Reddit",
                width="stretch",
                disabled=not autoTrackEnabled,
                key="btnSyncRedditAutoNow",
            )

        cleanHandleNow = redditHandleInput.strip().removeprefix("u/").removeprefix("/u/").strip()
        if (
            autoTrackEnabled != bool(userSettings.get("reddit_auto_track", False))
            or cleanHandleNow != str(userSettings.get("reddit_username") or "")
        ):
            userSettings = store.saveSettings(
                redditAutoTrack=autoTrackEnabled,
                redditUsername=cleanHandleNow,
                defaultPlatform=selectedPlatform,
            )

        if autoTrackEnabled and syncNowClicked:
            matchedCount, syncMsg = syncRedditAutoMatches(
                store,
                redditUsername=cleanHandleNow,
                defaultAccountSlot=selectedAccountSlot,
            )
            if matchedCount > 0:
                st.success(syncMsg)
                st.rerun()
            else:
                st.info(syncMsg)

    # Query Trades for selected Platform & Account filter
    scopedTrackerAcc = None if trackerAccountChoice == "ALL" else int(trackerAccountChoice)
    scopedTrackerType = None if trackerTypeFilter == "ALL" else trackerTypeFilter
    allPlatformTrades = store.listTrades(
        platform=selectedPlatform,
        accountSlot=scopedTrackerAcc,
        tradeType=None,
    )
    visibleTrades = (
        allPlatformTrades
        if scopedTrackerType is None
        else [tr for tr in allPlatformTrades if tr["trade_type"] == scopedTrackerType]
    )

    # Ledger KPI Summary
    soldCount = sum(1 for tr in allPlatformTrades if tr["trade_type"] == "SOLD")
    boughtCount = sum(1 for tr in allPlatformTrades if tr["trade_type"] == "BOUGHT")
    swappedCount = sum(1 for tr in allPlatformTrades if tr["trade_type"] == "SWAPPED")
    leadersEarned = sum(float(tr["price_total"] or 0) for tr in allPlatformTrades if tr["trade_type"] == "SOLD" and tr["currency"] == "L")
    leadersSpent = sum(float(tr["price_total"] or 0) for tr in allPlatformTrades if tr["trade_type"] == "BOUGHT" and tr["currency"] == "L")
    capsEarned = sum(float(tr["price_total"] or 0) for tr in allPlatformTrades if tr["trade_type"] == "SOLD" and tr["currency"] == "c")
    capsSpent = sum(float(tr["price_total"] or 0) for tr in allPlatformTrades if tr["trade_type"] == "BOUGHT" and tr["currency"] == "c")

    tk1, tk2, tk3, tk4 = st.columns(4)
    tk1.metric("Trades Logged", f"{len(allPlatformTrades):,}", delta=f"{soldCount} Sold • {boughtCount} Bought • {swappedCount} Swap", delta_color="off")
    tk2.metric(
        "Net Leaders (L)",
        f"{_formatCompactNumber(leadersEarned - leadersSpent)} L",
        delta=f"+{_formatCompactNumber(leadersEarned)} / −{_formatCompactNumber(leadersSpent)}",
        delta_color="off",
    )
    tk3.metric(
        "Net Caps (c)",
        f"{_formatCompactNumber(capsEarned - capsSpent)} c",
        delta=f"+{_formatCompactNumber(capsEarned)} / −{_formatCompactNumber(capsSpent)}",
        delta_color="off",
    )
    with tk4:
        csvBuffer = io.StringIO()
        if visibleTrades:
            exportDF = pd.DataFrame(visibleTrades)[
                [
                    "traded_at",
                    "platform",
                    "account_slot",
                    "trade_type",
                    "item_name",
                    "qty",
                    "price_total",
                    "currency",
                    "source",
                    "counterparty",
                    "notes",
                ]
            ]
            exportDF.to_csv(csvBuffer, index=False)
        st.download_button(
            "⬇ Export Ledger CSV",
            data=csvBuffer.getvalue() or "traded_at,platform,account_slot,trade_type,item_name,qty,price_total,currency,source,counterparty,notes\n",
            file_name=f"terminal76_trades_{selectedPlatform.lower()}_{datetime.now(timezone.utc).strftime('%Y%m%d')}.csv",
            mime="text/csv",
            width="stretch",
            disabled=not bool(visibleTrades),
            key="btnExportTradesCSV",
        )

    # --- Linked Stash Stock (Quick Sell / Qty Sync right from Trade Tracker) ---
    linkedStashItems = store.listStashItems(
        selectedPlatform,
        accountSlot=scopedTrackerAcc,
        charSlot=None,
    )
    with st.expander(
        f"📦 Linked Stash Stock ({len(linkedStashItems):,} item(s)) - Mark Sold to auto-update Inventory",
        expanded=bool(linkedStashItems),
        key="expLinkedStashQuickSell",
    ):
        if not linkedStashItems:
            st.caption(
                f"No stash items found for {selectedPlatform} "
                f"({'All Accounts' if scopedTrackerAcc is None else f'Account {scopedTrackerAcc}'}). "
                "Add items in the **Inventory** tab to sell & sync from here."
            )
        else:
            qsSearch = st.text_input(
                "Filter linked stash items",
                placeholder="Type an item name to quickly mark sold...",
                type="search",
                live="300ms",
                key="quickSellSearch",
            )
            shownLinked = linkedStashItems
            if qsSearch.strip():
                qsLower = qsSearch.strip().lower()
                shownLinked = [it for it in shownLinked if qsLower in it["item_name"].lower()]

            # Build per-account character name cache for readable badges
            accCharMaps: dict[int, dict[int, str]] = {}
            for accNum in {int(it["account_slot"]) for it in shownLinked}:
                accCharMaps[accNum] = {
                    int(c["char_slot"]): c["char_name"]
                    for c in store.getCharacters(selectedPlatform, accNum)
                }

            for it in shownLinked[:60]:
                accNum = int(it["account_slot"])
                cName = accCharMaps.get(accNum, {}).get(int(it["char_slot"]), f"Slot {it['char_slot']}")
                medVal, maxVal, currCode = lookupItemMedianMax(it["item_name"], selectedPlatform)
                cNameCol, cQtyCol, cRefCol, cBtnCol = st.columns([3.0, 0.7, 1.3, 1.2], vertical_alignment="center")
                with cNameCol:
                    st.markdown(
                        f"**{escape(it['item_name'])}** {_formatStarsBadge(it.get('star_count') or 0)} "
                        f"{buildPillHTML(f'Acc {accNum} • {cName}', 'platform')}",
                        unsafe_allow_html=True,
                    )
                with cQtyCol:
                    st.markdown(f"**×{int(it['qty']):,}**")
                with cRefCol:
                    st.markdown(f"`{formatMedianMaxCell(medVal, maxVal, currCode)}`")
                with cBtnCol:
                    if st.button("Mark Sold", type="primary", width="stretch", key=f"trSell_{it['id']}"):
                        sellFromStashDialog(it)
            if len(shownLinked) > 60:
                st.caption(f"Showing first 60 of {len(shownLinked):,} items; use the filter box above to narrow down.")

    # --- Confirmed Trade History Ledger ---
    st.subheader("Confirmed Trade History")
    if not visibleTrades:
        st.info("No trades logged yet for this filter. Use **Mark Sold** above or **+ Log Manual Trade** to start tracking.")
    else:
        for tr in visibleTrades[:100]:
            tType = tr["trade_type"]
            typeVariant = {"SOLD": "completed", "BOUGHT": "wtb", "SWAPPED": "bundle"}.get(tType, "platform")
            srcVal = str(tr.get("source") or "MANUAL").upper()
            srcBadge = {
                "REDDIT_AUTO": buildPillHTML("✓ Reddit Auto", "completed"),
                "STASH": buildPillHTML("From Stash", "wts"),
                "MANUAL": buildPillHTML("Manual", "platform"),
            }.get(srcVal, buildPillHTML(srcVal, "platform"))

            priceText = (
                f"{_formatCompactNumber(tr['price_total'])} {tr['currency']}"
                if tr.get("price_total") is not None
                else ("Swap / Unspecified" if tr["currency"] == "OTHER" else "N/A")
            )
            dateLocalStr = formatLocalDateTime(
                tr.get("traded_at"),
                fmt="%Y-%m-%d %H:%M",
                includeTZ=True,
                fallback="N/A",
            )
            metaBits = [f"Acc {int(tr.get('account_slot') or 1)}", dateLocalStr]
            if tr.get("counterparty"):
                metaBits.append(f"With: {tr['counterparty']}")
            if tr.get("notes"):
                metaBits.append(tr["notes"])

            with st.container(border=True):
                cInfo, cPrice, cDel = st.columns([3.8, 1.3, 0.7], vertical_alignment="center")
                with cInfo:
                    st.markdown(
                        f"<div style='margin-bottom:0.15rem;'>"
                        f"{buildPillHTML(tType, typeVariant)} "
                        f"<strong>{int(tr['qty']):,}× {escape(tr['item_name'])}</strong> "
                        f"{srcBadge}"
                        f"<div class='m76-muted-note'>{escape(' • '.join(metaBits))}</div></div>",
                        unsafe_allow_html=True,
                    )
                with cPrice:
                    st.markdown(
                        f"<div style='font-weight:700; font-variant-numeric:tabular-nums; text-align:right;'>"
                        f"{escape(priceText)}</div>",
                        unsafe_allow_html=True,
                    )
                with cDel:
                    if st.button("✖", help="Delete trade entry", width="stretch", key=f"delTrade_{tr['id']}"):
                        store.deleteTrade(tr["id"])
                        st.rerun()


# ==============================================================================
# TAB 3: IMPORT (PC Mod File Import + Upcoming Milestone 3 Screenshot OCR)
# ==============================================================================
with tabImport:
    st.markdown(
        f"<h3 class='m76-section-heading'>{getIconSVG('robcoTerminal', size=26)}"
        "<span>PC Inventory Export Import</span></h3>",
        unsafe_allow_html=True,
    )
    st.caption(
        "If you use PC inventory extraction mods, such as **Invent-O-Matic-Stash (Unofficial)** or similar "
        "(`JSON`, `CSV`, or `itemsmod.ini`), upload your export here. "
        "Format, delimiter, stack counts, and 1★–4★ star tiers are detected automatically. "
        "Review, resolve any custom-renamed items, and choose which character tab to import into."
    )

    with st.container(border=True):
        colImpAcc, colImpChar, colImpMode = st.columns([1.0, 1.4, 1.6], vertical_alignment="bottom")
        with colImpAcc:
            importTargetAcc = st.selectbox(
                "Destination Account",
                options=list(range(1, maxAccountSlots + 1)),
                index=int(selectedAccountSlot) - 1,
                format_func=lambda a: f"Account {a}",
                key="pcImportTargetAcc",
            )
        destCharsList = store.getCharacters(selectedPlatform, importTargetAcc)
        destCharNameMap = {int(c["char_slot"]): c["char_name"] for c in destCharsList}
        with colImpChar:
            importTargetChar = st.selectbox(
                "Destination Character Tab",
                options=list(range(1, maxCharacterSlots + 1)),
                index=0,
                format_func=lambda s: f"{destCharNameMap.get(s, f'Character {s} (new)')} (Slot {s})",
                key="pcImportTargetChar",
            )
        with colImpMode:
            importMode = st.selectbox(
                "Import Behavior",
                options=["merge", "sync"],
                format_func=lambda m: (
                    "Merge / Add into character (keep existing items)"
                    if m == "merge"
                    else "Sync Character (replace slot & drop 0-qty items)"
                ),
                key="pcImportBehavior",
            )

        colFileUp, colTradable = st.columns([2.6, 1.2], vertical_alignment="center")
        with colFileUp:
            uploadedModFile = st.file_uploader(
                "Upload inventory export file (.ini, .csv, or .json)",
                type=["ini", "csv", "json", "txt"],
                key="pcModFileUploader",
            )
        with colTradable:
            tradableOnly = st.checkbox(
                "Tradeable items only",
                value=True,
                help="Skips character-bound / untradeable items (recommended for trade tracking).",
                key="pcImportTradableOnly",
            )

    if uploadedModFile is not None:
        fileBytes = uploadedModFile.getvalue()
        fileSig = f"{uploadedModFile.name}:{len(fileBytes)}"
        if st.session_state.get("pcImportParsedSig") != fileSig:
            try:
                catalogLookupMap, _ = getCachedCatalogData()
                parsedExport = parseInventoryExport(
                    fileBytes,
                    catalogLookup=catalogLookupMap,
                )
                st.session_state["pcImportParsedSig"] = fileSig
                st.session_state["pcImportParsedData"] = parsedExport
                st.session_state["pcImportCustomOverrides"] = {}
                st.session_state["pcImportSelectedKeys"] = {
                    it["itemKey"] for it in parsedExport["items"] if it.get("isTradable", True)
                }
                st.session_state["pcImportEditorNonce"] = st.session_state.get("pcImportEditorNonce", 0) + 1
            except Exception as err:
                st.error(f"Could not parse **{uploadedModFile.name}**: {err}")
                st.session_state.pop("pcImportParsedData", None)

        parsedData = st.session_state.get("pcImportParsedData")
        if parsedData:
            rawParsedItems = parsedData["items"]
            if tradableOnly:
                scopedImportItems = [it for it in rawParsedItems if it.get("isTradable", True)]
            else:
                scopedImportItems = list(rawParsedItems)

            customOverrides: dict[str, str] = st.session_state.setdefault("pcImportCustomOverrides", {})
            selectedKeys: set[str] = st.session_state.setdefault("pcImportSelectedKeys", set())

            unmatchedItems = [
                it
                for it in scopedImportItems
                if it.get("isCustomOrUnmatched") and it["itemKey"] not in customOverrides
            ]
            matchedCount = len(scopedImportItems) - len(unmatchedItems)

            # Summary metrics for the uploaded file
            fmtSummary = (
                f"{parsedData['format'].upper()} ({repr(parsedData['delimiter'])})"
                if parsedData.get("delimiter")
                else parsedData["format"].upper()
            )
            im1, im2, im3, im4 = st.columns(4)
            im1.metric("Detected Format", fmtSummary)
            im2.metric("Items Ready", f"{len(scopedImportItems):,}", delta=f"{parsedData['rawRowCount']:,} raw rows", delta_color="off")
            im3.metric("Catalog Matched", f"{matchedCount:,}")
            im4.metric("Custom / Unmatched", f"{len(unmatchedItems):,}")

            if parsedData.get("detectedCharacter"):
                st.caption(
                    f"Detected in-game character tag in file: **`{parsedData['detectedCharacter']}`** "
                    f"→ importing into **{selectedPlatform} • Account {importTargetAcc} • "
                    f"{destCharNameMap.get(importTargetChar, f'Character {importTargetChar}')}**."
                )

            # Custom / Unmatched item name resolver (preserves original quantity)
            allCustomCandidates = [it for it in scopedImportItems if it.get("isCustomOrUnmatched")]
            if allCustomCandidates:
                with st.expander(
                    f"🔧 Resolve Custom / Unmatched Item Names ({len(unmatchedItems)} unresolved of {len(allCustomCandidates)})",
                    expanded=False,
                    key="expResolveCustomImportNames",
                ):
                    st.caption(
                        "Pick the official Fallout 76 catalog name for any custom-renamed item (its quantity is preserved), "
                        "or leave blank to keep the original name."
                    )
                    catalogNamesList = getCachedCatalogNames()
                    for idxCust, cItem in enumerate(allCustomCandidates[:40]):
                        cKey = cItem["itemKey"]
                        cColOrig, cColPick = st.columns([1.8, 2.2], vertical_alignment="center")
                        with cColOrig:
                            st.markdown(
                                f"**{escape(cItem['cleanName'])}** (×{int(cItem['totalQty']):,}) "
                                f"{_formatStarsBadge(cItem.get('starCount') or 0)}",
                                unsafe_allow_html=True,
                            )
                        with cColPick:
                            curOverride = customOverrides.get(cKey)
                            preIdx = catalogNamesList.index(curOverride) if curOverride in catalogNamesList else None
                            chosenMatch = st.selectbox(
                                f"Catalog match for {cItem['cleanName']}",
                                options=catalogNamesList,
                                index=preIdx,
                                placeholder="Keep original name (or search catalog...)",
                                label_visibility="collapsed",
                                key=f"custResolve_{idxCust}_{cKey[:24]}",
                            )
                            if chosenMatch:
                                customOverrides[cKey] = chosenMatch
                            elif cKey in customOverrides:
                                del customOverrides[cKey]
                    if len(allCustomCandidates) > 40:
                        st.caption(f"Showing first 40 of {len(allCustomCandidates)} unmatched items.")

            # Filter + bulk selection bar for the review table
            colRevSearch, colRevCat, colSelAll, colSelNone = st.columns(
                [2.0, 1.2, 0.95, 0.85], vertical_alignment="bottom"
            )
            with colRevSearch:
                revSearch = st.text_input(
                    "Filter detected items",
                    placeholder="Search item name...",
                    type="search",
                    live="300ms",
                    key="pcImportRevSearch",
                )
            mappedCategories = sorted(
                {mapParserTypeToStashCategory(it["itemType"], customOverrides.get(it["itemKey"], it["cleanName"])) for it in scopedImportItems}
            )
            with colRevCat:
                revCat = st.selectbox("Category", options=["All"] + mappedCategories, key="pcImportRevCat")

            visibleImportItems = []
            for it in scopedImportItems:
                resolvedName = customOverrides.get(it["itemKey"], it["cleanName"])
                mappedCat = mapParserTypeToStashCategory(it["itemType"], resolvedName)
                if revSearch.strip() and revSearch.strip().lower() not in resolvedName.lower():
                    continue
                if revCat != "All" and mappedCat != revCat:
                    continue
                visibleImportItems.append((it, resolvedName, mappedCat))

            with colSelAll:
                if st.button("Select Visible", width="stretch", key="btnImpSelectVisible"):
                    for it, _, _ in visibleImportItems:
                        selectedKeys.add(it["itemKey"])
                    st.session_state["pcImportEditorNonce"] = st.session_state.get("pcImportEditorNonce", 0) + 1
                    st.rerun()
            with colSelNone:
                if st.button("Clear All", width="stretch", key="btnImpClearAll"):
                    selectedKeys.clear()
                    st.session_state["pcImportEditorNonce"] = st.session_state.get("pcImportEditorNonce", 0) + 1
                    st.rerun()

            if visibleImportItems:
                editorRows = []
                for it, resolvedName, mappedCat in visibleImportItems:
                    isCustomNow = bool(it.get("isCustomOrUnmatched")) and it["itemKey"] not in customOverrides
                    statusText = (
                        "Mapped"
                        if it["itemKey"] in customOverrides
                        else ("Custom / Check" if isCustomNow else "Matched")
                    )
                    editorRows.append(
                        {
                            "_key": it["itemKey"],
                            "Import": it["itemKey"] in selectedKeys,
                            "Item Name": resolvedName,
                            "Stars": "★" * int(it.get("starCount") or 0) if int(it.get("starCount") or 0) > 0 else "N/A",
                            "Category": mappedCat,
                            "Qty": int(it["totalQty"]),
                            "Status": statusText,
                        }
                    )

                reviewDF = pd.DataFrame(editorRows)
                editedDF = st.data_editor(
                    reviewDF,
                    hide_index=True,
                    width="stretch",
                    height=min(440, 48 + len(editorRows) * 35),
                    column_order=["Import", "Item Name", "Stars", "Category", "Qty", "Status"],
                    disabled=["Item Name", "Stars", "Status"],
                    column_config={
                        "Import": st.column_config.CheckboxColumn("Import", width="small"),
                        "Item Name": st.column_config.TextColumn("Item Name", width="large"),
                        "Stars": st.column_config.TextColumn("Stars", width="small"),
                        "Category": st.column_config.SelectboxColumn("Category", options=itemCategories, width="medium"),
                        "Qty": st.column_config.NumberColumn("Qty", min_value=1, max_value=1000000, step=1, width="small"),
                        "Status": st.column_config.TextColumn("Status", width="small"),
                    },
                    key=f"pcImportDataEditor_{st.session_state.get('pcImportEditorNonce', 0)}",
                )

                # Sync edited checkbox selections back into selectedKeys
                editedOverridesByKey: dict[str, dict] = {}
                for _, row in editedDF.iterrows():
                    rKey = str(row["_key"])
                    if bool(row["Import"]):
                        selectedKeys.add(rKey)
                    else:
                        selectedKeys.discard(rKey)
                    editedOverridesByKey[rKey] = {
                        "qty": max(1, int(row["Qty"] or 1)),
                        "category": str(row["Category"] or "Other"),
                    }

                # Prepare final batch of all selected items across the entire file
                finalBatch: list[dict] = []
                for it in scopedImportItems:
                    k = it["itemKey"]
                    if k not in selectedKeys:
                        continue
                    resolvedName = customOverrides.get(k, it["cleanName"])
                    ov = editedOverridesByKey.get(k)
                    finalBatch.append(
                        {
                            "item_name": resolvedName,
                            "qty": ov["qty"] if ov else int(it["totalQty"]),
                            "star_count": int(it.get("starCount") or 0),
                            "item_type": (
                                ov["category"]
                                if ov
                                else mapParserTypeToStashCategory(it["itemType"], resolvedName)
                            ),
                            "notes": "",
                        }
                    )

                destCharLabel = destCharNameMap.get(importTargetChar, f"Character {importTargetChar}")
                modeVerb = "Sync" if importMode == "sync" else "Import"
                if importMode == "sync":
                    st.warning(
                        f"**Sync Mode:** Importing will replace all existing items in **{selectedPlatform} • "
                        f"Account {importTargetAcc} • {destCharLabel}** with the {len(finalBatch):,} selected item(s) "
                        "(removing anything not in this selection)."
                    )

                if st.button(
                    f"📥 {modeVerb} {len(finalBatch):,} Selected Item(s) → Account {importTargetAcc} / {destCharLabel}",
                    type="primary",
                    width="stretch",
                    disabled=not bool(finalBatch),
                    key="btnCommitPCModImport",
                ):
                    resultStats = store.importCharacterItems(
                        platform=selectedPlatform,
                        accountSlot=importTargetAcc,
                        charSlot=importTargetChar,
                        itemsList=finalBatch,
                        replaceExisting=(importMode == "sync"),
                    )
                    st.session_state["stashActiveAccount"] = int(importTargetAcc)
                    st.session_state["stashActiveCharSlot"] = int(importTargetChar)
                    st.toast(
                        f"Imported to {destCharLabel}: {resultStats['added']} added, "
                        f"{resultStats['updated']} updated"
                        + (f", {resultStats['removed']} removed" if resultStats["removed"] else "")
                        + "!"
                    )
                    st.rerun()
            else:
                st.info("No items match your current filter.")

    st.divider()
    st.markdown(
        f"<h3 class='m76-section-heading'>{getIconSVG('prosnapOCR', size=26)}"
        "<span>Console &amp; PC Screenshot OCR (Beta)</span></h3>",
        unsafe_allow_html=True,
    )
    st.caption(
        "Upload 1–5 Fallout 76 **Stash, Pip-Boy, or Vendor screenshots** (PlayStation App, Xbox App, or PC captures). "
        "Items are extracted via Tesseract OCR, fuzzy-matched against the full Fallout 76 item catalog, and deduplicated across scrolled captures."
    )

    hasTesseractBin, tesseractPathOrHint = findTesseractBinary()
    if not hasTesseractBin:
        st.warning(f"Tesseract OCR is not installed on this server yet. {tesseractPathOrHint}")

    with st.container(border=True):
        colOcrAcc, colOcrChar, colOcrPreset = st.columns([1.0, 1.35, 1.65], vertical_alignment="bottom")
        with colOcrAcc:
            ocrTargetAcc = st.selectbox(
                "Destination Account",
                options=list(range(1, maxAccountSlots + 1)),
                index=int(selectedAccountSlot) - 1,
                format_func=lambda a: f"Account {a}",
                key="ocrImportTargetAcc",
            )
        ocrDestChars = store.getCharacters(selectedPlatform, ocrTargetAcc)
        ocrDestCharMap = {int(c["char_slot"]): c["char_name"] for c in ocrDestChars}
        with colOcrChar:
            ocrTargetChar = st.selectbox(
                "Destination Character Tab",
                options=list(range(1, maxCharacterSlots + 1)),
                index=0,
                format_func=lambda s: f"{ocrDestCharMap.get(s, f'Character {s} (new)')} (Slot {s})",
                key="ocrImportTargetChar",
            )
        with colOcrPreset:
            presetKeys = list(ocrUIPresets.keys())
            ocrPresetKey = st.selectbox(
                "Screenshot Layout Preset",
                options=presetKeys,
                index=0,
                format_func=lambda k: ocrUIPresets[k]["label"],
                key="ocrPresetSelect",
            )

        # Sync crop/HUD defaults whenever user picks a new preset
        presetCfg = ocrUIPresets[ocrPresetKey]
        defaultXRange = (
            float(presetCfg["roi"]["x"]),
            min(1.0, float(presetCfg["roi"]["x"] + presetCfg["roi"]["w"])),
        )
        defaultYRange = (
            float(presetCfg["roi"]["y"]),
            min(1.0, float(presetCfg["roi"]["y"] + presetCfg["roi"]["h"])),
        )
        if st.session_state.get("ocrLastPresetKey") != ocrPresetKey:
            st.session_state["ocrLastPresetKey"] = ocrPresetKey
            st.session_state["ocrPerImageROIs"] = {}
            st.session_state["ocrHudMode"] = presetCfg["hudMode"]
            st.session_state["ocrThreshMode"] = presetCfg["thresholdMode"]

        uploadedShots = st.file_uploader(
            f"Upload screenshot(s) - PNG, JPG, or WebP (max {maxScreenshotsPerBatch} images, 5 MB each)",
            type=["png", "jpg", "jpeg", "webp"],
            accept_multiple_files=True,
            key="ocrScreenshotUploader",
        )
        shotCount = len(uploadedShots) if uploadedShots else 0
        perImageROIsMap: dict[str, tuple[tuple[float, float], tuple[float, float]]] = (
            st.session_state.setdefault("ocrPerImageROIs", {})
        )

        # Pick which uploaded screenshot is currently shown in the preview/cropper
        previewIdx = 0
        previewFileKey = "__default__"
        if shotCount > 0:
            if shotCount > 1:
                colPickShot, colApplyAll = st.columns([2.6, 1.4], vertical_alignment="bottom")
                with colPickShot:
                    previewIdx = st.selectbox(
                        "Preview / Adjust Screenshot in Queue",
                        options=list(range(shotCount)),
                        format_func=lambda idx: f"Image {idx + 1} of {shotCount} - {uploadedShots[idx].name}",
                        key="ocrQueuePreviewIdx",
                    )
                previewFileKey = f"{uploadedShots[previewIdx].name}:{uploadedShots[previewIdx].size}"
                with colApplyAll:
                    if st.button(
                        "Apply This Crop to All Images",
                        width="stretch",
                        key="btnApplyCropAllShots",
                    ):
                        curRanges = perImageROIsMap.get(previewFileKey, (defaultXRange, defaultYRange))
                        for fItem in uploadedShots:
                            perImageROIsMap[f"{fItem.name}:{fItem.size}"] = curRanges
                        st.toast(f"Applied crop box to all {shotCount} screenshot(s)!")
                        st.rerun()
            else:
                previewFileKey = f"{uploadedShots[0].name}:{uploadedShots[0].size}"

        savedXRange, savedYRange = perImageROIsMap.get(previewFileKey, (defaultXRange, defaultYRange))
        cropSliderKeyX = f"ocrCropX_{ocrPresetKey}_{previewFileKey}"
        cropSliderKeyY = f"ocrCropY_{ocrPresetKey}_{previewFileKey}"

        # Fine-tune preprocessing & live crop preview expander
        with st.expander(
            "🎛️ Crop Box & OCR Preprocessing Preview (Auto-detects columns & yellow highlight bars)",
            expanded=bool(uploadedShots),
            key="expOCRPreviewTune",
        ):
            colCropX, colCropY = st.columns(2)
            with colCropX:
                cropXRange = st.slider(
                    "Horizontal Crop (Left → Right % of image)",
                    min_value=0.0,
                    max_value=1.0,
                    value=savedXRange,
                    step=0.01,
                    key=cropSliderKeyX,
                )
            with colCropY:
                cropYRange = st.slider(
                    "Vertical Crop (Top → Bottom % of image)",
                    min_value=0.0,
                    max_value=1.0,
                    value=savedYRange,
                    step=0.01,
                    key=cropSliderKeyY,
                )
            perImageROIsMap[previewFileKey] = (cropXRange, cropYRange)

            def _rangesToROI(xRng: tuple[float, float], yRng: tuple[float, float]) -> dict:
                return {
                    "x": min(xRng[0], xRng[1] - 0.02),
                    "y": min(yRng[0], yRng[1] - 0.02),
                    "w": max(0.05, abs(xRng[1] - xRng[0])),
                    "h": max(0.05, abs(yRng[1] - yRng[0])),
                }

            activeROI = _rangesToROI(cropXRange, cropYRange)

            colHud, colThr, colPsm = st.columns([1.2, 1.3, 1.2])
            with colHud:
                ocrHudMode = st.selectbox(
                    "HUD Color Channel",
                    options=list(hudModeLabels.keys()),
                    format_func=lambda k: hudModeLabels[k],
                    key="ocrHudMode",
                )
            with colThr:
                ocrThreshMode = st.selectbox(
                    "Contrast / Threshold",
                    options=list(thresholdModeLabels.keys()),
                    format_func=lambda k: thresholdModeLabels[k],
                    key="ocrThreshMode",
                )
            with colPsm:
                ocrPSM = st.selectbox(
                    "OCR Layout (PSM)",
                    options=["6", "4"],
                    format_func=lambda p: (
                        "Text Block (6) - Best for Photos"
                        if p == "6"
                        else "Single Column (4) - Best for Screenshots"
                    ),
                    help=(
                        "Text Block (6) is recommended for phone/TV photos of your screen (console & camera captures). "
                        "Switch to Single Column (4) for crisp, direct in-game screenshots if any background noise appears."
                    ),
                    key="ocrPSMSelect",
                )
            st.caption(
                "Tip: **Text Block (6)** handles phone/TV pictures best; switch to **Single Column (4)** for direct crisp screenshots."
            )

            colInv, colSharp, colDedup = st.columns([1.2, 1.1, 1.5])
            with colInv:
                ocrInvert = st.checkbox("Invert light HUD text to dark-on-white", value=True, key="ocrInvertChk")
            with colSharp:
                ocrSharpen = st.checkbox("Apply gentle sharpen filter", value=True, key="ocrSharpenChk")
            with colDedup:
                ocrDedupAcross = st.checkbox(
                    "Deduplicate scrolled overlaps across images",
                    value=True,
                    disabled=(shotCount < 2),
                    help="When uploading 2+ scrolled screenshots of the same stash, drops duplicate overlapping rows. Identical non-stacking items within the same image always sum cleanly.",
                    key="ocrDedupAcrossChk",
                )

            if uploadedShots:
                try:
                    previewShot = uploadedShots[previewIdx]
                    previewImg = Image.open(io.BytesIO(previewShot.getvalue()))
                    previewImg.load()
                    presetDualROIs = presetCfg.get("dualPanelROIs")
                    colPrevOrig, colPrevProc = st.columns(2)
                    with colPrevOrig:
                        st.caption(f"Crop Preview - Image {previewIdx + 1}/{shotCount} ({previewShot.name})")
                        st.image(
                            renderCropOverlayPreview(previewImg, activeROI, extraROIs=presetDualROIs),
                            width="stretch",
                        )
                    with colPrevProc:
                        previewProcROI = presetDualROIs[1] if presetDualROIs else activeROI
                        st.caption(
                            "Preprocessed OCR Input (Right Panel preview; both panels scanned)"
                            if presetDualROIs
                            else "Preprocessed OCR Input (highlight bars auto-fixed)"
                        )
                        st.image(
                            preprocessScreenshot(
                                previewImg,
                                roi=previewProcROI,
                                hudMode=ocrHudMode,
                                thresholdMode=ocrThreshMode,
                                invertLightOnDark=ocrInvert,
                                enableSharpen=ocrSharpen,
                            ),
                            width="stretch",
                        )
                except Exception as prevErr:
                    st.error(f"Could not render preview: {prevErr}")

        if shotCount > maxScreenshotsPerBatch:
            st.error(f"Please select at most {maxScreenshotsPerBatch} screenshots at once (you uploaded {shotCount}).")

        scanDisabled = (not hasTesseractBin) or (shotCount == 0) or (shotCount > maxScreenshotsPerBatch)
        if st.button(
            f"🔍 Scan {shotCount} Screenshot(s) with OCR" if shotCount else "🔍 Scan Screenshot(s) with OCR",
            type="primary",
            width="stretch",
            disabled=scanDisabled,
            key="btnRunServerOCRScan",
        ):
            payloadInputs = [(f.name, f.getvalue()) for f in uploadedShots]
            resolvedROIs = []
            for fItem in uploadedShots:
                fKey = f"{fItem.name}:{fItem.size}"
                xRng, yRng = perImageROIsMap.get(fKey, (defaultXRange, defaultYRange))
                resolvedROIs.append(_rangesToROI(xRng, yRng))

            ocrCatalog = getCachedOCRCatalogIndex()
            with st.spinner(
                f"Scanning {shotCount} screenshot(s) & matching {len(ocrCatalog['exactMap']):,} Fallout 76 items..."
            ):
                try:
                    ocrScanRes = scanScreenshotBatch(
                        payloadInputs,
                        catalogIndex=ocrCatalog,
                        roi=activeROI,
                        perImageROIs=resolvedROIs,
                        dualPanelROIs=presetCfg.get("dualPanelROIs"),
                        hudMode=ocrHudMode,
                        thresholdMode=ocrThreshMode,
                        invertLightOnDark=ocrInvert,
                        enableSharpen=ocrSharpen,
                        tesseractPSM=ocrPSM,
                        deduplicateAcrossImages=ocrDedupAcross,
                    )
                    st.session_state["ocrLastScanResult"] = ocrScanRes
                    st.session_state["ocrManualOverrides"] = {}
                    st.session_state["ocrReviewNonce"] = st.session_state.get("ocrReviewNonce", 0) + 1
                    st.toast(
                        f"Scanned {ocrScanRes['images_scanned']} image(s) in {ocrScanRes['elapsed_ms']} ms - "
                        f"found {len(ocrScanRes['items'])} item(s)!"
                    )
                except Exception as scanErr:
                    st.error(f"OCR scan failed: {scanErr}")

    ocrScanRes = st.session_state.get("ocrLastScanResult")
    if ocrScanRes:
        ocrItems = ocrScanRes.get("items") or []
        ocrManualOverrides: dict[int, str] = st.session_state.setdefault("ocrManualOverrides", {})

        exactOrHigh = sum(1 for it in ocrItems if it.get("match_status") in ("EXACT", "FUZZY_HIGH"))
        needsReview = sum(1 for it in ocrItems if it.get("match_status") in ("NEEDS_REVIEW", "UNKNOWN"))

        om1, om2, om3, om4 = st.columns(4)
        om1.metric("Items Detected", f"{len(ocrItems):,}", delta=f"{ocrScanRes.get('deduped_removed', 0)} overlap deduped", delta_color="off")
        om2.metric("High-Confidence Match", f"{exactOrHigh:,}")
        om3.metric("Needs Review / Check", f"{needsReview:,}")
        om4.metric("Scan Time", f"{ocrScanRes.get('elapsed_ms', 0):,} ms")

        # Quick catalog resolver for NEEDS_REVIEW / UNKNOWN OCR lines
        uncertainIndices = [
            idx
            for idx, it in enumerate(ocrItems)
            if it.get("match_status") in ("NEEDS_REVIEW", "UNKNOWN")
        ]
        if uncertainIndices:
            with st.expander(
                f"🔧 Fix Uncertain OCR Matches ({len(uncertainIndices)} item(s) to check)",
                expanded=True,
                key="expFixUncertainOCR",
            ):
                catalogNamesList = getCachedCatalogNames()
                for rowIdx in uncertainIndices[:30]:
                    uItem = ocrItems[rowIdx]
                    suggList = uItem.get("suggestions") or []
                    # Put top-3 fuzzy suggestions at the very top of the dropdown for 1-click fixes
                    prioritizedOptions = suggList + [n for n in catalogNamesList if n not in suggList]
                    curFix = ocrManualOverrides.get(rowIdx)
                    preIdx = prioritizedOptions.index(curFix) if curFix in prioritizedOptions else None

                    cRaw, cFixPick = st.columns([1.8, 2.2], vertical_alignment="center")
                    with cRaw:
                        st.markdown(
                            f"**{escape(uItem['item_name'])}** (×{int(uItem['qty']):,}) "
                            f"{buildPillHTML(uItem['match_status'], 'partial')}"
                            f"<div class='m76-muted-note'>Raw: {escape(uItem.get('raw_line') or '')}</div>",
                            unsafe_allow_html=True,
                        )
                    with cFixPick:
                        chosenFix = st.selectbox(
                            f"Match for {uItem['item_name']}",
                            options=prioritizedOptions,
                            index=preIdx,
                            placeholder="Pick catalog match (top suggestions listed first)...",
                            label_visibility="collapsed",
                            key=f"ocrFixSel_{st.session_state.get('ocrReviewNonce', 0)}_{rowIdx}",
                        )
                        if chosenFix:
                            ocrManualOverrides[rowIdx] = chosenFix
                        elif rowIdx in ocrManualOverrides:
                            del ocrManualOverrides[rowIdx]

        if ocrItems:
            ocrTableRows = []
            for idx, it in enumerate(ocrItems):
                fixedName = ocrManualOverrides.get(idx)
                finalName = fixedName or it["item_name"]
                statusTag = "Mapped" if fixedName else f"{it['match_status']} ({int(round(it['match_score'] * 100))}%)"
                autoCheck = bool(fixedName) or it.get("match_status") in ("EXACT", "FUZZY_HIGH")
                ocrTableRows.append(
                    {
                        "_idx": idx,
                        "Import": autoCheck,
                        "Item Name": finalName,
                        "Stars": int(it.get("star_count") or 0),
                        "Category": it.get("item_type") or "Other",
                        "Qty": int(it.get("qty") or 1),
                        "Match": statusTag,
                        "Raw OCR": it.get("raw_line") or "",
                    }
                )

            ocrReviewDF = pd.DataFrame(ocrTableRows)
            editedOCRDF = st.data_editor(
                ocrReviewDF,
                hide_index=True,
                width="stretch",
                height=min(420, 48 + len(ocrTableRows) * 35),
                column_order=["Import", "Item Name", "Stars", "Category", "Qty", "Match", "Raw OCR"],
                disabled=["Match", "Raw OCR"],
                column_config={
                    "Import": st.column_config.CheckboxColumn("Import", width="small"),
                    "Item Name": st.column_config.TextColumn("Item Name", width="large"),
                    "Stars": st.column_config.NumberColumn("★", min_value=0, max_value=4, step=1, width="small"),
                    "Category": st.column_config.SelectboxColumn("Category", options=itemCategories, width="medium"),
                    "Qty": st.column_config.NumberColumn("Qty", min_value=1, max_value=1000000, step=1, width="small"),
                    "Match": st.column_config.TextColumn("Match", width="medium"),
                    "Raw OCR": st.column_config.TextColumn("Raw OCR", width="medium"),
                },
                key=f"ocrReviewEditor_{st.session_state.get('ocrReviewNonce', 0)}",
            )

            ocrCommitBatch: list[dict] = []
            for _, r in editedOCRDF.iterrows():
                if not bool(r["Import"]):
                    continue
                itemNameClean = str(r["Item Name"] or "").strip()
                if not itemNameClean:
                    continue
                ocrCommitBatch.append(
                    {
                        "item_name": itemNameClean,
                        "qty": max(1, int(r["Qty"] or 1)),
                        "star_count": max(0, min(4, int(r["Stars"] or 0))),
                        "item_type": str(r["Category"] or "Other"),
                        "notes": "",
                    }
                )

            ocrDestLabel = ocrDestCharMap.get(ocrTargetChar, f"Character {ocrTargetChar}")
            colCommitOCR, colClearOCR = st.columns([3.0, 1.0])
            with colCommitOCR:
                if st.button(
                    f"📥 Import {len(ocrCommitBatch):,} Scanned Item(s) → Account {ocrTargetAcc} / {ocrDestLabel}",
                    type="primary",
                    width="stretch",
                    disabled=not bool(ocrCommitBatch),
                    key="btnCommitOCRImport",
                ):
                    stats = store.importCharacterItems(
                        platform=selectedPlatform,
                        accountSlot=ocrTargetAcc,
                        charSlot=ocrTargetChar,
                        itemsList=ocrCommitBatch,
                        replaceExisting=False,
                    )
                    st.session_state["stashActiveAccount"] = int(ocrTargetAcc)
                    st.session_state["stashActiveCharSlot"] = int(ocrTargetChar)
                    st.session_state.pop("ocrLastScanResult", None)
                    st.toast(
                        f"Imported OCR items to {ocrDestLabel}: {stats['added']} added, {stats['updated']} updated!"
                    )
                    st.rerun()
            with colClearOCR:
                if st.button("Clear Scan", width="stretch", key="btnClearOCRScan"):
                    st.session_state.pop("ocrLastScanResult", None)
                    st.rerun()
        else:
            st.warning(
                "No Fallout 76 item lines were detected in this crop. Open **Crop Box & OCR Preprocessing Preview** "
                "above to tighten the yellow box around the item names or try switching HUD Color / Contrast mode."
            )

        with st.expander("Raw OCR Text (Diagnostics)", expanded=False, key="expRawOCRDiag"):
            st.code(ocrScanRes.get("raw_text") or "(empty)", language="text")
