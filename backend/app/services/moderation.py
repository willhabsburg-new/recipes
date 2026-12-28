"""Looking for bad language and pictures. Nothing is refused or erased here: a flagged recipe
is hidden until an admin has looked at it."""

import base64
import hashlib
import json
import logging
import re
import unicodedata
import urllib.error
import urllib.request

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import Settings
from ..models import Recipe, RecipePhoto, utcnow

log = logging.getLogger(__name__)
URL = "https://api.openai.com/v1/moderations"
MODEL = "omni-moderation-latest"

# Deliberately short, and without words that turn up in cooking (breast, butt, spotted dick,
# cock-a-leekie, crappie). Slurs and hate are left to the moderation service.
WORDS = ("fuck", "motherfucker", "fucker", "shit", "bullshit", "shitty", "asshole", "arsehole",
         "bitch", "bastard", "cunt", "wanker", "twat", "porn", "blowjob", "dildo")

AUTO = "Flagged: "
UNCHECKED = "Not checked yet: the screening service didn't answer"
BY_ADMIN = "Hidden by an admin"
BANNED = "Its author is banned"


class Unavailable(Exception):
    pass


def bad_words(text: str, settings: Settings) -> list[str]:
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    words = [*WORDS, *(w.strip().lower() for w in settings.blocked_words.split(",") if w.strip())]
    return [w for w in words if re.search(rf"(?<![a-z]){re.escape(w)}(s|es|ed|ing)?(?![a-z])", plain)]


def _post(key: str, payload: dict) -> dict:
    request = urllib.request.Request(URL, json.dumps(payload).encode(), {
        "Content-Type": "application/json", "Authorization": f"Bearer {key}"})
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return json.load(response)
    except (urllib.error.URLError, OSError, ValueError) as e:
        log.warning("Screening failed: %s", e)
        raise Unavailable from None


def _categories(key: str, value) -> set[str]:
    try:
        results = _post(key, {"model": MODEL, "input": value})["results"]
        return {name for r in results if r["flagged"] for name, hit in r["categories"].items() if hit}
    except (KeyError, TypeError, AttributeError):
        log.warning("Screening gave an unexpected answer")
        raise Unavailable from None


def _reason(text: str, image: bytes | None, settings: Settings) -> str | None:
    found = []
    if words := bad_words(text, settings):
        found.append("language (" + ", ".join(words) + ")")
    if settings.openai_api_key:
        try:
            if hits := _categories(settings.openai_api_key, text):
                found.append("text: " + ", ".join(sorted(hits)))
            if image:
                url = "data:image/webp;base64," + base64.b64encode(image).decode()
                if hits := _categories(settings.openai_api_key,
                                       [{"type": "image_url", "image_url": {"url": url}}]):
                    found.append("photo: " + ", ".join(sorted(hits)))
        except Unavailable:
            if not found:
                return UNCHECKED
    return (AUTO + "; ".join(found))[:300] if found else None


def screen_text(text: str, settings: Settings) -> str | None:
    """Why a comment should be hidden, or None."""
    return _reason(text, None, settings)


def _text(recipe: Recipe) -> str:
    return "\n".join(filter(None, [
        recipe.title, recipe.description, recipe.instructions, recipe.source_url,
        ", ".join(t.name for t in recipe.tags),
        *(f"{ln.ingredient.display_name} {ln.note}".strip() for ln in recipe.lines),
    ]))


def fingerprint(recipe: Recipe) -> str:
    return hashlib.sha256(f"{_text(recipe)}\0{recipe.photo_id}".encode()).hexdigest()


def screen(db: Session, recipe: Recipe, settings: Settings) -> None:
    """Hide or unhide a recipe to match what's in it now. The caller commits."""
    if recipe.hidden_reason in (BY_ADMIN, BANNED):
        return
    reason = None
    if fingerprint(recipe) != recipe.approved_hash:
        image = None
        if recipe.photo_id and settings.openai_api_key:
            image = db.scalar(select(RecipePhoto.data).where(RecipePhoto.id == recipe.photo_id))
        reason = _reason(_text(recipe), image, settings)
    recipe.hidden_reason = reason
    recipe.hidden_at = (recipe.hidden_at or utcnow()) if reason else None
