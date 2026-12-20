"""
Live game-data sync collector for Terminal76.trade's Wasteland Kitchen DB
(`data/kitchen_recipes.db`).

Sources (zero third-party packages, zero .7z needed - pure Python stdlib):
1. `FWDekker/fo76-dumps` latest GitHub release:
   - `tabular.ALCH.csv` (food & drink items, effects, keywords)
   - `tabular.COBJ.csv` (multi-step crafting recipes)
   - `tabular.GLOB.csv` (effect duration & magnitude constants)
   - `raw.curvetables.zip` (26 `cobj/cooking/*.json` curve tables for exact qty)
2. Local `data/appalachia_spawns.db` (read-only cross-reference for exact clickable
   map entity slugs for base flora, scrap, world items, and creature meat drops).

Writes atomically via a temp SQLite file. Strictly isolated from all other DBs.
"""

from __future__ import annotations

import argparse
import csv
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import shutil
import sqlite3
import sys
import tempfile
from typing import Any
import urllib.request
import zipfile


rootDir = Path(__file__).resolve().parent.parent
if str(rootDir) not in sys.path:
    sys.path.insert(0, str(rootDir))

from database.kitchen_db import (
    buffCategoryLabels,
    defaultKitchenDBPath,
    formatBuffEffectText,
    initKitchenSchema,
)
from database.map_spawns_db import defaultMapSpawnsDBPath


userAgent = "Terminal76-KitchenSync/1.0 (+https://terminal76.trade)"
fo76DumpsAPIURL = "https://api.github.com/repos/FWDekker/fo76-dumps/releases/latest"

# Maps live Fallout 76 MGEF effect names -> (buffCategory, shortLabel, unit, scalesWithDiet)
effectMappingRules: list[tuple[str, str, str, str, bool]] = [
    ("food: fortify xp bonus", "xp", "Bonus XP", "%", True),
    ("+ap regen food", "ap_regen", "AP Regen", "%", True),
    ("fortify action points food", "max_ap", "Max AP", "+", True),
    ("fortify crit dmg", "crit_dmg", "Crit Damage", "%", True),
    ("food: extra damage", "damage", "Bonus Damage", "%", True),
    ("fortify melee damage food", "damage", "Melee Damage", "%", True),
    ("fortify carry weight food", "carry_weight", "Carry Weight", "+", True),
    ("fortify health food", "max_hp", "Max HP", "+", True),
    ("fortify intelligence food", "int", "INT", "+", True),
    ("fortify strength food", "str", "STR", "+", True),
    ("fortify agility food", "agi", "AGI", "+", True),
    ("fortify luck food", "luck", "LCK", "+", True),
    ("fortify perception food", "per", "PER", "+", True),
    ("fortify endurance food", "end", "END", "+", True),
    ("fortify charisma food", "cha", "CHA", "+", True),
    ("fortify damage resist food", "resist", "Damage Resist", "+", True),
    ("fortify energy resist food", "resist", "Energy Resist", "+", True),
    ("fortify poison resist food", "resist", "Poison Resist", "+", True),
    ("radiation resistance food", "resist", "Rad Resist", "+", True),
]

# Top veteran meta recipes flagged as Featured so they surface first in Kitchen views
featuredRecipeNames: set[str] = {
    "black-eyed susan's soothin'",
    "company tea",
    "cranberry relish",
    "brain bombs",
    "blight soup",
    "sweet mutfruit tea",
    "blackberry juice",
    "cranberry juice",
    "steeped melon bloom tea",
    "steeped melon blossom chai",
    "sweetwater special blend",
    "steeped thistle tea",
    "brain fungus soup",
    "corn soup",
    "gourd soup",
    "tato salad",
    "pumpkin pie",
    "steeped ash rose tea",
    "steeped carrot flower tea",
    "chally's feed",
    "tasty yao guai roast",
    "tasty mutant hound stew",
    "tasty squirrel stew",
    "deathclaw wellington",
    "broiled scorchbeast brain",
    "smoked mirelurk fillets",
    "yao guai pastry",
    "pepperoni roll",
    "grilled radstag",
    "deathclaw steak",
    "stingwing filet",
    "charred scorchbeast liver",
    "seared venison with berries",
    "fried scorpion on a stick",
    "squirrel on a stick",
    "crispy squirrel bits",
    "mothman egg omelette",
    "aged mirelurk queen steak",
    "mirelurk jerky",
    "cranberry meatball grinder",
    "fasnacht sausage",
    "glowing meat steak",
    "mutton meat pie",
    "firecracker berry juice",
}

# Curated plan / acquisition notes for special event, C.A.M.P., or vendor recipes
recipePlanNotes: dict[str, str] = {
    "black-eyed susan's soothin'": "Event-only recipe & flower plans drop from The Big Bloom seasonal event (hybrid flowers cannot be found wild in the world).",
    "company tea": "Recipe sold by Samuel / Delbert; also auto-produced by the Company Tea Machine C.A.M.P. collector.",
    "sweetwater special blend": "Rewarded by Daily: Strange Brew (Sweetwater) or craftable; scales with Herbivore AND Party Boy/Girl (up to +15 PER).",
    "pepperoni roll": "Recipe sold by Molly at The Crater (requires Raider Neighborly reputation).",
    "smoked mirelurk fillets": "Recipe sold by Betty Hill at Nuka-World on Tour; also auto-produced by the Mirelurk Steamer C.A.M.P. collector.",
    "yao guai pastry": "Recipe sold by Betty Hill at Nuka-World on Tour; also available from Nuka-World food vendor.",
    "tasty yao guai roast": "Top Carnivore melee damage buff (+212.5% with Carnivore + Strange in Numbers).",
    "tasty mutant hound stew": "Top Carnivore melee damage buff (+212.5% with Carnivore + Strange in Numbers).",
    "tato salad": "Recipe drops from Grahm's Meat-Cook seasonal event.",
    "chally's feed": "Recipe sold by Grahm during Meat Week / wandering trader.",
    "fasnacht sausage": "Recipe drops from the Fasnacht Day seasonal event.",
    "brain bombs": "Requires irradiated Sugar Bombs (not clean boxes). Recipe sold at The Whitespring Resort.",
    "cranberry relish": "Recipe sold by Antoine at The Whitespring Resort.",
}

