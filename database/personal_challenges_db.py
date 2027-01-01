"""
Isolated SQLite store for Lifetime Challenge Tracker (Discord-synced accounts).

Uses a dedicated gitignored database (data/personal_challenges.db) completely decoupled
from market_history.db, listings.db, personal_stash.db, and public cache DBs.

Storage Architecture (Compact & Pi 4 SD-Card Friendly):
- Static challenge & sub-challenge metadata (titles, rewards, thresholds, tooltips)
  lives ONCE in the shared `challenge_catalog` table and self-updates whenever a newer
  mod export introduces unseen or revised challenge definitions.
- Each signed-in user stores only their unique delta (present IDs, completed IDs,
  non-zero partial progress, tracked flags, player info, and workbench recipes) inside
  a zlib-compressed `progress_blob` (~4-6 KB per user instead of ~317 KB), plus a tiny
  `user_state_json` overlay (pins, manual ticks, notes).
- Legacy rows storing plain `snapshot_json` remain 100% readable and transparently
  migrate on next save.
"""

from __future__ import annotations

from contextlib import closing
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
import zlib

rootDir = Path(__file__).resolve().parent.parent
personalChallengesDBPath = rootDir / "data" / "personal_challenges.db"


def _utcNowISO() -> str:
    return datetime.now(timezone.utc).isoformat()


def _splitSnapshotToCatalogAndProgress(snapshotPayload: dict) -> tuple[list[tuple[int, str, str]], dict]:
    """
    Splits a normalized lifetime challenge snapshot into:
      1) Shared static challenge definition rows `(challenge_id, category_name, definition_json)`
      2) A compact per-player progress dict storing only player-specific values
    """
    catalogRows: list[tuple[int, str, str]] = []
    seenCatalogIDs: set[int] = set()

    catsCompact: list[list] = []
    doneIDs: list[int] = []
    progMap: dict[str, int | float] = {}
    trackedIDs: list[int] = []
    subDoneKeys: list[str] = []
    subProgMap: dict[str, int | float] = {}

    for cat in snapshotPayload.get("categories") or []:
        if not isinstance(cat, dict):
            continue
        catName = str(cat.get("name") or "Uncategorized")
        catType = int(cat.get("type") if cat.get("type") is not None else 2)
        catEnabled = 1 if cat.get("enabled", True) else 0
        catChalIDs: list[int] = []

        for chal in cat.get("challenges") or []:
            if not isinstance(chal, dict):
                continue
            chalID = int(chal.get("id") or 0)
            catChalIDs.append(chalID)

            isDone = bool(chal.get("completed"))
            currVal = chal.get("current_value", 0)
            targetVal = chal.get("threshold_value", 0)
            if isDone:
                doneIDs.append(chalID)
                # Preserve non-zero current_value on rare completed items with threshold_value == 0
                if (not targetVal or float(targetVal) <= 0) and currVal and float(currVal) != 0:
                    progMap[str(chalID)] = currVal
            elif currVal and float(currVal) != 0:
                progMap[str(chalID)] = currVal

            if chal.get("tracked"):
                trackedIDs.append(chalID)

            subDefs: list[dict] = []
            for sub in chal.get("sub_challenges") or []:
                if not isinstance(sub, dict):
                    continue
                sKey = str(sub.get("sub_key") or "")
                subDone = bool(sub.get("completed"))
                subCurr = sub.get("current_value", 0)
                subTarget = sub.get("threshold_value", 0)
                if subDone and sKey:
                    subDoneKeys.append(sKey)
                    if (not subTarget or float(subTarget) <= 0) and subCurr and float(subCurr) != 0:
                        subProgMap[sKey] = subCurr
                elif sKey and subCurr and float(subCurr) != 0:
                    subProgMap[sKey] = subCurr

                subDefs.append(
                    {
                        "id": int(sub.get("id") or 0),
                        "sub_key": sKey,
                        "text": str(sub.get("text") or ""),
                        "threshold_value": subTarget,
                    }
                )

            if chalID not in seenCatalogIDs:
                seenCatalogIDs.add(chalID)
                defObj = {
                    "category": catName,
                    "text": str(chal.get("text") or ""),
                    "threshold_value": targetVal,
                    "is_fo1st": bool(chal.get("is_fo1st", False)),
                    "sort_value": chal.get("sort_value", 0),
                    "tooltip": str(chal.get("tooltip") or ""),
                    "rewards": chal.get("rewards") or [],
                    "sub_challenges": subDefs,
                }
                defJSON = json.dumps(defObj, separators=(",", ":"), ensure_ascii=False)
                catalogRows.append((chalID, catName, defJSON))

        catsCompact.append([catName, catType, catEnabled, catChalIDs])

    playerObj = snapshotPayload.get("player") if isinstance(snapshotPayload.get("player"), dict) else {}
    compactProgress: dict = {
        "v": 1,
        "exporter": str(snapshotPayload.get("exporter") or "Terminal76Challenges"),
        "summary": snapshotPayload.get("summary") or {},
        "player": playerObj,
        "cats": catsCompact,
        "done": doneIDs,
        "prog": progMap,
        "tracked": trackedIDs,
        "sub_done": subDoneKeys,
        "sub_prog": subProgMap,
    }
    if isinstance(snapshotPayload.get("workbench_recipes"), dict):
        compactProgress["wb"] = snapshotPayload["workbench_recipes"]

    return catalogRows, compactProgress


