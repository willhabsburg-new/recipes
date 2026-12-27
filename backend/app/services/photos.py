"""Photos live in the database (Render's disk doesn't survive a deploy), shrunk first."""

import io
import uuid

from fastapi import HTTPException, status
from PIL import Image, ImageOps, UnidentifiedImageError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import RecipePhoto, User

MAX_EDGE = 1600
MAX_PIXELS = 40_000_000  # decoding more would use too much of a small server's memory
# total stored per person. Old photos are kept for history, so this counts those too
QUOTA_BYTES = 50 * 1024 * 1024
FORMATS = ("JPEG", "PNG", "WEBP", "GIF")


def shrink(data: bytes) -> bytes:
    """Any accepted picture as a modest WebP. Also drops location data and anything hidden
    after the image."""
    bad = HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "Photos must be JPEG, PNG, WebP or GIF")
    try:
        with Image.open(io.BytesIO(data), formats=FORMATS) as source:
            if source.width * source.height > MAX_PIXELS:
                raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "That photo has too many pixels")
            img = ImageOps.exif_transpose(source)
            img = img.convert("RGBA" if img.has_transparency_data else "RGB")
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        raise bad from None
    img.thumbnail((MAX_EDGE, MAX_EDGE))
    out = io.BytesIO()
    img.save(out, "WEBP", quality=82)
    return out.getvalue()


def store(db: Session, recipe_id: int, data: bytes, user: User, *, quota: bool = True) -> str:
    webp = shrink(data)
    used = db.scalar(select(func.coalesce(func.sum(RecipePhoto.size), 0)).where(RecipePhoto.uploaded_by == user.id))
    if quota and used + len(webp) > QUOTA_BYTES:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "You've used all your photo space")
    photo = RecipePhoto(id=str(uuid.uuid4()), recipe_id=recipe_id, content_type="image/webp", data=webp,
                        size=len(webp), uploaded_by=user.id)
    db.add(photo)
    db.flush()
    return photo.id