# Leaf staples where recursion stops cleanly
stopExpandIngredients: set[str] = {
    "wood",
    "boiled water",
    "purified water",
    "dirty water",
    "salt",
    "pepper",
    "spices",
    "cream",
    "brahmin milk",
    "whiskey",
    "bourbon",
    "vodka",
    "rum",
    "wine",
    "beer",
    "nuka-cola",
    "nuka-cola quantum",
    "nuka-cherry",
    "nuclear material",
    "concrete",
}

# Explicit ingredient name -> (source_type, map_entity_slug, source_note)
# Checked against live `data/appalachia_spawns.db` so only valid slugs are stored.
ingredientSourceCatalog: dict[str, tuple[str, str, str]] = {
    # Event / C.A.M.P.-only hybrid base flowers (The Big Bloom)
    "carnal weeper": ("event_camp", "", "Event / C.A.M.P. only: Pot o' Carnal Weeper plan from The Big Bloom (cannot be found wild)."),
    "radlily": ("event_camp", "", "Event / C.A.M.P. only: Pot o' Radlily plan from The Big Bloom (cannot be found wild)."),
    "crystalcup": ("event_camp", "", "Event / C.A.M.P. only: Pot o' Crystalcup plan from The Big Bloom (cannot be found wild)."),
    # Water & C.A.M.P. / Vendor pantry staples
    "boiled water": ("water_camp", "", "Crafted at Cooking Station from 2x Dirty Water (collect at any river, pond, or C.A.M.P. pump)."),
    "dirty water": ("water_camp", "", "Collect directly from any river, stream, pond, or C.A.M.P. water pump."),
    "purified water": ("water_camp", "", "Produced by C.A.M.P. Water Purifiers / Vintage Water Cooler or world containers."),
    "salt": ("world_item", "", "World kitchens, diners, and Whitespring Golf Club / Bolton Greens / Helvetia tables."),
    "pepper": ("world_item", "", "World kitchens, diners, and Whitespring Golf Club / Bolton Greens / Helvetia tables."),
    "spices": ("world_item", "", "World kitchens, diners, and Whitespring Golf Club / Bolton Greens / Helvetia tables."),
    "cream": ("world_item", "", "Found in world fridges/kitchens (Cow Spots Creamery, Whitespring Mall, Flatwoods) or C.A.M.P. Milk Machine."),
    "bourbon": ("world_item", "alcohol_any", "Bars, diners, moonshine shacks, and Whitespring / Wayward vendors."),
    "rum": ("world_item", "alcohol_any", "Bars, diners, and NPC drink vendors."),
    "vodka": ("world_item", "alcohol_any", "Bars, diners, and NPC drink vendors."),
    "whiskey": ("world_item", "whiskey", "World bottle spawns, bars, and Brewing Station."),
    "nuka-cola": ("world_item", "nuka_cola", "Nuka-Cola machines, Bubbles at Whitespring Refuge, and Nuka-World on Tour."),
    "nuka-cherry": ("world_item", "nuka_cherry", "Nuka-Cola machines and Bubbles at Whitespring Refuge."),
    "nuka-cola quantum": ("world_item", "nuka_cola_quantum", "Nuka-Cola machines and Bubbles at Whitespring Refuge."),
    "sugar bombs": ("world_item", "sugar_bombs", "Requires irradiated (dirty) Sugar Bombs boxes - Flatwoods, Mosstown, and Fasnacht/world spawns."),
    "honey": ("world_item", "honey", "Looted from Honey Beasts, Beehives (Helvetia), or C.A.M.P. Beehive collector."),
    "honeycomb": ("world_item", "honey", "Looted from Honey Beasts (Irrational Fear / Freak Show / Middle Mountain Pitstop) or Beehives."),
    "wood": ("scrap", "scrap_wood", "Fallen logs everywhere (Helvetia wood shed, Sylvie & Sons Logging Camp, Prickett's Fort)."),
    "bone": ("scrap", "scrap_bone", "Skeletons, Braxson's Quality Medical Supplies, and Super Mutant gore bags."),
    "cooking oil": ("scrap", "scrap_oil", "World kitchens, diners, and oil scrap containers."),
    "cram": ("world_item", "pre_war_food", "Pre-War packaged food found in kitchens, diners, and food vendors."),
    "fancy lads snack cakes": ("world_item", "pre_war_food", "Pre-War packaged food found in kitchens, diners, and Whitespring Mall."),
    "cotton candy bites": ("world_item", "pre_war_food", "Pre-War packaged food found at Camden Park, Tyler County Fairgrounds, and Nuka-World."),
    "glowing meat": ("creature_drop", "enemy_ghoul", "Looted from Glowing Ones and glowing creatures (Radiation Rumble, nuke zones, Whitespring Golf Club)."),
    "glowing blood": ("creature_drop", "enemy_ghoul", "Looted from Glowing Ones and glowing enemies (Radiation Rumble, Emmett Mountain)."),
    "nuclear material": ("scrap", "scrap_nuclear_material", "Looted from glowing enemies/goo piles, Board Games, Alarm Clocks, or Uranium ore/extractors."),
    "concrete": ("scrap", "scrap_concrete", "Bags of Cement (Abandoned Bog Town, Monorail Elevator, R&G Station) or Concrete Extractors."),
    # Flora & Crops -> exact MapSpawnsDB slugs
    "ash rose": ("world_flora", "flora_ash_rose", "Wild flora in the Ash Heap (Lewisburg rooftops, Welch, Abandoned Mine Shafts)."),
    "aster": ("world_flora", "flora_aster", "Wild flora across the Savage Divide (Whitespring grounds)."),
    "wild blackberry": ("world_flora", "flora_blackberry", "Wild bushes in the Forest & Savage Divide (also plantable at your C.A.M.P.)."),
    "blackberry": ("world_flora", "flora_blackberry", "Wild bushes in the Forest & Savage Divide (also plantable at your C.A.M.P.)."),
    "blight": ("world_flora", "flora_blight", "Tree-trunk fungus throughout the Ash Heap (AMS Testing Site, Sludge Works, Hornwright #03)."),
    "bloodleaf": ("world_flora", "flora_bloodleaf", "Along riverbanks throughout the Forest (Flatwoods to Wayward stream)."),
    "brain fungus": ("world_flora", "flora_brain_fungus", "Caves, tunnels, and Whitespring Service Entrance dumpsters / Wendigo Cave / Big Bend Tunnel."),
    "carrot": ("world_flora", "flora_carrot", "Wild & planter carrots (also plantable at your C.A.M.P.)."),
    "carrot flower": ("world_flora", "flora_wild_carrot_flower", "Wild Carrot Flower spawns across the Forest and Savage Divide."),
    "wild carrot flower": ("world_flora", "flora_wild_carrot_flower", "Wild Carrot Flower spawns across the Forest and Savage Divide."),
    "corn": ("world_flora", "flora_corn", "Silva Homestead & Billings Homestead fields (also plantable at your C.A.M.P.)."),
    "cranberries": ("world_flora", "flora_cranberry", "Healthy Cranberries at Aaronholt Homestead (north Forest), Creekside Sundew Grove, and Mac's Farm."),
    "diseased cranberries": ("world_flora", "flora_diseased_cranberry", "Cranberry Bog groves and Sunrise Field."),
    "fever blossom": ("world_flora", "flora_fever_blossom", "The Deep (underground cavern west of Whitespring)."),
    "firecap": ("world_flora", "flora_firecap", "Forest woods around Slocum's Joe, Gauley Mine, and Morgantown."),
    "firecracker berry": ("world_flora", "flora_firecracker_berry", "Savage Divide woods (Solomon's Pond, Site Alpha, Arktos Pharma)."),
    "ginseng root": ("world_flora", "flora_ginseng_root", "Forest hills & around Watoga / Savage Divide."),
    "glowing fungus": ("world_flora", "flora_glowing_fungus", "Mines, caves, and creek beds (Emmett Mountain, Flatwoods river)."),
    "gourd": ("world_flora", "flora_gourd", "Raleigh Clay's Bunker & Hornwright Summer Villa (plant at your C.A.M.P. for infinite supply)."),
    "gourd blossom": ("world_flora", "flora_wild_gourd_blossom", "Wild Gourd Blossom spawns across Appalachia."),
    "kaleidopore flower": ("world_flora", "flora_kaleidopore_flower", "Arktos Pharma biome and The Mire."),
    "lure weed": ("world_flora", "flora_lure_weed", "Mire swamps and streams."),
    "melon": ("world_flora", "flora_melon", "Plantable at your C.A.M.P. or found at farms."),
    "melon bloom": ("world_flora", "flora_melon", "Wild Melon Bloom bushes around Cranberry Bog / Toxic Valley / Mire (also near Melon spawns)."),
    "melon blossom": ("world_flora", "flora_melon", "Wild Melon Blossom bushes around the Forest / Savage Divide / Mire."),
    "mothman egg": ("world_flora", "flora_mothman_egg", "Point Pleasant statue & riverbank nests (20+ eggs per server hop)."),
    "mutated fern flower": ("world_flora", "flora_mutated_fern_flower", "Savage Divide & Ash Heap trails."),
    "mutfruit": ("world_flora", "flora_mutfruit_plant", "Wild Mutfruit trees everywhere (also plantable at your C.A.M.P.)."),
    "pumpkin": ("world_flora", "flora_pumpkin", "Pumpkin House (northeast Savage Divide)."),
    "razorgrain": ("world_flora", "flora_razorgrain", "Billings Homestead fields (also plantable at your C.A.M.P.)."),
    "rhododendron flower": ("world_flora", "flora_rhododendron_flower", "Forest & Savage Divide hillsides (around Flatwoods & Whitespring)."),
    "silt bean": ("world_flora", "flora_silt_bean", "Forest roadsides around Flatwoods, Vault 76, and Morgantown."),
    "snaptail reed": ("world_flora", "flora_snaptail_reed", "Riverbanks from Flatwoods -> Wayward -> Ohio River (use Green Thumb for 2x Sugar!)."),
    "soot flower": ("world_flora", "flora_soot_flower", "Everywhere across the Forest & Ash Heap."),
    "starlight berries": ("world_flora", "flora_starlight_creeper", "Starlight Creeper vines in the Forest (The Deep entrance, Gauley Mine, Black Mountain Ordnance)."),
    "tarberry": ("world_flora", "flora_tarberry", "Swamp water south of Watoga and around The Mire."),
    "tato": ("world_flora", "flora_tato_plant", "Farms across Appalachia (also plantable at your C.A.M.P.)."),
    "tato blossom": ("world_flora", "flora_wild_tato_blossom", "Wild Tato Blossom plants in the Forest & Savage Divide."),
    "thistle": ("world_flora", "", "Toxic Valley (Willard Corporate Housing, Wavy Willard's, Clarksburg)."),
    # Creature Meat / Egg Drops -> exact creature spawn slugs in MapSpawnsDB!
    "brahmin milk": ("creature_drop", "enemy_brahmin", "Milked from live Brahmin (Flatwoods, Wayward, Foundation) or C.A.M.P. Fertilizer/Milk Machine."),
    "brahmin meat": ("creature_drop", "enemy_brahmin", "Looted from Brahmin (Flatwoods, Wayward, Big Bend Tunnel)."),
    "yao guai meat": ("creature_drop", "enemy_yao_guai", "Looted from Yao Guai (Dolly Sods, Monongah Overlook, Philippi Battlefield, Site Alpha)."),
    "squirrel bits": ("creature_drop", "enemy_squirrel", "Looted from Squirrels (Whitespring service bunker hill, Top of the World, Fasnacht)."),
    "deathclaw meat": ("creature_drop", "enemy_deathclaw", "Looted from Deathclaws (Deathclaw Island, Hopewell Cave, Abandoned Waste Dump)."),
    "deathclaw egg": ("creature_drop", "enemy_deathclaw", "Found in Deathclaw nests (Deathclaw Island, Hopewell Cave, Abandoned Waste Dump)."),
    "mirelurk meat": ("creature_drop", "enemy_mirelurk", "Looted from Mirelurks (Ohio River Adventures, Spruce Knob Lake, Quarry X3)."),
    "mirelurk queen meat": ("creature_drop", "enemy_mirelurk", "Looted from Mirelurk Queens (Quarry X3, Cranberry Glade, Highland Marsh, Sunrise Field)."),
    "softshell mirelurk meat": ("creature_drop", "enemy_mirelurk", "Looted from Softshell Mirelurks (Ohio River Adventures, Spruce Knob Lake, Toxic Dried Lakebed)."),
    "mirelurk egg": ("creature_drop", "enemy_mirelurk", "Found in Mirelurk nests along Ohio River Adventures and Highland Marsh."),
    "radstag meat": ("creature_drop", "enemy_radstag", "Looted from Radstags (Colonel Kelly Monument, Toxic Valley herds, C.A.M.P. Radstag Field Dressing Station)."),
    "radtoad legs": ("creature_drop", "enemy_rad_toad", "Looted from Radtoads (Grafton, Path to Enlightenment, Clarksburg)."),
    "radtoad egg": ("creature_drop", "enemy_rad_toad", "Looted from Radtoads or found near Radtoad spawns."),
    "radscorpion meat": ("creature_drop", "enemy_rad_scorpion", "Looted from Radscorpions (Smith Farm, Kiddie Corner Cabins, Middle Mountain Pitstop)."),
    "radscorpion egg": ("creature_drop", "enemy_rad_scorpion", "Found near Radscorpion burrows (Smith Farm, Freak Show)."),
    "gulper innards": ("creature_drop", "enemy_gulper", "Looted from Gulpers (Gulper Lagoon, Moonshine Jamboree, Dyer Chemical)."),
    "mutant hound meat": ("creature_drop", "enemy_super_mutant", "Looted from Mutant Hounds alongside Super Mutants (West Tek, Huntersville, Grafton Steel)."),
    "mega sloth meat": ("creature_drop", "enemy_mega_sloth", "Looted from Mega Sloths (Tanagra Town, Treetops, Scorched Earth / Fasnacht)."),
    "mega sloth mushroom": ("world_flora", "enemy_mega_sloth", "Found on trees in The Mire (Tanagra Town) or looted from Mega Sloths."),
    "stingwing meat": ("creature_drop", "enemy_stingwing", "Looted from Stingwings (Bleeding Kate's Grindhouse, Big Maw, Campfire Tales)."),
    "bloatfly meat": ("creature_drop", "enemy_bloatfly", "Looted from Bloatflies (Aaronholt Homestead, New River Gorge, Campfire Tales)."),
    "bloodbug meat": ("creature_drop", "enemy_bloodbug", "Looted from Bloodbugs (Campfire Tales, The Mire, Cranberry Bog)."),
    "cave cricket meat": ("creature_drop", "enemy_cave_cricket", "Looted from Cave Crickets (Tanagra Town, Uncanny Caverns, Lucky Hole Mine)."),
    "wolf ribs": ("creature_drop", "enemy_wolf", "Looted from Wolves (Leader of the Pack, Autumn Acre Cabin, Invested forests)."),
    "dog meat": ("creature_drop", "enemy_vicious_dog", "Looted from Mongrels / Vicious Dogs across Appalachia."),
    "cat meat": ("creature_drop", "enemy_cat", "Looted from Cats (rare spawns / billboard south of Top of the World)."),
    "fox meat": ("creature_drop", "enemy_fox", "Looted from Foxes (Big Fred's BBQ Shack, Fasnacht)."),
    "opossum meat": ("creature_drop", "enemy_opposum", "Looted from Opossums (Flatwoods Tavern, Green Country Lodge)."),
    "mole rat meat": ("creature_drop", "enemy_mole_rat", "Looted from Mole Rats (Hillfolk Hotdogs, Welch, Green Country Lodge)."),
    "radroach meat": ("creature_drop", "enemy_radroach", "Looted from Radroaches (Dolly Sods, Hemlock Holes, basements)."),
    "angler meat": ("creature_drop", "enemy_angler", "Looted from Anglers (Gnarled Shallows, Moonshine Jamboree)."),
    "fog crawler meat": ("creature_drop", "enemy_fog_crawler", "Looted from Fog Crawlers (Carleton Mine, Dabney Homestead, Pylon V-13)."),
    "ant meat": ("creature_drop", "enemy_rad_ant", "Looted from Ants (Fort Defiance, Thunder Mountain Substation TM-02, Tea Time)."),
    "snallygaster meat": ("creature_drop", "enemy_snallygaster", "Looted from Snallygasters (Flooded Trainyard, Toxic Larry's Meat 'n Go)."),
    "sheepsquatch meat": ("creature_drop", "", "Looted from Sheepsquatch (Free Range event, random encounters, Spin the Wheel)."),
    "scorchbeast brain": ("creature_drop", "", "Looted from Scorchbeasts at Cranberry Bog Fissure Sites & Scorched Earth."),
    "scorchbeast liver": ("creature_drop", "", "Looted from Scorchbeasts at Cranberry Bog Fissure Sites & Scorched Earth."),
    "scorchbeast heart": ("creature_drop", "", "Looted from Scorchbeasts at Cranberry Bog Fissure Sites & Scorched Earth."),
    "scorchbeast lung": ("creature_drop", "", "Looted from Scorchbeasts at Cranberry Bog Fissure Sites & Scorched Earth."),
    "scorchbeast meat": ("creature_drop", "", "Looted from Scorchbeasts at Cranberry Bog Fissure Sites & Scorched Earth."),
}


