"""
Curated Appalachia Spawn Database builder & patch-sync pipeline for Terminal76.trade.

Streams ONLY `data/Mappalachia.db` (~168 MB) from the latest `AHeroicLlama/Mappalachia`
GitHub release via HTTP Range request (skipping 500+ MB of interior renders), curates
high-value Fallout 76 spawns (enemies/creatures, collectibles, challenge staples, all 37
scrap components, flora/flux, ore veins/deposits, and all 463 named POIs), spatially
clusters exterior spots + door-linked interiors, and writes atomically to gitignored
`data/appalachia_spawns.db` (~3 to 8 MB).

Data attribution: Fallout 76 game coordinates via Mappalachia (AHeroicLlama) / Bethesda Softworks.
"""

from __future__ import annotations

import argparse
from collections import defaultdict
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import re
import sqlite3
import struct
import sys
import tempfile
import urllib.request
import zlib

# Ensure project root is importable when invoked directly as `python collectors/sync_map_spawns.py`
rootDir = Path(__file__).resolve().parent.parent
if str(rootDir) not in sys.path:
    sys.path.insert(0, str(rootDir))

from database.map_spawns_db import (
    burningSpringsCalibration,
    defaultMapSpawnsDBPath,
    initMapSpawnsSchema,
    worldToMapPixel,
)


userAgentHeader = "Terminal76-SpawnSync/1.0 (+https://terminal76.trade)"
mappalachiaReleasesAPI = "https://api.github.com/repos/AHeroicLlama/Mappalachia/releases/latest"
appalachiaSpaceID = 2480661
exteriorClusterGridUnits = 7500.0  # ~53px on the 4096x4096 map
maxClustersPerEntity = 160

minervaCampLabels = {
    "foundation",
    "the crater",
    "fort atlas",
    "the whitespring resort",
}

# Curated LVLI leveled-spawn mappings: (editorID prefix/substring -> slug, displayName, category, subCat, aliases)
lvliExactRules: list[tuple[str, str, str, str, str, str]] = [
    ("LPI_Loot_Bobbleheads", "bobblehead", "Bobblehead", "Collectible", "Collectible", "bobbleheads leader intelligence agility"),
    ("LPI_Loot_Magazines", "magazine", "Magazine", "Collectible", "Collectible", "magazines live love backwoodsman guns bullets"),
    ("LPI_Loot_CapsStash_Tin", "caps_stash", "Caps Stash", "Collectible", "Collectible", "caps stashes bottlecaps tin"),
    ("LPI_StealthBoy", "stealth_boy", "Stealth Boy", "Collectible", "Tech", "stealth boys"),
    ("LPI_PowerArmorFurniture_", "power_armor_chassis", "Power Armor Chassis", "Collectible", "Power Armor", "power armor frame suit"),
    ("LPI_Drink_NukaCola_Quantum", "nuka_cola_quantum", "Nuka-Cola Quantum", "Food / Drink / Chem", "Nuka-Cola", "nuka quantum cola soda"),
    ("LPI_Drink_NukaCola_Cherry", "nuka_cherry", "Nuka-Cherry", "Food / Drink / Chem", "Nuka-Cola", "nuka cherry cola soda"),
    ("LPI_Drink_NukaCola_Cranberry", "nuka_cola_cranberry", "Nuka-Cola Cranberry", "Food / Drink / Chem", "Nuka-Cola", "nuka cranberry cola xp"),
    ("LPI_Drink_NukaCola_Wild", "nuka_cola_wild", "Nuka-Cola Wild", "Food / Drink / Chem", "Nuka-Cola", "nuka wild cola"),
    ("LPI_Drink_NukaCola", "nuka_cola", "Nuka-Cola (World & Machines)", "Food / Drink / Chem", "Nuka-Cola", "nuka cola cherry quantum soda machine"),
    ("LPI_Food_Packaged_Dogfood", "canned_dog_food", "Canned Dog Food", "Food / Drink / Chem", "Pre-War Food", "dog food pre-war food eat"),
    ("LPI_Food_Packaged_PorknBeans", "pork_n_beans", "Pork n' Beans", "Food / Drink / Chem", "Pre-War Food", "pork n beans pork and beans pre-war food eat"),
    ("LPI_Food_Packaged_Bubblegum", "bubblegum", "Bubblegum", "Food / Drink / Chem", "Pre-War Food", "chew bubblegum pre-war food"),
    ("LPI_Food_Packaged_Sugarbombs", "sugar_bombs", "Sugar Bombs", "Food / Drink / Chem", "Pre-War Food", "sugar bombs pre-war food cereal"),
    ("LPI_Food_Packaged", "pre_war_food", "Pre-War Food (Packaged)", "Food / Drink / Chem", "Pre-War Food", "pre-war food prewar food packaged eat"),
    ("LPI_CookingFlavor_Sugar", "sugar", "Sugar", "Food / Drink / Chem", "Cooking", "cooking sugar"),
    ("LPI_Drink_Alcohol_Beer", "beer_alcohol", "Beer / Alcoholic Beverage", "Food / Drink / Chem", "Alcohol", "beer alcohol drink beverage"),
    ("LPI_Drink_Alcohol_Whiskey", "whiskey", "Whiskey", "Food / Drink / Chem", "Alcohol", "whiskey alcohol liquor drink"),
    ("LPI_Drink_Alcohol_Wine", "wine", "Wine", "Food / Drink / Chem", "Alcohol", "wine alcohol drink"),
    ("LPI_Drink_Alcohol", "alcohol_any", "Alcohol (Any)", "Food / Drink / Chem", "Alcohol", "alcohol beer wine whiskey liquor drink"),
    ("LPI_Chems_Stimpak", "stimpak", "Stimpak", "Food / Drink / Chem", "Chems", "stimpaks chem med"),
    ("LPI_Chems_RadAway", "radaway", "RadAway", "Food / Drink / Chem", "Chems", "radaway rad meds chem"),
    ("LPI_Chems_RadMeds", "rad_meds", "RadAway / Rad-X", "Food / Drink / Chem", "Chems", "radaway rad-x radx chem"),
    ("LPI_Chems_", "chems_any", "Chems (Any)", "Food / Drink / Chem", "Chems", "chems take a chem mentats psycho buffout med-x"),
    ("LPI_Ammo_", "ammo_any", "Ammo (Ballistic / Energy)", "Collectible", "Ammo", "ammo ammunition ballistic energy"),
]

