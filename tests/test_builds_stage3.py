"""
Stage 3 verification & veteran benchmark grader for `utils/build_generator.py`.

Tests all 5 user-provided live reference builds plus 4 extra meta scenarios
(Ghoul Energy Vulcan PA, Human Low-HP Fixer Min/Max, Human Full-HP Fire Bow,
and Ghoul Patch 72 Cryo Min/Max), enforcing every Fallout 76 hard constraint
and reporting side-by-side accuracy against the 5 veteran reference builds.
"""

from __future__ import annotations

import json
from pathlib import Path
import sys
import time
from typing import Any


rootDir = Path(__file__).resolve().parent.parent
if str(rootDir) not in sys.path:
    sys.path.insert(0, str(rootDir))

from database.builds_db import specialOrder
from utils.build_generator import BuildGenerator, BuildRequest, defaultSynergyRulesPath


def assertHardInvariants(build: dict[str, Any], label: str) -> None:
    """Verifies strict Fallout 76 build legality on every generated loadout."""
    spec = build["special"]
    assert spec["totalBasePoints"] == 56, f"[{label}] Expected 56 base SPECIAL, got {spec['totalBasePoints']}"
    assert len(build["legendaryPerks"]) == 6, f"[{label}] Expected 6 legendary perks, got {len(build['legendaryPerks'])}"

    for s in specialOrder:
        st = spec["stats"][s]
        assert 1 <= st["base"] <= 15, f"[{label}] Invalid base {s}: {st['base']}"
        assert st["perkSlots"] == min(15, st["base"] + st["legendaryBonus"]), f"[{label}] Bad perkSlots for {s}"
        assert st["effectiveStat"] == st["base"] + st["legendaryBonus"], f"[{label}] Bad effectiveStat for {s}"
        used = sum(p["pointCost"] for p in build["perksByStat"][s])
        assert used == st["usedPerkPoints"], f"[{label}] Used point mismatch for {s}"
        assert used <= st["perkSlots"] <= 15, f"[{label}] Overflow in {s}: {used} > {st['perkSlots']}"

    race = build["summary"]["race"]
    equipped = set(build["equippedPerkKeys"])
    allModKeys = set()
    for w in build["weapons"]:
        for star in ("1star", "2star", "3star", "4star"):
            bis = w["legendaryMods"][star]["bis"]
            if bis:
                allModKeys.add(bis["modKey"])
    for star in ("1star", "2star", "3star", "4star"):
        bis = build["armor"]["legendaryMods"][star]["bis"]
        if bis:
            allModKeys.add(bis["modKey"])

    if race == "human":
        for s in specialOrder:
            for p in build["perksByStat"][s]:
                assert not p["isGhoulOnly"], f"[{label}] Ghoul-only perk {p['name']} leaked into Human build!"
        for mk in allModKeys:
            assert "lucid" not in mk and "ferals" not in mk and "glowing" not in mk, (
                f"[{label}] Ghoul-only mod {mk} leaked into Human build!"
            )
    elif race == "ghoul":
        for badPerk in ("nerd_rage", "rejuvenated", "thirst_quencher", "serendipity"):
            assert badPerk not in equipped, f"[{label}] Human-only perk {badPerk} leaked into Ghoul build!"
        for mk in allModKeys:
            assert "overeaters" not in mk and "rejuvenators" not in mk and "unyielding" not in mk and "bolstering" not in mk, (
                f"[{label}] Human-only mod {mk} leaked into Ghoul build!"
            )

    coreMuts = {m["mutationKey"] for m in build["mutations"]["core"]}
    assert not ("herbivore" in coreMuts and "carnivore" in coreMuts), f"[{label}] Herbivore + Carnivore conflict!"
    if "energy" in build["summary"]["damageTypes"]:
        assert "grounded" not in coreMuts, f"[{label}] Grounded leaked into Energy build!"


def formatSpecialLine(build: dict[str, Any]) -> str:
    parts = []
    for s in specialOrder:
        st = build["special"]["stats"][s]
        bonus = f"+{st['legendaryBonus']}" if st["legendaryBonus"] else ""
        ovf = f"(eff {st['effectiveStat']})" if st["hasOverflow"] else ""
        parts.append(f"{s}={st['base']}{bonus}[{st['usedPerkPoints']}/{st['perkSlots']}]{ovf}")
    return " | ".join(parts)