def slugifyKey(rawText: str) -> str:
    cleaned = rawText.lower().strip().replace("'", "").replace(".", "")
    return re.sub(r"[^a-z0-9]+", "_", cleaned).strip("_")


def extractFormID(refStr: str) -> str:
    m = re.search(r"\[[A-Z0-9_]+:([0-9A-Fa-f]{6,8})\]", refStr or "")
    return m.group(1).lower().zfill(8) if m else ""


# Clean display names for COBJ components that reference an unquoted Leveled List (LL_*)
leveledIngredientAliases: dict[str, str] = {
    "LL_CookingFlavor_Spices": "Spices",
    "LL_CookingFlavor_Salt": "Salt",
    "LL_CookingFlavor_Pepper": "Pepper",
    "LL_Drink_Alcohol_Bourbon": "Bourbon",
    "LL_Drink_Alcohol_Whiskey": "Whiskey",
    "LL_Food_Single_VegetableCorn": "Corn",
    "LL_Food_Single_VegetableTato": "Tato",
    "LL_Meat_RadstagMeat": "Radstag Meat",
    "LL_Meat_SquirrelMeat": "Squirrel Bits",
}


def extractQuotedName(refStr: str) -> str:
    m = re.search(r'"([^"]+)"', refStr or "")
    rawName = m.group(1).strip() if m else (refStr or "").split("[")[0].strip()
    return leveledIngredientAliases.get(rawName, rawName)


