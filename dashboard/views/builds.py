"""
Interactive Fallout 76 Builds & Synergy Generator page (`/builds`).

Powered by:
- `database/builds_db.py` (`data/builds_mechanics.db` + `data/builds_overrides.json`)
- `utils/build_generator.py` (`data/builds_synergy_rules.json`)

Includes an Admin-only Live Overrides Editor tab so verified patch adjustments
can be saved directly to `data/builds_overrides.json` without editing code or
losing changes on future game-data syncs.
"""

from __future__ import annotations

from datetime import datetime, timezone
from html import escape
import json
from pathlib import Path
import time
from typing import Any

import streamlit as st

from dashboard.auth import isAdminUser
from dashboard.icons import renderPageHeading
from database.builds_db import (
    BuildsDB,
    defaultBuildsDBPath,
    defaultBuildsOverridesPath,
    specialNames,
    specialOrder,
)
from utils.build_generator import BuildGenerator, BuildRequest, defaultSynergyRulesPath


# Quick veteran presets so players can test real endgame setups in one click
quickPresetCatalog: list[dict[str, Any]] = [
    {
        "label": "Ghoul Stealth Commando",
        "raceProfile": "ghoul_high_feral",
        "weapons": ["elders_mark", "anchorage_ace"],
        "damageFocus": "auto",
        "weaponCategory": "auto",
        "armorPreference": "regular",
        "stealthChoice": "Yes",
        "optimizationMode": "general_optimized",
    },
    {
        "label": "Human Low-HP Vulcan Raid",
        "raceProfile": "human_low_health",
        "weapons": ["gauss_minigun"],
        "damageFocus": "auto",
        "weaponCategory": "auto",
        "armorPreference": "vulcan_power_armor",
        "stealthChoice": "No",
        "optimizationMode": "general_optimized",
    },
    {
        "label": "Ghoul Red Terror Fire",
        "raceProfile": "ghoul_high_feral",
        "weapons": ["red_terror"],
        "damageFocus": "fire",
        "weaponCategory": "auto",
        "armorPreference": "brotherhood_recon_armor",
        "stealthChoice": "No",
        "optimizationMode": "general_optimized",
    },
    {
        "label": "Ghoul Energy Vulcan PA",
        "raceProfile": "ghoul_high_feral",
        "weapons": ["v63_bertha", "gauss_minigun"],
        "damageFocus": "energy",
        "weaponCategory": "auto",
        "armorPreference": "auto",
        "stealthChoice": "Auto",
        "optimizationMode": "general_optimized",
    },
    {
        "label": "Ghoul 0% Feral Melee",
        "raceProfile": "ghoul_zero_feral_melee",
        "weapons": ["v63_zweihaender", "auto_axe"],
        "damageFocus": "melee",
        "weaponCategory": "melee",
        "armorPreference": "thorn_armor",
        "stealthChoice": "Yes",
        "optimizationMode": "min_max",
    },
    {
        "label": "Human Low-HP Fixer Min/Max",
        "raceProfile": "human_low_health",
        "weapons": ["the_fixer"],
        "damageFocus": "ballistic",
        "weaponCategory": "commando",
        "armorPreference": "secret_service_armor",
        "stealthChoice": "Yes",
        "optimizationMode": "min_max",
    },
]

specialAccentColors: dict[str, str] = {
    "S": "#5cb874",
    "P": "#b89f5d",
    "E": "#4ea8de",
    "C": "#d9824c",
    "I": "#88a096",
    "A": "#c87f6b",
    "L": "#9b84c7",
}


def _fileMtimeStamp(pathObj: Path) -> float:
    return pathObj.stat().st_mtime if pathObj.exists() else 0.0


@st.cache_resource(show_spinner=False)
def _loadCachedGenerator(dbStamp: float, overridesStamp: float, rulesStamp: float) -> BuildGenerator:
    """Caches the in-memory BuildGenerator; auto-reloads whenever DB, overrides, or rules change."""
    _ = (dbStamp, overridesStamp, rulesStamp)
    return BuildGenerator()


def _checkLiveAdmin() -> bool:
    """Checks whether the signed-in Discord user holds Admin privileges."""
    sessionUser = st.session_state.get("discord_user")
    if not sessionUser:
        return False
    return bool(isAdminUser(sessionUser))


