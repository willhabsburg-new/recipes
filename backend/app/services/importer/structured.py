"""Read the schema.org Recipe data most recipe sites embed for search engines.
Exact and instant when present, so no AI is needed."""

import html
import re
from typing import Any

from .draft import RecipeDraft
from .text import first_int


def _is_recipe(node: Any) -> bool:
    if not isinstance(node, dict):
        return False
    t = node.get("@type")
    types = t if isinstance(t, list) else [t]
    return any(isinstance(x, str) and x.lower().endswith("recipe") for x in types)


def find_recipe(blocks: list[Any]) -> dict | None:
    stack = list(blocks)
    while stack:
        node = stack.pop(0)
        if _is_recipe(node):
            return node
        if isinstance(node, list):
            stack.extend(node)
        elif isinstance(node, dict):
            for key in ("@graph", "mainEntity", "mainEntityOfPage", "itemListElement"):
                if key in node:
                    stack.append(node[key])
    return None


def _clean(s: Any) -> str:
    if not isinstance(s, str):
        return ""
    s = re.sub(r"<[^>]+>", " ", html.unescape(html.unescape(s)))  # some sites double-escape
    s = re.sub(r"\s+", " ", s)
    return re.sub(r"\s+([,.;:!?])", r"\1", s).strip()


def iso_minutes(value: Any) -> int | None:
    """'PT1H30M' -> 90, 'P0DT0H20M' -> 20."""
    if not isinstance(value, str):
        return None
    m = re.fullmatch(r"P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:[\d.]+S)?)?", value.strip(), re.I)
    if not m or not any(m.groups()):
        return None
    days, hours, mins = (int(g or 0) for g in m.groups())
    return days * 1440 + hours * 60 + mins or None


def _instructions(value: Any) -> list[tuple[str | None, list[str]]]:
    sections: list[tuple[str | None, list[str]]] = []
    loose: list[str] = []

    def step_text(item: Any) -> str:
        if isinstance(item, str):
            return _clean(item)
        if isinstance(item, dict):
            return _clean(item.get("text") or item.get("name") or "")
        return ""

    items = value if isinstance(value, list) else [value]
    for item in items:
        if isinstance(item, dict) and str(item.get("@type", "")).endswith("HowToSection"):
            steps = [t for t in (step_text(x) for x in item.get("itemListElement") or []) if t]
            if steps:
                sections.append((_clean(item.get("name")) or None, steps))
        elif isinstance(item, str) and "\n" in item:
            loose.extend(t for t in (_clean(x) for x in item.split("\n")) if t)
        elif (t := step_text(item)):
            loose.append(t)
    if loose:
        sections.insert(0, (None, [re.sub(r"^\s*(step\s*)?\d+[.):]\s*", "", s, flags=re.I) for s in loose]))
    return sections


def _image(value: Any) -> str | None:
    if isinstance(value, list):
        value = value[0] if value else None
    if isinstance(value, dict):
        value = value.get("url") or value.get("contentUrl")
    return value if isinstance(value, str) and value.startswith("http") else None


def _tags(node: dict) -> list[str]:
    tags: list[str] = []
    for key in ("recipeCategory", "recipeCuisine"):
        v = node.get(key)
        for t in v if isinstance(v, list) else [v]:
            for part in _clean(t).split(","):
                part = part.strip().lower()
                if part and len(part) <= 30 and part not in tags:
                    tags.append(part)
    return tags[:4]


def draft_from_jsonld(node: dict) -> RecipeDraft:
    ingredients = node.get("recipeIngredient") or node.get("ingredients") or []
    if isinstance(ingredients, str):
        ingredients = ingredients.split("\n")
    prep, cook, total = (iso_minutes(node.get(k)) for k in ("prepTime", "cookTime", "totalTime"))
    if cook is None and total:
        cook = total - prep if prep and total > prep else (None if prep else total)
    servings = node.get("recipeYield")
    if isinstance(servings, list):
        servings = next((s for s in servings if first_int(str(s))), None)
    return RecipeDraft(
        title=_clean(node.get("name")),
        description=_clean(node.get("description")),
        servings=first_int(str(servings)) if servings is not None else None,
        prep_minutes=prep,
        cook_minutes=cook,
        ingredients=[t for t in (_clean(i) for i in ingredients) if t],
        sections=_instructions(node.get("recipeInstructions")),
        tags=_tags(node),
        image_url=_image(node.get("image")),
        method="structured",
    )
