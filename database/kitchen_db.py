"""
Read-only SQLite query layer and schema for Terminal76.trade's
Wasteland Kitchen high-value buff recipe database (`data/kitchen_recipes.db`).

Strictly isolated from `market_history.db`, `listings.db`, `personal_stash.db`,
`appalachia_spawns.db`, and `builds_mechanics.db`. Built atomically by
`collectors/sync_kitchen_db.py` from live `FWDekker/fo76-dumps` data.
"""

from __future__ import annotations

import json
from pathlib import Path
import sqlite3
from typing import Any


rootDir = Path(__file__).resolve().parent.parent
defaultKitchenDBPath = rootDir / "data" / "kitchen_recipes.db"

# Ordered high-value buff categories shown in Kitchen filters
buffCategoryLabels: dict[str, str] = {
    "xp": "Bonus XP",
    "ap_regen": "AP Regen",
    "max_ap": "Max AP",
    "crit_dmg": "Critical Damage",
    "damage": "Melee & Weapon Dmg",
    "carry_weight": "Carry Weight",
    "max_hp": "Max HP",
    "int": "Intelligence (INT)",
    "str": "Strength (STR)",
    "agi": "Agility (AGI)",
    "luck": "Luck (LCK)",
    "per": "Perception (PER)",
    "end": "Endurance (END)",
    "cha": "Charisma (CHA)",
    "resist": "Resistances",
}


def computeDietMultiplier(
    recipeDietType: str,
    selectedDiet: str,
    hasStrangeInNumbers: bool = False,
) -> float:
    """
    Computes Fallout 76 food/drink buff multiplier for Base, Herbivore, or Carnivore
    with optional Strange in Numbers (+25% positive mutation bonus -> 2.5x total).
    Returns 0.0 when a Carnivore/Herbivore mutation blocks the opposite diet's food.
    """
    rDiet = (recipeDietType or "neutral").lower()
    uDiet = (selectedDiet or "base").lower()

    if uDiet == "base" or rDiet == "neutral":
        return 1.0
    if uDiet == rDiet:
        return 2.5 if hasStrangeInNumbers else 2.0
    return 0.0


def formatBuffEffectText(
    effectObj: dict[str, Any],
    recipeDietType: str,
    selectedDiet: str = "base",
    hasStrangeInNumbers: bool = False,
) -> str:
    """Formats a single buff effect with live scaled magnitude and duration (e.g., '+125% Crit Dmg (30m)')."""
    mult = computeDietMultiplier(recipeDietType, selectedDiet, hasStrangeInNumbers)
    if not effectObj.get("scalesWithDiet", True):
        mult = 1.0

    baseMag = float(effectObj.get("baseMag") or 0.0)
    scaledMag = baseMag * mult
    unit = str(effectObj.get("unit") or "+")
    label = str(effectObj.get("shortLabel") or effectObj.get("label") or "")
    durSec = int(effectObj.get("durationSec") or 0)

    if abs(scaledMag - round(scaledMag)) < 0.05:
        magStr = f"{int(round(scaledMag))}"
    else:
        magStr = f"{scaledMag:.1f}"

    if unit == "%":
        valTxt = f"+{magStr}%"
    else:
        valTxt = f"+{magStr}"

    durTxt = f" ({durSec // 60}m)" if durSec >= 60 else (f" ({durSec}s)" if durSec > 0 else "")
    if mult == 0.0:
        return f"Blocked by {selectedDiet.title()} ({label})"
    return f"{valTxt} {label}{durTxt}"


