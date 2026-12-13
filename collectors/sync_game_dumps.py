"""
Lightweight Supplemental Game Catalog Sync (FWDekker/fo76-dumps).

Pulls only the small plain-text CSV / wiki assets (~9 MB total, zero 7zip needed)
from the latest FWDekker/fo76-dumps GitHub Release (or a local backup directory),
filters out dev/cut/NPC/Atomic Shop/untradeable records using Fallout 76 Editor IDs
and Keywords, and writes only the genuinely missing real in-game items into
`data/game_catalog_supplement.json` to complement `data/fandom_cache.json`.

All temporary downloads live inside a TemporaryDirectory and are automatically
removed on exit. Output is written atomically so failed fetches never corrupt or
wipe an existing supplement file.
"""

import argparse
import csv
from datetime import datetime, timezone
import io
import json
from pathlib import Path
import re
import tempfile

import requests

rootDir = Path(__file__).resolve().parent.parent
wikiCachePath = rootDir / "data" / "fandom_cache.json"
supplementCachePath = rootDir / "data" / "game_catalog_supplement.json"

githubLatestReleaseAPI = "https://api.github.com/repos/FWDekker/fo76-dumps/releases/latest"
githubTagReleaseAPI = "https://api.github.com/repos/FWDekker/fo76-dumps/releases/tags/{tag}"
requestHeaders = {"User-Agent": "Terminal76Trade/1.12 (Game Catalog Supplement; +https://terminal76.trade)"}

requiredAssetNames = (
    "tabular.MISC.csv",
    "tabular.ARMO.csv",
    "tabular.WEAP.csv",
    "tabular.ALCH.csv",
    "wiki.BOOK.wiki",
)

# Strict Editor ID blocklist to keep dev, cut, Atomic Shop, Season, NPC, & test records out
blockedEditorIDRegex = re.compile(
    r"(?:^|_)(?:ATX|SCORE|CUT|ZZZ|BACKUP|DEL|DEPRECATED|TEST|DEBUG|DUMMY|NONPLAYABLE|"
    r"QA|DEV|TEMP|WIP|NW|NPC|ENEMY|CREATURE|BOUNTY|POST|SKIN|QUEST|CHARGEN|DEFAULT|"
    r"UNOBTAINABLE|OLD|UNUSED|PLACEHOLDER|INTERNAL|TEMPLATE|REWARD|LOOT)(?:_|$)"
    r"|^cr[A-Z]|^Skin[A-Z]|^DLC0|GoldBullion|StampShop|AtomicShop|AtomShop",
    re.IGNORECASE,
)

# Fallout 76 keywords that explicitly mark untradeable, unsellable, non-playable, or ATX items
blockedKeywordTokens = (
    "nonplayertradable",
    "unsellableobject",
    "nondroppable",
    "playercannotequip",
    "atx_",
    "cut_",
    "petclothing",
    "pipboyskin",
)

# Clean display name guard: skip placeholder/bracketed/debug titles
blockedDisplayNameRegex = re.compile(
    r"^(?:test|debug|dummy|cut|unused|zz|do not use|placeholder|locked|[\(\{<])|"
    r"[\[\]]|"
    r"\b(?:do not use|deprecated|nonplayable|placeholder|test item|debug)\b|"
    r"[_]{2,}|\$\{|<[A-Za-z]+>",
    re.IGNORECASE,
)

cleanNormRegex = re.compile(r"[^a-z0-9]+")
bookBlockHeaderRegex = re.compile(r"^==\[[^\]]+\]\s*(.+?)\s*==\s*$")


def _normalizeCatalogKey(rawName: str) -> str:
    return cleanNormRegex.sub(" ", str(rawName or "").strip().lower()).strip()


def _isCleanEditorID(editorID: str) -> bool:
    edid = str(editorID or "").strip()
    if not edid:
        return False
    return not bool(blockedEditorIDRegex.search(edid))


def _isCleanKeywords(rawKeywords: str) -> bool:
    low = str(rawKeywords or "").lower()
    return not any(tok in low for tok in blockedKeywordTokens)


def _cleanDisplayName(rawName: str) -> str:
    """Collapses double spaces from raw ESM strings into crisp canonical spacing."""
    return " ".join(str(rawName or "").split())


