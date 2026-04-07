from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker
from sqlalchemy.pool import QueuePool

from app.config import get_settings

settings = get_settings()

# Sync engine with psycopg2 driver.
# QueuePool (default) is appropriate for BlockingScheduler — each scheduler thread
# checks out a connection from the pool, uses it, then returns it.
# connect_args sets the session timezone so all TIMESTAMPTZ values are in IST.
engine = create_engine(
    settings.database_url,
    poolclass=QueuePool,
    pool_size=settings.db_pool_size,
    max_overflow=settings.db_max_overflow,
    pool_timeout=settings.db_pool_timeout,
    pool_pre_ping=True,
    connect_args={"options": "-c timezone=Asia/Kolkata"},
    echo=False,
)

session_factory = sessionmaker(engine, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


def init_db() -> None:
    """Create all tables on startup."""
    with engine.begin() as conn:
        Base.metadata.create_all(conn)