def runStage3Tests() -> int:
    t0 = time.perf_counter()
    gen = BuildGenerator()
    initMs = (time.perf_counter() - t0) * 1000.0
    rules = json.loads(defaultSynergyRulesPath.read_text(encoding="utf-8"))

    print(f"BuildGenerator initialized in {initMs:.1f} ms")
    print("\n=== 1. VETERAN 5-BUILD BENCHMARK GRADING ===")

    allOverlapScores: list[float] = []
    for fx in rules["benchmarkFixtures"]:
        tStart = time.perf_counter()
        req = BuildRequest(
            raceProfile=fx["inputs"]["raceProfile"],
            weapons=fx["inputs"]["weapons"],
            armorPreference=fx["inputs"]["armorPreference"],
            optimizationMode=fx["inputs"]["mode"],
        )
        build = gen.generateBuild(req)
        solveMs = (time.perf_counter() - tStart) * 1000.0
        assertHardInvariants(build, fx["id"])

        equipped = set(build["equippedPerkKeys"])
        expectedPerks = set(fx["expectedCorePerks"])
        matched = sorted(expectedPerks & equipped)
        missed = sorted(expectedPerks - equipped)
        overlapPct = (len(matched) / max(1, len(expectedPerks))) * 100.0
        allOverlapScores.append(overlapPct)

        # Verify key BiS gear assertions
        topArmor = build["armor"]["rankedSets"][0]["setKey"]
        arm1 = build["armor"]["legendaryMods"]["1star"]["bis"]["modKey"]
        arm4 = build["armor"]["legendaryMods"]["4star"]["bis"]["modKey"]
        weap1 = build["weapons"][0]["legendaryMods"]["1star"]["bis"]["modKey"]
        weap4 = build["weapons"][0]["legendaryMods"]["4star"]["bis"]["modKey"]

        if fx.get("expectedArmor1Star"):
            assert arm1 == fx["expectedArmor1Star"], f"[{fx['id']}] Expected armor 1* {fx['expectedArmor1Star']}, got {arm1}"
        if fx.get("expectedPA1Star"):
            assert arm1 == fx["expectedPA1Star"], f"[{fx['id']}] Expected PA 1* {fx['expectedPA1Star']}, got {arm1}"
        if fx.get("expectedArmor4Star"):
            assert arm4 == fx["expectedArmor4Star"], f"[{fx['id']}] Expected armor 4* {fx['expectedArmor4Star']}, got {arm4}"
        if fx.get("expectedWeapon1Star"):
            assert weap1 == fx["expectedWeapon1Star"], f"[{fx['id']}] Expected weapon 1* {fx['expectedWeapon1Star']}, got {weap1}"
        if fx.get("expectedWeapon4Star"):
            assert weap4 == fx["expectedWeapon4Star"], f"[{fx['id']}] Expected weapon 4* {fx['expectedWeapon4Star']}, got {weap4}"
        if fx.get("expectedArmorSet"):
            assert topArmor == fx["expectedArmorSet"], f"[{fx['id']}] Expected armor set {fx['expectedArmorSet']}, got {topArmor}"
        if fx.get("expectedPASet"):
            assert topArmor == fx["expectedPASet"], f"[{fx['id']}] Expected PA set {fx['expectedPASet']}, got {topArmor}"
        if fx.get("expectedPrimaryOverflowStat"):
            ovStat = fx["expectedPrimaryOverflowStat"]
            assert build["special"]["stats"][ovStat]["effectiveStat"] == 20, (
                f"[{fx['id']}] Expected {ovStat}=20 overflow, got {build['special']['stats'][ovStat]}"
            )

        legNames = [lp["name"] for lp in build["legendaryPerks"]]
        print(f"\n[{fx['id']}] ({solveMs:.2f} ms) - Core Perk Overlap: {len(matched)}/{len(expectedPerks)} ({overlapPct:.1f}%)")
        print(f"  SPECIAL : {formatSpecialLine(build)} | Total Used: {build['special']['totalUsedPerkPoints']}/{build['special']['totalPerkSlots']}")
        print(f"  LegPerks: {', '.join(legNames)}")
        print(f"  Gear    : Weapon1={build['weapons'][0]['name']} ({weap1} / {weap4}) | Armor1st={topArmor} ({arm1} / {arm4})")
        if missed:
            print(f"  Missed  : {missed}")

    avgOverlap = sum(allOverlapScores) / len(allOverlapScores)
    print(f"\nAverage 5-Build Core Perk Overlap: {avgOverlap:.1f}%")
    assert avgOverlap >= 80.0, f"Average core perk overlap {avgOverlap:.1f}% below 80% target!"

    print("\n=== 2. EXTRA META SCENARIOS ===")
    extraScenarios = [
        (
            "Ghoul Energy Raid (V63-BERTHA + Gauss Minigun, Vulcan PA)",
            BuildRequest(raceProfile="ghoul_high_feral", weapons=["v63_bertha", "gauss_minigun"], armorPreference="auto", optimizationMode="general_optimized"),
        ),
        (
            "Human Low-HP Fixer Commando (Min/Max)",
            BuildRequest(raceProfile="human_low_health", weapons=["the_fixer"], armorPreference="regular", optimizationMode="min_max"),
        ),
        (
            "Human Full-HP Fire Bow (Burning Love)",
            BuildRequest(raceProfile="human_full_health", weapons=["burning_love"], armorPreference="regular", optimizationMode="general_optimized"),
        ),
        (
            "Ghoul Patch 72 Cryo Auto-Pick (Min/Max)",
            BuildRequest(raceProfile="ghoul_high_feral", weapons=[], damageFocus="cryo", weaponCategory="commando", armorPreference="regular", optimizationMode="min_max"),
        ),
    ]

    for title, req in extraScenarios:
        tStart = time.perf_counter()
        build = gen.generateBuild(req)
        solveMs = (time.perf_counter() - tStart) * 1000.0
        assertHardInvariants(build, title)
        wSummary = ", ".join(
            f"{w['name']} [{w['legendaryMods']['1star']['bis']['name']}/{w['legendaryMods']['2star']['bis']['name']}/{w['legendaryMods']['3star']['bis']['name']}/{w['legendaryMods']['4star']['bis']['name']}]"
            for w in build["weapons"]
        )
        aTop = build["armor"]["rankedSets"][0]["name"]
        aMods = "/".join(build["armor"]["legendaryMods"][f"{i}star"]["bis"]["name"] for i in range(1, 5))
        print(f"\n[{title}] ({solveMs:.2f} ms)")
        print(f"  SPECIAL : {formatSpecialLine(build)}")
        print(f"  Weapons : {wSummary}")
        print(f"  Armor   : 1st={aTop} [{aMods}] | 2nd={build['armor']['rankedSets'][1]['name']} | 3rd={build['armor']['rankedSets'][2]['name']}")
        print(f"  UA / BP : {build['underarmor']['styleName']} + {build['underarmor']['liningName']} | Backpack: {build['backpack']['modName']}")

    print("\nALL STAGE 3 SOLVER TESTS PASSED!")
    return 0


if __name__ == "__main__":
    raise SystemExit(runStage3Tests())