def _isCleanDisplayName(rawName: str) -> bool:
    name = _cleanDisplayName(rawName)
    if len(name) < 3 or len(name) > 95:
        return False
    if not re.search(r"[A-Za-z]{2,}", name):
        return False
    if blockedDisplayNameRegex.search(name):
        return False
    return True


def _loadExistingWikiKeys(cachePath: Path = wikiCachePath) -> set[str]:
    existingKeys: set[str] = set()
    if not cachePath.exists():
        return existingKeys
    try:
        rawObj = json.loads(cachePath.read_text(encoding="utf-8"))
        if isinstance(rawObj, dict):
            for rawKey in rawObj.keys():
                cleanName = str(rawKey).lstrip("¬ ").strip()
                norm = _normalizeCatalogKey(cleanName)
                if norm:
                    existingKeys.add(norm)
    except (OSError, json.JSONDecodeError):
        pass
    return existingKeys


def _extractFromMiscCSV(csvText: str) -> dict[str, str]:
    """Extracts all Legendary Mod boxes (1★-4★), Bobbleheads, and clean loose mod boxes."""
    extracted: dict[str, str] = {}
    reader = csv.DictReader(io.StringIO(csvText), skipinitialspace=True)
    for row in reader:
        edid = str(row.get("Editor ID") or "").strip()
        rawName = str(row.get("Name") or "").strip()
        if not rawName or not edid:
            continue

        # 1. All 1★-4★ Legendary Mod Boxes ("¬ Anti-armor", "¬¬¬¬ Pin-Pointer's")
        if edid.startswith("LegendaryShard_"):
            if blockedEditorIDRegex.search(edid):
                continue
            cleanMod = rawName.lstrip("¬★☆* ").strip()
            if _isCleanDisplayName(cleanMod):
                extracted[cleanMod] = "Fallout 76 legendary mods"
            continue

        if not _isCleanEditorID(edid):
            continue

        # 2. Regular & Glowing Bobblehead pickups
        if ("BobbleHead_" in edid and edid.endswith("_Pickup")) and _isCleanDisplayName(rawName):
            extracted[rawName] = "Fallout 76 bobbleheads"
            continue

        # 3. Loose Weapon / Armor Mod boxes (e.g. Enclave Plasma / Power Armor loose mods)
        if edid.lower().startswith("miscmod_") and _isCleanDisplayName(rawName):
            extracted[rawName] = "Fallout 76 weapon mods"

    return extracted


def _extractFromArmoCSV(csvText: str) -> dict[str, str]:
    """Extracts playable tradeable Apparel, Masks, and Armor / Power Armor pieces."""
    extracted: dict[str, str] = {}
    reader = csv.DictReader(io.StringIO(csvText), skipinitialspace=True)
    for row in reader:
        edid = str(row.get("Editor ID") or "").strip()
        rawName = str(row.get("Name") or "").strip()
        kws = str(row.get("Keywords") or "")
        if not _isCleanDisplayName(rawName) or not _isCleanEditorID(edid) or not _isCleanKeywords(kws):
            continue

        # Skip non-human/creature race skins
        raceVal = str(row.get("Race") or "").lower()
        if raceVal and "humanrace" not in raceVal and "powerarmor" not in raceVal and "ghoul" not in raceVal and "default" not in raceVal:
            continue

        kwLow = kws.lower()
        if any(k in kwLow for k in ("clothingtypemask", "clothingtypehat", "clothingtypeheadwear", "hattypefasnachtmask")):
            extracted[rawName] = "Fallout 76 headwear"
        elif any(k in kwLow for k in ("clothingtypecostume", "clothingtypeoutfit", "clothingtypeunderarmor", "clothingtypespacesuit")):
            extracted[rawName] = "Fallout 76 outfits"
        elif any(k in kwLow for k in ("armortypepower", "dn_powerarmor_", "armortypeheavy", "armortypemedium", "armortypelight", "armorbodypart")):
            extracted[rawName] = "Fallout 76 armor"

    return extracted