# Curated Challenge Staple item rules matched against displayName on MISC/ALCH/BOOK/WEAP/CONT/FURN
challengeItemRules: list[tuple[tuple[str, ...], str, str, str, str, str]] = [
    (("MISC",), "soap", "Soap", "Challenge Item", "Challenge Staple", "collect soap bars bathtub"),
    (("MISC",), "burnt_book", "Burnt Book", "Challenge Item", "Challenge Staple", "burnt books summersville reset"),
    (("MISC",), "teddy_bear", "Teddy Bear", "Challenge Item", "Challenge Staple", "teddy bears plushie"),
    (("MISC",), "garden_gnome", "Garden Gnome", "Challenge Item", "Challenge Staple", "garden gnomes blue red broken"),
    (("MISC",), "teapot", "Teapot", "Challenge Item", "Challenge Staple", "teapots house teapot"),
    (("MISC",), "board_game", "Board Game", "Challenge Item", "Challenge Staple", "board games blast radius rad poker autopsy catch commie"),
    (("MISC",), "pre_war_money", "Pre-War Money", "Challenge Item", "Challenge Staple", "pre-war money prewar cash cloth"),
    (("MISC",), "toilet_paper", "Toilet Paper", "Challenge Item", "Challenge Staple", "toilet paper roll"),
    (("MISC",), "beer_bottle", "Beer Bottle", "Challenge Item", "Challenge Staple", "beer bottles glass"),
    (("MISC",), "burnt_magazine", "Burnt Magazine", "Challenge Item", "Challenge Staple", "burnt trade lifestyle fashion magazine"),
    (("MISC",), "nuka_cola_bottle", "Nuka-Cola Bottle (Empty)", "Challenge Item", "Challenge Staple", "empty nuka cola bottle glass"),
    (("MISC",), "lighter_cigarette_cigar", "Lighter / Cigarette / Cigar", "Challenge Item", "Challenge Staple", "lighter cigarette cigarettes cigar cigars pack carton"),
    (("MISC",), "toy_car_truck", "Toy Car / Toy Truck", "Challenge Item", "Challenge Staple", "toy car toy truck alien"),
    (("MISC",), "skull_bone", "Skull / Human Bone", "Challenge Item", "Challenge Staple", "skull skulls bone human"),
    (("ALCH",), "canned_dog_food", "Canned Dog Food", "Food / Drink / Chem", "Pre-War Food", "dog food pre-war food eat"),
    (("ALCH",), "sugar_bombs", "Sugar Bombs", "Food / Drink / Chem", "Pre-War Food", "sugar bombs pre-war food"),
    (("ALCH", "MISC"), "honey", "Honey / Honeycomb", "Food / Drink / Chem", "Food", "honey honeycomb jar"),
    (("CONT",), "caps_stash", "Caps Stash", "Collectible", "Collectible", "caps stashes bottlecaps"),
    (("CONT",), "fusion_core_processor", "Fusion Core Processor", "Collectible", "Power Armor", "fusion core generator"),
    (("FURN",), "power_armor_station", "Power Armor Station", "Collectible", "Power Armor", "power armor workbench"),
    (("WEAP",), "pipe_gun", "Pipe Gun / Pipe Weapon", "Challenge Item", "Weapon", "pipe gun pistol revolver bolt-action scrap"),
]

