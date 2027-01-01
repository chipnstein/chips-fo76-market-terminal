"""
Pure-Python guide & Appalachia Map matcher for Fallout 76 Lifetime Challenges.

Extends `utils/challenge_detector.py` and `database/map_spawns_db.py` to support
permanent/lifetime challenges and nested sub-challenges (Tadpole & Possum Scout badges,
Combat weapon milestones, Collectibles, World/Appalachia/Burning Springs/Skyline Valley
discovery & scavenger hunts, Fishing, Survival, and Character progression).

Zero external dependencies; runs in <2 ms on Raspberry Pi 4.
"""

from __future__ import annotations

import re
from urllib.parse import quote_plus

from database.map_spawns_db import MapSpawnsDB
from utils.challenge_detector import (
    analyzeChallenge,
    classifyChallengeIntent,
    regionFallbackPOIs,
)


# Lifetime creature/item aliases that either use 3-letter names (Cat/Fox), alternate spacing
# (Radscorpion/Megasloth/Honeybeast/Radtoad), DB spelling differences (Opposum), or sub-variants.
# Format: (regexPattern, targetSlugs, displayLabel, includeInteriors, quickTip)
lifetimeEntityAliases: list[tuple[re.Pattern, list[str], str, bool, str]] = [
    (
        re.compile(r"\bcat\b", re.IGNORECASE),
        ["enemy_cat"],
        "Cat",
        True,
        "Murgle spawns reliably at the coffee shack north of Welch Station (Ash Heap), and cats also spawn near the billboard south of Top of the World.",
    ),
    (
        re.compile(r"\bfox(?:es)?\b", re.IGNORECASE),
        ["enemy_fox"],
        "Fox",
        True,
        "Big Fred's BBQ Shack (Savage Divide) reliably spawns 2-3 Foxes right out front.",
    ),
    (
        re.compile(r"\bopossums?\b", re.IGNORECASE),
        ["enemy_opposum"],
        "Opossum",
        True,
        "Flatwoods (behind the tavern) and Green Country Lodge spawn reliable Opossums.",
    ),
    (
        re.compile(r"\b(?:rad\s*scorpion|radscorpion)s?\b", re.IGNORECASE),
        ["enemy_rad_scorpion"],
        "Radscorpion",
        True,
        "Smith Farm (Toxic Valley) and Middle Mountain Pitstop spawn reliable Radscorpions.",
    ),
    (
        re.compile(r"\b(?:rad\s*toad|radtoad)s?\b", re.IGNORECASE),
        ["enemy_rad_toad"],
        "Radtoad",
        True,
        "Grafton (east river shore) and Path to Enlightenment / Fasnacht spawn plenty of Radtoads.",
    ),
    (
        re.compile(r"\b(?:mega\s*sloth|megasloth)s?\b", re.IGNORECASE),
        ["enemy_mega_sloth"],
        "Megasloth",
        True,
        "Check Tanagra Town, Treehouse Village, and Treetops in The Mire for Megasloth spawns.",
    ),
    (
        re.compile(r"\b(?:honey\s*beast|honeybeast)s?\b", re.IGNORECASE),
        ["enemy_honey_beast"],
        "Honey Beast",
        True,
        "The cave northeast of Freddy Fear's House of Scares always spawns 2 Honey Beasts.",
    ),
    (
        re.compile(r"\b(?:rad\s*ant|radant)s?\b", re.IGNORECASE),
        ["enemy_rad_ant"],
        "Rad Ant",
        True,
        "Thunder Mountain Power Plant Substation TM-02 and Lucky Hole Mine / Tea Time spawn Ants.",
    ),
    (
        re.compile(r"\b(?:rad\s*rat|radrat)s?\b", re.IGNORECASE),
        ["enemy_rad_rat"],
        "Rad Rat",
        True,
        "Check Charleston, Welch, and Abandoned Bog Town for Rad Rats.",
    ),
    (
        re.compile(r"\bmirelurk(?:\s+(?:crab|hunter|king|queen|spawn|hatchling))?s?\b", re.IGNORECASE),
        ["enemy_mirelurk"],
        "Mirelurk (Crab / Hunter / King / Queen)",
        True,
        "Ohio River Adventures, Spruce Knob Lake, Highland Marsh, and Wendigo Cave cover Mirelurk variants.",
    ),
    (
        re.compile(r"\bbrahmin\b", re.IGNORECASE),
        ["enemy_brahmin"],
        "Brahmin",
        True,
        "Flatwoods (3 near the church + 2 behind the tavern) and Wayward have safe, easy Brahmin to milk or photograph.",
    ),
    (
        re.compile(r"\bfrog(?:\s+habitat)?s?\b", re.IGNORECASE),
        ["enemy_frog"],
        "Frog",
        True,
        "The Whitespring Resort swimming pool reliably spawns 3-4 Frogs (capture one for Frog Habitat or photograph it).",
    ),
    (
        re.compile(r"\b(?:rabbit|squirrel)s?\b", re.IGNORECASE),
        ["enemy_rabbit", "enemy_squirrel"],
        "Rabbit / Squirrel",
        True,
        "The grassy hill just above The Whitespring Service Entrance spawns both Rabbits and Squirrels together.",
    ),
    (
        re.compile(r"\b(?:firefl(?:y|ies))\b", re.IGNORECASE),
        ["enemy_firefly"],
        "Firefly",
        True,
        "Landview Lighthouse (Path to Enlightenment) and Point Pleasant riverbanks spawn Fireflies.",
    ),
    (
        re.compile(r"\b(?:chicken|beaver)s?\b", re.IGNORECASE),
        ["enemy_chicken", "enemy_beaver"],
        "Chicken / Beaver",
        True,
        "Check riverbanks near Flatwoods / Vault 76 and the highlighted critter spots.",
    ),
    (
        re.compile(r"\bticks?\b", re.IGNORECASE),
        ["enemy_tick"],
        "Tick",
        True,
        "Moonshiner's Shack (south of Vault 76) and Gilman Lumber Mill reliably spawn Ticks.",
    ),
    (
        re.compile(r"\byao\s*guai\b", re.IGNORECASE),
        ["enemy_yao_guai"],
        "Yao Guai",
        True,
        "Dolly Sods Wilderness, Philippi Battlefield Cemetery, and Mountainside Bed & Breakfast have fixed Yao Guai spawns.",
    ),
    (
        re.compile(r"\bradstag\b", re.IGNORECASE),
        ["enemy_radstag"],
        "Radstag",
        True,
        "Colonel Kelly Monument and Graninger Farm spawn large Radstag herds.",
    ),
    (
        re.compile(r"\bdeathclaw\b", re.IGNORECASE),
        ["enemy_deathclaw"],
        "Deathclaw",
        True,
        "Deathclaw Island (Forest) and Hopewell Cave (Savage Divide) each have a guaranteed single Deathclaw.",
    ),
    (
        re.compile(r"\bgulper\b", re.IGNORECASE),
        ["enemy_gulper"],
        "Gulper",
        True,
        "Gulper Lagoon in The Mire has guaranteed Gulpers hanging from the trees.",
    ),
    (
        re.compile(r"\bangler\b", re.IGNORECASE),
        ["enemy_angler"],
        "Angler",
        True,
        "Gnarled Shallows in The Mire always spawns 3 Anglers.",
    ),
    (
        re.compile(r"\bfog\s*crawler\b", re.IGNORECASE),
        ["enemy_fog_crawler"],
        "Fog Crawler",
        True,
        "Carleton Mine area and Dabney Homestead / Pylon V-13 in Cranberry Bog spawn Fog Crawlers.",
    ),
    (
        re.compile(r"\b(?:feral\s+)?ghouls?\b", re.IGNORECASE),
        ["enemy_ghoul"],
        "Feral Ghoul",
        True,
        "The Whitespring Golf Club, Morgantown, and Charleston Capitol Building are packed with Ghouls.",
    ),
    (
        re.compile(r"\bscorched\b", re.IGNORECASE),
        ["enemy_scorched"],
        "Scorched",
        True,
        "Morgantown Airport, Poseidon Energy Plant, Helvetia, and Camden Park have dense Scorched groups.",
    ),
    (
        re.compile(r"\bsuper\s+mutants?\b", re.IGNORECASE),
        ["enemy_super_mutant"],
        "Super Mutant",
        True,
        "West Tek Research Center, Grafton Dam, and Huntersville are top Super Mutant farming locations.",
    ),
    (
        re.compile(r"\bmole\s+miners?\b", re.IGNORECASE),
        ["enemy_mole_miner"],
        "Mole Miner",
        True,
        "Blackwater Mine, Welch, and Monongah are dense Mole Miner spots.",
    ),
    (
        re.compile(r"\b(?:power\s+armor\s+chassis|power\s+armor\s+frame)\b", re.IGNORECASE),
        ["power_armor_chassis"],
        "Power Armor Chassis",
        True,
        "Check highlighted Power Armor spawn frames around Watoga, Morgantown Trainyard, and Blackwater Mine.",
    ),
    (
        re.compile(r"\b(?:raw\s+)?(cobalt|crimson|fluorescent|violet|yellowcake)\s+flux\b", re.IGNORECASE),
        ["flux_cobalt", "flux_crimson", "flux_fluorescent", "flux_violet", "flux_yellowcake"],
        "Nuked Flora / Raw Flux",
        False,
        "Equip Green Thumb (2x yield) when harvesting Nuked Flora inside a Blast Zone.",
    ),
]

