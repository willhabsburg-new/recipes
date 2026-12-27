"""Who may change what, and the history that protects recipes from misuse."""

from datetime import UTC, datetime, timedelta

import pytest
from conftest import ADMIN, KID, ingredient_id, make_recipe, sign_in
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from test_recipes import picture

from app.db import get_engine

OTHER = {"name": "Other", "email": "other@home", "password": "otherpassword1"}


@pytest.fixture
def family(client):
    """Signed in as admin; returns the two ordinary members' ids."""
    return {u["email"]: client.post("/api/users", json=u).json()["id"] for u in (KID, OTHER)}


def body(client, title="Toast", ingredient="bread") -> dict:
    return {"title": title, "lines": [{"ingredient_id": ingredient_id(client, ingredient)}]}


def test_only_the_owner_or_an_admin_can_change_a_recipe(client, family):
    sign_in(client, KID)
    recipe = make_recipe(client, "Toast", ["bread"])
    url = f"/api/recipes/{recipe['id']}"
    assert recipe["can_edit"] is True

    sign_in(client, OTHER)
    assert client.get(url).json()["can_edit"] is False
    assert client.put(url, json=body(client, "Ruined")).status_code == 403
    assert client.delete(url).status_code == 403
    assert client.post(url + "/photo", files={"file": ("p.png", picture(), "image/png")}).status_code == 403
    assert client.post(url + "/photo-url", json={"url": "https://example.com/p.png"}).status_code == 403
    assert client.delete(url + "/photo").status_code == 403
    assert client.get(url).json()["title"] == "Toast"

    sign_in(client, ADMIN)
    assert client.put(url, json=body(client, "Better toast")).status_code == 200


def test_history_is_for_admins(client, family):
    sign_in(client, KID)
    recipe = make_recipe(client, "Toast", ["bread"])
    client.put(f"/api/recipes/{recipe['id']}", json=body(client, "Ruined"))
    for path in ("/api/admin/history", f"/api/admin/recipes/{recipe['id']}/versions",
                 f"/api/admin/recipes/{recipe['id']}/versions/1"):
        assert client.get(path).status_code == 403, path
    assert client.post(f"/api/admin/recipes/{recipe['id']}/versions/1/restore").status_code == 403
    assert client.post("/api/admin/rollback", json={"user_id": 1, "since": "2000-01-01T00:00:00Z"}).status_code == 403


def test_restore_an_old_version_and_a_deleted_recipe(client):
    recipe = make_recipe(client, "Toast", ["bread"], tags=["breakfast"])
    url, admin_url = f"/api/recipes/{recipe['id']}", f"/api/admin/recipes/{recipe['id']}/versions"
    first_photo = client.post(url + "/photo", files={"file": ("p.png", picture(), "image/png")}).json()["photo_url"]
    client.put(url, json=body(client, "Ruined", "egg"))
    client.delete(url + "/photo")
    client.delete(url)
    assert client.get(url).status_code == 404
    assert client.get("/api/recipes").json() == []
    assert client.get("/api/recipes", params={"q": "ruined"}).json() == []
    assert client.get("/api/tags").json() == []
    assert client.post("/api/search", json={"have": [ingredient_id(client, "egg")]}).json() == []

    history = client.get(admin_url).json()
    assert [v["action"] for v in history] == ["delete", "photo", "edit", "photo", "create"]
    assert {"title", "ingredients", "tags"} <= set(history[2]["changed"])
    assert client.get("/api/admin/history").json()[0]["deleted"] is True

    assert client.post(f"{admin_url}/2/restore").status_code == 204
    restored = client.get(url).json()
    assert restored["title"] == "Toast" and restored["tags"] == ["breakfast"]
    assert [ln["ingredient"]["name"] for ln in restored["lines"]] == ["bread"]
    assert restored["photo_url"] == first_photo
    assert client.get(first_photo).status_code == 200
    assert [r["title"] for r in client.get("/api/recipes", params={"q": "toast"}).json()] == ["Toast"]


def test_replaced_photos_are_admin_only(client, family):
    sign_in(client, KID)
    url = f"/api/recipes/{make_recipe(client, 'Toast', ['bread'])['id']}"
    old = client.post(url + "/photo", files={"file": ("p.png", picture(), "image/png")}).json()["photo_url"]
    new = client.post(url + "/photo", files={"file": ("p.png", picture(), "image/png")}).json()["photo_url"]
    assert client.get(old).status_code == 404
    assert client.get(new).status_code == 200
    sign_in(client, ADMIN)
    assert client.get(old).status_code == 200


def test_restore_after_the_ingredient_was_deleted(client):
    client.post("/api/ingredients", json={"name": "moon cheese", "force": True})
    recipe = make_recipe(client, "Lunar", ["moon cheese"])
    client.put(f"/api/recipes/{recipe['id']}", json=body(client, "Lunar", "egg"))
    gone = ingredient_id(client, "moon cheese")
    assert client.delete(f"/api/ingredients/{gone}").status_code == 204
    assert client.post(f"/api/admin/recipes/{recipe['id']}/versions/1/restore").status_code == 204
    lines = client.get(f"/api/recipes/{recipe['id']}").json()["lines"]
    assert [ln["ingredient"]["name"] for ln in lines] == ["moon cheese"]


def test_roll_back_everything_one_user_did(client, family):
    mine = make_recipe(client, "Admin soup", ["onion"])
    sign_in(client, KID)
    theirs = make_recipe(client, "Kid toast", ["bread"])

    since = datetime.now(UTC).isoformat()
    # the kid's account is taken over: it vandalises its own recipe and adds junk
    client.put(f"/api/recipes/{theirs['id']}", json=body(client, "SPAM"))
    client.put(f"/api/recipes/{theirs['id']}", json=body(client, "MORE SPAM"))
    junk = make_recipe(client, "Junk", ["egg"])

    sign_in(client, ADMIN)
    ask = {"user_id": family[KID["email"]], "since": since}
    plan = client.post("/api/admin/rollback", json=ask).json()
    assert [(p["recipe_id"], p["action"], p["to_version"]) for p in plan] == [
        (theirs["id"], "restore", 1), (junk["id"], "delete", None)]
    assert client.get(f"/api/recipes/{junk['id']}").status_code == 200  # only a preview so far

    client.post("/api/admin/rollback", json=ask | {"dry_run": False})
    assert sorted(r["title"] for r in client.get("/api/recipes").json()) == ["Admin soup", "Kid toast"]
    assert client.get(f"/api/recipes/{mine['id']}").status_code == 200
    assert client.post("/api/admin/rollback", json=ask).json() == []
    earlier = {"user_id": family[KID["email"]], "since": (datetime.now(UTC) + timedelta(hours=1)).isoformat()}
    assert client.post("/api/admin/rollback", json=earlier).json() == []


def test_merging_ingredients_is_recorded(client):
    recipe = make_recipe(client, "Onions", ["onion"])
    client.post(f"/api/ingredients/{ingredient_id(client, 'onion')}/merge",
                json={"into_id": ingredient_id(client, "shallot")})
    latest = client.get(f"/api/admin/recipes/{recipe['id']}/versions").json()[0]
    assert (latest["action"], latest["changed"]) == ("merge", ["ingredients"])


@pytest.mark.parametrize("statement", [
    "UPDATE recipe_versions SET actor_name = 'x'", "DELETE FROM recipe_versions", "TRUNCATE recipe_versions",
])
def test_the_database_refuses_to_rewrite_history(client, statement):
    make_recipe(client, "Toast", ["bread"])
    with pytest.raises(DBAPIError, match="append-only"), get_engine().begin() as conn:
        conn.execute(text(statement))
