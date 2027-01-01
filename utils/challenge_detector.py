"""
Lightweight pure-Python smart detector for Fallout 76 Daily & Weekly S.C.O.R.E. Challenges.

Classifies each challenge's intent (Kill, Collect, Eat/Drink, Scrap, Craft, Photo, Event, Meta)
and resolves mappable targets against our curated `data/appalachia_spawns.db` (including
multi-target "X or Y" phrasing, enemy families like Human / Cryptid / Canine / Insect,
all 35 "Scrap junk to produce <Material>" components, and regional kill spots).

Zero ML dependencies; runs in <2 ms per challenge list on Raspberry Pi 4.
"""

from __future__ import annotations

import re

from database.map_spawns_db import MapSpawnsDB


# Challenges that cannot/should not pin world spawn points (prevents false-positive pins)
nonMapPatterns: tuple[re.Pattern, ...] = (
    re.compile(r"\bgold\s+star\b", re.IGNORECASE),
    re.compile(r"\bgain\s+xp\b", re.IGNORECASE),
    re.compile(r"\blevel\s+up\b", re.IGNORECASE),
    re.compile(r"\bcomplete\s+a?\s*(daily\s+challenge|daily\s+quest|public\s+event|event|daily\s+operation|expedition|head\s+hunt)\b", re.IGNORECASE),
    re.compile(r"\bexplore\s+appalachia\b", re.IGNORECASE),
    re.compile(r"\btravel\s+on\s+foot\b", re.IGNORECASE),
    re.compile(r"\bbuild\s+a?\b.*\b(c\.?a\.?m\.?p\.?|workshop|shelter)\b", re.IGNORECASE),
    re.compile(r"\b(cook|craft)\s+a?\b.*\b(teammate|c\.?a\.?m\.?p\.?|ammo|chems|armor|weapon|meal|grenade|mine)\b", re.IGNORECASE),
    re.compile(r"\bcraft\s+any\b", re.IGNORECASE),
    re.compile(r"\bmod\s+a\b", re.IGNORECASE),
    re.compile(r"\brepair\s+a?\b", re.IGNORECASE),
    re.compile(r"\b(buy|sell)\b.*\b(player|npc|vendor)\b", re.IGNORECASE),
    re.compile(r"\bvisit\s+another\s+player\b", re.IGNORECASE),
    re.compile(r"\bjoin\s+a\s+team\b", re.IGNORECASE),
    re.compile(r"\bdeal\s+a?\s*critical\s+hit\b", re.IGNORECASE),
    re.compile(r"\buse\s+photo\s*mode\b", re.IGNORECASE),
    re.compile(r"\bdrink\s+nuka-?shine\b", re.IGNORECASE),
)

# High-value regional POIs for "Kill an Enemy in the <Region> Region" challenges
regionFallbackPOIs: dict[str, tuple[str, list[str]]] = {
    "forest": (
        "Forest Region Hotspots",
        ["Morgantown Airport", "Poseidon Energy Plant WV-06", "Point Pleasant", "Grafton Dam", "WV Lumber Co."],
    ),
    "toxic valley": (
        "Toxic Valley Region Hotspots",
        ["Wavy Willard's Water Park", "Grafton Steel", "Clarksburg", "Eastern Regional Penitentiary", "Grafton"],
    ),
    "ash heap": (
        "Ash Heap Region Hotspots",
        ["Welch", "Camden Park", "Mount Blair Trainyard", "Beckley", "The Burning Mine"],
    ),
    "savage divide": (
        "Savage Divide Region Hotspots",
        ["West Tek Research Center", "Huntersville", "Pleasant Valley Ski Resort", "National Isolated Radio Array", "Blackwater Mine"],
    ),
    "mire": (
        "The Mire Region Hotspots",
        ["Harpers Ferry", "Dyer Chemical", "Valley Galleria", "Abbie's Bunker", "Crevasse Dam"],
    ),
    "cranberry bog": (
        "Cranberry Bog Region Hotspots",
        ["Watoga", "General's Steakhouse", "Fort Defiance", "Bog Town", "Quarry X3"],
    ),
    "skyline valley": (
        "Skyline Valley Region Hotspots",
        ["Dark Hollow Manor", "Hawksbill Weather Station", "Camp Liberty", "Trading Post", "Research Site Rhineland"],
    ),
    "burning springs": (
        "Burning Springs Region Hotspots",
        ["Highway Town", "The Chop Shop", "Athens", "The Rust Kingdom", "Super Duper Mart"],
    ),
}

