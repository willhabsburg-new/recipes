"""Text out of pictures, with Tesseract.

Tesseract is a separate program that only runs during an import, so it holds no memory the
rest of the time. It reads printed text; handwriting mostly comes out as nonsense.
"""

import io
import os
import re
import shutil
import subprocess

from PIL import Image, ImageOps, UnidentifiedImageError

IMAGE_EXTENSIONS = (".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".tif", ".tiff")
_SIGNATURES = (b"\xff\xd8\xff", b"\x89PNG", b"GIF8", b"BM", b"II*\x00", b"MM\x00*")

MIN_TEXT = 40  # fewer characters than this isn't a recipe
TIMEOUT = 120
MAX_IMAGES = 10  # per document
MAX_PIXELS = 40_000_000  # decoding more would use too much of a small server's memory
MIN_EDGE = 300  # anything smaller is a logo or an icon
# (longest edge, Tesseract thresholding method). No single setting reads everything: the default
# (0) handles white-on-colour headings, Sauvola (2) handles shadows and creases in photos of paper,
# and the best size varies. Each read takes a second or two, so try them all and keep the best.
READINGS = ((3500, 0), (3500, 2), (2400, 2), (2400, 0))
MAX_ENLARGE = 3.0


_HEADING = re.compile(r"^\W*(ingredients|instructions|directions|method|preparation)\b", re.I | re.M)
_QUANTITY_LINE = re.compile(r"^\W*[\d½¼¾⅓⅔]", re.M)


class UnreadableDocument(Exception):
    pass


NOT_INSTALLED = ("Reading pictures isn't available on this server. It needs Tesseract "
                 "(sudo apt install tesseract-ocr).")


def _binary() -> str:
    return os.environ.get("RECIPE_TESSERACT", "tesseract")


def ocr_available() -> bool:
    return shutil.which(_binary()) is not None


def is_image(filename: str, data: bytes) -> bool:
    return (
        filename.lower().endswith(IMAGE_EXTENSIONS)
        or data.startswith(_SIGNATURES)
        or (data[:4] == b"RIFF" and data[8:12] == b"WEBP")
    )


def _prepare(data: bytes, size: int = READINGS[0][0]) -> bytes | None:
    """A clean greyscale PNG for Tesseract, or None if it isn't a usable picture."""
    try:
        with Image.open(io.BytesIO(data)) as source:
            if source.width * source.height > MAX_PIXELS:
                return None
            img = ImageOps.exif_transpose(source).convert("L")
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        return None
    longest = max(img.size)
    if longest < MIN_EDGE:
        return None
    scale = min(MAX_ENLARGE, size / longest)
    if scale != 1.0:
        img = img.resize((round(img.width * scale), round(img.height * scale)), Image.Resampling.LANCZOS)
    out = io.BytesIO()
    ImageOps.autocontrast(img).save(out, "PNG")
    return out.getvalue()


def _tesseract(png: bytes, threshold: int = 0) -> str:
    try:
        done = subprocess.run(
            [_binary(), "stdin", "stdout", "-l", "eng", "--oem", "1", "--psm", "3", "--dpi", "300",
             "-c", f"thresholding_method={threshold}"],
            input=png,
            capture_output=True,
            timeout=TIMEOUT,
            env=os.environ | {"OMP_THREAD_LIMIT": "2"},  # leave the rest of a small server free
        )
    except FileNotFoundError:
        raise UnreadableDocument(NOT_INSTALLED) from None
    except subprocess.TimeoutExpired:
        raise UnreadableDocument("Reading that picture took too long.") from None
    if done.returncode != 0:
        raise UnreadableDocument("Couldn't read the text in that picture.")
    return done.stdout.decode("utf-8", "replace").strip()


def _score(text: str) -> int:
    """How much a reading looks like a recipe: its headings and lines that start with a quantity."""
    # finding both headings outweighs any line count: it's what lets the import skip the AI
    kinds = {h.lower() == "ingredients" for h in _HEADING.findall(text)}
    return len(kinds) * 100 + len(_QUANTITY_LINE.findall(text))


def _read(data: bytes) -> str:
    best = ""
    for size, threshold in READINGS:
        if png := _prepare(data, size):
            text = _tesseract(png, threshold)
            if _score(text) > _score(best) or not best:
                best = text
    return best


def images_text(images: list[bytes]) -> str:
    """Text from each usable picture, in order. Pictures that aren't readable are skipped."""
    return "\n".join(t for t in map(_read, images[:MAX_IMAGES]) if t)


def image_text(data: bytes) -> str:
    if _prepare(data) is None:
        raise UnreadableDocument("That picture couldn't be opened, or it's too small to read.")
    text = images_text([data])
    if len(text) < MIN_TEXT:
        raise UnreadableDocument(
            "Couldn't find printed text in that picture. Handwriting can't be read; "
            "a sharper, straight-on photo may help with print."
        )
    return text