# Fixed NPC_ hostile factions & critters not covered by the leveled NPC table
fixedNPCGroupRules: list[tuple[str, str, str, str]] = [
    ("blood eagle", "blood_eagle", "Blood Eagle", "blood eagles human raider"),
    ("cultist", "mothman_cultist", "Mothman Cultist", "cultist cultists human"),
    ("rust raider", "rust_raider", "Rust Raider", "rust raiders burning springs human"),
    ("communist", "communist", "Communist", "communists human soldier"),
    ("chicken", "chicken", "Chicken", "chickens critter bird"),
    ("brahmin", "brahmin", "Brahmin", "brahmin cow milk critter"),
    ("radstag", "radstag", "Radstag", "radstags doe yearling deer"),
    ("rabbit", "rabbit", "Rabbit", "rabbits critter"),
    ("beaver", "beaver", "Beaver", "beavers critter"),
    ("fox", "fox", "Fox", "foxes critter"),
    ("frog", "frog", "Frog", "frogs critter"),
    ("wendigo", "wendigo", "Wendigo", "wendigos cryptid"),
    ("mothman", "mothman", "Mothman", "mothman cryptid"),
    ("ogua", "ogua", "Ogua", "ogua cryptid turtle"),
    ("blue devil", "blue_devil", "Blue Devil", "blue devil cryptid"),
    ("flatwoods monster", "flatwoods_monster", "Flatwoods Monster", "flatwoods monster cryptid alien"),
    ("sheepsquatch", "sheepsquatch", "Sheepsquatch", "sheepsquatch cryptid"),
    ("protectron", "robot", "Robot", "robots protectron assaultron sentry gutsy"),
    ("assaultron", "robot", "Robot", "robots protectron assaultron sentry gutsy"),
    ("sentry bot", "robot", "Robot", "robots protectron assaultron sentry gutsy"),
    ("gutsy", "robot", "Robot", "robots protectron assaultron sentry gutsy"),
    ("turret", "turret", "Turret", "turrets machinegun laser"),
]

# Friendly alias enrichment for the 42 leveled NPC classes so challenges match cleanly
npcAliasExtras: dict[str, str] = {
    "Ghoul": "feral ghoul ghouls glowing one",
    "Scorched": "scorched human",
    "Super Mutant": "super mutants mutant",
    "Vicious Dog": "canine dog mongrel hound",
    "Wolf": "canine wolves",
    "Mole Rat": "mole rats rodent",
    "Rad Rat": "radrat rodent",
    "Liberator": "robot robots liberators",
    "Robot": "robots protectron assaultron gutsy sentry bot",
    "Cave Cricket": "insect bug crickets",
    "Insect": "insects bug bugs",
    "Rad Scorpion": "radscorpion insect arachnid",
    "Bloatfly": "insect bug bloatflies",
    "Stingwing": "insect bug stingwings",
    "Radroach": "insect bug radroaches",
    "Bloodbug": "insect bug bloodbugs",
    "Tick": "insect bug ticks",
    "Rad Ant": "insect bug ant ants",
    "Firefly": "insect bug fireflies",
    "Honey Beast": "insect bug honeybeast",
    "Mirelurk": "mirelurks crab king hunter hatchling",
    "Mole Miner": "mole miners",
    "Yao Guai": "bear yao guai",
    "Deathclaw": "deathclaws",
    "Snallygaster": "cryptid snallygasters",
    "Grafton Monster": "cryptid grafton",
    "Mega Sloth": "megasloth sloth",
    "Lost": "the lost skyline valley",
    "Thrasher": "thrashers skyline valley",
    "Opposum": "opossum possum critter",
    "Squirrel": "squirrels critter",
}

# Friendly names for LPI_Flora* leveled plant editorIDs
lvliFloraNameMap: dict[str, str] = {
    "Blackberry": "Blackberry",
    "Rhododendron": "Rhododendron Flower",
    "SootFlower": "Soot Flower",
    "WildCarrotFlower": "Wild Carrot Flower",
    "Aster": "Aster",
    "Fern": "Mutated Fern Flower",
    "WildMutFruit": "Wild Mutfruit",
    "SiltBean": "Silt Bean",
    "Firecracker": "Firecracker Berry",
    "FungusGlowing": "Glowing Fungus",
    "BloodLeaf": "Bloodleaf",
    "Cranberry": "Cranberry",
    "FungusBrain": "Brain Fungus",
    "Sap": "Digested Goo / Tree Sap",
    "WildGourd": "Wild Gourd Blossom",
    "Firecap": "Firecap",
    "Starlight": "Starlight Creeper",
    "Snaptail": "Snaptail Reed",
    "Kaleidopore": "Kaleidopore Flower",
    "FeverBlossom": "Fever Blossom",
    "AshRose": "Ash Rose",
    "Blight": "Blight",
    "LureWeed": "Lure Weed",
    "PitcherPlant": "Pitcher Plant",
    "Strangler": "Strangler Bloom / Pod",
    "SwampPlant": "Swamp Plant",
    "Thistle": "Thistle",
    "Tarberry": "Tarberry",
    "Razorgrain": "Wild Razorgrain",
    "Tato": "Wild Tato",
    "Corn": "Wild Corn",
    "Ginseng": "Ginseng Root",
    "BleachDogwood": "Bleach Dogwood",
}


def slugifyName(text: str) -> str:
    clean = re.sub(r"[^a-z0-9]+", "_", str(text or "").strip().lower()).strip("_")
    return clean or "unknown"


def isCutOrDisabledEditorID(editorID: str) -> bool:
    low = str(editorID or "").lower()
    return (
        low.startswith("zzz")
        or low.startswith("cut_")
        or low.startswith("test")
        or low.startswith("old_")
        or "babylon" in low
    )


