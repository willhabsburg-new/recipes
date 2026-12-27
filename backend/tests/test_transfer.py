import io
import json
import sqlite3
import zipfile
from datetime import UTC, datetime

from conftest import ADMIN, KID, ingredient_id, make_recipe, sign_in
from test_recipes import picture

from app.services import sqlite_export


def upload(client, data: bytes, dry_run=False):
    return client.post("/api/admin/import", params={"dry_run": dry_run},
                       files={"file": ("r.zip", data, "application/zip")})


def archive_of(recipes, ingredients=()) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("recipes.json", json.dumps(
            {"format": "wills-recipes", "version": 1, "recipes": recipes, "ingredients": list(ingredients)}))
    return out.getvalue()


def titles(client):
    return [r["title"] for r in client.get("/api/recipes").json()]


def test_export_then_import(client):
    client.post("/api/ingredients", json={"name": "moon cheese", "force": True})
    recipe = make_recipe(client, "Lunar toast", ["bread", "moon cheese"], tags=["snack"])
    client.post(f"/api/recipes/{recipe['id']}/photo", files={"file": ("p.png", picture(), "image/png")})
    make_recipe(client, "Gone", ["egg"])
    client.delete(f"/api/recipes/{recipe['id'] + 1}")
    exported = client.get("/api/admin/export")
    assert exported.headers["content-type"] == "application/zip"
    before = client.get(f"/api/recipes/{recipe['id']}").json()

    assert upload(client, exported.content).json()["skipped"] == ["Lunar toast: already here"]

    client.delete(f"/api/recipes/{recipe['id']}")
    client.delete(f"/api/ingredients/{ingredient_id(client, 'shallot')}")
    preview = upload(client, exported.content, dry_run=True).json()
    assert preview["added"] == ["Lunar toast"] and titles(client) == []

    report = upload(client, exported.content).json()
    assert report["added"] == ["Lunar toast"] and report["warnings"] == []
    after = client.get(f"/api/recipes/{client.get('/api/recipes').json()[0]['id']}").json()
    assert after["tags"] == ["snack"] and after["updated_at"] == before["updated_at"]
    assert [ln["ingredient"]["name"] for ln in after["lines"]] == ["bread", "moon cheese"]
    assert client.get(after["photo_url"]).status_code == 200
    assert client.get(f"/api/admin/recipes/{after['id']}/versions").json()[0]["action"] == "import"


def test_import_adds_unknown_ingredients_and_checks_each_recipe(client):
    data = archive_of(
        [{"title": "Good", "lines": [{"ingredient": "star fruit glaze", "unit": "bucket", "note": "warm"}]},
         {"title": "Bad link", "source_url": "javascript:alert(1)"}],
        [{"name": "star fruit glaze", "aliases": ["sfg"]}])
    preview = upload(client, data, dry_run=True).json()
    assert preview["new_ingredients"] == ["star fruit glaze"]
    assert client.get("/api/ingredients/check", params={"name": "sfg"}).json()["exact"] is None

    report = upload(client, data).json()
    assert report["added"] == ["Good"] and report["skipped"][0].startswith("Bad link: source_url")
    assert client.get("/api/ingredients/check", params={"name": "sfg"}).json()["exact"]
    line = client.get(f"/api/recipes/{client.get('/api/recipes').json()[0]['id']}").json()["lines"][0]
    assert (line["unit"], line["note"]) == (None, "bucket warm")


def test_import_rejects_other_files_and_other_people(client):
    for junk in (b"not a zip", archive_of([]).replace(b"wills-recipes", b"other-recipes")):
        assert upload(client, junk).status_code == 422
    client.post("/api/users", json=KID)
    sign_in(client, KID)
    assert client.get("/api/admin/export").status_code == 403
    assert upload(client, archive_of([])).status_code == 403


def test_the_old_sqlite_database_converts_and_imports(client, tmp_path):
    old = tmp_path / "recipes.db"
    db = sqlite3.connect(old)
    db.executescript("""
        CREATE TABLE users (id INTEGER PRIMARY KEY, email TEXT);
        CREATE TABLE ingredients (id INTEGER PRIMARY KEY, display_name TEXT, category TEXT, is_staple INTEGER);
        CREATE TABLE ingredient_aliases (ingredient_id INTEGER, alias TEXT);
        CREATE TABLE tags (id INTEGER PRIMARY KEY, name TEXT);
        CREATE TABLE recipe_tags (recipe_id INTEGER, tag_id INTEGER);
        CREATE TABLE recipes (id INTEGER PRIMARY KEY, title TEXT, description TEXT, instructions TEXT,
            servings INTEGER, prep_minutes INTEGER, cook_minutes INTEGER, source_url TEXT, photo_path TEXT,
            created_by INTEGER, created_at TEXT, updated_at TEXT);
        CREATE TABLE recipe_ingredients (recipe_id INTEGER, ingredient_id INTEGER, quantity REAL, unit TEXT,
            note TEXT, optional INTEGER, position INTEGER);
    """)
    db.execute("INSERT INTO users VALUES (1, ?)", (ADMIN["email"],))
    db.execute("INSERT INTO ingredients VALUES (1, 'egg', 'dairy', 0)")
    db.execute("INSERT INTO recipes VALUES (1,'Omelette','','Beat.',2,NULL,NULL,NULL,'a.png',1,"
               "'2026-01-02 03:04:05.000000','2026-01-02 03:04:05.000000')")
    db.execute("INSERT INTO recipes VALUES (2,'No photo','','',NULL,NULL,NULL,NULL,'gone.jpg',1,"
               "'2026-01-02 03:04:05','2026-01-02 03:04:05')")
    db.execute("INSERT INTO recipe_ingredients VALUES (1, 1, 2, NULL, '', 0, 0)")
    db.commit()
    db.close()
    (tmp_path / "photos").mkdir()
    (tmp_path / "photos" / "a.png").write_bytes(picture())

    data, count, warnings = sqlite_export.convert(old)
    assert count == 2 and len(warnings) == 1 and "No photo" in warnings[0]
    assert upload(client, data).json()["added"] == ["Omelette", "No photo"]
    omelette = next(r for r in client.get("/api/recipes").json() if r["title"] == "Omelette")
    assert omelette["photo_url"]
    assert datetime.fromisoformat(omelette["updated_at"]) == datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)
