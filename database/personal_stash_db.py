"""
Isolated SQLite store for Personal Stash & Trade Tracker (Discord-synced accounts).

Uses a dedicated gitignored database (data/personal_stash.db) completely decoupled
from market_history.db, listings.db, and listings_archive.db so private player
inventories and personal trade ledgers never feed into public market analytics.
"""

from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
import sqlite3

rootDir = Path(__file__).resolve().parent.parent
personalStashDBPath = rootDir / "data" / "personal_stash.db"

validPlatforms = ("PC", "PS", "XB")
maxAccountSlots = 3
maxCharacterSlots = 5
maxAskingPrice = 40000
validAskingCurrencies = ("L", "c")
validTradeTypes = ("SOLD", "BOUGHT", "SWAPPED")
validCurrencies = ("L", "c", "OTHER")


def sanitizeAskingCurrency(rawVal: object) -> str:
    """Validates expected sale currency: 'L' (Leaders, default) or 'c' (Caps)."""
    textVal = str(rawVal or "").strip().lower()
    if textVal in ("c", "caps"):
        return "c"
    return "L"


def sanitizeAskingPrice(rawVal: object) -> int | None:
    """Validates optional per-item expected sale price: whole integer 0..40000, or None when blank."""
    if rawVal is None:
        return None
    if isinstance(rawVal, bool):
        return None
    if isinstance(rawVal, (int, float)):
        intVal = int(rawVal)
        return max(0, min(maxAskingPrice, intVal))
    textVal = str(rawVal).strip().replace(",", "")
    if not textVal:
        return None
    if not textVal.isdigit():
        return None
    return max(0, min(maxAskingPrice, int(textVal)))


def buildStashItemKey(itemName: str, starCount: int = 0) -> str:
    """Deterministic key separating non-legendary items from 1★-4★ legendary variants."""
    normName = " ".join(str(itemName or "").strip().lower().split())
    starsInt = max(0, min(4, int(starCount or 0)))
    return f"{normName}|s{starsInt}"


def _utcNowISO() -> str:
    return datetime.now(timezone.utc).isoformat()


