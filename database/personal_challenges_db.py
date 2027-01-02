"""
Isolated SQLite store for Lifetime Challenge Tracker (Discord-synced accounts).

Uses a dedicated gitignored database (data/personal_challenges.db) completely decoupled
from market_history.db, listings.db, personal_stash.db, and public cache DBs.

Storage Architecture (Compact & Pi 4 SD-Card Friendly):
- Static challenge & sub-challenge metadata (titles, rewards, thresholds, tooltips)
  lives ONCE per client language inside `challenge_catalog_localized` (keyed by
  `(locale_code, challenge_id)`) so players using different Fallout 76 client languages
  (EN, ES, DE, FR, IT, PT, PL, RU, JA, KO, ZH, etc.) never overwrite each other's text.
- Legacy `challenge_catalog` rows remain untouched as a read-only fallback for older
  profiles until their next import.
- Each signed-in user stores only their unique delta (locale, present IDs, completed IDs,
  non-zero partial progress, tracked flags, player info, and workbench recipes) inside
  a zlib-compressed `progress_blob` (~4-6 KB per user instead of ~317 KB), plus a tiny
  `user_state_json` overlay (pins, manual ticks, notes).
- Legacy rows storing plain `snapshot_json` remain 100% readable and transparently
  migrate on next save.
"""

from __future__ import annotations

from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import secrets
import sqlite3
import zlib

rootDir = Path(__file__).resolve().parent.parent
personalChallengesDBPath = rootDir / "data" / "personal_challenges.db"

# High-signal Fallout 76 challenge vocabulary used to isolate shared catalog definitions
# per client language without requiring any extra field from the companion mod.
_localeWordPatterns: dict[str, re.Pattern[str]] = {
    "en": re.compile(
        r"\b(?:destroy|collect|craft|learn|kill|build|discover|complete|tadpole|possum|"
        r"atoms|scrap|weapons|armor|critters|robots|workbench|badge)\b",
        re.IGNORECASE,
    ),
    "es": re.compile(
        r"\b(?:destruye|recoge|fabrica|aprende|mata|construye|descubre|completa|"
        r"renacuajo|zarigüeya|insignia|planos|armadura|usando|energía|átomos|supervivencia|arma)\b",
        re.IGNORECASE,
    ),
    "de": re.compile(
        r"\b(?:zerstöre|sammle|stelle|lerne|töte|baue|entdecke|schließe|kaulquappe|"
        r"abzeichen|baupläne|rüstung|überleben|atome|waffen|gegner)\b",
        re.IGNORECASE,
    ),
    "fr": re.compile(
        r"\b(?:détruisez|récupérez|fabriquez|apprenez|tuez|construisez|découvrez|"
        r"terminez|têtard|insigne|armure|survie|atomes|armes|ennemis)\b",
        re.IGNORECASE,
    ),
    "it": re.compile(
        r"\b(?:distruggi|raccogli|crea|impara|uccidi|costruisci|scopri|girino|"
        r"distintivo|progetti|armatura|sopravvivenza|atomi|armi|nemici)\b",
        re.IGNORECASE,
    ),
    "pt": re.compile(
        r"\b(?:destrua|colete|crie|aprenda|mate|construa|descubra|conclua|girino|"
        r"gambá|distintivo|esquemas|armadura|sobrevivência|átomos|inimigos)\b",
        re.IGNORECASE,
    ),
    "pl": re.compile(
        r"\b(?:zniszcz|zbierz|wytwórz|naucz|zabij|zbuduj|odkryj|ukończ|kijanka|"
        r"odznaka|plany|pancerza|przetrwanie|atomy|broń|roboty)\b",
        re.IGNORECASE,
    ),
}
_cyrillicRegex = re.compile(r"[\u0400-\u04FF]")
_hangulRegex = re.compile(r"[\uAC00-\uD7AF]")
_kanaRegex = re.compile(r"[\u3040-\u30FF]")
_cjkRegex = re.compile(r"[\u4E00-\u9FFF]")


