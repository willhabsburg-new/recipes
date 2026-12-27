"""The export file: a zip holding recipes.json and the photos. Ingredients are named rather
than numbered, so it can be read into any database.

No accounts, passwords, deleted recipes or old versions; database backups cover those.
Only the standard library and the starter ingredient list are used here, so the converter
for the old SQLite database can share it.
"""

import csv
import io
import json
import zipfile
from datetime import UTC, datetime
from pathlib import Path

from ..seed.seed import SEED_CSV
from .normalize import normalize_name

FORMAT = "wills-recipes"
VERSION = 1
MANIFEST = "recipes.json"


def _seed_names() -> tuple[set[str], set[str]]:
    names, aliases = set(), set()
    with SEED_CSV.open(newline="") as f:
        for row in csv.DictReader(f):
            names.add(normalize_name(row["name"]))
            aliases.update(normalize_name(a) for a in (row.get("aliases") or "").split(";") if a.strip())
    return names, aliases


def worth_keeping(ingredients: list[dict], recipes: list[dict]) -> list[dict]:
    """The ingredients an importer needs: those the recipes use, and any you added or taught
    another spelling. The rest of the starter list is already everywhere."""
    names, aliases = _seed_names()
    used = {line["ingredient"] for r in recipes for line in r["lines"]}
    return [i for i in ingredients
            if i["name"] in used or normalize_name(i["name"]) not in names
            or any(a not in aliases for a in i["aliases"])]


def write(ingredients: list[dict], recipes: list[dict], photos: dict[str, bytes]) -> bytes:
    manifest = {"format": FORMAT, "version": VERSION, "exported_at": datetime.now(UTC).isoformat(),
                "ingredients": worth_keeping(ingredients, recipes), "recipes": recipes}
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr(MANIFEST, json.dumps(manifest, indent=1, ensure_ascii=False), zipfile.ZIP_DEFLATED)
        for name, data in photos.items():
            z.writestr(name, data)  # pictures are already compressed
    return out.getvalue()


def save(path: Path, data: bytes) -> None:
    path.write_bytes(data)
    path.chmod(0o600)
