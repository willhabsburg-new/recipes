"""Full-text search over recipes, kept in recipes.search. Maintained by the app rather than
triggers so it can include ingredient and tag names."""

import re
import unicodedata

from sqlalchemy import ColumnElement, func, literal_column, update
from sqlalchemy.orm import Session

from ..models import Recipe

_WORD = re.compile(r"[^\W_]+")
MAX_WORDS = 10


def _plain(text: str) -> str:
    """"Jalapeño" -> "Jalapeno", so it matches however it's typed."""
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))


def _vector(text: str, weight: str):
    # "english" matches word forms (roast, roasted); "simple" keeps prefixes of the word as typed
    plain = _plain(text)
    both = func.to_tsvector("english", plain).op("||")(func.to_tsvector("simple", plain))
    return func.setweight(both, literal_column(f"'{weight}'"))


def index_recipe(db: Session, recipe: Recipe) -> None:
    parts = [
        (recipe.title, "A"),
        (" ".join(t.name for t in recipe.tags), "B"),
        (" ".join(line.ingredient.display_name for line in recipe.lines), "B"),
        (recipe.description or "", "C"),
        (recipe.instructions or "", "D"),
    ]
    vector = _vector(*parts[0])
    for part in parts[1:]:
        vector = vector.op("||")(_vector(*part))
    # keep updated_at as it is: re-indexing isn't an edit
    db.execute(update(Recipe).where(Recipe.id == recipe.id)
               .values(search=vector, updated_at=Recipe.updated_at)
               .execution_options(synchronize_session=False))


def match_clause(q: str) -> ColumnElement | None:
    """User text -> condition on recipes: every word must appear, each as a prefix."""
    words = _WORD.findall(_plain(q))[:MAX_WORDS]
    if not words:
        return None
    query = None
    for word in words:
        either = func.to_tsquery("english", f"{word}:*").op("||")(func.to_tsquery("simple", f"{word}:*"))
        query = either if query is None else query.op("&&")(either)
    return Recipe.search.op("@@")(query)
