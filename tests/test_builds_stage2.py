"""
Stage 2 verification suite for Terminal76.trade Builds Mechanics & Synergy Rules.

Checks:
1. All live admin overrides in `data/builds_overrides.json` overlay cleanly via `BuildsDB`.
2. Patch 72 elemental weapon mods (`Pyro-Technician's`, `Cryologist's`, `Poisoner's`, `Icemen's`)
   exist in `data/builds_mechanics.db` with `weaponScope == "all"`.
3. Every perk, legendary perk, legendary mod, weapon, armor/PA set, underarmor style,
   backpack mod, mutation, consumable, and benchmark fixture key referenced inside
   `data/builds_synergy_rules.json` resolves cleanly against `data/builds_mechanics.db`.
"""

from __future__ import annotations

import json
from pathlib import Path
import sys


rootDir = Path(__file__).resolve().parent.parent
if str(rootDir) not in sys.path:
    sys.path.insert(0, str(rootDir))

from database.builds_db import BuildsDB, defaultBuildsOverridesPath


synergyRulesPath = rootDir / "data" / "builds_synergy_rules.json"


def runStage2Checks() -> int:
    db = BuildsDB()
    assert db.isAvailable(), "data/builds_mechanics.db is missing; run collectors/sync_builds_db.py first."

    perks = {p["perkKey"]: p for p in db.listPerks(includeGhoul=True)}
    legPerks = {lp["legPerkKey"]: lp for lp in db.listLegendaryPerks(includeGhoul=True)}
    legMods = {m["modKey"]: m for m in db.listLegendaryMods()}
    weapons = {w["weaponKey"]: w for w in db.listWeapons()}
    armorSets = {a["setKey"]: a for a in db.listArmorSets()}
    normalMods = db.listNormalMods()
    mutations = {m["mutationKey"]: m for m in db.listMutations()}
    consumables = {c["itemKey"]: c for c in db.listConsumables()}

    uaStyleNames = {m["name"] for m in normalMods if m["modCategory"] == "underarmor_style"}
    bpModNames = {m["name"] for m in normalMods if m["modCategory"] == "backpack_mod"}

    errors: list[str] = []

    # 1. Verify live overrides applied cleanly
    overridesRaw = json.loads(defaultBuildsOverridesPath.read_text(encoding="utf-8"))
    for modKey in overridesRaw.get("legendary_mods", {}):
        if modKey not in legMods:
            errors.append(f"Override target missing in DB: legendary_mods.{modKey}")
        elif not legMods[modKey].get("hasOverride"):
            errors.append(f"Override did not apply to legendary_mods.{modKey}")

    # Spot-check live Patch 72 override values
    bolstPA = legMods.get("power_armor_1star_bolstering", {})
    if "10% Damage Reduction" not in bolstPA.get("description", ""):
        errors.append("Bolstering PA override missing '10% Damage Reduction'.")

    mutArm = legMods.get("armor_1star_mutants", {})
    if "5% Damage Reduction" not in mutArm.get("description", ""):
        errors.append("Mutant's armor override missing '5% Damage Reduction'.")

    elemArm = legMods.get("armor_2star_elementalist", {})
    if "+25" not in elemArm.get("description", ""):
        errors.append("Elementalist armor override missing '+25'.")

    for elemKey in (
        "weapon_2star_pyro_technicians",
        "weapon_2star_cryologists",
        "weapon_2star_poisoners",
        "weapon_4star_icemens",
    ):
        row = legMods.get(elemKey)
        if not row:
            errors.append(f"Patch 72 elemental weapon mod missing: {elemKey}")
        elif row.get("weaponScope") != "all":
            errors.append(f"Expected weaponScope='all' for {elemKey}, got {row.get('weaponScope')!r}")

    # 2. Validate every key in data/builds_synergy_rules.json
    rules = json.loads(synergyRulesPath.read_text(encoding="utf-8"))

    def checkPerk(perkKey: str, rank: int | None, ctx: str) -> None:
        if perkKey not in perks:
            errors.append(f"[{ctx}] Unknown perkKey: {perkKey}")
            return
        if rank is not None and rank > perks[perkKey]["maxRank"]:
            errors.append(f"[{ctx}] Rank {rank} exceeds maxRank {perks[perkKey]['maxRank']} for {perkKey}")

    def checkLegPerk(lpKey: str, ctx: str) -> None:
        if lpKey not in legPerks:
            errors.append(f"[{ctx}] Unknown legPerkKey: {lpKey}")

    def checkLegMod(mKey: str, ctx: str) -> None:
        if mKey not in legMods:
            errors.append(f"[{ctx}] Unknown modKey: {mKey}")

    # Race profiles
    for rKey, prof in rules.get("raceProfiles", {}).items():
        for pKey in prof.get("blockedPerks", []):
            if pKey not in perks and pKey not in legPerks:
                errors.append(f"[raceProfiles.{rKey}.blockedPerks] Unknown key: {pKey}")
        for lpKey in prof.get("blockedLegendaryPerks", []):
            checkLegPerk(lpKey, f"raceProfiles.{rKey}.blockedLegendaryPerks")
        for mKey in prof.get("blockedLegendaryMods", []) + prof.get("preferredArmor1Star", []) + prof.get("preferredPA1Star", []):
            checkLegMod(mKey, f"raceProfiles.{rKey}")
        for entry in prof.get("coreRacePerks", []):
            checkPerk(entry["perkKey"], entry.get("rank"), f"raceProfiles.{rKey}.coreRacePerks")
            if not prof.get("allowGhoulPerks") and entry["perkKey"] in perks and perks[entry["perkKey"]]["isGhoulOnly"]:
                errors.append(f"[raceProfiles.{rKey}] Ghoul-only perk placed in human profile: {entry['perkKey']}")
        for muKey in prof.get("preferredMutations", []):
            if muKey not in mutations:
                errors.append(f"[raceProfiles.{rKey}] Unknown mutationKey: {muKey}")
        for cKey in prof.get("sustainConsumables", []):
            if cKey not in consumables:
                errors.append(f"[raceProfiles.{rKey}] Unknown consumable itemKey: {cKey}")

    # Combat engines
    for engKey, eng in rules.get("combatEngines", {}).items():
        for lpKey in eng.get("legendaryPerks", []):
            checkLegPerk(lpKey, f"combatEngines.{engKey}")
        for slotDictKey in ("weaponMods", "armorMods", "paMods"):
            for _star, modList in eng.get(slotDictKey, {}).items():
                for mKey in modList:
                    checkLegMod(mKey, f"combatEngines.{engKey}.{slotDictKey}")
        for entry in eng.get("perks", []):
            checkPerk(entry["perkKey"], entry.get("rank"), f"combatEngines.{engKey}")

    # QoL anchors
    for entry in rules.get("qolAnchors", {}).get("universal", []):
        checkPerk(entry["perkKey"], entry.get("rank"), "qolAnchors.universal")
    for dmgType, entry in rules.get("qolAnchors", {}).get("ammoWeightByDamageType", {}).items():
        checkPerk(entry["perkKey"], entry.get("rank"), f"qolAnchors.ammoWeight.{dmgType}")

    # Category defaults & signature weapons
    knownEngines = set(rules.get("combatEngines", {}).keys())
    for catKey, cfg in rules.get("categoryDefaults", {}).items():
        for engName in cfg.get("engines", []) + cfg.get("optionalEngines", []):
            if engName not in knownEngines:
                errors.append(f"[categoryDefaults.{catKey}] Unknown engine: {engName}")
        for _star, modList in cfg.get("weaponMods", {}).items():
            for mKey in modList:
                checkLegMod(mKey, f"categoryDefaults.{catKey}")

    for wKey, cfg in rules.get("signatureWeapons", {}).items():
        if wKey not in weapons:
            errors.append(f"[signatureWeapons] Unknown weaponKey: {wKey}")
        for engName in cfg.get("engines", []):
            if engName not in knownEngines:
                errors.append(f"[signatureWeapons.{wKey}] Unknown engine: {engName}")
        if cfg.get("ammoPerk"):
            checkPerk(cfg["ammoPerk"], None, f"signatureWeapons.{wKey}.ammoPerk")
        for _star, modList in cfg.get("weaponMods", {}).items():
            for mKey in modList:
                checkLegMod(mKey, f"signatureWeapons.{wKey}")

    # Armor & PA rankings
    for clsName, groupDict in rules.get("armorRankings", {}).items():
        for roleKey, cfg in groupDict.items():
            for setKey in cfg.get("bisOrder", []):
                if setKey not in armorSets:
                    errors.append(f"[armorRankings.{clsName}.{roleKey}] Unknown setKey: {setKey}")
            for baseSetKey, swapObj in cfg.get("chestSwapNotes", {}).items():
                if baseSetKey not in armorSets:
                    errors.append(f"[armorRankings.{clsName}.{roleKey}.chestSwapNotes] Unknown baseSetKey: {baseSetKey}")
                if swapObj.get("uniqueSetKey") not in armorSets:
                    errors.append(f"[armorRankings.{clsName}.{roleKey}.chestSwapNotes] Unknown uniqueSetKey: {swapObj.get('uniqueSetKey')}")
            for starField in ("default2Star", "default3Star", "default4Star"):
                for mKey in cfg.get(starField, []):
                    checkLegMod(mKey, f"armorRankings.{clsName}.{roleKey}.{starField}")

    # Underarmor styles & Backpack mods
    for sKey, cfg in rules.get("underarmorAndBackpack", {}).get("styles", {}).items():
        if cfg["styleName"] not in uaStyleNames:
            errors.append(f"[underarmor.styles.{sKey}] Unknown styleName: {cfg['styleName']}")
    for bKey, cfg in rules.get("underarmorAndBackpack", {}).get("backpacks", {}).items():
        if cfg["modName"] not in bpModNames:
            errors.append(f"[underarmor.backpacks.{bKey}] Unknown backpack modName: {cfg['modName']}")

    # Mutation rules & consumable kits
    for mProfKey, cfg in rules.get("mutationRules", {}).items():
        for muKey in cfg.get("core", []) + cfg.get("optional", []) + cfg.get("avoid", []):
            if muKey not in mutations:
                errors.append(f"[mutationRules.{mProfKey}] Unknown mutationKey: {muKey}")

    for kName, items in rules.get("consumableKits", {}).items():
        for item in items:
            if item["itemKey"] not in consumables:
                errors.append(f"[consumableKits.{kName}] Unknown itemKey: {item['itemKey']}")

    for kName, kitObj in rules.get("bobbleheadAndMagazineKits", {}).items():
        for subKey in ("bobbleheads", "magazines"):
            for item in kitObj.get(subKey, []):
                if item["itemKey"] not in consumables:
                    errors.append(f"[bobbleheadAndMagazineKits.{kName}.{subKey}] Unknown itemKey: {item['itemKey']}")

    # 5-Build Benchmark Fixtures
    fixtures = rules.get("benchmarkFixtures", [])
    for fx in fixtures:
        fxID = fx["id"]
        for wKey in fx["inputs"].get("weapons", []):
            if wKey not in weapons:
                errors.append(f"[fixture.{fxID}] Unknown weaponKey: {wKey}")
        for pKey in fx.get("expectedCorePerks", []):
            checkPerk(pKey, None, f"fixture.{fxID}")
        for modField in ("expectedArmor1Star", "expectedArmor4Star", "expectedPA1Star", "expectedWeapon1Star", "expectedWeapon4Star"):
            if fx.get(modField):
                checkLegMod(fx[modField], f"fixture.{fxID}.{modField}")
        for setField in ("expectedArmorSet", "expectedPASet"):
            if fx.get(setField) and fx[setField] not in armorSets:
                errors.append(f"[fixture.{fxID}] Unknown setKey: {fx[setField]}")

    print("=== STAGE 2 INTEGRITY & OVERRIDE VERIFICATION ===")
    print(f"Live overrides active  : {len(overridesRaw.get('legendary_mods', {}))} legendary mod overrides verified")
    print(f"Race profiles          : {len(rules.get('raceProfiles', {}))}")
    print(f"Combat engines         : {len(rules.get('combatEngines', {}))}")
    print(f"Signature weapon specs : {len(rules.get('signatureWeapons', {}))}")
    print(f"Benchmark fixtures     : {len(fixtures)} (5 veteran reference builds encoded)")
    print(f"Integrity errors       : {len(errors)}")
    if errors:
        for err in errors:
            print("  ERROR:", err)
        return 1

    print("\nVerified Live Override Samples:")
    for k in (
        "power_armor_1star_bolstering",
        "armor_1star_mutants",
        "armor_2star_elementalist",
        "weapon_2star_pyro_technicians",
        "weapon_2star_cryologists",
        "weapon_4star_icemens",
    ):
        row = legMods[k]
        print(f"  [{row['slotType']:11s} {row['starTier']}* | scope={row['weaponScope']:3s}] {row['name']:18s}: {row['description'][:105]}")
    print("\nALL STAGE 2 CHECKS PASSED!")
    return 0


if __name__ == "__main__":
    raise SystemExit(runStage2Checks())