# Ore / resource keyword matching for Survival & World mining challenges
oreKeywordToSlug: dict[str, tuple[str, str]] = {
    "iron": ("ore_vein_iron", "Iron Ore Vein"),
    "copper": ("ore_vein_copper", "Copper Ore Vein"),
    "aluminum": ("ore_vein_aluminum", "Aluminum Ore Vein"),
    "lead": ("ore_vein_lead", "Lead Ore Vein"),
    "coal": ("ore_vein_coal", "Coal Ore Vein"),
    "silver": ("ore_vein_silver", "Silver Ore Vein"),
    "gold": ("ore_vein_gold", "Gold Ore Vein"),
    "titanium": ("ore_vein_titanium", "Titanium Ore Vein"),
    "crystal": ("ore_vein_crystal", "Crystal Ore Vein"),
    "ultracite": ("resource_ultracite_vein", "Ultracite Vein"),
    "uranium": ("ore_vein_uranium", "Uranium Ore Vein"),
}

# Known POI shorthand aliases used in Fallout 76 challenge text -> exact DB location labels
poiTextAliases: dict[str, str] = {
    "hocking hills station": "Hocking Hills Train Station",
    "rust kingdom": "The Rust Kingdom",
    "whitespring": "The Whitespring Resort",
    "whitespring resort": "The Whitespring Resort",
    "whitespring golf club": "The Whitespring Golf Club",
    "west tek": "West Tek Research Center",
    "pioneer scout camp": "Pioneer Scout Camp",
    "camp adams": "Camp Adams",
}

