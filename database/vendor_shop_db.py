"""
Isolated SQLite store for the Admin-only Vendor Shop & Stash Inventory prototype.

Uses a dedicated gitignored database (data/vendor_shop.db) completely decoupled from
listings.db, listings_archive.db, and market_history.db so prototype work never affects
live market data or public listings.
"""

from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
import sqlite3

rootDir = Path(__file__).resolve().parent.parent
vendorShopDBPath = rootDir / "data" / "vendor_shop.db"


class VendorShopDB:
    def __init__(self, dbPath: Path = vendorShopDBPath):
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
                CREATE TABLE IF NOT EXISTS stash_imports (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    owner_discord_id TEXT NOT NULL,
                    character_name TEXT NOT NULL,
                    source_filename TEXT,
                    detected_format TEXT,
                    raw_row_count INTEGER NOT NULL DEFAULT 0,
                    item_count INTEGER NOT NULL DEFAULT 0,
                    imported_at TEXT NOT NULL,
                    UNIQUE(owner_discord_id, character_name)
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS stash_items (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    owner_discord_id TEXT NOT NULL,
                    character_name TEXT NOT NULL,
                    item_key TEXT NOT NULL,
                    raw_name TEXT NOT NULL,
                    clean_name TEXT NOT NULL,
                    item_type TEXT NOT NULL,
                    star_count INTEGER NOT NULL DEFAULT 0,
                    item_level INTEGER NOT NULL DEFAULT 0,
                    is_tradable INTEGER NOT NULL DEFAULT 1,
                    is_custom_name INTEGER NOT NULL DEFAULT 0,
                    total_qty INTEGER NOT NULL,
                    inv_qty INTEGER NOT NULL DEFAULT 0,
                    stash_qty INTEGER NOT NULL DEFAULT 0,
                    UNIQUE(owner_discord_id, character_name, item_key)
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS shop_items (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    owner_discord_id TEXT NOT NULL,
                    character_name TEXT NOT NULL,
                    item_key TEXT NOT NULL,
                    display_name TEXT NOT NULL,
                    item_type TEXT NOT NULL,
                    star_count INTEGER NOT NULL DEFAULT 0,
                    available_qty INTEGER NOT NULL DEFAULT 1,
                    listed_qty INTEGER NOT NULL DEFAULT 1,
                    currency TEXT NOT NULL DEFAULT 'L',
                    price_each REAL,
                    price_lot REAL,
                    status TEXT NOT NULL DEFAULT 'ACTIVE',
                    notes TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    UNIQUE(owner_discord_id, character_name, item_key)
                )
                """
            )
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_stash_owner_char
                ON stash_items (owner_discord_id, character_name, item_type)
                """
            )
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_shop_owner_status
                ON shop_items (owner_discord_id, status, character_name)
                """
            )

    def replaceCharacterStash(
        self,
        ownerDiscordID: str,
        characterName: str,
        parsedItems: list[dict],
        sourceFilename: str = "itemsmod.ini",
        detectedFormat: str = "csv",
        rawRowCount: int = 0,
    ) -> dict:
        """
        Replaces the character's stash snapshot with the latest export (dropping any items
        missing or at 0 qty), and reconciles existing shop_items for that character:
          - Removes shop items that are no longer in the export (qty dropped to 0).
          - Updates available_qty (and clamps listed_qty if needed) while preserving prices/notes.
        """
        cleanChar = characterName.strip() or "Main"
        nowISO = datetime.now(timezone.utc).isoformat()
        nonZeroItems = [item for item in parsedItems if int(item.get("totalQty") or 0) > 0]
        newQtyByKey = {item["itemKey"]: int(item["totalQty"]) for item in nonZeroItems}

        with closing(self._connect()) as conn, conn:
            conn.execute(
                """
                INSERT INTO stash_imports
                    (owner_discord_id, character_name, source_filename, detected_format,
                     raw_row_count, item_count, imported_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(owner_discord_id, character_name) DO UPDATE SET
                    source_filename = excluded.source_filename,
                    detected_format = excluded.detected_format,
                    raw_row_count = excluded.raw_row_count,
                    item_count = excluded.item_count,
                    imported_at = excluded.imported_at
                """,
                (
                    str(ownerDiscordID),
                    cleanChar,
                    sourceFilename,
                    detectedFormat,
                    int(rawRowCount),
                    len(nonZeroItems),
                    nowISO,
                ),
            )

            conn.execute(
                "DELETE FROM stash_items WHERE owner_discord_id = ? AND character_name = ?",
                (str(ownerDiscordID), cleanChar),
            )

            conn.executemany(
                """
                INSERT INTO stash_items
                    (owner_discord_id, character_name, item_key, raw_name, clean_name,
                     item_type, star_count, item_level, is_tradable, is_custom_name,
                     total_qty, inv_qty, stash_qty)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        str(ownerDiscordID),
                        cleanChar,
                        item["itemKey"],
                        item["rawName"],
                        item["cleanName"],
                        item["itemType"],
                        int(item.get("starCount") or 0),
                        int(item.get("itemLevel") or 0),
                        1 if item.get("isTradable", True) else 0,
                        1 if item.get("isCustomOrUnmatched", False) else 0,
                        int(item["totalQty"]),
                        int(item.get("invQty") or 0),
                        int(item.get("stashQty") or 0),
                    )
                    for item in nonZeroItems
                ],
            )

            # Reconcile existing shop items linked to this character slot
            existingShopRows = conn.execute(
                """
                SELECT id, item_key, listed_qty
                FROM shop_items
                WHERE owner_discord_id = ? AND character_name = ?
                """,
                (str(ownerDiscordID), cleanChar),
            ).fetchall()

            updatedShopCount = 0
            droppedShopCount = 0
            for shopRow in existingShopRows:
                sKey = shopRow["item_key"]
                # Keep manual custom items (key prefix 'manual|') untouched during file sync
                if str(sKey).startswith("manual|"):
                    continue
                if sKey not in newQtyByKey or newQtyByKey[sKey] <= 0:
                    conn.execute("DELETE FROM shop_items WHERE id = ?", (shopRow["id"],))
                    droppedShopCount += 1
                else:
                    newAvail = newQtyByKey[sKey]
                    clampedListed = min(int(shopRow["listed_qty"]), newAvail)
                    conn.execute(
                        """
                        UPDATE shop_items
                        SET available_qty = ?, listed_qty = ?, updated_at = ?
                        WHERE id = ?
                        """,
                        (newAvail, max(1, clampedListed), nowISO, shopRow["id"]),
                    )
                    updatedShopCount += 1

        return {
            "characterName": cleanChar,
            "importedCount": len(nonZeroItems),
            "updatedShopCount": updatedShopCount,
            "droppedShopCount": droppedShopCount,
        }

    def listCharacterImports(self, ownerDiscordID: str) -> list[dict]:
        with closing(self._connect()) as conn:
            rows = conn.execute(
                """
                SELECT character_name, source_filename, detected_format,
                       raw_row_count, item_count, imported_at
                FROM stash_imports
                WHERE owner_discord_id = ?
                ORDER BY imported_at DESC
                """,
                (str(ownerDiscordID),),
            ).fetchall()
            return [dict(r) for r in rows]

    def deleteCharacterSlot(self, ownerDiscordID: str, characterName: str) -> None:
        """Removes a character's stash snapshot, import metadata, and linked shop entries."""
        with closing(self._connect()) as conn, conn:
            conn.execute(
                "DELETE FROM stash_items WHERE owner_discord_id = ? AND character_name = ?",
                (str(ownerDiscordID), characterName),
            )
            conn.execute(
                "DELETE FROM stash_imports WHERE owner_discord_id = ? AND character_name = ?",
                (str(ownerDiscordID), characterName),
            )
            conn.execute(
                "DELETE FROM shop_items WHERE owner_discord_id = ? AND character_name = ?",
                (str(ownerDiscordID), characterName),
            )

    def listStashItems(
        self,
        ownerDiscordID: str,
        characterName: str | None = None,
    ) -> list[dict]:
        with closing(self._connect()) as conn:
            if characterName and characterName != "All Characters":
                rows = conn.execute(
                    """
                    SELECT * FROM stash_items
                    WHERE owner_discord_id = ? AND character_name = ?
                    ORDER BY item_type ASC, star_count DESC, clean_name ASC
                    """,
                    (str(ownerDiscordID), characterName),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT * FROM stash_items
                    WHERE owner_discord_id = ?
                    ORDER BY character_name ASC, item_type ASC, star_count DESC, clean_name ASC
                    """,
                    (str(ownerDiscordID),),
                ).fetchall()
            return [dict(r) for r in rows]

    def findExistingShopItem(
        self,
        ownerDiscordID: str,
        characterName: str,
        itemKey: str,
        displayName: str | None = None,
    ) -> dict | None:
        """Detects duplicates by exact item_key or matching display_name on the same character."""
        with closing(self._connect()) as conn:
            row = conn.execute(
                """
                SELECT * FROM shop_items
                WHERE owner_discord_id = ? AND character_name = ? AND item_key = ?
                LIMIT 1
                """,
                (str(ownerDiscordID), characterName, itemKey),
            ).fetchone()
            if row:
                return dict(row)
            if displayName:
                rowByName = conn.execute(
                    """
                    SELECT * FROM shop_items
                    WHERE owner_discord_id = ? AND character_name = ? AND LOWER(display_name) = LOWER(?)
                    LIMIT 1
                    """,
                    (str(ownerDiscordID), characterName, displayName.strip()),
                ).fetchone()
                if rowByName:
                    return dict(rowByName)
            return None

    def upsertShopItem(
        self,
        ownerDiscordID: str,
        characterName: str,
        itemKey: str,
        displayName: str,
        itemType: str,
        starCount: int,
        availableQty: int,
        listedQty: int,
        currency: str = "L",
        priceEach: float | None = None,
        priceLot: float | None = None,
        status: str = "ACTIVE",
        notes: str = "",
    ) -> int:
        nowISO = datetime.now(timezone.utc).isoformat()
        cleanStatus = status if status in ("ACTIVE", "PAUSED") else "ACTIVE"
        safeAvail = max(1, int(availableQty))
        safeListed = max(1, min(int(listedQty), safeAvail)) if availableQty > 0 else max(1, int(listedQty))

        with closing(self._connect()) as conn, conn:
            conn.execute(
                """
                INSERT INTO shop_items
                    (owner_discord_id, character_name, item_key, display_name, item_type,
                     star_count, available_qty, listed_qty, currency, price_each, price_lot,
                     status, notes, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(owner_discord_id, character_name, item_key) DO UPDATE SET
                    display_name = excluded.display_name,
                    item_type = excluded.item_type,
                    star_count = excluded.star_count,
                    available_qty = excluded.available_qty,
                    listed_qty = excluded.listed_qty,
                    currency = excluded.currency,
                    price_each = excluded.price_each,
                    price_lot = excluded.price_lot,
                    status = excluded.status,
                    notes = excluded.notes,
                    updated_at = excluded.updated_at
                """,
                (
                    str(ownerDiscordID),
                    characterName.strip() or "Main",
                    itemKey,
                    displayName.strip(),
                    itemType,
                    int(starCount),
                    safeAvail,
                    safeListed,
                    currency,
                    priceEach,
                    priceLot,
                    cleanStatus,
                    notes.strip() or None,
                    nowISO,
                    nowISO,
                ),
            )
            row = conn.execute(
                """
                SELECT id FROM shop_items
                WHERE owner_discord_id = ? AND character_name = ? AND item_key = ?
                """,
                (str(ownerDiscordID), characterName.strip() or "Main", itemKey),
            ).fetchone()
            return int(row["id"]) if row else 0

    def listShopItems(
        self,
        ownerDiscordID: str,
        characterName: str | None = None,
    ) -> list[dict]:
        with closing(self._connect()) as conn:
            if characterName and characterName != "All Characters":
                rows = conn.execute(
                    """
                    SELECT * FROM shop_items
                    WHERE owner_discord_id = ? AND character_name = ?
                    ORDER BY status ASC, item_type ASC, star_count DESC, display_name ASC
                    """,
                    (str(ownerDiscordID), characterName),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT * FROM shop_items
                    WHERE owner_discord_id = ?
                    ORDER BY status ASC, item_type ASC, star_count DESC, display_name ASC
                    """,
                    (str(ownerDiscordID),),
                ).fetchall()
            return [dict(r) for r in rows]

    def updateShopItem(
        self,
        shopItemID: int,
        ownerDiscordID: str,
        listedQty: int,
        currency: str,
        priceEach: float | None,
        priceLot: float | None,
        status: str,
        notes: str = "",
    ) -> bool:
        nowISO = datetime.now(timezone.utc).isoformat()
        cleanStatus = status if status in ("ACTIVE", "PAUSED") else "ACTIVE"
        with closing(self._connect()) as conn, conn:
            cur = conn.execute(
                """
                UPDATE shop_items
                SET listed_qty = ?, currency = ?, price_each = ?, price_lot = ?,
                    status = ?, notes = ?, updated_at = ?
                WHERE id = ? AND owner_discord_id = ?
                """,
                (
                    max(1, int(listedQty)),
                    currency,
                    priceEach,
                    priceLot,
                    cleanStatus,
                    notes.strip() or None,
                    nowISO,
                    int(shopItemID),
                    str(ownerDiscordID),
                ),
            )
            return cur.rowcount > 0

    def deleteShopItem(self, shopItemID: int, ownerDiscordID: str) -> bool:
        with closing(self._connect()) as conn, conn:
            cur = conn.execute(
                "DELETE FROM shop_items WHERE id = ? AND owner_discord_id = ?",
                (int(shopItemID), str(ownerDiscordID)),
            )
            return cur.rowcount > 0