class PersonalStashDB:
    def __init__(self, dbPath: Path = personalStashDBPath):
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
                CREATE TABLE IF NOT EXISTS stash_characters (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    owner_discord_id TEXT NOT NULL,
                    platform TEXT NOT NULL,
                    account_slot INTEGER NOT NULL,
                    char_slot INTEGER NOT NULL,
                    char_name TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    UNIQUE(owner_discord_id, platform, account_slot, char_slot)
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS stash_items (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    owner_discord_id TEXT NOT NULL,
                    platform TEXT NOT NULL,
                    account_slot INTEGER NOT NULL,
                    char_slot INTEGER NOT NULL,
                    item_key TEXT NOT NULL,
                    item_name TEXT NOT NULL,
                    item_type TEXT NOT NULL DEFAULT 'Other',
                    star_count INTEGER NOT NULL DEFAULT 0,
                    qty INTEGER NOT NULL DEFAULT 1,
                    asking_price INTEGER,
                    asking_currency TEXT NOT NULL DEFAULT 'L',
                    notes TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    UNIQUE(owner_discord_id, platform, account_slot, char_slot, item_key)
                )
                """
            )
            # Non-destructive migration for existing personal_stash.db databases
            stashCols = {
                row["name"] for row in conn.execute("PRAGMA table_info(stash_items)").fetchall()
            }
            if "asking_price" not in stashCols:
                conn.execute("ALTER TABLE stash_items ADD COLUMN asking_price INTEGER")
            if "asking_currency" not in stashCols:
                conn.execute(
                    "ALTER TABLE stash_items ADD COLUMN asking_currency TEXT NOT NULL DEFAULT 'L'"
                )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS trade_ledger (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    owner_discord_id TEXT NOT NULL,
                    platform TEXT NOT NULL,
                    account_slot INTEGER NOT NULL DEFAULT 1,
                    char_slot INTEGER,
                    trade_type TEXT NOT NULL,
                    item_name TEXT NOT NULL,
                    qty INTEGER NOT NULL DEFAULT 1,
                    price_total REAL,
                    currency TEXT NOT NULL DEFAULT 'L',
                    counterparty TEXT,
                    source TEXT NOT NULL DEFAULT 'MANUAL',
                    external_post_id TEXT,
                    notes TEXT,
                    traded_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS stash_settings (
                    owner_discord_id TEXT PRIMARY KEY,
                    reddit_auto_track INTEGER NOT NULL DEFAULT 0,
                    reddit_username TEXT,
                    default_platform TEXT NOT NULL DEFAULT 'PC',
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS stash_account_aliases (
                    owner_discord_id TEXT NOT NULL,
                    platform TEXT NOT NULL,
                    account_slot INTEGER NOT NULL,
                    account_name TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (owner_discord_id, platform, account_slot)
                )
                """
            )
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_pstash_items_scope
                ON stash_items (owner_discord_id, platform, account_slot, char_slot)
                """
            )
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_pstash_ledger_scope
                ON trade_ledger (owner_discord_id, platform, account_slot, traded_at DESC)
                """
            )
            conn.execute(
                """
                CREATE UNIQUE INDEX IF NOT EXISTS idx_pstash_ledger_ext_post
                ON trade_ledger (owner_discord_id, external_post_id)
                WHERE external_post_id IS NOT NULL
                """
            )

    # --- Settings ---
    def getSettings(self, ownerID: str) -> dict:
        with closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT * FROM stash_settings WHERE owner_discord_id = ?",
                (ownerID,),
            ).fetchone()
            if not row:
                return {
                    "reddit_auto_track": False,
                    "reddit_username": "",
                    "default_platform": "PC",
                }
            return {
                "reddit_auto_track": bool(row["reddit_auto_track"]),
                "reddit_username": str(row["reddit_username"] or ""),
                "default_platform": str(row["default_platform"] or "PC"),
            }

    def saveSettings(
        self,
        ownerID: str,
        redditAutoTrack: bool,
        redditUsername: str,
        defaultPlatform: str = "PC",
    ) -> dict:
        cleanReddit = str(redditUsername or "").strip().removeprefix("u/").removeprefix("/u/").strip()
        safePlatform = defaultPlatform if defaultPlatform in validPlatforms else "PC"
        nowISO = _utcNowISO()
        with closing(self._connect()) as conn, conn:
            conn.execute(
                """
                INSERT INTO stash_settings
                    (owner_discord_id, reddit_auto_track, reddit_username, default_platform, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(owner_discord_id) DO UPDATE SET
                    reddit_auto_track = excluded.reddit_auto_track,
                    reddit_username = excluded.reddit_username,
                    default_platform = excluded.default_platform,
                    updated_at = excluded.updated_at
                """,
                (ownerID, 1 if redditAutoTrack else 0, cleanReddit, safePlatform, nowISO),
            )
        return {
            "reddit_auto_track": bool(redditAutoTrack),
            "reddit_username": cleanReddit,
            "default_platform": safePlatform,
        }

    # --- Characters (up to 5 per Platform + Account) ---
    def _ensureMainCharacter(
        self, conn: sqlite3.Connection, ownerID: str, platform: str, accountSlot: int
    ) -> None:
        conn.execute(
            """
            INSERT OR IGNORE INTO stash_characters
                (owner_discord_id, platform, account_slot, char_slot, char_name, created_at)
            VALUES (?, ?, ?, 1, 'Main', ?)
            """,
            (ownerID, platform, accountSlot, _utcNowISO()),
        )

    def getCharacters(self, ownerID: str, platform: str, accountSlot: int) -> list[dict]:
        safePlatform = platform if platform in validPlatforms else "PC"
        safeAccount = max(1, min(maxAccountSlots, int(accountSlot)))
        with closing(self._connect()) as conn, conn:
            self._ensureMainCharacter(conn, ownerID, safePlatform, safeAccount)
            rows = conn.execute(
                """
                SELECT char_slot, char_name
                FROM stash_characters
                WHERE owner_discord_id = ? AND platform = ? AND account_slot = ?
                ORDER BY char_slot ASC
                """,
                (ownerID, safePlatform, safeAccount),
            ).fetchall()
            return [dict(r) for r in rows]

    def addCharacter(
        self, ownerID: str, platform: str, accountSlot: int, charName: str | None = None
    ) -> dict | None:
        safePlatform = platform if platform in validPlatforms else "PC"
        safeAccount = max(1, min(maxAccountSlots, int(accountSlot)))
        with closing(self._connect()) as conn, conn:
            self._ensureMainCharacter(conn, ownerID, safePlatform, safeAccount)
            existingSlots = {
                int(r["char_slot"])
                for r in conn.execute(
                    """
                    SELECT char_slot FROM stash_characters
                    WHERE owner_discord_id = ? AND platform = ? AND account_slot = ?
                    """,
                    (ownerID, safePlatform, safeAccount),
                ).fetchall()
            }
            nextSlot = next((s for s in range(1, maxCharacterSlots + 1) if s not in existingSlots), None)
            if nextSlot is None:
                return None
            cleanName = (str(charName or "").strip() or f"Character {nextSlot}")[:32]
            conn.execute(
                """
                INSERT INTO stash_characters
                    (owner_discord_id, platform, account_slot, char_slot, char_name, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (ownerID, safePlatform, safeAccount, nextSlot, cleanName, _utcNowISO()),
            )
            return {"char_slot": nextSlot, "char_name": cleanName}

    def renameCharacter(
        self, ownerID: str, platform: str, accountSlot: int, charSlot: int, newName: str
    ) -> bool:
        cleanName = str(newName or "").strip()[:32]
        if not cleanName:
            return False
        safePlatform = platform if platform in validPlatforms else "PC"
        safeAccount = max(1, min(maxAccountSlots, int(accountSlot)))
        safeChar = max(1, min(maxCharacterSlots, int(charSlot)))
        with closing(self._connect()) as conn, conn:
            self._ensureMainCharacter(conn, ownerID, safePlatform, safeAccount)
            cur = conn.execute(
                """
                UPDATE stash_characters
                SET char_name = ?
                WHERE owner_discord_id = ? AND platform = ? AND account_slot = ? AND char_slot = ?
                """,
                (cleanName, ownerID, safePlatform, safeAccount, safeChar),
            )
            return cur.rowcount > 0

    # --- Stash Items ---
    def listStashItems(
        self,
        ownerID: str,
        platform: str,
        accountSlot: int | None = None,
        charSlot: int | None = None,
    ) -> list[dict]:
        safePlatform = platform if platform in validPlatforms else "PC"
        clauses = ["owner_discord_id = ?", "platform = ?"]
        params: list = [ownerID, safePlatform]
        if accountSlot is not None:
            clauses.append("account_slot = ?")
            params.append(max(1, min(maxAccountSlots, int(accountSlot))))
        if charSlot is not None:
            clauses.append("char_slot = ?")
            params.append(max(1, min(maxCharacterSlots, int(charSlot))))
        whereSQL = " AND ".join(clauses)
        with closing(self._connect()) as conn:
            rows = conn.execute(
                f"""
                SELECT *
                FROM stash_items
                WHERE {whereSQL}
                ORDER BY item_name COLLATE NOCASE ASC, star_count DESC
                """,
                params,
            ).fetchall()
            return [dict(r) for r in rows]

    def addOrMergeStashItem(
        self,
        ownerID: str,
        platform: str,
        accountSlot: int,
        charSlot: int,
        itemName: str,
        qty: int = 1,
        itemType: str = "Other",
        starCount: int = 0,
        notes: str = "",
        askingPrice: int | None = None,
        askingCurrency: str = "L",
    ) -> int:
        cleanName = str(itemName or "").strip()
        if not cleanName:
            raise ValueError("Item name cannot be empty.")
        safePlatform = platform if platform in validPlatforms else "PC"
        safeAccount = max(1, min(maxAccountSlots, int(accountSlot)))
        safeChar = max(1, min(maxCharacterSlots, int(charSlot)))
        safeQty = max(1, int(qty or 1))
        safeStars = max(0, min(4, int(starCount or 0)))
        safeType = str(itemType or "Other").strip() or "Other"
        cleanNotes = str(notes or "").strip()[:240]
        safeAsking = sanitizeAskingPrice(askingPrice)
        safeAskCurr = sanitizeAskingCurrency(askingCurrency)
        itemKey = buildStashItemKey(cleanName, safeStars)
        nowISO = _utcNowISO()

        with closing(self._connect()) as conn, conn:
            self._ensureMainCharacter(conn, ownerID, safePlatform, safeAccount)
            existing = conn.execute(
                """
                SELECT id, qty, notes, asking_price, asking_currency FROM stash_items
                WHERE owner_discord_id = ? AND platform = ? AND account_slot = ?
                  AND char_slot = ? AND item_key = ?
                """,
                (ownerID, safePlatform, safeAccount, safeChar, itemKey),
            ).fetchone()
            if existing:
                mergedNotes = existing["notes"] or ""
                if cleanNotes and cleanNotes not in mergedNotes:
                    mergedNotes = f"{mergedNotes} | {cleanNotes}".strip(" |")[:240]
                mergedAsking = safeAsking if safeAsking is not None else existing["asking_price"]
                mergedAskCurr = (
                    safeAskCurr
                    if safeAsking is not None
                    else sanitizeAskingCurrency(existing["asking_currency"])
                )
                conn.execute(
                    """
                    UPDATE stash_items
                    SET qty = qty + ?, item_type = ?, notes = ?, asking_price = ?, asking_currency = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (safeQty, safeType, mergedNotes, mergedAsking, mergedAskCurr, nowISO, existing["id"]),
                )
                return int(existing["id"])

            cur = conn.execute(
                """
                INSERT INTO stash_items
                    (owner_discord_id, platform, account_slot, char_slot, item_key,
                     item_name, item_type, star_count, qty, asking_price, asking_currency, notes, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    ownerID,
                    safePlatform,
                    safeAccount,
                    safeChar,
                    itemKey,
                    cleanName,
                    safeType,
                    safeStars,
                    safeQty,
                    safeAsking,
                    safeAskCurr,
                    cleanNotes,
                    nowISO,
                    nowISO,
                ),
            )
            return int(cur.lastrowid)

    def updateItemAskingPrice(self, ownerID: str, itemID: int, askingPrice: int | None) -> bool:
        """Updates only the user's expected unit sale price (0..40000 or None) for a stash row."""
        safeAsking = sanitizeAskingPrice(askingPrice)
        nowISO = _utcNowISO()
        with closing(self._connect()) as conn, conn:
            cur = conn.execute(
                """
                UPDATE stash_items
                SET asking_price = ?, updated_at = ?
                WHERE id = ? AND owner_discord_id = ?
                """,
                (safeAsking, nowISO, itemID, ownerID),
            )
            return cur.rowcount > 0

    def updateItemAskingCurrency(self, ownerID: str, itemID: int, askingCurrency: str) -> bool:
        """Updates only the user's expected sale currency ('L' or 'c') for a stash row."""
        safeCurr = sanitizeAskingCurrency(askingCurrency)
        nowISO = _utcNowISO()
        with closing(self._connect()) as conn, conn:
            cur = conn.execute(
                """
                UPDATE stash_items
                SET asking_currency = ?, updated_at = ?
                WHERE id = ? AND owner_discord_id = ?
                """,
                (safeCurr, nowISO, itemID, ownerID),
            )
            return cur.rowcount > 0

    def adjustItemQty(self, ownerID: str, itemID: int, delta: int) -> int:
        nowISO = _utcNowISO()
        with closing(self._connect()) as conn, conn:
            row = conn.execute(
                "SELECT id, qty FROM stash_items WHERE id = ? AND owner_discord_id = ?",
                (itemID, ownerID),
            ).fetchone()
            if not row:
                return 0
            newQty = int(row["qty"]) + int(delta)
            if newQty <= 0:
                conn.execute("DELETE FROM stash_items WHERE id = ?", (itemID,))
                return 0
            conn.execute(
                "UPDATE stash_items SET qty = ?, updated_at = ? WHERE id = ?",
                (newQty, nowISO, itemID),
            )
            return newQty

    def updateStashItem(
        self,
        ownerID: str,
        itemID: int,
        qty: int,
        starCount: int,
        itemType: str,
        notes: str,
        askingPrice: int | None = None,
        updateAskingPrice: bool = False,
        askingCurrency: str | None = None,
    ) -> bool:
        safeQty = int(qty)
        if safeQty <= 0:
            return self.deleteStashItem(ownerID, itemID)
        safeStars = max(0, min(4, int(starCount or 0)))
        safeType = str(itemType or "Other").strip() or "Other"
        cleanNotes = str(notes or "").strip()[:240]
        nowISO = _utcNowISO()

        with closing(self._connect()) as conn, conn:
            row = conn.execute(
                "SELECT * FROM stash_items WHERE id = ? AND owner_discord_id = ?",
                (itemID, ownerID),
            ).fetchone()
            if not row:
                return False
            resolvedAsking = (
                sanitizeAskingPrice(askingPrice) if updateAskingPrice else row["asking_price"]
            )
            resolvedCurr = (
                sanitizeAskingCurrency(askingCurrency)
                if askingCurrency is not None
                else sanitizeAskingCurrency(row["asking_currency"])
            )
            newKey = buildStashItemKey(row["item_name"], safeStars)
            # If star_count changed to match an existing stack, merge cleanly
            collision = conn.execute(
                """
                SELECT id, asking_price, asking_currency FROM stash_items
                WHERE owner_discord_id = ? AND platform = ? AND account_slot = ?
                  AND char_slot = ? AND item_key = ? AND id != ?
                """,
                (
                    ownerID,
                    row["platform"],
                    row["account_slot"],
                    row["char_slot"],
                    newKey,
                    itemID,
                ),
            ).fetchone()
            if collision:
                mergedAsking = (
                    resolvedAsking if resolvedAsking is not None else collision["asking_price"]
                )
                mergedCurr = (
                    resolvedCurr
                    if resolvedAsking is not None
                    else sanitizeAskingCurrency(collision["asking_currency"])
                )
                conn.execute(
                    "UPDATE stash_items SET qty = qty + ?, asking_price = ?, asking_currency = ?, notes = ?, updated_at = ? WHERE id = ?",
                    (safeQty, mergedAsking, mergedCurr, cleanNotes, nowISO, collision["id"]),
                )
                conn.execute("DELETE FROM stash_items WHERE id = ?", (itemID,))
            else:
                conn.execute(
                    """
                    UPDATE stash_items
                    SET item_key = ?, star_count = ?, item_type = ?, qty = ?, asking_price = ?, asking_currency = ?, notes = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (newKey, safeStars, safeType, safeQty, resolvedAsking, resolvedCurr, cleanNotes, nowISO, itemID),
                )
            return True

    def moveStashItem(
        self,
        ownerID: str,
        itemID: int,
        targetAccountSlot: int,
        targetCharSlot: int,
        moveQty: int | None = None,
    ) -> bool:
        """Moves all or part of a stash stack to another character/account on the same platform."""
        safeTargetAcc = max(1, min(maxAccountSlots, int(targetAccountSlot)))
        safeTargetChar = max(1, min(maxCharacterSlots, int(targetCharSlot)))
        nowISO = _utcNowISO()

        with closing(self._connect()) as conn, conn:
            row = conn.execute(
                "SELECT * FROM stash_items WHERE id = ? AND owner_discord_id = ?",
                (itemID, ownerID),
            ).fetchone()
            if not row:
                return False
            if int(row["account_slot"]) == safeTargetAcc and int(row["char_slot"]) == safeTargetChar:
                return True

            curQty = int(row["qty"])
            qtyToMove = curQty if moveQty is None else max(1, min(curQty, int(moveQty)))
            self._ensureMainCharacter(conn, ownerID, row["platform"], safeTargetAcc)

            # Ensure target character slot row exists if moving into slot 2..5
            conn.execute(
                """
                INSERT OR IGNORE INTO stash_characters
                    (owner_discord_id, platform, account_slot, char_slot, char_name, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    ownerID,
                    row["platform"],
                    safeTargetAcc,
                    safeTargetChar,
                    "Main" if safeTargetChar == 1 else f"Character {safeTargetChar}",
                    nowISO,
                ),
            )

            existingDest = conn.execute(
                """
                SELECT id, notes FROM stash_items
                WHERE owner_discord_id = ? AND platform = ? AND account_slot = ?
                  AND char_slot = ? AND item_key = ?
                """,
                (ownerID, row["platform"], safeTargetAcc, safeTargetChar, row["item_key"]),
            ).fetchone()

            if existingDest:
                conn.execute(
                    """
                    UPDATE stash_items
                    SET qty = qty + ?,
                        asking_currency = CASE WHEN asking_price IS NULL AND ? IS NOT NULL THEN ? ELSE asking_currency END,
                        asking_price = COALESCE(asking_price, ?),
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        qtyToMove,
                        row["asking_price"],
                        sanitizeAskingCurrency(row["asking_currency"]),
                        row["asking_price"],
                        nowISO,
                        existingDest["id"],
                    ),
                )
            else:
                conn.execute(
                    """
                    INSERT INTO stash_items
                        (owner_discord_id, platform, account_slot, char_slot, item_key,
                         item_name, item_type, star_count, qty, asking_price, asking_currency, notes, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        ownerID,
                        row["platform"],
                        safeTargetAcc,
                        safeTargetChar,
                        row["item_key"],
                        row["item_name"],
                        row["item_type"],
                        row["star_count"],
                        qtyToMove,
                        row["asking_price"],
                        sanitizeAskingCurrency(row["asking_currency"]),
                        row["notes"] or "",
                        nowISO,
                        nowISO,
                    ),
                )

            remainingQty = curQty - qtyToMove
            if remainingQty <= 0:
                conn.execute("DELETE FROM stash_items WHERE id = ?", (itemID,))
            else:
                conn.execute(
                    "UPDATE stash_items SET qty = ?, updated_at = ? WHERE id = ?",
                    (remainingQty, nowISO, itemID),
                )
            return True

    def deleteStashItem(self, ownerID: str, itemID: int) -> bool:
        with closing(self._connect()) as conn, conn:
            cur = conn.execute(
                "DELETE FROM stash_items WHERE id = ? AND owner_discord_id = ?",
                (itemID, ownerID),
            )
            return cur.rowcount > 0

    def clearCharacterItems(
        self,
        ownerID: str,
        platform: str,
        accountSlot: int,
        charSlot: int,
        removeCharTab: bool = False,
    ) -> dict:
        """
        Permanently deletes all stash items scoped strictly to one character slot
        (never touches other characters, accounts, or trade_ledger).
        Optionally removes the character tab itself when charSlot > 1.
        """
        safePlatform = platform if platform in validPlatforms else "PC"
        safeAccount = max(1, min(maxAccountSlots, int(accountSlot)))
        safeChar = max(1, min(maxCharacterSlots, int(charSlot)))
        removedTab = False
        with closing(self._connect()) as conn, conn:
            cur = conn.execute(
                """
                DELETE FROM stash_items
                WHERE owner_discord_id = ? AND platform = ? AND account_slot = ? AND char_slot = ?
                """,
                (ownerID, safePlatform, safeAccount, safeChar),
            )
            deletedCount = int(cur.rowcount or 0)
            if removeCharTab and safeChar > 1:
                tabCur = conn.execute(
                    """
                    DELETE FROM stash_characters
                    WHERE owner_discord_id = ? AND platform = ? AND account_slot = ? AND char_slot = ?
                    """,
                    (ownerID, safePlatform, safeAccount, safeChar),
                )
                removedTab = bool(tabCur.rowcount and tabCur.rowcount > 0)
        return {"deletedItems": deletedCount, "removedTab": removedTab}

    def resolveAutoImportSlot(
        self,
        ownerID: str,
        platform: str = "PC",
        detectedAccount: str | None = None,
        detectedCharacter: str | None = None,
    ) -> tuple[int, int, str]:
        """
        Automatically resolves (accountSlot, charSlot, resolvedCharName) from an
        Invent-O-Matic-Stash export's optional `account` and `char` tags:
        - Matches existing account aliases (case-insensitive) or claims the first
          unassigned account slot (1..3); defaults to Account 1 if omitted.
        - Matches existing character names (case-insensitive) within that account,
          renames untouched empty 'Main' in Slot 1, or claims the first free slot (1..5);
          defaults to Character 1 if omitted or if all 5 slots are already named.
        """
        safePlatform = platform if platform in validPlatforms else "PC"
        cleanAcc = str(detectedAccount or "").strip()[:64]
        cleanChar = str(detectedCharacter or "").strip()[:48]
        nowISO = _utcNowISO()

        with closing(self._connect()) as conn, conn:
            # 1. Resolve account_slot (1..3)
            accountSlot = 1
            if cleanAcc:
                aliasRows = conn.execute(
                    """
                    SELECT account_slot, account_name FROM stash_account_aliases
                    WHERE owner_discord_id = ? AND platform = ?
                    ORDER BY account_slot ASC
                    """,
                    (ownerID, safePlatform),
                ).fetchall()
                matchedAccSlot: int | None = None
                usedAccSlots: set[int] = set()
                for row in aliasRows:
                    slotNum = int(row["account_slot"])
                    usedAccSlots.add(slotNum)
                    if str(row["account_name"] or "").strip().lower() == cleanAcc.lower():
                        matchedAccSlot = slotNum
                        break

                if matchedAccSlot is not None:
                    accountSlot = matchedAccSlot
                else:
                    freeSlot = next(
                        (s for s in range(1, maxAccountSlots + 1) if s not in usedAccSlots),
                        1,
                    )
                    accountSlot = freeSlot
                    if freeSlot not in usedAccSlots:
                        conn.execute(
                            """
                            INSERT OR REPLACE INTO stash_account_aliases
                                (owner_discord_id, platform, account_slot, account_name, updated_at)
                            VALUES (?, ?, ?, ?, ?)
                            """,
                            (ownerID, safePlatform, accountSlot, cleanAcc, nowISO),
                        )

            # 2. Resolve char_slot (1..5) within accountSlot
            self._ensureMainCharacter(conn, ownerID, safePlatform, accountSlot)
            charRows = conn.execute(
                """
                SELECT char_slot, char_name FROM stash_characters
                WHERE owner_discord_id = ? AND platform = ? AND account_slot = ?
                ORDER BY char_slot ASC
                """,
                (ownerID, safePlatform, accountSlot),
            ).fetchall()
            charsBySlot = {int(r["char_slot"]): str(r["char_name"] or "") for r in charRows}

            if not cleanChar:
                return accountSlot, 1, charsBySlot.get(1, "Main")

            # 2a. Exact case-insensitive character name match
            for slotNum, existingName in charsBySlot.items():
                if existingName.strip().lower() == cleanChar.lower():
                    return accountSlot, slotNum, existingName

            # 2b. If Slot 1 is still default 'Main' with 0 items, adopt detectedCharacter cleanly
            if charsBySlot.get(1, "").strip().lower() == "main":
                slot1CntRow = conn.execute(
                    """
                    SELECT COUNT(*) AS cnt FROM stash_items
                    WHERE owner_discord_id = ? AND platform = ? AND account_slot = ? AND char_slot = 1
                    """,
                    (ownerID, safePlatform, accountSlot),
                ).fetchone()
                if slot1CntRow and int(slot1CntRow["cnt"] or 0) == 0:
                    conn.execute(
                        """
                        UPDATE stash_characters
                        SET char_name = ?
                        WHERE owner_discord_id = ? AND platform = ? AND account_slot = ? AND char_slot = 1
                        """,
                        (cleanChar, ownerID, safePlatform, accountSlot),
                    )
                    return accountSlot, 1, cleanChar

            # 2c. Claim first unused character slot (1..5)
            for candSlot in range(1, maxCharacterSlots + 1):
                if candSlot not in charsBySlot:
                    conn.execute(
                        """
                        INSERT INTO stash_characters
                            (owner_discord_id, platform, account_slot, char_slot, char_name, created_at)
                        VALUES (?, ?, ?, ?, ?, ?)
                        """,
                        (ownerID, safePlatform, accountSlot, candSlot, cleanChar, nowISO),
                    )
                    return accountSlot, candSlot, cleanChar

            # 2d. All 5 character slots already named -> fall back cleanly to Slot 1
            return accountSlot, 1, charsBySlot.get(1, "Main")

    def importCharacterItems(
        self,
        ownerID: str,
        platform: str,
        accountSlot: int,
        charSlot: int,
        itemsList: list[dict],
        replaceExisting: bool = False,
    ) -> dict:
        """
        Bulk-imports items into one character slot in a single atomic SQLite transaction.
        - replaceExisting=False (Merge): adds new items or updates/increments existing stacks.
        - replaceExisting=True  (Sync):  replaces that character's items so 0-qty / missing items drop cleanly.
        """
        safePlatform = platform if platform in validPlatforms else "PC"
        safeAccount = max(1, min(maxAccountSlots, int(accountSlot)))
        safeChar = max(1, min(maxCharacterSlots, int(charSlot)))
        nowISO = _utcNowISO()

        # Consolidate duplicate (item_key) entries within the incoming batch first
        dedupedBatch: dict[str, dict] = {}
        for rawItem in itemsList or []:
            cleanName = str(rawItem.get("item_name") or "").strip()
            qtyVal = int(rawItem.get("qty") or 0)
            if not cleanName or qtyVal <= 0:
                continue
            stars = max(0, min(4, int(rawItem.get("star_count") or 0)))
            itemType = str(rawItem.get("item_type") or "Other").strip() or "Other"
            notes = str(rawItem.get("notes") or "").strip()[:240]
            itemKey = buildStashItemKey(cleanName, stars)
            if itemKey in dedupedBatch:
                dedupedBatch[itemKey]["qty"] += qtyVal
            else:
                dedupedBatch[itemKey] = {
                    "item_key": itemKey,
                    "item_name": cleanName,
                    "item_type": itemType,
                    "star_count": stars,
                    "qty": qtyVal,
                    "notes": notes,
                }

        addedCount = 0
        updatedCount = 0
        removedCount = 0

        with closing(self._connect()) as conn, conn:
            self._ensureMainCharacter(conn, ownerID, safePlatform, safeAccount)
            conn.execute(
                """
                INSERT OR IGNORE INTO stash_characters
                    (owner_discord_id, platform, account_slot, char_slot, char_name, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    ownerID,
                    safePlatform,
                    safeAccount,
                    safeChar,
                    "Main" if safeChar == 1 else f"Character {safeChar}",
                    nowISO,
                ),
            )

            existingRows = conn.execute(
                """
                SELECT id, item_key, notes FROM stash_items
                WHERE owner_discord_id = ? AND platform = ? AND account_slot = ? AND char_slot = ?
                """,
                (ownerID, safePlatform, safeAccount, safeChar),
            ).fetchall()
            existingByKey = {r["item_key"]: dict(r) for r in existingRows}

            if replaceExisting:
                staleKeys = set(existingByKey.keys()) - set(dedupedBatch.keys())
                for sKey in staleKeys:
                    conn.execute("DELETE FROM stash_items WHERE id = ?", (existingByKey[sKey]["id"],))
                    removedCount += 1

            for itemKey, rec in dedupedBatch.items():
                if itemKey in existingByKey:
                    prevRow = existingByKey[itemKey]
                    mergedNotes = prevRow["notes"] or rec["notes"]
                    if replaceExisting:
                        # Sync mode sets exact quantity from the latest in-game export
                        conn.execute(
                            """
                            UPDATE stash_items
                            SET qty = ?, item_type = ?, notes = ?, updated_at = ?
                            WHERE id = ?
                            """,
                            (rec["qty"], rec["item_type"], mergedNotes, nowISO, prevRow["id"]),
                        )
                    else:
                        # Merge mode increments existing quantity cleanly
                        conn.execute(
                            """
                            UPDATE stash_items
                            SET qty = qty + ?, item_type = ?, notes = ?, updated_at = ?
                            WHERE id = ?
                            """,
                            (rec["qty"], rec["item_type"], mergedNotes, nowISO, prevRow["id"]),
                        )
                    updatedCount += 1
                else:
                    conn.execute(
                        """
                        INSERT INTO stash_items
                            (owner_discord_id, platform, account_slot, char_slot, item_key,
                             item_name, item_type, star_count, qty, notes, created_at, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            ownerID,
                            safePlatform,
                            safeAccount,
                            safeChar,
                            itemKey,
                            rec["item_name"],
                            rec["item_type"],
                            rec["star_count"],
                            rec["qty"],
                            rec["notes"],
                            nowISO,
                            nowISO,
                        ),
                    )
                    addedCount += 1

        return {"added": addedCount, "updated": updatedCount, "removed": removedCount}

    # --- Trade Tracker Ledger ---
    def logTrade(
        self,
        ownerID: str,
        platform: str,
        accountSlot: int,
        tradeType: str,
        itemName: str,
        qty: int = 1,
        priceTotal: float | None = None,
        currency: str = "L",
        counterparty: str = "",
        source: str = "MANUAL",
        externalPostID: str | None = None,
        notes: str = "",
        charSlot: int | None = None,
        tradedAt: str | None = None,
    ) -> int | None:
        safePlatform = platform if platform in validPlatforms else "PC"
        safeAccount = max(1, min(maxAccountSlots, int(accountSlot or 1)))
        safeType = tradeType if tradeType in validTradeTypes else "SOLD"
        safeCurr = currency if currency in validCurrencies else "L"
        safeQty = max(1, int(qty or 1))
        cleanName = str(itemName or "").strip()
        if not cleanName:
            raise ValueError("Item name cannot be empty.")
        tsISO = tradedAt or _utcNowISO()
        extID = str(externalPostID).strip() if externalPostID else None

        with closing(self._connect()) as conn, conn:
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO trade_ledger
                    (owner_discord_id, platform, account_slot, char_slot, trade_type,
                     item_name, qty, price_total, currency, counterparty, source,
                     external_post_id, notes, traded_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    ownerID,
                    safePlatform,
                    safeAccount,
                    charSlot,
                    safeType,
                    cleanName,
                    safeQty,
                    float(priceTotal) if priceTotal is not None else None,
                    safeCurr,
                    str(counterparty or "").strip()[:80],
                    str(source or "MANUAL").strip().upper(),
                    extID,
                    str(notes or "").strip()[:240],
                    tsISO,
                ),
            )
            return int(cur.lastrowid) if cur.rowcount > 0 else None

    def sellFromStash(
        self,
        ownerID: str,
        itemID: int,
        soldQty: int,
        priceTotal: float | None,
        currency: str = "L",
        counterparty: str = "",
        notes: str = "",
    ) -> tuple[bool, int]:
        """
        Atomically decrements/removes a stash item and appends a confirmed SOLD record
        to trade_ledger. Returns (success, remainingQty).
        """
        nowISO = _utcNowISO()
        safeCurr = currency if currency in validCurrencies else "L"
        with closing(self._connect()) as conn, conn:
            row = conn.execute(
                "SELECT * FROM stash_items WHERE id = ? AND owner_discord_id = ?",
                (itemID, ownerID),
            ).fetchone()
            if not row:
                return False, 0

            curQty = int(row["qty"])
            qtySold = max(1, min(curQty, int(soldQty or 1)))
            remainingQty = curQty - qtySold

            if remainingQty <= 0:
                conn.execute("DELETE FROM stash_items WHERE id = ?", (itemID,))
            else:
                conn.execute(
                    "UPDATE stash_items SET qty = ?, updated_at = ? WHERE id = ?",
                    (remainingQty, nowISO, itemID),
                )

            conn.execute(
                """
                INSERT INTO trade_ledger
                    (owner_discord_id, platform, account_slot, char_slot, trade_type,
                     item_name, qty, price_total, currency, counterparty, source,
                     external_post_id, notes, traded_at)
                VALUES (?, ?, ?, ?, 'SOLD', ?, ?, ?, ?, ?, 'STASH', NULL, ?, ?)
                """,
                (
                    ownerID,
                    row["platform"],
                    int(row["account_slot"]),
                    int(row["char_slot"]),
                    row["item_name"],
                    qtySold,
                    float(priceTotal) if priceTotal is not None else None,
                    safeCurr,
                    str(counterparty or "").strip()[:80],
                    str(notes or "").strip()[:240],
                    nowISO,
                ),
            )
            return True, remainingQty

    def listTrades(
        self,
        ownerID: str,
        platform: str | None = None,
        accountSlot: int | None = None,
        tradeType: str | None = None,
    ) -> list[dict]:
        clauses = ["owner_discord_id = ?"]
        params: list = [ownerID]
        if platform in validPlatforms:
            clauses.append("platform = ?")
            params.append(platform)
        if accountSlot is not None:
            clauses.append("account_slot = ?")
            params.append(max(1, min(maxAccountSlots, int(accountSlot))))
        if tradeType in validTradeTypes:
            clauses.append("trade_type = ?")
            params.append(tradeType)
        whereSQL = " AND ".join(clauses)
        with closing(self._connect()) as conn:
            rows = conn.execute(
                f"""
                SELECT * FROM trade_ledger
                WHERE {whereSQL}
                ORDER BY traded_at DESC, id DESC
                """,
                params,
            ).fetchall()
            return [dict(r) for r in rows]

    def deleteTrade(self, ownerID: str, tradeID: int) -> bool:
        with closing(self._connect()) as conn, conn:
            cur = conn.execute(
                "DELETE FROM trade_ledger WHERE id = ? AND owner_discord_id = ?",
                (tradeID, ownerID),
            )
            return cur.rowcount > 0

    # --- Full Snapshot Export & Import / Guest-to-Account Merge ---
    def exportSnapshot(self, ownerID: str) -> dict:
        with closing(self._connect()) as conn:
            chars = [
                dict(r)
                for r in conn.execute(
                    """
                    SELECT platform, account_slot, char_slot, char_name
                    FROM stash_characters
                    WHERE owner_discord_id = ?
                    ORDER BY platform, account_slot, char_slot
                    """,
                    (ownerID,),
                ).fetchall()
            ]
            items = [
                dict(r)
                for r in conn.execute(
                    """
                    SELECT platform, account_slot, char_slot, item_name, item_type,
                           star_count, qty, asking_price, asking_currency, notes, created_at, updated_at
                    FROM stash_items
                    WHERE owner_discord_id = ?
                    ORDER BY platform, account_slot, char_slot, item_name
                    """,
                    (ownerID,),
                ).fetchall()
            ]
            trades = [
                dict(r)
                for r in conn.execute(
                    """
                    SELECT platform, account_slot, char_slot, trade_type, item_name,
                           qty, price_total, currency, counterparty, source,
                           external_post_id, notes, traded_at
                    FROM trade_ledger
                    WHERE owner_discord_id = ?
                    ORDER BY traded_at DESC
                    """,
                    (ownerID,),
                ).fetchall()
            ]
        return {
            "schema_version": 1,
            "exported_at": _utcNowISO(),
            "settings": self.getSettings(ownerID),
            "characters": chars,
            "items": items,
            "trades": trades,
        }

    def importSnapshot(self, ownerID: str, snapshot: dict, replaceExisting: bool = False) -> dict:
        """
        Imports or merges a snapshot dict (from JSON backup or browser localStorage)
        into the signed-in user's SQLite account.
        """
        if not isinstance(snapshot, dict):
            raise ValueError("Invalid backup snapshot format.")

        nowISO = _utcNowISO()
        charsImported = 0
        itemsImported = 0
        tradesImported = 0

        with closing(self._connect()) as conn, conn:
            if replaceExisting:
                conn.execute("DELETE FROM stash_items WHERE owner_discord_id = ?", (ownerID,))
                conn.execute("DELETE FROM trade_ledger WHERE owner_discord_id = ?", (ownerID,))
                conn.execute("DELETE FROM stash_characters WHERE owner_discord_id = ?", (ownerID,))

            for ch in snapshot.get("characters") or []:
                plat = str(ch.get("platform") or "PC").upper()
                if plat not in validPlatforms:
                    continue
                accSlot = max(1, min(maxAccountSlots, int(ch.get("account_slot") or 1)))
                charSlot = max(1, min(maxCharacterSlots, int(ch.get("char_slot") or 1)))
                charName = str(ch.get("char_name") or ("Main" if charSlot == 1 else f"Character {charSlot}")).strip()[:32]
                if not charName:
                    continue
                conn.execute(
                    """
                    INSERT INTO stash_characters
                        (owner_discord_id, platform, account_slot, char_slot, char_name, created_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT(owner_discord_id, platform, account_slot, char_slot) DO UPDATE SET
                        char_name = CASE
                            WHEN stash_characters.char_name IN ('Main', 'Character 2', 'Character 3', 'Character 4', 'Character 5')
                                 AND excluded.char_name NOT IN ('Main', 'Character 2', 'Character 3', 'Character 4', 'Character 5')
                            THEN excluded.char_name
                            ELSE stash_characters.char_name
                        END
                    """,
                    (ownerID, plat, accSlot, charSlot, charName, nowISO),
                )
                charsImported += 1

            for it in snapshot.get("items") or []:
                plat = str(it.get("platform") or "PC").upper()
                if plat not in validPlatforms:
                    continue
                itemName = str(it.get("item_name") or "").strip()
                if not itemName:
                    continue
                accSlot = max(1, min(maxAccountSlots, int(it.get("account_slot") or 1)))
                charSlot = max(1, min(maxCharacterSlots, int(it.get("char_slot") or 1)))
                stars = max(0, min(4, int(it.get("star_count") or 0)))
                qty = max(1, int(it.get("qty") or 1))
                askingPrice = sanitizeAskingPrice(it.get("asking_price"))
                askingCurr = sanitizeAskingCurrency(it.get("asking_currency"))
                itemType = str(it.get("item_type") or "Other").strip() or "Other"
                notes = str(it.get("notes") or "").strip()[:240]
                itemKey = buildStashItemKey(itemName, stars)
                self._ensureMainCharacter(conn, ownerID, plat, accSlot)
                conn.execute(
                    """
                    INSERT INTO stash_items
                        (owner_discord_id, platform, account_slot, char_slot, item_key,
                         item_name, item_type, star_count, qty, asking_price, asking_currency, notes, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(owner_discord_id, platform, account_slot, char_slot, item_key)
                    DO UPDATE SET
                        qty = stash_items.qty + excluded.qty,
                        asking_currency = CASE
                            WHEN stash_items.asking_price IS NULL AND excluded.asking_price IS NOT NULL
                            THEN excluded.asking_currency
                            ELSE stash_items.asking_currency
                        END,
                        asking_price = COALESCE(stash_items.asking_price, excluded.asking_price),
                        updated_at = excluded.updated_at
                    """,
                    (
                        ownerID,
                        plat,
                        accSlot,
                        charSlot,
                        itemKey,
                        itemName,
                        itemType,
                        stars,
                        qty,
                        askingPrice,
                        askingCurr,
                        notes,
                        str(it.get("created_at") or nowISO),
                        nowISO,
                    ),
                )
                itemsImported += 1

            for tr in snapshot.get("trades") or []:
                plat = str(tr.get("platform") or "PC").upper()
                if plat not in validPlatforms:
                    continue
                itemName = str(tr.get("item_name") or "").strip()
                if not itemName:
                    continue
                tType = str(tr.get("trade_type") or "SOLD").upper()
                if tType not in validTradeTypes:
                    tType = "SOLD"
                curr = str(tr.get("currency") or "L")
                if curr not in validCurrencies:
                    curr = "L"
                accSlot = max(1, min(maxAccountSlots, int(tr.get("account_slot") or 1)))
                charSlotRaw = tr.get("char_slot")
                charSlot = max(1, min(maxCharacterSlots, int(charSlotRaw))) if charSlotRaw else None
                qty = max(1, int(tr.get("qty") or 1))
                priceRaw = tr.get("price_total")
                priceVal = float(priceRaw) if priceRaw is not None and str(priceRaw).strip() != "" else None
                extID = str(tr.get("external_post_id")).strip() if tr.get("external_post_id") else None
                tradedAt = str(tr.get("traded_at") or nowISO)

                # Deduplicate identical trades when merging browser cache into account
                dup = conn.execute(
                    """
                    SELECT id FROM trade_ledger
                    WHERE owner_discord_id = ? AND platform = ? AND account_slot = ?
                      AND trade_type = ? AND item_name = ? AND qty = ? AND traded_at = ?
                    """,
                    (ownerID, plat, accSlot, tType, itemName, qty, tradedAt),
                ).fetchone()
                if dup:
                    continue

                cur = conn.execute(
                    """
                    INSERT OR IGNORE INTO trade_ledger
                        (owner_discord_id, platform, account_slot, char_slot, trade_type,
                         item_name, qty, price_total, currency, counterparty, source,
                         external_post_id, notes, traded_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        ownerID,
                        plat,
                        accSlot,
                        charSlot,
                        tType,
                        itemName,
                        qty,
                        priceVal,
                        curr,
                        str(tr.get("counterparty") or "").strip()[:80],
                        str(tr.get("source") or "MANUAL").strip().upper(),
                        extID,
                        str(tr.get("notes") or "").strip()[:240],
                        tradedAt,
                    ),
                )
                if cur.rowcount > 0:
                    tradesImported += 1

        settingsData = snapshot.get("settings")
        if isinstance(settingsData, dict) and replaceExisting:
            self.saveSettings(
                ownerID,
                redditAutoTrack=bool(settingsData.get("reddit_auto_track")),
                redditUsername=str(settingsData.get("reddit_username") or ""),
                defaultPlatform=str(settingsData.get("default_platform") or "PC"),
            )

        return {
            "characters": charsImported,
            "items": itemsImported,
            "trades": tradesImported,
        }