def initKitchenSchema(conn: sqlite3.Connection) -> None:
    """Creates the indexed Wasteland Kitchen schema on a fresh SQLite connection."""
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS meta (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS recipes (
            recipe_key TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            item_type TEXT NOT NULL DEFAULT 'food',
            diet_type TEXT NOT NULL DEFAULT 'herbivore',
            primary_buff_category TEXT NOT NULL DEFAULT '',
            buff_categories_json TEXT NOT NULL DEFAULT '[]',
            effects_json TEXT NOT NULL DEFAULT '[]',
            tree_json TEXT NOT NULL DEFAULT '[]',
            base_totals_json TEXT NOT NULL DEFAULT '{}',
            max_tree_depth INTEGER NOT NULL DEFAULT 1,
            is_featured INTEGER NOT NULL DEFAULT 0,
            plan_source_note TEXT NOT NULL DEFAULT '',
            form_id TEXT NOT NULL DEFAULT ''
        );
        CREATE INDEX IF NOT EXISTS idx_recipes_diet_cat
            ON recipes(diet_type, primary_buff_category, is_featured DESC, name COLLATE NOCASE);

        CREATE TABLE IF NOT EXISTS ingredients (
            ingredient_key TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            source_type TEXT NOT NULL DEFAULT 'world_item',
            map_entity_slug TEXT NOT NULL DEFAULT '',
            map_entity_name TEXT NOT NULL DEFAULT '',
            source_note TEXT NOT NULL DEFAULT ''
        );
        CREATE INDEX IF NOT EXISTS idx_ingredients_name
            ON ingredients(name COLLATE NOCASE);
        """
    )


def _decodeJSON(rawText: str, fallback: Any) -> Any:
    if not rawText:
        return fallback
    try:
        return json.loads(rawText)
    except (TypeError, ValueError):
        return fallback


class KitchenDB:
    """Lightweight read-only interface for querying curated Fallout 76 buff recipes & ingredients."""

    def __init__(self, dbPath: Path | str | None = None) -> None:
        self.dbPath = Path(dbPath) if dbPath else defaultKitchenDBPath

    def isAvailable(self) -> bool:
        return self.dbPath.exists() and self.dbPath.stat().st_size > 8_192

    def _connectRO(self) -> sqlite3.Connection:
        conn = sqlite3.connect(f"file:{self.dbPath.as_posix()}?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
        return conn

    def getMetadata(self) -> dict[str, str]:
        if not self.isAvailable():
            return {}
        with self._connectRO() as conn:
            rows = conn.execute("SELECT key, value FROM meta").fetchall()
            metaMap = {str(r["key"]): str(r["value"]) for r in rows}
            metaMap["db_size_kb"] = f"{self.dbPath.stat().st_size / 1024:.1f}"
            return metaMap

    def listRecipes(
        self,
        dietFilter: str | None = None,
        buffCategory: str | None = None,
    ) -> list[dict[str, Any]]:
        if not self.isAvailable():
            return []
        clauses = []
        params: list[Any] = []
        if dietFilter and dietFilter.lower() in ("herbivore", "carnivore"):
            clauses.append("(diet_type = ? OR diet_type = 'neutral')")
            params.append(dietFilter.lower())
        whereSQL = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self._connectRO() as conn:
            rawRows = conn.execute(
                f"SELECT * FROM recipes {whereSQL} ORDER BY is_featured DESC, name COLLATE NOCASE",
                params,
            ).fetchall()

        out: list[dict[str, Any]] = []
        catFilterLow = (buffCategory or "").lower()
        for r in rawRows:
            cats = _decodeJSON(r["buff_categories_json"], [])
            if catFilterLow and catFilterLow != "all" and catFilterLow not in cats:
                continue
            out.append(
                {
                    "recipeKey": r["recipe_key"],
                    "name": r["name"],
                    "itemType": r["item_type"],
                    "dietType": r["diet_type"],
                    "primaryBuffCategory": r["primary_buff_category"],
                    "buffCategories": cats,
                    "effects": _decodeJSON(r["effects_json"], []),
                    "tree": _decodeJSON(r["tree_json"], []),
                    "baseTotals": _decodeJSON(r["base_totals_json"], {}),
                    "maxTreeDepth": int(r["max_tree_depth"]),
                    "isFeatured": bool(r["is_featured"]),
                    "planSourceNote": r["plan_source_note"],
                    "formID": r["form_id"],
                }
            )
        return out

    def getIngredientMap(self) -> dict[str, dict[str, Any]]:
        if not self.isAvailable():
            return {}
        with self._connectRO() as conn:
            rawRows = conn.execute("SELECT * FROM ingredients ORDER BY name COLLATE NOCASE").fetchall()
        return {
            r["name"]: {
                "ingredientKey": r["ingredient_key"],
                "name": r["name"],
                "sourceType": r["source_type"],
                "mapEntitySlug": r["map_entity_slug"],
                "mapEntityName": r["map_entity_name"],
                "sourceNote": r["source_note"],
            }
            for r in rawRows
        }