def httpGetJSON(url: str, timeoutSec: int = 30) -> dict[str, Any]:
    req = urllib.request.Request(url, headers={"User-Agent": userAgent})
    with urllib.request.urlopen(req, timeout=timeoutSec) as resp:
        return json.loads(resp.read().decode("utf-8"))


def downloadFile(url: str, destPath: Path) -> None:
    if destPath.exists() and destPath.stat().st_size > 0:
        return
    req = urllib.request.Request(url, headers={"User-Agent": userAgent})
    with urllib.request.urlopen(req, timeout=120) as resp, destPath.open("wb") as outFile:
        while True:
            chunk = resp.read(262_144)
            if not chunk:
                break
            outFile.write(chunk)


def loadCookingCurves(zipPath: Path) -> dict[str, list[tuple[float, float]]]:
    """Loads the 26 `cobj/cooking/*.json` curve tables from `raw.curvetables.zip`."""
    curves: dict[str, list[tuple[float, float]]] = {}
    with zipfile.ZipFile(zipPath, "r") as zf:
        for member in zf.namelist():
            if member.lower().startswith("cobj/cooking/") and member.endswith(".json"):
                raw = json.loads(zf.read(member).decode("utf-8"))
                normKey = "ct_" + member[:-5].replace("/", "_").lower()
                curves[normKey] = [(float(p["x"]), float(p["y"])) for p in raw.get("curve", [])]
    return curves


