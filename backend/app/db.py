from collections.abc import Iterator

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker


class Base(DeclarativeBase):
    pass


_engine: Engine | None = None
_SessionLocal: sessionmaker[Session] | None = None


def init_engine(url: str) -> Engine:
    global _engine, _SessionLocal
    if _engine is not None:
        _engine.dispose()
    # a small pool: Supabase's free pooler has few connections. pre_ping drops ones it closed
    _engine = create_engine(url, pool_size=5, max_overflow=5, pool_pre_ping=True, pool_recycle=300)
    _SessionLocal = sessionmaker(_engine, expire_on_commit=False)
    return _engine


def get_engine() -> Engine:
    assert _engine is not None, "init_engine() has not been called"
    return _engine


def session_factory() -> Session:
    assert _SessionLocal is not None, "init_engine() has not been called"
    return _SessionLocal()


def get_db() -> Iterator[Session]:
    db = session_factory()
    try:
        yield db
    finally:
        db.close()