def detectSnapshotLocale(snapshotPayload: dict) -> str:
    """
    Infers the Fallout 76 client language code ('en', 'es', 'de', 'fr', 'it', 'pt',
    'pl', 'ru', 'ja', 'ko', 'zh', or 'other') from challenge titles, sub-challenges,
    and rewards so each client language stays isolated in `challenge_catalog_localized`.
    """
    explicitLocale = str(snapshotPayload.get("locale") or "").strip().lower()
    if explicitLocale and re.fullmatch(r"[a-z]{2}(?:-[a-z]{2})?", explicitLocale):
        return explicitLocale.split("-")[0]

    sampleParts: list[str] = []
    for cat in snapshotPayload.get("categories") or []:
        if not isinstance(cat, dict):
            continue
        for chal in cat.get("challenges") or []:
            if not isinstance(chal, dict):
                continue
            txt = str(chal.get("text") or "").strip()
            if txt:
                sampleParts.append(txt)
            for rew in chal.get("rewards") or []:
                if isinstance(rew, dict):
                    rTxt = str(rew.get("text") or rew.get("name") or "").strip()
                    if rTxt:
                        sampleParts.append(rTxt)
                elif isinstance(rew, str) and rew.strip():
                    sampleParts.append(rew.strip())
            for sub in (chal.get("sub_challenges") or [])[:4]:
                if isinstance(sub, dict):
                    sTxt = str(sub.get("text") or "").strip()
                    if sTxt:
                        sampleParts.append(sTxt)
            if len(sampleParts) >= 240:
                break
        if len(sampleParts) >= 240:
            break

    combinedText = " ".join(sampleParts)
    if not combinedText:
        return "en"

    # Script-specific non-Latin languages are unambiguous
    if len(_cyrillicRegex.findall(combinedText)) >= 12:
        return "ru"
    if len(_hangulRegex.findall(combinedText)) >= 8:
        return "ko"
    if len(_kanaRegex.findall(combinedText)) >= 8:
        return "ja"
    if len(_cjkRegex.findall(combinedText)) >= 10:
        return "zh"

    scores: dict[str, int] = {
        code: len(pattern.findall(combinedText))
        for code, pattern in _localeWordPatterns.items()
    }
    bestLocale, bestScore = max(scores.items(), key=lambda kv: kv[1])
    if bestScore >= 3:
        return bestLocale
    if scores.get("en", 0) > 0 and max(v for k, v in scores.items() if k != "en") == 0:
        return "en"
    return "other"


def _utcNowISO() -> str:
    return datetime.now(timezone.utc).isoformat()


