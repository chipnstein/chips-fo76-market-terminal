import sqlite3
from contextlib import closing
from pathlib import Path
from config import DATA_DIR, DB_PATH


class DatabaseManager:
    def __init__(self, db_path: Path = DB_PATH):
        self.db_path = db_path
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=15.0)
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with closing(self._connect()) as conn, conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS trades (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    post_id TEXT NOT NULL,
                    created_utc TEXT NOT NULL,
                    platform TEXT NOT NULL,
                    direction TEXT NOT NULL,
                    item_name TEXT NOT NULL,
                    price REAL,
                    currency TEXT NOT NULL,
                    raw_title TEXT NOT NULL,
                    is_completed INTEGER NOT NULL DEFAULT 0,
                    author TEXT,
                    UNIQUE(post_id, item_name, direction)
                )
            """)
            # Lightweight migrations for existing databases (non-destructive)
            cols = {row["name"] for row in conn.execute("PRAGMA table_info(trades)").fetchall()}
            if "is_completed" not in cols:
                conn.execute("ALTER TABLE trades ADD COLUMN is_completed INTEGER NOT NULL DEFAULT 0")
            if "author" not in cols:
                conn.execute("ALTER TABLE trades ADD COLUMN author TEXT")

            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_trades_platform_item
                ON trades (platform, item_name, created_utc)
            """)
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_trades_platform_created
                ON trades (platform, created_utc DESC)
            """)
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_trades_author_completed
                ON trades (author, is_completed, created_utc DESC)
            """)

    def insert_trade(self, trade: dict) -> bool:
        """Inserts a parsed trade record. Returns True if newly inserted."""
        trade.setdefault("is_completed", 0)
        trade.setdefault("author", None)
        with closing(self._connect()) as conn, conn:
            cursor = conn.execute(
                """
                INSERT OR IGNORE INTO trades
                    (post_id, created_utc, platform, direction, item_name, price, currency, raw_title, is_completed, author)
                VALUES
                    (:post_id, :created_utc, :platform, :direction, :item_name, :price, :currency, :raw_title, :is_completed, :author)
                """,
                trade,
            )
            return cursor.rowcount > 0

    def mark_post_completed(self, post_id: str) -> int:
        """Marks an existing post_id as completed while preserving its original platform."""
        with closing(self._connect()) as conn, conn:
            cursor = conn.execute(
                """
                UPDATE trades
                SET is_completed = 1
                WHERE post_id = ? AND is_completed = 0
                """,
                (post_id,),
            )
            return cursor.rowcount

    def get_trades_by_platform(self, platform: str, limit: int = 100) -> list[dict]:
        """Fetches recent trades for a specific platform ('PC', 'PS', 'XB')."""
        with closing(self._connect()) as conn, conn:
            rows = conn.execute(
                """
                SELECT post_id, created_utc, platform, direction, item_name,
                       price, currency, raw_title, is_completed
                FROM trades
                WHERE platform = ?
                ORDER BY created_utc DESC
                LIMIT ?
                """,
                (platform.upper(), limit),
            ).fetchall()
            return [dict(row) for row in rows]

    def get_total_count(self) -> int:
        with closing(self._connect()) as conn, conn:
            row = conn.execute("SELECT COUNT(*) AS cnt FROM trades").fetchone()
            return row["cnt"] if row else 0