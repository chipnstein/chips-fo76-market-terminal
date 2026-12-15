"""
Read-only SQLite query layer for Terminal76.trade's curated Appalachia spawn database
(`data/appalachia_spawns.db`).

Strictly isolated from `market_history.db`, `listings.db`, and `personal_stash.db`.
Built and refreshed atomically by `collectors/sync_map_spawns.py`.
"""

from __future__ import annotations

from pathlib import Path
import sqlite3


rootDir = Path(__file__).resolve().parent.parent
defaultMapSpawnsDBPath = rootDir / "data" / "appalachia_spawns.db"

# Verified Burning Springs 4096x4096 linear affine calibration constants
# (fitted against MapMarker world coords and visually confirmed across 8 Appalachia landmarks)
burningSpringsCalibration: dict[str, float] = {
    "imgWidthPx": 4096.0,
    "imgHeightPx": 4096.0,
    "scaleX": 0.00708,
    "offsetX": 2048.0,
    "scaleY": -0.00728,
    "offsetY": 2048.0,
}


def worldToMapPixel(worldX: float, worldY: float) -> tuple[float, float]:
    """Converts Fallout 76 Appalachia worldspace (X, Y) into top-left 4096x4096 pixel coords."""
    cfg = burningSpringsCalibration
    pxX = float(worldX) * cfg["scaleX"] + cfg["offsetX"]
    pxY = float(worldY) * cfg["scaleY"] + cfg["offsetY"]
    pxX = max(0.0, min(cfg["imgWidthPx"], pxX))
    pxY = max(0.0, min(cfg["imgHeightPx"], pxY))
    return round(pxX, 1), round(pxY, 1)


