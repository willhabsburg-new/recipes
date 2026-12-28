"""Permanently erase what one person added. Needs the database owner's connection: the web
app can't do this, so that nobody who breaks into it can either."""

from sqlalchemy import delete, or_, select, text, update
from sqlalchemy.orm import Session

from ..models import Comment, CommentReport, Favorite, Rating, Recipe, RecipePhoto, RecipeVersion, Report, Tag, User, UserSession

# these refuse deletes whoever asks, until switched off
_PROTECTED = ("recipe_versions", "recipe_photos")


def purge(db: Session, user: User) -> tuple[int, int]:
    """Returns how many recipes and photos were erased. The account stays, banned and
    renamed, so the same Google account can't sign up again. The caller commits, and nothing
    is changed unless it does."""
    recipes = list(db.scalars(select(Recipe.id).where(Recipe.created_by == user.id)))
    theirs = or_(RecipePhoto.recipe_id.in_(recipes), RecipePhoto.uploaded_by == user.id)
    photos = list(db.scalars(select(RecipePhoto.id).where(theirs)))
    for table in _PROTECTED:
        db.execute(text(f"ALTER TABLE {table} DISABLE TRIGGER {table}_append_only"))
    db.execute(update(Recipe).where(Recipe.photo_id.in_(photos)).values(photo_id=None))
    db.execute(delete(RecipePhoto).where(RecipePhoto.id.in_(photos)))
    db.execute(delete(RecipeVersion).where(RecipeVersion.recipe_id.in_(recipes)))
    db.execute(delete(Recipe).where(Recipe.id.in_(recipes)))  # takes lines, tags, reports and reviews along
    db.execute(delete(Tag).where(~Tag.id.in_(text("SELECT tag_id FROM recipe_tags"))))
    db.execute(delete(Report).where(Report.user_id == user.id))
    for model in (Rating, Favorite, Comment, CommentReport):
        db.execute(delete(model).where(model.user_id == user.id))
    db.execute(delete(UserSession).where(UserSession.user_id == user.id))
    user.is_active = False
    user.name = "Removed user"
    for table in _PROTECTED:
        db.execute(text(f"ALTER TABLE {table} ENABLE TRIGGER {table}_append_only"))
    db.flush()
    return len(recipes), len(photos)
