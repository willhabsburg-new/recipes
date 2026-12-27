import dataclasses
import socket
import time

import httpx
import pytest
from conftest import ADMIN, KID, ingredient_id, make_recipe, sign_in
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError, ProgrammingError

from app.config import get_settings
from app.main import create_app
from app.services import totp
from app.services.dbsecurity import secure
from app.services.importer import fetch as fetch_module


def test_totp_matches_the_standard():
    # RFC 6238 test vector, last six digits
    secret = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"
    assert totp.code_at(secret, 59 // 30) == "287082"
    assert totp.matching_step(secret, "287 082", now=59) == 1
    assert totp.matching_step(secret, "287082", now=500) is None


def test_repeated_wrong_passwords_are_locked_out(client):
    client.cookies.clear()
    wrong = {"email": ADMIN["email"], "password": "nope"}
    assert [client.post("/api/auth/login", json=wrong).status_code for _ in range(6)] == [401] * 5 + [429]
    # even the right password, until the wait is over
    right = {"email": ADMIN["email"], "password": ADMIN["password"]}
    assert client.post("/api/auth/login", json=right).status_code == 429


def test_password_change_and_disabling_end_sessions(client):
    kid_id = client.post("/api/users", json=KID).json()["id"]
    admin_cookie = client.cookies["recipe_session"]
    sign_in(client, KID)
    kid_cookie = client.cookies["recipe_session"]

    def who(cookie):
        client.cookies.clear()
        client.cookies.set("recipe_session", cookie)
        return client.get("/api/auth/me").status_code

    assert who(admin_cookie) == 200
    client.patch(f"/api/users/{kid_id}", json={"is_active": False})
    assert who(kid_cookie) == 401
    client.cookies.clear()
    assert client.post("/api/auth/login", json={"email": KID["email"], "password": KID["password"]}
                       ).status_code == 401


def test_admin_needs_two_factor_when_required(settings):
    with TestClient(create_app(dataclasses.replace(settings, admin_2fa=True))) as client:
        client.post("/api/auth/setup", json=ADMIN)
        assert client.get("/api/auth/me").json()["needs_two_factor"] is True
        assert client.get("/api/users").status_code == 403
        assert client.get("/api/admin/history").status_code == 403

        secret = client.post("/api/auth/2fa/start", json={"password": ADMIN["password"]}).json()["secret"]
        step = int(time.time() // 30)
        assert client.post("/api/auth/2fa/confirm", json={"code": totp.code_at(secret, step)}).status_code == 204
        assert client.get("/api/users").status_code == 200

        client.cookies.clear()
        login = {"email": ADMIN["email"], "password": ADMIN["password"]}
        assert "code" in client.post("/api/auth/login", json=login).json()["detail"]
        # the code just used can't be used again
        assert client.post("/api/auth/login", json=login | {"code": totp.code_at(secret, step)}).status_code == 401
        assert client.post("/api/auth/login", json=login | {"code": totp.code_at(secret, step + 1)}
                           ).status_code == 200


def test_web_setup_can_be_turned_off(settings):
    with TestClient(create_app(dataclasses.replace(settings, web_setup=False))) as client:
        assert client.get("/api/auth/status").json()["needs_setup"] is False
        assert client.post("/api/auth/setup", json=ADMIN).status_code == 409


def test_headers_origin_and_size_limits(client):
    r = client.get("/api/auth/status")
    assert "frame-ancestors 'none'" in r.headers["content-security-policy"]
    assert r.headers["cache-control"] == "no-store"
    assert client.get("/openapi.json").status_code == 404
    assert client.post("/api/auth/logout", headers={"Origin": "https://evil.example"}).status_code == 403
    assert client.post("/api/auth/logout", headers={"Origin": "http://testserver"}).status_code == 204
    assert client.post("/api/auth/login", content=b"x" * (27 * 1024 * 1024)).status_code == 413


def test_recipe_size_limits_and_links(client):
    for bad in ({"instructions": "x" * 20001}, {"tags": [str(n) for n in range(21)]},
                {"source_url": "javascript:alert(1)"}):
        assert client.post("/api/recipes", json={"title": "x"} | bad).status_code == 422, bad


def test_health(anon):
    assert anon.get("/api/health").json() == {"ok": True}
    assert anon.get("/api/health", params={"db": 1}).status_code == 200
    assert anon.head("/api/health", params={"db": 1}).status_code == 200


def test_fetch_connects_to_the_address_it_checked(monkeypatch):
    """A name that resolves to a public address, then a private one, mustn't reach the private one."""
    answers = iter(["93.184.216.34", "127.0.0.1"])
    monkeypatch.setattr(socket, "getaddrinfo",
                        lambda *a, **k: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (next(answers), 443))])
    seen = []

    def send(self, request, **kwargs):
        seen.append((request.url.host, request.headers["host"], request.extensions["sni_hostname"]))
        return httpx.Response(200, content=b"ok", request=request)

    monkeypatch.setattr(httpx.Client, "send", send)
    body, _, final = fetch_module.fetch("https://recipes.example/page")
    assert (body, final) == (b"ok", "https://recipes.example/page")
    assert seen == [("93.184.216.34", "recipes.example", "recipes.example")]


