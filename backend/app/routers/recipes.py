import re
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, Response, UploadFile, status
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload, undefer

from ..auth import current_user, has_admin_powers
from ..config import Settings, app_settings
from ..db import get_db
from ..models import Ingredient, Recipe, RecipeIngredient, RecipePhoto, RecipeVersion, Tag, User, recipe_tags, utcnow
from ..schemas import PhotoUrlIn, RecipeIn, RecipeOut, RecipeSummary, TagOut
from ..seed.units import UNITS
from ..services import fts, photos, versions
from ..services.importer.fetch import FetchError, fetch

router = APIRouter(tags=["recipes"], dependencies=[Depends(current_user)])

MAX_PHOTO_BYTES = 15 * 1024 * 1024
_PHOTO_ID = re.compile(r"^[0-9a-f-]{36}$")
# every save keeps a copy in the history, so limit how fast one person can fill the database
MAX_SAVES_PER_HOUR = 120


def _total(r: Recipe) -> int | None:
    if r.prep_minutes is None and r.cook_minutes is None:
        return None
    return (r.prep_minutes or 0) + (r.cook_minutes or 0)


def summary(r: Recipe) -> RecipeSummary:
    return RecipeSummary(
        id=r.id, title=r.title, description=r.description, servings=r.servings, total_minutes=_total(r),
        photo_url=f"/api/photos/{r.photo_id}" if r.photo_id else None,
        tags=[t.name for t in r.tags], ingredient_count=len({ln.ingredient_id for ln in r.lines}),
        updated_at=r.updated_at,
    )


def _can_edit(r: Recipe, user: User, settings: Settings) -> bool:
    return r.created_by == user.id or has_admin_powers(user, settings)


def detail(r: Recipe, user: User, settings: Settings) -> RecipeOut:
    return RecipeOut(
        **summary(r).model_dump(), instructions=r.instructions, prep_minutes=r.prep_minutes,
        cook_minutes=r.cook_minutes, source_url=r.source_url,
        created_by=r.author.name if r.author else None, lines=r.lines, can_edit=_can_edit(r, user, settings),
    )


def _editable(db: Session, recipe_id: int, user: User, settings: Settings) -> Recipe:
    """The recipe, locked for writing, if this person may change it."""
    recipe = versions.load(db, recipe_id, lock=True)
    if not _can_edit(recipe, user, settings):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the person who added this recipe can change it")
    _check_rate(db, user, settings)
    return recipe


def _check_rate(db: Session, user: User, settings: Settings) -> None:
    if has_admin_powers(user, settings):
        return
    recent = db.scalar(select(func.count()).select_from(RecipeVersion).where(
        RecipeVersion.actor_id == user.id, RecipeVersion.at > utcnow() - timedelta(hours=1)))
    if recent >= MAX_SAVES_PER_HOUR:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many changes in an hour. Try again later.")


def _apply(db: Session, recipe: Recipe, body: RecipeIn) -> None:
    ids = {ln.ingredient_id for ln in body.lines}
    found = set(db.scalars(select(Ingredient.id).where(Ingredient.id.in_(ids))))
    if ids - found:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"Unknown ingredient ids: {sorted(ids - found)}")
    for ln in body.lines:
        if ln.unit and ln.unit not in UNITS:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"Unknown unit: {ln.unit}")

    for field in ("title", "description", "instructions", "servings", "prep_minutes", "cook_minutes", "source_url"):
        setattr(recipe, field, getattr(body, field))
    recipe.title = recipe.title.strip()
    recipe.updated_at = utcnow()  # line/tag-only edits don't touch the row, so onupdate won't fire
    versions.set_tags(db, recipe, body.tags)
    recipe.lines = [
        RecipeIngredient(ingredient_id=ln.ingredient_id, quantity=ln.quantity, unit=ln.unit or None,
                         note=ln.note.strip(), optional=ln.optional, position=i)
        for i, ln in enumerate(body.lines)
    ]


@router.get("/recipes", response_model=list[RecipeSummary])
def list_recipes(
    q: str | None = Query(None, max_length=200),
    tag: list[str] = Query([]),
    ingredient: list[int] = Query([]),
    sort: str = Query("title", pattern="^(title|recent)$"),
    db: Session = Depends(get_db),
):
    stmt = select(Recipe).options(selectinload(Recipe.tags), selectinload(Recipe.lines))
    stmt = stmt.where(Recipe.deleted_at.is_(None))
    if q and (match := fts.match_clause(q)) is not None:
        stmt = stmt.where(match)
    for name in tag:
        stmt = stmt.where(Recipe.tags.any(Tag.name == name.lower()))
    for ing_id in ingredient:
        stmt = stmt.where(Recipe.lines.any(RecipeIngredient.ingredient_id == ing_id))
    stmt = stmt.order_by(Recipe.updated_at.desc() if sort == "recent" else func.lower(Recipe.title))
    return [summary(r) for r in db.scalars(stmt)]


