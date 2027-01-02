"""
Auto-detecting Inventory Export Parser for Fallout 76 (Invent-O-Matic-Stash).

Supports:
  - JSON exports (default mod output: dict with 'items' list, nested character maps, or flat list)
  - Delimited CSV / INI exports with auto-detected delimiter (',', ';', '\\t', '|')

Normalizes Fallout 76 UI tag-mod prefixes (e.g. '¬¬¬ Arms Keeper's', '¶[DOps] Plan: ...'),
extracts star tiers (1-4) for mod boxes and legendary weapons/armor without storing individual
mod rolls, merges identical stackable items across inventory & stash, and flags custom/unmatched
item names against the official Fallout Wiki catalog.
"""

import csv
import io
import json
import re
from pathlib import Path

rootDir = Path(__file__).resolve().parent.parent
wikiCachePath = rootDir / "data" / "fandom_cache.json"
supplementCachePath = rootDir / "data" / "game_catalog_supplement.json"

# Leading UI-tag symbols commonly added by Fallout 76 inventory tagger mods
starPrefixRegex = re.compile(r"^\s*(¬+)\s*(.*)$")
leadingTagPrefixRegex = re.compile(
    r"^\s*[¬±¶¤§•\*¢£¥°\-\+]*(?:\s*\[[^\]]{1,24}\]\s*)*",
    re.UNICODE,
)
trailingSymbolRegex = re.compile(r"\s*[¢£¥¤§¶±¬★☆]+\s*$", re.UNICODE)
cleanKeyRegex = re.compile(r"[^a-z0-9]+")

itemTypeNormalizeMap: dict[str, str] = {
    "WEAPON": "WEAPON",
    "WEAPONS": "WEAPON",
    "ARMOR": "ARMOR",
    "APPAREL": "APPAREL",
    "MOD": "MODS",
    "MODS": "MODS",
    "NOTE": "NOTES",
    "NOTES": "NOTES",
    "PLAN": "PLANS",
    "PLANS": "PLANS",
    "AID": "AID",
    "FOOD_WATER": "FOOD_WATER",
    "FOOD": "FOOD_WATER",
    "HOLO": "HOLO",
    "AMMO": "AMMO",
    "MISC": "MISC",
    "JUNK": "JUNK",
}

stashItemCategories: tuple[str, ...] = (
    "Weapon",
    "Armor / PA",
    "Apparel",
    "Legendary Mod",
    "Mod",
    "Plan / Recipe",
    "Note / Map",
    "Bobblehead / Magazine",
    "Aid / Chem / Serum",
    "Food / Drink",
    "Junk / Flux",
    "Ammo",
    "Holotape",
    "Misc",
    "Other",
)

magazineNameTokens: tuple[str, ...] = (
    "bobblehead",
    "live & love",
    "backwoodsman",
    "guns and bullets",
    "tesla science",
    "grognak",
    "astoundingly",
    "tumblers today",
    "tales from the west virginia",
    "u.s. covert",
    "unstoppables",
    "scouts' life",
)


def buildCleanLookupKey(rawText: str) -> str:
    """Lowercase alphanumeric key so punctuation differences still match catalog items."""
    return cleanKeyRegex.sub(" ", str(rawText or "").lower()).strip()


def loadCatalogLookup() -> tuple[dict[str, str], list[str]]:
    """
    Loads tradeable item names from data/fandom_cache.json (primary) complemented by
    data/game_catalog_supplement.json (FWDekker/fo76-dumps missing items).
    Returns (cleanKey -> canonicalName dict, sorted canonicalName list).
    """
    lookupMap: dict[str, str] = {}

    def _mergeKeys(rawCatalog: object) -> None:
        if not isinstance(rawCatalog, dict):
            return
        for rawKey in rawCatalog.keys():
            if str(rawKey).startswith("-"):
                continue
            cleanName = str(rawKey).lstrip("¬ ").strip()
            if cleanName:
                cleanKey = buildCleanLookupKey(cleanName)
                if cleanKey and cleanKey not in lookupMap:
                    lookupMap[cleanKey] = cleanName

    if wikiCachePath.exists():
        try:
            _mergeKeys(json.loads(wikiCachePath.read_text(encoding="utf-8")))
        except (OSError, json.JSONDecodeError):
            pass

    if supplementCachePath.exists():
        try:
            suppObj = json.loads(supplementCachePath.read_text(encoding="utf-8"))
            _mergeKeys(suppObj.get("items") if isinstance(suppObj, dict) else None)
        except (OSError, json.JSONDecodeError):
            pass

    sortedNames = sorted(set(lookupMap.values()), key=str.lower)
    return lookupMap, sortedNames


