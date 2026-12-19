"""
Deterministic Fallout 76 Build & Synergy Generator (`utils/build_generator.py`).

Pure-Python, lightweight, Raspberry Pi 4 compatible solver driven entirely by:
- Live game mechanics in `data/builds_mechanics.db` (via `database/builds_db.py`)
- Admin live overrides in `data/builds_overrides.json`
- Curated 2026 synergy rules in `data/builds_synergy_rules.json`

Enforces every hard Fallout 76 build constraint:
- Exact 56 base S.P.E.C.I.A.L. points (`1 <= base <= 15`, `sum(base) == 56`)
- Up to 6 Legendary Perk slots (Rank 4 Legendary SPECIAL adds +5 stat & +5 perk slots,
  with perk slots capped at 15 while effective stat can overflow up to 20)
- Strict Human vs. Ghoul perk, legendary perk, and legendary mod eligibility
- Strict Weapon Scope (`all`, `ranged`, `melee`) and Armor vs. Power Armor mod eligibility
"""

from __future__ import annotations

from dataclasses import dataclass, field
import json
from pathlib import Path
from typing import Any

from database.builds_db import BuildsDB, specialNames, specialOrder


rootDir = Path(__file__).resolve().parent.parent
defaultSynergyRulesPath = rootDir / "data" / "builds_synergy_rules.json"

legendarySpecialKeyByStat: dict[str, str] = {
    "S": "legendary_strength",
    "P": "legendary_perception",
    "E": "legendary_endurance",
    "C": "legendary_charisma",
    "I": "legendary_intelligence",
    "A": "legendary_agility",
    "L": "legendary_luck",
}


@dataclass
class BuildRequest:
    """User configuration passed into the deterministic synergy generator."""

    raceProfile: str = "ghoul_high_feral"
    weapons: list[str] = field(default_factory=list)
    damageFocus: str = "auto"
    weaponCategory: str = "auto"
    armorPreference: str = "auto"  # "auto", "regular", "power_armor", or a specific setKey
    preferStealth: bool | None = None
    optimizationMode: str = "general_optimized"  # "general_optimized" or "min_max"
    customQoL: dict[str, bool] = field(default_factory=dict)