# High-value POI pins for special lifetime challenge intents
specialPOIRules: list[tuple[re.Pattern, list[str], str, str]] = [
    (
        re.compile(r"\bknowledge\s+exam\b|\bexam\s+terminal\b", re.IGNORECASE),
        ["Pioneer Scout Camp", "Camp Adams"],
        "Pioneer Scout Exam Terminals",
        "Use the Pioneer Scout Exam Terminals inside the main cabin at Pioneer Scout Camp (Toxic Valley) or Camp Adams (Forest).",
    ),
    (
        re.compile(r"\bscorchbeast\b", re.IGNORECASE),
        ["Fissure Site Prime", "Drop Site V9", "Forward Station Delta"],
        "Scorchbeast Fissure Sites",
        "Check Fissure Sites across Cranberry Bog or join Scorched Earth for guaranteed Scorchbeasts.",
    ),
    (
        re.compile(r"\b(?:expedition|atlantic\s+city|the\s+pitt)\b", re.IGNORECASE),
        ["The Whitespring Refuge"],
        "The Whitespring Refuge (Vertibird)",
        "Launch Expeditions directly from the Map (or speak to Lennox at The Whitespring Refuge).",
    ),
    (
        re.compile(r"\b(?:nuke|nuclear\s+silo|launch\s+a\s+nuke)\b", re.IGNORECASE),
        ["Site Alpha", "Site Bravo", "Site Charlie"],
        "Nuclear Missile Silos (Alpha / Bravo / Charlie)",
        "Check live weekly Nuke Codes in the Terminal76 top header before entering Site Alpha, Bravo, or Charlie.",
    ),
]


def loadPOICatalog(db: MapSpawnsDB) -> list[dict]:
    """Loads all curated POIs (463 rows) sorted longest-label-first for accurate substring matching."""
    if not db.isAvailable():
        return []
    locs = db.searchLocations(query="", limit=1000)
    locs.sort(key=lambda r: len(str(r.get("label") or "")), reverse=True)
    return locs


_poiIndexCache: dict[int, tuple[dict[str, dict], list[tuple[int, tuple[str, ...], dict]]]] = {}