def _parseBool(rawVal, defaultVal: bool = True) -> bool:
    if isinstance(rawVal, bool):
        return rawVal
    if rawVal is None:
        return defaultVal
    low = str(rawVal).strip().lower()
    if low in ("true", "1", "yes", "y"):
        return True
    if low in ("false", "0", "no", "n"):
        return False
    return defaultVal


def _parseInt(rawVal, defaultVal: int = 0) -> int:
    if rawVal is None:
        return defaultVal
    if isinstance(rawVal, bool):
        return defaultVal
    if isinstance(rawVal, (int, float)):
        return int(rawVal)
    cleaned = str(rawVal).strip().replace(",", "")
    if not cleaned or cleaned in ("---", "_", "null", "none", "n/a"):
        return defaultVal
    try:
        return int(float(cleaned))
    except ValueError:
        return defaultVal


def _detectDelimiter(headerLine: str) -> str:
    """Auto-detects the column delimiter from the CSV header row."""
    candidates = [",", ";", "\t", "|"]
    bestDelim = ","
    bestCount = -1
    for delim in candidates:
        cnt = headerLine.count(delim)
        if cnt > bestCount:
            bestCount = cnt
            bestDelim = delim
    return bestDelim if bestCount > 0 else ","


def _cleanMetaTag(rawVal: object) -> str | None:
    """Extracts a clean non-placeholder account or character tag from an export field."""
    if rawVal is None or isinstance(rawVal, bool):
        return None
    textVal = str(rawVal).strip()
    if not textVal or textVal.lower() in ("---", "_", "null", "none", "n/a", "unknown", "default"):
        return None
    return textVal[:64]


def _itemTypeFromFilterFlag(rawFlag: object) -> str:
    """
    Decodes Fallout 76's Scaleform inventory filterFlag bitmask into a parser itemType code.
    Bit 0x1 marks Favorited items, so bitwise tests are used rather than exact equality.
    """
    flagInt = _parseInt(rawFlag, defaultVal=0)
    if flagInt <= 0:
        return "OTHER"
    if flagInt & 0x0800:
        return "PLANS"
    if flagInt & 0x0400:
        return "NOTES"
    if flagInt & 0x0004:
        return "WEAPON"
    if flagInt & 0x0008:
        return "ARMOR"
    if flagInt & 0x0010:
        return "APPAREL"
    if flagInt & 0x0020:
        return "FOOD_WATER"
    if flagInt & 0x0040:
        return "AID"
    if flagInt & 0x8000:
        return "MODS"
    if flagInt & 0x4000:
        return "JUNK"
    if flagInt & 0x10000:
        return "AMMO"
    if flagInt & 0x20000:
        return "HOLO"
    if flagInt & 0x2000:
        return "MISC"
    return "OTHER"


def mapParserTypeToStashCategory(
    parserType: str,
    itemName: str = "",
    starCount: int = 0,
) -> str:
    """Maps Invent-O-Matic-Stash itemType codes (CSV or JSON filterFlag) into My Stash display categories."""
    upperType = str(parserType or "").upper()
    lowName = str(itemName or "").lower().strip()
    starsInt = max(0, min(4, int(starCount or 0)))

    if upperType == "PLANS" or lowName.startswith("plan:") or lowName.startswith("recipe:"):
        return "Plan / Recipe"
    if upperType == "NOTES":
        return "Note / Map"
    if upperType == "MODS":
        return "Legendary Mod" if starsInt > 0 else "Mod"
    if upperType in ("AID", "OTHER") and any(tok in lowName for tok in magazineNameTokens):
        return "Bobblehead / Magazine"

    typeMap = {
        "WEAPON": "Weapon",
        "ARMOR": "Armor / PA",
        "APPAREL": "Apparel",
        "AID": "Aid / Chem / Serum",
        "FOOD_WATER": "Food / Drink",
        "JUNK": "Junk / Flux",
        "AMMO": "Ammo",
        "HOLO": "Holotape",
        "MISC": "Misc",
    }
    if upperType in typeMap:
        return typeMap[upperType]

    # Fallback name heuristics only when neither itemType nor filterFlag was provided
    if "treasure map" in lowName or lowName.endswith(" note"):
        return "Note / Map"
    if "holotape" in lowName:
        return "Holotape"
    if any(k in lowName for k in ("serum", "stimpak", "radaway", "rad-x", "mentats", "psychobuff", "overdrive", "stealth boy", "lunchbox")):
        return "Aid / Chem / Serum"
    if any(k in lowName for k in ("nuka-", "company tea", "canned ", "soup", "water", "coffee", "honey", "bubblegum", "sugar bombs")):
        return "Food / Drink"
    if any(k in lowName for k in ("round", "cartridge", "ammo", "fusion cell", "plasma core", "fusion core", "railway spike", "camera film")):
        return "Ammo"
    if any(k in lowName for k in ("bait", "plushie", "card", "bobby pin", "key", "token", "ore")):
        return "Misc"
    if any(k in lowName for k in ("flux", "scrap", "junk", "bulk ")):
        return "Junk / Flux"
    if any(k in lowName for k in ("mask", "jumpsuit", "coat", "dress", "uniform", "hat", "hood", "outfit", "asylum", "jacket", "suit")):
        return "Apparel"
    return "Other"


