"""Every state a recipe has been in. A version is written after each change, in the same
transaction, so the last good state is still there after a bad edit."""

from datetime import datetime

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from ..models import Ingredient, Recipe, RecipeIngredient, RecipeVersion, Tag, User, utcnow
from . import fts
from .matcher import matcher
from .normalize import clean_display, normalize_name

FIELDS = ("title", "description", "instructions", "servings", "prep_minutes", "cook_minutes", "source_url")


def load(db: Session, recipe_id: int, *, include_deleted: bool = False, lock: bool = False) -> Recipe:
    if lock:  # one writer at a time, so version numbers and contents stay in step
        db.execute(select(Recipe.id).where(Recipe.id == recipe_id).with_for_update())
    stmt = select(Recipe).where(Recipe.id == recipe_id).options(
        selectinload(Recipe.lines).selectinload(RecipeIngredient.ingredient),
        selectinload(Recipe.tags), selectinload(Recipe.author),
    ).execution_options(populate_existing=True)
    if not include_deleted:
        stmt = stmt.where(Recipe.deleted_at.is_(None))
    recipe = db.scalar(stmt)
    if not recipe:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such recipe")
    return recipe


def snapshot(recipe: Recipe) -> dict:
    return {
        **{f: getattr(recipe, f) for f in FIELDS},
        "tags": [t.name for t in recipe.tags],
        "lines": [
            {"ingredient_id": ln.ingredient_id, "name": ln.ingredient.display_name, "quantity": ln.quantity,
             "unit": ln.unit, "note": ln.note, "optional": ln.optional}
            for ln in recipe.lines
        ],
        "photo_id": recipe.photo_id,
        "deleted": recipe.deleted_at is not None,
    }


def record(db: Session, recipe_id: int, action: str, actor: User) -> Recipe:
    """Note the recipe's current state. Call after changing it, before committing."""
    db.flush()
    db.expire_all()
    recipe = load(db, recipe_id, include_deleted=True)
    fts.index_recipe(db, recipe)
    last = db.scalar(select(func.max(RecipeVersion.number)).where(RecipeVersion.recipe_id == recipe_id))
    db.add(RecipeVersion(recipe_id=recipe_id, number=(last or 0) + 1, action=action, actor_id=actor.id,
                         actor_name=actor.name, snapshot=snapshot(recipe)))
    db.flush()
    return recipe


def set_tags(db: Session, recipe: Recipe, names: list[str]) -> None:
    tags = []
    for name in names:
        tag = db.scalar(select(Tag).where(Tag.name == name))
        if not tag:
            tag = Tag(name=name)
            db.add(tag)
        tags.append(tag)
    recipe.tags = tags


def _ingredient_id(db: Session, line: dict) -> int:
    """The ingredient in an old version may since have been merged away or deleted."""
    if db.get(Ingredient, line["ingredient_id"]):
        return line["ingredient_id"]
    canonical = normalize_name(line["name"])
    matcher.invalidate()
    if known := matcher.exact(db, canonical):
        return known.id
    ingredient = Ingredient(canonical_name=canonical, display_name=clean_display(line["name"]))
    db.add(ingredient)
    db.flush()
    matcher.invalidate()
    return ingredient.id


def restore(db: Session, recipe_id: int, number: int, actor: User) -> Recipe:
    version = db.scalar(select(RecipeVersion).where(
        RecipeVersion.recipe_id == recipe_id, RecipeVersion.number == number))
    if not version:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such version")
    recipe = load(db, recipe_id, include_deleted=True, lock=True)
    data = version.snapshot
    for f in FIELDS:
        setattr(recipe, f, data[f])
    set_tags(db, recipe, data["tags"])
    recipe.lines = [
        RecipeIngredient(ingredient_id=_ingredient_id(db, ln), quantity=ln["quantity"], unit=ln["unit"],
                         note=ln["note"], optional=ln["optional"], position=i)
        for i, ln in enumerate(data["lines"])
    ]
    recipe.photo_id = data["photo_id"]
    recipe.deleted_at = utcnow() if data["deleted"] else None
    recipe.updated_at = utcnow()
    return record(db, recipe_id, "restore", actor)


def plan_rollback(db: Session, user_id: int, since: datetime) -> list[dict]:
    """For each recipe the user changed since then: the last version from before their first
    change in that time."""
    firsts = db.execute(
        select(RecipeVersion.recipe_id, func.min(RecipeVersion.number))
        .where(RecipeVersion.actor_id == user_id, RecipeVersion.at >= since)
        .group_by(RecipeVersion.recipe_id).order_by(RecipeVersion.recipe_id)
    ).all()
    plan = []
    for recipe_id, first in firsts:
        recipe = load(db, recipe_id, include_deleted=True)
        later = db.scalars(select(RecipeVersion.actor_name).where(
            RecipeVersion.recipe_id == recipe_id, RecipeVersion.number > first,
            RecipeVersion.actor_id != user_id).distinct()).all()
        before = db.scalar(select(RecipeVersion).where(
            RecipeVersion.recipe_id == recipe_id, RecipeVersion.number == first - 1))
        if before and snapshot(recipe) == before.snapshot:
            continue  # already back to how it was
        if not before and recipe.deleted_at:
            continue
        plan.append({"recipe_id": recipe_id, "title": (before.snapshot if before else snapshot(recipe))["title"],
                     "action": "restore" if before else "delete", "to_version": first - 1 if before else None,
                     "also_undoes": sorted(later)})
    return plan
