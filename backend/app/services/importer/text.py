"""Rules for plain recipe text: clean up page furniture, find metadata, split by headings."""

import re

from .draft import RecipeDraft

_BULLETS = "•●▪◦‣∙·▢☐□■-*–"
_DURATION = r"(\d+(?:\.\d+)?\s*(?:h|hrs?|hours?)\b(?:\s*(?:and\s*)?\d+\s*(?:m|mins?|minutes?)\b)?|\d+\s*(?:m|mins?|minutes?)\b)"

ING_HEADS = r"ingredients?(?: list)?|what you(?:'ll)? need|you(?:'ll| will) need|shopping list"
STEP_HEADS = r"instructions|directions|method|preparation|steps|how to make(?: it)?|procedure|to make"
STOP_HEADS = (r"notes?|recipe notes|tips?|cook'?s? notes?|nutrition(?: facts| information| info)?|comments?|"
              r"reviews?|storage|equipment|did you make this.*|share this.*|more recipes.*|related.*")


def first_int(s: str) -> int | None:
    m = re.search(r"\d+", s)
    return int(m.group()) if m else None


def _minutes(phrase: str) -> int | None:
    h = re.search(r"(\d+(?:\.\d+)?)\s*(?:h|hrs?|hours?)\b", phrase, re.I)
    m = re.search(r"(\d+)\s*(?:m|mins?|minutes?)\b", phrase, re.I)
    total = (float(h.group(1)) * 60 if h else 0) + (int(m.group(1)) if m else 0)
    return int(total) or None


def clean(text: str) -> tuple[str, str | None]:
    """Undo common PDF/print layout damage. Returns (text, URL found in a print footer)."""
    url = None
    lines = [ln.strip() for ln in text.replace("\r", "").split("\n")]
    seen: dict[str, int] = {}
    for ln in lines:
        seen[ln] = seen.get(ln, 0) + 1

    out: list[str] = []
    for ln in lines:
        if not ln or re.fullmatch(rf"[{re.escape(_BULLETS)}]", ln):
            continue  # a bullet the PDF put on its own line
        if re.fullmatch(r"https?://\S+", ln):
            url = url or re.sub(r"/print/?$", "/", ln)  # printed pages link to the print view
            continue
        if (re.fullmatch(r"(page\s*)?\d+\s*(of|/)\s*\d+", ln, re.I)
                or re.fullmatch(r"\d{1,4}[-/.]\d{1,2}[-/.]\d{1,4},?\s*\d{1,2}:\d{2}(\s*[ap]m)?", ln, re.I)
                or (seen[ln] > 1 and not re.match(r"[\d½¼¾⅓⅔⅛]", ln) and len(ln) < 80 and not re.fullmatch(
                    rf"({ING_HEADS}|{STEP_HEADS}|{STOP_HEADS}):?", ln, re.I))):
            continue  # page numbers, print timestamps, headers/footers repeated on every page
        out.append(ln)
    return "\n".join(out), url


def metadata(text: str) -> dict[str, int | None]:
    """Servings and times from labels like 'Serves 6', 'Yield: 16 bars', 'Prep Time: 15 minutes'."""
    flat = re.sub(r"\s+", " ", text)
    servings = None
    for pat in (r"\b(\d+)\s*servings\b", r"\b(?:serves|yield|yields|makes)\s*:?\s*(?:about\s*)?(\d+)",
                r"\bservings\s*:\s*(\d+)"):
        if (m := re.search(pat, flat, re.I)):
            servings = int(m.group(1))
            break

    def labelled(label: str) -> int | None:
        m = re.search(rf"\b(?:{label})(?:\s*time)?\s*:\s*{_DURATION}|\b(?:{label})\s+time\s*:?\s*{_DURATION}", flat, re.I)
        return _minutes(m.group(1) or m.group(2)) if m else None

    prep = labelled(r"prep(?:aration)?|prep/total|active")
    cook = labelled(r"cook(?:ing)?|bake|baking|roast|grill")
    total = labelled(r"total|ready in")
    if cook is None and total and prep and total > prep:
        cook = total - prep
    return {"servings": servings, "prep_minutes": prep, "cook_minutes": cook}


