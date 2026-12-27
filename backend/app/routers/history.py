"""Old versions of recipes, for admins only. Under /api/admin so the app's offline cache
never holds on to them."""

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..auth import require_admin
from ..db import get_db
from ..models import Recipe, RecipeVersion, User, utcnow
from ..schemas import HistoryRecipe, RollbackIn, RollbackItem, VersionOut, VersionSummary
from ..services import versions

router = APIRouter(prefix="/admin", tags=["history"], dependencies=[Depends(require_admin)])

_COMPARED = (*versions.FIELDS, "tags", "lines", "photo_id", "deleted")
_LABELS = {"lines": "ingredients", "photo_id": "photo", "source_url": "source link",
           "prep_minutes": "prep time", "cook_minutes": "cook time"}


def _summary(v: RecipeVersion, before: RecipeVersion | None) -> dict:
    changed = [_LABELS.get(f, f) for f in _COMPARED if before and v.snapshot[f] != before.snapshot[f]]
    return {"number": v.number, "action": v.action, "actor_id": v.actor_id, "actor_name": v.actor_name,
            "at": v.at, "title": v.snapshot["title"], "changed": changed}


@router.get("/history", response_model=list[HistoryRecipe])
def recipes_with_history(db: Session = Depends(get_db)):
    """Every recipe, deleted ones included, most recently changed first."""
    latest = (select(RecipeVersion.recipe_id, func.max(RecipeVersion.number).label("number"))
              .group_by(RecipeVersion.recipe_id).subquery())
    rows = db.execute(
        select(Recipe, RecipeVersion, User.name)
        .join(latest, latest.c.recipe_id == Recipe.id)
        .join(RecipeVersion, (RecipeVersion.recipe_id == latest.c.recipe_id)
              & (RecipeVersion.number == latest.c.number))
        .outerjoin(User, User.id == Recipe.created_by)
        .order_by(RecipeVersion.at.desc())
    )
    return [HistoryRecipe(id=r.id, title=r.title, owner=owner, deleted=r.deleted_at is not None,
                          versions=v.number, last_changed_by=v.actor_name, last_changed_at=v.at)
            for r, v, owner in rows]


def _versions(db: Session, recipe_id: int) -> list[RecipeVersion]:
    found = db.scalars(select(RecipeVersion).where(RecipeVersion.recipe_id == recipe_id)
                       .order_by(RecipeVersion.number)).all()
    if not found:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No history for that recipe")
    return found


@router.get("/recipes/{recipe_id}/versions", response_model=list[VersionSummary])
def list_versions(recipe_id: int, db: Session = Depends(get_db)):
    found = _versions(db, recipe_id)
    return [_summary(v, found[i - 1] if i else None) for i, v in enumerate(found)][::-1]


@router.get("/recipes/{recipe_id}/versions/{number}", response_model=VersionOut)
def get_version(recipe_id: int, number: int, db: Session = Depends(get_db)):
    found = {v.number: v for v in _versions(db, recipe_id)}
    if number not in found:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such version")
    v = found[number]
    data = v.snapshot
    keys = ("description", "instructions", "servings", "prep_minutes", "cook_minutes", "source_url", "tags",
            "lines", "deleted")
    return VersionOut(**_summary(v, found.get(number - 1)), **{k: data[k] for k in keys},
                      photo_url=f"/api/photos/{data['photo_id']}" if data["photo_id"] else None)


@router.post("/recipes/{recipe_id}/versions/{number}/restore", status_code=204)
def restore_version(recipe_id: int, number: int, admin: User = Depends(require_admin),
                    db: Session = Depends(get_db)):
    versions.restore(db, recipe_id, number, admin)
    db.commit()


@router.post("/rollback", response_model=list[RollbackItem])
def rollback(body: RollbackIn, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    """Undo everything one person changed since a time, e.g. after their account was misused."""
    since = body.since if body.since.tzinfo else body.since.astimezone()
    plan = versions.plan_rollback(db, body.user_id, since)
    if not body.dry_run:
        for item in plan:
            if item["to_version"]:
                versions.restore(db, item["recipe_id"], item["to_version"], admin)
            else:
                versions.load(db, item["recipe_id"], lock=True).deleted_at = utcnow()
                versions.record(db, item["recipe_id"], "delete", admin)
        db.commit()
    return plan