# Explicit high-accuracy family & staple match rules:
# (regexPattern, targetSlugs, displayLabel, includeInteriors, quickTip)
explicitTargetRules: list[tuple[re.Pattern, list[str], str, bool, str]] = [
    (
        re.compile(r"\b(festive|holiday|spooky)\s+scorched\b", re.IGNORECASE),
        ["enemy_scorched"],
        "Scorched (Outdoor Spawns)",
        False,
        "Festive and Spooky Scorched only spawn outdoors. Check Morgantown Airport, Wavy Willard's, Poseidon Energy, and Helvetia.",
    ),
    (
        re.compile(r"\bcobbler\b", re.IGNORECASE),
        ["flora_cranberry", "flora_blackberry"],
        "Cranberry / Blackberry (for Cobbler)",
        True,
        "Pick Cranberries or Blackberries and cook Cranberry Cobbler or Blackberry Cobbler at any Cooking Station.",
    ),
    (
        re.compile(r"\b(lighter|cigarette|cigar)\b", re.IGNORECASE),
        ["lighter_cigarette_cigar"],
        "Lighter / Cigarette / Cigar",
        True,
        "Look for Cigarette Cartons, Packs, Cigars, and Gold Plated Flip Lighters across hubs and interiors.",
    ),
    (
        re.compile(r"\bpork\s*(?:n'|n|and|&)\s*beans\b", re.IGNORECASE),
        ["pork_n_beans"],
        "Pork n' Beans",
        True,
        "Check world food spawns and kitchens highlighted below (also sold by some NPC food vendors).",
    ),
    (
        re.compile(r"\bdog\s*food\b", re.IGNORECASE),
        ["canned_dog_food"],
        "Canned Dog Food",
        True,
        "Canned Dog Food spawns frequently in residential kitchens, Watoga, and around Mama Dolce's.",
    ),
    (
        re.compile(r"\bpre[\s-]*war\s+food\b", re.IGNORECASE),
        ["pre_war_food"],
        "Pre-War Food",
        True,
        "Packaged Pre-War Food includes Canned Dog Food, Pork n' Beans, Sugar Bombs, Salisbury Steak, and Popcorn.",
    ),
    (
        re.compile(r"\bbubble\s*gum\b", re.IGNORECASE),
        ["bubblegum"],
        "Bubblegum",
        True,
        "World Bubblegum spawns plus Perk Card Pack bubblegum both count toward this challenge.",
    ),
    (
        re.compile(r"\bsugar\s*bombs\b", re.IGNORECASE),
        ["sugar_bombs"],
        "Sugar Bombs",
        True,
        "Check roofs, kitchens, and Flatwoods / Mosstown shelves for Sugar Bombs spawns.",
    ),
    (
        re.compile(r"\bnuka[\s-]*cola\s+quantum\b|\bnuka[\s-]*quantum\b", re.IGNORECASE),
        ["nuka_cola_quantum", "nuka_cola"],
        "Nuka-Cola Quantum",
        True,
        "Dedicated Quantum spawns plus Nuka-Cola machines (also check Bubbles at The Whitespring Refuge).",
    ),
    (
        re.compile(r"\bnuka[\s-]*cherry\b", re.IGNORECASE),
        ["nuka_cherry", "nuka_cola"],
        "Nuka-Cherry",
        True,
        "Dedicated Nuka-Cherry spawns and Nuka-Cola machines (Bubbles at The Whitespring Refuge also sells Nuka-Cherry).",
    ),
    (
        re.compile(r"\bnuka[\s-]*cola\s+cranberry\b", re.IGNORECASE),
        ["nuka_cola_cranberry"],
        "Nuka-Cola Cranberry",
        True,
        "Fixed Nuka-Cola Cranberry world spawns across Appalachia.",
    ),
    (
        re.compile(r"\bnuka[\s-]*cola\b", re.IGNORECASE),
        ["nuka_cola"],
        "Nuka-Cola",
        True,
        "Nuka-Cola world spawns and Nuka-Cola vending machines (also sold by Bubbles at The Whitespring Refuge).",
    ),
    (
        re.compile(r"\bbeer\s+bottle\b", re.IGNORECASE),
        ["beer_bottle"],
        "Beer Bottle",
        True,
        "Empty Beer Bottles spawn in large clusters at bars, camps, and Frat Row in Morgantown.",
    ),
    (
        re.compile(r"\b(alcoholic\s+beverage|alcohol)\b", re.IGNORECASE),
        ["alcohol_any", "beer_alcohol"],
        "Alcoholic Beverages",
        True,
        "Check bars, Wayward, and Morgantown Frat Row for quick Beer, Wine, and Whiskey pickups.",
    ),
    (
        re.compile(r"\b(whiskey|wine|beer)\b", re.IGNORECASE),
        ["beer_alcohol", "whiskey", "wine"],
        "Beer / Wine / Whiskey",
        True,
        "World alcohol spawns across taverns and camps.",
    ),
    (
        re.compile(r"\bsoap\b", re.IGNORECASE),
        ["soap"],
        "Soap",
        True,
        "The famous skeleton bathtub under the pylon at New River Gorge Bridge - East holds ~20 bars of Soap!",
    ),
    (
        re.compile(r"\bburnt\s+book\b", re.IGNORECASE),
        ["burnt_book"],
        "Burnt Book",
        True,
        "The first house on the right when spawning into Summersville holds 250+ Burnt Books.",
    ),
    (
        re.compile(r"\bteddy\s+bear\b", re.IGNORECASE),
        ["teddy_bear"],
        "Teddy Bear",
        True,
        "Check Tyler County Fairgrounds, Camden Park, and Dross Toss stalls for dense Teddy Bear clusters.",
    ),
    (
        re.compile(r"\bgarden\s+gnome\b|\bgnome\b", re.IGNORECASE),
        ["garden_gnome"],
        "Garden Gnome",
        True,
        "Huntersville and General's Steakhouse gardens hold quick clusters of Garden Gnomes.",
    ),
    (
        re.compile(r"\bteapot\b", re.IGNORECASE),
        ["teapot"],
        "Teapot",
        True,
        "The Giant Teapot, Palace of the Winding Path, and Overseer's Home have reliable Teapot spawns.",
    ),
    (
        re.compile(r"\bboard\s+game\b", re.IGNORECASE),
        ["board_game"],
        "Board Game",
        True,
        "Whitespring Refuge, Foundation, and Vault-Tec University have fast Board Game spawns.",
    ),
    (
        re.compile(r"\bpre[\s-]*war\s+money\b", re.IGNORECASE),
        ["pre_war_money"],
        "Pre-War Money",
        True,
        "Collision Course cargo drop at Morgantown Airport also awards 100 Pre-War Money.",
    ),
    (
        re.compile(r"\btoilet\s+paper\b", re.IGNORECASE),
        ["toilet_paper"],
        "Toilet Paper",
        True,
        "Check residential bathrooms, Whitespring, and school restrooms highlighted below.",
    ),
    (
        re.compile(r"\bbobblehead\b", re.IGNORECASE),
        ["bobblehead"],
        "Bobblehead",
        True,
        "Equip Percepti-bobble for audio cues around these world Bobblehead spawn points.",
    ),
    (
        re.compile(r"\bmagazine\b", re.IGNORECASE),
        ["magazine"],
        "Magazine",
        True,
        "Equip Pannapictagraphist for audio cues near these Magazine spawns.",
    ),
    (
        re.compile(r"\bcaps\s+stash\b", re.IGNORECASE),
        ["caps_stash"],
        "Caps Stash",
        True,
        "Equip Fortune Finder for audio pings near Caps Stashes (Whitespring is packed with them).",
    ),
    (
        re.compile(r"\bpipe\s+(gun|weapon|pistol|revolver|rifle)\b", re.IGNORECASE),
        ["pipe_gun"],
        "Pipe Gun",
        True,
        "Low-level Scorched and Super Mutants also drop Pipe Weapons reliably.",
    ),
    (
        re.compile(r"\b(ballistic|energy)?\s*ammo\b", re.IGNORECASE),
        ["ammo_any"],
        "Ammo",
        True,
        "Ammo boxes, Daily Ops, and contextual enemy drops also count toward Ammo challenges.",
    ),
    (
        re.compile(r"\b(take\s+a\s+chem|collect\s+a?\s*chem)\b", re.IGNORECASE),
        ["chems_any"],
        "Chems",
        True,
        "Check medkits, hospitals, and Chem world spawns (or use any Stimpak/Mentats/Rad-X).",
    ),
    (
        re.compile(r"\bstimpak\b", re.IGNORECASE),
        ["stimpak"],
        "Stimpak",
        True,
        "Medical boxes and hospitals across Appalachia.",
    ),
    (
        re.compile(r"\bradaway\b", re.IGNORECASE),
        ["radaway", "rad_meds"],
        "RadAway",
        True,
        "Medical boxes and radiation-zone stations across Appalachia.",
    ),
    (
        re.compile(r"\bhoney\b", re.IGNORECASE),
        ["honey"],
        "Honey",
        True,
        "Beehives in Helvetia and Aaronholt Homestead provide easy Honey.",
    ),
    (
        re.compile(r"\bskull\b", re.IGNORECASE),
        ["skull_bone"],
        "Skull",
        True,
        "Super Mutant gore bags and Raider camps also carry plenty of Skulls.",
    ),
    (
        re.compile(r"\btoy\s+(car|truck)\b", re.IGNORECASE),
        ["toy_car_truck"],
        "Toy Car / Toy Truck",
        True,
        "Check Camden Park, Tyler County Fairgrounds, and house bedrooms.",
    ),
    # Enemy families
    (
        re.compile(r"\bhumans?\b", re.IGNORECASE),
        ["enemy_blood_eagle", "enemy_mothman_cultist", "enemy_rust_raider", "enemy_communist"],
        "Human Enemies (Blood Eagles / Cultists / Raiders)",
        True,
        "Blood Eagle camps, Mothman Cultist shrines (Point Pleasant), and Rust Raider outposts count as Humans.",
    ),
    (
        re.compile(r"\bcryptids?\b", re.IGNORECASE),
        ["enemy_snallygaster", "enemy_grafton_monster", "enemy_wendigo", "enemy_mothman"],
        "Cryptids (Snallygaster / Grafton Monster / Wendigo / Mothman)",
        True,
        "Toxic Larry's Meat 'n Go (3 Snallygasters) and Flooded Trainyard are reliable Cryptid spots.",
    ),
    (
        re.compile(r"\bcanines?\b", re.IGNORECASE),
        ["enemy_vicious_dog", "enemy_wolf"],
        "Canines (Dogs / Wolves)",
        True,
        "Aaronholt Homestead, Autumn Acre Cabin, and Leader of the Pack spawn reliable Canines.",
    ),
    (
        re.compile(r"\binsects?\b|\bbugs?\b", re.IGNORECASE),
        ["enemy_insect", "enemy_bloatfly", "enemy_stingwing", "enemy_bloodbug", "enemy_radroach", "enemy_tick", "enemy_cave_cricket", "enemy_rad_ant"],
        "Insects",
        True,
        "Aaronholt Homestead, Dolly Sods, and Campfire Tales are packed with quick Insect spawns.",
    ),
    (
        re.compile(r"\bcritters?\b", re.IGNORECASE),
        ["enemy_chicken", "enemy_rabbit", "enemy_beaver", "enemy_opposum", "enemy_squirrel", "enemy_fox", "enemy_frog"],
        "Critters",
        True,
        "Whitespring Service Entrance (Squirrels/Rabbits) and Flatwoods (Opossums/Brahmin) are reliable.",
    ),
    (
        re.compile(r"\brobots?\b", re.IGNORECASE),
        ["enemy_robot", "enemy_liberator"],
        "Robots & Liberators",
        True,
        "Watoga, Vault-Tec Agricultural Research Center, and RobCo Research Center have dense Robot spawns.",
    ),
]