def _splitSnapshotToCatalogAndProgress(
    snapshotPayload: dict,
    localeCode: str | None = None,
) -> tuple[str, list[tuple[int, str, str]], dict]:
    """
    Splits a normalized lifetime challenge snapshot into:
      1) Detected client `localeCode` ('en', 'es', 'de', etc.)
      2) Shared static challenge definition rows `(challenge_id, category_name, definition_json)`
      3) A compact per-player progress dict storing only player-specific values + locale
    """
    resolvedLocale = localeCode or detectSnapshotLocale(snapshotPayload)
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
        "v": 2,
        "locale": resolvedLocale,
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

    return resolvedLocale, catalogRows, compactProgress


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
        "locale": str(compactProgress.get("locale") or "en"),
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
                CREATE TABLE IF NOT EXISTS challenge_catalog_localized (
                    locale_code TEXT NOT NULL,
                    challenge_id INTEGER NOT NULL,
                    category_name TEXT NOT NULL,
                    definition_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (locale_code, challenge_id)
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS sync_tokens (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    token_hash TEXT NOT NULL UNIQUE,
                    owner_discord_id TEXT NOT NULL,
                    owner_display_name TEXT NOT NULL DEFAULT '',
                    label TEXT NOT NULL DEFAULT 'Terminal76 Sync App',
                    scopes TEXT NOT NULL DEFAULT 'challenges:write',
                    created_at TEXT NOT NULL,
                    last_used_at TEXT,
                    revoked_at TEXT
                )
                """
            )
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_sync_tokens_owner
                ON sync_tokens (owner_discord_id, revoked_at)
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

    def _loadCatalogDefs(
        self,
        conn: sqlite3.Connection,
        challengeIDs: list[int],
        localeCode: str = "en",
    ) -> dict[int, dict]:
        """
        Loads static challenge definitions for `localeCode` from `challenge_catalog_localized`,
        falling back to legacy `challenge_catalog` only for IDs not yet populated in that locale.
        """
        uniqueIDs = list(dict.fromkeys(int(cid) for cid in challengeIDs))
        if not uniqueIDs:
            return {}
        catalogMap: dict[int, dict] = {}
        chunkSize = 500
        for startIdx in range(0, len(uniqueIDs), chunkSize):
            batch = uniqueIDs[startIdx : startIdx + chunkSize]
            placeholders = ",".join("?" for _ in batch)
            rows = conn.execute(
                f"SELECT challenge_id, definition_json FROM challenge_catalog_localized "
                f"WHERE locale_code = ? AND challenge_id IN ({placeholders})",
                [localeCode, *batch],
            ).fetchall()
            for r in rows:
                try:
                    catalogMap[int(r["challenge_id"])] = json.loads(r["definition_json"])
                except (ValueError, TypeError):
                    continue

        missingIDs = [cid for cid in uniqueIDs if cid not in catalogMap]
        if missingIDs:
            for startIdx in range(0, len(missingIDs), chunkSize):
                batch = missingIDs[startIdx : startIdx + chunkSize]
                placeholders = ",".join("?" for _ in batch)
                legacyRows = conn.execute(
                    f"SELECT challenge_id, definition_json FROM challenge_catalog "
                    f"WHERE challenge_id IN ({placeholders})",
                    batch,
                ).fetchall()
                for r in legacyRows:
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
                        profileLocale = str(compactObj.get("locale") or "en").strip().lower() or "en"
                        catalogMap = self._loadCatalogDefs(conn, neededIDs, localeCode=profileLocale)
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

        localeCode, catalogRows, compactProgress = _splitSnapshotToCatalogAndProgress(snapshotPayload)
        progressBytes = zlib.compress(
            json.dumps(compactProgress, separators=(",", ":"), ensure_ascii=False).encode("utf-8"),
            level=6,
        )
        stateText = json.dumps(effectiveState, separators=(",", ":"), ensure_ascii=False)

        with closing(self._connect()) as conn, conn:
            if catalogRows:
                # Write strictly into this client language's isolated bucket so non-English
                # and English players can never overwrite each other's challenge titles.
                conn.executemany(
                    """
                    INSERT INTO challenge_catalog_localized (
                        locale_code, challenge_id, category_name, definition_json, updated_at
                    )
                    VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT(locale_code, challenge_id) DO UPDATE SET
                        category_name = excluded.category_name,
                        definition_json = excluded.definition_json,
                        updated_at = excluded.updated_at
                    WHERE challenge_catalog_localized.definition_json != excluded.definition_json
                       OR challenge_catalog_localized.category_name != excluded.category_name
                    """,
                    [(localeCode, cid, catName, defJSON, nowISO) for cid, catName, defJSON in catalogRows],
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

    @staticmethod
    def _hashSyncToken(rawToken: str) -> str:
        return hashlib.sha256(str(rawToken).encode("utf-8")).hexdigest()

    def createSyncToken(
        self,
        ownerDiscordID: str,
        ownerDisplayName: str = "",
        label: str = "Terminal76 Sync App",
        scopes: str = "challenges:write,stash:write",
        maxActivePerUser: int = 5,
    ) -> tuple[str, dict]:
        """
        Mints a new revocable companion-app sync token, storing only its SHA-256 hash
        in SQLite (plaintext is returned once to the caller and never persisted).
        """
        ownerKey = str(ownerDiscordID or "").strip()
        if not ownerKey:
            raise ValueError("ownerDiscordID is required.")

        rawToken = f"t76sync_{secrets.token_urlsafe(32)}"
        tokenHash = self._hashSyncToken(rawToken)
        nowISO = _utcNowISO()
        cleanName = str(ownerDisplayName or "").strip()[:80]
        cleanLabel = str(label or "Terminal76 Sync App").strip()[:80] or "Terminal76 Sync App"
        cleanScopes = str(scopes or "challenges:write").strip()[:120] or "challenges:write"

        with closing(self._connect()) as conn, conn:
            cur = conn.execute(
                """
                INSERT INTO sync_tokens (
                    token_hash, owner_discord_id, owner_display_name,
                    label, scopes, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (tokenHash, ownerKey, cleanName, cleanLabel, cleanScopes, nowISO),
            )
            tokenID = int(cur.lastrowid or 0)

            # Cap active tokens per account by revoking oldest overflow rows automatically
            if maxActivePerUser > 0:
                activeRows = conn.execute(
                    """
                    SELECT id FROM sync_tokens
                    WHERE owner_discord_id = ? AND revoked_at IS NULL
                    ORDER BY id DESC
                    """,
                    (ownerKey,),
                ).fetchall()
                overflowIDs = [int(r["id"]) for r in activeRows[maxActivePerUser:]]
                if overflowIDs:
                    placeholders = ",".join("?" for _ in overflowIDs)
                    conn.execute(
                        f"UPDATE sync_tokens SET revoked_at = ? WHERE id IN ({placeholders})",
                        [nowISO, *overflowIDs],
                    )

        metaObj = {
            "id": tokenID,
            "owner_discord_id": ownerKey,
            "owner_display_name": cleanName,
            "label": cleanLabel,
            "scopes": cleanScopes,
            "created_at": nowISO,
            "last_used_at": None,
        }
        return rawToken, metaObj

    def verifySyncToken(
        self,
        rawToken: str | None,
        requiredScope: str = "challenges:write",
        touchLastUsed: bool = True,
    ) -> dict | None:
        """Validates a Bearer sync token against SHA-256 hash & scope; returns owner metadata or None."""
        tokenStr = str(rawToken or "").strip()
        if not tokenStr.startswith("t76sync_") or len(tokenStr) < 32:
            return None

        tokenHash = self._hashSyncToken(tokenStr)
        with closing(self._connect()) as conn, conn:
            row = conn.execute(
                """
                SELECT id, owner_discord_id, owner_display_name, label,
                       scopes, created_at, last_used_at
                FROM sync_tokens
                WHERE token_hash = ? AND revoked_at IS NULL
                """,
                (tokenHash,),
            ).fetchone()
            if not row:
                return None

            grantedScopes = {s.strip() for s in str(row["scopes"] or "").split(",") if s.strip()}
            if requiredScope and requiredScope not in grantedScopes:
                return None

            lastUsedVal = row["last_used_at"]
            if touchLastUsed:
                nowISO = _utcNowISO()
                conn.execute(
                    "UPDATE sync_tokens SET last_used_at = ? WHERE id = ?",
                    (nowISO, int(row["id"])),
                )
                lastUsedVal = nowISO

            return {
                "id": int(row["id"]),
                "owner_discord_id": str(row["owner_discord_id"]),
                "owner_display_name": str(row["owner_display_name"] or ""),
                "label": str(row["label"] or "Terminal76 Sync App"),
                "scopes": str(row["scopes"] or ""),
                "created_at": str(row["created_at"] or ""),
                "last_used_at": str(lastUsedVal or ""),
            }

    def listActiveSyncTokens(self, ownerDiscordID: str) -> list[dict]:
        """Lists active (non-revoked) sync app links for a Discord user (never returns hashes)."""
        ownerKey = str(ownerDiscordID or "").strip()
        if not ownerKey:
            return []
        with closing(self._connect()) as conn:
            rows = conn.execute(
                """
                SELECT id, label, scopes, created_at, last_used_at
                FROM sync_tokens
                WHERE owner_discord_id = ? AND revoked_at IS NULL
                ORDER BY id DESC
                """,
                (ownerKey,),
            ).fetchall()
            return [
                {
                    "id": int(r["id"]),
                    "label": str(r["label"] or "Terminal76 Sync App"),
                    "scopes": str(r["scopes"] or ""),
                    "created_at": str(r["created_at"] or ""),
                    "last_used_at": str(r["last_used_at"] or ""),
                }
                for r in rows
            ]

    def revokeUserSyncTokens(
        self,
        ownerDiscordID: str,
        tokenID: int | None = None,
    ) -> int:
        """Revokes either one specific sync token or all active sync tokens for a Discord user."""
        ownerKey = str(ownerDiscordID or "").strip()
        if not ownerKey:
            return 0
        nowISO = _utcNowISO()
        with closing(self._connect()) as conn, conn:
            if tokenID is not None:
                cur = conn.execute(
                    """
                    UPDATE sync_tokens
                    SET revoked_at = ?
                    WHERE owner_discord_id = ? AND id = ? AND revoked_at IS NULL
                    """,
                    (nowISO, ownerKey, int(tokenID)),
                )
            else:
                cur = conn.execute(
                    """
                    UPDATE sync_tokens
                    SET revoked_at = ?
                    WHERE owner_discord_id = ? AND revoked_at IS NULL
                    """,
                    (nowISO, ownerKey),
                )
            return int(cur.rowcount or 0)

    def getStats(self) -> dict:
        """Lightweight read-only stats summary."""
        if not self.dbPath.exists():
            return {"exists": False, "profile_count": 0, "catalog_count": 0}
        try:
            with closing(self._connect()) as conn:
                row = conn.execute(
                    "SELECT COUNT(*) AS cnt, MAX(updated_at) AS latest FROM challenge_profiles"
                ).fetchone()
                locRow = conn.execute(
                    "SELECT COUNT(*) AS cnt FROM challenge_catalog_localized"
                ).fetchone()
                catRow = conn.execute(
                    "SELECT COUNT(*) AS cnt FROM challenge_catalog"
                ).fetchone()
                localeRows = conn.execute(
                    "SELECT DISTINCT locale_code FROM challenge_catalog_localized ORDER BY locale_code"
                ).fetchall()
                locCount = int(locRow["cnt"] or 0) if locRow else 0
                legacyCount = int(catRow["cnt"] or 0) if catRow else 0
                return {
                    "exists": True,
                    "profile_count": int(row["cnt"] or 0) if row else 0,
                    "catalog_count": locCount if locCount > 0 else legacyCount,
                    "locales": [str(r["locale_code"]) for r in localeRows],
                    "latest_updated_at": str(row["latest"] or "") if row else "",
                }
        except sqlite3.Error:
            return {"exists": True, "profile_count": 0, "catalog_count": 0, "latest_updated_at": ""}
