import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

rootDir = Path(__file__).resolve().parent.parent
archiveDBPath = rootDir / "data" / "listings_archive.db"
validFinalStatuses = ("COMPLETED", "PARTIALLY_COMPLETE", "CANCELLED")


class ArchiveDB:
    """Append-only SQLite store for finalized listings and verified sale history."""

    def __init__(self, dbPath: Path = archiveDBPath):
        self.dbPath = Path(dbPath)
        self.dbPath.parent.mkdir(parents=True, exist_ok=True)
        self._initDB()

    def _connect(self) -> sqlite3.Connection:
        sqlConn = sqlite3.connect(self.dbPath, timeout=15.0)
        sqlConn.row_factory = sqlite3.Row
        sqlConn.execute("PRAGMA journal_mode=WAL;")
        sqlConn.execute("PRAGMA foreign_keys=ON;")
        return sqlConn

    def _initDB(self) -> None:
        """Creates archive tables, indexes, and immutability triggers."""
        with closing(self._connect()) as sqlConn, sqlConn:
            sqlConn.executescript(
                """
                CREATE TABLE IF NOT EXISTS archived_listings (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    original_listing_id INTEGER NOT NULL UNIQUE,
                    discord_id TEXT NOT NULL,
                    username TEXT NOT NULL,
                    global_name TEXT,
                    ign TEXT,
                    reddit_username TEXT,
                    platform TEXT NOT NULL,
                    trade_type TEXT NOT NULL,
                    currency TEXT NOT NULL,
                    bundle_price REAL,
                    final_status TEXT NOT NULL CHECK (
                        final_status IN ('COMPLETED', 'PARTIALLY_COMPLETE', 'CANCELLED')
                    ),
                    created_at TEXT NOT NULL,
                    archived_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS archived_listing_items (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    archived_listing_id INTEGER NOT NULL,
                    item_name TEXT NOT NULL,
                    original_qty INTEGER NOT NULL,
                    completed_qty INTEGER NOT NULL DEFAULT 0,
                    cancelled_qty INTEGER NOT NULL DEFAULT 0,
                    price_each REAL,
                    price_lot REAL,
                    FOREIGN KEY (archived_listing_id) REFERENCES archived_listings(id)
                );

                CREATE TABLE IF NOT EXISTS archived_sales (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    archived_listing_id INTEGER NOT NULL,
                    item_name TEXT NOT NULL,
                    sold_qty INTEGER NOT NULL,
                    unit_price REAL,
                    pricing_mode TEXT NOT NULL,
                    total_price REAL,
                    sold_at TEXT NOT NULL,
                    FOREIGN KEY (archived_listing_id) REFERENCES archived_listings(id)
                );

                CREATE INDEX IF NOT EXISTS idx_archived_listings_status_time
                    ON archived_listings (final_status, archived_at DESC);

                CREATE INDEX IF NOT EXISTS idx_archived_listings_discord
                    ON archived_listings (discord_id, archived_at DESC);

                CREATE INDEX IF NOT EXISTS idx_archived_listings_platform_time
                    ON archived_listings (platform, archived_at DESC);

                CREATE INDEX IF NOT EXISTS idx_archived_sales_listing
                    ON archived_sales (archived_listing_id);

                -- Enforce append-only immutability at the database engine level so
                -- finalized market history can never be altered or deleted accidentally.
                CREATE TRIGGER IF NOT EXISTS trg_no_update_archived_listings
                BEFORE UPDATE ON archived_listings
                BEGIN
                    SELECT RAISE(ABORT, 'Archive records are immutable and cannot be modified');
                END;

                CREATE TRIGGER IF NOT EXISTS trg_no_delete_archived_listings
                BEFORE DELETE ON archived_listings
                BEGIN
                    SELECT RAISE(ABORT, 'Archive records are immutable and cannot be deleted');
                END;

                CREATE TRIGGER IF NOT EXISTS trg_no_update_archived_items
                BEFORE UPDATE ON archived_listing_items
                BEGIN
                    SELECT RAISE(ABORT, 'Archive records are immutable and cannot be modified');
                END;

                CREATE TRIGGER IF NOT EXISTS trg_no_delete_archived_items
                BEFORE DELETE ON archived_listing_items
                BEGIN
                    SELECT RAISE(ABORT, 'Archive records are immutable and cannot be deleted');
                END;

                CREATE TRIGGER IF NOT EXISTS trg_no_update_archived_sales
                BEFORE UPDATE ON archived_sales
                BEGIN
                    SELECT RAISE(ABORT, 'Archive records are immutable and cannot be modified');
                END;

                CREATE TRIGGER IF NOT EXISTS trg_no_delete_archived_sales
                BEFORE DELETE ON archived_sales
                BEGIN
                    SELECT RAISE(ABORT, 'Archive records are immutable and cannot be deleted');
                END;
                """
            )

            # Non-destructive migration for existing archive DBs predating IGN / Reddit snapshots
            archivedColNames = {
                colRow["name"]
                for colRow in sqlConn.execute("PRAGMA table_info(archived_listings)").fetchall()
            }
            if "ign" not in archivedColNames:
                sqlConn.execute("ALTER TABLE archived_listings ADD COLUMN ign TEXT")
            if "reddit_username" not in archivedColNames:
                sqlConn.execute("ALTER TABLE archived_listings ADD COLUMN reddit_username TEXT")

    def archiveListing(
        self,
        listingRecord: dict,
        itemSnapshots: list[dict],
        saleRecords: list[dict],
        finalStatus: str,
    ) -> int:
        """
        Atomically inserts a finalized listing, its final item breakdown, and
        all verified sale records into the immutable archive database.
        """
        if finalStatus not in validFinalStatuses:
            raise ValueError(f"Invalid finalStatus '{finalStatus}'. Must be one of {validFinalStatuses}.")

        archivedAtISO = datetime.now(timezone.utc).isoformat()

        with closing(self._connect()) as sqlConn, sqlConn:
            headerCursor = sqlConn.execute(
                """
                INSERT INTO archived_listings (
                    original_listing_id, discord_id, username, global_name,
                    ign, reddit_username, platform, trade_type, currency,
                    bundle_price, final_status, created_at, archived_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    int(listingRecord["id"]),
                    listingRecord["discord_id"],
                    listingRecord["username"],
                    listingRecord.get("global_name"),
                    listingRecord.get("ign"),
                    listingRecord.get("reddit_username"),
                    listingRecord["platform"],
                    listingRecord["trade_type"],
                    listingRecord["currency"],
                    listingRecord.get("bundle_price"),
                    finalStatus,
                    listingRecord["created_at"],
                    archivedAtISO,
                ),
            )
            archivedListingID = headerCursor.lastrowid

            if itemSnapshots:
                sqlConn.executemany(
                    """
                    INSERT INTO archived_listing_items (
                        archived_listing_id, item_name, original_qty,
                        completed_qty, cancelled_qty, price_each, price_lot
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    [
                        (
                            archivedListingID,
                            snapRow["item_name"],
                            int(snapRow["original_qty"]),
                            int(snapRow["completed_qty"]),
                            int(snapRow["cancelled_qty"]),
                            snapRow.get("price_each"),
                            snapRow.get("price_lot"),
                        )
                        for snapRow in itemSnapshots
                    ],
                )

            if saleRecords:
                sqlConn.executemany(
                    """
                    INSERT INTO archived_sales (
                        archived_listing_id, item_name, sold_qty,
                        unit_price, pricing_mode, total_price, sold_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    [
                        (
                            archivedListingID,
                            saleRow["item_name"],
                            int(saleRow["sold_qty"]),
                            saleRow.get("unit_price"),
                            saleRow["pricing_mode"],
                            saleRow.get("total_price"),
                            saleRow["sold_at"],
                        )
                        for saleRow in saleRecords
                    ],
                )

            return archivedListingID

    def getArchivedListings(
        self, limit: int = 50, discordID: str | None = None
    ) -> list[dict]:
        """Returns archived listings newest-first with their final items and verified sales."""
        with closing(self._connect()) as sqlConn:
            if discordID is not None:
                headerRows = sqlConn.execute(
                    """
                    SELECT *
                    FROM archived_listings
                    WHERE discord_id = ?
                    ORDER BY archived_at DESC
                    LIMIT ?
                    """,
                    (discordID, limit),
                ).fetchall()
            else:
                headerRows = sqlConn.execute(
                    """
                    SELECT *
                    FROM archived_listings
                    ORDER BY archived_at DESC
                    LIMIT ?
                    """,
                    (limit,),
                ).fetchall()

            archivedList = []
            for headerRow in headerRows:
                archivedID = headerRow["id"]
                itemRows = sqlConn.execute(
                    """
                    SELECT item_name, original_qty, completed_qty,
                           cancelled_qty, price_each, price_lot
                    FROM archived_listing_items
                    WHERE archived_listing_id = ?
                    ORDER BY id ASC
                    """,
                    (archivedID,),
                ).fetchall()
                saleRows = sqlConn.execute(
                    """
                    SELECT item_name, sold_qty, unit_price,
                           pricing_mode, total_price, sold_at
                    FROM archived_sales
                    WHERE archived_listing_id = ?
                    ORDER BY sold_at ASC, id ASC
                    """,
                    (archivedID,),
                ).fetchall()

                entryDict = dict(headerRow)
                entryDict["items"] = [dict(itemRow) for itemRow in itemRows]
                entryDict["sales"] = [dict(saleRow) for saleRow in saleRows]
                archivedList.append(entryDict)

            return archivedList

    def getArchivedSalesForTrading(
        self, platformCode: str, limit: int = 100_000
    ) -> list[dict]:
        """
        Fetches verified completed sale rows from archived listings for Trading analytics.
        Cancelled-without-sale listings have no rows in archived_sales and are excluded naturally.
        """
        with closing(self._connect()) as sqlConn:
            saleRows = sqlConn.execute(
                """
                SELECT
                    s.id AS sale_id,
                    l.id AS archived_listing_id,
                    l.original_listing_id,
                    s.sold_at AS created_utc,
                    l.platform,
                    l.trade_type,
                    l.currency,
                    s.item_name,
                    s.sold_qty,
                    s.unit_price,
                    s.pricing_mode,
                    s.total_price,
                    l.final_status,
                    l.username,
                    l.global_name
                FROM archived_sales s
                JOIN archived_listings l ON s.archived_listing_id = l.id
                WHERE l.platform = ?
                ORDER BY s.sold_at DESC
                LIMIT ?
                """,
                (platformCode.upper(), limit),
            ).fetchall()
            return [dict(saleRow) for saleRow in saleRows]

    def countListingsCreatedSince(self, discordID: str, sinceISO: str) -> int:
        """
        Counts archived listings originally created by discordID at or after sinceISO.
        Used by ListingsDB to enforce the rolling 24-hour posting quota even after cancellations.
        """
        with closing(self._connect()) as sqlConn:
            countRow = sqlConn.execute(
                """
                SELECT COUNT(*) AS cnt
                FROM archived_listings
                WHERE discord_id = ? AND created_at >= ?
                """,
                (str(discordID), str(sinceISO)),
            ).fetchone()
            return int(countRow["cnt"]) if countRow is not None else 0