def _extractFromWeapCSV(csvText: str) -> dict[str, str]:
    """Extracts playable tradeable Weapons (excluding creature/debug/untradeable weapons)."""
    extracted: dict[str, str] = {}
    reader = csv.DictReader(io.StringIO(csvText), skipinitialspace=True)
    for row in reader:
        edid = str(row.get("Editor ID") or "").strip()
        rawName = str(row.get("Name") or "").strip()
        kws = str(row.get("Keywords") or "")
        if not _isCleanDisplayName(rawName) or not _isCleanEditorID(edid) or not _isCleanKeywords(kws):
            continue

        try:
            weightVal = float(row.get("Weight") or 0)
            valueVal = float(row.get("Value") or 0)
        except ValueError:
            weightVal, valueVal = 0.0, 0.0
        if weightVal <= 0 and valueVal <= 0:
            continue

        kwLow = kws.lower()
        if any(k in kwLow for k in ("weapontype", "ma_misc_legendarycrafting_weapon", "modskill_guns", "modskill_energyguns", "modskill_melee")):
            extracted[rawName] = "Fallout 76 weapons"

    return extracted


def _extractFromAlchCSV(csvText: str) -> dict[str, str]:
    """Extracts playable tradeable Serums, Chems, Food, and Drinks."""
    extracted: dict[str, str] = {}
    reader = csv.DictReader(io.StringIO(csvText), skipinitialspace=True)
    for row in reader:
        edid = str(row.get("Editor ID") or "").strip()
        rawName = str(row.get("Name") or "").strip()
        kws = str(row.get("Keywords") or "")
        if not _isCleanDisplayName(rawName) or not _isCleanEditorID(edid) or not _isCleanKeywords(kws):
            continue

        kwLow = kws.lower()
        if any(
            k in kwLow
            for k in (
                "objecttypeserum",
                "objecttypechem",
                "objecttypefood",
                "objecttypedrink",
                "objecttypestimpak",
                "mealtypepackaged",
                "drinktypesoda",
            )
        ):
            extracted[rawName] = "Fallout 76 consumables"

    return extracted


def _extractFromBookWiki(wikiText: str) -> dict[str, str]:
    """Extracts playable Plans & Recipes from wiki.BOOK.wiki ('Plan: ...' / 'Recipe: ...')."""
    extracted: dict[str, str] = {}
    curTitle = ""
    curEDID = ""
    curCanTake = False

    def _flushBlock() -> None:
        if not curTitle or not curCanTake:
            return
        lowTitle = curTitle.lower()
        if not (lowTitle.startswith("plan:") or lowTitle.startswith("recipe:")):
            return
        if not _isCleanDisplayName(curTitle) or not _isCleanEditorID(curEDID):
            return
        catLabel = "Fallout 76 recipes" if lowTitle.startswith("recipe:") else "Fallout 76 plans"
        extracted[curTitle] = catLabel

    for rawLine in wikiText.splitlines():
        line = rawLine.strip()
        hdrMatch = bookBlockHeaderRegex.match(line)
        if hdrMatch:
            _flushBlock()
            curTitle = hdrMatch.group(1).strip()
            curEDID = ""
            curCanTake = False
            continue
        if line.startswith("Editor ID:"):
            curEDID = line.split(":", 1)[1].strip()
        elif line.startswith("Can be taken:"):
            curCanTake = line.split(":", 1)[1].strip().lower() == "yes"

    _flushBlock()
    return extracted


def _fetchReleaseAssetTexts(
    releaseTag: str | None = None,
    localDir: Path | None = None,
) -> tuple[str, dict[str, str]]:
    """
    Loads the 5 plain-text dump files either from a local backup folder (--local-dir)
    or by downloading them into an auto-cleaned TemporaryDirectory from GitHub Releases.
    """
    if localDir is not None:
        loaded: dict[str, str] = {}
        for fname in requiredAssetNames:
            fpath = localDir / fname
            if fpath.exists():
                loaded[fname] = fpath.read_text(encoding="utf-8", errors="replace")
        if not loaded:
            raise FileNotFoundError(f"No fo76-dumps files found in {localDir}")
        return f"local:{localDir.name}", loaded

    apiURL = (
        githubTagReleaseAPI.format(tag=releaseTag)
        if releaseTag
        else githubLatestReleaseAPI
    )
    relResp = requests.get(apiURL, headers=requestHeaders, timeout=20)
    relResp.raise_for_status()
    relObj = relResp.json()
    tagName = str(relObj.get("tag_name") or "unknown")
    assetsByName = {
        str(a.get("name")): str(a.get("browser_download_url"))
        for a in (relObj.get("assets") or [])
        if a.get("name") and a.get("browser_download_url")
    }

    loadedTexts: dict[str, str] = {}
    with tempfile.TemporaryDirectory(prefix="t76_dumps_") as tmpDirStr:
        tmpPath = Path(tmpDirStr)
        for fname in requiredAssetNames:
            dlURL = assetsByName.get(fname)
            if not dlURL:
                continue
            resp = requests.get(dlURL, headers=requestHeaders, timeout=45)
            resp.raise_for_status()
            tmpFile = tmpPath / fname
            tmpFile.write_bytes(resp.content)
            loadedTexts[fname] = tmpFile.read_text(encoding="utf-8", errors="replace")
        # TemporaryDirectory automatically wipes every downloaded dump file right here!

    return tagName, loadedTexts


