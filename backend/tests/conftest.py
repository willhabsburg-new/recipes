import os

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.config import Settings, sqlalchemy_url
from app.main import create_app
from app.services import ratelimit
from app.services.importer.ai import AiSettings, Backend

# a throwaway database: everything in it is wiped before each test
TEST_DATABASE_URL = sqlalchemy_url(
    os.environ.get("RECIPE_TEST_DATABASE_URL", "postgresql://recipe:recipe@127.0.0.1:5432/recipe_test"))

ADMIN = {"name": "Admin", "email": "admin@home", "password": "password12345"}
KID = {"name": "Kid", "email": "kid@home", "password": "kidpassword12"}


@pytest.fixture
def database():
    engine = create_engine(TEST_DATABASE_URL)
    with engine.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE"))
        conn.execute(text("CREATE SCHEMA public"))
    engine.dispose()
    ratelimit.reset()
    return TEST_DATABASE_URL


@pytest.fixture
def settings(tmp_path, database):
    return Settings(database_url=database, frontend_dist=tmp_path / "no-dist", cookie_secure=False,
                    # nothing listens on port 9, so the AI helper reads as unavailable unless a test fakes it
                    ai=AiSettings((
                        Backend("llamacpp", "http://127.0.0.1:9", timeout=5),
                        Backend("ollama", "http://127.0.0.1:9", model="test-model", timeout=5),
                    )))


@pytest.fixture
def anon(settings):
    with TestClient(create_app(settings)) as c:
        yield c


@pytest.fixture
def client(anon):
    """Signed in as the admin created during first-run setup."""
    assert anon.post("/api/auth/setup", json=ADMIN).status_code == 201
    return anon


def sign_in(client, who: dict) -> None:
    client.cookies.clear()
    r = client.post("/api/auth/login", json={"email": who["email"], "password": who["password"]})
    assert r.status_code == 200, r.text


def ingredient_id(client, name: str) -> int:
    r = client.get("/api/ingredients/check", params={"name": name}).json()
    assert r["exact"], f"{name!r} is not a known ingredient"
    return r["exact"]["id"]


def make_recipe(client, title: str, ingredients: list[str], optional: list[str] = (), tags: list[str] = ()) -> dict:
    lines = [{"ingredient_id": ingredient_id(client, n)} for n in ingredients]
    lines += [{"ingredient_id": ingredient_id(client, n), "optional": True} for n in optional]
    r = client.post("/api/recipes", json={"title": title, "lines": lines, "tags": list(tags)})
    assert r.status_code == 201, r.text
    return r.json()