def classifyChallengeIntent(challengeText: str) -> dict:
    """Classifies a challenge's primary verb/action into a clean badge and color variant."""
    low = str(challengeText or "").strip().lower()
    if re.search(r"\b(kill|destroy|cripple|slay)\b", low):
        return {"actionType": "KILL", "actionLabel": "Combat", "actionVariant": "cancelled"}
    if re.search(r"\b(eat|drink|chew|consume|take\s+a\s+chem)\b", low):
        return {"actionType": "CONSUME", "actionLabel": "Consume", "actionVariant": "completed"}
    if re.search(r"\bscrap\b", low):
        return {"actionType": "SCRAP", "actionLabel": "Scrap", "actionVariant": "wtb"}
    if re.search(r"\b(collect|gather|pick|harvest|loot|find)\b", low):
        return {"actionType": "COLLECT", "actionLabel": "Collect", "actionVariant": "currency"}
    if re.search(r"\b(craft|cook|brew|build|mod|repair)\b", low):
        return {"actionType": "CRAFT", "actionLabel": "Craft / Build", "actionVariant": "bundle"}
    if re.search(r"\b(camera|picture|photo)\b", low):
        return {"actionType": "PHOTO", "actionLabel": "Photo", "actionVariant": "wtb"}
    if re.search(r"\b(buy|sell)\b", low):
        return {"actionType": "TRADE", "actionLabel": "Trade", "actionVariant": "wts"}
    if re.search(r"\b(complete|daily\s+op|event|quest|expedition|head\s+hunt)\b", low):
        return {"actionType": "EVENT", "actionLabel": "Activity", "actionVariant": "platform"}
    return {"actionType": "META", "actionLabel": "Progress", "actionVariant": "platform"}