def _getPOIIndex(poiCatalog: list[dict]) -> tuple[dict[str, dict], list[tuple[int, tuple[str, ...], dict]]]:
    """Pre-computes lowercase POI lookup map & variant tuples once per catalog list."""
    cacheID = id(poiCatalog)
    cached = _poiIndexCache.get(cacheID)
    if cached is not None:
        return cached

    byLabelLow: dict[str, dict] = {}
    matchEntries: list[tuple[int, tuple[str, ...], dict]] = []
    for loc in poiCatalog:
        labelLow = str(loc.get("label") or "").strip().lower()
        if not labelLow:
            continue
        byLabelLow[labelLow] = loc
        if len(labelLow) < 5:
            continue
        variants = (labelLow, labelLow[4:]) if (labelLow.startswith("the ") and len(labelLow) > 8) else (labelLow,)
        matchEntries.append((int(loc["id"]), variants, loc))

    if len(_poiIndexCache) >= 8:
        _poiIndexCache.clear()
    _poiIndexCache[cacheID] = (byLabelLow, matchEntries)
    return byLabelLow, matchEntries


def matchPOIsInText(rawText: str, poiCatalog: list[dict]) -> list[dict]:
    """
    Finds exact Appalachia POIs referenced inside a challenge or sub-challenge description
    (e.g., 'Discover Fort Steuben', 'At the hungry dinosaur at Dino Peaks Mini Golf').
    """
    textNorm = " ".join(str(rawText or "").strip().lower().split())
    if not textNorm or not poiCatalog:
        return []

    byLabelLow, matchEntries = _getPOIIndex(poiCatalog)
    matched: list[dict] = []
    seenIDs: set[int] = set()

    # 1. Check explicit shorthand aliases first (e.g., "Hocking Hills Station" -> "Hocking Hills Train Station")
    for aliasLow, canonicalLabel in poiTextAliases.items():
        if aliasLow not in textNorm:
            continue
        if re.search(r"\b" + re.escape(aliasLow) + r"\b", textNorm):
            loc = byLabelLow.get(canonicalLabel.lower())
            if loc and int(loc["id"]) not in seenIDs:
                seenIDs.add(int(loc["id"]))
                matched.append(loc)

    # 2. Match full POI names longest-first with word boundaries (fast substring pre-check avoids ~500 regexes/call)
    for locID, variants, loc in matchEntries:
        for variant in variants:
            if variant not in textNorm:
                continue
            if re.search(r"\b" + re.escape(variant) + r"\b", textNorm):
                if locID not in seenIDs:
                    seenIDs.add(locID)
                    matched.append(loc)
                break
        if len(matched) >= 6:
            break

    return matched


def buildWikiSearchURL(challengeText: str) -> str:
    """Returns a direct fallout.wiki search URL for any challenge or Scout badge."""
    cleanQ = str(challengeText or "").strip()
    if not cleanQ:
        return "https://fallout.wiki/wiki/Fallout_76_challenges"
    return f"https://fallout.wiki/wiki/Special:Search?search={quote_plus(cleanQ)}"


def classifyLifetimeIntent(rawText: str, categoryName: str = "") -> dict:
    """Extends base intent classification with lifetime-specific badges (Exam, Explore, Fishing)."""
    low = str(rawText or "").strip().lower()
    catLow = str(categoryName or "").strip().lower()

    if re.search(r"\bknowledge\s+exam\b|\bexam\s+terminal\b", low):
        return {"actionType": "EXAM", "actionLabel": "Scout Exam", "actionVariant": "bundle"}
    if re.search(r"\b(?:discover|explore|visit)\b|^at\s+the\b", low):
        return {"actionType": "DISCOVER", "actionLabel": "Explore", "actionVariant": "wts"}
    if catLow == "fishing" or re.search(r"\b(?:catch|fish|axolotl|lunker|fishing\s+rod|reel)\b", low):
        return {"actionType": "FISHING", "actionLabel": "Fishing", "actionVariant": "platform"}
    return classifyChallengeIntent(rawText)