def fetchLatestMappalachiaReleaseMeta() -> dict:
    """Fetches tag_name and Mappalachia.zip URL from GitHub Releases API."""
    req = urllib.request.Request(mappalachiaReleasesAPI, headers={"User-Agent": userAgentHeader})
    with urllib.request.urlopen(req, timeout=20) as resp:
        relData = json.loads(resp.read().decode("utf-8", errors="replace"))
    zipAsset = next(
        (a for a in relData.get("assets", []) if str(a.get("name") or "").lower() == "mappalachia.zip"),
        None,
    )
    if not zipAsset:
        raise RuntimeError("Mappalachia.zip asset not found in latest GitHub release")
    return {
        "releaseTag": str(relData.get("tag_name") or "unknown"),
        "releaseName": str(relData.get("name") or ""),
        "publishedAt": str(relData.get("published_at") or ""),
        "zipURL": str(zipAsset["browser_download_url"]),
    }


def streamMappalachiaDBFromRelease(zipURL: str, destPath: Path) -> Path:
    """
    Uses HTTP Range requests to read Mappalachia.zip's central directory and stream
    ONLY `data/Mappalachia.db` (~168 MB) straight into destPath, skipping 500+ MB of images.
    """
    headReq = urllib.request.Request(zipURL, method="HEAD", headers={"User-Agent": userAgentHeader})
    with urllib.request.urlopen(headReq, timeout=20) as resp:
        finalURL = resp.geturl()
        totalLen = int(resp.headers.get("Content-Length", "0"))

    tailSize = min(totalLen, 512 * 1024)
    tailReq = urllib.request.Request(
        finalURL,
        headers={"User-Agent": userAgentHeader, "Range": f"bytes={totalLen - tailSize}-{totalLen - 1}"},
    )
    with urllib.request.urlopen(tailReq, timeout=25) as resp:
        tailBytes = resp.read()

    eocdIdx = tailBytes.rfind(b"PK\x05\x06")
    if eocdIdx == -1:
        raise RuntimeError("Could not locate ZIP End-of-Central-Directory record")
    _, _, _, _, _, cdSize, cdOffset, _ = struct.unpack_from("<4sHHHHIIH", tailBytes, eocdIdx)
    cdStart = cdOffset - (totalLen - tailSize)
    if cdStart < 0:
        cdReq = urllib.request.Request(
            finalURL,
            headers={"User-Agent": userAgentHeader, "Range": f"bytes={cdOffset}-{cdOffset + cdSize - 1}"},
        )
        with urllib.request.urlopen(cdReq, timeout=25) as resp:
            cdBytes = resp.read()
    else:
        cdBytes = tailBytes[cdStart : cdStart + cdSize]

    targetEntry = None
    pos = 0
    while pos < len(cdBytes):
        if cdBytes[pos : pos + 4] != b"PK\x01\x02":
            break
        vals = struct.unpack_from("<4sHHHHHHIIIHHHHHII", cdBytes, pos)
        compMethod, compSize, uncompSize, nameLen, extraLen, commLen, localOffset = (
            vals[4], vals[8], vals[9], vals[10], vals[11], vals[12], vals[16]
        )
        entryName = cdBytes[pos + 46 : pos + 46 + nameLen].decode("utf-8", errors="replace")
        pos += 46 + nameLen + extraLen + commLen
        if entryName.lower().endswith("mappalachia.db"):
            targetEntry = (entryName, compMethod, compSize, uncompSize, localOffset)
            break

    if not targetEntry:
        raise RuntimeError("data/Mappalachia.db entry not found in Mappalachia.zip")

    entryName, compMethod, compSize, uncompSize, localOffset = targetEntry
    print(
        f"[map-spawns] Streaming {entryName} ({compSize / 1024 / 1024:.1f} MB compressed -> "
        f"{uncompSize / 1024 / 1024:.1f} MB uncompressed)..."
    )

    lhReq = urllib.request.Request(
        finalURL,
        headers={"User-Agent": userAgentHeader, "Range": f"bytes={localOffset}-{localOffset + 29}"},
    )
    with urllib.request.urlopen(lhReq, timeout=20) as resp:
        lhBytes = resp.read()
    _, _, _, _, _, _, _, _, _, lhNameLen, lhExtraLen = struct.unpack_from("<4sHHHHHIIIHH", lhBytes, 0)
    dataStart = localOffset + 30 + lhNameLen + lhExtraLen
    dataEnd = dataStart + compSize - 1

    streamReq = urllib.request.Request(
        finalURL,
        headers={"User-Agent": userAgentHeader, "Range": f"bytes={dataStart}-{dataEnd}"},
    )
    decomp = zlib.decompressobj(-zlib.MAX_WBITS) if compMethod == 8 else None
    with urllib.request.urlopen(streamReq, timeout=240) as resp, open(destPath, "wb") as outFH:
        while True:
            chunk = resp.read(262144)
            if not chunk:
                break
            outChunk = decomp.decompress(chunk) if decomp else chunk
            if outChunk:
                outFH.write(outChunk)
        if decomp:
            flushed = decomp.flush()
            if flushed:
                outFH.write(flushed)

    return destPath


