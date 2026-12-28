"""Thumbs up and down, comments, and favorites."""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from ..auth import current_user, has_admin_powers
from ..config import Settings, app_settings
from ..db import get_db
from ..models import Comment, CommentReport, Favorite, Rating, Recipe, User, utcnow
from ..schemas import CommentIn, CommentOut, RatingIn, Reviews
from ..services import moderation, ratelimit

router = APIRouter(tags=["reviews"], dependencies=[Depends(current_user)])


def _check_visible(db: Session, recipe_id: int, user: User, settings: Settings) -> None:
    recipe = db.get(Recipe, recipe_id)
    hidden = recipe and recipe.hidden_at and recipe.created_by != user.id and not has_admin_powers(user, settings)
    if not recipe or recipe.deleted_at or hidden:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such recipe")


def _reviews(db: Session, recipe_id: int, user: User, settings: Settings) -> Reviews:
    admin = has_admin_powers(user, settings)
    out = Reviews(my_rating=0, liked_by=[], disliked_by=[], comments=[])
    ratings = db.execute(
        select(Rating.value, Rating.user_id, User.name).join(User, User.id == Rating.user_id)
        .where(Rating.recipe_id == recipe_id, User.is_active)
        .order_by(Rating.at.desc(), Rating.user_id))
    for value, user_id, name in ratings:
        if user_id == user.id:
            out.my_rating = value
        else:
            (out.liked_by if value > 0 else out.disliked_by).append(name)
    comments = db.execute(
        select(Comment, User.name).join(User, User.id == Comment.user_id)
        .where(Comment.recipe_id == recipe_id, User.is_active)
        .order_by(Comment.at, Comment.id))
    for comment, name in comments:
        mine = comment.user_id == user.id
        if comment.hidden_reason and not (mine or admin):
            continue
        out.comments.append(CommentOut(
            id=comment.id, by=name, body=comment.body, at=comment.at, mine=mine, can_delete=mine or admin,
            hidden=comment.hidden_reason is not None, hidden_reason=comment.hidden_reason))
    return out


@router.get("/recipes/{recipe_id}/reviews", response_model=Reviews)
def get_reviews(recipe_id: int, user: User = Depends(current_user), db: Session = Depends(get_db),
                settings: Settings = Depends(app_settings)):
    _check_visible(db, recipe_id, user, settings)
    return _reviews(db, recipe_id, user, settings)


@router.put("/recipes/{recipe_id}/rating", response_model=Reviews)
def rate(recipe_id: int, body: RatingIn, user: User = Depends(current_user), db: Session = Depends(get_db),
         settings: Settings = Depends(app_settings)):
    """Give a thumbs-up (1) or thumbs-down (-1), or take it back (0)."""
    _check_visible(db, recipe_id, user, settings)
    ratelimit.limit("ratings", user.id, 300)
    if body.value:
        # one statement, so a double tap can't collide with itself
        stmt = insert(Rating).values(recipe_id=recipe_id, user_id=user.id, value=body.value, at=utcnow())
        db.execute(stmt.on_conflict_do_update(
            index_elements=[Rating.recipe_id, Rating.user_id],
            set_={"value": stmt.excluded.value, "at": stmt.excluded.at},
            where=Rating.value != stmt.excluded.value))
    elif rating := db.get(Rating, (recipe_id, user.id)):
        db.delete(rating)
    db.commit()
    return _reviews(db, recipe_id, user, settings)


@router.put("/recipes/{recipe_id}/favorite", status_code=204)
def add_favorite(recipe_id: int, user: User = Depends(current_user), db: Session = Depends(get_db),
                 settings: Settings = Depends(app_settings)):
    _check_visible(db, recipe_id, user, settings)
    ratelimit.limit("favorites", user.id, 300)
    db.execute(insert(Favorite).values(recipe_id=recipe_id, user_id=user.id).on_conflict_do_nothing())
    db.commit()


@router.delete("/recipes/{recipe_id}/favorite", status_code=204)
def remove_favorite(recipe_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if favorite := db.get(Favorite, (recipe_id, user.id)):
        db.delete(favorite)
        db.commit()


@router.post("/recipes/{recipe_id}/comments", response_model=Reviews, status_code=201)
def add_comment(recipe_id: int, body: CommentIn, user: User = Depends(current_user), db: Session = Depends(get_db),
                settings: Settings = Depends(app_settings)):
    _check_visible(db, recipe_id, user, settings)
    ratelimit.limit("comments", user.id, 30)
    reason = None if has_admin_powers(user, settings) else moderation.screen_text(body.body, settings)
    db.add(Comment(recipe_id=recipe_id, user_id=user.id, body=body.body, hidden_reason=reason))
    db.commit()
    return _reviews(db, recipe_id, user, settings)


def _comment(db: Session, comment_id: int, user: User, settings: Settings) -> Comment:
    """A comment this person can see."""
    comment = db.get(Comment, comment_id)
    if comment:
        _check_visible(db, comment.recipe_id, user, settings)
    if not comment or (comment.hidden_reason and comment.user_id != user.id
                       and not has_admin_powers(user, settings)):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such comment")
    return comment


@router.delete("/comments/{comment_id}", status_code=204)
def delete_comment(comment_id: int, user: User = Depends(current_user), db: Session = Depends(get_db),
                   settings: Settings = Depends(app_settings)):
    comment = db.get(Comment, comment_id)
    # people can take back what they wrote even if the recipe has since been hidden
    if not comment or (comment.user_id != user.id and not has_admin_powers(user, settings)):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such comment")
    db.delete(comment)
    db.commit()


@router.post("/comments/{comment_id}/report", status_code=204)
def report_comment(comment_id: int, user: User = Depends(current_user), db: Session = Depends(get_db),
                   settings: Settings = Depends(app_settings)):
    comment = _comment(db, comment_id, user, settings)
    ratelimit.limit("reports", user.id, 20)
    db.execute(insert(CommentReport).values(comment_id=comment.id, user_id=user.id, at=func.now())
               .on_conflict_do_nothing())
    db.commit()
