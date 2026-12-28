"""Thumbs, comments, and the order of the recipe list."""

from conftest import ADMIN, KID, sign_in
from sqlalchemy import func, select

from app.db import session_factory
from app.models import Comment, Favorite, Rating, User
from app.services.purge import purge

AUNT = {"name": "Aunt", "email": "aunt@home", "password": "auntpassword1"}


def add(client, who: dict) -> int:
    r = client.post("/api/users", json=who)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def recipe(client, title: str) -> int:
    r = client.post("/api/recipes", json={"title": title, "lines": []})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def rate(client, recipe_id: int, value: int) -> dict:
    r = client.put(f"/api/recipes/{recipe_id}/rating", json={"value": value})
    assert r.status_code == 200, r.text
    return r.json()


def comment(client, recipe_id: int, body: str) -> dict:
    r = client.post(f"/api/recipes/{recipe_id}/comments", json={"body": body})
    assert r.status_code == 201, r.text
    return r.json()["comments"][-1]


def listed(client, **params) -> list[str]:
    return [r["title"] for r in client.get("/api/recipes", params=params).json()]


def one(client, recipe_id: int) -> dict:
    return client.get(f"/api/recipes/{recipe_id}").json()


def test_one_thumb_each_with_names(client):
    add(client, KID)
    add(client, AUNT)
    toast = recipe(client, "Toast")
    rate(client, toast, 1)
    rate(client, toast, 1)  # again changes nothing
    assert one(client, toast)["likes"] == 1

    sign_in(client, KID)
    rate(client, toast, 1)
    sign_in(client, AUNT)
    seen = rate(client, toast, -1)
    assert (seen["my_rating"], seen["liked_by"], seen["disliked_by"]) == (-1, ["Kid", "Admin"], [])
    got = one(client, toast)
    assert (got["likes"], got["dislikes"], got["my_rating"], got["liked_by"]) == (2, 1, -1, ["Kid", "Admin"])

    assert rate(client, toast, 1)["my_rating"] == 1  # changed their mind
    assert rate(client, toast, 0)["my_rating"] == 0  # took it back
    assert (one(client, toast)["likes"], one(client, toast)["dislikes"]) == (2, 0)
    assert client.put(f"/api/recipes/{toast}/rating", json={"value": 5}).status_code == 422
    assert "@" not in client.get(f"/api/recipes/{toast}/reviews").text


def test_most_liked_first_and_mine_first(client):
    add(client, KID)
    add(client, AUNT)
    apple, bread = recipe(client, "Apple"), recipe(client, "Bread")
    cake = recipe(client, "Cake")
    sign_in(client, KID)
    dal = recipe(client, "Dal")
    recipe(client, "Eggs")
    for who, liked in ((KID, [cake, bread]), (AUNT, [cake, dal])):
        sign_in(client, who)
        for recipe_id in liked:
            rate(client, recipe_id, 1)
    rate(client, apple, -1)  # thumbs-down don't move it

    sign_in(client, KID)
    assert listed(client) == ["Cake", "Bread", "Dal", "Apple", "Eggs"]
    assert listed(client, mine_first=True) == ["Dal", "Eggs", "Cake", "Bread", "Apple"]
    assert listed(client, sort="title", mine_first=True) == ["Dal", "Eggs", "Apple", "Bread", "Cake"]
    assert listed(client, sort="title") == ["Apple", "Bread", "Cake", "Dal", "Eggs"]


def test_comments_belong_to_their_writer(client):
    add(client, KID)
    add(client, AUNT)
    toast = recipe(client, "Toast")
    sign_in(client, KID)
    mine = comment(client, toast, "  Yum  ")
    assert (mine["by"], mine["body"], mine["mine"], mine["can_delete"]) == ("Kid", "Yum", True, True)
    assert client.post(f"/api/recipes/{toast}/comments", json={"body": "   "}).status_code == 422
    assert client.post(f"/api/recipes/{toast}/comments", json={"body": "x" * 1001}).status_code == 422

    sign_in(client, AUNT)
    assert client.get(f"/api/recipes/{toast}/reviews").json()["comments"][0]["can_delete"] is False
    assert client.delete(f"/api/comments/{mine['id']}").status_code == 404
    assert one(client, toast)["comments"] == 1
    sign_in(client, ADMIN)
    assert client.delete(f"/api/comments/{mine['id']}").status_code == 204
    assert one(client, toast)["comments"] == 0


