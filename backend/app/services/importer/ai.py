"""Ask a small local model to pull a recipe out of messy text.

Only used when the cheaper methods fail. The model can run on a llama.cpp server (e.g. a PC
with a GPU) and/or Ollama; they're tried in order and the first that answers is used. Ollama
unloads the model straight after each request by default (keep_alive=0), so on the server
it holds no memory between imports.
"""

import json
import os
from dataclasses import dataclass, field
from typing import Literal
from urllib.parse import urlsplit

import httpx
from rapidfuzz import fuzz

from .draft import RecipeDraft
from .text import metadata

SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "description": {"type": "string"},
        "servings": {"type": ["integer", "null"]},
        "prep_minutes": {"type": ["integer", "null"]},
        "cook_minutes": {"type": ["integer", "null"]},
        "ingredients": {"type": "array", "items": {"type": "string"}},
        "steps": {"type": "array", "items": {"type": "string"}},
        "notes": {"type": "string"},
    },
    "required": ["title", "description", "servings", "prep_minutes", "cook_minutes", "ingredients", "steps", "notes"],
}

PROMPT = """Extract the recipe from the text below into JSON.
Rules:
- ingredients: one string per ingredient line, copied exactly as written (quantity, unit, name, preparation). Do not merge, split, or invent ingredients. Leave out headings.
- steps: the method as separate steps in order, reworded only as needed to split it into steps. Do not invent steps.
- notes: tips or variations that aren't steps, else "".
- servings, prep_minutes, cook_minutes: integers if stated, else null.
- description: one sentence if the text has an introduction, else "".
- Ignore page clutter such as ads, navigation, comments, nutrition facts and copyright lines.

TEXT:
"""

MAX_CHARS = 14000  # ~4k tokens; recipes are short, the rest of a page is clutter


@dataclass(frozen=True)
class Backend:
    """One place the model can run. Backends are tried in order until one answers."""

    kind: Literal["llamacpp", "ollama"]
    url: str
    model: str = ""  # Ollama: required. llama.cpp: optional, it serves whatever it was started with.
    timeout: float = 300
    keep_alive: str = "0"  # Ollama only
    api_key: str = field(default="", repr=False)  # llama.cpp only, matches llama-server --api-key

    @property
    def label(self) -> str:
        if self.kind == "llamacpp":
            return f"llama.cpp on {urlsplit(self.url).hostname}"
        host = urlsplit(self.url).hostname
        where = "" if host in ("127.0.0.1", "localhost", "::1") else f" on {host}"
        return f"Ollama{where} ({self.model})"


@dataclass(frozen=True)
class AiSettings:
    backends: tuple[Backend, ...] = ()

    @classmethod
    def from_env(cls) -> "AiSettings":
        env = os.environ.get
        backends = []
        if llama_url := env("RECIPE_LLAMACPP_URL", "").strip().rstrip("/"):
            backends.append(Backend(
                "llamacpp",
                llama_url,
                model=env("RECIPE_LLAMACPP_MODEL", ""),
                timeout=float(env("RECIPE_LLAMACPP_TIMEOUT", "120")),
                api_key=env("RECIPE_LLAMACPP_API_KEY", ""),
            ))
        model = env("RECIPE_OLLAMA_MODEL", "qwen2.5:3b")
        if model.lower() not in ("", "none", "off"):
            backends.append(Backend(
                "ollama",
                env("RECIPE_OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/"),
                model=model,
                timeout=float(env("RECIPE_OLLAMA_TIMEOUT", "300")),
                keep_alive=env("RECIPE_OLLAMA_KEEP_ALIVE", "0"),
            ))
        return cls(tuple(backends))

    @property
    def enabled(self) -> bool:
        return bool(self.backends)


class AiUnavailable(Exception):
    pass


# a sleeping laptop shouldn't hold up an import: give up connecting quickly and move on
CONNECT_TIMEOUT = 3


def focus(text: str) -> str:
    """Trim a long page to the part around the ingredient list."""
    if len(text) <= MAX_CHARS:
        return text
    at = text.lower().find("ingredient")
    start = max(0, at - 1500) if at >= 0 else 0
    return text[start : start + MAX_CHARS]


def is_up(backend: Backend) -> bool:
    try:
        if backend.kind == "llamacpp":
            # 200 once the model is loaded, 503 while it's still loading
            return httpx.get(f"{backend.url}/health", timeout=CONNECT_TIMEOUT).status_code == 200
        tags = httpx.get(f"{backend.url}/api/tags", timeout=CONNECT_TIMEOUT).json()
    except (httpx.HTTPError, ValueError):
        return False
    names = {m.get("name") for m in tags.get("models", [])} | {m.get("model") for m in tags.get("models", [])}
    return backend.model in names or f"{backend.model}:latest" in names


def available(settings: AiSettings) -> list[Backend]:
    """The backends that are answering right now, in order of preference."""
    return [b for b in settings.backends if is_up(b)]