def _extractRawRecordsFromJSON(parsedObj) -> tuple[list[dict], str | None, str | None]:
    """
    Walks Invent-O-Matic-Stash JSON structures (list of items, {'items': [...]},
    or nested character/account dicts) and returns (flatItemDicts, detectedCharacter, detectedAccount).
    """
    records: list[dict] = []
    detectedChar: str | None = None
    detectedAccount: str | None = None

    def _walk(node, parentChar: str | None = None, parentAccount: str | None = None) -> None:
        nonlocal detectedChar, detectedAccount
        if isinstance(node, list):
            for entry in node:
                if isinstance(entry, dict) and ("text" in entry or "name" in entry):
                    enriched = entry
                    if (parentChar and not entry.get("char")) or (parentAccount and not entry.get("account")):
                        enriched = {**entry}
                        if parentChar and not enriched.get("char"):
                            enriched["char"] = parentChar
                        if parentAccount and not enriched.get("account"):
                            enriched["account"] = parentAccount
                    records.append(enriched)
                else:
                    _walk(entry, parentChar=parentChar, parentAccount=parentAccount)
        elif isinstance(node, dict):
            if "text" in node and ("count" in node or "itemType" in node or "filterFlag" in node):
                enriched = node
                if (parentChar and not node.get("char")) or (parentAccount and not node.get("account")):
                    enriched = {**node}
                    if parentChar and not enriched.get("char"):
                        enriched["char"] = parentChar
                    if parentAccount and not enriched.get("account"):
                        enriched["account"] = parentAccount
                records.append(enriched)
                return

            # Inspect optional characterInfo / playerInfo / meta / Scaleform InfoData headers
            charHint = (
                _cleanMetaTag(node.get("char"))
                or _cleanMetaTag(node.get("characterName"))
                or _cleanMetaTag(node.get("charName"))
                or parentChar
            )
            accHint = (
                _cleanMetaTag(node.get("account"))
                or _cleanMetaTag(node.get("accountName"))
                or parentAccount
            )
            accInfoObj = node.get("AccountInfoData")
            if isinstance(accInfoObj, dict):
                accHint = _cleanMetaTag(accInfoObj.get("name")) or accHint
            charInfoObj = node.get("CharacterInfoData")
            if isinstance(charInfoObj, dict):
                charHint = (
                    _cleanMetaTag(charInfoObj.get("name"))
                    or _cleanMetaTag(charInfoObj.get("characterName"))
                    or charHint
                )
            for infoKey in ("characterInfo", "playerInfo", "meta"):
                infoObj = node.get(infoKey)
                if isinstance(infoObj, dict):
                    charHint = (
                        _cleanMetaTag(infoObj.get("char"))
                        or _cleanMetaTag(infoObj.get("characterName"))
                        or _cleanMetaTag(infoObj.get("charName"))
                        or _cleanMetaTag(infoObj.get("name"))
                        or charHint
                    )
                    accHint = (
                        _cleanMetaTag(infoObj.get("account"))
                        or _cleanMetaTag(infoObj.get("accountName"))
                        or accHint
                    )

            if charHint and not detectedChar:
                detectedChar = charHint
            if accHint and not detectedAccount:
                detectedAccount = accHint

            for key, val in node.items():
                if key in ("apiMethods", "characterInfo", "playerInfo", "meta", "AccountInfoData", "CharacterInfoData"):
                    continue
                nextChar = charHint
                nextAccount = accHint
                if isinstance(val, dict) and ("playerInventory" in val or "stashInventory" in val or "items" in val):
                    if key not in ("items", "data", "inventory"):
                        nextChar = _cleanMetaTag(key) or charHint
                if key in ("playerInventory", "stashInventory") and isinstance(val, list):
                    for itemRow in val:
                        if isinstance(itemRow, dict):
                            enriched = {**itemRow}
                            enriched.setdefault("source", key)
                            if nextChar:
                                enriched.setdefault("char", nextChar)
                            if nextAccount:
                                enriched.setdefault("account", nextAccount)
                            records.append(enriched)
                else:
                    _walk(val, parentChar=nextChar, parentAccount=nextAccount)

    _walk(parsedObj)
    return records, detectedChar, detectedAccount


