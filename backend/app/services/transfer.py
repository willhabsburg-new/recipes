"""Export every recipe, or add the recipes from an export file.

Importing only ever adds. A recipe that's already here is skipped, so a file can be imported
twice without harm. The file is checked as carefully as anything typed in.
"""

import json
import zipfile
from datetime import datetime
from typing import BinaryIO

from fastapi import HTTPException, status
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload, undefer
from sqlalchemy.orm.attributes import flag_modified

from ..models import Ingredient, IngredientAlias, Recipe, RecipeIngredient, RecipePhoto, User
from ..schemas import ImportReport, RecipeIn
from ..seed.units import CATEGORIES, UNITS
from . import archive, photos, versions
from .matcher import matcher
from .normalize import clean_display, normalize_name

MAX_MANIFEST_BYTES = 10 * 1024 * 1024
MAX_PHOTO_BYTES = 15 * 1024 * 1024
MAX_RECIPES = 2000
_EXTENSIONS = {"image/webp": "webp", "image/jpeg": "jpg", "image/png": "png", "image/gif": "gif"}


def export(db: Session) -> bytes:
    ingredients = db.scalars(select(Ingredient).options(selectinload(Ingredient.aliases))
                             .order_by(Ingredient.display_name)).all()
    recipes, pictures = [], {}
    emails = dict(db.execute(select(User.id, User.email)).all())
    stmt = (select(Recipe).where(Recipe.deleted_at.is_(None), Recipe.hidden_at.is_(None)).order_by(Recipe.id)
            .options(selectinload(Recipe.lines).selectinload(RecipeIngredient.ingredient), selectinload(Recipe.tags)))
    for r in db.scalars(stmt):
        photo = None
        if r.photo_id:
            stored = db.get(RecipePhoto, r.photo_id, options=[undefer(RecipePhoto.data)])
            photo = f"photos/{stored.id}.{_EXTENSIONS.get(stored.content_type, 'bin')}"
            pictures[photo] = stored.data
        recipes.append({
            **{f: getattr(r, f) for f in versions.FIELDS},
            "owner": emails.get(r.created_by), "created_at": r.created_at.isoformat(),
            "updated_at": r.updated_at.isoformat(), "photo": photo, "tags": [t.name for t in r.tags],
            "lines": [{"ingredient": ln.ingredient.display_name, "quantity": ln.quantity, "unit": ln.unit,
                       "note": ln.note, "optional": ln.optional} for ln in r.lines],
        })
    return archive.write(
        [{"name": i.display_name, "category": i.category, "staple": i.is_staple,
          "aliases": [a.alias for a in i.aliases]} for i in ingredients],
        recipes, pictures,
    )


class _Ingredient(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    category: str | None = None
    staple: bool = False
    aliases: list[str] = Field(default=[], max_length=100)


class _Line(BaseModel):
    ingredient: str = Field(min_length=1, max_length=120)
    quantity: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    unit: str | None = Field(default=None, max_length=40)
    note: str = Field(default="", max_length=200)
    optional: bool = False


class _Extras(BaseModel):
    owner: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
    photo: str | None = None
    lines: list[_Line] = Field(default=[], max_length=100)


class _Manifest(BaseModel):
    format: str
    version: int
    ingredients: list[_Ingredient] = Field(default=[], max_length=10000)
    recipes: list[dict] = Field(default=[], max_length=MAX_RECIPES)


def _bad(detail: str) -> HTTPException:
    return HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail)


def _read(z: zipfile.ZipFile, name: str, limit: int) -> bytes | None:
    try:
        info = z.getinfo(name)
    except KeyError:
        return None
    if info.file_size > limit:
        raise _bad(f"{name} in that file is too large")
    return z.read(info)


class _Ingredients:
    """Finds ingredients by name or other spelling, adding the ones that aren't known."""

    def __init__(self, db: Session, report: ImportReport) -> None:
        self.db, self.report = db, report
        self.ids = dict(db.execute(select(Ingredient.canonical_name, Ingredient.id)).all())
        self.ids |= dict(db.execute(select(IngredientAlias.alias, IngredientAlias.ingredient_id)).all())

    def find_or_add(self, name: str, category: str | None = None, staple: bool = False) -> int:
        canonical = normalize_name(name)
        display = clean_display(name)
        if not canonical or max(len(canonical), len(display)) > 120:
            raise ValueError(f"not a usable ingredient name: {name[:50]!r}")
        if canonical not in self.ids:
            ingredient = Ingredient(canonical_name=canonical, display_name=display, is_staple=staple,
                                    category=category if category in CATEGORIES else None)
            self.db.add(ingredient)
            self.db.flush()
            self.ids[canonical] = ingredient.id
            self.report.new_ingredients.append(display)
        return self.ids[canonical]

    def add_aliases(self, ingredient_id: int, aliases: list[str]) -> None:
        for alias in map(normalize_name, aliases):
            if alias and len(alias) <= 120 and alias not in self.ids:
                self.db.add(IngredientAlias(alias=alias, ingredient_id=ingredient_id))
                self.ids[alias] = ingredient_id


