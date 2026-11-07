"""Plain text out of PDF, Word and HTML files."""

import io
import json
import re
from html.parser import HTMLParser

from docx import Document
from pypdf import PdfReader
from pypdf.errors import PdfReadError


class UnreadableDocument(Exception):
    pass


def pdf_text(data: bytes) -> str:
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            reader.decrypt("")  # many "protected" PDFs only restrict printing
        text = "\n".join(page.extract_text() or "" for page in reader.pages)
    except (PdfReadError, ValueError, KeyError) as e:
        raise UnreadableDocument(f"Couldn't read that PDF ({e}).") from None
    if len(text.strip()) < 40:
        raise UnreadableDocument(
            "That PDF has no text in it, it's probably a scan or photo. "
            "Try the original web page, or copy and paste the text instead."
        )
    return text


def docx_text(data: bytes) -> str:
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
    return "\n".join(lines)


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
