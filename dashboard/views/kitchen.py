"""
Interactive Wasteland Kitchen page (`/kitchen`).

High-value Fallout 76 cooking & buff planner powered by:
- `database/kitchen_db.py` (`data/kitchen_recipes.db` synced from live `FWDekker/fo76-dumps`)
- `database/map_spawns_db.py` & `dashboard/map_component.py` (live embedded Appalachia spawn map)

Features:
- Herbivore / Carnivore / Base diet toggle + Strange in Numbers (2.5x) live buff scaling
- Multi-step recursive crafting trees (e.g., Black-Eyed Susan's Soothin', Company Tea)
- Flattened Total Base Ingredients Shopping List scaled by Craft Quantity
- 1-click ingredient & creature-meat spawn highlighting on an embedded Appalachia Map,
  with clear badges for Event / C.A.M.P.-only plans and ingredients.
"""

from __future__ import annotations

from html import escape
from pathlib import Path
from typing import Any

import pandas as pd
import streamlit as st

from dashboard.auth import getActiveThemeKey
from dashboard.icons import renderPageHeading
from dashboard.map_component import renderAppalachiaMap
from dashboard.theme import isMobileRequest, resolveThemeTokens
from database.kitchen_db import (
    KitchenDB,
    buffCategoryLabels,
    computeDietMultiplier,
    defaultKitchenDBPath,
    formatBuffEffectText,
)
from database.map_spawns_db import MapSpawnsDB


activeThemeKey = getActiveThemeKey()
themeTokens = resolveThemeTokens(activeThemeKey)
isMobile = isMobileRequest()


def _fileStamp(pathObj: Path) -> float:
    return pathObj.stat().st_mtime if pathObj.exists() else 0.0


@st.cache_data(show_spinner=False)
def _loadCachedKitchenCatalog(dbStamp: float) -> tuple[dict[str, str], list[dict[str, Any]], dict[str, dict[str, Any]]]:
    _ = dbStamp
    db = KitchenDB()
    if not db.isAvailable():
        return {}, [], {}
    return db.getMetadata(), db.listRecipes(), db.getIngredientMap()


@st.cache_resource(show_spinner=False)
def _getMapSpawnsDB() -> MapSpawnsDB:
    return MapSpawnsDB()


def _injectKitchenCSS() -> None:
    st.markdown(
        """
        <style>
        .t76-kitchen-buff-row {
            display: flex;
            flex-wrap: wrap;
            gap: 0.4rem;
            margin: 0.45rem 0 0.65rem 0;
        }
        .t76-kitchen-buff-pill {
            display: inline-block;
            background: rgba(56, 217, 117, 0.14);
            border: 1px solid rgba(56, 217, 117, 0.42);
            color: #9ef5bd;
            border-radius: 999px;
            padding: 0.22rem 0.65rem;
            font-size: 0.83rem;
            font-weight: 700;
        }
        .t76-kitchen-diet-pill {
            display: inline-block;
            border-radius: 999px;
            padding: 0.16rem 0.55rem;
            font-size: 0.74rem;
            font-weight: 700;
            text-transform: uppercase;
            letter-spacing: 0.04em;
        }
        .t76-diet-herb {
            background: rgba(56, 217, 117, 0.16);
            border: 1px solid rgba(56, 217, 117, 0.42);
            color: #7effad;
        }
        .t76-diet-carn {
            background: rgba(239, 68, 68, 0.16);
            border: 1px solid rgba(239, 68, 68, 0.42);
            color: #fca5a5;
        }
        .t76-diet-neut {
            background: rgba(78, 168, 222, 0.16);
            border: 1px solid rgba(78, 168, 222, 0.42);
            color: #9cd4f7;
        }
        .t76-tree-wrap {
            background: rgba(13, 20, 28, 0.76);
            border: 1px solid rgba(148, 163, 184, 0.22);
            border-radius: 10px;
            padding: 0.7rem 0.85rem;
            font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
            font-size: 0.82rem;
            line-height: 1.55;
            overflow-x: auto;
        }
        .t76-tree-node {
            padding-left: calc(var(--depth, 0) * 1.15rem);
            border-left: 1px dashed rgba(242, 193, 78, 0.28);
            margin-left: calc(var(--depth, 0) * 0.2rem);
        }
        .t76-tree-craft-badge {
            display: inline-block;
            background: rgba(242, 193, 78, 0.16);
            color: #ffd97d;
            border: 1px solid rgba(242, 193, 78, 0.42);
            border-radius: 4px;
            padding: 0 0.34rem;
            font-size: 0.67rem;
            font-weight: 700;
            margin-left: 0.35rem;
        }
        .t76-src-badge {
            display: inline-block;
            border-radius: 4px;
            padding: 0.04rem 0.4rem;
            font-size: 0.68rem;
            font-weight: 700;
            letter-spacing: 0.03em;
            margin-left: 0.35rem;
        }
        .t76-src-flora { background: rgba(56, 217, 117, 0.15); color: #86efac; border: 1px solid rgba(56, 217, 117, 0.38); }
        .t76-src-creature { background: rgba(249, 115, 22, 0.15); color: #fdba74; border: 1px solid rgba(249, 115, 22, 0.38); }
        .t76-src-event { background: rgba(239, 68, 68, 0.16); color: #fca5a5; border: 1px solid rgba(239, 68, 68, 0.42); }
        .t76-src-other { background: rgba(78, 168, 222, 0.15); color: #93c5fd; border: 1px solid rgba(78, 168, 222, 0.35); }
        </style>
        """,
        unsafe_allow_html=True,
    )