def test_rude_and_reported_comments_reach_the_admin(client):
    add(client, KID)
    add(client, AUNT)
    toast = recipe(client, "Toast")
    sign_in(client, KID)
    rude = comment(client, toast, "shit recipe")
    fine = comment(client, toast, "Too salty")
    assert rude["hidden"] and "language" in rude["hidden_reason"]

    sign_in(client, AUNT)
    assert [c["body"] for c in client.get(f"/api/recipes/{toast}/reviews").json()["comments"]] == ["Too salty"]
    assert one(client, toast)["comments"] == 1
    assert client.post(f"/api/comments/{rude['id']}/report").status_code == 404
    for _ in range(2):
        assert client.post(f"/api/comments/{fine['id']}/report").status_code == 204

    sign_in(client, ADMIN)
    queue = {c["body"]: c for c in client.get("/api/admin/moderation").json()["comments"]}
    assert queue["Too salty"]["reported_by"] == ["Aunt"] and queue["shit recipe"]["by"] == "Kid"
    for c in (rude, fine):
        assert client.post(f"/api/admin/moderation/comments/{c['id']}/approve").status_code == 204
    assert client.get("/api/admin/moderation").json()["comments"] == []
    assert one(client, toast)["comments"] == 2


def test_hidden_and_deleted_recipes_take_no_reviews(client):
    add(client, KID)
    toast = recipe(client, "Toast")
    assert client.post(f"/api/admin/moderation/recipes/{toast}/hide").status_code == 204
    sign_in(client, KID)
    for call in (client.get(f"/api/recipes/{toast}/reviews"),
                 client.put(f"/api/recipes/{toast}/rating", json={"value": 1}),
                 client.post(f"/api/recipes/{toast}/comments", json={"body": "hi"})):
        assert call.status_code == 404
    sign_in(client, ADMIN)
    client.delete(f"/api/recipes/{toast}")
    assert client.put(f"/api/recipes/{toast}/rating", json={"value": 1}).status_code == 404


def test_banning_and_purging_remove_a_persons_reviews(client):
    kid = add(client, KID)
    toast = recipe(client, "Toast")
    sign_in(client, KID)
    rate(client, toast, 1)
    comment(client, toast, "Yum")
    assert client.put(f"/api/recipes/{toast}/favorite").status_code == 204

    sign_in(client, ADMIN)
    client.patch(f"/api/users/{kid}", json={"is_active": False})
    got = one(client, toast)
    assert (got["likes"], got["comments"], got["liked_by"]) == (0, 0, [])
    assert client.get(f"/api/recipes/{toast}/reviews").json()["comments"] == []
    client.patch(f"/api/users/{kid}", json={"is_active": True})
    assert (one(client, toast)["likes"], one(client, toast)["comments"]) == (1, 1)

    with session_factory() as db:
        purge(db, db.get(User, kid))
        db.commit()
    with session_factory() as db:
        for model in (Rating, Favorite, Comment):
            assert db.scalar(select(func.count()).select_from(model)) == 0


def test_favorites_come_first_then_the_most_liked(client):
    add(client, KID)
    recipe(client, "Apple")
    bread, cake = recipe(client, "Bread"), recipe(client, "Cake")
    rate(client, cake, 1)
    sign_in(client, KID)
    dal = recipe(client, "Dal")
    for _ in range(2):  # saving twice is fine
        assert client.put(f"/api/recipes/{bread}/favorite").status_code == 204

    assert listed(client) == ["Bread", "Cake", "Apple", "Dal"]
    assert listed(client, favorites_first=False) == ["Cake", "Apple", "Bread", "Dal"]
    assert listed(client, mine_first=True) == ["Dal", "Bread", "Cake", "Apple"]
    assert listed(client, sort="title") == ["Bread", "Apple", "Cake", "Dal"]
    assert one(client, bread)["favorite"] and not one(client, cake)["favorite"]
    assert one(client, dal)["favorite"] is False

    sign_in(client, ADMIN)  # nobody else's business
    assert listed(client) == ["Cake", "Apple", "Bread", "Dal"]
    assert not one(client, bread)["favorite"]

    sign_in(client, KID)
    for _ in range(2):
        assert client.delete(f"/api/recipes/{bread}/favorite").status_code == 204
    assert listed(client) == ["Cake", "Apple", "Bread", "Dal"]