def _rehydrateSnapshotFromCatalog(
    row: sqlite3.Row,
    compactProgress: dict,
    catalogMap: dict[int, dict],
) -> dict:
    """Rebuilds the exact normalized snapshot dict from shared catalog definitions + per-user delta."""
    doneSet = set(int(x) for x in (compactProgress.get("done") or []))
    progMap = compactProgress.get("prog") if isinstance(compactProgress.get("prog"), dict) else {}
    trackedSet = set(int(x) for x in (compactProgress.get("tracked") or []))
    subDoneSet = set(str(x) for x in (compactProgress.get("sub_done") or []))
    subProgMap = compactProgress.get("sub_prog") if isinstance(compactProgress.get("sub_prog"), dict) else {}

    categoriesOut: list[dict] = []
    for catTuple in compactProgress.get("cats") or []:
        if not isinstance(catTuple, list) or len(catTuple) < 4:
            continue
        catName = str(catTuple[0] or "Uncategorized")
        catType = int(catTuple[1] if catTuple[1] is not None else 2)
        catEnabled = bool(catTuple[2])
        chalIDs = catTuple[3] if isinstance(catTuple[3], list) else []

        chalsOut: list[dict] = []
        for rawID in chalIDs:
            chalID = int(rawID)
            defObj = catalogMap.get(chalID)
            if not defObj:
                continue

            isDone = chalID in doneSet
            targetVal = defObj.get("threshold_value", 0)
            if isDone and targetVal and float(targetVal) > 0:
                currVal = targetVal
            else:
                currVal = progMap.get(str(chalID), 0)

            subsOut: list[dict] = []
            for subDef in defObj.get("sub_challenges") or []:
                sKey = str(subDef.get("sub_key") or "")
                subDone = sKey in subDoneSet
                subTarget = subDef.get("threshold_value", 0)
                if subDone and subTarget and float(subTarget) > 0:
                    subCurr = subTarget
                else:
                    subCurr = subProgMap.get(sKey, 0)
                subsOut.append(
                    {
                        "id": int(subDef.get("id") or 0),
                        "sub_key": sKey,
                        "text": str(subDef.get("text") or ""),
                        "current_value": subCurr,
                        "threshold_value": subTarget,
                        "completed": subDone,
                    }
                )

            chalsOut.append(
                {
                    "id": chalID,
                    "category": catName,
                    "text": str(defObj.get("text") or ""),
                    "current_value": currVal,
                    "threshold_value": targetVal,
                    "completed": isDone,
                    "tracked": chalID in trackedSet,
                    "is_fo1st": bool(defObj.get("is_fo1st", False)),
                    "sort_value": defObj.get("sort_value", 0),
                    "tooltip": str(defObj.get("tooltip") or ""),
                    "rewards": defObj.get("rewards") or [],
                    "sub_challenges": subsOut,
                }
            )

        catDoneCount = sum(1 for c in chalsOut if c.get("completed"))
        catTotalCount = len(chalsOut)
        categoriesOut.append(
            {
                "name": catName,
                "type": catType,
                "enabled": catEnabled,
                "total_count": catTotalCount,
                "completed_count": catDoneCount,
                "incomplete_count": catTotalCount - catDoneCount,
                "challenges": chalsOut,
            }
        )

    snapshotObj: dict = {
        "schema_version": 1,
        "exporter": str(compactProgress.get("exporter") or "Terminal76Challenges"),
        "exporter_version": row["exporter_version"] or "",
        "exported_at_utc": row["exported_at_utc"] or "",
        "imported_at_utc": row["imported_at_utc"] or "",
        "platform": row["platform"] or "PC",
        "player": compactProgress.get("player") if isinstance(compactProgress.get("player"), dict) else {},
        "summary": compactProgress.get("summary") if isinstance(compactProgress.get("summary"), dict) else {},
        "categories": categoriesOut,
    }
    if isinstance(compactProgress.get("wb"), dict):
        snapshotObj["workbench_recipes"] = compactProgress["wb"]

    return snapshotObj


