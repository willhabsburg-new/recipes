import configparser
import os
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import quote

from fastapi import Request

from .services.importer.ai import AiSettings

BACKEND_DIR = Path(__file__).resolve().parents[1]
PROJECT_DIR = BACKEND_DIR.parent

DEV_DATABASE_URL = "postgresql://recipe:recipe@127.0.0.1:5432/recipes"


def sqlalchemy_url(url: str) -> str:
    """Supabase hands out postgresql:// URLs; SQLAlchemy needs to be told to use psycopg 3."""
    for prefix in ("postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


@dataclass(frozen=True)
class Settings:
    database_url: str
    frontend_dist: Path
    cookie_secure: bool
    session_days: int = 30
    # run migrations and seed at startup. Off on Render, where the app's database role can't
    auto_migrate: bool = True
    # let the first visitor create the admin account. Only safe on a private network
    web_setup: bool = True
    # admins must set up a 6-digit code before they can use admin powers
    admin_2fa: bool = False
    # how many proxies in front of the app add to X-Forwarded-For
    proxy_hops: int = 0
    ai: AiSettings = field(default_factory=AiSettings.from_env)


def _config_database_url() -> str:
    """The [database] section of config.ini (development machines; never committed)."""
    config = configparser.ConfigParser(interpolation=None)  # passwords may contain %
    config.read(os.environ.get("RECIPE_CONFIG", PROJECT_DIR / "config.ini"))
    if not config.has_section("database"):
        return ""
    db = config["database"]
    if db.get("url"):
        return db["url"]
    if not db.get("name"):
        return ""
    login = quote(db.get("user", ""), safe="")
    if db.get("password"):
        login += ":" + quote(db["password"], safe="")
    return f"postgresql://{login}@{db.get('host', 'localhost')}:{db.get('port', '5432')}/{db['name']}"


def _flag(name: str, default: bool) -> bool:
    value = os.environ.get(name, "").strip().lower()
    return value in ("1", "true", "yes") if value else default


def get_settings() -> Settings:
    public = bool(os.environ.get("RENDER"))  # Render sets this itself
    url = (os.environ.get("RECIPE_DATABASE_URL") or os.environ.get("DATABASE_URL")
           or _config_database_url() or DEV_DATABASE_URL)
    return Settings(
        database_url=sqlalchemy_url(url),
        frontend_dist=Path(os.environ.get("RECIPE_FRONTEND_DIST", PROJECT_DIR / "frontend" / "dist")),
        cookie_secure=_flag("RECIPE_COOKIE_SECURE", public),
        auto_migrate=_flag("RECIPE_AUTO_MIGRATE", not public),
        web_setup=_flag("RECIPE_WEB_SETUP", not public),
        admin_2fa=_flag("RECIPE_ADMIN_2FA", public),
        proxy_hops=int(os.environ.get("RECIPE_PROXY_HOPS", "1" if public else "0")),
    )


def app_settings(request: Request) -> Settings:
    return request.app.state.settings