_NOT_TITLE = re.compile(
    r"[>|]|^(home|subscribe|sign|log ?in|jump to|print|skip|menu|search|advertisement|by |posted|updated)\b", re.I)


def guess_title(lines: list[str]) -> str:
    """The first line that reads like a recipe name rather than page furniture."""
    for ln in lines:
        ln = re.sub(r"\s+page\s*\d+$", "", ln.strip(), flags=re.I)
        if 2 < len(ln) <= 90 and len(ln.split()) <= 12 and not _NOT_TITLE.search(ln) and not ln.endswith("."):
            return ln
    return ""


def _heading(line: str, pattern: str) -> bool:
    return bool(re.fullmatch(rf"(?:{pattern})\s*:?", line.strip(" #*"), re.I))


def _looks_like_ingredient(line: str) -> bool:
    return bool(re.match(r"[•\-*]?\s*([\d½¼¾⅓⅔⅛⅜⅝⅞]|a |an |one |two |three |half |pinch |dash |salt|pepper)", line, re.I))


def _join_wrapped(lines: list[str]) -> list[str]:
    """Rejoin sentences a PDF broke across lines."""
    out: list[str] = []
    for ln in lines:
        if out and not re.search(r"[.!?:)]$", out[-1]) and (ln[:1].islower() or not re.match(r"[\d•]", ln)):
            out[-1] += " " + ln
        else:
            out.append(ln)
    return out


def by_headings(text: str) -> RecipeDraft | None:
    """Split text on 'Ingredients' / 'Instructions' headings. Returns None unless the result
    looks trustworthy, so messy layouts fall through to the AI."""
    lines = text.split("\n")
    ing_at = next((i for i, ln in enumerate(lines) if _heading(ln, ING_HEADS)), None)
    step_at = next((i for i, ln in enumerate(lines) if _heading(ln, STEP_HEADS) and (ing_at is None or i > ing_at)), None)
    if ing_at is None or step_at is None:
        return None

    def until_stop(start: int) -> tuple[list[str], int]:
        block = []
        i = start
        for i in range(start, len(lines)):
            if _heading(lines[i], STOP_HEADS) or _heading(lines[i], STEP_HEADS) or _heading(lines[i], ING_HEADS):
                break
            block.append(lines[i])
        else:
            i = len(lines)
        return block, i

    ingredients = []
    for ln in lines[ing_at + 1 : step_at]:
        ln = ln.lstrip("•-* ").strip()
        # sub-headings like "Crust", "For the filling:" aren't ingredients
        if ln.endswith(":") or (not re.search(r"\d", ln) and len(ln.split()) <= 3 and ln[:1].isupper()
                                and not _looks_like_ingredient(ln)):
            continue
        ingredients.append(ln)

    raw_steps, end = until_stop(step_at + 1)
    raw_steps = [re.sub(r"^(?:step\s*)?\d+[.):]?\s*", "", ln.lstrip("•-* "), flags=re.I) for ln in raw_steps]
    steps = [s for s in _join_wrapped([s for s in raw_steps if s]) if len(s) > 3]

    notes = ""
    if end < len(lines) and _heading(lines[end], r"notes?|recipe notes|tips?|cook'?s? notes?"):
        note_lines, _ = until_stop(end + 1)
        notes = " ".join(note_lines).strip()

    quantified = sum(_looks_like_ingredient(i) for i in ingredients)
    if len(ingredients) < 2 or quantified < len(ingredients) * 0.6 or not steps:
        return None
    if sum(len(s) for s in steps) / len(steps) < 15:
        return None

    preamble = [ln for ln in lines[:ing_at] if not re.match(r"(prep|cook|total|serves|servings|yield)", ln, re.I)]
    return RecipeDraft(
        title=guess_title(preamble),
        description=" ".join(preamble[1:4])[:400] if len(preamble) > 1 else "",
        ingredients=ingredients,
        sections=[(None, steps)],
        notes=notes,
        method="headings",
        **metadata(text),
    )
