"""Google sign-in, screening, reports, banning and purging. Google and OpenAI are faked."""

import base64
import io
import json
import time
from dataclasses import replace
from urllib.parse import parse_qs, urlsplit

import pytest
from conftest import ADMIN, KID, ingredient_id, make_recipe, sign_in
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import select

from app.db import session_factory
from app.main import create_app
from app.models import RecipePhoto, RecipeVersion, User
from app.services import google, moderation
from app.services.purge import purge

STRANGER = {"sub": "g-1", "email": "stranger@gmail.com", "name": "Sam Stranger"}


@pytest.fixture
def settings(settings):
    return replace(settings, google_client_id="client", google_client_secret="secret",
                   public_url="http://testserver", openai_api_key="key")


@pytest.fixture(autouse=True)
def openai(monkeypatch):
    """Flags any text containing 'gore', and every photo while `photos` is set."""
    state = {"photos": False, "down": False}

    def post(key, payload):
        if state["down"]:
            raise moderation.Unavailable
        value = payload["input"]
        hit = state["photos"] if isinstance(value, list) else "gore" in value
        return {"results": [{"flagged": hit, "categories": {"violence": hit, "sexual": False}}]}

    monkeypatch.setattr(moderation, "_post", post)
    return state


def google_sign_in(client, monkeypatch, who: dict, **overrides) -> str:
    """Goes through both redirects. Returns where the app sends the browser afterwards."""
    client.cookies.clear()
    r = client.get("/api/auth/google/start", follow_redirects=False)
    assert r.status_code == 302
    sent = parse_qs(urlsplit(r.headers["location"]).query)
    claims = {"iss": "https://accounts.google.com", "aud": "client", "exp": time.time() + 60,
              "nonce": sent["nonce"][0], "email_verified": True, **who, **overrides}
    body = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=")
    monkeypatch.setattr(google, "_post", lambda url, fields: {"id_token": f"x.{body}.y"})
    r = client.get("/api/auth/google/callback", params={"code": "c", "state": sent["state"][0]},
                   follow_redirects=False)
    assert r.status_code == 302
    return r.headers["location"]


def png() -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (40, 30), "red").save(out, "PNG")
    return out.getvalue()


def me(client) -> dict:
    return client.get("/api/auth/me").json()


def recipe(client, title="Toast", **fields) -> dict:
    r = client.post("/api/recipes", json={"title": title, "lines": [], **fields})
    assert r.status_code == 201, r.text
    return r.json()


def upload(client, recipe_id: int):
    return client.post(f"/api/recipes/{recipe_id}/photo", files={"file": ("a.png", png(), "image/png")})


def titles(client) -> list[str]:
    return [r["title"] for r in client.get("/api/recipes").json()]


def add_kid(client) -> int:
    return client.post("/api/users", json=KID).json()["id"]


def test_new_google_user_can_join_post_and_upload(client, monkeypatch):
    assert google_sign_in(client, monkeypatch, STRANGER) == "/"
    user = me(client)
    assert (user["name"], user["can_upload"], user["has_password"], user["google"]) == (
        "Sam Stranger", True, False, True)
    made = recipe(client)
    assert made["created_by"] == "Sam Stranger" and not made["hidden"]
    assert upload(client, made["id"]).status_code == 200
    assert client.get("/api/users").status_code == 403  # nobody else's email
    assert "@" not in client.get("/api/recipes").text
    # the same Google account comes back to the same user
    google_sign_in(client, monkeypatch, STRANGER, email="renamed@gmail.com")
    assert me(client)["id"] == user["id"]
    # and there's no password to guess
    client.cookies.clear()
    r = client.post("/api/auth/login", json={"email": STRANGER["email"], "password": "password12345"})
    assert r.status_code == 401


@pytest.mark.parametrize("change", [{"aud": "someone-else"}, {"nonce": "old"}, {"exp": 1},
                                    {"email_verified": False}, {"iss": "https://example.com"}])
def test_bad_google_answers_are_refused(client, monkeypatch, change):
    assert google_sign_in(client, monkeypatch, STRANGER, **change) == "/?signin=failed"
    assert client.get("/api/auth/me").status_code == 401


def test_callback_needs_the_browser_that_started(client):
    client.cookies.clear()
    r = client.get("/api/auth/google/callback", params={"code": "c", "state": "s"}, follow_redirects=False)
    assert r.headers["location"] == "/?signin=failed"