def _buildActionableSteps(
    rawText: str,
    categoryName: str,
    intent: dict,
    matchedPOIs: list[dict],
    targetLabel: str,
    baseTip: str,
    hasSubChallenges: bool = False,
) -> list[str]:
    """Produces 1-3 concrete, concise steps to help players finish a lifetime challenge."""
    steps: list[str] = []
    low = str(rawText or "").strip().lower()
    catLow = str(categoryName or "").strip().lower()

    # 1. Camera photo steps (very common in Tadpole / Possum / World)
    if intent["actionType"] == "PHOTO" or "camera picture" in low:
        steps.append(
            "Equip the ProSnap Deluxe Camera as a weapon (Photo Mode does NOT count) and wait for the target name to appear in the top-right viewfinder box."
        )
        if targetLabel:
            steps.append(
                f"Click Show on Map to locate {targetLabel} spawns. Note: dead creature corpses still count for most creature photo challenges."
            )
        if baseTip:
            steps.append(baseTip)
        return steps[:3]

    # 2. Pioneer Scout exam terminal steps
    if intent["actionType"] == "EXAM":
        steps.append(
            "Fast-travel to Pioneer Scout Camp (Toxic Valley) or Camp Adams (Forest) and interact with an Exam Terminal inside the main lodge."
        )
        steps.append(
            "Answer all 5 multiple-choice questions correctly (you can retry immediately if you miss one, or check Fallout Wiki for answers)."
        )
        return steps

    # 3. Tadpole / Possum parent badge overview
    if re.match(r"^(tadpole|possum)\s*:", low) and hasSubChallenges:
        badgeTier = "Tadpole" if low.startswith("tadpole") else "Possum"
        steps.append(
            f"Expand the sub-challenge checklist below to track each requirement for this {badgeTier} Badge and click Show on Map on individual targets."
        )
        steps.append(
            f"Redeem earned {badgeTier} Badges at the Pioneer Scout vending machines at Pioneer Scout Camp (Toxic Valley)."
        )
        return steps

    # 4. Frog Habitat special step
    if "frog habitat" in low:
        steps.append("Catch a live Frog (guaranteed spawns around The Whitespring Resort swimming pool).")
        steps.append("Craft a Captured Frog / Frog Jar at a Chemistry Station (requires 1 Frog + Glass), then build the Frog Habitat under Floor Decor in your C.A.M.P.")
        return steps

    # 5. Milk Brahmin
    if "milk brahmin" in low:
        steps.append("Visit Flatwoods (3 Brahmin near the church + 2 behind the tavern) or Wayward, crouch, and interact to milk.")
        steps.append("If a Brahmin kicks or is dry, server-hop or visit another herd (equipping a camp Brahmin Pen gives an extra try).")
        return steps

    # 6. Collectibles (Magazines / Bobbleheads / Holotapes)
    if re.search(r"\b(magazine|bobblehead|holotape|grognak|astoundingly|live\s*&\s*love|backwoodsman|guns\s+and\s+bullets|tales\s+from|tesla\s+science|tumblers|u\.s\.\s+covert|unstoppables)\b", low):
        steps.append("Items must be picked up from world spawns (buying from player vendors or trading does not count toward Collect challenges).")
        if "bobblehead" in low:
            steps.append("Equip Percepti-bobble (Perception) for directional audio cues and check the highlighted spawn clusters on the map.")
        else:
            steps.append("Equip Pannapictagraphist (Perception) for directional audio cues and run the dense clusters shown on the map.")
        return steps

    # 7. Combat weapon-type kill milestones (e.g. "Kill Robots with a Revolver / Black Powder / Improvised")
    if catLow == "combat" or (intent["actionType"] == "KILL" and re.search(r"\bwith\s+(?:a|an)\b", low)):
        if "robot" in low:
            steps.append("Farm Watoga (high density after Mayor for a Day, or Whitespring Mall / Vault-Tec Agricultural Research Center for easy low-level bots).")
        elif targetLabel:
            steps.append(f"Use Show on Map to hit the densest {targetLabel} clusters for fast kill counts.")
        if re.search(r"\bwith\s+(?:a|an)\b", low):
            steps.append("Tip: Throwing grenades (like Nuka-Grenades) while holding the required weapon type in your hands counts toward weapon kill challenges.")
        if baseTip and baseTip not in steps:
            steps.append(baseTip)
        return steps[:3]

    # 8. Discover / Scavenger Hunt POI challenges (Burning Springs, Skyline Valley, Appalachia)
    if matchedPOIs:
        poiNames = ", ".join(p["label"] for p in matchedPOIs[:3])
        if low.startswith("discover "):
            steps.append(f"Fast-travel nearby and walk up to {poiNames} (pinned on the map) until the location banner triggers.")
        elif low.startswith("at the "):
            steps.append(f"Head to {poiNames} (pinned on the map) and search the landmark described in the clue.")
        else:
            steps.append(f"Head to {poiNames} (pinned on the map) to complete this objective.")
        if baseTip and baseTip not in steps:
            steps.append(baseTip)
        return steps[:3]

    # 9. Fishing challenges
    if intent["actionType"] == "FISHING":
        steps.append("Equip your Fishing Rod at a deep-water shoreline in the matching region; match weather (Clear / Rain / Radstorm) and bait tier for rarer catches.")
        if baseTip:
            steps.append(baseTip)
        return steps[:3]

    # 10. Diseases / Survival
    if "disease" in low:
        steps.append("Remove Starched Genes / Vaccinated / Disease Cure effects and let diseased creatures (Ghouls, Mirelurk Hatchlings, Radroaches) or dirty water/food infect you.")
        steps.append("Only one disease can be caught per server session cooldown; server-hop after catching one to reset the infection cooldown.")
        return steps

    # 11. Learn Weapon / Armor Plans (count-based challenge; game does not list specific plans)
    if re.search(r"\blearn\s+(?:weapon|armor)\s+plans?\b", low):
        kindLabel = "Weapon" if "weapon" in low else "Armor"
        steps.append(
            f"Fallout 76 tracks this as a total counter (76 {kindLabel} plans) and does not expose a per-plan sub-checklist."
        )
        steps.append(
            f"Fastest way to finish: sweep all faction robot vendors inside The Whitespring Mall (Raider, Responder, BoS, Free States, Enclave) plus Minerva & Gold Bullion vendors for unlearned {kindLabel.lower()} plans."
        )
        return steps

    # 12. Ore / Smelting
    if re.search(r"\b(?:ore|smelt|mine)\b", low) and targetLabel:
        steps.append("Equip Excavator Power Armor torso + arms for 4x ore yield per vein, then smelt at any Chemistry Station with Acid.")
        steps.append(f"Click Show on Map to inspect {targetLabel} locations.")
        return steps

    # 12. Default helpful tip + map hint
    if baseTip:
        steps.append(baseTip)
    elif targetLabel:
        steps.append(f"Click Show on Map to highlight the best {targetLabel} locations across Appalachia.")
    elif hasSubChallenges:
        steps.append("Expand the sub-challenges below to view individual targets, steps, and map locations.")
    else:
        steps.append("Use the Fallout Wiki link for full spawn tables, quest prerequisites, and community tips.")

    return steps[:3]


