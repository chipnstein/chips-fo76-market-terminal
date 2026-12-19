"""
Read-only SQLite query layer and schema definition for Terminal76.trade's
Fallout 76 Builds & Synergy Mechanics database (`data/builds_mechanics.db`).

Strictly isolated from `market_history.db`, `listings.db`, `personal_stash.db`,
and `appalachia_spawns.db`. Built and refreshed atomically by
`collectors/sync_builds_db.py` from live `FWDekker/fo76-dumps` game exports
cross-referenced with `fallout.wiki` (CC BY-SA 3.0).
"""

from __future__ import annotations

import json
from pathlib import Path
import sqlite3
from typing import Any


rootDir = Path(__file__).resolve().parent.parent
defaultBuildsDBPath = rootDir / "data" / "builds_mechanics.db"
defaultBuildsOverridesPath = rootDir / "data" / "builds_overrides.json"

# Canonical SPECIAL ordering used across UI and solver layers
specialOrder: tuple[str, ...] = ("S", "P", "E", "C", "I", "A", "L")
specialNames: dict[str, str] = {
    "S": "Strength",
    "P": "Perception",
    "E": "Endurance",
    "C": "Charisma",
    "I": "Intelligence",
    "A": "Agility",
    "L": "Luck",
}


def initBuildsSchema(conn: sqlite3.Connection) -> None:
    """Creates the indexed Builds Mechanics schema on a fresh SQLite connection."""
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS meta (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS perks (
            perk_key TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            special_stat TEXT NOT NULL,
            is_ghoul_only INTEGER NOT NULL DEFAULT 0,
            min_level INTEGER NOT NULL DEFAULT 1,
            max_rank INTEGER NOT NULL DEFAULT 1,
            ranks_json TEXT NOT NULL DEFAULT '[]',
            wiki_title TEXT NOT NULL DEFAULT '',
            wiki_revision TEXT NOT NULL DEFAULT ''
        );
        CREATE INDEX IF NOT EXISTS idx_perks_special
            ON perks(special_stat, is_ghoul_only, name COLLATE NOCASE);

        CREATE TABLE IF NOT EXISTS legendary_perks (
            leg_perk_key TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            is_ghoul_only INTEGER NOT NULL DEFAULT 0,
            is_special_boost INTEGER NOT NULL DEFAULT 0,
            boost_stat TEXT NOT NULL DEFAULT '',
            ranks_json TEXT NOT NULL DEFAULT '[]',
            form_id TEXT NOT NULL DEFAULT ''
        );
        CREATE INDEX IF NOT EXISTS idx_leg_perks_name
            ON legendary_perks(name COLLATE NOCASE);

        CREATE TABLE IF NOT EXISTS legendary_mods (
            mod_key TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            star_tier INTEGER NOT NULL,
            slot_type TEXT NOT NULL,
            weapon_scope TEXT NOT NULL DEFAULT 'all',
            description TEXT NOT NULL DEFAULT '',
            notes TEXT NOT NULL DEFAULT '',
            form_id TEXT NOT NULL DEFAULT '',
            editor_id TEXT NOT NULL DEFAULT '',
            attach_point TEXT NOT NULL DEFAULT '',
            target_keywords_json TEXT NOT NULL DEFAULT '[]'
        );
        CREATE INDEX IF NOT EXISTS idx_leg_mods_lookup
            ON legendary_mods(slot_type, star_tier, name COLLATE NOCASE);

        CREATE TABLE IF NOT EXISTS weapons (
            weapon_key TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            is_unique INTEGER NOT NULL DEFAULT 0,
            base_weapon_name TEXT NOT NULL DEFAULT '',
            weapon_category TEXT NOT NULL DEFAULT '',
            damage_types_json TEXT NOT NULL DEFAULT '[]',
            ammo_type TEXT NOT NULL DEFAULT '',
            unique_effect TEXT NOT NULL DEFAULT '',
            form_id TEXT NOT NULL DEFAULT '',
            editor_id TEXT NOT NULL DEFAULT '',
            attach_slots_json TEXT NOT NULL DEFAULT '[]',
            keywords_json TEXT NOT NULL DEFAULT '[]'
        );
        CREATE INDEX IF NOT EXISTS idx_weapons_category
            ON weapons(weapon_category, is_unique DESC, name COLLATE NOCASE);

        CREATE TABLE IF NOT EXISTS armor_sets (
            set_key TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            armor_class TEXT NOT NULL,
            pieces_json TEXT NOT NULL DEFAULT '[]',
            set_bonus TEXT NOT NULL DEFAULT '',
            supports_jetpack INTEGER NOT NULL DEFAULT 0,
            sample_form_id TEXT NOT NULL DEFAULT '',
            keywords_json TEXT NOT NULL DEFAULT '[]'
        );
        CREATE INDEX IF NOT EXISTS idx_armor_sets_class
            ON armor_sets(armor_class, name COLLATE NOCASE);

        CREATE TABLE IF NOT EXISTS normal_mods (
            mod_key TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            form_type TEXT NOT NULL DEFAULT '',
            mod_category TEXT NOT NULL DEFAULT '',
            attach_point TEXT NOT NULL DEFAULT '',
            description TEXT NOT NULL DEFAULT '',
            properties_json TEXT NOT NULL DEFAULT '[]',
            target_keywords_json TEXT NOT NULL DEFAULT '[]',
            form_id TEXT NOT NULL DEFAULT '',
            editor_id TEXT NOT NULL DEFAULT ''
        );
        CREATE INDEX IF NOT EXISTS idx_normal_mods_cat
            ON normal_mods(mod_category, name COLLATE NOCASE);

        CREATE TABLE IF NOT EXISTS mutations (
            mutation_key TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            positive_effect TEXT NOT NULL DEFAULT '',
            negative_effect TEXT NOT NULL DEFAULT '',
            serum_name TEXT NOT NULL DEFAULT '',
            form_id TEXT NOT NULL DEFAULT '',
            conflicts_with TEXT NOT NULL DEFAULT ''
        );
        CREATE INDEX IF NOT EXISTS idx_mutations_name
            ON mutations(name COLLATE NOCASE);

        CREATE TABLE IF NOT EXISTS consumables (
            item_key TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            category TEXT NOT NULL DEFAULT '',
            diet_type TEXT NOT NULL DEFAULT 'any',
            effects_summary TEXT NOT NULL DEFAULT '',
            effects_json TEXT NOT NULL DEFAULT '[]',
            form_id TEXT NOT NULL DEFAULT '',
            keywords_json TEXT NOT NULL DEFAULT '[]'
        );
        CREATE INDEX IF NOT EXISTS idx_consumables_cat
            ON consumables(category, diet_type, name COLLATE NOCASE);
        """
    )


def _decodeJSONField(rawText: str, fallback: Any) -> Any:
    """Safely decodes a JSON column value, returning fallback on blank or malformed data."""
    if not rawText:
        return fallback
    try:
        return json.loads(rawText)
    except (TypeError, ValueError):
        return fallback


class BuildsDB:
    """Lightweight read-only interface for querying Fallout 76 build mechanics."""

    def __init__(
        self,
        dbPath: Path | str | None = None,
        overridesPath: Path | str | None = None,
    ) -> None:
        self.dbPath = Path(dbPath) if dbPath else defaultBuildsDBPath
        self.overridesPath = Path(overridesPath) if overridesPath else defaultBuildsOverridesPath

    def isAvailable(self) -> bool:
        return self.dbPath.exists() and self.dbPath.stat().st_size > 16_384

    def _connectRO(self) -> sqlite3.Connection:
        conn = sqlite3.connect(f"file:{self.dbPath.as_posix()}?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
        return conn

    def _loadOverrides(self) -> dict[str, dict[str, dict[str, Any]]]:
        """Loads optional manual/admin overrides that take priority over synced wiki text."""
        if not self.overridesPath.exists():
            return {}
        try:
            payload = json.loads(self.overridesPath.read_text(encoding="utf-8"))
            return payload if isinstance(payload, dict) else {}
        except (OSError, ValueError):
            return {}

    def _applyRowOverrides(
        self,
        sectionName: str,
        keyField: str,
        rows: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """Overlays any matching admin override fields onto query results non-destructively."""
        overrides = self._loadOverrides().get(sectionName, {})
        if not overrides:
            return rows
        for row in rows:
            itemOverride = overrides.get(str(row.get(keyField, "")))
            if isinstance(itemOverride, dict):
                row.update(itemOverride)
                row["hasOverride"] = True
        return rows

    def getMetadata(self) -> dict[str, str]:
        if not self.isAvailable():
            return {}
        with self._connectRO() as conn:
            rows = conn.execute("SELECT key, value FROM meta").fetchall()
            metaMap = {str(r["key"]): str(r["value"]) for r in rows}
            metaMap["db_size_mb"] = f"{self.dbPath.stat().st_size / (1024 * 1024):.2f}"
            return metaMap

    def listPerks(
        self,
        specialStat: str | None = None,
        includeGhoul: bool = True,
    ) -> list[dict[str, Any]]:
        if not self.isAvailable():
            return []
        clauses = []
        params: list[Any] = []
        if specialStat:
            clauses.append("special_stat = ?")
            params.append(specialStat.upper())
        if not includeGhoul:
            clauses.append("is_ghoul_only = 0")
        whereSQL = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self._connectRO() as conn:
            rawRows = conn.execute(
                f"SELECT * FROM perks {whereSQL} ORDER BY special_stat, is_ghoul_only, name COLLATE NOCASE",
                params,
            ).fetchall()
        results = [
            {
                "perkKey": r["perk_key"],
                "name": r["name"],
                "specialStat": r["special_stat"],
                "isGhoulOnly": bool(r["is_ghoul_only"]),
                "minLevel": int(r["min_level"]),
                "maxRank": int(r["max_rank"]),
                "ranks": _decodeJSONField(r["ranks_json"], []),
                "wikiTitle": r["wiki_title"],
                "wikiRevision": r["wiki_revision"],
            }
            for r in rawRows
        ]
        return self._applyRowOverrides("perks", "perkKey", results)

    def listLegendaryPerks(self, includeGhoul: bool = True) -> list[dict[str, Any]]:
        if not self.isAvailable():
            return []
        whereSQL = "" if includeGhoul else "WHERE is_ghoul_only = 0"
        with self._connectRO() as conn:
            rawRows = conn.execute(
                f"SELECT * FROM legendary_perks {whereSQL} ORDER BY is_special_boost DESC, name COLLATE NOCASE"
            ).fetchall()
        results = [
            {
                "legPerkKey": r["leg_perk_key"],
                "name": r["name"],
                "isGhoulOnly": bool(r["is_ghoul_only"]),
                "isSpecialBoost": bool(r["is_special_boost"]),
                "boostStat": r["boost_stat"],
                "ranks": _decodeJSONField(r["ranks_json"], []),
                "formID": r["form_id"],
            }
            for r in rawRows
        ]
        return self._applyRowOverrides("legendary_perks", "legPerkKey", results)

    def listLegendaryMods(
        self,
        slotType: str | None = None,
        starTier: int | None = None,
    ) -> list[dict[str, Any]]:
        if not self.isAvailable():
            return []
        clauses = []
        params: list[Any] = []
        if slotType:
            clauses.append("slot_type = ?")
            params.append(slotType.lower())
        if starTier is not None:
            clauses.append("star_tier = ?")
            params.append(int(starTier))
        whereSQL = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self._connectRO() as conn:
            rawRows = conn.execute(
                f"SELECT * FROM legendary_mods {whereSQL} ORDER BY slot_type, star_tier, name COLLATE NOCASE",
                params,
            ).fetchall()
        results = [
            {
                "modKey": r["mod_key"],
                "name": r["name"],
                "starTier": int(r["star_tier"]),
                "slotType": r["slot_type"],
                "weaponScope": r["weapon_scope"],
                "description": r["description"],
                "notes": r["notes"],
                "formID": r["form_id"],
                "editorID": r["editor_id"],
                "attachPoint": r["attach_point"],
                "targetKeywords": _decodeJSONField(r["target_keywords_json"], []),
            }
            for r in rawRows
        ]
        return self._applyRowOverrides("legendary_mods", "modKey", results)

    def listWeapons(self, weaponCategory: str | None = None) -> list[dict[str, Any]]:
        if not self.isAvailable():
            return []
        whereSQL = "WHERE weapon_category = ?" if weaponCategory else ""
        params = [weaponCategory.lower()] if weaponCategory else []
        with self._connectRO() as conn:
            rawRows = conn.execute(
                f"SELECT * FROM weapons {whereSQL} ORDER BY is_unique DESC, name COLLATE NOCASE",
                params,
            ).fetchall()
        results = [
            {
                "weaponKey": r["weapon_key"],
                "name": r["name"],
                "isUnique": bool(r["is_unique"]),
                "baseWeaponName": r["base_weapon_name"],
                "weaponCategory": r["weapon_category"],
                "damageTypes": _decodeJSONField(r["damage_types_json"], []),
                "ammoType": r["ammo_type"],
                "uniqueEffect": r["unique_effect"],
                "formID": r["form_id"],
                "editorID": r["editor_id"],
                "attachSlots": _decodeJSONField(r["attach_slots_json"], []),
                "keywords": _decodeJSONField(r["keywords_json"], []),
            }
            for r in rawRows
        ]
        return self._applyRowOverrides("weapons", "weaponKey", results)

    def listArmorSets(self, armorClass: str | None = None) -> list[dict[str, Any]]:
        if not self.isAvailable():
            return []
        whereSQL = "WHERE armor_class = ?" if armorClass else ""
        params = [armorClass.lower()] if armorClass else []
        with self._connectRO() as conn:
            rawRows = conn.execute(
                f"SELECT * FROM armor_sets {whereSQL} ORDER BY armor_class, name COLLATE NOCASE",
                params,
            ).fetchall()
        results = [
            {
                "setKey": r["set_key"],
                "name": r["name"],
                "armorClass": r["armor_class"],
                "pieces": _decodeJSONField(r["pieces_json"], []),
                "setBonus": r["set_bonus"],
                "supportsJetpack": bool(r["supports_jetpack"]),
                "sampleFormID": r["sample_form_id"],
                "keywords": _decodeJSONField(r["keywords_json"], []),
            }
            for r in rawRows
        ]
        return self._applyRowOverrides("armor_sets", "setKey", results)

    def listNormalMods(self, modCategory: str | None = None) -> list[dict[str, Any]]:
        if not self.isAvailable():
            return []
        whereSQL = "WHERE mod_category = ?" if modCategory else ""
        params = [modCategory.lower()] if modCategory else []
        with self._connectRO() as conn:
            rawRows = conn.execute(
                f"SELECT * FROM normal_mods {whereSQL} ORDER BY mod_category, name COLLATE NOCASE",
                params,
            ).fetchall()
        results = [
            {
                "modKey": r["mod_key"],
                "name": r["name"],
                "formType": r["form_type"],
                "modCategory": r["mod_category"],
                "attachPoint": r["attach_point"],
                "description": r["description"],
                "properties": _decodeJSONField(r["properties_json"], []),
                "targetKeywords": _decodeJSONField(r["target_keywords_json"], []),
                "formID": r["form_id"],
                "editorID": r["editor_id"],
            }
            for r in rawRows
        ]
        return self._applyRowOverrides("normal_mods", "modKey", results)

    def listMutations(self) -> list[dict[str, Any]]:
        if not self.isAvailable():
            return []
        with self._connectRO() as conn:
            rawRows = conn.execute("SELECT * FROM mutations ORDER BY name COLLATE NOCASE").fetchall()
        results = [
            {
                "mutationKey": r["mutation_key"],
                "name": r["name"],
                "positiveEffect": r["positive_effect"],
                "negativeEffect": r["negative_effect"],
                "serumName": r["serum_name"],
                "formID": r["form_id"],
                "conflictsWith": r["conflicts_with"],
            }
            for r in rawRows
        ]
        return self._applyRowOverrides("mutations", "mutationKey", results)

    def listConsumables(self, category: str | None = None) -> list[dict[str, Any]]:
        if not self.isAvailable():
            return []
        whereSQL = "WHERE category = ?" if category else ""
        params = [category.lower()] if category else []
        with self._connectRO() as conn:
            rawRows = conn.execute(
                f"SELECT * FROM consumables {whereSQL} ORDER BY category, name COLLATE NOCASE",
                params,
            ).fetchall()
        results = [
            {
                "itemKey": r["item_key"],
                "name": r["name"],
                "category": r["category"],
                "dietType": r["diet_type"],
                "effectsSummary": r["effects_summary"],
                "effects": _decodeJSONField(r["effects_json"], []),
                "formID": r["form_id"],
                "keywords": _decodeJSONField(r["keywords_json"], []),
            }
            for r in rawRows
        ]
        return self._applyRowOverrides("consumables", "itemKey", results)
