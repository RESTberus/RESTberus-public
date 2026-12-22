import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import aiosqlite

from restberus.server.config import Settings

logger = logging.getLogger(__name__)


class DatabaseManager:
    """Manages SQLite database connection and schema initialization."""

    def __init__(self, settings: Settings) -> None:
        """Initialize the database manager.

        Args:
            settings: The application settings.
        """
        self._settings = settings
        self._db_uri = settings.database_url
        self._db_path = self._extract_path(self._db_uri)
        self._connection: aiosqlite.Connection | None = None
        self._transaction_lock = asyncio.Lock()

    @staticmethod
    def _extract_path(database_url: str) -> Path:
        """Extract file path from SQLite URL."""
        if database_url.startswith("sqlite:///"):
            path_str = database_url[len("sqlite:///") :]
            return Path(path_str)
        elif database_url.startswith("sqlite://"):
            path_str = database_url[len("sqlite://") :]
            return Path(path_str)
        else:
            return Path(database_url)

    async def initialize(self) -> None:
        """Create database directory if needed and initialize schema."""
        self._db_path.parent.mkdir(parents=True, exist_ok=True)

        schema_files = sorted(self._settings.schema_directory.glob("*.sql"))

        async with self.connection() as db:
            for schema_file in schema_files:
                logger.info("Initializing schema from %s", schema_file.name)
                with schema_file.open("r", encoding="utf-8") as f:
                    await db.executescript(f.read())
            await db.commit()

        logger.info("Database initialized at %s", self._db_path)

    async def _create_connection(self, threads: int = 1) -> aiosqlite.Connection:
        """Create a new database connection."""
        conn = await aiosqlite.connect(
            self._db_path,
            isolation_level=None,
            check_same_thread=True,
        )
        conn.row_factory = aiosqlite.Row
        cursor = await conn.cursor()
        await cursor.execute("PRAGMA journal_mode=WAL;")
        await cursor.execute("PRAGMA foreign_keys=ON;")
        await cursor.execute("PRAGMA synchronous=NORMAL;")
        await cursor.execute("PRAGMA busy_timeout=5000;")
        await cursor.execute("PRAGMA cache_size = -262144;")  # set cache size to 256MB
        await cursor.execute("PRAGMA mmap_size=1073741824;")  # set mmap_size to 1GB
        await cursor.execute("PRAGMA temp_store=MEMORY;")  # store temporary tables in memory
        await cursor.execute(f"PRAGMA threads={int(threads)};")
        await cursor.execute("PRAGMA journal_size_limit=10737418240;")  # cap WAL file at 10GB
        await cursor.close()
        return conn

    @asynccontextmanager
    async def connection(self, create_new: bool = False) -> AsyncIterator[aiosqlite.Connection]:
        """Get or create a database connection.

        Args:
            create_new: If True, create a new connection even if one already exists.

        Returns:
            An aiosqlite connection.
        """
        if create_new:
            conn = await self._create_connection()
            try:
                yield conn
            finally:
                await conn.close()
        else:
            if self._connection is None:
                self._connection = await self._create_connection()
            yield self._connection

    @asynccontextmanager
    async def transaction(self, create_new: bool = False) -> AsyncIterator[aiosqlite.Cursor]:
        """Yield the shared connection inside a transaction.

        Commits on success and rolls back on any exception, so a failed multi-statement
        write never leaves partial changes-or a dangling open transaction-on the shared
        connection for the next caller to commit.
        """
        if create_new:
            async with self.connection(create_new=True) as conn:
                async with self._transact(conn) as cursor:
                    yield cursor
        else:
            async with self._transaction_lock:
                async with self.connection() as conn:
                    async with self._transact(conn) as cursor:
                        yield cursor

    @asynccontextmanager
    async def _transact(self, conn: aiosqlite.Connection) -> AsyncIterator[aiosqlite.Cursor]:
        """Run a BEGIN IMMEDIATE / COMMIT (or ROLLBACK on error) cycle on ``conn``."""
        cursor = await conn.cursor()
        await cursor.execute("BEGIN IMMEDIATE")
        try:
            yield cursor
            await conn.commit()
        except Exception:
            await conn.rollback()
            raise

    async def close(self) -> None:
        """Close the database connection."""
        if self._connection:
            await self._connection.close()
            self._connection = None
            logger.info("Database connection closed")