@router.get("/tags", response_model=list[TagOut])
def list_tags(db: Session = Depends(get_db)):
    rows = db.execute(
        select(Tag.id, Tag.name, func.count(recipe_tags.c.recipe_id))
        .join(recipe_tags, recipe_tags.c.tag_id == Tag.id)
        .join(Recipe, Recipe.id == recipe_tags.c.recipe_id).where(Recipe.deleted_at.is_(None))
        .group_by(Tag.id).order_by(Tag.name)
    )
    return [TagOut(id=i, name=n, count=c) for i, n, c in rows]


@router.get("/recipes/{recipe_id}", response_model=RecipeOut)
def get_recipe(recipe_id: int, user: User = Depends(current_user), db: Session = Depends(get_db),
               settings: Settings = Depends(app_settings)):
    return detail(versions.load(db, recipe_id), user, settings)


def _saved(db: Session, recipe_id: int, action: str, user: User, settings: Settings) -> RecipeOut:
    recipe = versions.record(db, recipe_id, action, user)
    db.commit()
    return detail(recipe, user, settings)


@router.post("/recipes", response_model=RecipeOut, status_code=201)
def create_recipe(body: RecipeIn, user: User = Depends(current_user), db: Session = Depends(get_db),
                  settings: Settings = Depends(app_settings)):
    _check_rate(db, user, settings)
    recipe = Recipe(created_by=user.id)
    _apply(db, recipe, body)
    db.add(recipe)
    db.flush()
    return _saved(db, recipe.id, "create", user, settings)


@router.put("/recipes/{recipe_id}", response_model=RecipeOut)
def update_recipe(recipe_id: int, body: RecipeIn, user: User = Depends(current_user), db: Session = Depends(get_db),
                  settings: Settings = Depends(app_settings)):
    _apply(db, _editable(db, recipe_id, user, settings), body)
    return _saved(db, recipe_id, "edit", user, settings)


@router.delete("/recipes/{recipe_id}", status_code=204)
def delete_recipe(recipe_id: int, user: User = Depends(current_user), db: Session = Depends(get_db),
                  settings: Settings = Depends(app_settings)):
    """Hides the recipe. It and its history are kept, so an admin can restore it."""
    _editable(db, recipe_id, user, settings).deleted_at = utcnow()
    _saved(db, recipe_id, "delete", user, settings)


def _set_photo(db: Session, recipe_id: int, data: bytes, user: User, settings: Settings) -> RecipeOut:
    if len(data) > MAX_PHOTO_BYTES:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "Photo is larger than 15 MB")
    recipe = _editable(db, recipe_id, user, settings)
    recipe.photo_id = photos.store(db, recipe_id, data, user)
    recipe.updated_at = utcnow()
    return _saved(db, recipe_id, "photo", user, settings)


@router.post("/recipes/{recipe_id}/photo", response_model=RecipeOut)
async def upload_photo(recipe_id: int, file: UploadFile, user: User = Depends(current_user),
                       db: Session = Depends(get_db), settings: Settings = Depends(app_settings)):
    data = await file.read(MAX_PHOTO_BYTES + 1)
    return await run_in_threadpool(_set_photo, db, recipe_id, data, user, settings)


@router.post("/recipes/{recipe_id}/photo-url", response_model=RecipeOut)
def photo_from_url(recipe_id: int, body: PhotoUrlIn, user: User = Depends(current_user),
                   db: Session = Depends(get_db), settings: Settings = Depends(app_settings)):
    """Download a photo from the web (e.g. the picture on an imported recipe page)."""
    _editable(db, recipe_id, user, settings)  # before making the server fetch anything
    db.rollback()  # don't hold the lock during the download
    try:
        data, _, _ = fetch(body.url, max_bytes=MAX_PHOTO_BYTES)
    except FetchError as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(e)) from None
    return _set_photo(db, recipe_id, data, user, settings)


@router.delete("/recipes/{recipe_id}/photo", response_model=RecipeOut)
def delete_photo(recipe_id: int, user: User = Depends(current_user), db: Session = Depends(get_db),
                 settings: Settings = Depends(app_settings)):
    recipe = _editable(db, recipe_id, user, settings)
    if not recipe.photo_id:
        return detail(recipe, user, settings)
    recipe.photo_id = None
    recipe.updated_at = utcnow()
    return _saved(db, recipe_id, "photo", user, settings)


@router.get("/photos/{photo_id}")
def get_photo(photo_id: str, user: User = Depends(current_user), db: Session = Depends(get_db),
              settings: Settings = Depends(app_settings)):
    photo = None
    if _PHOTO_ID.match(photo_id):
        stmt = select(RecipePhoto).where(RecipePhoto.id == photo_id).options(undefer(RecipePhoto.data))
        if not has_admin_powers(user, settings):  # replaced and deleted photos are history
            stmt = stmt.where(select(Recipe.id).where(Recipe.photo_id == photo_id, Recipe.deleted_at.is_(None))
                              .exists())
        photo = db.scalar(stmt)
    if not photo:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such photo")
    return Response(photo.data, media_type=photo.content_type,
                    headers={"Cache-Control": "private, max-age=31536000, immutable"})