def initMapSpawnsSchema(conn: sqlite3.Connection) -> None:
    """Creates the indexed curated spawn database schema on a fresh SQLite connection."""
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS meta (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS locations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            label TEXT NOT NULL,
            icon TEXT NOT NULL DEFAULT '',
            world_x REAL NOT NULL,
            world_y REAL NOT NULL,
            pixel_x REAL NOT NULL,
            pixel_y REAL NOT NULL,
            is_minerva_camp INTEGER NOT NULL DEFAULT 0
        );
        CREATE INDEX IF NOT EXISTS idx_locations_label ON locations(label COLLATE NOCASE);

        CREATE TABLE IF NOT EXISTS entities (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            slug TEXT NOT NULL UNIQUE,
            display_name TEXT NOT NULL,
            category TEXT NOT NULL,
            sub_category TEXT NOT NULL DEFAULT '',
            total_spawns INTEGER NOT NULL DEFAULT 0,
            guaranteed_spawns INTEGER NOT NULL DEFAULT 0,
            cluster_count INTEGER NOT NULL DEFAULT 0,
            search_aliases TEXT NOT NULL DEFAULT ''
        );
        CREATE INDEX IF NOT EXISTS idx_entities_category ON entities(category, total_spawns DESC);
        CREATE INDEX IF NOT EXISTS idx_entities_name ON entities(display_name COLLATE NOCASE);

        CREATE TABLE IF NOT EXISTS spawn_clusters (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            entity_id INTEGER NOT NULL,
            pixel_x REAL NOT NULL,
            pixel_y REAL NOT NULL,
            world_x REAL NOT NULL,
            world_y REAL NOT NULL,
            spawn_count INTEGER NOT NULL DEFAULT 1,
            guaranteed_count INTEGER NOT NULL DEFAULT 0,
            max_chance REAL NOT NULL DEFAULT 1.0,
            is_interior INTEGER NOT NULL DEFAULT 0,
            space_name TEXT NOT NULL DEFAULT 'Appalachia',
            nearest_poi TEXT NOT NULL DEFAULT '',
            FOREIGN KEY (entity_id) REFERENCES entities(id) ON DELETE CASCADE
        );
        CREATE INDEX IF NOT EXISTS idx_clusters_entity_rank
            ON spawn_clusters(entity_id, spawn_count DESC, max_chance DESC);
        """
    )


class MapSpawnsDB:
    """Lightweight read-only interface for querying curated Fallout 76 spawn clusters & POIs."""

    def __init__(self, dbPath: Path | str | None = None) -> None:
        self.dbPath = Path(dbPath) if dbPath else defaultMapSpawnsDBPath

    def isAvailable(self) -> bool:
        return self.dbPath.exists() and self.dbPath.stat().st_size > 16_384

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
            metaMap["db_size_mb"] = f"{self.dbPath.stat().st_size / (1024 * 1024):.2f}"
            return metaMap

    def listCategories(self) -> list[dict]:
        if not self.isAvailable():
            return []
        with self._connectRO() as conn:
            rows = conn.execute(
                "SELECT category, COUNT(*) AS entity_count, SUM(total_spawns) AS total_spawns "
                "FROM entities GROUP BY category ORDER BY entity_count DESC, category ASC"
            ).fetchall()
            return [dict(r) for r in rows]

    def searchEntities(
        self,
        query: str = "",
        category: str = "All",
        limit: int = 80,
    ) -> list[dict]:
        if not self.isAvailable():
            return []
        cleanQ = str(query or "").strip()
        sqlParts = ["SELECT * FROM entities WHERE 1=1"]
        params: list = []

        if category and category != "All":
            sqlParts.append("AND category = ?")
            params.append(category)

        if cleanQ:
            likePat = f"%{cleanQ}%"
            prefixPat = f"{cleanQ}%"
            sqlParts.append(
                "AND (display_name LIKE ? COLLATE NOCASE OR search_aliases LIKE ? COLLATE NOCASE)"
            )
            params.extend([likePat, likePat])
            sqlParts.append(
                "ORDER BY CASE "
                "WHEN lower(display_name) = lower(?) THEN 0 "
                "WHEN display_name LIKE ? COLLATE NOCASE THEN 1 "
                "ELSE 2 END, total_spawns DESC, display_name ASC"
            )
            params.extend([cleanQ, prefixPat])
        else:
            sqlParts.append("ORDER BY total_spawns DESC, display_name ASC")

        sqlParts.append("LIMIT ?")
        params.append(max(1, int(limit)))

        with self._connectRO() as conn:
            rows = conn.execute(" ".join(sqlParts), params).fetchall()
            return [dict(r) for r in rows]

    def getEntityBySlug(self, slug: str) -> dict | None:
        if not self.isAvailable() or not slug:
            return None
        with self._connectRO() as conn:
            row = conn.execute("SELECT * FROM entities WHERE slug = ?", (slug,)).fetchone()
            return dict(row) if row else None

    def getEntitiesBySlugs(self, slugs: list[str]) -> list[dict]:
        cleanSlugs = [str(s).strip() for s in slugs if str(s).strip()]
        if not self.isAvailable() or not cleanSlugs:
            return []
        placeholders = ",".join("?" for _ in cleanSlugs)
        with self._connectRO() as conn:
            rows = conn.execute(
                f"SELECT * FROM entities WHERE slug IN ({placeholders}) ORDER BY total_spawns DESC",
                cleanSlugs,
            ).fetchall()
            return [dict(r) for r in rows]

    def getClustersForEntity(
        self,
        entityID: int,
        *,
        guaranteedOnly: bool = False,
        includeInteriors: bool = True,
        maxClusters: int = 120,
    ) -> list[dict]:
        return self.getClustersForEntities(
            [entityID],
            guaranteedOnly=guaranteedOnly,
            includeInteriors=includeInteriors,
            maxClusters=maxClusters,
        )

    def getClustersForEntities(
        self,
        entityIDs: list[int],
        *,
        guaranteedOnly: bool = False,
        includeInteriors: bool = True,
        maxClusters: int = 120,
    ) -> list[dict]:
        cleanIDs = [int(eid) for eid in entityIDs if eid is not None]
        if not self.isAvailable() or not cleanIDs:
            return []
        placeholders = ",".join("?" for _ in cleanIDs)
        sqlParts = [
            f"SELECT c.*, e.display_name AS entity_name, e.category AS entity_category "
            f"FROM spawn_clusters c JOIN entities e ON c.entity_id = e.id "
            f"WHERE c.entity_id IN ({placeholders})"
        ]
        params: list = list(cleanIDs)
        if guaranteedOnly:
            sqlParts.append("AND c.guaranteed_count > 0")
        if not includeInteriors:
            sqlParts.append("AND c.is_interior = 0")
        sqlParts.append("ORDER BY c.spawn_count DESC, c.guaranteed_count DESC, c.max_chance DESC LIMIT ?")
        params.append(max(1, int(maxClusters)))

        with self._connectRO() as conn:
            rows = conn.execute(" ".join(sqlParts), params).fetchall()
            return [dict(r) for r in rows]

    def searchLocations(self, query: str = "", limit: int = 60) -> list[dict]:
        if not self.isAvailable():
            return []
        cleanQ = str(query or "").strip()
        with self._connectRO() as conn:
            if cleanQ:
                rows = conn.execute(
                    "SELECT * FROM locations WHERE label LIKE ? COLLATE NOCASE "
                    "ORDER BY CASE WHEN label LIKE ? COLLATE NOCASE THEN 0 ELSE 1 END, label ASC LIMIT ?",
                    (f"%{cleanQ}%", f"{cleanQ}%", max(1, int(limit))),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM locations ORDER BY is_minerva_camp DESC, label ASC LIMIT ?",
                    (max(1, int(limit)),),
                ).fetchall()
            return [dict(r) for r in rows]

    def getLocationByLabel(self, label: str) -> dict | None:
        if not self.isAvailable() or not label:
            return None
        with self._connectRO() as conn:
            row = conn.execute(
                "SELECT * FROM locations WHERE lower(label) = lower(?) LIMIT 1",
                (label.strip(),),
            ).fetchone()
            if row:
                return dict(row)
            row = conn.execute(
                "SELECT * FROM locations WHERE label LIKE ? COLLATE NOCASE LIMIT 1",
                (f"%{label.strip()}%",),
            ).fetchone()
            return dict(row) if row else None
