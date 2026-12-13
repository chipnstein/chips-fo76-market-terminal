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
    "PLAN": "NOTES",
    "PLANS": "NOTES",
    "AID": "AID",
    "FOOD_WATER": "FOOD_WATER",
    "FOOD": "FOOD_WATER",
    "HOLO": "HOLO",
    "AMMO": "AMMO",
    "MISC": "MISC",
    "JUNK": "JUNK",
}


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


def _extractRawRecordsFromJSON(parsedObj) -> tuple[list[dict], str | None]:
    """
    Walks Invent-O-Matic-Stash JSON structures (list of items, {'items': [...]},
    or nested character dicts) and returns (flatItemDicts, detectedCharacterName).
    """
    records: list[dict] = []
    detectedChar: str | None = None

    def _walk(node, parentChar: str | None = None) -> None:
        nonlocal detectedChar
        if isinstance(node, list):
            for entry in node:
                if isinstance(entry, dict) and ("text" in entry or "name" in entry):
                    if parentChar and not entry.get("char"):
                        entry = {**entry, "char": parentChar}
                    records.append(entry)
                else:
                    _walk(entry, parentChar=parentChar)
        elif isinstance(node, dict):
            if "text" in node and ("count" in node or "itemType" in node or "filterFlag" in node):
                if parentChar and not node.get("char"):
                    node = {**node, "char": parentChar}
                records.append(node)
                return

            charHint = node.get("char") or node.get("characterName") or parentChar
            if isinstance(charHint, str) and charHint.strip() and not detectedChar:
                detectedChar = charHint.strip()

            for key, val in node.items():
                if key in ("apiMethods", "characterInfo", "playerInfo", "meta"):
                    continue
                nextChar = charHint
                if isinstance(val, dict) and ("playerInventory" in val or "stashInventory" in val or "items" in val):
                    nextChar = key if key not in ("items", "data", "inventory") else charHint
                if key in ("playerInventory", "stashInventory") and isinstance(val, list):
                    for itemRow in val:
                        if isinstance(itemRow, dict):
                            enriched = {**itemRow}
                            enriched.setdefault("source", key)
                            if nextChar:
                                enriched.setdefault("char", nextChar)
                            records.append(enriched)
                else:
                    _walk(val, parentChar=nextChar)

    _walk(parsedObj)
    return records, detectedChar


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
            "rawRowCount": 0,
            "items": [],
        }

    lookupMap = catalogLookup if catalogLookup is not None else loadCatalogLookup()[0]
    detectedFormat = "csv"
    detectedDelim = ""
    detectedChar: str | None = None
    rawRows: list[dict] = []

    # 1. Auto-detect JSON vs delimited CSV/INI
    if textContent[0] in ("{", "["):
        try:
            jsonObj = json.loads(textContent)
            rawRows, detectedChar = _extractRawRecordsFromJSON(jsonObj)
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

    # 2. Normalize & consolidate stackable rows (keep distinct star tiers/levels separate)
    consolidated: dict[tuple, dict] = {}
    for row in rawRows:
        rawName = str(row.get("text") or row.get("name") or "").strip()
        if not rawName:
            continue

        qtyVal = _parseInt(row.get("count"), defaultVal=1)
        if qtyVal <= 0:
            continue

        itemType = _normalizeItemType(row.get("itemType") or row.get("itemCategory"))
        itemLevel = _parseInt(row.get("itemLevel"), defaultVal=0)
        explicitStars = _parseInt(row.get("numLegendaryStars"), defaultVal=0)
        isTradable = _parseBool(row.get("isTradable"), defaultVal=True)
        sourceLoc = str(row.get("source") or "stashInventory").strip()
        rowChar = str(row.get("char") or "").strip()
        if rowChar and rowChar not in ("---", "_") and not detectedChar:
            detectedChar = rowChar

        cleanName, starCount, looksCustom = _cleanItemNameAndStars(
            rawName,
            itemType=itemType,
            explicitStars=explicitStars,
        )
        matchedCanonical, isCatalogMatched = _matchCatalogName(cleanName, lookupMap)
        displayName = matchedCanonical if (matchedCanonical and not looksCustom) else cleanName
        isCustomOrUnmatched = looksCustom or (not isCatalogMatched)

        # Unique item key: merges identical stacks across playerInventory + stashInventory
        itemKeyTuple = (
            buildCleanLookupKey(displayName),
            itemType,
            starCount,
            itemLevel,
            isTradable,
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
            }

    itemsList = sorted(
        consolidated.values(),
        key=lambda x: (x["itemType"], -x["starCount"], x["cleanName"].lower()),
    )

    return {
        "format": detectedFormat,
        "delimiter": detectedDelim,
        "detectedCharacter": detectedChar,
        "rawRowCount": len(rawRows),
        "items": itemsList,
    }