def syncGameCatalogSupplement(
    releaseTag: str | None = None,
    localDir: Path | None = None,
    outputPath: Path = supplementCachePath,
) -> dict:
    """
    Fetches FWDekker/fo76-dumps release files, filters to clean playable items not already
    present in data/fandom_cache.json, and atomically writes data/game_catalog_supplement.json.
    """
    existingWikiKeys = _loadExistingWikiKeys(wikiCachePath)
    resolvedTag, assetTexts = _fetchReleaseAssetTexts(releaseTag=releaseTag, localDir=localDir)

    mergedCandidates: dict[str, str] = {}
    # Order determines priority if the same name appears in multiple tables
    extractors = (
        ("tabular.MISC.csv", _extractFromMiscCSV),
        ("tabular.ARMO.csv", _extractFromArmoCSV),
        ("tabular.WEAP.csv", _extractFromWeapCSV),
        ("tabular.ALCH.csv", _extractFromAlchCSV),
        ("wiki.BOOK.wiki", _extractFromBookWiki),
    )

    perSourceCounts: dict[str, int] = {}
    for fname, extractFn in extractors:
        rawText = assetTexts.get(fname)
        if not rawText:
            perSourceCounts[fname] = 0
            continue
        found = extractFn(rawText)
        perSourceCounts[fname] = len(found)
        for itemName, itemCat in found.items():
            mergedCandidates.setdefault(itemName, itemCat)

    # Keep ONLY genuinely missing items not already covered by data/fandom_cache.json
    supplementItems: dict[str, str] = {}
    seenSupplementKeys: set[str] = set()
    for rawItemName in sorted(mergedCandidates.keys(), key=str.lower):
        itemName = _cleanDisplayName(rawItemName)
        normKey = _normalizeCatalogKey(itemName)
        if not normKey or normKey in existingWikiKeys or normKey in seenSupplementKeys:
            continue
        seenSupplementKeys.add(normKey)
        supplementItems[itemName] = mergedCandidates[rawItemName]

    payload = {
        "meta": {
            "source": "FWDekker/fo76-dumps",
            "release_tag": resolvedTag,
            "synced_at": datetime.now(timezone.utc).isoformat(),
            "wiki_baseline_count": len(existingWikiKeys),
            "supplement_count": len(supplementItems),
            "per_source_extracted": perSourceCounts,
        },
        "items": supplementItems,
    }

    outputPath.parent.mkdir(parents=True, exist_ok=True)
    tmpOut = outputPath.with_suffix(".json.tmp")
    tmpOut.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    tmpOut.replace(outputPath)
    return payload["meta"]


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Sync missing Fallout 76 items from FWDekker/fo76-dumps into data/game_catalog_supplement.json."
    )
    parser.add_argument("--tag", default=None, help="Optional specific GitHub release tag (defaults to latest).")
    parser.add_argument("--local-dir", default=None, help="Optional local backup folder containing the CSV/wiki dump files.")
    args = parser.parse_args()

    localPath = Path(args.local_dir).resolve() if args.local_dir else None
    meta = syncGameCatalogSupplement(releaseTag=args.tag, localDir=localPath)
    print(
        f"Synced FWDekker/fo76-dumps ({meta['release_tag']}): "
        f"+{meta['supplement_count']:,} new items complementing {meta['wiki_baseline_count']:,} wiki items."
    )
    print("Per-source extracted:", meta["per_source_extracted"])
    print(f"Saved cleanly to {supplementCachePath}")


if __name__ == "__main__":
    main()
