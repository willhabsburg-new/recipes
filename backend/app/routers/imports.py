import threading

from fastapi import APIRouter, Depends, HTTPException, UploadFile, status
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.orm import Session

from ..auth import check_may_upload, current_user
from ..config import Settings, app_settings
from ..db import get_db
from ..models import User
from ..schemas import AiEngineStatus, ImportDraftOut, ImportStatus, ImportTextIn, ImportUrlIn
from ..services import ratelimit
from ..services.importer.ai import available
from ..services.importer.draft import RecipeDraft
from ..services.importer.fetch import FetchError
from ..services.importer.ocr import ocr_available
from ..services.importer.pipeline import ImportFailed, from_file, from_text, from_url
from .ingredients import resolve_lines

router = APIRouter(tags=["import"], dependencies=[Depends(current_user)])

MAX_FILE_BYTES = 25 * 1024 * 1024
MAX_PER_HOUR = 60
# reading a document or picture takes a lot of memory: one at a time
_busy = threading.Lock()


def _limit_imports(user: User = Depends(current_user)):
    ratelimit.limit("imports", user.id, MAX_PER_HOUR)


def _may_upload(user: User = Depends(current_user), settings: Settings = Depends(app_settings)):
    check_may_upload(user, settings)


def _run(read, *args):
    if not _busy.acquire(timeout=90):
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Another import is running. Try again shortly.")
    try:
        return read(*args)
    finally:
        _busy.release()


def _out(db: Session, draft: RecipeDraft) -> ImportDraftOut:
    return ImportDraftOut(
        title=draft.title[:200],
        description=draft.description,
        servings=draft.servings,
        prep_minutes=draft.prep_minutes,
        cook_minutes=draft.cook_minutes,
        instructions=draft.instructions_markdown(),
        tags=draft.tags,
        source_url=draft.source_url,
        image_url=draft.image_url,
        lines=resolve_lines(db, draft.ingredients),
        method=draft.method,
        engine=draft.engine,
        warnings=draft.warnings,
    )


def _fail(e: Exception) -> HTTPException:
    return HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(e))


@router.get("/import/status", response_model=ImportStatus)
def import_status(settings: Settings = Depends(app_settings)):
    up = available(settings.ai)
    return ImportStatus(
        ai_available=bool(up),
        ocr_available=ocr_available(),
        ai_model=up[0].label if up else None,
        engines=[AiEngineStatus(name=b.label, available=b in up) for b in settings.ai.backends],
    )


@router.post("/import/url", response_model=ImportDraftOut,
             dependencies=[Depends(_may_upload), Depends(_limit_imports)])
def import_url(body: ImportUrlIn, db: Session = Depends(get_db), settings: Settings = Depends(app_settings)):
    try:
        return _out(db, _run(from_url, body.url, settings.ai))
    except (ImportFailed, FetchError) as e:
        raise _fail(e) from None


@router.post("/import/file", response_model=ImportDraftOut,
             dependencies=[Depends(_may_upload), Depends(_limit_imports)])
async def import_file(file: UploadFile, db: Session = Depends(get_db), settings: Settings = Depends(app_settings)):
    data = await file.read(MAX_FILE_BYTES + 1)
    if len(data) > MAX_FILE_BYTES:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "That file is larger than 25 MB")
    try:
        # OCR and the AI take a while: off the event loop, so the app stays usable meanwhile
        draft = await run_in_threadpool(_run, from_file, file.filename or "", data, settings.ai)
        return _out(db, draft)
    except ImportFailed as e:
        raise _fail(e) from None


@router.post("/import/text", response_model=ImportDraftOut, dependencies=[Depends(_limit_imports)])
def import_text(body: ImportTextIn, db: Session = Depends(get_db), settings: Settings = Depends(app_settings)):
    try:
        return _out(db, _run(from_text, body.text, settings.ai))
    except ImportFailed as e:
        raise _fail(e) from None