def _cleanItemNameAndStars(rawText: str, itemType: str, explicitStars: int) -> tuple[str, int, bool]:
    """
    Cleans UI tag-mod prefixes & trailing symbols while extracting star count (1-4).
    Returns (cleanName, starCount, looksCustomRenamed).
    """
    trimmed = str(rawText or "").strip()
    looksCustom = trimmed.startswith("-") or trimmed.startswith("*") or "¢" in trimmed

    # Detect legendary mod-box star count from leading '¬' repetitions (¬ = 1★ .. ¬¬¬¬ = 4★)
    modPrefixStars = 0
    starMatch = starPrefixRegex.match(trimmed)
    if starMatch:
        leadingNotSigns = starMatch.group(1)
        remainder = starMatch.group(2).strip()
        # Only treat '¬' count as mod star tier when not immediately followed by a bracket tag like '¬[GIFTS]'
        if remainder and not remainder.startswith("["):
            modPrefixStars = min(4, len(leadingNotSigns))
            trimmed = remainder

    # Strip remaining UI tag-mod symbols and bracket tags like '¶[DOps] ' or '±[ALIENS] '
    cleaned = leadingTagPrefixRegex.sub("", trimmed)
    cleaned = trailingSymbolRegex.sub("", cleaned)
    cleaned = " ".join(cleaned.split()).strip()

    # Fallback if stripping left an empty string
    if not cleaned:
        cleaned = " ".join(str(rawText or "Unknown Item").split())

    resolvedStars = max(0, min(4, explicitStars if explicitStars > 0 else modPrefixStars))
    if itemType == "MODS" and resolvedStars == 0 and modPrefixStars > 0:
        resolvedStars = modPrefixStars

    return cleaned, resolvedStars, looksCustom


def _matchCatalogName(
    cleanName: str,
    catalogLookup: dict[str, str],
) -> tuple[str | None, bool]:
    """Matches cleanName against fandom_cache.json (handling minor punctuation/plural diffs)."""
    if not catalogLookup:
        return None, True
    keyVal = buildCleanLookupKey(cleanName)
    candidates = [keyVal]
    if keyVal.endswith("s") and len(keyVal) > 3:
        candidates.append(keyVal[:-1])
    if keyVal.startswith("plan "):
        candidates.append(keyVal[5:].strip())
    if keyVal.startswith("recipe "):
        candidates.append(keyVal[7:].strip())

    for cand in candidates:
        if cand in catalogLookup:
            return catalogLookup[cand], True
    return None, False


def _normalizeItemType(rawType: str | None) -> str:
    upperType = str(rawType or "OTHER").strip().upper()
    return itemTypeNormalizeMap.get(upperType, upperType or "OTHER")


