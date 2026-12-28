import hashlib
import logging
import secrets
from datetime import UTC, datetime, timedelta

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError
from fastapi import Depends, HTTPException, Request, Response, status
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from .config import Settings
from .db import get_db
from .models import LoginFailure, User, UserSession
from .services import totp

log = logging.getLogger(__name__)
COOKIE_NAME = "recipe_session"
MIN_PASSWORD = 12
MAX_PASSWORD = 128
_hasher = PasswordHasher()
# checked when there's no such user, so the reply takes as long either way
_DUMMY_HASH = _hasher.hash(secrets.token_urlsafe(16))

LOCKOUT = timedelta(minutes=15)
# wrong tries within LOCKOUT before refusing more
PER_EMAIL_AND_IP = 5
PER_IP = 20
PER_EMAIL = 30  # higher, so a stranger can't easily lock someone out


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str | None, password: str) -> bool:
    try:
        return _hasher.verify(password_hash or _DUMMY_HASH, password) and password_hash is not None
    except (VerifyMismatchError, InvalidHashError):
        return False


def client_ip(request: Request, settings: Settings) -> str:
    # each proxy appends the address it heard from, so count from the right: anything further
    # left was written by the client and can't be trusted
    if settings.proxy_hops:
        hops = [h.strip() for h in request.headers.get("x-forwarded-for", "").split(",") if h.strip()]
        if len(hops) >= settings.proxy_hops:
            return hops[-settings.proxy_hops][:64]
    return request.client.host if request.client else "unknown"


def check_lockout(db: Session, email: str, ip: str) -> None:
    since = datetime.now(UTC) - LOCKOUT
    for limit, conditions in (
        (PER_EMAIL_AND_IP, (LoginFailure.email == email, LoginFailure.ip == ip)),
        (PER_IP, (LoginFailure.ip == ip,)),
        (PER_EMAIL, (LoginFailure.email == email,)),
    ):
        count = db.scalar(select(func.count()).select_from(LoginFailure).where(LoginFailure.at > since, *conditions))
        if count >= limit:
            raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS,
                                "Too many wrong tries. Wait 15 minutes and try again.")


def record_failure(db: Session, email: str, ip: str) -> None:
    log.warning("Failed sign-in from %s", ip)  # the address the lockout sees; see DEPLOY.md
    db.execute(delete(LoginFailure).where(LoginFailure.at < datetime.now(UTC) - timedelta(days=30)))
    db.add(LoginFailure(email=email, ip=ip))
    db.commit()


def use_code(user: User, code: str) -> bool:
    """Check a two-factor code and mark it used. The caller commits."""
    step = totp.matching_step(user.totp_secret, code) if user.totp_secret else None
    if step is None or (user.totp_last_step is not None and step <= user.totp_last_step):
        return False
    user.totp_last_step = step
    return True


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def start_session(db: Session, response: Response, user: User, settings: Settings) -> None:
    token = secrets.token_urlsafe(32)
    expires = datetime.now(UTC) + timedelta(days=settings.session_days)
    db.add(UserSession(token_hash=_token_hash(token), user_id=user.id, expires_at=expires))
    db.execute(delete(UserSession).where(UserSession.expires_at < datetime.now(UTC)))
    db.commit()
    response.set_cookie(
        COOKIE_NAME,
        token,
        max_age=settings.session_days * 86400,
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
        path="/",
    )


def end_sessions(db: Session, user_id: int, *, keep: Request | None = None) -> None:
    """Sign a user out everywhere, optionally except the browser making this request."""
    stmt = delete(UserSession).where(UserSession.user_id == user_id)
    if keep is not None and (token := keep.cookies.get(COOKIE_NAME)):
        stmt = stmt.where(UserSession.token_hash != _token_hash(token))
    db.execute(stmt)


def end_session(db: Session, request: Request, response: Response) -> None:
    token = request.cookies.get(COOKIE_NAME)
    if token:
        db.execute(delete(UserSession).where(UserSession.token_hash == _token_hash(token)))
        db.commit()
    response.delete_cookie(COOKIE_NAME, path="/")


def current_user(request: Request, db: Session = Depends(get_db)) -> User:
    token = request.cookies.get(COOKIE_NAME)
    if token:
        sess = db.scalar(select(UserSession).where(UserSession.token_hash == _token_hash(token)))
        if sess and sess.expires_at > datetime.now(UTC) and sess.user.is_active:
            return sess.user
    raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not signed in")


def has_admin_powers(user: User, settings: Settings) -> bool:
    return user.is_admin and (user.totp_enabled or not settings.admin_2fa)


def check_may_upload(user: User, settings: Settings) -> None:
    if not (user.can_upload or has_admin_powers(user, settings)):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "An admin hasn't approved you to upload pictures and files")


def require_admin(request: Request, user: User = Depends(current_user)) -> User:
    if not user.is_admin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Admins only")
    if not has_admin_powers(user, request.app.state.settings):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Set up two-factor codes in Settings first")
    return user