def _injectBuildsPageCSS() -> None:
    st.markdown(
        """
        <style>
        .t76-build-kpi-row {
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
            gap: 0.65rem;
            margin-bottom: 0.9rem;
        }
        .t76-build-kpi {
            background: rgba(16, 26, 38, 0.72);
            border: 1px solid rgba(242, 193, 78, 0.22);
            border-radius: 10px;
            padding: 0.65rem 0.85rem;
        }
        .t76-build-kpi-label {
            font-size: 0.74rem;
            text-transform: uppercase;
            letter-spacing: 0.05em;
            opacity: 0.75;
        }
        .t76-build-kpi-val {
            font-size: 1.15rem;
            font-weight: 700;
            color: var(--m76-accent, #f2c14e);
            margin-top: 0.12rem;
        }
        .t76-special-grid {
            display: grid;
            grid-template-columns: repeat(7, minmax(0, 1fr));
            gap: 0.55rem;
            margin-top: 0.5rem;
        }
        @media (max-width: 1180px) {
            .t76-special-grid {
                grid-template-columns: repeat(auto-fit, minmax(170px, 1fr));
            }
        }
        .t76-special-col {
            background: rgba(13, 20, 28, 0.78);
            border: 1px solid rgba(148, 163, 184, 0.22);
            border-radius: 10px;
            padding: 0.55rem;
            display: flex;
            flex-direction: column;
            gap: 0.38rem;
        }
        .t76-special-hdr {
            display: flex;
            justify-content: space-between;
            align-items: baseline;
            border-bottom: 2px solid var(--col-accent, #f2c14e);
            padding-bottom: 0.3rem;
            margin-bottom: 0.15rem;
        }
        .t76-special-letter {
            font-size: 1.18rem;
            font-weight: 800;
            color: var(--col-accent, #f2c14e);
        }
        .t76-special-num {
            font-size: 0.85rem;
            font-weight: 700;
        }
        .t76-special-sub {
            font-size: 0.72rem;
            opacity: 0.78;
            margin-top: -0.2rem;
            margin-bottom: 0.15rem;
        }
        .t76-overflow-badge {
            display: inline-block;
            background: rgba(242, 193, 78, 0.2);
            color: #ffd97d;
            border: 1px solid rgba(242, 193, 78, 0.5);
            border-radius: 999px;
            padding: 0.02rem 0.38rem;
            font-size: 0.68rem;
            font-weight: 700;
            margin-left: 0.25rem;
        }
        .t76-perk-card {
            background: rgba(255, 255, 255, 0.045);
            border-left: 3px solid var(--col-accent, #f2c14e);
            border-radius: 6px;
            padding: 0.34rem 0.45rem;
            font-size: 0.79rem;
            line-height: 1.25;
        }
        .t76-perk-top {
            display: flex;
            align-items: center;
            justify-content: space-between;
            gap: 0.3rem;
            font-weight: 700;
        }
        .t76-perk-cost {
            background: var(--col-accent, #f2c14e);
            color: #0b1117;
            border-radius: 4px;
            padding: 0.02rem 0.34rem;
            font-size: 0.72rem;
            font-weight: 800;
            flex-shrink: 0;
        }
        .t76-perk-stars {
            color: #f2c14e;
            font-size: 0.72rem;
            letter-spacing: 0.04em;
        }
        .t76-perk-desc {
            font-size: 0.7rem;
            opacity: 0.78;
            margin-top: 0.18rem;
        }
        .t76-ghoul-tag {
            display: inline-block;
            background: rgba(56, 217, 117, 0.18);
            color: #6dff9e;
            border: 1px solid rgba(56, 217, 117, 0.4);
            border-radius: 4px;
            padding: 0 0.28rem;
            font-size: 0.63rem;
            font-weight: 700;
            margin-left: 0.25rem;
        }
        .t76-leg-grid {
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
            gap: 0.55rem;
            margin-top: 0.45rem;
        }
        .t76-leg-card {
            background: rgba(242, 193, 78, 0.08);
            border: 1px solid rgba(242, 193, 78, 0.32);
            border-radius: 9px;
            padding: 0.55rem 0.7rem;
        }
        .t76-mod-row {
            padding: 0.35rem 0.5rem;
            border-radius: 7px;
            background: rgba(255, 255, 255, 0.035);
            border: 1px solid rgba(148, 163, 184, 0.16);
            margin-bottom: 0.35rem;
            font-size: 0.84rem;
        }
        .t76-star-pill {
            color: #f2c14e;
            font-weight: 800;
            margin-right: 0.35rem;
        }
        .t76-alt-text {
            font-size: 0.75rem;
            opacity: 0.74;
            margin-top: 0.15rem;
        }
        .t76-mut-pill {
            display: inline-block;
            padding: 0.2rem 0.55rem;
            border-radius: 999px;
            font-size: 0.78rem;
            font-weight: 600;
            margin: 0.18rem 0.25rem 0.18rem 0;
        }
        .t76-mut-core {
            background: rgba(56, 217, 117, 0.15);
            border: 1px solid rgba(56, 217, 117, 0.4);
            color: #9ef5bd;
        }
        .t76-mut-opt {
            background: rgba(78, 168, 222, 0.15);
            border: 1px solid rgba(78, 168, 222, 0.38);
            color: #9cd4f7;
        }
        .t76-mut-avoid {
            background: rgba(239, 68, 68, 0.15);
            border: 1px solid rgba(239, 68, 68, 0.42);
            color: #fca5a5;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def _applyPresetToSession(preset: dict[str, Any]) -> None:
    st.session_state["bld_raceProfile"] = preset["raceProfile"]
    st.session_state["bld_weapons"] = list(preset["weapons"])
    st.session_state["bld_damageFocus"] = preset["damageFocus"]
    st.session_state["bld_weaponCategory"] = preset["weaponCategory"]
    st.session_state["bld_armorPreference"] = preset["armorPreference"]
    st.session_state["bld_stealthChoice"] = preset["stealthChoice"]
    st.session_state["bld_optimizationMode"] = preset["optimizationMode"]
    for qKey in ("arms_keeper", "traveling_pharmacy", "thru_hiker", "starched_genes", "good_with_salt"):
        st.session_state[f"bld_qol_{qKey}"] = "Auto"


def _resetBuilderSession() -> None:
    """Resets all builder controls to neutral defaults with no build pre-loaded (safe for on_click callbacks)."""
    st.session_state["bld_raceProfile"] = "ghoul_high_feral"
    st.session_state["bld_weapons"] = []
    st.session_state["bld_damageFocus"] = "auto"
    st.session_state["bld_weaponCategory"] = "auto"
    st.session_state["bld_armorPreference"] = "auto"
    st.session_state["bld_stealthChoice"] = "Auto"
    st.session_state["bld_optimizationMode"] = "general_optimized"
    for qKey in ("arms_keeper", "traveling_pharmacy", "thru_hiker", "starched_genes", "good_with_salt"):
        st.session_state[f"bld_qol_{qKey}"] = "Auto"
    st.session_state["bld_activeBuild"] = None
    st.session_state["bld_activeLabel"] = ""
    st.session_state["bld_solveMs"] = 0.0


def _loadVeteranExampleCallback(preset: dict[str, Any], generatorObj: BuildGenerator) -> None:
    """Populates builder inputs and generates a veteran example before widgets instantiate."""
    _applyPresetToSession(preset)
    t0 = time.perf_counter()
    pStealth = None if preset["stealthChoice"] == "Auto" else (preset["stealthChoice"] == "Yes")
    pReq = BuildRequest(
        raceProfile=preset["raceProfile"],
        weapons=list(preset["weapons"]),
        damageFocus=preset["damageFocus"],
        weaponCategory=preset["weaponCategory"],
        armorPreference=preset["armorPreference"],
        preferStealth=pStealth,
        optimizationMode=preset["optimizationMode"],
    )
    st.session_state["bld_activeBuild"] = generatorObj.generateBuild(pReq)
    st.session_state["bld_activeLabel"] = f"Example: {preset['label']}"
    st.session_state["bld_solveMs"] = (time.perf_counter() - t0) * 1000.0


def _formatCopyableBuildSheet(build: dict[str, Any]) -> str:
    """Produces a clean plain-text build card ready to paste into Discord or personal notes."""
    summ = build["summary"]
    spec = build["special"]
    lines: list[str] = [
        f"Terminal76.trade Build Sheet - {summ['raceLabel']} ({summ['optimizationLabel']})",
        f"Engines: {', '.join(e['label'] for e in summ['activeEngines'])}",
        "",
        f"S.P.E.C.I.A.L. (Base {spec['totalBasePoints']}/56 | Perk Points {spec['totalUsedPerkPoints']}/{spec['totalPerkSlots']}):",
    ]
    for s in specialOrder:
        stInfo = spec["stats"][s]
        bonusTxt = f"+{stInfo['legendaryBonus']}" if stInfo["legendaryBonus"] else ""
        ovfTxt = f" (Effective {stInfo['effectiveStat']})" if stInfo["hasOverflow"] else ""
        perkListTxt = ", ".join(f"{p['name']} ({p['pointCost']})" for p in build["perksByStat"][s])
        lines.append(f"  {s} {stInfo['base']}{bonusTxt}{ovfTxt} [{stInfo['usedPerkPoints']}/{stInfo['perkSlots']}]: {perkListTxt}")

    lines.append("")
    lines.append("Legendary Perks (Rank 4):")
    lines.append("  " + ", ".join(lp["name"] for lp in build["legendaryPerks"]))

    lines.append("")
    lines.append("Weapons:")
    for w in build["weapons"]:
        stars = " / ".join(
            (w["legendaryMods"][f"{i}star"]["bis"] or {}).get("name", "N/A")
            for i in range(1, 5)
        )
        lines.append(f"  - {w['name']}: {stars}")
        if w["normalMods"]:
            lines.append(f"    Mods: {', '.join(w['normalMods'])}")

    lines.append("")
    topArmor = build["armor"]["rankedSets"][0]
    aStars = " / ".join(
        (build["armor"]["legendaryMods"][f"{i}star"]["bis"] or {}).get("name", "N/A")
        for i in range(1, 5)
    )
    lines.append(f"Armor (1st BiS): {topArmor['name']} [{aStars}]")
    if topArmor.get("chestSwapNote"):
        lines.append(f"  Chest Swap: {topArmor['chestSwapNote']}")
    if len(build["armor"]["rankedSets"]) >= 2:
        alts = ", ".join(f"#{a['rank']} {a['name']}" for a in build["armor"]["rankedSets"][1:])
        lines.append(f"  Alternatives: {alts}")
    lines.append(f"Underarmor: {build['underarmor']['baseItem']} ({build['underarmor']['styleName']} + {build['underarmor']['liningName']})")
    lines.append(f"Backpack: {build['backpack']['modName']}")

    lines.append("")
    coreMuts = ", ".join(m["name"] for m in build["mutations"]["core"])
    lines.append(f"Mutations ({build['mutations']['diet'].title()}): {coreMuts}")
    topCons = ", ".join(c["name"] for c in build["consumables"][:6])
    lines.append(f"Key Consumables: {topCons}")
    bm = build.get("bobbleheadsAndMagazines") or {}
    topBob = (bm.get("bobbleheads") or [{}])[0].get("name", "")
    topMag = (bm.get("magazines") or [{}])[0].get("name", "")
    if topBob or topMag:
        curTag = " (2x duration with Curator)" if bm.get("curatorActive") else ""
        lines.append(f"Bobblehead & Magazine{curTag}: {topBob} + {topMag}".strip(" +"))
    return "\n".join(lines)


def _renderSpecialAndPerks(build: dict[str, Any]) -> None:
    spec = build["special"]
    st.subheader("S.P.E.C.I.A.L. Allocation & Perk Cards")
    st.caption(
        f"Base points allocated: {spec['totalBasePoints']} / 56 | "
        f"Total perk slots unlocked (with Legendary S.P.E.C.I.A.L.): {spec['totalUsedPerkPoints']} / {spec['totalPerkSlots']}"
    )

    colBlocks: list[str] = []
    for s in specialOrder:
        info = spec["stats"][s]
        accent = specialAccentColors[s]
        bonusStr = f"+{info['legendaryBonus']}" if info["legendaryBonus"] else ""
        ovfBadge = (
            f"<span class='t76-overflow-badge'>EFF {info['effectiveStat']}</span>"
            if info["hasOverflow"]
            else ""
        )
        perkHTMLList: list[str] = []
        for p in build["perksByStat"][s]:
            stars = "★" * int(p["rank"])
            ghoulBadge = "<span class='t76-ghoul-tag'>GHOUL</span>" if p["isGhoulOnly"] else ""
            descClean = escape(p["description"])
            perkHTMLList.append(
                f"<div class='t76-perk-card' style='--col-accent:{accent};' title='{descClean}'>"
                f"<div class='t76-perk-top'>"
                f"<span><span class='t76-perk-cost'>{p['pointCost']}</span> {escape(p['name'])}{ghoulBadge}</span>"
                f"<span class='t76-perk-stars'>{stars}</span>"
                f"</div>"
                f"<div class='t76-perk-desc'>{descClean}</div>"
                f"</div>"
            )
        if not perkHTMLList:
            perkHTMLList.append("<div class='t76-perk-desc'>No perks equipped.</div>")

        colBlocks.append(
            f"<div class='t76-special-col' style='--col-accent:{accent};'>"
            f"<div class='t76-special-hdr'>"
            f"<span class='t76-special-letter'>{s}</span>"
            f"<span class='t76-special-num'>{info['base']}{bonusStr}{ovfBadge}</span>"
            f"</div>"
            f"<div class='t76-special-sub'>{escape(info['name'])} • {info['usedPerkPoints']}/{info['perkSlots']} pts</div>"
            f"{''.join(perkHTMLList)}"
            f"</div>"
        )

    st.markdown(f"<div class='t76-special-grid'>{''.join(colBlocks)}</div>", unsafe_allow_html=True)

    st.markdown("#### Legendary Perk Cards (6 Slots, Rank 4)")
    legBlocks: list[str] = []
    for lp in build["legendaryPerks"]:
        tagLabel = f"SPECIAL +{lp['boostStat']}" if lp["isSpecialBoost"] else "COMBAT / UTILITY"
        legBlocks.append(
            f"<div class='t76-leg-card'>"
            f"<div style='display:flex;justify-content:space-between;align-items:center;'>"
            f"<strong>{escape(lp['name'])}</strong>"
            f"<span class='t76-perk-stars'>★★★★</span>"
            f"</div>"
            f"<div style='font-size:0.72rem;opacity:0.72;margin:0.15rem 0;'>{escape(tagLabel)}</div>"
            f"<div style='font-size:0.78rem;'>{escape(lp['reason'])}</div>"
            f"</div>"
        )
    st.markdown(f"<div class='t76-leg-grid'>{''.join(legBlocks)}</div>", unsafe_allow_html=True)


def _renderWeaponsAndArmor(build: dict[str, Any]) -> None:
    colW, colA = st.columns(2, gap="medium")

    with colW:
        st.subheader("Weapons & Mod Configurations")
        for w in build["weapons"]:
            with st.container(border=True):
                uBadge = " (Named Unique)" if w["isUnique"] else ""
                dmgText = ", ".join(d.title() for d in w["damageTypes"])
                st.markdown(f"#### {w['name']}{uBadge}")
                st.caption(f"Base: {w['baseWeaponName']} | Category: {w['weaponCategory'].title()} | Damage: {dmgText}")
                if w.get("uniqueEffect"):
                    st.info(f"**Unique Effect:** {w['uniqueEffect']}")

                for starNum in range(1, 5):
                    slotObj = w["legendaryMods"][f"{starNum}star"]
                    bis = slotObj["bis"]
                    alts = slotObj["alternatives"]
                    starLabel = "★" * starNum
                    if bis:
                        ovBadge = " [Live Override]" if bis.get("hasOverride") else ""
                        altStr = (
                            f"<div class='t76-alt-text'>2nd / 3rd BiS: {', '.join(escape(a['name']) for a in alts)}</div>"
                            if alts
                            else ""
                        )
                        st.markdown(
                            f"<div class='t76-mod-row'>"
                            f"<span class='t76-star-pill'>{starLabel}</span>"
                            f"<strong>{escape(bis['name'])}</strong>{escape(ovBadge)}<br/>"
                            f"<span style='font-size:0.77rem;opacity:0.86;'>{escape(bis['description'])}</span>"
                            f"{altStr}"
                            f"</div>",
                            unsafe_allow_html=True,
                        )

                if w.get("normalMods"):
                    st.markdown("**Recommended Normal Mods:**")
                    st.markdown(" • ".join(f"`{m}`" for m in w["normalMods"]))

    with colA:
        arm = build["armor"]
        clsTitle = "Power Armor" if arm["armorClass"] == "power_armor" else "Regular Armor"
        st.subheader(f"{clsTitle} (1st, 2nd & 3rd BiS)")
        with st.container(border=True):
            for sRow in arm["rankedSets"]:
                rankPrefix = {1: "1st BiS", 2: "2nd BiS", 3: "3rd BiS"}.get(sRow["rank"], f"#{sRow['rank']}")
                jpTag = " | Jetpack Ready" if sRow["supportsJetpack"] else ""
                st.markdown(f"**{rankPrefix}: {sRow['name']}**{jpTag}")
                st.caption(sRow["setBonus"])
                if sRow["rank"] == 1 and sRow.get("chestSwapNote"):
                    st.success(f"**Unique Chest Option:** {sRow['chestSwapNote']}")

            st.markdown("##### Legendary Mods (Per Piece)")
            for starNum in range(1, 5):
                slotObj = arm["legendaryMods"][f"{starNum}star"]
                bis = slotObj["bis"]
                alts = slotObj["alternatives"]
                starLabel = "★" * starNum
                if bis:
                    ovBadge = " [Live Override]" if bis.get("hasOverride") else ""
                    altStr = (
                        f"<div class='t76-alt-text'>2nd / 3rd BiS: {', '.join(escape(a['name']) for a in alts)}</div>"
                        if alts
                        else ""
                    )
                    st.markdown(
                        f"<div class='t76-mod-row'>"
                        f"<span class='t76-star-pill'>{starLabel}</span>"
                        f"<strong>{escape(bis['name'])}</strong>{escape(ovBadge)}<br/>"
                        f"<span style='font-size:0.77rem;opacity:0.86;'>{escape(bis['description'])}</span>"
                        f"{altStr}"
                        f"</div>",
                        unsafe_allow_html=True,
                    )

            if arm.get("normalMods"):
                st.markdown("##### Normal Armor Mods")
                for slotName, modList in arm["normalMods"].items():
                    st.markdown(f"- **{slotName.title()}:** {', '.join(modList)}")

        with st.container(border=True):
            ua = build["underarmor"]
            bp = build["backpack"]
            st.markdown("#### Underarmor & Backpack")
            st.markdown(
                f"- **Underarmor:** {ua['baseItem']} with `{ua['styleName']}` + `{ua['liningName']}`  \n"
                f"  *{ua['bonus']}*"
            )
            if ua.get("paNote"):
                st.caption(ua["paNote"])
            st.markdown(f"- **Backpack Mod:** `{bp['modName']}` - {bp['reason']}")
            if bp.get("paNote"):
                st.caption(bp["paNote"])


def _renderMutationsAndConsumables(build: dict[str, Any]) -> None:
    colM, colC = st.columns(2, gap="medium")
    muts = build["mutations"]

    with colM:
        with st.container(border=True):
            st.subheader(f"Mutations ({muts['diet'].title()} Diet)")
            st.markdown("**Core Mutations:**")
            coreHTML = "".join(
                f"<span class='t76-mut-pill t76-mut-core' title='{escape(m['positiveEffect'])} | Neg: {escape(m['negativeEffect'])}'>{escape(m['name'])}</span>"
                for m in muts["core"]
            )
            st.markdown(coreHTML, unsafe_allow_html=True)

            if muts["optional"]:
                st.markdown("**Optional / Preference:**")
                optHTML = "".join(
                    f"<span class='t76-mut-pill t76-mut-opt' title='{escape(m['positiveEffect'])}'>{escape(m['name'])}</span>"
                    for m in muts["optional"]
                )
                st.markdown(optHTML, unsafe_allow_html=True)

            if muts["avoid"]:
                st.markdown("**Avoid On This Build:**")
                avoidHTML = "".join(
                    f"<span class='t76-mut-pill t76-mut-avoid' title='{escape(m['negativeEffect'])}'>{escape(m['name'])}</span>"
                    for m in muts["avoid"]
                )
                st.markdown(avoidHTML, unsafe_allow_html=True)

    with colC:
        with st.container(border=True):
            st.subheader("Key Consumables & Buffs")
            for item in build["consumables"]:
                dietBadge = f" ({item['dietType'].title()})" if item["dietType"] != "any" else ""
                st.markdown(f"- **{item['name']}**{dietBadge}: {item['role']}")

            bm = build.get("bobbleheadsAndMagazines") or {}
            if bm.get("bobbleheads") or bm.get("magazines"):
                st.markdown("##### Bobbleheads & Magazines")
                if bm.get("curatorActive"):
                    st.caption("Curator (1 INT) is equipped: Bobbleheads last 2 hours and Magazines last 1 hour (2x duration).")
                else:
                    st.caption("Optional: slot Curator (1 INT) to double Bobblehead and Magazine durations.")
                for bob in bm.get("bobbleheads", []):
                    st.markdown(f"- **{bob['name']}**: {bob['role']}")
                for mag in bm.get("magazines", []):
                    st.markdown(f"- **{mag['name']}**: {mag['role']}")


def _renderAdminOverridesEditor(buildsDB: BuildsDB) -> None:
    """Admin-only editor for saving live patch corrections to data/builds_overrides.json."""
    st.subheader("Admin Live Mechanics Overrides")
    st.caption(
        "Overrides saved here apply immediately on top of data/builds_mechanics.db and survive future "
        "wiki/ESM syncs without being overwritten."
    )

    if defaultBuildsOverridesPath.exists():
        overridesPayload = json.loads(defaultBuildsOverridesPath.read_text(encoding="utf-8"))
    else:
        overridesPayload = {
            "_meta": {"schemaVersion": 1, "description": "Admin live overrides"},
            "legendary_mods": {},
            "perks": {},
            "legendary_perks": {},
            "weapons": {},
            "armor_sets": {},
            "mutations": {},
            "consumables": {},
        }

    sectionChoice = st.selectbox(
        "Table Section",
        options=["legendary_mods", "mutations", "armor_sets", "weapons"],
        format_func=lambda s: {
            "legendary_mods": "Legendary Mods (1* to 4*)",
            "mutations": "Mutations",
            "armor_sets": "Armor & Power Armor Sets",
            "weapons": "Weapons",
        }[s],
        key="adm_override_section",
    )

    # Load rows from DB (already overlaid with active overrides)
    if sectionChoice == "legendary_mods":
        rows = buildsDB.listLegendaryMods()
        keyCol = "modKey"
        labelFn = lambda r: f"[{r['slotType']} {r['starTier']}*] {r['name']} ({r['modKey']})" + (" [OVERRIDDEN]" if r.get("hasOverride") else "")
    elif sectionChoice == "mutations":
        rows = buildsDB.listMutations()
        keyCol = "mutationKey"
        labelFn = lambda r: f"{r['name']} ({r['mutationKey']})" + (" [OVERRIDDEN]" if r.get("hasOverride") else "")
    elif sectionChoice == "armor_sets":
        rows = buildsDB.listArmorSets()
        keyCol = "setKey"
        labelFn = lambda r: f"[{r['armorClass']}] {r['name']} ({r['setKey']})" + (" [OVERRIDDEN]" if r.get("hasOverride") else "")
    else:
        rows = buildsDB.listWeapons()
        keyCol = "weaponKey"
        labelFn = lambda r: f"[{r['weaponCategory']}] {r['name']} ({r['weaponKey']})" + (" [OVERRIDDEN]" if r.get("hasOverride") else "")

    rowByKey = {r[keyCol]: r for r in rows}
    allKeys = list(rowByKey.keys())
    selectedKey = st.selectbox(
        "Select Item to Inspect or Override",
        options=allKeys,
        format_func=lambda k: labelFn(rowByKey[k]),
        key="adm_override_item_key",
    )
    selectedRow = rowByKey[selectedKey]
    sectionDict = overridesPayload.setdefault(sectionChoice, {})
    hasExisting = selectedKey in sectionDict

    if hasExisting:
        st.info(f"Active admin override exists for `{selectedKey}`.")

    with st.form(key=f"adm_override_form_{sectionChoice}_{selectedKey}"):
        updatedFields: dict[str, Any] = {}
        if sectionChoice == "legendary_mods":
            updatedFields["description"] = st.text_area("Live Description", value=selectedRow.get("description", ""), height=90)
            updatedFields["notes"] = st.text_input("Admin Notes", value=selectedRow.get("notes", ""))
            if selectedRow.get("slotType") == "weapon":
                scopeOpts = ["all", "ranged", "melee"]
                curScope = selectedRow.get("weaponScope", "all")
                updatedFields["weaponScope"] = st.selectbox(
                    "Weapon Scope",
                    options=scopeOpts,
                    index=scopeOpts.index(curScope) if curScope in scopeOpts else 0,
                )
        elif sectionChoice == "mutations":
            updatedFields["positiveEffect"] = st.text_area("Positive Effect", value=selectedRow.get("positiveEffect", ""), height=75)
            updatedFields["negativeEffect"] = st.text_area("Negative Effect", value=selectedRow.get("negativeEffect", ""), height=75)
        elif sectionChoice == "armor_sets":
            updatedFields["setBonus"] = st.text_area("Set Bonus / Notes", value=selectedRow.get("setBonus", ""), height=85)
        else:
            updatedFields["uniqueEffect"] = st.text_area("Unique Effect", value=selectedRow.get("uniqueEffect", ""), height=85)

        colSave, colReset = st.columns([1, 1])
        saveClicked = colSave.form_submit_button("Save Live Override", type="primary", use_container_width=True)
        resetClicked = colReset.form_submit_button("Reset to Synced Default", disabled=not hasExisting, use_container_width=True)

        if saveClicked:
            sectionDict[selectedKey] = updatedFields
            overridesPayload.setdefault("_meta", {})["lastUpdatedUTC"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            defaultBuildsOverridesPath.write_text(json.dumps(overridesPayload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            st.cache_resource.clear()
            st.success(f"Saved live override for `{selectedKey}`.")
            st.rerun()

        if resetClicked and hasExisting:
            sectionDict.pop(selectedKey, None)
            overridesPayload.setdefault("_meta", {})["lastUpdatedUTC"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            defaultBuildsOverridesPath.write_text(json.dumps(overridesPayload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            st.cache_resource.clear()
            st.warning(f"Removed override for `{selectedKey}`; reverted to synced DB default.")
            st.rerun()

    # Compact summary of all active overrides
    totalActive = sum(len(v) for k, v in overridesPayload.items() if k != "_meta" and isinstance(v, dict))
    with st.expander(f"View All Active Overrides ({totalActive})", expanded=False):
        st.json({k: v for k, v in overridesPayload.items() if k != "_meta" and v})


# ---------------------------------------------------------------------------
# Main Page Render
# ---------------------------------------------------------------------------

_injectBuildsPageCSS()
renderPageHeading(
    "builds",
    "Builds & Synergy Generator (BETA)",
    "Generate live 2026 Fallout 76 Human & Ghoul loadouts with 56-point S.P.E.C.I.A.L., Legendary Perks, 1*-4* mods, and BiS armor rankings. "
    "This feature is currently in BETA and is being improved and optimised. Please send any suggestions by clicking \"Report a Bug\" at the bottom of the page.",
)

buildsDBCheck = BuildsDB()
if not buildsDBCheck.isAvailable():
    st.warning(
        "The live Builds Mechanics database (`data/builds_mechanics.db`) has not been synced yet. "
        "Run `python collectors/sync_builds_db.py` on the server to populate live game data."
    )
    st.stop()

gen = _loadCachedGenerator(
    _fileMtimeStamp(defaultBuildsDBPath),
    _fileMtimeStamp(defaultBuildsOverridesPath),
    _fileMtimeStamp(defaultSynergyRulesPath),
)
dbMeta = gen.buildsDB.getMetadata()
isAdmin = _checkLiveAdmin()

# Initialize neutral controls on first visit / browser refresh (no preset auto-enabled)
if "bld_raceProfile" not in st.session_state:
    _resetBuilderSession()

# Top Tabs (Admin gets the Live Overrides Editor tab automatically)
if isAdmin:
    tabBuilder, tabAdmin = st.tabs(["Build Generator", "Admin: Live Overrides"])
else:
    tabBuilder = st.container()
    tabAdmin = None

with tabBuilder:
    raceOptions = list(gen.rules["raceProfiles"].keys())
    raceLabels = {k: v["label"] for k, v in gen.rules["raceProfiles"].items()}

    optOptions = list(gen.rules["optimizationModes"].keys())
    optLabels = {k: v["label"] for k, v in gen.rules["optimizationModes"].items()}

    # Build clean weapon option list (signature meta uniques first, then all other live weapons)
    sigKeys = list(gen.rules.get("signatureWeapons", {}).keys())
    otherKeys = [
        w["weaponKey"]
        for w in sorted(gen.weaponsByKey.values(), key=lambda x: (not x["isUnique"], x["name"].lower()))
        if w["weaponKey"] not in sigKeys
    ]
    allWeaponKeys = [k for k in sigKeys if k in gen.weaponsByKey] + otherKeys

    def formatWeaponOption(wKey: str) -> str:
        w = gen.weaponsByKey[wKey]
        uTag = "Unique, " if w["isUnique"] else ""
        return f"{w['name']} ({uTag}{w['weaponCategory'].title()})"

    # Armor mode options: Auto BiS, Regular, Power Armor, or any specific set
    armorChoiceKeys = ["auto", "regular", "power_armor"] + [
        a["setKey"]
        for a in sorted(gen.armorSetsByKey.values(), key=lambda x: (x["armorClass"], x["name"].lower()))
    ]

    def formatArmorOption(aKey: str) -> str:
        if aKey == "auto":
            return "Auto BiS (Best Regular or PA)"
        if aKey == "regular":
            return "Regular Armor (Auto BiS)"
        if aKey == "power_armor":
            return "Power Armor (Auto BiS)"
        row = gen.armorSetsByKey[aKey]
        clsTag = {"power_armor": "PA", "regular": "Regular", "unique_piece": "Unique Chest"}.get(row["armorClass"], "")
        return f"{row['name']} ({clsTag})"

    # Custom Build Configurator Form with Generate Build button right at the top
    with st.form(key="bld_config_form", border=True):
        hdrLeft, hdrClear, hdrGen = st.columns([2.6, 0.7, 1.1], vertical_alignment="center")
        hdrLeft.markdown("### Configure Your Build")
        hdrClear.form_submit_button("Clear", use_container_width=True, on_click=_resetBuilderSession)
        generateClicked = hdrGen.form_submit_button("Generate Build", type="primary", use_container_width=True)

        r1c1, r1c2, r1c3 = st.columns([1.3, 1.1, 1.2])
        raceChoice = r1c1.selectbox(
            "Race & Playstyle",
            options=raceOptions,
            format_func=lambda k: raceLabels[k],
            key="bld_raceProfile",
        )
        optChoice = r1c2.selectbox(
            "Optimization Mode",
            options=optOptions,
            format_func=lambda k: optLabels[k],
            key="bld_optimizationMode",
        )
        armorChoice = r1c3.selectbox(
            "Armor / Power Armor",
            options=armorChoiceKeys,
            format_func=formatArmorOption,
            key="bld_armorPreference",
        )

        r2c1, r2c2, r2c3, r2c4 = st.columns([2.0, 0.9, 0.9, 0.8])
        selectedWeapons = r2c1.multiselect(
            "Specific Weapon(s) (leave empty to auto-pick BiS by type)",
            options=allWeaponKeys,
            format_func=formatWeaponOption,
            max_selections=3,
            key="bld_weapons",
        )
        dmgFocus = r2c2.selectbox(
            "Damage Focus",
            options=["auto", "ballistic", "energy", "fire", "cryo", "explosive", "melee", "bow"],
            format_func=lambda x: "Auto" if x == "auto" else ("Bow / Arrow" if x == "bow" else x.title()),
            key="bld_damageFocus",
        )
        catFocus = r2c3.selectbox(
            "Weapon Class",
            options=["auto", "commando", "heavy", "rifle", "pistol", "shotgun", "bow", "melee", "unarmed", "explosive"],
            format_func=lambda x: "Auto" if x == "auto" else x.title(),
            key="bld_weaponCategory",
        )
        stealthChoice = r2c4.selectbox(
            "Stealth",
            options=["Auto", "Yes", "No"],
            key="bld_stealthChoice",
        )

        # Optional QoL Pinning expander
        customQoLMap: dict[str, bool] = {}
        with st.expander("Quality-of-Life Staple Overrides (Optional)", expanded=False):
            st.caption("Leave on Auto to follow General Optimized vs. Min/Max rules, or force-keep / drop specific staples.")
            qolItems = [
                ("arms_keeper", "Arms Keeper (STR)"),
                ("traveling_pharmacy", "Traveling Pharmacy (STR)"),
                ("thru_hiker", "Thru-Hiker (END)"),
                ("starched_genes", "Starched Genes (END)"),
                ("good_with_salt", "Good With Salt (INT)"),
            ]
            qCols = st.columns(len(qolItems))
            for qCol, (qKey, qLabel) in zip(qCols, qolItems):
                qVal = qCol.selectbox(qLabel, options=["Auto", "Keep", "Drop"], key=f"bld_qol_{qKey}")
                if qVal == "Keep":
                    customQoLMap[qKey] = True
                elif qVal == "Drop":
                    customQoLMap[qKey] = False

    if generateClicked:
        t0 = time.perf_counter()
        preferStealthVal = None if stealthChoice == "Auto" else (stealthChoice == "Yes")
        buildRequest = BuildRequest(
            raceProfile=raceChoice,
            weapons=list(selectedWeapons),
            damageFocus=dmgFocus,
            weaponCategory=catFocus,
            armorPreference=armorChoice,
            preferStealth=preferStealthVal,
            optimizationMode=optChoice,
            customQoL=customQoLMap,
        )
        st.session_state["bld_activeBuild"] = gen.generateBuild(buildRequest)
        st.session_state["bld_activeLabel"] = "Custom Build"
        st.session_state["bld_solveMs"] = (time.perf_counter() - t0) * 1000.0

    # Optional Veteran Example Starters (collapsed by default, never auto-loaded)
    with st.expander("Or Try a Veteran Example (optional 1-click starter)", expanded=False):
        st.caption("Click any example below to pre-fill the inputs above and generate its loadout.")
        presetCols = st.columns(len(quickPresetCatalog))
        for pCol, preset in zip(presetCols, quickPresetCatalog):
            pCol.button(
                preset["label"],
                use_container_width=True,
                key=f"preset_{preset['label']}",
                on_click=_loadVeteranExampleCallback,
                args=(preset, gen),
            )

    generatedBuild = st.session_state.get("bld_activeBuild")

    if not generatedBuild:
        with st.container(border=True):
            st.markdown("#### Ready to Build")
            st.markdown(
                "Choose your **Race & Playstyle**, **Optimization Mode**, **Armor / Power Armor**, and either pick up to "
                "**3 specific weapons** or choose a **Damage Focus / Weapon Class** above, then click **Generate Build** "
                "at the top right."
            )
            st.caption(
                "The solver calculates a legal 56-point base S.P.E.C.I.A.L. + 6 Legendary Perk loadout, per-piece 1* to 4* "
                "weapon and armor mods, 1st/2nd/3rd BiS armor sets, Underarmor, Backpack, Mutations, and Consumables."
            )
    else:
        activeLabel = st.session_state.get("bld_activeLabel") or "Custom Build"
        solveMs = float(st.session_state.get("bld_solveMs") or 0.0)
        st.success(f"Generated **{activeLabel}** in {solveMs:.2f} ms. Change any input above and click **Generate Build** again to recalculate.")

        # Top KPI & Synergy Highlights Strip
        summ = generatedBuild["summary"]
        spec = generatedBuild["special"]
        topArmorName = generatedBuild["armor"]["rankedSets"][0]["name"]
        enginesText = ", ".join(e["label"] for e in summ["activeEngines"][:3])

        st.markdown(
            f"<div class='t76-build-kpi-row'>"
            f"<div class='t76-build-kpi'><div class='t76-build-kpi-label'>Base S.P.E.C.I.A.L.</div><div class='t76-build-kpi-val'>{spec['totalBasePoints']} / 56</div></div>"
            f"<div class='t76-build-kpi'><div class='t76-build-kpi-label'>Perk Points Used</div><div class='t76-build-kpi-val'>{spec['totalUsedPerkPoints']} / {spec['totalPerkSlots']}</div></div>"
            f"<div class='t76-build-kpi'><div class='t76-build-kpi-label'>1st BiS Armor</div><div class='t76-build-kpi-val'>{escape(topArmorName)}</div></div>"
            f"<div class='t76-build-kpi'><div class='t76-build-kpi-label'>Primary Engines</div><div class='t76-build-kpi-val' style='font-size:0.9rem;'>{escape(enginesText)}</div></div>"
            f"</div>",
            unsafe_allow_html=True,
        )

        with st.expander("Why This Build Synergizes", expanded=True):
            for note in generatedBuild["synergyNotes"]:
                st.markdown(f"- {note}")

        st.divider()
        _renderSpecialAndPerks(generatedBuild)

        st.divider()
        _renderWeaponsAndArmor(generatedBuild)

        st.divider()
        _renderMutationsAndConsumables(generatedBuild)

        st.divider()
        with st.expander("Copyable Build Sheet (Discord / Notes)", expanded=False):
            st.code(_formatCopyableBuildSheet(generatedBuild), language="text")

    st.caption(
        f"Live mechanics DB: Game {dbMeta.get('game_version', 'N/A')} ({dbMeta.get('fo76_dumps_tag', 'N/A')}) • "
        f"{dbMeta.get('perks_count', '0')} perks, {dbMeta.get('legendary_mods_count', '0')} legendary mods, "
        f"{dbMeta.get('weapons_count', '0')} weapons, {dbMeta.get('armor_sets_count', '0')} armor/PA sets • "
        f"Sources: FWDekker/fo76-dumps & Fallout Wiki (CC BY-SA 3.0)."
    )

if isAdmin and tabAdmin is not None:
    with tabAdmin:
        _renderAdminOverridesEditor(gen.buildsDB)