def classifyEntityRecord(
    signature: str,
    displayName: str,
    editorID: str,
) -> tuple[str, str, str, str, str] | None:
    """
    Returns (slug, cleanDisplayName, category, subCategory, searchAliases) for curated
    entities, or None to exclude scenery/clutter/cut records.
    """
    if isCutOrDisabledEditorID(editorID):
        return None

    sig = str(signature or "").upper()
    disp = str(displayName or "").strip()
    ed = str(editorID or "").strip()
    dispLow = disp.lower()
    edLow = ed.lower()

    # 1. Leveled items (LVLI): collectibles, Nuka-Cola, Pre-War Food, Chems, Flora, Ore Veins
    if sig == "LVLI":
        for prefix, slug, label, cat, subCat, aliases in lvliExactRules:
            if ed.startswith(prefix):
                return slug, label, cat, subCat, aliases

        if ed.startswith("LPI_Vein"):
            oreRaw = re.sub(r"\d+$", "", ed[len("LPI_Vein") :])
            oreClean = re.sub(r"([a-z])([A-Z])", r"\1 \2", oreRaw).strip()
            if oreClean:
                return (
                    f"ore_vein_{slugifyName(oreClean)}",
                    f"{oreClean} Ore Vein",
                    "Ore / Resource",
                    "Ore Vein",
                    f"{oreClean.lower()} ore vein mine deposit",
                )

        if ed.startswith("LPI_Flora"):
            for keyToken, friendlyPlant in lvliFloraNameMap.items():
                if keyToken.lower() in edLow:
                    return (
                        f"flora_{slugifyName(friendlyPlant)}",
                        friendlyPlant,
                        "Flora / Flux",
                        "Flora",
                        f"{friendlyPlant.lower()} plant flora pick collect",
                    )
        return None

    # 2. Harvestable Flora & Resource Deposits (FLOR) - skip 45k generic wood logs & stumps
    if sig == "FLOR" and disp:
        if dispLow in ("log", "logs", "wood pile", "fallen log") or "_ln" in dispLow or "stump" in dispLow:
            return None
        if any(tok in dispLow for tok in ("deposit", "vein", "oil seep", "junk pile", "gravel pit")) or dispLow == "acid":
            return (
                f"resource_{slugifyName(disp)}",
                disp,
                "Ore / Resource",
                "Resource Deposit",
                f"{dispLow} camp extractor resource deposit",
            )
        return (
            f"flora_{slugifyName(disp)}",
            disp,
            "Flora / Flux",
            "Flora",
            f"{dispLow} plant flora pick harvest",
        )

    # 3. Fixed NPC_ hostiles & critters (exclude corpses and generic quest settlers)
    if sig == "NPC_" and disp:
        if "corpse" in dispLow or "body" in dispLow or "dead" in dispLow:
            return None
        for needle, slug, label, aliases in fixedNPCGroupRules:
            if needle in dispLow:
                return f"enemy_{slug}", label, "Enemy / Creature", "Fixed Spawn", aliases
        return None

    # 4. Curated Challenge Staples (MISC, ALCH, BOOK, CONT, FURN, WEAP)
    if sig in ("MISC", "ALCH", "BOOK", "CONT", "FURN", "WEAP") and disp:
        for allowedSigs, slug, label, cat, subCat, aliases in challengeItemRules:
            if sig not in allowedSigs:
                continue
            if slug == "soap" and dispLow == "soap":
                return slug, label, cat, subCat, aliases
            if slug == "burnt_book" and dispLow == "burnt book":
                return slug, label, cat, subCat, aliases
            if slug == "teddy_bear" and "teddy bear" in dispLow:
                return slug, label, cat, subCat, aliases
            if slug == "garden_gnome" and "garden gnome" in dispLow:
                return slug, label, cat, subCat, aliases
            if slug == "teapot" and "teapot" in dispLow:
                return slug, label, cat, subCat, aliases
            if slug == "board_game" and "board game" in dispLow:
                return slug, label, cat, subCat, aliases
            if slug == "pre_war_money" and dispLow == "pre-war money":
                return slug, label, cat, subCat, aliases
            if slug == "toilet_paper" and dispLow == "toilet paper":
                return slug, label, cat, subCat, aliases
            if slug == "beer_bottle" and dispLow == "beer bottle":
                return slug, label, cat, subCat, aliases
            if slug == "burnt_magazine" and dispLow.startswith("burnt ") and "magazine" in dispLow:
                return slug, label, cat, subCat, aliases
            if slug == "nuka_cola_bottle" and dispLow == "nuka-cola bottle":
                return slug, label, cat, subCat, aliases
            if slug == "lighter_cigarette_cigar" and any(tok in dispLow for tok in ("lighter", "cigarette", "cigar")):
                return slug, label, cat, subCat, aliases
            if slug == "toy_car_truck" and ("toy car" in dispLow or "toy truck" in dispLow):
                return slug, label, cat, subCat, aliases
            if slug == "skull_bone" and "skull" in dispLow:
                return slug, label, cat, subCat, aliases
            if slug == "canned_dog_food" and dispLow == "canned dog food":
                return slug, label, cat, subCat, aliases
            if slug == "sugar_bombs" and dispLow == "sugar bombs":
                return slug, label, cat, subCat, aliases
            if slug == "honey" and dispLow in ("honey", "honeycomb", "honey jar"):
                return slug, label, cat, subCat, aliases
            if slug == "caps_stash" and dispLow == "caps stash":
                return slug, label, cat, subCat, aliases
            if slug == "fusion_core_processor" and dispLow == "fusion core processor":
                return slug, label, cat, subCat, aliases
            if slug == "power_armor_station" and dispLow == "power armor station":
                return slug, label, cat, subCat, aliases
            if slug == "pipe_gun" and dispLow.startswith("pipe "):
                return slug, label, cat, subCat, aliases

    return None


