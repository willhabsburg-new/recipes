"""Build and update the database. Needs the owner's connection."""

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory

from .config import BACKEND_DIR
from .db import get_engine, session_factory
from .seed.seed import seed_ingredients
from .services.dbsecurity import secure


def _alembic(database_url: str) -> Config:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", database_url.replace("%", "%%"))
    cfg.attributes["skip_logging_config"] = True
    return cfg


def upgrade(database_url: str) -> None:
    """Migrate, lock down and seed. init_engine() must have been called."""
    command.upgrade(_alembic(database_url), "head")
    with get_engine().begin() as conn:
        secure(conn)
    with session_factory() as db:
        seed_ingredients(db)


def check_current(database_url: str) -> None:
    """Refuse to start on an out-of-date database, rather than fail on some later request."""
    wanted = ScriptDirectory.from_config(_alembic(database_url)).get_current_head()
    with get_engine().connect() as conn:
        found = MigrationContext.configure(conn).get_current_revision()
    if found != wanted:
        raise RuntimeError(f"The database is at revision {found}, this code needs {wanted}. "
                           "Run `python -m app.manage migrate` with the owner's DATABASE_URL.")