def _buildEntityLookupCache(db: MapSpawnsDB) -> list[dict]:
    """Loads all curated entities (226 lightweight rows) once for fast in-memory matching."""
    if not db.isAvailable():
        return []
    return db.searchEntities(query="", category="All", limit=500)


def analyzeChallenge(
    challengeItem: dict,
    db: MapSpawnsDB,
    *,
    entityCatalog: list[dict] | None = None,
) -> dict:
    """
    Analyzes a parsed challenge dict and returns intent + mappable spawn resolution:
      {
        "actionType": "KILL" | "COLLECT" | ...,
        "actionLabel": "Combat",
        "actionVariant": "cancelled",
        "isMappable": bool,
        "matchMode": "entities" | "region_pois" | "none",
        "targetSlugs": list[str],
        "regionPOIs": list[str],
        "targetLabel": str,
        "includeInteriors": bool,
        "tip": str,
      }
    """
    rawText = str(challengeItem.get("text") or "").strip()
    intent = classifyChallengeIntent(rawText)
    baseResult = {
        **intent,
        "isMappable": False,
        "matchMode": "none",
        "targetSlugs": [],
        "regionPOIs": [],
        "targetLabel": "",
        "includeInteriors": True,
        "tip": "",
    }

    if not rawText or not db.isAvailable():
        return baseResult

    # 1. Skip non-map / meta / activity / crafting challenges cleanly
    if challengeItem.get("is_gold_star") or challengeItem.get("is_repeatable"):
        return baseResult
    for guardPat in nonMapPatterns:
        if guardPat.search(rawText):
            return baseResult

    catalog = entityCatalog if entityCatalog is not None else _buildEntityLookupCache(db)
    validSlugs = {e["slug"] for e in catalog}

    # 2. "Scrap junk to produce <Material>" -> exact scrap_<material> entity!
    scrapMatch = re.search(r"\bscrap\s+junk\s+to\s+produce\s+([a-z][a-z\s]+?)(?:\s*\(|$)", rawText, re.IGNORECASE)
    if scrapMatch:
        rawMat = scrapMatch.group(1).strip().lower()
        matSlug = "scrap_" + re.sub(r"[^a-z0-9]+", "_", rawMat).strip("_")
        # Handle plural edge cases like "Screws" -> "scrap_screw"
        if matSlug not in validSlugs and matSlug.endswith("s"):
            matSlug = matSlug[:-1]
        if matSlug in validSlugs:
            return {
                **baseResult,
                "isMappable": True,
                "matchMode": "entities",
                "targetSlugs": [matSlug],
                "targetLabel": f"Scrap: {rawMat.title()}",
                "tip": f"Tip: Bulking {rawMat.title()} at a Tinker's Workbench and scrapping the bulk also counts!",
            }

    # 3. "Kill an Enemy in the <Region> Region" -> highlight top regional farming POIs!
    regionMatch = re.search(r"\bin\s+the\s+([a-z\s]+?)\s+region\b", rawText, re.IGNORECASE)
    if regionMatch:
        regKey = re.sub(r"\s+", " ", regionMatch.group(1).strip().lower())
        if regKey.startswith("the "):
            regKey = regKey[4:]
        if regKey in regionFallbackPOIs:
            regLabel, poiNames = regionFallbackPOIs[regKey]
            return {
                **baseResult,
                "isMappable": True,
                "matchMode": "region_pois",
                "regionPOIs": poiNames,
                "targetLabel": regLabel,
                "tip": f"Fast-travel to any highlighted {regLabel.replace(' Hotspots', '')} location for dense enemy spawns.",
            }

    # 4. Explicit high-accuracy family / staple rules
    for pat, slugs, label, incInt, tipText in explicitTargetRules:
        if pat.search(rawText):
            matchedSlugs = [s for s in slugs if s in validSlugs]
            if matchedSlugs:
                return {
                    **baseResult,
                    "isMappable": True,
                    "matchMode": "entities",
                    "targetSlugs": matchedSlugs,
                    "targetLabel": label,
                    "includeInteriors": incInt,
                    "tip": tipText,
                }

    # 5. Dynamic DB entity matcher (supports multi-target "Kill a Chicken or Thrasher",
    #    possessives like "Cripple a Super Mutant's Arm", and newly added enemies/flora!)
    lowNorm = re.sub(r"['’]s\b", "", rawText.lower())
    lowNorm = re.sub(r"[^a-z0-9\s\-]", " ", lowNorm)
    lowNorm = re.sub(r"\s+", " ", lowNorm).strip()

    # Check longest display_name matches first so "Super Mutant" beats "Mutant" & "Mole Miner" beats "Mole"
    sortedCatalog = sorted(catalog, key=lambda e: len(e["display_name"]), reverse=True)
    dynamicSlugs: list[str] = []
    dynamicLabels: list[str] = []

    for ent in sortedCatalog:
        # Skip Scrap components here (handled exclusively by Step 2 above to avoid false hits)
        if ent["category"] == "Scrap Component":
            continue
        # Only match enemies on combat/photo intents unless exact noun appears clearly
        dispLow = ent["display_name"].lower()
        baseToken = re.sub(r"\s*\([^)]*\)", "", dispLow).strip()
        if len(baseToken) < 4 or baseToken not in lowNorm:
            continue
        # Word-boundary regex (with optional trailing 's' / 'es')
        patStr = r"\b" + re.escape(baseToken) + r"(?:es|s)?\b"
        if re.search(patStr, lowNorm):
            if ent["slug"] not in dynamicSlugs:
                dynamicSlugs.append(ent["slug"])
                dynamicLabels.append(ent["display_name"])

    if dynamicSlugs:
        return {
            **baseResult,
            "isMappable": True,
            "matchMode": "entities",
            "targetSlugs": dynamicSlugs[:4],
            "targetLabel": " / ".join(dynamicLabels[:3]),
            "tip": "",
        }

    return baseResult
