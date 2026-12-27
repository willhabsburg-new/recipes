"""Turn the database of the earlier, SQLite version of the app into an export file."""

import sqlite3
from pathlib import Path

from . import archive


def _utc(stamp: str) -> str:
    return stamp.replace(" ", "T") + "+00:00"  # stored as UTC without saying so


def convert(source: Path) -> tuple[bytes, int, list[str]]:
    """Returns the export file, how many recipes it holds, and anything left out."""
    if not source.is_file():
        raise FileNotFoundError(f"No database at {source}")
    db = sqlite3.connect(f"{source.resolve().as_uri()}?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    warnings: list[str] = []
    try:
        aliases: dict[int, list[str]] = {}
        for row in db.execute("SELECT ingredient_id, alias FROM ingredient_aliases ORDER BY alias"):
            aliases.setdefault(row["ingredient_id"], []).append(row["alias"])
        ingredients = {
            row["id"]: {"name": row["display_name"], "category": row["category"], "staple": bool(row["is_staple"]),
                        "aliases": aliases.get(row["id"], [])}
            for row in db.execute("SELECT * FROM ingredients ORDER BY display_name")
        }
        recipes, photos = [], {}
        for r in db.execute("SELECT r.*, u.email FROM recipes r LEFT JOIN users u ON u.id = r.created_by "
                            "ORDER BY r.id"):
            photo = None
            if r["photo_path"]:
                path = source.parent / "photos" / Path(r["photo_path"]).name
                if path.is_file():
                    photo = f"photos/{path.name}"
                    photos[photo] = path.read_bytes()
                else:
                    warnings.append(f"“{r['title']}”: its photo file is missing ({path})")
            recipes.append({
                **{k: r[k] for k in ("title", "description", "instructions", "servings", "prep_minutes",
                                     "cook_minutes", "source_url")},
                "owner": r["email"], "created_at": _utc(r["created_at"]), "updated_at": _utc(r["updated_at"]),
                "photo": photo,
                "tags": [t["name"] for t in db.execute(
                    "SELECT t.name FROM tags t JOIN recipe_tags rt ON rt.tag_id = t.id "
                    "WHERE rt.recipe_id = ? ORDER BY t.name", (r["id"],))],
                "lines": [
                    {"ingredient": ingredients[ln["ingredient_id"]]["name"], "quantity": ln["quantity"],
                     "unit": ln["unit"], "note": ln["note"], "optional": bool(ln["optional"])}
                    for ln in db.execute("SELECT * FROM recipe_ingredients WHERE recipe_id = ? ORDER BY position",
                                         (r["id"],))
                ],
            })
    finally:
        db.close()
    return archive.write(list(ingredients.values()), recipes, photos), len(recipes), warnings