# In-memory memoization cache for static lifetime challenge/sub-challenge analysis
# (~1,200 unique strings in the entire game; eliminates repeat CPU work across reruns on Pi 4)
_lifetimeAnalysisCache: dict[tuple[str, str, bool, bool], dict] = {}


def analyzeLifetimeChallenge(
    challengeItem: dict,
    db: MapSpawnsDB,
    *,
    categoryName: str = "",
    entityCatalog: list[dict] | None = None,
    poiCatalog: list[dict] | None = None,
) -> dict:
    """
    Analyzes a lifetime challenge OR sub-challenge dict and returns:
      - intent badge metadata (actionType, actionLabel, actionVariant)
      - actionable steps list (1-3 concise tips)
      - map pin resolution (isMappable, matchMode: entities|pois|region_pois|none, targetSlugs, poiLabels, regionPOIs)
      - fallout.wiki search URL
    """
    rawText = str(challengeItem.get("text") or "").strip()
    hasSubs = bool(challengeItem.get("sub_challenges"))
    dbReady = bool(entityCatalog is not None or poiCatalog is not None or db.isAvailable())
    cacheKey = (rawText, str(categoryName or ""), hasSubs, dbReady)
    cachedRes = _lifetimeAnalysisCache.get(cacheKey)
    if cachedRes is not None:
        return cachedRes

    intent = classifyLifetimeIntent(rawText, categoryName)
    wikiURL = buildWikiSearchURL(rawText)

    result = {
        **intent,
        "isMappable": False,
        "matchMode": "none",
        "targetSlugs": [],
        "poiLabels": [],
        "regionPOIs": [],
        "targetLabel": "",
        "includeInteriors": True,
        "tip": "",
        "steps": [],
        "wikiURL": wikiURL,
    }

    if not rawText:
        return result

    catalog = entityCatalog if entityCatalog is not None else (db.searchEntities(limit=500) if db.isAvailable() else [])
    validSlugs = {e["slug"] for e in catalog}
    pois = poiCatalog if poiCatalog is not None else loadPOICatalog(db)
    poiByLabelLow = _getPOIIndex(pois)[0] if pois else {}

    matchedPOIs: list[dict] = []

    # 1. Special lifetime POI rules (Exam Terminals, Nuclear Silos, Scorchbeast Fissures, Expeditions)
    for pat, poiNames, label, tipText in specialPOIRules:
        if pat.search(rawText):
            resolvedPOIs = [
                loc
                for name in poiNames
                if (loc := (poiByLabelLow.get(name.lower()) if poiByLabelLow else db.getLocationByLabel(name)))
            ]
            if resolvedPOIs:
                result.update(
                    {
                        "isMappable": True,
                        "matchMode": "pois",
                        "poiLabels": [p["label"] for p in resolvedPOIs],
                        "targetLabel": label,
                        "tip": tipText,
                    }
                )
                matchedPOIs = resolvedPOIs
                break

    # 2. Direct POI mention in challenge text (Discover X, At the ... at X, Visit X)
    if not result["isMappable"] and pois:
        directPOIs = matchPOIsInText(rawText, pois)
        if directPOIs:
            matchedPOIs = directPOIs
            result.update(
                {
                    "isMappable": True,
                    "matchMode": "pois",
                    "poiLabels": [p["label"] for p in directPOIs],
                    "targetLabel": " / ".join(p["label"] for p in directPOIs[:2]),
                }
            )

    # 3. Lifetime creature/item alias rules (Cat, Fox, Opossum, Radscorpion, Brahmin, Frog, etc.)
    if not result["isMappable"] and validSlugs:
        for pat, slugs, label, incInt, tipText in lifetimeEntityAliases:
            if pat.search(rawText):
                goodSlugs = [s for s in slugs if s in validSlugs]
                if goodSlugs:
                    result.update(
                        {
                            "isMappable": True,
                            "matchMode": "entities",
                            "targetSlugs": goodSlugs,
                            "targetLabel": label,
                            "includeInteriors": incInt,
                            "tip": tipText,
                        }
                    )
                    break

    # 4. Ore / Resource veins for mining/smelting challenges
    if not result["isMappable"] and validSlugs and re.search(r"\b(?:ore|vein|mine|smelt|collect)\b", rawText, re.IGNORECASE):
        lowText = rawText.lower()
        for kw, (slug, label) in oreKeywordToSlug.items():
            if re.search(r"\b" + re.escape(kw) + r"\b", lowText) and slug in validSlugs:
                result.update(
                    {
                        "isMappable": True,
                        "matchMode": "entities",
                        "targetSlugs": [slug],
                        "targetLabel": label,
                        "includeInteriors": True,
                    }
                )
                break

    # 5. Fallback to existing pure-Python challenge_detector (covers all 226 entities, 35 scrap types, enemy families & regions)
    if not result["isMappable"] and db.isAvailable():
        baseAnalysis = analyzeChallenge(challengeItem, db, entityCatalog=catalog)
        if baseAnalysis.get("isMappable"):
            result.update(
                {
                    "isMappable": True,
                    "matchMode": baseAnalysis["matchMode"],
                    "targetSlugs": list(baseAnalysis.get("targetSlugs") or []),
                    "regionPOIs": list(baseAnalysis.get("regionPOIs") or []),
                    "targetLabel": str(baseAnalysis.get("targetLabel") or ""),
                    "includeInteriors": bool(baseAnalysis.get("includeInteriors", True)),
                    "tip": str(baseAnalysis.get("tip") or ""),
                }
            )

    # 6. Region fallback when a challenge mentions a region directly (e.g., "Catch Fish in the Ash Heap", "Complete Events in Skyline Valley")
    if not result["isMappable"] and db.isAvailable():
        lowText = rawText.lower()
        for regKey, (regLabel, regPOIs) in regionFallbackPOIs.items():
            if re.search(r"\b" + re.escape(regKey) + r"\b", lowText):
                result.update(
                    {
                        "isMappable": True,
                        "matchMode": "region_pois",
                        "regionPOIs": regPOIs,
                        "targetLabel": regLabel,
                        "tip": f"Highlighted top landmarks across {regLabel.replace(' Hotspots', '')}.",
                    }
                )
                break

    result["steps"] = _buildActionableSteps(
        rawText=rawText,
        categoryName=categoryName,
        intent=intent,
        matchedPOIs=matchedPOIs,
        targetLabel=result["targetLabel"],
        baseTip=result["tip"],
        hasSubChallenges=hasSubs,
    )
    if len(_lifetimeAnalysisCache) >= 4000:
        _lifetimeAnalysisCache.clear()
    _lifetimeAnalysisCache[cacheKey] = result
    return result