def parseInventoryExport(
    rawBytes: bytes,
    catalogLookup: dict[str, str] | None = None,
) -> dict:
    """
    Parses an uploaded Invent-O-Matic-Stash export (.ini / .csv / .json).
    Returns:
      {
        "format": "json" | "csv",
        "delimiter": "," | ";" | ...,
        "detectedCharacter": str | None,
        "rawRowCount": int,
        "items": [ ...consolidated item dicts... ],
      }
    """
    textContent = rawBytes.decode("utf-8-sig", errors="replace").strip()
    if not textContent:
        return {
            "format": "empty",
            "delimiter": "",
            "detectedCharacter": None,
            "detectedAccount": None,
            "rawRowCount": 0,
            "items": [],
        }

    lookupMap = catalogLookup if catalogLookup is not None else loadCatalogLookup()[0]
    detectedFormat = "csv"
    detectedDelim = ""
    detectedChar: str | None = None
    detectedAccount: str | None = None
    rawRows: list[dict] = []

    # 1. Auto-detect JSON vs delimited CSV/INI
    if textContent[0] in ("{", "["):
        try:
            jsonObj = json.loads(textContent)
            rawRows, detectedChar, detectedAccount = _extractRawRecordsFromJSON(jsonObj)
            detectedFormat = "json"
        except json.JSONDecodeError as err:
            raise ValueError(f"File looks like JSON but could not be parsed: {err}") from err
    else:
        lines = [ln for ln in textContent.splitlines() if ln.strip()]
        if len(lines) < 2:
            raise ValueError("Export file must include a header row and at least one item row.")
        detectedDelim = _detectDelimiter(lines[0])
        reader = csv.DictReader(io.StringIO("\n".join(lines)), delimiter=detectedDelim)
        if not reader.fieldnames:
            raise ValueError("Could not detect column headers in CSV/INI export.")
        # Normalize header whitespace/casing cleanly
        for row in reader:
            normRow = {str(k).strip(): v for k, v in row.items() if k is not None}
            rawRows.append(normRow)

    # 2. Normalize & consolidate stackable rows (keep distinct star tiers/levels/characters separate)
    consolidated: dict[tuple, dict] = {}
    for row in rawRows:
        rawName = str(row.get("text") or row.get("name") or "").strip()
        if not rawName:
            continue

        qtyVal = _parseInt(row.get("count"), defaultVal=1)
        if qtyVal <= 0:
            continue

        rawTypeVal = row.get("itemType")
        if not rawTypeVal and row.get("itemCategory") not in (None, "", 0, "0"):
            rawTypeVal = row.get("itemCategory")
        itemType = _normalizeItemType(rawTypeVal) if rawTypeVal else _itemTypeFromFilterFlag(row.get("filterFlag"))
        itemLevel = _parseInt(row.get("itemLevel"), defaultVal=0)
        explicitStars = _parseInt(row.get("numLegendaryStars"), defaultVal=0)
        isTradable = _parseBool(row.get("isTradable"), defaultVal=True)
        sourceLoc = str(row.get("source") or "stashInventory").strip()
        rowChar = _cleanMetaTag(row.get("char") or row.get("characterName") or row.get("charName"))
        rowAccount = _cleanMetaTag(row.get("account") or row.get("accountName"))
        if rowChar and not detectedChar:
            detectedChar = rowChar
        if rowAccount and not detectedAccount:
            detectedAccount = rowAccount

        cleanName, starCount, looksCustom = _cleanItemNameAndStars(
            rawName,
            itemType=itemType,
            explicitStars=explicitStars,
        )
        matchedCanonical, isCatalogMatched = _matchCatalogName(cleanName, lookupMap)
        displayName = matchedCanonical if (matchedCanonical and not looksCustom) else cleanName
        isCustomOrUnmatched = looksCustom or (not isCatalogMatched)

        # Unique item key: merges identical stacks across playerInventory + stashInventory
        # within the same (account, char) scope.
        itemKeyTuple = (
            buildCleanLookupKey(displayName),
            itemType,
            starCount,
            itemLevel,
            isTradable,
            (rowAccount or "").lower(),
            (rowChar or "").lower(),
        )
        itemKeyStr = "|".join(str(p) for p in itemKeyTuple)

        if itemKeyTuple in consolidated:
            existing = consolidated[itemKeyTuple]
            existing["totalQty"] += qtyVal
            if "player" in sourceLoc.lower():
                existing["invQty"] += qtyVal
            else:
                existing["stashQty"] += qtyVal
        else:
            invQty = qtyVal if "player" in sourceLoc.lower() else 0
            stashQty = 0 if "player" in sourceLoc.lower() else qtyVal
            consolidated[itemKeyTuple] = {
                "itemKey": itemKeyStr,
                "rawName": rawName,
                "cleanName": displayName,
                "itemType": itemType,
                "starCount": starCount,
                "itemLevel": itemLevel,
                "isTradable": isTradable,
                "isCustomOrUnmatched": isCustomOrUnmatched,
                "totalQty": qtyVal,
                "invQty": invQty,
                "stashQty": stashQty,
                "accountName": rowAccount,
                "charName": rowChar,
            }

    itemsList = sorted(
        consolidated.values(),
        key=lambda x: (x["itemType"], -x["starCount"], x["cleanName"].lower()),
    )

    return {
        "format": detectedFormat,
        "delimiter": detectedDelim,
        "detectedCharacter": detectedChar,
        "detectedAccount": detectedAccount,
        "rawRowCount": len(rawRows),
        "items": itemsList,
    }