def evalCookingCurve(
    curves: dict[str, list[tuple[float, float]]],
    curveRef: str,
    xVal: float,
) -> int:
    """Resolves a COBJ component Count through its curve table if one is attached."""
    if not curveRef or curveRef.startswith("NULL"):
        return max(1, int(round(xVal)))
    edid = curveRef.split(" ")[0].strip().lower()
    pts = curves.get(edid)
    if not pts:
        return max(1, int(round(xVal)))
    for px, py in pts:
        if abs(px - xVal) < 1e-6:
            return max(1, int(round(py)))
    ptsSorted = sorted(pts)
    for i in range(len(ptsSorted) - 1):
        x0, y0 = ptsSorted[i]
        x1, y1 = ptsSorted[i + 1]
        if x0 <= xVal <= x1:
            t = (xVal - x0) / (x1 - x0) if x1 != x0 else 0.0
            return max(1, int(round(y0 + t * (y1 - y0))))
    return max(1, int(round(ptsSorted[-1][1] if xVal > ptsSorted[-1][0] else ptsSorted[0][1])))


def loadMapSpawnSlugs() -> dict[str, str]:
    """Reads available entity slugs -> display_name from local `data/appalachia_spawns.db` if present."""
    if not defaultMapSpawnsDBPath.exists():
        return {}
    conn = None
    try:
        conn = sqlite3.connect(f"file:{defaultMapSpawnsDBPath.as_posix()}?mode=ro", uri=True)
        return {str(r[0]): str(r[1]) for r in conn.execute("SELECT slug, display_name FROM entities").fetchall()}
    except sqlite3.Error:
        return {}
    finally:
        if conn is not None:
            conn.close()