def test_the_app_role_cannot_destroy_history(settings, database):
    """The web app as deployed: connected as the restricted role, with no power to migrate."""
    owner = create_engine(database)
    try:
        with owner.begin() as conn:
            conn.execute(text("DO $$ BEGIN IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'recipe_app') "
                              "THEN CREATE ROLE recipe_app LOGIN PASSWORD 'testpassword'; END IF; END $$"))
            conn.execute(text("ALTER ROLE recipe_app PASSWORD 'testpassword'"))
    except ProgrammingError:
        pytest.skip("the test database user may not create roles")

    with TestClient(create_app(settings)):  # the owner builds the tables
        pass
    with owner.begin() as conn:
        secure(conn)  # running it again is harmless
    app_url = make_url(database).set(username="recipe_app", password="testpassword")
    url = app_url.render_as_string(hide_password=False)
    with TestClient(create_app(dataclasses.replace(settings, database_url=url, auto_migrate=False))) as client:
        assert client.post("/api/auth/setup", json=ADMIN).status_code == 201
        recipe = make_recipe(client, "Toast", ["bread"], tags=["x"])
        path = f"/api/recipes/{recipe['id']}"
        assert client.put(path, json={"title": "Toast 2", "lines": []}).status_code == 200
        assert client.post("/api/search", json={"have": [ingredient_id(client, "egg")]}).status_code == 200
        client.post("/api/ingredients", json={"name": "moon cheese", "force": True})
        assert client.delete(path).status_code == 204
        assert client.post(f"/api/admin/recipes/{recipe['id']}/versions/1/restore").status_code == 204

    restricted = create_engine(app_url)
    for statement in ("DELETE FROM recipe_versions", "UPDATE recipe_versions SET actor_name = 'x'",
                      "DELETE FROM recipes", "DELETE FROM recipe_photos", "DROP TABLE recipe_versions",
                      "ALTER TABLE recipe_versions DISABLE TRIGGER ALL"):
        with pytest.raises(DBAPIError, match="permission denied|must be owner"), restricted.begin() as conn:
            conn.execute(text(statement))
    restricted.dispose()
    owner.dispose()


def test_config_ini_names_the_database_and_the_environment_wins(tmp_path, monkeypatch):
    ini = tmp_path / "config.ini"
    ini.write_text("[database]\nuser = me\npassword = p@ss:w/rd%\nname = recipes\n")
    monkeypatch.setenv("RECIPE_CONFIG", str(ini))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("RECIPE_DATABASE_URL", raising=False)
    url = make_url(get_settings().database_url)
    assert (url.username, url.password, url.host, url.database) == ("me", "p@ss:w/rd%", "localhost", "recipes")
    monkeypatch.setenv("DATABASE_URL", "postgresql://other@db.example/x")
    assert make_url(get_settings().database_url).host == "db.example"
    # comments only, as in a fresh file: the built-in development database
    ini.write_text("# nothing yet\n")
    monkeypatch.delenv("DATABASE_URL")
    assert make_url(get_settings().database_url).database == "recipes"
