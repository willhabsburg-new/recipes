"""Download every recipe, or add the recipes from such a download. Admins only."""

from datetime import date

from fastapi import APIRouter, Depends, Response, UploadFile
from sqlalchemy.orm import Session

from ..auth import require_admin
from ..db import get_db
from ..models import User
from ..schemas import ImportReport
from ..services import transfer

router = APIRouter(prefix="/admin", tags=["transfer"], dependencies=[Depends(require_admin)])


@router.get("/export")
def export(db: Session = Depends(get_db)):
    name = f"recipes-{date.today():%Y-%m-%d}.zip"
    return Response(transfer.export(db), media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.post("/import", response_model=ImportReport)
def import_recipes(file: UploadFile, dry_run: bool = True, admin: User = Depends(require_admin),
                   db: Session = Depends(get_db)):
    return transfer.import_archive(db, file.file, admin, dry_run=dry_run)