def _renderTreeNodesHTML(nodes: list[dict[str, Any]], craftQty: int, depth: int = 0) -> str:
    """Recursively builds clean HTML lines for a multi-step Fallout 76 cooking tree."""
    parts: list[str] = []
    for node in nodes:
        scaledQty = int(node.get("qty", 1)) * craftQty
        nameEsc = escape(str(node.get("name", "")))
        isCraft = bool(node.get("isCraftable"))
        branchChar = "├─ " if depth > 0 else "• "
        badge = "<span class='t76-tree-craft-badge'>CRAFTABLE</span>" if isCraft else ""
        parts.append(
            f"<div class='t76-tree-node' style='--depth:{depth};'>"
            f"<span style='opacity:0.55;'>{branchChar}</span>"
            f"<strong style='color:var(--m76-accent,#f2c14e);'>{scaledQty:,}x</strong> {nameEsc}{badge}"
            f"</div>"
        )
        children = node.get("children") or []
        if children:
            parts.append(_renderTreeNodesHTML(children, craftQty, depth + 1))
    return "".join(parts)


def _resolveMapMarkersForIngredient(
    ingInfo: dict[str, Any],
    mapDB: MapSpawnsDB,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Fetches live spawn clusters & Top 6 farming spots for a mapped kitchen ingredient."""
    slug = str(ingInfo.get("mapEntitySlug") or "").strip()
    if not slug or not mapDB.isAvailable():
        return [], []
    entRows = mapDB.getEntitiesBySlugs([slug])
    if not entRows:
        return [], []

    entIDs = [int(e["id"]) for e in entRows]
    clusters = mapDB.getClustersForEntities(
        entIDs,
        guaranteedOnly=False,
        includeInteriors=True,
        maxClusters=80,
    )

    markers: list[dict[str, Any]] = []
    topSpots: list[dict[str, Any]] = []
    for c in clusters:
        isInt = bool(c.get("is_interior"))
        spawnCnt = int(c.get("spawn_count") or 1)
        guarCnt = int(c.get("guaranteed_count") or 0)
        maxChance = float(c.get("max_chance") or 1.0)
        poiLabel = str(c.get("nearest_poi") or c.get("space_name") or "Appalachia")
        entName = str(c.get("entity_name") or ingInfo.get("mapEntityName") or ingInfo.get("name") or "")
        entCat = str(c.get("entity_category") or "")

        unitTxt = f"~{spawnCnt:,} scrap yield" if entCat == "Scrap Component" else f"{spawnCnt:,} {'spawn' if spawnCnt == 1 else 'spawns'}"
        chanceTxt = f"{guarCnt:,} guaranteed" if guarCnt > 0 else f"Up to {int(round(maxChance * 100))}% chance"
        locTxt = f"Interior ({c['space_name']})" if isInt else f"Near {poiLabel}"

        markers.append(
            {
                "id": f"kit_{c['id']}",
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
        poiLabel = str(c.get("nearest_poi") or c.get("space_name") or "Appalachia")
        entCat = str(c.get("entity_category") or "")
        spawnCnt = int(c.get("spawn_count") or 1)
        topSpots.append(
            {
                "id": f"kit_{c['id']}",
                "title": poiLabel,
                "detail": f"{spawnCnt:,} {'yield' if entCat == 'Scrap Component' else 'spawns'} • "
                + ("Interior" if isInt else "Exterior"),
                "pixelX": float(c["pixel_x"]),
                "pixelY": float(c["pixel_y"]),
            }
        )
    return markers, topSpots


def _sourceBadgeHTML(sourceType: str) -> str:
    badgeMap = {
        "world_flora": ("FLORA", "t76-src-flora"),
        "creature_drop": ("CREATURE DROP", "t76-src-creature"),
        "event_camp": ("EVENT / C.A.M.P. ONLY", "t76-src-event"),
        "water_camp": ("WATER / C.A.M.P.", "t76-src-other"),
        "scrap": ("SCRAP", "t76-src-other"),
        "world_item": ("WORLD / VENDOR", "t76-src-other"),
    }
    lbl, cls = badgeMap.get(sourceType, ("ITEM", "t76-src-other"))
    return f"<span class='t76-src-badge {cls}'>{lbl}</span>"


# ---------------------------------------------------------------------------
# Main Page Render
# ---------------------------------------------------------------------------

_injectKitchenCSS()
renderPageHeading(
    "kitchen",
    "Wasteland Kitchen",
    "High-value Fallout 76 buff recipes with Herbivore/Carnivore scaling, multi-step crafting trees, total base ingredient counts, and live spawn map pins.",
)

kitchenMeta, allRecipes, ingredientMap = _loadCachedKitchenCatalog(_fileStamp(defaultKitchenDBPath))
if not allRecipes:
    st.warning(
        "The Wasteland Kitchen recipe database (`data/kitchen_recipes.db`) has not been synced yet. "
        "Run `python collectors/sync_kitchen_db.py` on the server to populate live recipes."
    )
    st.stop()

mapDB = _getMapSpawnsDB()

# --- Global Diet, Mutation & Filter Bar ---
with st.container(border=True):
    f1, f2, f3, f4 = st.columns([1.35, 1.05, 1.15, 1.25], vertical_alignment="bottom")

    dietDisplayMap = {
        "herbivore": "Herbivore (2x)",
        "carnivore": "Carnivore (2x)",
        "base": "Base (1x)",
    }
    selectedDiet = f1.segmented_control(
        "Diet / Mutation",
        options=["herbivore", "carnivore", "base"],
        default="herbivore",
        format_func=lambda k: dietDisplayMap[k],
        key="kit_diet_mode",
    )
    if not selectedDiet:
        selectedDiet = "herbivore"

    hasStrangeInNumbers = f2.toggle(
        "Strange in Numbers (2.5x)",
        value=True,
        help="Increases positive Herbivore / Carnivore food buffs by an extra +25% when teamed with mutated players (2.5x total).",
        key="kit_sin_toggle",
    )

    buffFilterOptions = ["all"] + list(buffCategoryLabels.keys())
    selectedBuffCat = f3.selectbox(
        "Buff Category",
        options=buffFilterOptions,
        format_func=lambda k: "All High-Value Buffs" if k == "all" else buffCategoryLabels[k],
        key="kit_buff_cat",
    )

    searchQuery = f4.text_input(
        "Search Recipes or Ingredients",
        placeholder="e.g. Susan, Blight, Cranberry, Yao Guai...",
        key="kit_search_q",
    ).strip().lower()

    optRow1, optRow2 = st.columns([1.3, 1.7], vertical_alignment="center")
    featuredOnly = optRow1.toggle(
        f"Featured Meta Recipes Only ({kitchenMeta.get('featured_count', '43')})",
        value=True,
        help="Turn off to browse all 159 craftable buff food & drink recipes in the game.",
        key="kit_featured_only",
    )
    hideOppositeDiet = optRow2.toggle(
        "Hide blocked opposite-diet recipes",
        value=True,
        disabled=(selectedDiet == "base"),
        help="When Herbivore is active, hides Carnivore-only meat recipes (and vice versa).",
        key="kit_hide_opposite",
    )

# Filter recipes cleanly
filteredRecipes: list[dict[str, Any]] = []
for r in allRecipes:
    if featuredOnly and not r["isFeatured"]:
        continue
    if hideOppositeDiet and selectedDiet in ("herbivore", "carnivore"):
        if r["dietType"] not in (selectedDiet, "neutral"):
            continue
    if selectedBuffCat != "all" and selectedBuffCat not in r["buffCategories"]:
        continue
    if searchQuery:
        haystack = (
            r["name"].lower()
            + " "
            + " ".join(r["baseTotals"].keys()).lower()
            + " "
            + " ".join(e.get("shortLabel", "") for e in r["effects"]).lower()
        )
        if searchQuery not in haystack:
            continue
    filteredRecipes.append(r)

# Sort: Featured first, then primary scaled buff value desc, then name
def _recipeSortKey(rec: dict[str, Any]) -> tuple:
    mult = computeDietMultiplier(rec["dietType"], selectedDiet, hasStrangeInNumbers)
    topMag = max((float(e.get("baseMag", 0)) * mult for e in rec["effects"]), default=0.0)
    return (0 if rec["isFeatured"] else 1, -rec["maxTreeDepth"] if rec["name"].startswith("Black-Eyed") else 0, -topMag, rec["name"].lower())


filteredRecipes.sort(key=_recipeSortKey)

if not filteredRecipes:
    st.info("No recipes match your current filter combination. Try switching Diet, clearing Search, or showing all 159 buff recipes.")
    st.stop()

# Recipe selector + craft quantity
selCol, qtyCol = st.columns([3.0, 0.85], vertical_alignment="bottom")
recipeByKey = {r["recipeKey"]: r for r in filteredRecipes}
recipeKeys = [r["recipeKey"] for r in filteredRecipes]


def _formatRecipeLabel(rKey: str) -> str:
    r = recipeByKey[rKey]
    buffPreview = ", ".join(
        formatBuffEffectText(e, r["dietType"], selectedDiet, hasStrangeInNumbers)
        for e in r["effects"][:2]
    )
    treeTag = f" [{r['maxTreeDepth']}-step tree]" if r["maxTreeDepth"] > 1 else ""
    return f"{r['name']} - {buffPreview}{treeTag}"


selectedRecipeKey = selCol.selectbox(
    f"Select Recipe ({len(filteredRecipes)} matching)",
    options=recipeKeys,
    format_func=_formatRecipeLabel,
    key="kit_selected_recipe_key",
)
craftQty = int(
    qtyCol.number_input(
        "Craft Qty",
        min_value=1,
        max_value=50,
        value=1,
        step=1,
        key="kit_craft_qty",
    )
)

recipe = recipeByKey[selectedRecipeKey]

# Auto-pick the first mappable ingredient whenever the user switches to a different recipe
if st.session_state.get("kit_lastRecipeKey") != selectedRecipeKey:
    st.session_state["kit_lastRecipeKey"] = selectedRecipeKey
    st.session_state["kitMapFocusPixel"] = None
    st.session_state["kitMapFocusNonce"] = ""
    firstMapped = ""
    for bName in recipe["baseTotals"]:
        info = ingredientMap.get(bName, {})
        if info.get("mapEntitySlug") and bName.lower() not in ("wood",):
            firstMapped = bName
            break
    if not firstMapped:
        for bName in recipe["baseTotals"]:
            if ingredientMap.get(bName, {}).get("mapEntitySlug"):
                firstMapped = bName
                break
    st.session_state["kit_selectedIngredient"] = firstMapped

# --- Main 2-Column Interactive Workspace: Recipe Tree & Totals | Live Appalachia Map ---
leftCol, rightCol = st.columns([1.18, 1.0], gap="large")

with leftCol:
    with st.container(border=True):
        dietCls = {
            "herbivore": "t76-diet-herb",
            "carnivore": "t76-diet-carn",
            "neutral": "t76-diet-neut",
        }.get(recipe["dietType"], "t76-diet-neut")
        mult = computeDietMultiplier(recipe["dietType"], selectedDiet, hasStrangeInNumbers)
        multLabel = f"{mult:g}x active" if mult > 0 else f"Blocked by {selectedDiet.title()}"

        st.markdown(
            f"<div style='display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:0.4rem;'>"
            f"<h3 style='margin:0;'>{escape(recipe['name'])}</h3>"
            f"<span class='t76-kitchen-diet-pill {dietCls}'>{escape(recipe['dietType'])} • {escape(multLabel)}</span>"
            f"</div>",
            unsafe_allow_html=True,
        )

        # Scaled buff pills
        buffPillsHTML = "".join(
            f"<span class='t76-kitchen-buff-pill'>{escape(formatBuffEffectText(e, recipe['dietType'], selectedDiet, hasStrangeInNumbers))}</span>"
            for e in recipe["effects"]
        )
        st.markdown(f"<div class='t76-kitchen-buff-row'>{buffPillsHTML}</div>", unsafe_allow_html=True)

        if recipe.get("planSourceNote"):
            st.info(f"**Recipe / Acquisition Note:** {recipe['planSourceNote']}")

        # Multi-Step Crafting Tree
        treeTitle = (
            f"Crafting Tree (for {craftQty}x {recipe['name']} - {recipe['maxTreeDepth']} crafting steps)"
            if recipe["maxTreeDepth"] > 1
            else f"Recipe Ingredients (for {craftQty}x {recipe['name']})"
        )
        st.markdown(f"##### {treeTitle}")
        treeHTML = _renderTreeNodesHTML(recipe["tree"], craftQty, depth=0)
        st.markdown(f"<div class='t76-tree-wrap'>{treeHTML}</div>", unsafe_allow_html=True)

    # Flattened Base Ingredients Shopping List with 1-click Map Pin buttons
    with st.container(border=True):
        st.markdown(f"##### Total Base Ingredients Needed ({craftQty}x craft)")
        st.caption("Click any mapped ingredient or creature meat source to plot its live spawn locations on the Appalachia Map.")

        activeIng = st.session_state.get("kit_selectedIngredient", "")
        sortedTotals = sorted(
            recipe["baseTotals"].items(),
            key=lambda kv: (
                0 if ingredientMap.get(kv[0], {}).get("sourceType") == "event_camp" else (1 if ingredientMap.get(kv[0], {}).get("mapEntitySlug") else 2),
                -kv[1],
                kv[0].lower(),
            ),
        )

        for ingName, baseQty in sortedTotals:
            needQty = int(baseQty) * craftQty
            info = ingredientMap.get(
                ingName,
                {"name": ingName, "sourceType": "world_item", "mapEntitySlug": "", "mapEntityName": "", "sourceNote": ""},
            )
            hasMapPin = bool(info.get("mapEntitySlug"))
            isSelected = ingName == activeIng

            cInfo, cAct = st.columns([2.4, 0.95], vertical_alignment="center")
            with cInfo:
                badgeHTML = _sourceBadgeHTML(info.get("sourceType", "world_item"))
                mapTargetTxt = (
                    f" -> Maps to **{info['mapEntityName']}**"
                    if hasMapPin and info.get("mapEntityName", "").lower() != ingName.lower()
                    else ""
                )
                st.markdown(
                    f"**{needQty:,}x {escape(ingName)}**{badgeHTML}",
                    unsafe_allow_html=True,
                )
                noteLine = info.get("sourceNote") or ""
                if noteLine or mapTargetTxt:
                    st.caption(f"{noteLine}{mapTargetTxt}")

            with cAct:
                if hasMapPin:
                    btnLabel = "Showing" if isSelected else "Show on Map"
                    btnType = "primary" if isSelected else "secondary"
                    if st.button(
                        btnLabel,
                        key=f"kit_map_btn_{selectedRecipeKey}_{ingName}",
                        type=btnType,
                        use_container_width=True,
                    ):
                        st.session_state["kit_selectedIngredient"] = ingName
                        st.session_state["kitMapFocusPixel"] = None
                        st.session_state["kitMapFocusNonce"] = f"ing_{ingName}"
                        st.rerun()
                elif info.get("sourceType") == "event_camp":
                    st.caption("Not in wild")
                else:
                    st.caption("No map pin")

with rightCol:
    with st.container(border=True):
        activeIngName = st.session_state.get("kit_selectedIngredient", "")
        activeIngInfo = ingredientMap.get(activeIngName, {})

        if activeIngName and activeIngInfo.get("mapEntitySlug") and mapDB.isAvailable():
            mapEntityLabel = activeIngInfo.get("mapEntityName") or activeIngName
            st.markdown(f"#### Ingredient Spawn Map: {activeIngName}")
            if mapEntityLabel.lower() != activeIngName.lower():
                st.caption(f"Showing Appalachia spawn clusters for **{mapEntityLabel}** (source of {activeIngName}).")
            else:
                st.caption(f"Showing curated Appalachia spawn clusters for **{mapEntityLabel}**.")

            markers, topSpots = _resolveMapMarkersForIngredient(activeIngInfo, mapDB)
            focusPx = st.session_state.get("kitMapFocusPixel")
            focusNonce = st.session_state.get("kitMapFocusNonce", "")

            renderAppalachiaMap(
                markers,
                mapHeightPx=400 if isMobile else 500,
                defaultStyle="classic",
                centerPixel=focusPx,
                initialZoom=0.0 if focusPx is not None else None,
                focusNonce=focusNonce,
                showGridOverlay=False,
                themeKey=activeThemeKey,
                componentKey="t76KitchenEmbeddedMap",
            )

            if topSpots:
                st.markdown("##### Top Farming Spots (click to zoom)")
                spotCols = st.columns(2)
                for idx, spot in enumerate(topSpots):
                    with spotCols[idx % 2]:
                        if st.button(
                            f"{spot['title']} ({spot['detail']})",
                            key=f"kit_spot_{activeIngName}_{idx}",
                            use_container_width=True,
                        ):
                            st.session_state["kitMapFocusPixel"] = (spot["pixelX"], spot["pixelY"])
                            st.session_state["kitMapFocusNonce"] = f"spot_{activeIngName}_{idx}"
                            st.rerun()
        else:
            st.markdown("#### Appalachia Ingredient Spawn Map")
            st.caption("Click **Show on Map** next to any farmable plant, scrap, or creature meat on the left to highlight its spawn locations.")
            renderAppalachiaMap(
                [],
                mapHeightPx=380 if isMobile else 480,
                defaultStyle="classic",
                themeKey=activeThemeKey,
                componentKey="t76KitchenEmbeddedMapEmpty",
            )

# --- Collapsible Comparison Table of All Matching Recipes ---
st.divider()
with st.expander(f"Compare All Matching Recipes ({len(filteredRecipes)})", expanded=False):
    tableRows = []
    for r in filteredRecipes:
        scaledBuffs = ", ".join(
            formatBuffEffectText(e, r["dietType"], selectedDiet, hasStrangeInNumbers)
            for e in r["effects"]
        )
        tableRows.append(
            {
                "Recipe": r["name"],
                "Diet": r["dietType"].title(),
                "Active Buffs": scaledBuffs,
                "Craft Steps": r["maxTreeDepth"],
                "Base Ingredients": len(r["baseTotals"]),
                "Featured": "Yes" if r["isFeatured"] else "",
            }
        )
    st.dataframe(pd.DataFrame(tableRows), hide_index=True, use_container_width=True)

st.caption(
    f"Wasteland Kitchen DB: Game {kitchenMeta.get('game_version', 'N/A')} ({kitchenMeta.get('fo76_dumps_tag', 'N/A')}) • "
    f"{kitchenMeta.get('recipes_count', '0')} buff recipes, {kitchenMeta.get('ingredients_count', '0')} base ingredients "
    f"({kitchenMeta.get('mapped_ingredients_count', '0')} live map-linked) • "
    f"Sources: FWDekker/fo76-dumps & Mappalachia."
)
