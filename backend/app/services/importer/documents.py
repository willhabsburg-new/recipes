"""Plain text out of PDF, Word and HTML files."""

import io
import json
import re
import zipfile
from html.parser import HTMLParser

from docx import Document
from pypdf import PdfReader
from pypdf.errors import PdfReadError

from . import ocr
from .ocr import UnreadableDocument


# limits so a small file can't expand to fill the server's memory
MAX_PDF_PAGES = 50
MAX_DOCX_UNPACKED = 100 * 1024 * 1024


# A document with less text than this may really be a picture of the recipe
SHORT_TEXT = 200


def _with_pictures(text: str, images: list[bytes], no_text_message: str) -> tuple[str, bool]:
    """The document's text, using OCR on its pictures if it has little text of its own.

    Returns the text and whether any of it came from a picture.
    """
    if len(text.strip()) >= SHORT_TEXT or not images:
        if len(text.strip()) < ocr.MIN_TEXT:
            raise UnreadableDocument(no_text_message)
        return text, False
    if not ocr.ocr_available():
        if len(text.strip()) >= ocr.MIN_TEXT:
            return text, False
        raise UnreadableDocument(ocr.NOT_INSTALLED)
    read = ocr.images_text(images)
    combined = "\n".join(part for part in (text.strip(), read) if part)
    if len(combined) < ocr.MIN_TEXT:
        raise UnreadableDocument(no_text_message)
    return combined, bool(read)


def _pdf_images(reader: PdfReader) -> list[bytes]:
    images: list[bytes] = []
    for page in reader.pages[: ocr.MAX_IMAGES]:
        try:
            images.extend(img.data for img in page.images)
        except Exception:  # pypdf raises many types on odd image encodings; just skip that page
            continue
    return images


def pdf_text(data: bytes) -> tuple[str, bool]:
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            reader.decrypt("")  # many "protected" PDFs only restrict printing
        if len(reader.pages) > MAX_PDF_PAGES:
            raise UnreadableDocument(f"That PDF has more than {MAX_PDF_PAGES} pages. Save just the recipe's pages.")
        text = "\n".join(page.extract_text() or "" for page in reader.pages)
    except (PdfReadError, ValueError, KeyError) as e:
        raise UnreadableDocument(f"Couldn't read that PDF ({e}).") from None
    return _with_pictures(text, _pdf_images(reader) if len(text.strip()) < SHORT_TEXT else [],
                          "That PDF has no readable text, even in its pictures (a scan of handwriting, perhaps). "
                          "Try the original web page, or copy and paste the text instead.")


_BLIP = "{http://schemas.openxmlformats.org/drawingml/2006/main}blip"
_EMBED = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}embed"


def _docx_images(doc) -> list[bytes]:
    """Pictures in the order they appear in the document."""
    images = []
    for blip in doc.element.body.iter(_BLIP):
        part = doc.part.related_parts.get(blip.get(_EMBED))
        if part is not None:
            images.append(part.blob)
    return images


def docx_text(data: bytes) -> tuple[str, bool]:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            unpacked = sum(info.file_size for info in archive.infolist())
    except zipfile.BadZipFile:
        unpacked = 0  # not a zip at all; python-docx says so below
    if unpacked > MAX_DOCX_UNPACKED:
        raise UnreadableDocument("That Word document is too large once unpacked.")
    try:
        doc = Document(io.BytesIO(data))
    except Exception as e:  # python-docx raises several unrelated types for bad files
        raise UnreadableDocument(f"Couldn't read that Word document ({e.__class__.__name__}).") from None
    lines = [p.text for p in doc.paragraphs]
    for table in doc.tables:  # recipe cards are often laid out as tables
        for row in table.rows:
            cells = []
            for cell in row.cells:
                if cell.text not in cells:  # merged cells repeat their text
                    cells.append(cell.text)
            lines.extend(cells)
    return _with_pictures("\n".join(lines), _docx_images(doc), "That Word document has no readable text in it.")


_SKIP_TAGS = {"script", "style", "noscript", "svg", "nav", "header", "footer", "aside", "form", "button",
              "iframe", "template", "select"}
_BLOCK_TAGS = {"p", "div", "li", "br", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "section", "article",
               "ul", "ol", "table", "dt", "dd", "blockquote"}


class _PageParser(HTMLParser):
    """One pass over a page: visible text (minus page furniture), JSON-LD blocks, and metadata."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.jsonld: list[str] = []
        self.meta: dict[str, str] = {}
        self.title = ""
        self._skip = 0
        self._in_jsonld = False
        self._in_title = False
        self._buf: list[str] = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "script" and (a.get("type") or "").lower() == "application/ld+json":
            self._in_jsonld = True
            self._buf = []
            return
        if tag == "meta":
            key = a.get("property") or a.get("name")
            if key and a.get("content"):
                self.meta.setdefault(key.lower(), a["content"])
        if tag == "title":
            self._in_title = True
        if tag in _SKIP_TAGS:
            self._skip += 1
        elif tag in _BLOCK_TAGS:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if self._in_jsonld and tag == "script":
            self.jsonld.append("".join(self._buf))
            self._in_jsonld = False
            return
        if tag == "title":
            self._in_title = False
        if tag in _SKIP_TAGS and self._skip:
            self._skip -= 1
        elif tag in _BLOCK_TAGS:
            self.parts.append("\n")

    def handle_data(self, data):
        if self._in_jsonld:
            self._buf.append(data)
        elif self._in_title:
            self.title += data
        elif not self._skip:
            self.parts.append(data)


class Page:
    def __init__(self, html: str) -> None:
        p = _PageParser()
        p.feed(html)
        p.close()
        text = "".join(p.parts)
        self.text = re.sub(r"[ \t\r\f\v]+", " ", text)
        self.text = re.sub(r"\n\s*\n+", "\n", self.text).strip()
        self.meta = p.meta
        self.title = p.title.strip()
        self.jsonld = []
        for raw in p.jsonld:
            try:
                self.jsonld.append(json.loads(raw))
            except json.JSONDecodeError:
                continue  # some sites ship broken JSON-LD; the text fallback still works

    @property
    def image(self) -> str | None:
        return self.meta.get("og:image") or self.meta.get("twitter:image")