class BuildGenerator:
    """Deterministic Fallout 76 synergy solver backed by BuildsDB and curated rules."""

    def __init__(
        self,
        buildsDB: BuildsDB | None = None,
        rulesPath: Path | str | None = None,
    ) -> None:
        self.buildsDB = buildsDB if buildsDB is not None else BuildsDB()
        self.rulesPath = Path(rulesPath) if rulesPath else defaultSynergyRulesPath
        self.rules: dict[str, Any] = json.loads(self.rulesPath.read_text(encoding="utf-8"))

        # Load live DB tables once into fast in-memory dicts (small ~4 MB DB -> <15 ms load)
        self.perksByKey: dict[str, dict[str, Any]] = {
            p["perkKey"]: p for p in self.buildsDB.listPerks(includeGhoul=True)
        }
        self.legPerksByKey: dict[str, dict[str, Any]] = {
            lp["legPerkKey"]: lp for lp in self.buildsDB.listLegendaryPerks(includeGhoul=True)
        }
        self.legModsByKey: dict[str, dict[str, Any]] = {
            m["modKey"]: m for m in self.buildsDB.listLegendaryMods()
        }
        self.weaponsByKey: dict[str, dict[str, Any]] = {
            w["weaponKey"]: w for w in self.buildsDB.listWeapons()
        }
        self.armorSetsByKey: dict[str, dict[str, Any]] = {
            a["setKey"]: a for a in self.buildsDB.listArmorSets()
        }
        self.mutationsByKey: dict[str, dict[str, Any]] = {
            m["mutationKey"]: m for m in self.buildsDB.listMutations()
        }
        self.consumablesByKey: dict[str, dict[str, Any]] = {
            c["itemKey"]: c for c in self.buildsDB.listConsumables()
        }
        normalMods = self.buildsDB.listNormalMods()
        self.underarmorStylesByName: dict[str, dict[str, Any]] = {
            nm["name"]: nm for nm in normalMods if nm["modCategory"] == "underarmor_style"
        }
        self.backpackModsByName: dict[str, dict[str, Any]] = {
            nm["name"]: nm for nm in normalMods if nm["modCategory"] == "backpack_mod"
        }

    # -----------------------------------------------------------------------
    # Public Entry Point
    # -----------------------------------------------------------------------

    def generateBuild(self, req: BuildRequest) -> dict[str, Any]:
        """Solves a complete Fallout 76 loadout (gear, SPECIAL, perks, mutations, buffs)."""
        raceProfiles = self.rules["raceProfiles"]
        raceKey = req.raceProfile if req.raceProfile in raceProfiles else "ghoul_high_feral"
        raceProf = raceProfiles[raceKey]

        optModes = self.rules["optimizationModes"]
        optKey = req.optimizationMode if req.optimizationMode in optModes else "general_optimized"
        optCfg = optModes[optKey]

        # 1. Resolve target weapon(s), primary category, and damage types
        resolvedWeapons, primaryCat, activeDmgTypes = self._resolveWeapons(req, raceKey)

        # 2. Resolve armor class (regular vs power_armor) and optional forced set
        armorClass, forcedSetKey = self._resolveArmorClass(req, resolvedWeapons, primaryCat, activeDmgTypes, raceKey)
        usePowerArmor = armorClass == "power_armor"

        # 3. Resolve stealth preference (disabled in Power Armor)
        isStealth = self._resolveStealth(req, resolvedWeapons, primaryCat, usePowerArmor, raceKey)

        # 4. Assemble active combat synergy engines
        activeEngines = self._resolveCombatEngines(
            resolvedWeapons=resolvedWeapons,
            primaryCat=primaryCat,
            activeDmgTypes=activeDmgTypes,
            raceKey=raceKey,
            usePowerArmor=usePowerArmor,
            isStealth=isStealth,
        )

        # 5. Build weapon mod loadouts (1*-4* BiS + alternatives + normal mods)
        weaponLoadouts = [
            self._buildWeaponLoadout(wRow, idx, raceProf, activeEngines, activeDmgTypes, req.damageFocus)
            for idx, wRow in enumerate(resolvedWeapons)
        ]

        # 6. Build Armor / Power Armor 1st/2nd/3rd BiS ranking + per-slot mods
        armorPlan = self._buildArmorPlan(
            armorClass=armorClass,
            forcedSetKey=forcedSetKey,
            primaryCat=primaryCat,
            isStealth=isStealth,
            raceProf=raceProf,
            activeEngines=activeEngines,
            optKey=optKey,
        )

        # 7. Score eligible perks and solve exact 56-pt SPECIAL + 6 Legendary Perks
        candidates = self._collectCandidatePerks(
            raceProf=raceProf,
            raceKey=raceKey,
            activeEngines=activeEngines,
            resolvedWeapons=resolvedWeapons,
            activeDmgTypes=activeDmgTypes,
            usePowerArmor=usePowerArmor,
            optCfg=optCfg,
            optKey=optKey,
            customQoL=req.customQoL,
        )

        specialPlan = self._solveSpecialAndPerks(
            candidates=candidates,
            raceProf=raceProf,
            activeEngines=activeEngines,
            primaryCat=primaryCat,
            activeDmgTypes=activeDmgTypes,
            isStealth=isStealth,
            usePowerArmor=usePowerArmor,
            optCfg=optCfg,
            optKey=optKey,
        )

        # 8. Underarmor (Style + Lining), Backpack, Mutations, and Consumables
        underarmorPlan, backpackPlan = self._buildUnderarmorAndBackpack(
            primaryCat=primaryCat,
            activeDmgTypes=activeDmgTypes,
            activeEngines=activeEngines,
            equippedPerkKeys=specialPlan["equippedPerkKeys"],
            usePowerArmor=usePowerArmor,
        )
        mutationsPlan = self._buildMutationsPlan(primaryCat, activeDmgTypes, raceProf)
        consumablesPlan = self._buildConsumablesPlan(primaryCat, activeDmgTypes, raceProf, mutationsPlan["diet"])
        bobbleMagPlan = self._buildBobbleheadsAndMagazines(
            primaryCat=primaryCat,
            resolvedWeapons=resolvedWeapons,
            activeDmgTypes=activeDmgTypes,
            equippedPerkKeys=specialPlan["equippedPerkKeys"],
        )

        # 9. Plain-English "Why This Synergizes" highlights
        synergyNotes = self._buildSynergyNotes(
            raceProf=raceProf,
            optCfg=optCfg,
            activeEngines=activeEngines,
            armorPlan=armorPlan,
            specialPlan=specialPlan,
            underarmorPlan=underarmorPlan,
            mutationsPlan=mutationsPlan,
        )

        return {
            "summary": {
                "raceProfileKey": raceKey,
                "raceLabel": raceProf["label"],
                "race": raceProf["race"],
                "optimizationMode": optKey,
                "optimizationLabel": optCfg["label"],
                "primaryCategory": primaryCat,
                "damageTypes": activeDmgTypes,
                "armorClass": armorClass,
                "isStealth": isStealth,
                "activeEngines": [
                    {
                        "engineKey": ek,
                        "label": self.rules["combatEngines"][ek]["label"],
                        "summary": self.rules["combatEngines"][ek]["summary"],
                    }
                    for ek in activeEngines
                ],
            },
            "weapons": weaponLoadouts,
            "armor": armorPlan,
            "underarmor": underarmorPlan,
            "backpack": backpackPlan,
            "special": specialPlan["special"],
            "perksByStat": specialPlan["perksByStat"],
            "legendaryPerks": specialPlan["legendaryPerks"],
            "equippedPerkKeys": sorted(specialPlan["equippedPerkKeys"]),
            "mutations": mutationsPlan,
            "consumables": consumablesPlan,
            "bobbleheadsAndMagazines": bobbleMagPlan,
            "synergyNotes": synergyNotes,
        }

    # -----------------------------------------------------------------------
    # Step 1-4: Weapons, Armor Class, Stealth & Engines
    # -----------------------------------------------------------------------

    def _resolveWeapons(
        self,
        req: BuildRequest,
        raceKey: str,
    ) -> tuple[list[dict[str, Any]], str, list[str]]:
        chosen: list[dict[str, Any]] = []
        for wKey in req.weapons:
            if wKey in self.weaponsByKey and all(c["weaponKey"] != wKey for c in chosen):
                chosen.append(self.weaponsByKey[wKey])

        # Auto-pick top BiS signature weapon(s) when user filters by type/damage instead of exact weapon
        if not chosen:
            chosen = self._autoSelectWeapons(req.weaponCategory, req.damageFocus, raceKey)

        primaryCat = chosen[0]["weaponCategory"] if chosen else "commando"
        if req.weaponCategory and req.weaponCategory != "auto":
            primaryCat = req.weaponCategory.lower()

        dmgSet: set[str] = set()
        for w in chosen:
            for d in w.get("damageTypes", []):
                dmgSet.add(d)
        if req.damageFocus and req.damageFocus != "auto":
            focusLow = req.damageFocus.lower()
            if focusLow == "arrow":
                focusLow = "ballistic"
            dmgSet.add(focusLow)
        if not dmgSet:
            dmgSet.add("melee" if primaryCat in ("melee", "unarmed") else "ballistic")

        return chosen, primaryCat, sorted(dmgSet)

    def _autoSelectWeapons(self, catPref: str, dmgFocus: str, raceKey: str) -> list[dict[str, Any]]:
        """Picks 1-2 signature endgame weapons matching requested weapon category / damage focus."""
        catLow = (catPref or "auto").lower()
        dmgLow = (dmgFocus or "auto").lower()

        if raceKey == "ghoul_zero_feral_melee" or catLow in ("melee", "unarmed") or dmgLow == "melee":
            picks = ["v63_zweihaender", "auto_axe"]
        elif catLow == "bow" or dmgLow in ("bow", "arrow"):
            picks = ["burning_love"]
        elif dmgLow == "fire":
            picks = ["red_terror", "holy_fire"] if catLow in ("auto", "heavy") else ["red_terror"]
        elif dmgLow == "energy":
            if catLow == "heavy":
                picks = ["gauss_minigun", "plasma_caster"]
            elif catLow == "rifle":
                picks = ["flatliner"]
            elif catLow == "commando":
                picks = ["v63_bertha"]
            else:
                picks = ["gauss_minigun", "v63_bertha"]
        elif dmgLow == "cryo":
            if catLow == "commando":
                picks = ["the_fixer", "handmade_rifle"]
            elif catLow == "heavy":
                picks = ["gauss_minigun"]
            elif catLow == "rifle":
                picks = ["flatliner"]
            else:
                picks = ["cold_shoulder"]
        elif dmgLow == "explosive" or catLow == "explosive":
            picks = ["nuka_launcher", "cremator"]
        elif catLow == "heavy":
            picks = ["gauss_minigun", "red_terror"]
        elif catLow == "rifle":
            picks = ["flatliner", "the_fixer"]
        elif catLow == "shotgun":
            picks = ["cold_shoulder"]
        elif catLow == "pistol":
            picks = ["anchorage_ace"]
        else:
            # Default top universal meta picks
            picks = ["elders_mark", "the_fixer"]

        resolved = [self.weaponsByKey[k] for k in picks if k in self.weaponsByKey]
        return resolved if resolved else [next(iter(self.weaponsByKey.values()))]

    def _resolveArmorClass(
        self,
        req: BuildRequest,
        resolvedWeapons: list[dict[str, Any]],
        primaryCat: str,
        activeDmgTypes: list[str],
        raceKey: str,
    ) -> tuple[str, str | None]:
        pref = (req.armorPreference or "auto").lower()
        if pref in self.armorSetsByKey:
            setRow = self.armorSetsByKey[pref]
            cls = "power_armor" if setRow["armorClass"] == "power_armor" else "regular"
            return cls, pref
        if pref in ("regular", "power_armor"):
            return pref, None

        # Auto BiS armor class selection (check ALL selected weapons, e.g. V63-BERTHA + Gauss Minigun)
        allCats = {w["weaponCategory"] for w in resolvedWeapons} | {primaryCat}
        if "heavy" in allCats and ("energy" in activeDmgTypes or "explosive" in activeDmgTypes):
            return "power_armor", None
        if "explosive" in allCats:
            return "power_armor", None
        if raceKey == "ghoul_zero_feral_melee":
            return "regular", None
        return "regular", None

    def _resolveStealth(
        self,
        req: BuildRequest,
        resolvedWeapons: list[dict[str, Any]],
        primaryCat: str,
        usePowerArmor: bool,
        raceKey: str,
    ) -> bool:
        if usePowerArmor:
            return False
        if req.preferStealth is not None:
            return bool(req.preferStealth)
        sigMap = self.rules.get("signatureWeapons", {})
        for w in resolvedWeapons:
            sig = sigMap.get(w["weaponKey"])
            if sig and ("stealth_ranged" in sig.get("engines", []) or "stealth_melee" in sig.get("engines", [])):
                return True
        if primaryCat in ("rifle", "bow"):
            return True
        if raceKey == "ghoul_zero_feral_melee":
            return True
        return False

    def _resolveCombatEngines(
        self,
        resolvedWeapons: list[dict[str, Any]],
        primaryCat: str,
        activeDmgTypes: list[str],
        raceKey: str,
        usePowerArmor: bool,
        isStealth: bool,
    ) -> list[str]:
        engines: list[str] = []
        sigMap = self.rules.get("signatureWeapons", {})
        catMap = self.rules.get("categoryDefaults", {})

        def addEng(ek: str) -> None:
            if ek in self.rules["combatEngines"] and ek not in engines:
                engines.append(ek)

        # Pull engines from signature weapon profiles first, then fallback to category defaults
        matchedAnySig = False
        for w in resolvedWeapons:
            sig = sigMap.get(w["weaponKey"])
            if sig:
                matchedAnySig = True
                for ek in sig.get("engines", []):
                    addEng(ek)
        if not matchedAnySig:
            catCfg = catMap.get(primaryCat, catMap["commando"])
            for ek in catCfg.get("engines", []):
                addEng(ek)

        # Elemental & explosive damage type triggers
        if "energy" in activeDmgTypes:
            addEng("elemental_energy")
        if "fire" in activeDmgTypes:
            addEng("elemental_fire")
        if "cryo" in activeDmgTypes:
            addEng("elemental_cryo")
        if "explosive" in activeDmgTypes:
            addEng("explosive_splash")

        if usePowerArmor:
            addEng("power_armor_core")
            engines = [e for e in engines if e not in ("stealth_ranged", "stealth_melee")]
        else:
            engines = [e for e in engines if e != "power_armor_core"]
            if isStealth:
                addEng("stealth_melee" if primaryCat in ("melee", "unarmed") else "stealth_ranged")
            else:
                engines = [e for e in engines if e not in ("stealth_ranged", "stealth_melee")]

        # 0% Feral Ghouls suffer -300% gun/VATS accuracy -> enforce pure melee engines
        if raceKey == "ghoul_zero_feral_melee":
            engines = [
                e for e in engines
                if e not in ("vats_crit_loop", "onslaught_ranged", "bullet_storm", "stealth_ranged")
            ]
            addEng("melee_core")
            addEng("onslaught_melee")

        return engines

    # -----------------------------------------------------------------------
    # Step 5-6: Weapon & Armor/PA Loadouts
    # -----------------------------------------------------------------------

    def _filterValidMods(
        self,
        modKeys: list[str],
        blockedMods: set[str],
        weaponScope: str | None = None,
    ) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        seen: set[str] = set()
        for mk in modKeys:
            if mk in seen or mk in blockedMods or mk not in self.legModsByKey:
                continue
            modRow = self.legModsByKey[mk]
            if weaponScope and modRow["slotType"] == "weapon":
                mScope = modRow.get("weaponScope", "all")
                if mScope != "all" and mScope != weaponScope:
                    continue
            seen.add(mk)
            out.append(
                {
                    "modKey": mk,
                    "name": modRow["name"],
                    "starTier": modRow["starTier"],
                    "description": modRow["description"],
                    "notes": modRow.get("notes", ""),
                    "hasOverride": bool(modRow.get("hasOverride", False)),
                }
            )
        return out

    def _buildWeaponLoadout(
        self,
        wRow: dict[str, Any],
        weaponIdx: int,
        raceProf: dict[str, Any],
        activeEngines: list[str],
        activeDmgTypes: list[str],
        damageFocus: str,
    ) -> dict[str, Any]:
        wKey = wRow["weaponKey"]
        cat = wRow["weaponCategory"]
        wScope = "melee" if cat in ("melee", "unarmed") else "ranged"
        blocked = set(raceProf.get("blockedLegendaryMods", []))

        sig = self.rules.get("signatureWeapons", {}).get(wKey)
        catCfg = self.rules.get("categoryDefaults", {}).get(cat, self.rules["categoryDefaults"]["commando"])

        # Collect candidate mods per star (signature first, then active engines, then category defaults)
        modsByStar: dict[str, list[dict[str, Any]]] = {}
        for starStr in ("1", "2", "3", "4"):
            candKeys: list[str] = []
            if sig:
                candKeys.extend(sig.get("weaponMods", {}).get(starStr, []))
            # If user explicitly forced Fire or Cryo damage focus on a generic gun, promote Patch 72 elemental mods
            if starStr == "2" and damageFocus == "fire" and not sig:
                candKeys.insert(0, "weapon_2star_pyro_technicians")
            elif starStr == "2" and damageFocus == "cryo" and not sig:
                candKeys.insert(0, "weapon_2star_cryologists")
            elif starStr == "4" and damageFocus == "fire" and not sig:
                candKeys.insert(0, "weapon_4star_pyromaniacs")
            elif starStr == "4" and damageFocus == "cryo" and not sig:
                candKeys.insert(0, "weapon_4star_icemens")

            for ek in activeEngines:
                candKeys.extend(self.rules["combatEngines"][ek].get("weaponMods", {}).get(starStr, []))
            candKeys.extend(catCfg.get("weaponMods", {}).get(starStr, []))

            validList = self._filterValidMods(candKeys, blocked, weaponScope=wScope)
            # If user has 2 ranged VATS weapons (e.g., Elder's Mark + Anchorage Ace), vary 4* if top two are Conductor's/Pin-Pointer's
            if weaponIdx == 1 and starStr == "4" and len(validList) >= 2 and not sig:
                validList = [validList[1], validList[0]] + validList[2:]
            modsByStar[starStr] = validList[:3]

        normalMods = sig["normalMods"] if sig else catCfg.get("defaultNormalMods", [])
        return {
            "weaponKey": wKey,
            "name": wRow["name"],
            "baseWeaponName": wRow["baseWeaponName"],
            "isUnique": wRow["isUnique"],
            "weaponCategory": cat,
            "damageTypes": wRow["damageTypes"] or activeDmgTypes,
            "uniqueEffect": wRow["uniqueEffect"],
            "normalMods": normalMods,
            "legendaryMods": {
                f"{s}star": {
                    "bis": modsByStar[s][0] if modsByStar[s] else None,
                    "alternatives": modsByStar[s][1:],
                }
                for s in ("1", "2", "3", "4")
            },
        }

    def _buildArmorPlan(
        self,
        armorClass: str,
        forcedSetKey: str | None,
        primaryCat: str,
        isStealth: bool,
        raceProf: dict[str, Any],
        activeEngines: list[str],
        optKey: str,
    ) -> dict[str, Any]:
        blocked = set(raceProf.get("blockedLegendaryMods", []))
        rankings = self.rules["armorRankings"][armorClass]

        if armorClass == "power_armor":
            if primaryCat in ("melee", "unarmed"):
                roleKey = "melee_brawler"
            elif "vats_crit_loop" in activeEngines or primaryCat == "heavy":
                roleKey = "vats_raid_heavy"
            else:
                roleKey = "tank_general"
        else:
            if primaryCat in ("melee", "unarmed"):
                roleKey = "melee"
            elif isStealth:
                roleKey = "stealth_ranged"
            else:
                roleKey = "general_ranged"

        roleCfg = rankings[roleKey]
        bisKeys = list(roleCfg["bisOrder"])
        if forcedSetKey and forcedSetKey in self.armorSetsByKey:
            # If user forced a unique chest piece (Bulwark / Last Stand), pair it with its matching limb set
            if forcedSetKey == "bulwark":
                bisKeys = ["secret_service_armor"] + [k for k in bisKeys if k != "secret_service_armor"]
            elif forcedSetKey == "last_stand":
                bisKeys = ["brotherhood_recon_armor"] + [k for k in bisKeys if k != "brotherhood_recon_armor"]
            else:
                bisKeys = [forcedSetKey] + [k for k in bisKeys if k != forcedSetKey]

        bisRankedSets: list[dict[str, Any]] = []
        for rankIdx, sKey in enumerate(bisKeys[:3], start=1):
            aRow = self.armorSetsByKey[sKey]
            swapInfo = roleCfg.get("chestSwapNotes", {}).get(sKey)
            bisRankedSets.append(
                {
                    "rank": rankIdx,
                    "setKey": sKey,
                    "name": aRow["name"],
                    "armorClass": aRow["armorClass"],
                    "setBonus": aRow["setBonus"],
                    "supportsJetpack": aRow["supportsJetpack"],
                    "pieces": aRow["pieces"],
                    "chestSwapNote": swapInfo["reason"] if swapInfo else "",
                    "chestSwapKey": swapInfo["uniqueSetKey"] if swapInfo else "",
                }
            )

        # Resolve 1*-4* Legendary Armor / PA Mods
        slotModField = "paMods" if armorClass == "power_armor" else "armorMods"
        pref1Star = raceProf["preferredPA1Star"] if armorClass == "power_armor" else raceProf["preferredArmor1Star"]

        # For Stealth Melee (Thorn), Chameleon 1* is strong alongside Mutant's
        star1Cands = list(pref1Star)
        if armorClass == "regular" and "stealth_melee" in activeEngines and raceProf["race"] == "ghoul":
            star1Cands = ["armor_1star_chameleon"] + star1Cands

        starsCands: dict[str, list[str]] = {
            "1": star1Cands,
            "2": [],
            "3": [],
            "4": [],
        }
        for ek in activeEngines:
            engMods = self.rules["combatEngines"][ek].get(slotModField, {})
            for s in ("2", "3", "4"):
                starsCands[s].extend(engMods.get(s, []))

        # In Low-HP Human PA, Bolstering + Endurance + Healthy + Rejuvenator's / Limit-Breaking is classic raid meta
        if armorClass == "power_armor" and raceProf["race"] == "human" and "low_health" in raceProf["label"].lower():
            starsCands["2"].insert(0, "power_armor_2star_endurance")
            starsCands["3"].insert(0, "power_armor_3star_healthy")
            starsCands["4"].insert(0, "power_armor_4star_rejuvenators")

        # Non-V.A.T.S. ranged builds (e.g., V63-BERTHA crippling) prefer Ranger's 4* over Limit-Breaking
        if armorClass == "regular" and primaryCat not in ("melee", "unarmed") and "vats_crit_loop" not in activeEngines:
            starsCands["4"].insert(0, "armor_4star_rangers")

        # Add role defaults as fallback
        starsCands["2"].extend(roleCfg.get("default2Star", []))
        starsCands["3"].extend(roleCfg.get("default3Star", []))
        starsCands["4"].extend(roleCfg.get("default4Star", []))

        # In General Optimized mode, always surface Thru-Hiker's as an alternative 3* if not already listed
        if optKey == "general_optimized":
            thKey = "power_armor_3star_thru_hikers" if armorClass == "power_armor" else "armor_3star_thru_hikers"
            starsCands["3"].append(thKey)

        legendaryMods: dict[str, Any] = {}
        for s in ("1", "2", "3", "4"):
            valid = self._filterValidMods(starsCands[s], blocked)
            legendaryMods[f"{s}star"] = {
                "bis": valid[0] if valid else None,
                "alternatives": valid[1:3],
            }

        return {
            "armorClass": armorClass,
            "roleProfile": roleKey,
            "rankedSets": bisRankedSets,
            "normalMods": roleCfg.get("normalMods", {}),
            "legendaryMods": legendaryMods,
        }

    # -----------------------------------------------------------------------
    # Step 7: Candidate Perk Scoring & Exact 56-Point SPECIAL Solver
    # -----------------------------------------------------------------------

    def _getPerkCost(self, perkKey: str, rank: int) -> int:
        pRow = self.perksByKey[perkKey]
        ranks = pRow.get("ranks", [])
        if not ranks:
            return max(1, rank)
        clampedIdx = max(0, min(len(ranks) - 1, rank - 1))
        return int(ranks[clampedIdx].get("pointCost", rank))

    def _getPerkDesc(self, perkKey: str, rank: int) -> str:
        pRow = self.perksByKey[perkKey]
        ranks = pRow.get("ranks", [])
        if not ranks:
            return ""
        clampedIdx = max(0, min(len(ranks) - 1, rank - 1))
        return str(ranks[clampedIdx].get("description", ""))

    def _collectCandidatePerks(
        self,
        raceProf: dict[str, Any],
        raceKey: str,
        activeEngines: list[str],
        resolvedWeapons: list[dict[str, Any]],
        activeDmgTypes: list[str],
        usePowerArmor: bool,
        optCfg: dict[str, Any],
        optKey: str,
        customQoL: dict[str, bool],
    ) -> dict[str, dict[str, Any]]:
        """Merges and scores every eligible combat, race, and QoL perk candidate."""
        allowGhoul = bool(raceProf.get("allowGhoulPerks", False))
        blocked = set(raceProf.get("blockedPerks", []))
        if usePowerArmor:
            blocked.update({"serendipity", "evasive", "escape_artist", "sneak", "covert_operative", "mister_sandman", "ninja"})

        candidates: dict[str, dict[str, Any]] = {}

        def addCand(perkKey: str, targetRank: int, weight: float, reason: str, category: str) -> None:
            if perkKey in blocked or perkKey not in self.perksByKey:
                return
            pRow = self.perksByKey[perkKey]
            if pRow["isGhoulOnly"] and not allowGhoul:
                return
            clampedRank = max(1, min(pRow["maxRank"], int(targetRank)))
            existing = candidates.get(perkKey)
            if existing:
                # Reinforce perks recommended by multiple active engines
                existing["weight"] = min(105.0, max(existing["weight"], weight) + 4.0)
                existing["targetRank"] = max(existing["targetRank"], clampedRank)
                if reason and reason not in existing["reasons"]:
                    existing["reasons"].append(reason)
            else:
                candidates[perkKey] = {
                    "perkKey": perkKey,
                    "name": pRow["name"],
                    "specialStat": pRow["specialStat"],
                    "isGhoulOnly": pRow["isGhoulOnly"],
                    "maxRank": pRow["maxRank"],
                    "targetRank": clampedRank,
                    "weight": float(weight),
                    "category": category,
                    "reasons": [reason] if reason else [],
                }

        # 1. Active combat engine perks
        for ek in activeEngines:
            eng = self.rules["combatEngines"][ek]
            for entry in eng.get("perks", []):
                if entry.get("ghoulOnly") and not allowGhoul:
                    continue
                addCand(entry["perkKey"], entry["rank"], entry["weight"], entry["reason"], f"engine:{ek}")

        # 2. Race profile perks
        for entry in raceProf.get("coreRacePerks", []):
            addCand(entry["perkKey"], entry["rank"], entry["weight"], entry["reason"], "race")

        # 3. Universal QoL anchors (adjusted by General Optimized vs Min/Max & custom toggles)
        weightField = "generalWeight" if optKey == "general_optimized" else "minMaxWeight"
        for entry in self.rules["qolAnchors"]["universal"]:
            pk = entry["perkKey"]
            if pk in customQoL:
                if not customQoL[pk]:
                    continue
                addCand(pk, entry["rank"], 98.0, f"Pinned QoL: {entry['reason']}", "qol")
                continue
            wVal = float(entry[weightField])
            # On Ghouls, Starched Genes is slightly lower priority in pure Min/Max (no RadAway needed),
            # but still kept in General Optimized for safety.
            if pk == "starched_genes" and raceProf["race"] == "ghoul" and optKey == "min_max":
                wVal = 40.0
            addCand(pk, entry["rank"], wVal, entry["reason"], "qol")

        # 4. Ammo weight reduction perk matched to weapon(s)
        sigMap = self.rules.get("signatureWeapons", {})
        ammoPerksAdded: set[str] = set()
        for w in resolvedWeapons:
            sig = sigMap.get(w["weaponKey"])
            if sig and sig.get("ammoPerk"):
                ammoPerksAdded.add(sig["ammoPerk"])
        if not ammoPerksAdded:
            ammoMap = self.rules["qolAnchors"]["ammoWeightByDamageType"]
            for dt in activeDmgTypes:
                if dt in ammoMap:
                    ammoPerksAdded.add(ammoMap[dt]["perkKey"])
        if usePowerArmor:
            ammoPerksAdded.add("batteries_included")

        for aKey in ammoPerksAdded:
            if aKey == "bandolier":
                wVal = 88.0 if optKey == "general_optimized" else 56.0
                addCand("bandolier", 2, wVal, "90% ballistic ammo weight reduction.", "qol_ammo")
            elif aKey == "batteries_included":
                wVal = 92.0 if optKey == "general_optimized" else 72.0
                addCand("batteries_included", 2, wVal, "90% energy ammo & Fusion Core weight reduction.", "qol_ammo")

        # 5. Helpful melee carry/PA extra when in zero-feral melee
        if raceKey == "ghoul_zero_feral_melee" and optKey == "general_optimized":
            addCand("portable_power", 3, 62.0, "Keeps Power Armor chassis/pieces light for swapping.", "qol")

        return candidates

    def _selectLegendaryPerks(
        self,
        demandByStat: dict[str, int],
        raceProf: dict[str, Any],
        activeEngines: list[str],
        primaryCat: str,
        activeDmgTypes: list[str],
        isStealth: bool,
        usePowerArmor: bool,
        optCfg: dict[str, Any],
        optKey: str,
    ) -> tuple[list[dict[str, Any]], dict[str, int], str | None]:
        """
        Selects 6 Legendary Perks (1-2 combat LPs + 4-5 Legendary SPECIAL cards).
        Never picks Legendary Charisma unless Charisma demand is unusually high,
        because Legendary Charisma points do not count toward team perk sharing.
        """
        blockedLPs = set(raceProf.get("blockedLegendaryPerks", []))

        # Candidate combat Legendary Perks in priority order
        combatLPCands: list[tuple[str, str]] = []
        if isStealth and primaryCat not in ("melee", "unarmed"):
            combatLPCands.append(("follow_through", "+40% multiplicative ranged sneak damage for 10s."))
        if usePowerArmor or primaryCat in ("heavy", "commando", "shotgun", "explosive"):
            combatLPCands.append(("taking_one_for_the_team", "+40% multiplicative damage taken by enemies attacking you on a team."))
        if primaryCat in ("melee", "unarmed"):
            combatLPCands.append(("hack_and_slash", "50% chance for V.A.T.S. melee area damage (or swap to Taking One for the Team)."))
            combatLPCands.append(("taking_one_for_the_team", "+40% multiplicative boss damage when hit on a team."))
        if usePowerArmor:
            combatLPCands.append(("electric_absorption", "Recharges Fusion Cores and heals HP from enemy energy attacks."))
        if not combatLPCands:
            combatLPCands.append(("taking_one_for_the_team", "+40% multiplicative damage on a team."))

        validCombatLPs: list[tuple[str, str]] = []
        seenLP: set[str] = set()
        for lpKey, reason in combatLPCands:
            if lpKey in blockedLPs or lpKey in seenLP or lpKey not in self.legPerksByKey:
                continue
            lpRow = self.legPerksByKey[lpKey]
            if lpRow["isGhoulOnly"] and not raceProf.get("allowGhoulPerks", False):
                continue
            seenLP.add(lpKey)
            validCombatLPs.append((lpKey, reason))

        # Decide how many Legendary SPECIAL cards (4 vs 5) based on mode & total perk demand
        totalDemand = sum(min(15, v) for v in demandByStat.values())
        if optKey == "min_max" and len(validCombatLPs) >= 2 and totalDemand <= 78:
            targetLegSpecialCount = 4
        elif optKey == "general_optimized" and isStealth and len(validCombatLPs) >= 2 and totalDemand <= 76:
            targetLegSpecialCount = 4
        else:
            targetLegSpecialCount = 5

        combatCount = 6 - targetLegSpecialCount
        chosenCombat = validCombatLPs[:combatCount]

        # Detect optional Min/Max primary stat overflow (15 base + 5 Leg = 20 effective stat)
        overflowStat: str | None = None
        if optCfg.get("allowPrimaryStatOverflow20"):
            if primaryCat in ("melee", "unarmed"):
                overflowStat = "S"
            elif any(d in activeDmgTypes for d in ("energy", "fire", "cryo")):
                overflowStat = "I"

        # Rank SPECIAL stats for Legendary +5 cards (strongly penalize Charisma due to FO76 perk-share rule)
        statRanking = sorted(
            specialOrder,
            key=lambda s: (
                1 if s == overflowStat else 0,
                0 if s == "C" and demandByStat["C"] < 8 else 1,
                demandByStat[s],
                1 if s in ("S", "A", "L", "P", "I") else 0,
            ),
            reverse=True,
        )
        chosenSpecialStats = statRanking[:targetLegSpecialCount]

        legBonusByStat = {s: (5 if s in chosenSpecialStats else 0) for s in specialOrder}
        legendaryPerksOut: list[dict[str, Any]] = []

        for s in specialOrder:
            if legBonusByStat[s] > 0:
                lpKey = legendarySpecialKeyByStat[s]
                lpRow = self.legPerksByKey[lpKey]
                reason = (
                    f"Min/Max overflow: 15 base + 5 Legendary = 20 effective {specialNames[s]} (15 perk slots)."
                    if s == overflowStat
                    else f"Saves 5 base SPECIAL points in {specialNames[s]} (effective +5 {s} and +5 perk slots up to 15)."
                )
                legendaryPerksOut.append(
                    {
                        "legPerkKey": lpKey,
                        "name": lpRow["name"],
                        "rank": 4,
                        "isSpecialBoost": True,
                        "boostStat": s,
                        "description": lpRow["ranks"][-1]["description"] if lpRow["ranks"] else "",
                        "reason": reason,
                    }
                )

        for lpKey, reason in chosenCombat:
            lpRow = self.legPerksByKey[lpKey]
            legendaryPerksOut.append(
                {
                    "legPerkKey": lpKey,
                    "name": lpRow["name"],
                    "rank": 4,
                    "isSpecialBoost": False,
                    "boostStat": "",
                    "description": lpRow["ranks"][-1]["description"] if lpRow["ranks"] else "",
                    "reason": reason,
                }
            )

        return legendaryPerksOut, legBonusByStat, overflowStat

    def _solveSpecialAndPerks(
        self,
        candidates: dict[str, dict[str, Any]],
        raceProf: dict[str, Any],
        activeEngines: list[str],
        primaryCat: str,
        activeDmgTypes: list[str],
        isStealth: bool,
        usePowerArmor: bool,
        optCfg: dict[str, Any],
        optKey: str,
    ) -> dict[str, Any]:
        """
        Solves the exact 56-point base SPECIAL allocation + 6 Legendary Perks +
        per-stat perk card loadouts with zero budget violations.
        """
        # Step 1: Greedy bucket pre-fill (up to 15 per stat) to measure true perk demand per SPECIAL
        bucketPerks: dict[str, list[dict[str, Any]]] = {s: [] for s in specialOrder}
        sortedCands = sorted(
            candidates.values(),
            key=lambda c: (-c["weight"], self._getPerkCost(c["perkKey"], c["targetRank"]), c["name"]),
        )
        usedPre: dict[str, int] = {s: 0 for s in specialOrder}
        for cand in sortedCands:
            s = cand["specialStat"]
            # Try targetRank, or step down 1 rank if needed to fit in the 15-pt cap
            chosenRank = 0
            for tryRank in range(cand["targetRank"], 0, -1):
                cost = self._getPerkCost(cand["perkKey"], tryRank)
                if usedPre[s] + cost <= 15:
                    chosenRank = tryRank
                    break
            if chosenRank > 0:
                cost = self._getPerkCost(cand["perkKey"], chosenRank)
                usedPre[s] += cost
                bucketPerks[s].append(
                    {
                        "perkKey": cand["perkKey"],
                        "name": cand["name"],
                        "specialStat": s,
                        "rank": chosenRank,
                        "maxRank": cand["maxRank"],
                        "pointCost": cost,
                        "weight": cand["weight"],
                        "category": cand["category"],
                        "isGhoulOnly": cand["isGhoulOnly"],
                        "description": self._getPerkDesc(cand["perkKey"], chosenRank),
                        "reason": " ".join(cand["reasons"][:2]),
                    }
                )

        # Step 2: Select 6 Legendary Perks (4-5 Legendary SPECIAL + 1-2 Combat LPs)
        legendaryPerksOut, legBonusByStat, overflowStat = self._selectLegendaryPerks(
            demandByStat=usedPre,
            raceProf=raceProf,
            activeEngines=activeEngines,
            primaryCat=primaryCat,
            activeDmgTypes=activeDmgTypes,
            isStealth=isStealth,
            usePowerArmor=usePowerArmor,
            optCfg=optCfg,
            optKey=optKey,
        )

        # Step 3: Compute base SPECIAL required to fit all pre-selected perks
        def calcBaseRequired(perksMap: dict[str, list[dict[str, Any]]]) -> dict[str, int]:
            baseReq: dict[str, int] = {}
            for s in specialOrder:
                neededSlots = sum(p["pointCost"] for p in perksMap[s])
                if s == overflowStat and legBonusByStat[s] == 5:
                    baseReq[s] = 15
                else:
                    baseReq[s] = max(1, min(15, neededSlots - legBonusByStat[s]))
            return baseReq

        baseSpecial = calcBaseRequired(bucketPerks)

        # Step 4: If sum(baseSpecial) > 56, trim lowest-weight perks whose removal actually frees base points
        while sum(baseSpecial.values()) > 56:
            # Find lowest-weight removable perk in a stat that currently consumes base > 1 (and isn't locked overflow)
            removable: list[tuple[float, str, int]] = []
            for s in specialOrder:
                if baseSpecial[s] <= 1:
                    continue
                if s == overflowStat and sum(p["pointCost"] for p in bucketPerks[s]) <= 15:
                    continue
                for idx, p in enumerate(bucketPerks[s]):
                    # Score per point freed so expensive low-value perks trim cleanly first
                    efficiency = p["weight"] / max(1, p["pointCost"])
                    removable.append((efficiency, s, idx))

            if not removable:
                # If overflowStat itself caused > 56, relax overflowStat by 1 base point
                if overflowStat and baseSpecial[overflowStat] > max(1, sum(p["pointCost"] for p in bucketPerks[overflowStat]) - 5):
                    baseSpecial[overflowStat] -= 1
                    continue
                break

            removable.sort(key=lambda item: item[0])
            _, trimStat, trimIdx = removable[0]
            targetPerk = bucketPerks[trimStat][trimIdx]

            # Prefer stepping down rank by 1 if multi-rank reduces cost, otherwise drop the card
            if targetPerk["rank"] > 1:
                newRank = targetPerk["rank"] - 1
                newCost = self._getPerkCost(targetPerk["perkKey"], newRank)
                if newCost < targetPerk["pointCost"]:
                    targetPerk["rank"] = newRank
                    targetPerk["pointCost"] = newCost
                    targetPerk["description"] = self._getPerkDesc(targetPerk["perkKey"], newRank)
                else:
                    bucketPerks[trimStat].pop(trimIdx)
            else:
                bucketPerks[trimStat].pop(trimIdx)

            baseSpecial = calcBaseRequired(bucketPerks)

        # Step 5: If sum(baseSpecial) < 56, distribute remaining base points intelligently!
        # Priority A: Unlock room in stats that actually have unequipped candidate perks waiting.
        # Priority B: Invest leftover points into primary scaling stats (enabling 15+5=20 overflow on Leg SPECIAL stats!).
        catCfg = self.rules["categoryDefaults"].get(primaryCat, self.rules["categoryDefaults"]["commando"])
        scalingOrder = list(catCfg.get("primaryScalingStats", ["A", "P", "L"]))
        if any(d in activeDmgTypes for d in ("energy", "fire", "cryo")) and "I" not in scalingOrder:
            scalingOrder.insert(0, "I")
        for fallbackStat in ("L", "A", "E", "S", "P", "I", "C"):
            if fallbackStat not in scalingOrder:
                scalingOrder.append(fallbackStat)

        # Compute total candidate point pool per stat so we only expand stats that can use slots first
        maxUsefulByStat = {
            s: min(15, sum(self._getPerkCost(c["perkKey"], c["targetRank"]) for c in sortedCands if c["specialStat"] == s))
            for s in specialOrder
        }

        while sum(baseSpecial.values()) < 56:
            allocated = False
            # Priority A: Stat still below its useful candidate perk pool and below 15 perk slots
            for s in scalingOrder:
                curSlots = min(15, baseSpecial[s] + legBonusByStat[s])
                if baseSpecial[s] < 15 and curSlots < maxUsefulByStat[s]:
                    baseSpecial[s] += 1
                    allocated = True
                    break
            if not allocated:
                # Priority B: Invest remaining base points into primary scaling stats (enabling >15 effective stat!)
                for s in scalingOrder:
                    if baseSpecial[s] < 15:
                        baseSpecial[s] += 1
                        allocated = True
                        break
            if not allocated:
                break

        # Step 6: Compute final perkSlots and fill any spare capacity in each bucket with highest-weight unused candidates
        perkSlotsByStat = {s: min(15, baseSpecial[s] + legBonusByStat[s]) for s in specialOrder}
        effectiveByStat = {s: baseSpecial[s] + legBonusByStat[s] for s in specialOrder}

        # Ensure no bucket exceeds final perkSlotsByStat (safety guard)
        for s in specialOrder:
            while sum(p["pointCost"] for p in bucketPerks[s]) > perkSlotsByStat[s] and bucketPerks[s]:
                bucketPerks[s].sort(key=lambda p: p["weight"])
                bucketPerks[s].pop(0)

        equippedKeys = {p["perkKey"] for s in specialOrder for p in bucketPerks[s]}
        for cand in sortedCands:
            if cand["perkKey"] in equippedKeys:
                continue
            s = cand["specialStat"]
            freeSlots = perkSlotsByStat[s] - sum(p["pointCost"] for p in bucketPerks[s])
            if freeSlots <= 0:
                continue
            for tryRank in range(cand["targetRank"], 0, -1):
                cost = self._getPerkCost(cand["perkKey"], tryRank)
                if cost <= freeSlots:
                    bucketPerks[s].append(
                        {
                            "perkKey": cand["perkKey"],
                            "name": cand["name"],
                            "specialStat": s,
                            "rank": tryRank,
                            "maxRank": cand["maxRank"],
                            "pointCost": cost,
                            "weight": cand["weight"],
                            "category": cand["category"],
                            "isGhoulOnly": cand["isGhoulOnly"],
                            "description": self._getPerkDesc(cand["perkKey"], tryRank),
                            "reason": " ".join(cand["reasons"][:2]),
                        }
                    )
                    equippedKeys.add(cand["perkKey"])
                    break

        # Sort displayed perks inside each stat by weight desc
        for s in specialOrder:
            bucketPerks[s].sort(key=lambda p: (-p["weight"], p["name"]))

        # Hard invariant checks (never return an illegal FO76 build!)
        assert sum(baseSpecial.values()) == 56, f"Base SPECIAL sum mismatch: {sum(baseSpecial.values())}"
        for s in specialOrder:
            assert 1 <= baseSpecial[s] <= 15, f"Invalid base {s}: {baseSpecial[s]}"
            usedS = sum(p["pointCost"] for p in bucketPerks[s])
            assert usedS <= perkSlotsByStat[s], f"Stat {s} perk overflow: {usedS} > {perkSlotsByStat[s]}"

        specialSummary = {
            "totalBasePoints": sum(baseSpecial.values()),
            "totalPerkSlots": sum(perkSlotsByStat.values()),
            "totalUsedPerkPoints": sum(sum(p["pointCost"] for p in bucketPerks[s]) for s in specialOrder),
            "stats": {
                s: {
                    "name": specialNames[s],
                    "base": baseSpecial[s],
                    "legendaryBonus": legBonusByStat[s],
                    "perkSlots": perkSlotsByStat[s],
                    "usedPerkPoints": sum(p["pointCost"] for p in bucketPerks[s]),
                    "effectiveStat": effectiveByStat[s],
                    "hasOverflow": effectiveByStat[s] > 15,
                }
                for s in specialOrder
            },
        }

        return {
            "special": specialSummary,
            "perksByStat": bucketPerks,
            "legendaryPerks": legendaryPerksOut,
            "equippedPerkKeys": equippedKeys,
        }

    # -----------------------------------------------------------------------
    # Step 8-9: Underarmor, Backpack, Mutations, Consumables & Explanations
    # -----------------------------------------------------------------------

    def _buildUnderarmorAndBackpack(
        self,
        primaryCat: str,
        activeDmgTypes: list[str],
        activeEngines: list[str],
        equippedPerkKeys: set[str],
        usePowerArmor: bool,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        uaStyles = self.rules["underarmorAndBackpack"]["styles"]
        if any(d in activeDmgTypes for d in ("energy", "fire", "cryo")) and primaryCat != "melee":
            chosenStyle = uaStyles["elemental_int_xp"]
        elif "vats_crit_loop" in activeEngines:
            chosenStyle = uaStyles["vats_crit"]
        elif primaryCat in ("melee", "unarmed", "heavy"):
            chosenStyle = uaStyles["heavy_melee_general"]
        else:
            chosenStyle = uaStyles["balanced_str_end"]

        bpRules = self.rules["underarmorAndBackpack"]["backpacks"]
        if "traveling_pharmacy" not in equippedPerkKeys:
            bpChoice = bpRules["save_str_points"]
        elif "thru_hiker" not in equippedPerkKeys:
            bpChoice = bpRules["save_end_points"]
        else:
            bpChoice = bpRules["general_optimized"]

        underarmorOut = {
            "baseItem": chosenStyle["baseItem"],
            "styleName": chosenStyle["styleName"],
            "liningName": chosenStyle["liningName"],
            "bonus": chosenStyle["bonus"],
            "paNote": "Underarmor stats pause while inside Power Armor; still useful when stepping out." if usePowerArmor else "",
        }
        backpackOut = {
            "modName": bpChoice["modName"],
            "reason": bpChoice["reason"],
            "paNote": "Backpack mod pauses while inside Power Armor; Calibrated Shocks covers PA carry weight." if usePowerArmor else "",
        }
        return underarmorOut, backpackOut

    def _buildMutationsPlan(
        self,
        primaryCat: str,
        activeDmgTypes: list[str],
        raceProf: dict[str, Any],
    ) -> dict[str, Any]:
        mutRules = self.rules["mutationRules"]
        if primaryCat in ("melee", "unarmed"):
            profile = mutRules["melee_brawler"]
        elif "energy" in activeDmgTypes:
            profile = mutRules["ranged_energy"]
        else:
            profile = mutRules["ranged_vats"]

        def resolveList(keys: list[str]) -> list[dict[str, Any]]:
            out = []
            for mk in keys:
                row = self.mutationsByKey.get(mk)
                if row:
                    out.append(
                        {
                            "mutationKey": mk,
                            "name": row["name"],
                            "positiveEffect": row["positiveEffect"],
                            "negativeEffect": row["negativeEffect"],
                        }
                    )
            return out

        return {
            "diet": profile["diet"],
            "core": resolveList(profile["core"]),
            "optional": resolveList(profile["optional"]),
            "avoid": resolveList(profile["avoid"]),
        }

    def _buildConsumablesPlan(
        self,
        primaryCat: str,
        activeDmgTypes: list[str],
        raceProf: dict[str, Any],
        diet: str,
    ) -> list[dict[str, Any]]:
        kits = self.rules["consumableKits"]
        if diet == "carnivore" or primaryCat in ("melee", "unarmed"):
            chosenKit = list(kits["carnivore_melee"])
        elif "fire" in activeDmgTypes and "ballistic" in activeDmgTypes:
            chosenKit = list(kits["herbivore_fire_ballistic"])
        elif "energy" in activeDmgTypes:
            chosenKit = list(kits["herbivore_energy"])
        else:
            chosenKit = list(kits["herbivore_vats_crit"])

        # Always prepend Toxic Goo for Ghouls (primary Glow sustain)
        if raceProf["race"] == "ghoul" and all(c["itemKey"] != "toxic_goo" for c in chosenKit):
            chosenKit.insert(0, {"itemKey": "toxic_goo", "role": "Instant Glow refill (multiplied by Glowing Gut)"})

        out: list[dict[str, Any]] = []
        for entry in chosenKit:
            cRow = self.consumablesByKey.get(entry["itemKey"])
            if cRow:
                out.append(
                    {
                        "itemKey": entry["itemKey"],
                        "name": cRow["name"],
                        "category": cRow["category"],
                        "dietType": cRow["dietType"],
                        "role": entry["role"],
                        "effectsSummary": cRow["effectsSummary"],
                    }
                )
        return out

    def _buildBobbleheadsAndMagazines(
        self,
        primaryCat: str,
        resolvedWeapons: list[dict[str, Any]],
        activeDmgTypes: list[str],
        equippedPerkKeys: set[str],
    ) -> dict[str, Any]:
        """Selects Bobbleheads and Magazines matching weapon class/damage and flags Curator 2x synergy."""
        allCats = {w["weaponCategory"] for w in resolvedWeapons} | {primaryCat}
        kits = self.rules.get("bobbleheadAndMagazineKits", {})

        if primaryCat == "unarmed":
            kitKey = "unarmed"
        elif primaryCat == "melee" or "melee" in activeDmgTypes:
            kitKey = "melee"
        elif primaryCat == "explosive":
            kitKey = "explosive"
        elif "heavy" in allCats:
            kitKey = "heavy_energy" if "energy" in activeDmgTypes else "heavy_ballistic"
        elif "energy" in activeDmgTypes:
            kitKey = "commando_energy"
        else:
            kitKey = "commando_ballistic"

        kit = kits.get(kitKey, kits.get("commando_ballistic", {}))

        def resolveEntries(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
            resolved: list[dict[str, Any]] = []
            for entry in entries:
                cRow = self.consumablesByKey.get(entry["itemKey"])
                if cRow:
                    resolved.append(
                        {
                            "itemKey": entry["itemKey"],
                            "name": cRow["name"],
                            "role": entry["role"],
                        }
                    )
            return resolved

        return {
            "kitKey": kitKey,
            "curatorActive": "curator" in equippedPerkKeys,
            "bobbleheads": resolveEntries(kit.get("bobbleheads", [])),
            "magazines": resolveEntries(kit.get("magazines", [])),
        }

    def _buildSynergyNotes(
        self,
        raceProf: dict[str, Any],
        optCfg: dict[str, Any],
        activeEngines: list[str],
        armorPlan: dict[str, Any],
        specialPlan: dict[str, Any],
        underarmorPlan: dict[str, Any],
        mutationsPlan: dict[str, Any],
    ) -> list[str]:
        notes: list[str] = []
        notes.append(f"Race & Mode: {raceProf['label']} tuned for {optCfg['label']}.")

        for ek in activeEngines[:4]:
            eng = self.rules["combatEngines"][ek]
            notes.append(f"{eng['label']}: {eng['summary']}")

        topArmor = armorPlan["rankedSets"][0] if armorPlan["rankedSets"] else None
        if topArmor:
            swapTxt = f" ({topArmor['chestSwapNote']})" if topArmor.get("chestSwapNote") else ""
            notes.append(f"1st BiS Armor: {topArmor['name']} - {topArmor['setBonus']}{swapTxt}")

        overflowStats = [
            f"{specialNames[s]} ({info['base']}+{info['legendaryBonus']}={info['effectiveStat']})"
            for s, info in specialPlan["special"]["stats"].items()
            if info["hasOverflow"]
        ]
        if overflowStats:
            notes.append(
                f"Effective Stat Overflow (>15): {', '.join(overflowStats)} - perk slots cap at 15 while your full stat value still scales damage/AP/crit/XP."
            )

        notes.append(
            f"Underarmor & Diet: {underarmorPlan['styleName']} + {underarmorPlan['liningName']} paired with {mutationsPlan['diet'].title()} buffs."
        )
        return notes