def _ask_ollama(b: Backend, text: str) -> dict:
    # size the context window to the job: a smaller window is less memory on a small server
    num_ctx = min(8192, max(2048, (len(text) // 3 + 1500) // 1024 * 1024 + 1024))
    body = {
        "model": b.model,
        "prompt": PROMPT + text,
        "format": SCHEMA,
        "stream": False,
        "think": False,
        "keep_alive": b.keep_alive,
        "options": {"temperature": 0, "num_ctx": num_ctx},
    }
    resp = httpx.post(f"{b.url}/api/generate", json=body, timeout=httpx.Timeout(b.timeout, connect=CONNECT_TIMEOUT))
    resp.raise_for_status()
    return json.loads(resp.json()["response"])


def _ask_llamacpp(b: Backend, text: str) -> dict:
    body = {
        "messages": [{"role": "user", "content": PROMPT + text}],
        "temperature": 0,
        "response_format": {"type": "json_schema", "json_schema": {"name": "recipe", "schema": SCHEMA}},
        "chat_template_kwargs": {"enable_thinking": False},  # thinking models: just answer
    }
    if b.model:
        body["model"] = b.model
    resp = httpx.post(
        f"{b.url}/v1/chat/completions",
        json=body,
        headers={"Authorization": f"Bearer {b.api_key}"} if b.api_key else {},
        timeout=httpx.Timeout(b.timeout, connect=CONNECT_TIMEOUT),
    )
    resp.raise_for_status()
    return json.loads(resp.json()["choices"][0]["message"]["content"])


def _ask(b: Backend, text: str) -> dict:
    try:
        data = _ask_llamacpp(b, text) if b.kind == "llamacpp" else _ask_ollama(b, text)
    except httpx.TimeoutException:
        raise AiUnavailable(f"{b.label} took too long to answer.") from None
    except httpx.HTTPStatusError as e:
        if e.response.status_code == 401:
            raise AiUnavailable(f"{b.label} turned down the API key (RECIPE_LLAMACPP_API_KEY).") from None
        raise AiUnavailable(f"{b.label} isn't working (HTTP {e.response.status_code}).") from None
    except (httpx.HTTPError, KeyError, IndexError, TypeError, ValueError) as e:
        raise AiUnavailable(f"{b.label} isn't working ({e.__class__.__name__}).") from None
    if not isinstance(data, dict):
        raise AiUnavailable(f"{b.label} gave an answer that wasn't a recipe.")
    return data


OCR_HINT = """This text was read from a picture by OCR, so also:
- Side-by-side columns may be merged onto one line, e.g. "1 cup rice 2 tsp oil" is two ingredients. Split them.
- Keep quantities and abbreviations exactly as written: "1t" stays "1t", "2c" stays "2c".

"""


def extract(text: str, backends: list[Backend], *, from_picture: bool = False) -> RecipeDraft:
    """Ask each backend in turn; the first one that answers wins."""
    text = focus(text)
    prompt_text = (OCR_HINT + text) if from_picture else text
    failures = []
    for b in backends:
        try:
            data = _ask(b, prompt_text)
            break
        except AiUnavailable as e:
            failures.append(str(e))
    else:
        raise AiUnavailable(" ".join(failures) or "No AI helper is available.")

    def as_int(v):
        return v if isinstance(v, int) and v > 0 else None

    draft = RecipeDraft(
        title=str(data.get("title") or "").strip(),
        description=str(data.get("description") or "").strip(),
        servings=as_int(data.get("servings")),
        prep_minutes=as_int(data.get("prep_minutes")),
        cook_minutes=as_int(data.get("cook_minutes")),
        ingredients=[str(i).strip() for i in data.get("ingredients") or [] if str(i).strip()],
        sections=[(None, [str(s).strip() for s in data.get("steps") or [] if str(s).strip()])],
        notes=str(data.get("notes") or "").strip(),
        method="ai",
        engine=b.label,
    )
    if failures:
        draft.warnings.append(f"{failures[-1]} {b.label} was used instead.")

    # labelled values in the text beat the model's reading of them
    for key, value in metadata(text).items():
        if value is not None:
            setattr(draft, key, value)

    # small models occasionally invent an ingredient; keep only lines found in the source
    # OCR text has lost spaces and letters the model rightly restored, so be more forgiving there
    squash = (lambda s: "".join(s.lower().split())) if from_picture else str.lower
    cutoff = 70 if from_picture else 85
    source = squash(text)
    kept = [i for i in draft.ingredients if fuzz.partial_ratio(squash(i), source) >= cutoff]
    if len(kept) < len(draft.ingredients):
        dropped = len(draft.ingredients) - len(kept)
        draft.warnings.append(
            f"Left out {dropped} ingredient line{'s' if dropped > 1 else ''} that didn't appear in the original."
        )
        draft.ingredients = kept
    return draft
