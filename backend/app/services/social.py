"""Thumbs, comment counts and favorites for recipes. Banned people's don't count while they're banned."""

from collections.abc import Iterable

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import Comment, Favorite, Rating, Recipe, User
from ..schemas import Social

NAMES_SHOWN = 3


def stats(db: Session, recipe_ids: Iterable[int], user: User) -> dict[int, Social]:
    out = {i: Social() for i in recipe_ids}
    if not out:
        return out
    ratings = db.execute(
        select(Rating.recipe_id, Rating.value, Rating.user_id, User.name)
        .join(User, User.id == Rating.user_id)
        .where(Rating.recipe_id.in_(out), User.is_active)
        .order_by(Rating.at.desc(), Rating.user_id)
    )
    for recipe_id, value, user_id, name in ratings:
        s = out[recipe_id]
        mine = user_id == user.id
        if mine:
            s.my_rating = value
        if value < 0:
            s.dislikes += 1
            continue
        s.likes += 1
        # the reader is shown as "you", so their name isn't listed
        if not mine and len(s.liked_by) < NAMES_SHOWN:
            s.liked_by.append(name)
    comments = db.execute(
        select(Comment.recipe_id, func.count())
        .join(User, User.id == Comment.user_id)
        .where(Comment.recipe_id.in_(out), Comment.hidden_reason.is_(None), User.is_active)
        .group_by(Comment.recipe_id)
    )
    for recipe_id, count in comments:
        out[recipe_id].comments = count
    for recipe_id in db.scalars(select(Favorite.recipe_id).where(Favorite.user_id == user.id,
                                                                 Favorite.recipe_id.in_(out))):
        out[recipe_id].favorite = True
    return out


def is_favorite(user: User):
    """Whether this person has saved the recipe, for ordering a query of recipes."""
    return select(Favorite).where(Favorite.recipe_id == Recipe.id, Favorite.user_id == user.id).exists()


def popularity():
    """A recipe's thumbs-up count, for ordering a query of recipes."""
    return (
        select(func.count())
        .select_from(Rating)
        .join(User, User.id == Rating.user_id)
        .where(Rating.recipe_id == Recipe.id, Rating.value == 1, User.is_active)
        .correlate(Recipe)
        .scalar_subquery()
    )