def _key(title: str, instructions: str) -> tuple[str, str]:
    return title.strip().lower(), " ".join(instructions.split())


def _add(db: Session, raw: dict, z: zipfile.ZipFile, known: _Ingredients, owners: dict[str, int],
         present: set, actor: User, report: ImportReport) -> None:
    try:
        extras = _Extras.model_validate(raw)
        # the same limits as the editor
        body = RecipeIn.model_validate({k: v for k, v in raw.items() if k != "lines" and v is not None})
    except ValidationError as e:
        error = e.errors()[0]
        report.skipped.append(f"{str(raw.get('title'))[:80]}: {'.'.join(map(str, error['loc']))}: {error['msg']}")
        return
    title = body.title.strip()
    if _key(title, body.instructions) in present:
        report.skipped.append(f"{title}: already here")
        return
    present.add(_key(title, body.instructions))

    lines = []
    for i, ln in enumerate(extras.lines):
        unit, note = ln.unit or None, ln.note.strip()
        if unit and unit not in UNITS:
            unit, note = None, f"{unit} {note}".strip()[:200]
        lines.append(RecipeIngredient(ingredient_id=known.find_or_add(ln.ingredient), quantity=ln.quantity,
                                      unit=unit, note=note, optional=ln.optional, position=i))

    recipe = Recipe(created_by=owners.get((extras.owner or "").strip().lower(), actor.id), lines=lines,
                    **{f: getattr(body, f) for f in versions.FIELDS})
    recipe.title = title
    if extras.created_at:
        recipe.created_at = extras.created_at
    if extras.updated_at:
        recipe.updated_at = extras.updated_at
    versions.set_tags(db, recipe, body.tags)
    db.add(recipe)
    db.flush()

    if extras.photo:
        data = _read(z, extras.photo, MAX_PHOTO_BYTES)
        try:
            if data is None:
                raise _bad("missing from the file")
            recipe.photo_id = photos.store(db, recipe.id, data, actor, quota=False)
            flag_modified(recipe, "updated_at")  # keep the original date
        except HTTPException as e:
            report.warnings.append(f"{title}: photo left out ({e.detail})")
    versions.record(db, recipe.id, "import", actor)
    report.added.append(title)


def import_archive(db: Session, file: BinaryIO, actor: User, *, dry_run: bool) -> ImportReport:
    """All or nothing. A dry run does the whole import and then undoes it."""
    report = ImportReport(added=[], skipped=[], new_ingredients=[], warnings=[], dry_run=dry_run)
    try:
        with zipfile.ZipFile(file) as z:
            data = _read(z, archive.MANIFEST, MAX_MANIFEST_BYTES)
            if data is None:
                raise _bad("That isn't a recipe export file")
            manifest = _Manifest.model_validate(json.loads(data))
            if manifest.format != archive.FORMAT or manifest.version != archive.VERSION:
                raise _bad("That export file is from a different version of the app")

            known = _Ingredients(db, report)
            for item in manifest.ingredients:
                known.add_aliases(known.find_or_add(item.name, item.category, item.staple), item.aliases)
            owners = dict(db.execute(select(func.lower(User.email), User.id)).all())
            present = {_key(t, i) for t, i in db.execute(
                select(Recipe.title, Recipe.instructions).where(Recipe.deleted_at.is_(None)))}
            for raw in manifest.recipes:
                _add(db, raw, z, known, owners, present, actor, report)
        if dry_run:
            db.rollback()
        else:
            db.commit()
    except (zipfile.BadZipFile, json.JSONDecodeError, ValueError, NotImplementedError, RuntimeError):
        # RuntimeError and NotImplementedError: encrypted or oddly compressed entries
        db.rollback()
        raise _bad("That isn't a readable recipe export file") from None
    finally:
        matcher.invalidate()
    return report
