"""Undo the damage OCR does to an ingredient list.

Deliberately plain code rather than the AI: small models "helpfully" rewrite quantities, and
a wrong quantity is the worst mistake an import can make. Anything unclear is left as it was
for the person reviewing the draft.
"""

import re
from functools import lru_cache
from pathlib import Path

from .draft import RecipeDraft

SEED = Path(__file__).resolve().parents[2] / "seed" / "ingredients.csv"
_EXTRA_WORDS = {"cooked", "uncooked", "chopped", "diced", "sliced", "minced", "jumbo", "large", "small", "medium",
                "fresh", "ground", "dried", "frozen", "grated", "shredded", "whole"}

# the start of an ingredient: "2c", "1/2 tsp", "10 jumbo"
_QUANTITY = re.compile(r"(?:^|(?<=\s))\d+(?:/\d+)?\s*(?=[A-Za-z])")
_GLUED = re.compile(r"^(\d+(?:/\d+)?)([A-Za-z]+)(.*)$", re.S)
_GLUED_UNITS = ("c", "t", "T", "g", "oz", "lb", "tsp", "tbsp", "cup", "cups", "ml", "kg")
# stray marks OCR finds at the edge of a line
_SPECKS = re.compile(r"(?:\s+[|il])+$|^[|\]\s]+")
_SUBHEADING = re.compile(r"^for (?:the|a)\b[^:]*:$", re.I)
_NOTE_STEP = re.compile(r"^(?:tips?|notes?)\s*:\s*", re.I)


@lru_cache(maxsize=1)
def _vocabulary() -> frozenset[str]:
    words = set(re.findall(r"[a-z]{3,}", SEED.read_text(encoding="utf-8").lower())) | _EXTRA_WORDS
    return frozenset(words | {w + "s" for w in words} | {w + "es" for w in words})


def _segment(run: str) -> list[str] | None:
    """Split "cookedbrownrice" into known words, or None if it can't be done completely."""
    vocab = _vocabulary()
    best: list[list[str] | None] = [[]] + [None] * len(run)
    for end in range(1, len(run) + 1):
        for start in range(max(0, end - 20), end):
            if best[start] is not None and run[start:end] in vocab:
                candidate = best[start] + [run[start:end]]
                if best[end] is None or len(candidate) < len(best[end]):
                    best[end] = candidate
    return best[-1]


def _unglue_word(word: str) -> str | None:
    words = _segment(word.lower())
    return " ".join(words) if words else None


def unglue(line: str) -> str:
    """"2tpeanut butter" -> "2t peanut butter", "10jumbo shrimp" -> "10 jumbo shrimp"."""
    m = _GLUED.match(line)
    if not m:
        return line
    qty, letters, rest = m.groups()
    if letters in _GLUED_UNITS and rest[:1].isspace():
        # the unit is intact; only the words after it can be stuck together ("1/2c cookedbrownrice")
        first, _, tail = rest.strip().partition(" ")
        words = _unglue_word(first)  # a single known word is already fine: keep its capitals
        return f"{qty}{letters} {words if words and ' ' in words else first}{' ' + tail if tail else ''}"
    if words := _unglue_word(letters):
        return f"{qty} {words}{rest}"
    for unit in sorted(_GLUED_UNITS, key=len, reverse=True):
        if letters.startswith(unit) and (words := _unglue_word(letters[len(unit):])):
            return f"{qty}{unit} {words}{rest}"
    return line


def split_columns(line: str) -> list[str]:
    """OCR reads side-by-side columns straight across. Each ingredient starts with a quantity."""
    starts = [m.start() for m in _QUANTITY.finditer(line)]
    if not starts:
        return [line]
    parts = [line[a:b].strip() for a, b in zip(starts, starts[1:] + [len(line)])]
    prefix = line[: starts[0]].strip()
    if prefix and not prefix.isupper():  # an upper-case prefix is a sub-heading from another column
        parts.insert(0, prefix) if len(starts) > 1 else parts.__setitem__(0, line.strip())
    return parts


def fix_fractions(line: str) -> str:
    """"V2 cup" and "W/2 onion" are 1/2 with the leading 1 misread; "1/z" is 1/2."""
    line = re.sub(r"\b(\d)/z", r"\1/2", line)
    return re.sub(r"^[VWlI|]/?([248])(?=\s)", r"1/\1", line)


def repair_draft(draft: RecipeDraft) -> None:
    lines = (_SPECKS.sub("", line) for line in draft.ingredients)
    lines = (fix_fractions(line) for line in lines if line and not _SUBHEADING.match(line))
    draft.ingredients = [unglue(part) for line in lines for part in split_columns(line)]
    # a trailing "Tips: ..." block isn't a step
    for i, (heading, steps) in enumerate(draft.sections):
        kept = [s for s in steps if not _NOTE_STEP.match(s)]
        for note in (s for s in steps if _NOTE_STEP.match(s)):
            draft.notes = " ".join(filter(None, [draft.notes, _NOTE_STEP.sub("", note)]))
        draft.sections[i] = (heading, kept)