def test_google_never_takes_over_admins_and_links_only_owned_addresses(client, monkeypatch):
    add_kid(client)
    # admins keep password and two-factor codes
    client.post("/api/users", json={**KID, "email": "boss@gmail.com", "is_admin": True})
    assert google_sign_in(client, monkeypatch, {"sub": "a", "email": "boss@gmail.com"}) == "/?signin=password"
    # Google doesn't run kid@home, so it can't vouch for who owns it now
    assert google_sign_in(client, monkeypatch, {"sub": "k", "email": KID["email"]}) == "/?signin=password"
    client.cookies.clear()
    sign_in(client, ADMIN)
    client.post("/api/users", json={**KID, "email": "aunt@gmail.com"})
    assert google_sign_in(client, monkeypatch, {"sub": "n", "email": "aunt@gmail.com"}) == "/"
    assert me(client)["has_password"] and me(client)["google"]


def test_name_shown_is_never_an_email_or_a_swear_word(client, monkeypatch):
    google_sign_in(client, monkeypatch, {"sub": "1", "email": "a@gmail.com"})
    assert me(client)["name"] == "A cook"
    google_sign_in(client, monkeypatch, {"sub": "2", "email": "b@gmail.com", "name": "shit head"})
    assert me(client)["name"] == "A cook"


def test_approval_controls_uploads(client, monkeypatch):
    google_sign_in(client, monkeypatch, STRANGER)
    user_id, made = me(client)["id"], recipe(client)
    sign_in(client, ADMIN)
    assert client.patch(f"/api/users/{user_id}", json={"can_upload": False}).status_code == 200
    google_sign_in(client, monkeypatch, STRANGER)
    assert upload(client, made["id"]).status_code == 403
    for path, body in (("/api/recipes/%d/photo-url" % made["id"], {"url": "https://example.com/a.jpg"}),
                       ("/api/import/url", {"url": "https://example.com"})):
        assert client.post(path, json=body).status_code == 403
    assert client.post("/api/import/file", files={"file": ("a.txt", b"x")}).status_code == 403
    assert recipe(client, "Still allowed")["title"] == "Still allowed"


def test_flagged_recipes_are_hidden_until_approved(client, monkeypatch):
    add_kid(client)
    google_sign_in(client, monkeypatch, STRANGER)
    swear = recipe(client, "Shit on a shingle", tags=["quick"])
    gore = recipe(client, "Soup", instructions="gore")
    assert swear["hidden"] and "language" in swear["hidden_reason"]
    assert gore["hidden_reason"] == "Flagged: text: violence"
    assert recipe(client, "Chicken breast and spotted dick")["hidden"] is False
    assert titles(client) == ["Chicken breast and spotted dick", "Shit on a shingle", "Soup"]  # their own

    sign_in(client, KID)
    assert titles(client) == ["Chicken breast and spotted dick"]
    assert client.get(f"/api/recipes/{swear['id']}").status_code == 404
    assert client.get("/api/tags").json() == []

    sign_in(client, ADMIN)
    queue = client.get("/api/admin/moderation").json()["recipes"]
    assert {r["title"] for r in queue} == {"Shit on a shingle", "Soup"}
    assert client.post(f"/api/admin/moderation/recipes/{swear['id']}/approve").status_code == 204
    sign_in(client, KID)
    assert "Shit on a shingle" in titles(client)
    # saving the same content again doesn't hide it again; changing it screens it again
    google_sign_in(client, monkeypatch, STRANGER)
    same = client.put(f"/api/recipes/{swear['id']}", json={"title": "Shit on a shingle", "tags": ["quick"]})
    assert not same.json()["hidden"]
    changed = client.put(f"/api/recipes/{swear['id']}", json={"title": "Shit on toast"})
    assert changed.json()["hidden"]
    fixed = client.put(f"/api/recipes/{swear['id']}", json={"title": "Toast"})
    assert not fixed.json()["hidden"]


def test_an_admins_hide_cannot_be_edited_away(client, monkeypatch):
    google_sign_in(client, monkeypatch, STRANGER)
    made = recipe(client)
    sign_in(client, ADMIN)
    assert client.post(f"/api/admin/moderation/recipes/{made['id']}/hide").status_code == 204
    google_sign_in(client, monkeypatch, STRANGER)
    assert client.put(f"/api/recipes/{made['id']}", json={"title": "Better toast"}).json()["hidden"]


