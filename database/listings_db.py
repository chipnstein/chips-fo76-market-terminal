import re
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from database.archive_db import ArchiveDB

ROOT_DIR = Path(__file__).resolve().parent.parent
LISTINGS_DB_PATH = ROOT_DIR / "data" / "listings.db"

# Anti-spam posting caps for regular users (Admins/Approvers can be exempted by callers)
maxConcurrentUserListings = 3
maxUserListingsPer24h = 15


def normalizeInviteCode(rawCode: str | None) -> str:
    """Normalizes an invite passphrase (lowercase, collapses spaces/hyphens/underscores)."""
    if not rawCode:
        return ""
    cleanedText = re.sub(r"[\s\-_]+", " ", str(rawCode).strip().lower())
    return cleanedText.strip()


def resolveUnitPrice(
    priceEach: float | None,
    priceLot: float | None,
    itemQty: int,
    pricingMode: str = "AUTO",
    customTotal: float | None = None,
) -> tuple[float | None, float | None, str]:
    """
    Resolves (unitPrice, totalPrice, resolvedMode) for active display or sale recording.

    NOTE (Phase 1A baseline — review after live testing):
    In AUTO mode, priceEach takes priority when present; if only priceLot is set,
    we derive unitPrice as priceLot / itemQty. If neither is set, unitPrice is None.
    """
    normalizedMode = (pricingMode or "AUTO").upper()
    safeQty = int(itemQty)
    unitVal = float(priceEach) if priceEach is not None else None
    lotVal = float(priceLot) if priceLot is not None else None
    bulkUnitVal = (lotVal / safeQty) if (lotVal is not None and safeQty > 0) else None

    if normalizedMode == "MIX":
        if customTotal is not None and safeQty > 0:
            totalVal = float(customTotal)
            return totalVal / safeQty, totalVal, "MIX_CUSTOM"
        # When no custom total is entered, average (midpoint) unit and bulk per-unit prices.
        if unitVal is not None and bulkUnitVal is not None:
            midUnitVal = (unitVal + bulkUnitVal) / 2.0
            return midUnitVal, midUnitVal * safeQty, "MIX_MIDPOINT"
        # Fall back cleanly if only one price type exists on the item.
        if unitVal is not None:
            return unitVal, unitVal * safeQty, "UNIT"
        if bulkUnitVal is not None:
            return bulkUnitVal, lotVal, "BULK"
        return None, None, "UNPRICED"

    if normalizedMode == "BULK":
        if bulkUnitVal is not None:
            return bulkUnitVal, lotVal, "BULK"
        if unitVal is not None:
            return unitVal, unitVal * safeQty, "UNIT"
        return None, None, "UNPRICED"

    if normalizedMode == "UNIT":
        if unitVal is not None:
            return unitVal, unitVal * safeQty, "UNIT"
        if bulkUnitVal is not None:
            return bulkUnitVal, lotVal, "BULK"
        return None, None, "UNPRICED"

    # Default AUTO resolution
    if unitVal is not None:
        return unitVal, unitVal * safeQty, "UNIT"
    if bulkUnitVal is not None:
        return bulkUnitVal, lotVal, "BULK"
    return None, None, "UNPRICED"


