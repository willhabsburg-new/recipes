"""Sign in with Google. Both ends are ordinary page visits, so problems come back to the app as
a short code in the address rather than as an error response."""

import secrets

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import RedirectResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..auth import start_session
from ..config import Settings, app_settings
from ..db import get_db
from ..models import User
from ..services import google
from ..services.moderation import bad_words

router = APIRouter(prefix="/auth/google", tags=["auth"])
COOKIE = "recipe_google"
PATH = "/api/auth/google"


def _configured(settings: Settings = Depends(app_settings)) -> Settings:
    if not settings.google_enabled:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Google sign-in is not set up")
    return settings


@router.get("/start")
def start(settings: Settings = Depends(_configured)):
    state, nonce, verifier = (secrets.token_urlsafe(32) for _ in range(3))
    response = RedirectResponse(google.auth_url(settings, state, nonce, verifier), status.HTTP_302_FOUND)
    # ties Google's answer to this browser, so nobody can sign someone else into their account
    response.set_cookie(COOKIE, f"{state}.{nonce}.{verifier}", max_age=600, httponly=True, samesite="lax",
                        secure=settings.cookie_secure, path=PATH)
    return response


class _Refused(Exception):
    pass


def _account(db: Session, data: dict, settings: Settings) -> User:
    if not db.scalar(select(func.count(User.id))):
        raise _Refused("failed")  # the first account has to be the admin's
    email = data["email"].strip().lower()[:255]
    user = db.scalar(select(User).where(User.google_sub == data["sub"]))
    if not user:
        user = db.scalar(select(User).where(User.email == email))
        if user:
            if not user.is_active:
                raise _Refused("banned")
            # joining an existing account: only when Google is certain who owns the address
            if user.google_sub or not google.owns_address(data):
                raise _Refused("password")
    if user:
        if not user.is_active:
            raise _Refused("banned")
        if user.is_admin or user.totp_enabled:  # Google must not be a way around two-factor codes
            raise _Refused("password")
        user.google_sub = data["sub"]
        return user
    name = str(data.get("name") or "").strip()[:100]
    if not name or "@" in name or bad_words(name, settings):
        name = "A cook"  # shown to everyone, so never the email address
    user = User(name=name, email=email, google_sub=data["sub"], can_upload=settings.new_users_can_upload)
    db.add(user)
    db.flush()
    return user


@router.get("/callback")
def callback(request: Request, code: str = "", state: str = "", db: Session = Depends(get_db),
             settings: Settings = Depends(_configured)):
    def back(to: str) -> RedirectResponse:
        response = RedirectResponse(to, status.HTTP_302_FOUND)
        response.delete_cookie(COOKIE, path=PATH)
        return response

    parts = request.cookies.get(COOKIE, "").split(".")
    if len(parts) != 3 or not code or not secrets.compare_digest(parts[0].encode(), state.encode()):
        return back("/?signin=failed")  # includes pressing Cancel at Google
    try:
        user = _account(db, google.claims(settings, code, parts[2], parts[1]), settings)
    except google.GoogleError:
        return back("/?signin=failed")
    except _Refused as e:
        return back(f"/?signin={e}")
    response = back("/")
    start_session(db, response, user, settings)
    return response