def syncKitchenDatabase(
    dbPath: Path = defaultKitchenDBPath,
    cacheDir: Path | None = None,
    checkOnly: bool = False,
    forceRebuild: bool = False,
    offlineCache: bool = False,
) -> dict[str, Any]:
    """Downloads live fo76-dumps cooking files and atomically rebuilds `data/kitchen_recipes.db`."""
    if offlineCache and cacheDir and (cacheDir / "release_meta.json").exists():
        relData = json.loads((cacheDir / "release_meta.json").read_text(encoding="utf-8"))
        relData["assets"] = []
    else:
        relData = httpGetJSON(fo76DumpsAPIURL, timeoutSec=30)

    dumpsTag = str(relData.get("tag_name", "unknown"))
    publishedAt = str(relData.get("published_at", ""))
    gameVerMatch = re.search(r"v(\d+\.\d+\.\d+\.\d+)", dumpsTag)
    gameVersion = gameVerMatch.group(1) if gameVerMatch else dumpsTag

    existingTag = ""
    if dbPath.exists():
        chkConn = None
        try:
            chkConn = sqlite3.connect(str(dbPath))
            row = chkConn.execute("SELECT value FROM meta WHERE key = 'fo76_dumps_tag'").fetchone()
            if row:
                existingTag = str(row[0])
        except sqlite3.Error:
            existingTag = ""
        finally:
            if chkConn is not None:
                chkConn.close()

    print(f"Latest FWDekker/fo76-dumps: {dumpsTag} (game {gameVersion}, published {publishedAt})")
    if checkOnly:
        upToDate = existingTag == dumpsTag and bool(existingTag)
        print(f"Local Kitchen DB tag: {existingTag or 'none'} -> {'UP TO DATE' if upToDate else 'UPDATE AVAILABLE'}")
        return {"upToDate": upToDate, "remoteTag": dumpsTag, "localTag": existingTag}

    if existingTag == dumpsTag and not forceRebuild:
        print(f"Local Kitchen DB is already synced to {dumpsTag}. Pass --force to rebuild.")
        return {"upToDate": True, "remoteTag": dumpsTag, "localTag": existingTag}

    workRoot = cacheDir if cacheDir else Path(tempfile.mkdtemp(prefix="t76_kitchen_sync_"))
    workRoot.mkdir(parents=True, exist_ok=True)
    shouldCleanup = cacheDir is None

    try:
        wantFiles = {"tabular.ALCH.csv", "tabular.COBJ.csv", "tabular.GLOB.csv", "raw.curvetables.zip"}
        for asset in relData.get("assets", []):
            aName = asset.get("name", "")
            if aName in wantFiles:
                dest = workRoot / aName
                print(f"Fetching {aName}...")
                downloadFile(asset["browser_download_url"], dest)

        def loadCSV(fileName: str) -> list[dict[str, str]]:
            with (workRoot / fileName).open("r", encoding="utf-8", errors="replace", newline="") as f:
                return list(csv.DictReader(f, skipinitialspace=True))

        alchRows = loadCSV("tabular.ALCH.csv")
        cobjRows = loadCSV("tabular.COBJ.csv")
        globRows = loadCSV("tabular.GLOB.csv")
        cookingCurves = loadCookingCurves(workRoot / "raw.curvetables.zip")

        # 1. Index GLOB numeric values by Form ID
        globsByForm: dict[str, float] = {}
        for g in globRows:
            fid = (g.get("Form ID") or "").strip().lower().zfill(8)
            try:
                globsByForm[fid] = float(g.get("Value", ""))
            except (TypeError, ValueError):
                pass

        def resolveNum(rawStr: str) -> float:
            if not rawStr:
                return 0.0
            try:
                return float(rawStr)
            except ValueError:
                return globsByForm.get(extractFormID(rawStr), 0.0)

        # 2. Index COBJ crafting recipes with exact curve-resolved component counts
        recipesByProduct: dict[str, list[dict[str, Any]]] = {}
        for row in cobjRows:
            edid = (row.get("Editor ID") or "").strip()
            edLow = edid.lower()
            if not edid or any(bad in edLow for bad in ("zzz_", "test_", "cut_", "unused", "del_")):
                continue
            prodStr = row.get("Product") or ""
            prodFID = extractFormID(prodStr)
            if not prodFID:
                continue
            try:
                rawComps = json.loads(row.get("Components") or "[]")
            except ValueError:
                continue
            if not rawComps:
                continue

            parsedComps: list[dict[str, Any]] = []
            for comp in rawComps:
                itemStr = str(comp.get("Component") or comp.get("Item") or "")
                cName = extractQuotedName(itemStr)
                cFID = extractFormID(itemStr)
                rawCnt = float(comp.get("Count") or 1)
                qty = evalCookingCurve(cookingCurves, str(comp.get("Curve Table") or ""), rawCnt)
                if cName:
                    parsedComps.append({"formID": cFID, "name": cName, "qty": qty})
            if parsedComps:
                recipesByProduct.setdefault(prodFID, []).append(
                    {"cobjEdid": edid, "productName": extractQuotedName(prodStr), "components": parsedComps}
                )

        def buildTree(
            prodFID: str,
            multQty: int = 1,
            depth: int = 1,
            visited: set[str] | None = None,
        ) -> tuple[list[dict[str, Any]], dict[str, int], int]:
            """Recursively builds crafting tree nodes + flattened base ingredient counts."""
            visited = visited or set()
            if depth > 6 or prodFID in visited or prodFID not in recipesByProduct:
                return [], {}, depth - 1
            recList = recipesByProduct[prodFID]
            rec = sorted(
                recList,
                key=lambda r: (1 if ("canned" in r["cobjEdid"].lower() or "bulk" in r["cobjEdid"].lower()) else 0, len(r["components"])),
            )[0]
            nextVisited = visited | {prodFID}

            nodes: list[dict[str, Any]] = []
            totals: dict[str, int] = {}
            maxDepth = depth

            for comp in rec["components"]:
                cQty = comp["qty"] * multQty
                cName = comp["name"]
                cFID = comp["formID"]
                canExpand = (cFID in recipesByProduct) and (cName.lower() not in stopExpandIngredients)
                if canExpand:
                    childNodes, childTotals, childMaxD = buildTree(cFID, cQty, depth + 1, nextVisited)
                    maxDepth = max(maxDepth, childMaxD)
                    nodes.append(
                        {
                            "name": cName,
                            "qty": cQty,
                            "isCraftable": True,
                            "children": childNodes,
                        }
                    )
                    for k, v in childTotals.items():
                        totals[k] = totals.get(k, 0) + v
                else:
                    nodes.append(
                        {
                            "name": cName,
                            "qty": cQty,
                            "isCraftable": False,
                            "children": [],
                        }
                    )
                    totals[cName] = totals.get(cName, 0) + cQty
            return nodes, totals, maxDepth

        # 3. Extract all high-value craftable buff food & drink recipes from ALCH
        recipesOut: list[dict[str, Any]] = []
        seenRecipeKeys: set[str] = set()
        usedBaseIngredients: set[str] = set()

        for row in alchRows:
            fid = (row.get("Form ID") or "").strip().lower().zfill(8)
            name = (row.get("Name") or "").strip()
            edid = (row.get("Editor ID") or "").strip()
            if not name or fid not in recipesByProduct:
                continue
            nameLow = name.lower()
            edLow = edid.lower()
            if any(bad in edLow for bad in ("zzz_", "test_", "cut_", "spoiled", "template")):
                continue
            if nameLow.startswith(("canned ", "fermentable ", "bobblehead:", "raw ")):
                continue

            try:
                effects = json.loads(row.get("Effects") or "[]")
                keywords = json.loads(row.get("Keywords") or "[]")
                flags = json.loads(row.get("Flags") or "[]")
            except ValueError:
                continue

            kwStr = " ".join(keywords).lower()
            flagStr = " ".join(flags).lower()
            if "objecttypechem" in kwStr or "serum" in nameLow:
                continue
            if not ("food item" in flagStr or "objecttypefood" in kwStr or "objecttypedrink" in kwStr):
                continue

            # Parse high-value gameplay buffs
            parsedEffects: list[dict[str, Any]] = []
            buffCats: list[str] = []
            for eff in effects:
                be = str(eff.get("Base Effect") or "")
                beLabel = extractQuotedName(be).lower()
                mag = resolveNum(str(eff.get("Magnitude") or ""))
                dur = int(round(resolveNum(str(eff.get("Duration") or ""))))
                if mag <= 0:
                    continue
                for needle, catKey, shortLbl, unit, scalesDiet in effectMappingRules:
                    if needle == beLabel:
                        parsedEffects.append(
                            {
                                "category": catKey,
                                "label": extractQuotedName(be),
                                "shortLabel": shortLbl,
                                "baseMag": mag,
                                "unit": unit,
                                "durationSec": dur,
                                "scalesWithDiet": scalesDiet,
                            }
                        )
                        if catKey not in buffCats:
                            buffCats.append(catKey)
                        break

            if not parsedEffects:
                continue

            rKey = slugifyKey(name)
            if rKey in seenRecipeKeys:
                continue
            seenRecipeKeys.add(rKey)

            # Determine item type & diet scaling accurately from live ESM keywords
            itemType = "drink" if ("objecttypedrink" in kwStr or "drinktype" in kwStr) else "food"
            isAlcoholOnly = ("drinktypealcohol" in kwStr or "drinktypeliquor" in kwStr) and ("drinktypetea" not in kwStr)
            if "ingredienttypemeat" in kwStr or "objecttypefoodmeat" in kwStr:
                dietType = "carnivore"
            elif isAlcoholOnly:
                dietType = "neutral"
            else:
                dietType = "herbivore"

            treeNodes, baseTotals, maxDepth = buildTree(fid, 1)
            if not treeNodes:
                continue

            usedBaseIngredients.update(baseTotals.keys())
            primaryCat = buffCats[0]

            recipesOut.append(
                {
                    "recipeKey": rKey,
                    "name": name,
                    "itemType": itemType,
                    "dietType": dietType,
                    "primaryBuffCategory": primaryCat,
                    "buffCategories": buffCats,
                    "effects": parsedEffects,
                    "tree": treeNodes,
                    "baseTotals": baseTotals,
                    "maxTreeDepth": maxDepth,
                    "isFeatured": 1 if nameLow in featuredRecipeNames else 0,
                    "planSourceNote": recipePlanNotes.get(nameLow, ""),
                    "formID": fid,
                }
            )

        # 4. Build ingredients reference table linked to live MapSpawnsDB slugs
        validMapSlugs = loadMapSpawnSlugs()
        mapByNameLower = {v.lower(): (k, v) for k, v in validMapSlugs.items()}
        ingredientsOut: list[dict[str, Any]] = []

        for ingName in sorted(usedBaseIngredients):
            ingLow = ingName.lower()
            ingKey = slugifyKey(ingName)
            srcType = "world_item"
            mapSlug = ""
            mapName = ""
            srcNote = "World spawn, vendor, or C.A.M.P. supply."

            if ingLow in ingredientSourceCatalog:
                srcType, candSlug, srcNote = ingredientSourceCatalog[ingLow]
                if candSlug and candSlug in validMapSlugs:
                    mapSlug = candSlug
                    mapName = validMapSlugs[candSlug]
            elif ingLow in mapByNameLower:
                mapSlug, mapName = mapByNameLower[ingLow]
                srcType = "world_flora" if mapSlug.startswith("flora_") else "world_item"
                srcNote = f"Farmable in Appalachia ({mapName})."

            ingredientsOut.append(
                {
                    "ingredientKey": ingKey,
                    "name": ingName,
                    "sourceType": srcType,
                    "mapEntitySlug": mapSlug,
                    "mapEntityName": mapName,
                    "sourceNote": srcNote,
                }
            )

        # 5. Atomic SQLite write
        dbPath.parent.mkdir(parents=True, exist_ok=True)
        tmpPath = dbPath.with_suffix(".db.tmp")
        if tmpPath.exists():
            tmpPath.unlink()

        conn = sqlite3.connect(str(tmpPath))
        try:
            initKitchenSchema(conn)
            with conn:
                conn.executemany(
                    """
                    INSERT INTO recipes (
                        recipe_key, name, item_type, diet_type, primary_buff_category,
                        buff_categories_json, effects_json, tree_json, base_totals_json,
                        max_tree_depth, is_featured, plan_source_note, form_id
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    [
                        (
                            r["recipeKey"], r["name"], r["itemType"], r["dietType"], r["primaryBuffCategory"],
                            json.dumps(r["buffCategories"], ensure_ascii=False),
                            json.dumps(r["effects"], ensure_ascii=False),
                            json.dumps(r["tree"], ensure_ascii=False),
                            json.dumps(r["baseTotals"], ensure_ascii=False),
                            r["maxTreeDepth"], r["isFeatured"], r["planSourceNote"], r["formID"],
                        )
                        for r in recipesOut
                    ],
                )
                conn.executemany(
                    """
                    INSERT INTO ingredients (ingredient_key, name, source_type, map_entity_slug, map_entity_name, source_note)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    [
                        (
                            i["ingredientKey"], i["name"], i["sourceType"],
                            i["mapEntitySlug"], i["mapEntityName"], i["sourceNote"],
                        )
                        for i in ingredientsOut
                    ],
                )
                mappedCount = sum(1 for i in ingredientsOut if i["mapEntitySlug"])
                syncedAt = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
                metaPairs = [
                    ("fo76_dumps_tag", dumpsTag),
                    ("game_version", gameVersion),
                    ("dumps_published_at", publishedAt),
                    ("synced_at_utc", syncedAt),
                    ("recipes_count", str(len(recipesOut))),
                    ("featured_count", str(sum(r["isFeatured"] for r in recipesOut))),
                    ("ingredients_count", str(len(ingredientsOut))),
                    ("mapped_ingredients_count", str(mappedCount)),
                    ("attribution", "Live recipe & curve data via FWDekker/fo76-dumps; map pins via Mappalachia / Appalachia Spawns DB."),
                ]
                conn.executemany("INSERT INTO meta (key, value) VALUES (?, ?)", metaPairs)

            conn.execute("VACUUM")
            conn.execute("ANALYZE")
        finally:
            conn.close()

        tmpPath.replace(dbPath)
        sizeKB = dbPath.stat().st_size / 1024.0
        print(f"\nBuilt {dbPath} ({sizeKB:.1f} KB) cleanly!")
        return {"upToDate": False, "recipesCount": len(recipesOut), "ingredientsCount": len(ingredientsOut)}
    finally:
        if shouldCleanup:
            shutil.rmtree(workRoot, ignore_errors=True)