class ListingsDB:
    def __init__(
        self,
        db_path: Path = LISTINGS_DB_PATH,
        archiveDB: ArchiveDB | None = None,
    ):
        self.db_path = Path(db_path)
        self._archiveDB = archiveDB
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _getArchiveDB(self) -> ArchiveDB:
        if self._archiveDB is None:
            self._archiveDB = ArchiveDB()
        return self._archiveDB

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=15)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        return conn

    def _init_db(self) -> None:
        with closing(self._connect()) as conn, conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS users (
                    discord_id TEXT PRIMARY KEY,
                    username TEXT NOT NULL,
                    global_name TEXT,
                    avatar_url TEXT,
                    auth_provider TEXT NOT NULL DEFAULT 'discord',
                    ign TEXT,
                    reddit_username TEXT,
                    is_beta_approved INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    last_login TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS invite_codes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    code TEXT NOT NULL UNIQUE,
                    created_at TEXT NOT NULL,
                    is_used INTEGER NOT NULL DEFAULT 0,
                    used_by_discord_id TEXT,
                    used_at TEXT,
                    note TEXT
                );

                CREATE TABLE IF NOT EXISTS sessions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    token_hash TEXT NOT NULL UNIQUE,
                    discord_id TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    FOREIGN KEY (discord_id) REFERENCES users(discord_id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS listings (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    discord_id TEXT NOT NULL,
                    platform TEXT NOT NULL,
                    trade_type TEXT NOT NULL,
                    currency TEXT NOT NULL,
                    bundle_price REAL,
                    status TEXT NOT NULL DEFAULT 'ACTIVE',
                    created_at TEXT NOT NULL,
                    updated_at TEXT,
                    FOREIGN KEY (discord_id) REFERENCES users(discord_id)
                );

                CREATE TABLE IF NOT EXISTS listing_items (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    listing_id INTEGER NOT NULL,
                    item_name TEXT NOT NULL,
                    original_qty INTEGER NOT NULL DEFAULT 1,
                    quantity INTEGER NOT NULL DEFAULT 1,
                    price_each REAL,
                    price_lot REAL,
                    FOREIGN KEY (listing_id) REFERENCES listings(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS listing_sales (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    listing_id INTEGER NOT NULL,
                    listing_item_id INTEGER NOT NULL,
                    item_name TEXT NOT NULL,
                    sold_qty INTEGER NOT NULL,
                    unit_price REAL,
                    pricing_mode TEXT NOT NULL,
                    total_price REAL,
                    sold_at TEXT NOT NULL,
                    FOREIGN KEY (listing_id) REFERENCES listings(id) ON DELETE CASCADE,
                    FOREIGN KEY (listing_item_id) REFERENCES listing_items(id) ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_listings_status_created
                    ON listings(status, created_at DESC);

                CREATE INDEX IF NOT EXISTS idx_listing_items_listing
                    ON listing_items(listing_id);

                CREATE INDEX IF NOT EXISTS idx_listing_sales_listing
                    ON listing_sales(listing_id);

                CREATE INDEX IF NOT EXISTS idx_sessions_expires
                    ON sessions(expires_at);

                CREATE INDEX IF NOT EXISTS idx_invite_codes_used
                    ON invite_codes(is_used, created_at DESC);
                """
            )

            # Non-destructive migration for existing listings.db files
            userColNames = {
                colRow["name"]
                for colRow in conn.execute("PRAGMA table_info(users)").fetchall()
            }
            if "auth_provider" not in userColNames:
                conn.execute("ALTER TABLE users ADD COLUMN auth_provider TEXT NOT NULL DEFAULT 'discord'")
                conn.execute("UPDATE users SET auth_provider = 'discord' WHERE auth_provider IS NULL")
            if "ign" not in userColNames:
                conn.execute("ALTER TABLE users ADD COLUMN ign TEXT")
            if "reddit_username" not in userColNames:
                conn.execute("ALTER TABLE users ADD COLUMN reddit_username TEXT")
            if "is_beta_approved" not in userColNames:
                conn.execute("ALTER TABLE users ADD COLUMN is_beta_approved INTEGER NOT NULL DEFAULT 0")
            if "is_approver" not in userColNames:
                conn.execute("ALTER TABLE users ADD COLUMN is_approver INTEGER NOT NULL DEFAULT 0")
            itemColNames = {
                colRow["name"]
                for colRow in conn.execute("PRAGMA table_info(listing_items)").fetchall()
            }
            if "original_qty" not in itemColNames:
                conn.execute("ALTER TABLE listing_items ADD COLUMN original_qty INTEGER")
                conn.execute(
                    "UPDATE listing_items SET original_qty = quantity WHERE original_qty IS NULL"
                )

            listingColNames = {
                colRow["name"]
                for colRow in conn.execute("PRAGMA table_info(listings)").fetchall()
            }
            if "updated_at" not in listingColNames:
                conn.execute("ALTER TABLE listings ADD COLUMN updated_at TEXT")
            if "flag_reason" not in listingColNames:
                conn.execute("ALTER TABLE listings ADD COLUMN flag_reason TEXT")
            if "reviewed_by" not in listingColNames:
                conn.execute("ALTER TABLE listings ADD COLUMN reviewed_by TEXT")
            if "reviewed_at" not in listingColNames:
                conn.execute("ALTER TABLE listings ADD COLUMN reviewed_at TEXT")
            if "review_note" not in listingColNames:
                conn.execute("ALTER TABLE listings ADD COLUMN review_note TEXT")
            # Non-destructive Audit Log table for Admin & Moderator actions (Site Banner, Moderator Roles, etc.)
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS admin_audit_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at TEXT NOT NULL,
                    actor_discord_id TEXT NOT NULL,
                    actor_name TEXT NOT NULL,
                    actor_role TEXT NOT NULL,
                    action_type TEXT NOT NULL,
                    target_summary TEXT NOT NULL,
                    details TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_admin_audit_created
                ON admin_audit_log (created_at DESC, id DESC);
                """
            )
            # Backfill any NULL updated_at with latest recorded sale time or created_at
            conn.execute(
                """
                UPDATE listings
                SET updated_at = COALESCE(
                    (SELECT MAX(ls.sold_at) FROM listing_sales ls WHERE ls.listing_id = listings.id),
                    created_at
                )
                WHERE updated_at IS NULL
                """
            )

    def upsert_user(
        self,
        discord_id: str,
        username: str,
        global_name: str | None,
        avatar_url: str | None,
        authProvider: str = "discord",
    ) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with closing(self._connect()) as conn, conn:
            conn.execute(
                """
                INSERT INTO users (discord_id, username, global_name, avatar_url, auth_provider, created_at, last_login)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(discord_id) DO UPDATE SET
                    username = excluded.username,
                    global_name = excluded.global_name,
                    avatar_url = excluded.avatar_url,
                    auth_provider = excluded.auth_provider,
                    last_login = excluded.last_login
                """,
                (discord_id, username, global_name, avatar_url, authProvider, now, now),
            )

    def createSession(self, userID: str, tokenHash: str, ttlDays: int = 30) -> str:
        """Stores a hashed persistent session token for userID and returns its ISO expiry."""
        nowDT = datetime.now(timezone.utc)
        expiresISO = (nowDT + timedelta(days=ttlDays)).isoformat()
        with closing(self._connect()) as sqlConn, sqlConn:
            sqlConn.execute(
                """
                INSERT INTO sessions (token_hash, discord_id, created_at, expires_at)
                VALUES (?, ?, ?, ?)
                """,
                (tokenHash, userID, nowDT.isoformat(), expiresISO),
            )
        return expiresISO

    def getUserByID(self, userID: str) -> dict | None:
        """Fetches a full user profile dict (including IGN and optional Reddit username)."""
        with closing(self._connect()) as sqlConn, sqlConn:
            userRow = sqlConn.execute(
                """
                SELECT
                    discord_id,
                    username,
                    global_name,
                    avatar_url,
                    COALESCE(auth_provider, 'discord') AS auth_provider,
                    ign,
                    reddit_username,
                    COALESCE(is_beta_approved, 0) AS is_beta_approved,
                    COALESCE(is_approver, 0) AS is_approver
                FROM users
                WHERE discord_id = ?
                """,
                (str(userID),),
            ).fetchone()
            return dict(userRow) if userRow is not None else None

    def updateUserProfile(
        self,
        userID: str,
        userIGN: str | None,
        redditUsername: str | None = None,
    ) -> dict:
        """
        Updates a user's Fallout 76 IGN and optional Reddit username.
        Trims whitespace and strips leading 'u/' or '/u/' prefixes off Reddit handles.
        """
        cleanIGN = (userIGN or "").strip() or None
        cleanReddit = (redditUsername or "").strip()
        for prefix in ("https://www.reddit.com/u/", "https://reddit.com/u/", "/u/", "u/", "@"):
            if cleanReddit.lower().startswith(prefix):
                cleanReddit = cleanReddit[len(prefix) :].strip()
                break
        cleanReddit = cleanReddit.strip("/") or None

        with closing(self._connect()) as sqlConn, sqlConn:
            cur = sqlConn.execute(
                """
                UPDATE users
                SET ign = ?, reddit_username = ?
                WHERE discord_id = ?
                """,
                (cleanIGN, cleanReddit, str(userID)),
            )
            if cur.rowcount == 0:
                raise ValueError(f"User '{userID}' not found.")

        updatedUser = self.getUserByID(userID)
        assert updatedUser is not None
        return updatedUser

    def getUserBySessionTokenHash(self, tokenHash: str) -> dict | None:
        """
        Looks up an unexpired session by SHA-256 token hash and returns the user profile dict.
        Returns None if the token does not exist or has expired.
        """
        nowISO = datetime.now(timezone.utc).isoformat()
        with closing(self._connect()) as sqlConn, sqlConn:
            userRow = sqlConn.execute(
                """
                SELECT
                    u.discord_id,
                    u.username,
                    u.global_name,
                    u.avatar_url,
                    COALESCE(u.auth_provider, 'discord') AS auth_provider,
                    u.ign,
                    u.reddit_username,
                    COALESCE(u.is_beta_approved, 0) AS is_beta_approved,
                    COALESCE(u.is_approver, 0) AS is_approver
                FROM sessions s
                JOIN users u ON s.discord_id = u.discord_id
                WHERE s.token_hash = ? AND s.expires_at > ?
                """,
                (tokenHash, nowISO),
            ).fetchone()
            return dict(userRow) if userRow is not None else None

    def deleteSessionByTokenHash(self, tokenHash: str) -> int:
        """Immediately revokes a single server-side session row (used on logout)."""
        with closing(self._connect()) as sqlConn, sqlConn:
            cur = sqlConn.execute(
                "DELETE FROM sessions WHERE token_hash = ?",
                (tokenHash,),
            )
            return cur.rowcount

    def purgeExpiredSessions(self) -> int:
        """Deletes expired session rows so listings.db stays compact over time."""
        nowISO = datetime.now(timezone.utc).isoformat()
        with closing(self._connect()) as sqlConn, sqlConn:
            cur = sqlConn.execute(
                "DELETE FROM sessions WHERE expires_at <= ?",
                (nowISO,),
            )
            return cur.rowcount

    def addInviteCodes(self, codeList: list[str], note: str | None = None) -> list[dict]:
        """Inserts normalized single-use invite passphrases into invite_codes."""
        nowISO = datetime.now(timezone.utc).isoformat()
        insertedRows: list[dict] = []
        with closing(self._connect()) as sqlConn, sqlConn:
            for rawCode in codeList:
                normCode = normalizeInviteCode(rawCode)
                if not normCode:
                    continue
                cur = sqlConn.execute(
                    """
                    INSERT OR IGNORE INTO invite_codes (code, created_at, is_used, note)
                    VALUES (?, ?, 0, ?)
                    """,
                    (normCode, nowISO, note),
                )
                if cur.rowcount > 0:
                    insertedRows.append({"id": cur.lastrowid, "code": normCode, "created_at": nowISO})
        return insertedRows

    def listInviteCodes(self) -> list[dict]:
        """Returns all invite codes with redeemer details (unused first, then used)."""
        with closing(self._connect()) as sqlConn, sqlConn:
            rows = sqlConn.execute(
                """
                SELECT
                    ic.id,
                    ic.code,
                    ic.created_at,
                    ic.is_used,
                    ic.used_by_discord_id,
                    ic.used_at,
                    ic.note,
                    u.username AS used_by_username,
                    u.global_name AS used_by_global_name
                FROM invite_codes ic
                LEFT JOIN users u ON ic.used_by_discord_id = u.discord_id
                ORDER BY ic.is_used ASC, ic.id DESC
                """
            ).fetchall()
            return [dict(r) for r in rows]

    def getUnusedInviteCode(self, rawCode: str | None) -> dict | None:
        """Checks if rawCode matches an active unused invite code without consuming it."""
        normCode = normalizeInviteCode(rawCode)
        if not normCode:
            return None
        with closing(self._connect()) as sqlConn, sqlConn:
            codeRow = sqlConn.execute(
                """
                SELECT id, code, created_at, note
                FROM invite_codes
                WHERE code = ? AND is_used = 0
                """,
                (normCode,),
            ).fetchone()
            return dict(codeRow) if codeRow is not None else None

    def redeemInviteCodeForUser(self, inviteCodeID: int, userID: str) -> bool:
        """
        Atomically consumes an unused invite code and marks userID as beta-approved.
        Returns True only if the code was unused and successfully redeemed.
        """
        nowISO = datetime.now(timezone.utc).isoformat()
        with closing(self._connect()) as sqlConn, sqlConn:
            # Atomic WHERE is_used = 0 prevents double redemption under concurrent logins
            cur = sqlConn.execute(
                """
                UPDATE invite_codes
                SET is_used = 1, used_by_discord_id = ?, used_at = ?
                WHERE id = ? AND is_used = 0
                """,
                (str(userID), nowISO, int(inviteCodeID)),
            )
            if cur.rowcount != 1:
                return False

            sqlConn.execute(
                "UPDATE users SET is_beta_approved = 1 WHERE discord_id = ?",
                (str(userID),),
            )
            return True

    def revokeInviteCode(self, codeOrID: str) -> bool:
        """Marks an active invite code as used/revoked so it can no longer be activated."""
        nowISO = datetime.now(timezone.utc).isoformat()
        cleanedArg = str(codeOrID).strip()
        with closing(self._connect()) as sqlConn, sqlConn:
            if cleanedArg.isdigit():
                cur = sqlConn.execute(
                    """
                    UPDATE invite_codes
                    SET is_used = 1, used_by_discord_id = 'REVOKED', used_at = ?
                    WHERE id = ? AND is_used = 0
                    """,
                    (nowISO, int(cleanedArg)),
                )
            else:
                normCode = normalizeInviteCode(cleanedArg)
                cur = sqlConn.execute(
                    """
                    UPDATE invite_codes
                    SET is_used = 1, used_by_discord_id = 'REVOKED', used_at = ?
                    WHERE code = ? AND is_used = 0
                    """,
                    (nowISO, normCode),
                )
            return cur.rowcount == 1

    def setUserBetaApproved(self, userID: str, approved: bool = True) -> bool:
        """Admin helper to directly approve or revoke a user's closed beta access."""
        with closing(self._connect()) as sqlConn, sqlConn:
            cur = sqlConn.execute(
                "UPDATE users SET is_beta_approved = ? WHERE discord_id = ?",
                (1 if approved else 0, str(userID)),
            )
            return cur.rowcount == 1

    def create_listing(
        self,
        discord_id: str,
        platform: str,
        trade_type: str,
        currency: str,
        items: list[dict],
        bundle_price: float | None = None,
        status: str = "ACTIVE",
        flagReason: str | None = None,
    ) -> int:
        allowedCreateStatuses = {"ACTIVE", "PENDING_APPROVAL"}
        resolvedStatus = status if status in allowedCreateStatuses else "ACTIVE"
        now = datetime.now(timezone.utc).isoformat()
        with closing(self._connect()) as conn, conn:
            cur = conn.execute(
                """
                INSERT INTO listings (
                    discord_id, platform, trade_type, currency, bundle_price,
                    status, flag_reason, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    discord_id,
                    platform,
                    trade_type,
                    currency,
                    bundle_price,
                    resolvedStatus,
                    flagReason,
                    now,
                    now,
                ),
            )
            listing_id = cur.lastrowid
            conn.executemany(
                """
                INSERT INTO listing_items (listing_id, item_name, original_qty, quantity, price_each, price_lot)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        listing_id,
                        row["Item"],
                        int(row.get("Quantity") or 1),
                        int(row.get("Quantity") or 1),
                        row.get("Price Each"),
                        row.get("Price Lot"),
                    )
                    for row in items
                ],
            )
            return listing_id

    def getUserPostingQuota(
        self,
        discordID: str,
        isExempt: bool = False,
        maxConcurrent: int = maxConcurrentUserListings,
        maxPer24h: int = maxUserListingsPer24h,
    ) -> dict:
        """
        Checks both concurrent (ACTIVE + PENDING_APPROVAL) and rolling 24-hour posting limits.
        Rolling 24h includes archived/cancelled/withdrawn rows so cancelling cannot bypass the cap.
        """
        cutoffISO = (datetime.now(timezone.utc) - timedelta(hours=24)).isoformat()
        with closing(self._connect()) as sqlConn:
            concurrentRow = sqlConn.execute(
                """
                SELECT COUNT(*) AS cnt
                FROM listings
                WHERE discord_id = ? AND status IN ('ACTIVE', 'PENDING_APPROVAL')
                """,
                (str(discordID),),
            ).fetchone()
            recentLiveRow = sqlConn.execute(
                """
                SELECT COUNT(*) AS cnt
                FROM listings
                WHERE discord_id = ? AND created_at >= ?
                """,
                (str(discordID), cutoffISO),
            ).fetchone()

        activeAndPending = int(concurrentRow["cnt"]) if concurrentRow is not None else 0
        recentLiveCount = int(recentLiveRow["cnt"]) if recentLiveRow is not None else 0
        recentArchivedCount = self._getArchiveDB().countListingsCreatedSince(str(discordID), cutoffISO)
        createdLast24h = recentLiveCount + recentArchivedCount

        blockReason: str | None = None
        if not isExempt:
            if activeAndPending >= maxConcurrent:
                blockReason = (
                    f"You already have {activeAndPending}/{maxConcurrent} active or pending listings. "
                    "Complete or cancel an existing listing before posting a new one."
                )
            elif createdLast24h >= maxPer24h:
                blockReason = (
                    f"You have reached the rolling 24-hour posting limit "
                    f"({createdLast24h}/{maxPer24h} listings created in the last 24 hours)."
                )

        return {
            "activeAndPending": activeAndPending,
            "maxConcurrent": maxConcurrent,
            "createdLast24h": createdLast24h,
            "maxPer24h": maxPer24h,
            "isExempt": isExempt,
            "canPost": blockReason is None,
            "blockReason": blockReason,
        }

    def _hydrateDetailedListings(
        self, sqlConn: sqlite3.Connection, listingRows: list[sqlite3.Row]
    ) -> list[dict]:
        """Attaches item details and sale flags to a list of joined listing header rows."""
        detailedListings: list[dict] = []
        for listingRow in listingRows:
            listingID = listingRow["id"]
            itemRows = sqlConn.execute(
                """
                SELECT
                    li.id AS item_id,
                    li.item_name,
                    COALESCE(li.original_qty, li.quantity) AS original_qty,
                    li.quantity,
                    li.price_each,
                    li.price_lot,
                    COALESCE(
                        (SELECT SUM(ls.sold_qty)
                         FROM listing_sales ls
                         WHERE ls.listing_item_id = li.id),
                        0
                    ) AS completed_qty
                FROM listing_items li
                WHERE li.listing_id = ?
                ORDER BY li.id ASC
                """,
                (listingID,),
            ).fetchall()

            saleCountRow = sqlConn.execute(
                "SELECT COUNT(*) AS sale_count FROM listing_sales WHERE listing_id = ?",
                (listingID,),
            ).fetchone()

            listingEntry = dict(listingRow)
            listingEntry["items"] = [dict(itemRow) for itemRow in itemRows]
            listingEntry["has_sales"] = bool(saleCountRow["sale_count"] > 0)
            detailedListings.append(listingEntry)
        return detailedListings

    def getPendingApprovalListings(self, limit: int = 100) -> list[dict]:
        """Returns listings awaiting moderator price review, oldest first (FIFO queue)."""
        with closing(self._connect()) as sqlConn:
            listingRows = sqlConn.execute(
                """
                SELECT
                    l.*,
                    u.username,
                    u.global_name,
                    u.avatar_url,
                    COALESCE(u.auth_provider, 'discord') AS auth_provider,
                    u.ign,
                    u.reddit_username
                FROM listings l
                JOIN users u ON l.discord_id = u.discord_id
                WHERE l.status = 'PENDING_APPROVAL'
                ORDER BY l.created_at ASC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
            return self._hydrateDetailedListings(sqlConn, listingRows)

    def countPendingApprovals(self) -> int:
        """Fast single-row count of listings currently awaiting moderator approval."""
        with closing(self._connect()) as sqlConn:
            row = sqlConn.execute(
                "SELECT COUNT(*) AS cnt FROM listings WHERE status = 'PENDING_APPROVAL'"
            ).fetchone()
            return int(row["cnt"]) if row is not None else 0

    def getRecentReviewedListings(self, limit: int = 50) -> list[dict]:
        """Returns recently approved or rejected listings with reviewer metadata for audit log."""
        with closing(self._connect()) as sqlConn:
            listingRows = sqlConn.execute(
                """
                SELECT
                    l.*,
                    u.username,
                    u.global_name,
                    u.avatar_url,
                    COALESCE(u.auth_provider, 'discord') AS auth_provider,
                    u.ign,
                    u.reddit_username,
                    rev.username AS reviewer_username,
                    rev.global_name AS reviewer_global_name
                FROM listings l
                JOIN users u ON l.discord_id = u.discord_id
                LEFT JOIN users rev ON l.reviewed_by = rev.discord_id
                WHERE l.reviewed_at IS NOT NULL
                ORDER BY l.reviewed_at DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
            return self._hydrateDetailedListings(sqlConn, listingRows)

    def getUserPendingAndRejectedListings(self, discordID: str, limit: int = 20) -> list[dict]:
        """Returns a user's own pending-approval or recently rejected listings."""
        with closing(self._connect()) as sqlConn:
            listingRows = sqlConn.execute(
                """
                SELECT
                    l.*,
                    u.username,
                    u.global_name,
                    u.avatar_url,
                    COALESCE(u.auth_provider, 'discord') AS auth_provider,
                    u.ign,
                    u.reddit_username,
                    rev.username AS reviewer_username,
                    rev.global_name AS reviewer_global_name
                FROM listings l
                JOIN users u ON l.discord_id = u.discord_id
                LEFT JOIN users rev ON l.reviewed_by = rev.discord_id
                WHERE l.discord_id = ? AND l.status IN ('PENDING_APPROVAL', 'REJECTED')
                ORDER BY l.created_at DESC
                LIMIT ?
                """,
                (str(discordID), limit),
            ).fetchall()
            return self._hydrateDetailedListings(sqlConn, listingRows)

    def withdrawPendingListing(self, listingID: int, discordID: str) -> bool:
        """
        Lets a listing creator cancel their own PENDING_APPROVAL listing before review.
        Marks status = 'WITHDRAWN' so it frees a concurrent slot while still counting in 24h quota.
        """
        nowISO = datetime.now(timezone.utc).isoformat()
        with closing(self._connect()) as sqlConn, sqlConn:
            cur = sqlConn.execute(
                """
                UPDATE listings
                SET status = 'WITHDRAWN', updated_at = ?
                WHERE id = ? AND discord_id = ? AND status = 'PENDING_APPROVAL'
                """,
                (nowISO, int(listingID), str(discordID)),
            )
            return cur.rowcount == 1

    def dismissRejectedListing(self, listingID: int, discordID: str) -> bool:
        """
        Lets a listing creator cancel/dismiss their own REJECTED listing so it clears from
        their Pending/Rejected status panel while preserving rolling 24h quota accounting.
        """
        nowISO = datetime.now(timezone.utc).isoformat()
        with closing(self._connect()) as sqlConn, sqlConn:
            cur = sqlConn.execute(
                """
                UPDATE listings
                SET status = 'WITHDRAWN', updated_at = ?
                WHERE id = ? AND discord_id = ? AND status = 'REJECTED'
                """,
                (nowISO, int(listingID), str(discordID)),
            )
            return cur.rowcount == 1

    def resubmitRejectedListing(
        self,
        listingID: int,
        discordID: str,
        platform: str,
        tradeType: str,
        currency: str,
        items: list[dict],
        bundlePrice: float | None = None,
        status: str = "ACTIVE",
        flagReason: str | None = None,
    ) -> bool:
        """
        Updates an owner's REJECTED listing in place with edited items/prices and transitions it
        either straight to ACTIVE (now within bounds) or back to PENDING_APPROVAL (still flagged).
        Clears prior review audit fields and avoids double-charging the 24h creation counter.
        """
        allowedTargetStatuses = {"ACTIVE", "PENDING_APPROVAL"}
        resolvedStatus = status if status in allowedTargetStatuses else "PENDING_APPROVAL"
        nowISO = datetime.now(timezone.utc).isoformat()
        with closing(self._connect()) as sqlConn, sqlConn:
            cur = sqlConn.execute(
                """
                UPDATE listings
                SET platform = ?,
                    trade_type = ?,
                    currency = ?,
                    bundle_price = ?,
                    status = ?,
                    flag_reason = ?,
                    reviewed_by = NULL,
                    reviewed_at = NULL,
                    review_note = NULL,
                    updated_at = ?
                WHERE id = ? AND discord_id = ? AND status = 'REJECTED'
                """,
                (
                    platform,
                    tradeType,
                    currency,
                    bundlePrice,
                    resolvedStatus,
                    flagReason if resolvedStatus == "PENDING_APPROVAL" else None,
                    nowISO,
                    int(listingID),
                    str(discordID),
                ),
            )
            if cur.rowcount != 1:
                return False

            sqlConn.execute("DELETE FROM listing_items WHERE listing_id = ?", (int(listingID),))
            sqlConn.executemany(
                """
                INSERT INTO listing_items (listing_id, item_name, original_qty, quantity, price_each, price_lot)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        int(listingID),
                        row["Item"],
                        int(row.get("Quantity") or 1),
                        int(row.get("Quantity") or 1),
                        row.get("Price Each"),
                        row.get("Price Lot"),
                    )
                    for row in items
                ],
            )
            return True

    def approvePendingListing(
        self, listingID: int, reviewerDiscordID: str, reviewNote: str | None = None
    ) -> bool:
        """Atomically approves a PENDING_APPROVAL listing, publishing it to the Active feed."""
        nowISO = datetime.now(timezone.utc).isoformat()
        cleanNote = (reviewNote or "").strip() or None
        with closing(self._connect()) as sqlConn, sqlConn:
            cur = sqlConn.execute(
                """
                UPDATE listings
                SET status = 'ACTIVE',
                    reviewed_by = ?,
                    reviewed_at = ?,
                    review_note = ?,
                    updated_at = ?
                WHERE id = ? AND status = 'PENDING_APPROVAL'
                """,
                (str(reviewerDiscordID), nowISO, cleanNote, nowISO, int(listingID)),
            )
            return cur.rowcount == 1

    def rejectPendingListing(
        self, listingID: int, reviewerDiscordID: str, reviewNote: str | None = None
    ) -> bool:
        """Atomically rejects a PENDING_APPROVAL listing so it never enters Active or Trading."""
        nowISO = datetime.now(timezone.utc).isoformat()
        cleanNote = (reviewNote or "").strip() or None
        with closing(self._connect()) as sqlConn, sqlConn:
            cur = sqlConn.execute(
                """
                UPDATE listings
                SET status = 'REJECTED',
                    reviewed_by = ?,
                    reviewed_at = ?,
                    review_note = ?,
                    updated_at = ?
                WHERE id = ? AND status = 'PENDING_APPROVAL'
                """,
                (str(reviewerDiscordID), nowISO, cleanNote, nowISO, int(listingID)),
            )
            return cur.rowcount == 1

    def listAllUsersForAdmin(self, limit: int = 250) -> list[dict]:
        """Returns authenticated users ordered by Approver status then most recent login."""
        with closing(self._connect()) as sqlConn:
            rows = sqlConn.execute(
                """
                SELECT
                    discord_id,
                    username,
                    global_name,
                    COALESCE(auth_provider, 'discord') AS auth_provider,
                    ign,
                    reddit_username,
                    COALESCE(is_beta_approved, 0) AS is_beta_approved,
                    COALESCE(is_approver, 0) AS is_approver,
                    created_at,
                    last_login
                FROM users
                ORDER BY COALESCE(is_approver, 0) DESC, last_login DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
            return [dict(r) for r in rows]

    def setUserApproverRole(self, targetDiscordID: str, isApprover: bool) -> bool:
        """Admin-only helper to grant or revoke Approver privileges for an authenticated user."""
        with closing(self._connect()) as sqlConn, sqlConn:
            cur = sqlConn.execute(
                "UPDATE users SET is_approver = ? WHERE discord_id = ?",
                (1 if isApprover else 0, str(targetDiscordID)),
            )
            return cur.rowcount == 1

    def get_active_listings(self, limit: int = 50) -> list[dict]:
        with closing(self._connect()) as conn, conn:
            listings = conn.execute(
                """
                SELECT l.*, u.username, u.global_name, u.avatar_url
                FROM listings l
                JOIN users u ON l.discord_id = u.discord_id
                WHERE l.status = 'ACTIVE'
                ORDER BY l.created_at DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()

            results = []
            for row in listings:
                item_rows = conn.execute(
                    """
                    SELECT item_name AS Item, quantity AS Quantity,
                           price_each AS "Price Each", price_lot AS "Price Lot"
                    FROM listing_items
                    WHERE listing_id = ?
                    """,
                    (row["id"],),
                ).fetchall()
                entry = dict(row)
                entry["items"] = [dict(i) for i in item_rows]
                results.append(entry)
            return results

    def getActiveListingsDetailed(self, limit: int = 50) -> list[dict]:
        """
        Returns active listings with full item metadata (item ID, original_qty,
        remaining quantity, completed_qty) and in-flight sale counts for lifecycle UI controls.
        """
        with closing(self._connect()) as sqlConn, sqlConn:
            listingRows = sqlConn.execute(
                """
                SELECT
                    l.*,
                    u.username,
                    u.global_name,
                    u.avatar_url,
                    COALESCE(u.auth_provider, 'discord') AS auth_provider,
                    u.ign,
                    u.reddit_username
                FROM listings l
                JOIN users u ON l.discord_id = u.discord_id
                WHERE l.status = 'ACTIVE'
                ORDER BY l.created_at DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()

            detailedListings = []
            for listingRow in listingRows:
                listingID = listingRow["id"]
                itemRows = sqlConn.execute(
                    """
                    SELECT
                        li.id AS item_id,
                        li.item_name,
                        COALESCE(li.original_qty, li.quantity) AS original_qty,
                        li.quantity,
                        li.price_each,
                        li.price_lot,
                        COALESCE(
                            (SELECT SUM(ls.sold_qty)
                             FROM listing_sales ls
                             WHERE ls.listing_item_id = li.id),
                            0
                        ) AS completed_qty
                    FROM listing_items li
                    WHERE li.listing_id = ?
                    ORDER BY li.id ASC
                    """,
                    (listingID,),
                ).fetchall()

                saleCountRow = sqlConn.execute(
                    "SELECT COUNT(*) AS sale_count FROM listing_sales WHERE listing_id = ?",
                    (listingID,),
                ).fetchone()

                listingEntry = dict(listingRow)
                listingEntry["items"] = [dict(itemRow) for itemRow in itemRows]
                listingEntry["has_sales"] = bool(saleCountRow["sale_count"] > 0)
                detailedListings.append(listingEntry)

            return detailedListings

    def _verifyListingOwner(
        self, sqlConn: sqlite3.Connection, listingID: int, discordID: str
    ) -> sqlite3.Row:
        """Fetches an active listing and verifies the caller is its creator."""
        listingRow = sqlConn.execute(
            """
            SELECT l.*, u.username, u.global_name
            FROM listings l
            JOIN users u ON l.discord_id = u.discord_id
            WHERE l.id = ? AND l.status = 'ACTIVE'
            """,
            (listingID,),
        ).fetchone()
        if listingRow is None:
            raise ValueError(f"Active listing #{listingID} not found.")
        if str(listingRow["discord_id"]) != str(discordID):
            raise PermissionError("Only the creator of this listing can modify it.")
        return listingRow

    def _archiveAndRemoveListing(
        self, listingID: int, finalStatus: str
    ) -> int:
        """
        Safe two-phase handoff:
        1. Reads full final snapshot from listings.db and commits to append-only ArchiveDB.
        2. Only after ArchiveDB commits, deletes the active listing from listings.db.
        """
        with closing(self._connect()) as sqlConn, sqlConn:
            headerRow = sqlConn.execute(
                """
                SELECT
                    l.*,
                    u.username,
                    u.global_name,
                    u.ign,
                    u.reddit_username
                FROM listings l
                JOIN users u ON l.discord_id = u.discord_id
                WHERE l.id = ?
                """,
                (listingID,),
            ).fetchone()
            if headerRow is None:
                raise ValueError(f"Listing #{listingID} not found for archiving.")

            itemRows = sqlConn.execute(
                """
                SELECT
                    li.id,
                    li.item_name,
                    COALESCE(li.original_qty, li.quantity) AS original_qty,
                    li.quantity AS remaining_qty,
                    li.price_each,
                    li.price_lot,
                    COALESCE(
                        (SELECT SUM(ls.sold_qty)
                         FROM listing_sales ls
                         WHERE ls.listing_item_id = li.id),
                        0
                    ) AS completed_qty
                FROM listing_items li
                WHERE li.listing_id = ?
                ORDER BY li.id ASC
                """,
                (listingID,),
            ).fetchall()

            saleRows = sqlConn.execute(
                """
                SELECT item_name, sold_qty, unit_price, pricing_mode, total_price, sold_at
                FROM listing_sales
                WHERE listing_id = ?
                ORDER BY sold_at ASC, id ASC
                """,
                (listingID,),
            ).fetchall()

        itemSnapshots = [
            {
                "item_name": itemRow["item_name"],
                "original_qty": int(itemRow["original_qty"]),
                "completed_qty": int(itemRow["completed_qty"]),
                "cancelled_qty": int(itemRow["remaining_qty"]),
                "price_each": itemRow["price_each"],
                "price_lot": itemRow["price_lot"],
            }
            for itemRow in itemRows
        ]
        saleRecords = [dict(saleRow) for saleRow in saleRows]

        # Commit to immutable archive DB first so no trade history is ever lost on failure.
        archivedListingID = self._getArchiveDB().archiveListing(
            listingRecord=dict(headerRow),
            itemSnapshots=itemSnapshots,
            saleRecords=saleRecords,
            finalStatus=finalStatus,
        )

        # Cascade-deletes listing_items and listing_sales from active listings.db.
        with closing(self._connect()) as sqlConn, sqlConn:
            sqlConn.execute("DELETE FROM listings WHERE id = ?", (listingID,))

        return archivedListingID

    def recordPartialSale(
        self,
        listingID: int,
        itemID: int,
        discordID: str,
        newQty: int,
        newPriceLot: float | None = None,
    ) -> dict:
        """
        Reduces an active item's remaining quantity downward only and logs the
        sold delta into listing_sales for immediate Trading analytics visibility.
        Clears price_lot by default when a lot is split unless newPriceLot is supplied.
        """
        soldAtISO = datetime.now(timezone.utc).isoformat()
        with closing(self._connect()) as sqlConn, sqlConn:
            self._verifyListingOwner(sqlConn, listingID, discordID)

            itemRow = sqlConn.execute(
                """
                SELECT id, item_name, quantity, price_each, price_lot
                FROM listing_items
                WHERE id = ? AND listing_id = ?
                """,
                (itemID, listingID),
            ).fetchone()
            if itemRow is None:
                raise ValueError(f"Item #{itemID} not found in listing #{listingID}.")

            currentQty = int(itemRow["quantity"])
            targetQty = int(newQty)
            if targetQty <= 0 or targetQty >= currentQty:
                raise ValueError(
                    f"Partial sale requires 0 < newQty < currentQty ({currentQty}). "
                    "Use markItemCompleted to sell the full remaining quantity."
                )

            soldQty = currentQty - targetQty
            unitPrice, _, resolvedMode = resolveUnitPrice(
                priceEach=itemRow["price_each"],
                priceLot=itemRow["price_lot"],
                itemQty=currentQty,
                pricingMode="AUTO",
            )
            totalPrice = (unitPrice * soldQty) if unitPrice is not None else None

            sqlConn.execute(
                """
                INSERT INTO listing_sales (
                    listing_id, listing_item_id, item_name, sold_qty,
                    unit_price, pricing_mode, total_price, sold_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    listingID,
                    itemID,
                    itemRow["item_name"],
                    soldQty,
                    unitPrice,
                    resolvedMode,
                    totalPrice,
                    soldAtISO,
                ),
            )

            sqlConn.execute(
                """
                UPDATE listing_items
                SET quantity = ?, price_lot = ?
                WHERE id = ? AND listing_id = ?
                """,
                (targetQty, newPriceLot, itemID, listingID),
            )

            sqlConn.execute(
                "UPDATE listings SET updated_at = ? WHERE id = ?",
                (soldAtISO, listingID),
            )

        return {
            "listingID": listingID,
            "itemID": itemID,
            "soldQty": soldQty,
            "remainingQty": targetQty,
            "unitPrice": unitPrice,
            "pricingMode": resolvedMode,
            "totalPrice": totalPrice,
        }

    def markItemCompleted(
        self,
        listingID: int,
        itemID: int,
        discordID: str,
        pricingMode: str = "AUTO",
        customTotal: float | None = None,
    ) -> dict:
        """
        Marks an item's full remaining quantity as completed/verified.
        Automatically archives the listing as COMPLETED if no active items remain.
        """
        soldAtISO = datetime.now(timezone.utc).isoformat()
        shouldAutoArchive = False

        with closing(self._connect()) as sqlConn, sqlConn:
            self._verifyListingOwner(sqlConn, listingID, discordID)

            itemRow = sqlConn.execute(
                """
                SELECT id, item_name, quantity, price_each, price_lot
                FROM listing_items
                WHERE id = ? AND listing_id = ?
                """,
                (itemID, listingID),
            ).fetchone()
            if itemRow is None:
                raise ValueError(f"Item #{itemID} not found in listing #{listingID}.")

            remainingQty = int(itemRow["quantity"])
            if remainingQty <= 0:
                raise ValueError(f"Item '{itemRow['item_name']}' is already completed.")

            unitPrice, totalPrice, resolvedMode = resolveUnitPrice(
                priceEach=itemRow["price_each"],
                priceLot=itemRow["price_lot"],
                itemQty=remainingQty,
                pricingMode=pricingMode,
                customTotal=customTotal,
            )

            sqlConn.execute(
                """
                INSERT INTO listing_sales (
                    listing_id, listing_item_id, item_name, sold_qty,
                    unit_price, pricing_mode, total_price, sold_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    listingID,
                    itemID,
                    itemRow["item_name"],
                    remainingQty,
                    unitPrice,
                    resolvedMode,
                    totalPrice,
                    soldAtISO,
                ),
            )

            sqlConn.execute(
                "UPDATE listing_items SET quantity = 0 WHERE id = ? AND listing_id = ?",
                (itemID, listingID),
            )

            sqlConn.execute(
                "UPDATE listings SET updated_at = ? WHERE id = ?",
                (soldAtISO, listingID),
            )

            activeCountRow = sqlConn.execute(
                """
                SELECT COUNT(*) AS remaining_items
                FROM listing_items
                WHERE listing_id = ? AND quantity > 0
                """,
                (listingID,),
            ).fetchone()
            shouldAutoArchive = activeCountRow["remaining_items"] == 0

        archivedListingID = None
        if shouldAutoArchive:
            archivedListingID = self._archiveAndRemoveListing(listingID, "COMPLETED")

        return {
            "listingID": listingID,
            "itemID": itemID,
            "soldQty": remainingQty,
            "unitPrice": unitPrice,
            "pricingMode": resolvedMode,
            "totalPrice": totalPrice,
            "archived": shouldAutoArchive,
            "finalStatus": "COMPLETED" if shouldAutoArchive else None,
            "archivedListingID": archivedListingID,
        }

    def completeEntireListing(
        self,
        listingID: int,
        discordID: str,
        itemPricingOverrides: dict[int, dict] | None = None,
    ) -> dict:
        """
        Marks all remaining active items in a listing as completed/verified and
        moves the finalized listing into the append-only ArchiveDB as COMPLETED.
        """
        soldAtISO = datetime.now(timezone.utc).isoformat()
        overridesMap = itemPricingOverrides or {}

        with closing(self._connect()) as sqlConn, sqlConn:
            self._verifyListingOwner(sqlConn, listingID, discordID)

            activeItems = sqlConn.execute(
                """
                SELECT id, item_name, quantity, price_each, price_lot
                FROM listing_items
                WHERE listing_id = ? AND quantity > 0
                ORDER BY id ASC
                """,
                (listingID,),
            ).fetchall()

            for itemRow in activeItems:
                itemID = itemRow["id"]
                remainingQty = int(itemRow["quantity"])
                overrideCfg = overridesMap.get(itemID, {})
                unitPrice, totalPrice, resolvedMode = resolveUnitPrice(
                    priceEach=itemRow["price_each"],
                    priceLot=itemRow["price_lot"],
                    itemQty=remainingQty,
                    pricingMode=overrideCfg.get("pricingMode", "AUTO"),
                    customTotal=overrideCfg.get("customTotal"),
                )
                sqlConn.execute(
                    """
                    INSERT INTO listing_sales (
                        listing_id, listing_item_id, item_name, sold_qty,
                        unit_price, pricing_mode, total_price, sold_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        listingID,
                        itemID,
                        itemRow["item_name"],
                        remainingQty,
                        unitPrice,
                        resolvedMode,
                        totalPrice,
                        soldAtISO,
                    ),
                )

            sqlConn.execute(
                "UPDATE listing_items SET quantity = 0 WHERE listing_id = ? AND quantity > 0",
                (listingID,),
            )

        archivedListingID = self._archiveAndRemoveListing(listingID, "COMPLETED")
        return {
            "listingID": listingID,
            "archived": True,
            "finalStatus": "COMPLETED",
            "archivedListingID": archivedListingID,
        }

    def cancelListing(self, listingID: int, discordID: str) -> dict:
        """
        Cancels an active listing and moves it to ArchiveDB:
        - PARTIALLY_COMPLETE if any partial/item sales were recorded prior to cancellation.
        - CANCELLED if zero sales occurred.
        Unsold quantities are removed from active Trading while completed sales remain preserved.
        """
        with closing(self._connect()) as sqlConn, sqlConn:
            self._verifyListingOwner(sqlConn, listingID, discordID)
            saleCountRow = sqlConn.execute(
                "SELECT COUNT(*) AS sale_count FROM listing_sales WHERE listing_id = ?",
                (listingID,),
            ).fetchone()
            finalStatus = (
                "PARTIALLY_COMPLETE" if saleCountRow["sale_count"] > 0 else "CANCELLED"
            )

        archivedListingID = self._archiveAndRemoveListing(listingID, finalStatus)
        return {
            "listingID": listingID,
            "archived": True,
            "finalStatus": finalStatus,
            "archivedListingID": archivedListingID,
        }

    def getActiveListingItemsForTrading(
        self, platformCode: str, limit: int = 100_000
    ) -> list[dict]:
        """Fetches currently active (unsold) listing items for Trading analytics."""
        with closing(self._connect()) as sqlConn, sqlConn:
            itemRows = sqlConn.execute(
                """
                SELECT
                    l.id AS listing_id,
                    li.id AS listing_item_id,
                    l.created_at AS created_utc,
                    l.platform,
                    l.trade_type,
                    l.currency,
                    li.item_name,
                    li.quantity AS active_qty,
                    COALESCE(li.original_qty, li.quantity) AS original_qty,
                    li.price_each,
                    li.price_lot,
                    u.username,
                    u.global_name
                FROM listing_items li
                JOIN listings l ON li.listing_id = l.id
                JOIN users u ON l.discord_id = u.discord_id
                WHERE l.status = 'ACTIVE' AND l.platform = ? AND li.quantity > 0
                ORDER BY l.created_at DESC
                LIMIT ?
                """,
                (platformCode.upper(), limit),
            ).fetchall()

        tradingItems = []
        for itemRow in itemRows:
            unitPrice, totalPrice, resolvedMode = resolveUnitPrice(
                priceEach=itemRow["price_each"],
                priceLot=itemRow["price_lot"],
                itemQty=int(itemRow["active_qty"]),
                pricingMode="AUTO",
            )
            entryDict = dict(itemRow)
            entryDict["unit_price"] = unitPrice
            entryDict["total_price"] = totalPrice
            entryDict["pricing_mode"] = resolvedMode
            tradingItems.append(entryDict)
        return tradingItems

    def getActiveListingSalesForTrading(
        self, platformCode: str, limit: int = 100_000
    ) -> list[dict]:
        """Fetches in-flight verified sales from still-active listings for Trading analytics."""
        with closing(self._connect()) as sqlConn, sqlConn:
            saleRows = sqlConn.execute(
                """
                SELECT
                    ls.id AS sale_id,
                    l.id AS listing_id,
                    ls.sold_at AS created_utc,
                    l.platform,
                    l.trade_type,
                    l.currency,
                    ls.item_name,
                    ls.sold_qty,
                    ls.unit_price,
                    ls.pricing_mode,
                    ls.total_price,
                    u.username,
                    u.global_name
                FROM listing_sales ls
                JOIN listings l ON ls.listing_id = l.id
                JOIN users u ON l.discord_id = u.discord_id
                WHERE l.status = 'ACTIVE' AND l.platform = ?
                ORDER BY ls.sold_at DESC
                LIMIT ?
                """,
                (platformCode.upper(), limit),
            ).fetchall()
            return [dict(saleRow) for saleRow in saleRows]

    # --- Admin & Moderator Audit Log ---
    def logAdminAction(
        self,
        actorDiscordID: str,
        actorName: str,
        actorRole: str,
        actionType: str,
        targetSummary: str,
        details: str = "",
    ) -> int:
        """Records an Admin or Moderator operational action in admin_audit_log."""
        nowISO = datetime.now(timezone.utc).isoformat()
        cleanActorID = str(actorDiscordID or "").strip() or "unknown"
        cleanActorName = str(actorName or cleanActorID).strip()[:80]
        cleanRole = "ADMIN" if str(actorRole or "").upper() == "ADMIN" else "MODERATOR"
        cleanAction = str(actionType or "ACTION").strip().upper()[:40]
        cleanTarget = str(targetSummary or "").strip()[:160]
        cleanDetails = str(details or "").strip()[:400]
        with closing(self._connect()) as sqlConn, sqlConn:
            cur = sqlConn.execute(
                """
                INSERT INTO admin_audit_log
                    (created_at, actor_discord_id, actor_name, actor_role, action_type, target_summary, details)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (nowISO, cleanActorID, cleanActorName, cleanRole, cleanAction, cleanTarget, cleanDetails),
            )
            return int(cur.lastrowid)

    def listAdminAuditLogs(
        self,
        limit: int = 100,
        actionTypes: tuple[str, ...] | None = None,
    ) -> list[dict]:
        """Returns recent Admin & Moderator audit log entries newest-first."""
        safeLimit = max(1, min(500, int(limit or 100)))
        clauses: list[str] = []
        params: list = []
        if actionTypes:
            placeholders = ",".join("?" for _ in actionTypes)
            clauses.append(f"action_type IN ({placeholders})")
            params.extend(actionTypes)
        whereSQL = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(safeLimit)
        with closing(self._connect()) as sqlConn:
            rows = sqlConn.execute(
                f"""
                SELECT *
                FROM admin_audit_log
                {whereSQL}
                ORDER BY created_at DESC, id DESC
                LIMIT ?
                """,
                params,
            ).fetchall()
            return [dict(r) for r in rows]