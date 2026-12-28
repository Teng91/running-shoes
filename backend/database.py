"""ORM base, SQLite connection policy and engine construction.

Importing this module has no side effects: the composition root (``create_app``)
builds the engine from injected settings, and request sessions come from
``backend.dependencies.get_db``.
"""

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase


def configure_sqlite_connection(dbapi_connection) -> None:
    """Apply integrity and concurrency pragmas to one SQLite connection."""
    cursor = dbapi_connection.cursor()
    try:
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA busy_timeout=30000")
        # WAL lets readers (including AI/report snapshots) coexist with
        # ordinary writes instead of producing avoidable "database locked"
        # errors.  NORMAL is the recommended durability/performance pair
        # for WAL; committed data remains crash-safe in the WAL file.
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA synchronous=NORMAL")
    finally:
        cursor.close()


def create_database_engine(database_url: str, **pool_options: int) -> Engine:
    """Create an engine; SQLite connections enforce declared relationships."""
    engine = create_engine(database_url, connect_args={"check_same_thread": False, "timeout": 30}, **pool_options)
    if database_url.startswith("sqlite"):
        event.listen(engine, "connect", lambda connection, _record: configure_sqlite_connection(connection))
    return engine


# Throttling transactions are short, and SQLite runs one writer at a time anyway.
RATE_LIMIT_POOL_SIZE = 5


def create_rate_limit_engine(db_engine: Engine) -> Engine:
    """A separate small pool on the same database for request throttling (TENG-87).

    A request often still holds its session's connection when it counts an attempt. Taking a
    second one from the same pool lets enough simultaneous requests hold every connection while
    each waits for another. Code holding a connection of this pool never waits for a pool.

    An in-memory database exists only inside its own engine, so that engine is shared.
    """
    if db_engine.url.database in (None, "", ":memory:"):
        return db_engine
    return create_database_engine(db_engine.url.render_as_string(hide_password=False),
                                  pool_size=RATE_LIMIT_POOL_SIZE, max_overflow=0)


class Base(DeclarativeBase):
    pass