def test_flagged_and_unscreened_photos(client, monkeypatch, openai):
    add_kid(client)
    google_sign_in(client, monkeypatch, STRANGER)
    made = recipe(client)
    openai["photos"] = True
    photo = upload(client, made["id"]).json()
    assert photo["hidden_reason"] == "Flagged: photo: violence"
    assert client.get(photo["photo_url"]).status_code == 200
    sign_in(client, KID)
    assert client.get(photo["photo_url"]).status_code == 404

    openai["down"] = True
    google_sign_in(client, monkeypatch, STRANGER)
    assert recipe(client, "Later")["hidden_reason"] == moderation.UNCHECKED


def test_reports_reach_the_admin(client, monkeypatch):
    made = recipe(client)
    add_kid(client)
    sign_in(client, KID)
    for reason in ("rude", "very rude"):
        assert client.post(f"/api/recipes/{made['id']}/report", json={"reason": reason}).status_code == 204
    assert client.get("/api/admin/moderation").status_code == 403
    sign_in(client, ADMIN)
    queue = client.get("/api/admin/moderation").json()["recipes"]
    assert [(r["by"], r["reason"]) for r in queue[0]["reports"]] == [("Kid", "very rude")]
    client.post(f"/api/admin/moderation/recipes/{made['id']}/approve")
    assert client.get("/api/admin/moderation").json()["recipes"] == []


def test_new_ingredient_names(client):
    add_kid(client)
    sign_in(client, KID)
    assert client.post("/api/ingredients", json={"name": "shit sauce", "force": True}).status_code == 422
    assert client.post("/api/ingredients", json={"name": "zorblax root", "force": True}).status_code == 201
    sign_in(client, ADMIN)
    added = client.get("/api/admin/moderation").json()["ingredients"]
    assert [(i["name"], i["added_by"]) for i in added] == [("zorblax root", "Kid")]
    client.post(f"/api/admin/moderation/ingredients/{added[0]['id']}/ok")
    assert client.get("/api/admin/moderation").json()["ingredients"] == []


def test_banning_hides_everything_and_sticks(client, monkeypatch):
    add_kid(client)
    google_sign_in(client, monkeypatch, STRANGER)
    user_id, made = me(client)["id"], recipe(client)
    sign_in(client, ADMIN)
    assert client.delete(f"/api/users/{user_id}").status_code == 400
    client.patch(f"/api/users/{user_id}", json={"is_active": False})
    sign_in(client, KID)
    assert titles(client) == []
    assert google_sign_in(client, monkeypatch, STRANGER) == "/?signin=banned"
    assert google_sign_in(client, monkeypatch, STRANGER, sub="g-2") == "/?signin=banned"
    sign_in(client, ADMIN)
    client.patch(f"/api/users/{user_id}", json={"is_active": True})
    sign_in(client, KID)
    assert titles(client) == ["Toast"]
    sign_in(client, ADMIN)
    assert client.post(f"/api/admin/moderation/users/{user_id}/delete-recipes").status_code == 204
    assert titles(client) == []
    assert client.get(f"/api/admin/recipes/{made['id']}/versions").status_code == 200  # still restorable


def test_purge_erases_only_their_things(client, monkeypatch):
    keep = make_recipe(client, "Mine", ["egg"], tags=["shared"])
    upload(client, keep["id"])
    google_sign_in(client, monkeypatch, STRANGER)
    theirs = recipe(client, "Theirs", tags=["shared", "spam"],
                    lines=[{"ingredient_id": ingredient_id(client, "egg")}])
    upload(client, theirs["id"])
    with session_factory() as db:
        user = db.scalar(select(User).where(User.email == STRANGER["email"]))
        assert purge(db, user) == (1, 1)
        db.commit()
    with session_factory() as db:
        assert set(db.scalars(select(RecipeVersion.recipe_id))) == {keep["id"]}
        assert set(db.scalars(select(RecipePhoto.recipe_id))) == {keep["id"]}
        # the protection is back on
        with pytest.raises(Exception, match="append-only"):
            db.query(RecipeVersion).delete()
    assert client.get("/api/auth/me").status_code == 401
    assert google_sign_in(client, monkeypatch, STRANGER) == "/?signin=banned"
    sign_in(client, ADMIN)
    assert titles(client) == ["Mine"]
    assert [t["name"] for t in client.get("/api/tags").json()] == ["shared"]


def test_google_is_off_without_credentials(settings):
    with TestClient(create_app(replace(settings, google_client_id=""))) as c:
        assert c.get("/api/auth/google/start", follow_redirects=False).status_code == 404