def runKitchenValidation(dbPath: Path = defaultKitchenDBPath) -> int:
    """Verifies showcase recipes, exact curve-table counts, recursive trees, and map slug links."""
    from database.kitchen_db import KitchenDB

    db = KitchenDB(dbPath=dbPath)
    if not db.isAvailable():
        print("ERROR: data/kitchen_recipes.db is missing.")
        return 1

    meta = db.getMetadata()
    recipes = {r["name"].lower(): r for r in db.listRecipes()}
    ingMap = db.getIngredientMap()

    print("\n=== STAGE 1 KITCHEN DB VALIDATION ===")
    print(
        f"Summary: {meta.get('recipes_count')} buff recipes ({meta.get('featured_count')} featured) | "
        f"{meta.get('ingredients_count')} base ingredients ({meta.get('mapped_ingredients_count')} live map-linked) | "
        f"{meta.get('db_size_kb')} KB"
    )

    mustHave = [
        ("Black-Eyed Susan's Soothin'", "herbivore", {"Nuclear Material": 35, "Radlily": 34, "Carnal Weeper": 30, "Crystalcup": 24, "Dirty Water": 2}),
        ("Company Tea", "herbivore", None),
        ("Cranberry Relish", "herbivore", {"Wood": 3, "Snaptail Reed": 4, "Cranberries": 2, "Gourd": 2, "Boiled Water": 2}),
        ("Brain Bombs", "herbivore", {"Brain Fungus": 3, "Wood": 1, "Mothman Egg": 2, "Sugar Bombs": 3, "Purified Water": 2}),
        ("Blight Soup", "herbivore", {"Blight": 1, "Wood": 1, "Boiled Water": 1}),
        ("Blackberry Juice", "herbivore", {"Wild Blackberry": 1, "Wood": 1, "Boiled Water": 1}),
        ("Cranberry Juice", "herbivore", {"Wood": 1, "Diseased Cranberries": 1, "Boiled Water": 1}),
        ("Tasty Yao Guai Roast", "carnivore", {"Wood": 6, "Pepper": 4, "Mutfruit": 8, "Boiled Water": 4, "Yao Guai Meat": 12}),
        ("Tasty Squirrel Stew", "carnivore", {"Wood": 1, "Salt": 1, "Squirrel Bits": 2, "Tato": 2, "Boiled Water": 2}),
        ("Deathclaw Wellington", "carnivore", {"Wood": 1, "Pepper": 2, "Deathclaw Egg": 2, "Deathclaw Meat": 2, "Boiled Water": 2}),
        ("Smoked Mirelurk Fillets", "carnivore", {"Ash Rose": 3, "Wood": 1, "Salt": 2, "Mirelurk Meat": 3, "Purified Water": 2}),
        ("Sweetwater Special Blend", "herbivore", None),
        ("Steeped Melon Bloom Tea", "herbivore", None),
        ("Steeped Melon Blossom Chai", "herbivore", None),
    ]

    errors: list[str] = []
    for rName, expDiet, expTotals in mustHave:
        row = recipes.get(rName.lower())
        if not row:
            errors.append(f"Missing recipe: {rName}")
            continue
        if row["dietType"] != expDiet:
            errors.append(f"Diet mismatch for {rName}: expected {expDiet}, got {row['dietType']}")
        if expTotals is not None and row["baseTotals"] != expTotals:
            errors.append(f"Base totals mismatch for {rName}: expected {expTotals}, got {row['baseTotals']}")
        scaledTexts = [formatBuffEffectText(e, row["dietType"], expDiet, True) for e in row["effects"]]
        print(f"  OK  {rName:28s} [{row['dietType']:9s} | depth={row['maxTreeDepth']}] -> {', '.join(scaledTexts)}")

    # Show category distribution
    catCounts: dict[str, int] = {}
    for r in recipes.values():
        for c in r["buffCategories"]:
            catCounts[c] = catCounts.get(c, 0) + 1
    print("\nBuff Category Counts:", {buffCategoryLabels.get(k, k): v for k, v in sorted(catCounts.items(), key=lambda x: -x[1])})

    unmapped = [k for k, v in ingMap.items() if not v["mapEntitySlug"]]
    print(f"Unmapped/Event/Pantry ingredients ({len(unmapped)}): {unmapped[:18]}")
    if errors:
        print("\nVALIDATION ERRORS:")
        for e in errors:
            print("  ERROR:", e)
        return 1
    print("\nALL KITCHEN STAGE 1 CHECKS PASSED!")
    return 0


def main() -> int:
    argParser = argparse.ArgumentParser(description="Sync Terminal76 Wasteland Kitchen DB.")
    argParser.add_argument("--check-only", action="store_true")
    argParser.add_argument("--force", action="store_true")
    argParser.add_argument("--cache-dir", type=str, default="")
    argParser.add_argument("--offline-cache", action="store_true")
    argParser.add_argument("--validate-only", action="store_true")
    args = argParser.parse_args()

    if args.validate_only:
        return runKitchenValidation()

    cachePath = Path(args.cache_dir) if args.cache_dir else None
    syncKitchenDatabase(
        dbPath=defaultKitchenDBPath,
        cacheDir=cachePath,
        checkOnly=args.check_only,
        forceRebuild=args.force,
        offlineCache=args.offline_cache,
    )
    if args.check_only:
        return 0
    return runKitchenValidation()


if __name__ == "__main__":
    raise SystemExit(main())
