"""What admins need to look at: hidden and reported recipes and comments, and ingredient names people added."""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import delete, or_, select
from sqlalchemy.orm import Session, selectinload

from ..auth import require_admin
from ..db import get_db
from ..models import Comment, CommentReport, Ingredient, Recipe, Report, User, utcnow
from ..schemas import Queue, QueueComment, QueueIngredient, QueueRecipe, ReportOut
from ..services import moderation, versions

router = APIRouter(prefix="/admin/moderation", tags=["moderation"], dependencies=[Depends(require_admin)])


@router.get("", response_model=Queue)
def queue(db: Session = Depends(get_db)):
    reports: dict[int, list[ReportOut]] = {}
    for report, name in db.execute(select(Report, User.name).join(User, User.id == Report.user_id)
                                   .order_by(Report.at)):
        reports.setdefault(report.recipe_id, []).append(ReportOut(by=name, reason=report.reason, at=report.at))
    recipes = db.scalars(
        select(Recipe).options(selectinload(Recipe.author))
        # a ban is already a decision: those don't need looking at again
        .where(Recipe.deleted_at.is_(None),
               or_(Recipe.hidden_reason != moderation.BANNED, Recipe.id.in_(reports)))
        .where(or_(Recipe.hidden_at.is_not(None), Recipe.id.in_(reports)))
        .order_by(Recipe.updated_at.desc()))
    added = db.execute(select(Ingredient, User.name).outerjoin(User, User.id == Ingredient.created_by)
                       .where(Ingredient.reviewed.is_(False)).order_by(Ingredient.created_at.desc()))
    flags: dict[int, list[str]] = {}
    for comment_id, name in db.execute(select(CommentReport.comment_id, User.name)
                                       .join(User, User.id == CommentReport.user_id).order_by(CommentReport.at)):
        flags.setdefault(comment_id, []).append(name)
    comments = db.execute(
        select(Comment, User.name, Recipe.title)
        .join(User, User.id == Comment.user_id).join(Recipe, Recipe.id == Comment.recipe_id)
        # a banned person's comments are already off the site
        .where(Recipe.deleted_at.is_(None), User.is_active,
               or_(Comment.hidden_reason.is_not(None), Comment.id.in_(flags)))
        .order_by(Comment.at.desc()))
    return Queue(
        comments=[QueueComment(id=c.id, recipe_id=c.recipe_id, recipe_title=title, by=name, body=c.body,
                               hidden_reason=c.hidden_reason, reported_by=flags.get(c.id, []))
                  for c, name, title in comments],
        recipes=[QueueRecipe(id=r.id, title=r.title, author=r.author.name if r.author else None,
                             hidden=r.hidden_at is not None, hidden_reason=r.hidden_reason,
                             reports=reports.get(r.id, [])) for r in recipes],
        ingredients=[QueueIngredient(id=i.id, name=i.display_name, added_by=name) for i, name in added],
    )


@router.post("/recipes/{recipe_id}/approve", status_code=204)
def approve(recipe_id: int, db: Session = Depends(get_db)):
    """Show it, clear its reports, and don't flag this same content again."""
    recipe = versions.load(db, recipe_id, lock=True)
    recipe.hidden_at = recipe.hidden_reason = None
    recipe.approved_hash = moderation.fingerprint(recipe)
    db.execute(delete(Report).where(Report.recipe_id == recipe_id))
    db.commit()


@router.post("/recipes/{recipe_id}/hide", status_code=204)
def hide(recipe_id: int, db: Session = Depends(get_db)):
    recipe = versions.load(db, recipe_id, lock=True)
    recipe.hidden_at = recipe.hidden_at or utcnow()
    recipe.hidden_reason = moderation.BY_ADMIN
    recipe.approved_hash = None
    db.execute(delete(Report).where(Report.recipe_id == recipe_id))
    db.commit()


@router.post("/comments/{comment_id}/approve", status_code=204)
def approve_comment(comment_id: int, db: Session = Depends(get_db)):
    """Show it and clear its reports. Removing one is DELETE /comments/{id}."""
    comment = db.get(Comment, comment_id)
    if not comment:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such comment")
    comment.hidden_reason = None
    db.execute(delete(CommentReport).where(CommentReport.comment_id == comment_id))
    db.commit()


@router.post("/ingredients/{ingredient_id}/ok", status_code=204)
def ingredient_ok(ingredient_id: int, db: Session = Depends(get_db)):
    ingredient = db.get(Ingredient, ingredient_id)
    if not ingredient:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such ingredient")
    ingredient.reviewed = True
    db.commit()


@router.post("/users/{user_id}/delete-recipes", status_code=204)
def delete_recipes(user_id: int, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    """Delete everything someone added. It stays in history, so it can be restored."""
    if user_id == admin.id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Delete your own recipes one at a time")
    ids = db.scalars(select(Recipe.id).where(Recipe.created_by == user_id, Recipe.deleted_at.is_(None))).all()
    for recipe_id in ids:
        versions.load(db, recipe_id, lock=True).deleted_at = utcnow()
        versions.record(db, recipe_id, "delete", admin)
    db.commit()
