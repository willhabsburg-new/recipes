"""Pick the cheapest method that works for each kind of source."""

from .ai import AiSettings, AiUnavailable, Backend, available, extract
from .documents import Page, UnreadableDocument, docx_text, pdf_text
from .draft import RecipeDraft
from .fetch import MAX_PAGE_BYTES, fetch
from .ocr import image_text, is_image
from .repair import repair_draft
from .structured import draft_from_jsonld, find_recipe
from .text import by_headings, clean, guess_title


class ImportFailed(Exception):
    pass


def _tried(ai: AiSettings) -> str:
    hints = []
    for b in ai.backends:
        if b.kind == "llamacpp":
            hints.append(f"llama-server at {b.url} isn't answering")
        else:
            hints.append(f"check that Ollama is running and has the model (ollama pull {b.model})")
    return f" ({'; '.join(hints)})" if hints else ""


OCR_WARNING = "Read from a picture. Check the quantities closely: fractions like 1/2 are easy to misread."


def _read_with_ai(text: str, backends: list[Backend], from_picture: bool) -> RecipeDraft:
    try:
        draft = extract(text, backends, from_picture=from_picture)
    except AiUnavailable as e:
        raise ImportFailed(str(e)) from None
    if not draft.ingredients:
        raise ImportFailed("Couldn't find a recipe in that.")
    if not draft.title:
        draft.title = guess_title(text.split("\n"))
    return draft


def from_text(text: str, ai: AiSettings, *, from_picture: bool = False) -> RecipeDraft:
    cleaned, url = clean(text)
    if len(cleaned) < 30:
        raise ImportFailed("There isn't enough text there to find a recipe in.")
    draft = by_headings(cleaned)
    if draft is None:
        backends = available(ai)
        if not backends:
            raise ImportFailed(
                f"This layout needs the AI helper, which isn't available{_tried(ai)}. You can also paste "
                "the text with “Ingredients” and “Instructions” headings."
            )
        draft = _read_with_ai(cleaned, backends, from_picture)
    elif from_picture:
        repair_draft(draft)
    draft.source_url = draft.source_url or url
    if from_picture:
        draft.title = draft.title.strip(" :;.,-_|'\"")  # specks around decorative lettering
        draft.warnings.insert(0, OCR_WARNING)
    return draft


def from_file(filename: str, data: bytes, ai: AiSettings) -> RecipeDraft:
    name = filename.lower()
    from_picture = False
    try:
        if name.endswith(".pdf") or data[:5] == b"%PDF-":
            text, from_picture = pdf_text(data)
        elif name.endswith(".docx") or data[:2] == b"PK":
            text, from_picture = docx_text(data)
        elif name.endswith(".doc"):
            raise ImportFailed("Old .doc files can't be read. Open it in Word and save as .docx, or as PDF.")
        elif name.endswith((".html", ".htm")):
            return from_html(data.decode("utf-8", "replace"), None, ai)
        elif name.endswith((".heic", ".heif")):
            raise ImportFailed("HEIC photos can't be read. Export it as JPEG or PNG first.")
        elif is_image(name, data):
            text, from_picture = image_text(data), True
        elif name.endswith((".txt", ".md")):
            text = data.decode("utf-8", "replace")
        else:
            raise ImportFailed("That file type isn't supported. Use a PDF, a Word .docx file, a picture, or a web link.")
    except UnreadableDocument as e:
        raise ImportFailed(str(e)) from None
    return from_text(text, ai, from_picture=from_picture)


def from_html(html: str, url: str | None, ai: AiSettings) -> RecipeDraft:
    page = Page(html)
    node = find_recipe(page.jsonld)
    draft = draft_from_jsonld(node) if node else None
    if not draft or not draft.ingredients:
        draft = from_text(page.text, ai)
        draft.title = draft.title if draft.method == "ai" else (page.meta.get("og:title") or draft.title)
    draft.title = draft.title or page.meta.get("og:title") or page.title
    draft.image_url = draft.image_url or page.image
    draft.source_url = url or draft.source_url
    return draft


def from_url(url: str, ai: AiSettings) -> RecipeDraft:
    url = url.strip()
    if "://" not in url:
        url = "https://" + url
    body, content_type, final_url = fetch(url, max_bytes=MAX_PAGE_BYTES)
    if "pdf" in content_type or body[:5] == b"%PDF-" or content_type.startswith("image/"):
        draft = from_file("download.pdf" if "pdf" in content_type or body[:5] == b"%PDF-" else "download.jpg", body, ai)
        draft.source_url = final_url
        return draft
    charset = "utf-8"
    if "charset=" in content_type:
        charset = content_type.split("charset=")[-1].split(";")[0].strip() or "utf-8"
    try:
        html = body.decode(charset, "replace")
    except LookupError:
        html = body.decode("utf-8", "replace")
    return from_html(html, final_url, ai)