def findNearestPOI(worldX: float, worldY: float, poiList: list[tuple[str, float, float]]) -> str:
    """Returns the label of the closest named Appalachia MapMarker to (worldX, worldY)."""
    bestLabel = "Appalachia"
    bestDistSq = float("inf")
    for label, px, py in poiList:
        dx = worldX - px
        dy = worldY - py
        dSq = dx * dx + dy * dy
        if dSq < bestDistSq:
            bestDistSq = dSq
            bestLabel = label
    return bestLabel


def buildCuratedSpawnsDB(
    rawDBPath: Path,
    outputDBPath: Path,
    *,
    releaseTag: str = "local",
) -> dict:
    """
    Reads raw Mappalachia.db in a single fast pass, spatially clusters curated spawns,
    and writes atomically to outputDBPath.
    """
    srcConn = sqlite3.connect(f"file:{rawDBPath.as_posix()}?mode=ro", uri=True)
    srcCur = srcConn.cursor()

    metaRow = srcCur.execute("SELECT value FROM Meta WHERE key = 'GameVersion' LIMIT 1").fetchone()
    gameVersion = str(metaRow[0]) if metaRow else "unknown"

    # 1. Load Space display names & exterior doors leading into interior cells
    spaceNames: dict[int, str] = {}
    for sID, sName in srcCur.execute("SELECT spaceFormID, spaceDisplayName FROM Space"):
        spaceNames[int(sID)] = str(sName or f"Space {sID}")

    interiorDoors: dict[int, list[tuple[float, float]]] = defaultdict(list)
    for dx, dy, targetSpaceID in srcCur.execute(
        "SELECT x, y, teleportsToFormID FROM Position "
        "WHERE spaceFormID = ? AND teleportsToFormID IS NOT NULL",
        (appalachiaSpaceID,),
    ):
        interiorDoors[int(targetSpaceID)].append((float(dx), float(dy)))

    interiorDoorCentroid: dict[int, tuple[float, float]] = {}
    for sID, coords in interiorDoors.items():
        if sID == appalachiaSpaceID:
            continue
        avgX = sum(c[0] for c in coords) / len(coords)
        avgY = sum(c[1] for c in coords) / len(coords)
        interiorDoorCentroid[sID] = (avgX, avgY)

    validSpaceIDs = {appalachiaSpaceID} | set(interiorDoorCentroid.keys())

    # 2. Load all Appalachia named MapMarkers (POIs)
    poiRecords: list[tuple[str, str, float, float, float, float, int]] = []
    poiFastLookup: list[tuple[str, float, float]] = []
    for mx, my, label, icon in srcCur.execute(
        "SELECT x, y, label, icon FROM MapMarker WHERE spaceFormID = ? AND label != ''",
        (appalachiaSpaceID,),
    ):
        lbl = str(label).strip()
        wx, wy = float(mx), float(my)
        pxX, pxY = worldToMapPixel(wx, wy)
        isMinerva = 1 if lbl.lower() in minervaCampLabels else 0
        poiRecords.append((lbl, str(icon or ""), wx, wy, pxX, pxY, isMinerva))
        poiFastLookup.append((lbl, wx, wy))

    # 3. Pre-classify Entity rows + Scrap + Flux in memory (very small tables, < 0.2s)
    entityMetaBySlug: dict[str, dict] = {}
    formIDToSlugs: dict[int, list[tuple[str, int]]] = defaultdict(list)

    def ensureEntity(slug: str, displayName: str, category: str, subCategory: str, aliases: str) -> None:
        if slug not in entityMetaBySlug:
            entityMetaBySlug[slug] = {
                "slug": slug,
                "display_name": displayName,
                "category": category,
                "sub_category": subCategory,
                "search_aliases": aliases,
            }

    for formID, disp, edID, sig in srcCur.execute(
        "SELECT entityFormID, displayName, editorID, signature FROM Entity"
    ):
        classified = classifyEntityRecord(sig, disp, edID)
        if classified:
            slug, cleanName, cat, subCat, aliases = classified
            ensureEntity(slug, cleanName, cat, subCat, aliases)
            formIDToSlugs[int(formID)].append((slug, 1))

    # Flux table maps flora referenceFormID -> Flux color
    for refFormID, colorName in srcCur.execute("SELECT referenceFormID, color FROM Flux"):
        colorClean = str(colorName or "").strip()
        if not colorClean:
            continue
        slug = f"flux_{slugifyName(colorClean)}"
        ensureEntity(
            slug,
            f"Raw {colorClean} Flux (Nuked Flora)",
            "Flora / Flux",
            "Nuked Flux",
            f"{colorClean.lower()} flux nuked flora stable",
        )
        formIDToSlugs[int(refFormID)].append((slug, 1))

    # Scrap table maps junkFormID -> (component, componentQuantity)
    for junkFormID, compName, compQty in srcCur.execute(
        "SELECT junkFormID, component, componentQuantity FROM Scrap"
    ):
        compClean = str(compName or "").strip()
        qtyVal = max(1, int(compQty or 1))
        if not compClean:
            continue
        slug = f"scrap_{slugifyName(compClean)}"
        ensureEntity(
            slug,
            f"Scrap: {compClean}",
            "Scrap Component",
            "Scrap",
            f"scrap junk produce {compClean.lower()} {compClean.lower()}s",
        )
        formIDToSlugs[int(junkFormID)].append((slug, qtyVal))

    # 4. Build spatial cluster accumulators
    # Key: (slug, isInterior, spaceID, gx, gy) -> [sumX, sumY, countPts, spawnTotal, guarTotal, maxChance]
    clusterBuckets: dict[tuple[str, int, int, int, int], list[float]] = {}

    def addSpawnPoint(
        slug: str,
        spaceID: int,
        worldX: float,
        worldY: float,
        qtyWeight: int = 1,
        spawnChance: float = 1.0,
    ) -> None:
        if spaceID == appalachiaSpaceID:
            isInt = 0
            cx, cy = worldX, worldY
            gx = int(math.floor(cx / exteriorClusterGridUnits))
            gy = int(math.floor(cy / exteriorClusterGridUnits))
        else:
            doorCoord = interiorDoorCentroid.get(spaceID)
            if doorCoord is None:
                return
            isInt = 1
            cx, cy = doorCoord
            gx, gy = 0, 0

        bKey = (slug, isInt, spaceID, gx, gy)
        bucket = clusterBuckets.get(bKey)
        guarAdd = qtyWeight if spawnChance >= 0.99 else 0
        if bucket is None:
            clusterBuckets[bKey] = [cx, cy, 1.0, float(qtyWeight), float(guarAdd), float(spawnChance)]
        else:
            bucket[0] += cx
            bucket[1] += cy
            bucket[2] += 1.0
            bucket[3] += float(qtyWeight)
            bucket[4] += float(guarAdd)
            if spawnChance > bucket[5]:
                bucket[5] = float(spawnChance)

    # 4A. Ingest all 42 leveled NPC enemy/creature spawns (exterior + door-linked interiors)
    print("[map-spawns] Processing NPC enemy & creature spawns...")
    for npcName, spawnWeight, spaceID, px, py in srcCur.execute(
        """
        SELECT n.npcName, n.spawnWeight, n.spaceFormID, p.x, p.y
        FROM NPC n
        JOIN Position p
          ON n.spaceFormID = p.spaceFormID AND n.instanceFormID = p.instanceFormID
        WHERE p.initiallyDisabled = 0
        """
    ):
        sID = int(spaceID)
        if sID not in validSpaceIDs:
            continue
        cleanNPC = str(npcName or "").strip()
        if not cleanNPC:
            continue
        slug = f"enemy_{slugifyName(cleanNPC)}"
        ensureEntity(
            slug,
            cleanNPC,
            "Enemy / Creature",
            "Leveled Spawn",
            f"{cleanNPC.lower()} {npcAliasExtras.get(cleanNPC, '')}".strip(),
        )
        addSpawnPoint(slug, sID, float(px), float(py), qtyWeight=1, spawnChance=float(spawnWeight or 0.0))

    # 4B. Single-pass scan over Position for all curated Entity / Flux / Scrap formIDs
    print(f"[map-spawns] Scanning Position table for {len(formIDToSlugs):,} curated entity IDs...")
    scannedRows = 0
    matchedRows = 0
    for spaceID, refFormID, px, py in srcCur.execute(
        "SELECT spaceFormID, referenceFormID, x, y FROM Position WHERE initiallyDisabled = 0"
    ):
        scannedRows += 1
        targets = formIDToSlugs.get(int(refFormID))
        if not targets:
            continue
        sID = int(spaceID)
        if sID not in validSpaceIDs:
            continue
        matchedRows += 1
        wx, wy = float(px), float(py)
        for slug, qtyWeight in targets:
            addSpawnPoint(slug, sID, wx, wy, qtyWeight=qtyWeight, spawnChance=1.0)

    srcConn.close()
    print(f"[map-spawns] Scanned {scannedRows:,} active Position rows ({matchedRows:,} curated matches).")

    # 5. Organize clusters per entity, cap to top clusters, and write atomically to SQLite
    clustersBySlug: dict[str, list[dict]] = defaultdict(list)
    for (slug, isInt, sID, _gx, _gy), vals in clusterBuckets.items():
        cntPts = max(1.0, vals[2])
        avgX = vals[0] / cntPts
        avgY = vals[1] / cntPts
        pxX, pxY = worldToMapPixel(avgX, avgY)
        sName = spaceNames.get(sID, "Appalachia") if isInt else "Appalachia"
        nearestPOI = sName if isInt else findNearestPOI(avgX, avgY, poiFastLookup)
        clustersBySlug[slug].append(
            {
                "pixel_x": pxX,
                "pixel_y": pxY,
                "world_x": round(avgX, 1),
                "world_y": round(avgY, 1),
                "spawn_count": int(round(vals[3])),
                "guaranteed_count": int(round(vals[4])),
                "max_chance": round(min(1.0, max(0.0, vals[5])), 3),
                "is_interior": isInt,
                "space_name": sName,
                "nearest_poi": nearestPOI,
            }
        )

    outputDBPath.parent.mkdir(parents=True, exist_ok=True)
    tmpDBPath = outputDBPath.with_suffix(".db.tmp")
    if tmpDBPath.exists():
        tmpDBPath.unlink()

    outConn = sqlite3.connect(tmpDBPath)
    initMapSpawnsSchema(outConn)
    outCur = outConn.cursor()

    outCur.executemany(
        "INSERT INTO locations (label, icon, world_x, world_y, pixel_x, pixel_y, is_minerva_camp) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        poiRecords,
    )

    insertedEntities = 0
    insertedClusters = 0
    for slug, meta in sorted(entityMetaBySlug.items()):
        cList = clustersBySlug.get(slug)
        if not cList:
            continue
        # Rank clusters by highest yield / guaranteed count and cap for snappy browser rendering
        cList.sort(key=lambda c: (-c["spawn_count"], -c["guaranteed_count"], -c["max_chance"]))
        totalSpawns = sum(c["spawn_count"] for c in cList)
        guaranteedSpawns = sum(c["guaranteed_count"] for c in cList)
        keptClusters = cList[:maxClustersPerEntity]

        outCur.execute(
            "INSERT INTO entities (slug, display_name, category, sub_category, total_spawns, guaranteed_spawns, cluster_count, search_aliases) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                meta["slug"],
                meta["display_name"],
                meta["category"],
                meta["sub_category"],
                totalSpawns,
                guaranteedSpawns,
                len(keptClusters),
                meta["search_aliases"],
            ),
        )
        entityRowID = int(outCur.lastrowid)
        insertedEntities += 1

        outCur.executemany(
            "INSERT INTO spawn_clusters "
            "(entity_id, pixel_x, pixel_y, world_x, world_y, spawn_count, guaranteed_count, max_chance, is_interior, space_name, nearest_poi) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    entityRowID,
                    c["pixel_x"],
                    c["pixel_y"],
                    c["world_x"],
                    c["world_y"],
                    c["spawn_count"],
                    c["guaranteed_count"],
                    c["max_chance"],
                    c["is_interior"],
                    c["space_name"],
                    c["nearest_poi"],
                )
                for c in keptClusters
            ],
        )
        insertedClusters += len(keptClusters)

    syncedAtUTC = datetime.now(timezone.utc).isoformat()
    metaEntries = [
        ("release_tag", releaseTag),
        ("game_version", gameVersion),
        ("synced_at_utc", syncedAtUTC),
        ("entity_count", str(insertedEntities)),
        ("cluster_count", str(insertedClusters)),
        ("location_count", str(len(poiRecords))),
        ("calibration_json", json.dumps(burningSpringsCalibration)),
    ]
    outCur.executemany("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", metaEntries)
    outConn.commit()
    outCur.execute("ANALYZE")
    outConn.commit()
    outConn.close()

    tmpDBPath.replace(outputDBPath)
    sizeMB = outputDBPath.stat().st_size / (1024 * 1024)
    summary = {
        "releaseTag": releaseTag,
        "gameVersion": gameVersion,
        "entities": insertedEntities,
        "clusters": insertedClusters,
        "locations": len(poiRecords),
        "sizeMB": round(sizeMB, 2),
        "outputPath": str(outputDBPath),
    }
    print(
        f"[map-spawns] Built {outputDBPath.name} ({sizeMB:.2f} MB): "
        f"{insertedEntities} entities, {insertedClusters:,} clusters, {len(poiRecords)} locations "
        f"(Game {gameVersion}, Release {releaseTag})."
    )
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Build curated data/appalachia_spawns.db from Mappalachia release SQLite data"
    )
    parser.add_argument(
        "--local-db",
        type=str,
        default="",
        help="Optional local path to an already-extracted Mappalachia.db for offline rebuilds",
    )
    parser.add_argument(
        "--release-tag",
        type=str,
        default="",
        help="Optional release tag override when using --local-db (e.g. 2.1.1.0)",
    )
    parser.add_argument(
        "--output",
        type=str,
        default=str(defaultMapSpawnsDBPath),
        help="Destination SQLite path (default: data/appalachia_spawns.db)",
    )
    args = parser.parse_args()

    outPath = Path(args.output)
    try:
        if args.local_db:
            rawPath = Path(args.local_db)
            if not rawPath.exists():
                raise FileNotFoundError(f"Local raw DB not found: {rawPath}")
            tagLabel = args.release_tag.strip() or "local"
            buildCuratedSpawnsDB(rawPath, outPath, releaseTag=tagLabel)
            return 0

        relInfo = fetchLatestMappalachiaReleaseMeta()
        with tempfile.TemporaryDirectory(prefix="t76_mappalachia_") as tmpDir:
            rawTmpPath = Path(tmpDir) / "Mappalachia.db"
            streamMappalachiaDBFromRelease(relInfo["zipURL"], rawTmpPath)
            buildCuratedSpawnsDB(rawTmpPath, outPath, releaseTag=relInfo["releaseTag"])
        return 0
    except Exception as err:
        print(f"[map-spawns] Sync failed: {err}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