def resolveLifetimeMarkersAndTopSpots(
    guide: dict,
    db: MapSpawnsDB,
    themeTokens: dict,
) -> tuple[list[dict], list[dict]]:
    """
    Converts an `analyzeLifetimeChallenge()` guide into Leaflet markers + Top Farming Spots
    ready for `dashboard/map_component.py:renderAppalachiaMap(...)`.
    """
    if not guide.get("isMappable") or not db.isAvailable():
        return [], []

    markers: list[dict] = []
    topSpots: list[dict] = []
    matchMode = guide.get("matchMode")

    if matchMode in ("pois", "region_pois"):
        labelsList = guide.get("poiLabels") if matchMode == "pois" else guide.get("regionPOIs")
        badgeLabel = "LOCATION" if matchMode == "pois" else "HOTSPOT"
        catLabel = "Landmark / POI" if matchMode == "pois" else "Region Hotspot"
        for poiName in labelsList or []:
            loc = db.getLocationByLabel(poiName)
            if not loc:
                continue
            markers.append(
                {
                    "id": f"lpoi_{loc['id']}",
                    "label": loc["label"],
                    "pixelX": float(loc["pixel_x"]),
                    "pixelY": float(loc["pixel_y"]),
                    "count": 10,
                    "radiusPx": 24,
                    "category": catLabel,
                    "subtitle": f"{guide.get('targetLabel') or loc['label']} • Fast-travel landmark",
                    "badge": badgeLabel,
                    "color": themeTokens["accent"],
                }
            )
            topSpots.append(
                {
                    "id": f"lpoi_{loc['id']}",
                    "title": loc["label"],
                    "detail": guide.get("tip") or "Click to zoom directly to this location",
                    "pixelX": float(loc["pixel_x"]),
                    "pixelY": float(loc["pixel_y"]),
                    "isInterior": False,
                }
            )
        return markers, topSpots[:6]

    entRows = db.getEntitiesBySlugs(guide.get("targetSlugs") or [])
    if not entRows:
        return [], []

    entIDs = [int(e["id"]) for e in entRows]
    clusters = db.getClustersForEntities(
        entIDs,
        guaranteedOnly=False,
        includeInteriors=bool(guide.get("includeInteriors", True)),
        maxClusters=80,
    )

    for c in clusters:
        isInt = bool(c.get("is_interior"))
        spawnCnt = int(c.get("spawn_count") or 1)
        guarCnt = int(c.get("guaranteed_count") or 0)
        maxChance = float(c.get("max_chance") or 1.0)
        poiLabel = str(c.get("nearest_poi") or c.get("space_name") or "Appalachia")
        entName = str(c.get("entity_name") or guide.get("targetLabel") or "")
        entCat = str(c.get("entity_category") or "")

        unitTxt = (
            f"~{spawnCnt:,} scrap yield"
            if entCat == "Scrap Component"
            else f"{spawnCnt:,} {'spawn' if spawnCnt == 1 else 'spawns'}"
        )
        chanceTxt = f"{guarCnt:,} guaranteed" if guarCnt > 0 else f"Up to {int(round(maxChance * 100))}% chance"
        locTxt = f"Interior ({c['space_name']})" if isInt else f"Near {poiLabel}"

        markers.append(
            {
                "id": f"lcl_{c['id']}",
                "label": poiLabel,
                "pixelX": float(c["pixel_x"]),
                "pixelY": float(c["pixel_y"]),
                "count": spawnCnt,
                "category": "Minerva Camp" if isInt else entCat,
                "subtitle": f"{entName}: {unitTxt} ({chanceTxt}) • {locTxt}",
                "badge": "INTERIOR" if isInt else ("GUARANTEED" if guarCnt > 0 else "CHANCE"),
                "color": themeTokens["wtsColor"] if isInt else themeTokens["accent"],
            }
        )

    for c in clusters[:6]:
        isInt = bool(c.get("is_interior"))
        spawnCnt = int(c.get("spawn_count") or 1)
        guarCnt = int(c.get("guaranteed_count") or 0)
        maxChance = float(c.get("max_chance") or 1.0)
        titleStr = str(c.get("space_name") if isInt else (c.get("nearest_poi") or "Appalachia"))
        if isInt and c.get("nearest_poi"):
            titleStr = f"{c['space_name']} (via {c['nearest_poi']})"
        detailStr = (
            f"{spawnCnt:,} spawns ({guarCnt:,} guaranteed)"
            if guarCnt > 0
            else f"{spawnCnt:,} spawns (up to {int(round(maxChance * 100))}% chance)"
        )
        topSpots.append(
            {
                "id": f"lcl_{c['id']}",
                "title": titleStr,
                "detail": detailStr,
                "pixelX": float(c["pixel_x"]),
                "pixelY": float(c["pixel_y"]),
                "isInterior": isInt,
            }
        )

    return markers, topSpots