class PersonalChallengesDB:
    def __init__(self, dbPath: Path = personalChallengesDBPath):
        self.dbPath = dbPath
        self.dbPath.parent.mkdir(parents=True, exist_ok=True)
        self._initDB()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.dbPath, timeout=15.0)
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        conn.row_factory = sqlite3.Row
        return conn

    def _initDB(self) -> None:
        with closing(self._connect()) as conn, conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS challenge_catalog (
                    challenge_id INTEGER PRIMARY KEY,
                    category_name TEXT NOT NULL,
                    definition_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS challenge_profiles (
                    owner_discord_id TEXT PRIMARY KEY,
                    exporter_version TEXT NOT NULL DEFAULT '',
                    exported_at_utc TEXT NOT NULL DEFAULT '',
                    imported_at_utc TEXT NOT NULL,
                    platform TEXT NOT NULL DEFAULT 'PC',
                    player_level INTEGER NOT NULL DEFAULT 0,
                    snapshot_json TEXT NOT NULL DEFAULT '',
                    progress_blob BLOB,
                    user_state_json TEXT NOT NULL DEFAULT '{}',
                    updated_at TEXT NOT NULL
                )
                """
            )
            # Non-destructive migration for databases created before progress_blob existed
            profCols = {
                r["name"] for r in conn.execute("PRAGMA table_info(challenge_profiles)").fetchall()
            }
            if "progress_blob" not in profCols:
                conn.execute("ALTER TABLE challenge_profiles ADD COLUMN progress_blob BLOB")

    def _loadCatalogDefs(self, conn: sqlite3.Connection, challengeIDs: list[int]) -> dict[int, dict]:
        """Loads static challenge definitions from challenge_catalog in safe SQLite parameter chunks."""
        uniqueIDs = list(dict.fromkeys(int(cid) for cid in challengeIDs))
        if not uniqueIDs:
            return {}
        catalogMap: dict[int, dict] = {}
        chunkSize = 500
        for startIdx in range(0, len(uniqueIDs), chunkSize):
            batch = uniqueIDs[startIdx : startIdx + chunkSize]
            placeholders = ",".join("?" for _ in batch)
            rows = conn.execute(
                f"SELECT challenge_id, definition_json FROM challenge_catalog WHERE challenge_id IN ({placeholders})",
                batch,
            ).fetchall()
            for r in rows:
                try:
                    catalogMap[int(r["challenge_id"])] = json.loads(r["definition_json"])
                except (ValueError, TypeError):
                    continue
        return catalogMap

    def getProfile(self, ownerDiscordID: str) -> dict | None:
        """Returns the stored normalized snapshot + user overlay for a Discord user, or None."""
        ownerKey = str(ownerDiscordID or "").strip()
        if not ownerKey:
            return None
        with closing(self._connect()) as conn:
            row = conn.execute(
                """
                SELECT owner_discord_id, exporter_version, exported_at_utc, imported_at_utc,
                       platform, player_level, snapshot_json, progress_blob, user_state_json, updated_at
                FROM challenge_profiles
                WHERE owner_discord_id = ?
                """,
                (ownerKey,),
            ).fetchone()
            if not row:
                return None

            snapshotObj: dict = {}
            rawBlob = row["progress_blob"]
            if rawBlob:
                try:
                    compactObj = json.loads(zlib.decompress(rawBlob).decode("utf-8"))
                    if isinstance(compactObj, dict):
                        neededIDs: list[int] = []
                        for catTuple in compactObj.get("cats") or []:
                            if isinstance(catTuple, list) and len(catTuple) >= 4 and isinstance(catTuple[3], list):
                                neededIDs.extend(int(x) for x in catTuple[3])
                        catalogMap = self._loadCatalogDefs(conn, neededIDs)
                        snapshotObj = _rehydrateSnapshotFromCatalog(row, compactObj, catalogMap)
                except (zlib.error, ValueError, TypeError):
                    snapshotObj = {}

            # Fallback for legacy unmigrated rows stored in snapshot_json
            if not snapshotObj and row["snapshot_json"]:
                try:
                    parsedLegacy = json.loads(row["snapshot_json"])
                    if isinstance(parsedLegacy, dict):
                        snapshotObj = parsedLegacy
                except (ValueError, TypeError):
                    snapshotObj = {}

        try:
            userStateObj = json.loads(row["user_state_json"] or "{}")
        except (ValueError, TypeError):
            userStateObj = {}

        return {
            "owner_discord_id": row["owner_discord_id"],
            "exporter_version": row["exporter_version"] or "",
            "exported_at_utc": row["exported_at_utc"] or "",
            "imported_at_utc": row["imported_at_utc"] or "",
            "platform": row["platform"] or "PC",
            "player_level": int(row["player_level"] or 0),
            "snapshot": snapshotObj if isinstance(snapshotObj, dict) else {},
            "user_state": userStateObj if isinstance(userStateObj, dict) else {},
            "updated_at": row["updated_at"] or "",
        }

    def saveProfile(
        self,
        ownerDiscordID: str,
        snapshotPayload: dict,
        userState: dict | None = None,
    ) -> dict:
        """
        Upserts shared challenge definitions into challenge_catalog and saves only the
        user's zlib-compressed progress delta + user overlay into challenge_profiles.
        """
        ownerKey = str(ownerDiscordID or "").strip()
        if not ownerKey:
            raise ValueError("ownerDiscordID is required.")

        nowISO = _utcNowISO()
        exporterVer = str(snapshotPayload.get("exporter_version") or "")
        exportedAt = str(snapshotPayload.get("exported_at_utc") or "")
        importedAt = str(snapshotPayload.get("imported_at_utc") or nowISO)
        platform = str(snapshotPayload.get("platform") or "PC").upper()
        playerObj = snapshotPayload.get("player") if isinstance(snapshotPayload.get("player"), dict) else {}
        playerLevel = int(playerObj.get("level") or 0)

        existing = self.getProfile(ownerKey) if userState is None else None
        effectiveState = userState if userState is not None else (existing.get("user_state", {}) if existing else {})

        catalogRows, compactProgress = _splitSnapshotToCatalogAndProgress(snapshotPayload)
        progressBytes = zlib.compress(
            json.dumps(compactProgress, separators=(",", ":"), ensure_ascii=False).encode("utf-8"),
            level=6,
        )
        stateText = json.dumps(effectiveState, separators=(",", ":"), ensure_ascii=False)

        with closing(self._connect()) as conn, conn:
            if catalogRows:
                # Only rewrite catalog rows when static Bethesda metadata actually changed (saves SD card wear)
                conn.executemany(
                    """
                    INSERT INTO challenge_catalog (challenge_id, category_name, definition_json, updated_at)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(challenge_id) DO UPDATE SET
                        category_name = excluded.category_name,
                        definition_json = excluded.definition_json,
                        updated_at = excluded.updated_at
                    WHERE challenge_catalog.definition_json != excluded.definition_json
                       OR challenge_catalog.category_name != excluded.category_name
                    """,
                    [(cid, catName, defJSON, nowISO) for cid, catName, defJSON in catalogRows],
                )

            conn.execute(
                """
                INSERT INTO challenge_profiles (
                    owner_discord_id, exporter_version, exported_at_utc, imported_at_utc,
                    platform, player_level, snapshot_json, progress_blob, user_state_json, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, '', ?, ?, ?)
                ON CONFLICT(owner_discord_id) DO UPDATE SET
                    exporter_version = excluded.exporter_version,
                    exported_at_utc = excluded.exported_at_utc,
                    imported_at_utc = excluded.imported_at_utc,
                    platform = excluded.platform,
                    player_level = excluded.player_level,
                    snapshot_json = '',
                    progress_blob = excluded.progress_blob,
                    user_state_json = excluded.user_state_json,
                    updated_at = excluded.updated_at
                """,
                (
                    ownerKey,
                    exporterVer,
                    exportedAt,
                    importedAt,
                    platform,
                    playerLevel,
                    progressBytes,
                    stateText,
                    nowISO,
                ),
            )
        return self.getProfile(ownerKey) or {}

    def migrateLegacyProfiles(self) -> int:
        """
        Non-destructively migrates any legacy rows that still store uncompressed snapshot_json
        into the shared challenge_catalog + zlib progress_blob format. Returns migrated count.
        """
        migratedCount = 0
        with closing(self._connect()) as conn:
            legacyRows = conn.execute(
                """
                SELECT owner_discord_id
                FROM challenge_profiles
                WHERE progress_blob IS NULL AND length(snapshot_json) > 0
                """
            ).fetchall()

        for row in legacyRows:
            ownerKey = str(row["owner_discord_id"])
            prof = self.getProfile(ownerKey)
            if prof and isinstance(prof.get("snapshot"), dict) and prof["snapshot"].get("categories"):
                self.saveProfile(ownerKey, prof["snapshot"], prof.get("user_state"))
                migratedCount += 1
        return migratedCount

    def saveUserState(self, ownerDiscordID: str, userState: dict) -> bool:
        """Updates only the lightweight user overlay (pins, manual ticks, notes)."""
        ownerKey = str(ownerDiscordID or "").strip()
        if not ownerKey:
            return False
        nowISO = _utcNowISO()
        stateText = json.dumps(userState or {}, separators=(",", ":"), ensure_ascii=False)
        with closing(self._connect()) as conn, conn:
            cur = conn.execute(
                """
                UPDATE challenge_profiles
                SET user_state_json = ?, updated_at = ?
                WHERE owner_discord_id = ?
                """,
                (stateText, nowISO, ownerKey),
            )
            return cur.rowcount > 0

    def deleteProfile(self, ownerDiscordID: str) -> bool:
        """Removes all stored lifetime challenge data for a Discord user."""
        ownerKey = str(ownerDiscordID or "").strip()
        if not ownerKey:
            return False
        with closing(self._connect()) as conn, conn:
            cur = conn.execute(
                "DELETE FROM challenge_profiles WHERE owner_discord_id = ?",
                (ownerKey,),
            )
            return cur.rowcount > 0

    def getStats(self) -> dict:
        """Lightweight read-only stats summary."""
        if not self.dbPath.exists():
            return {"exists": False, "profile_count": 0, "catalog_count": 0}
        try:
            with closing(self._connect()) as conn:
                row = conn.execute(
                    "SELECT COUNT(*) AS cnt, MAX(updated_at) AS latest FROM challenge_profiles"
                ).fetchone()
                catRow = conn.execute(
                    "SELECT COUNT(*) AS cnt FROM challenge_catalog"
                ).fetchone()
                return {
                    "exists": True,
                    "profile_count": int(row["cnt"] or 0) if row else 0,
                    "catalog_count": int(catRow["cnt"] or 0) if catRow else 0,
                    "latest_updated_at": str(row["latest"] or "") if row else "",
                }
        except sqlite3.Error:
            return {"exists": True, "profile_count": 0, "catalog_count": 0, "latest_updated_at": ""}
