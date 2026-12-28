from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from ..auth import (
    check_lockout, client_ip, current_user, end_session, end_sessions, hash_password, record_failure,
    require_admin, start_session, use_code, verify_password,
)
from ..config import Settings, app_settings
from ..db import get_db
from ..models import Recipe, User, utcnow
from ..schemas import (
    AuthStatus, LoginIn, PasswordChange, SetupIn, TwoFactorConfirm, TwoFactorStart, TwoFactorStartOut,
    UserCreate, UserOut, UserUpdate,
)
from ..services import totp
from ..services.moderation import BANNED, bad_words

router = APIRouter(tags=["auth"])

CODE_REQUIRED = "Enter the code from your authenticator app"


def _email(s: str) -> str:
    return s.strip().lower()


def _user_out(user: User, settings: Settings) -> UserOut:
    out = UserOut.model_validate(user)
    out.needs_two_factor = settings.admin_2fa and user.is_admin and not user.totp_enabled
    out.has_password = user.password_hash is not None
    out.google = user.google_sub is not None
    out.name_flagged = bool(bad_words(user.name, settings))
    return out


def _needs_setup(db: Session, settings: Settings) -> bool:
    return settings.web_setup and not db.scalar(select(func.count(User.id)))


@router.get("/auth/status", response_model=AuthStatus)
def auth_status(request: Request, db: Session = Depends(get_db), settings: Settings = Depends(app_settings)):
    needs_setup = _needs_setup(db, settings)
    user = None
    if not needs_setup:
        try:
            user = _user_out(current_user(request, db), settings)
        except HTTPException:
            pass
    return AuthStatus(needs_setup=needs_setup, user=user, google=settings.google_enabled, contact=settings.contact)


@router.post("/auth/setup", response_model=UserOut, status_code=201)
def setup(body: SetupIn, response: Response, db: Session = Depends(get_db),
          settings: Settings = Depends(app_settings)):
    """Create the first (admin) account. Only works while there are no users, and only when
    web setup is allowed; on a public server use `python -m app.manage create-admin`."""
    if not _needs_setup(db, settings):
        raise HTTPException(status.HTTP_409_CONFLICT, "Setup has already been done")
    user = User(name=body.name.strip(), email=_email(body.email),
                password_hash=hash_password(body.password), is_admin=True)
    db.add(user)
    db.commit()
    start_session(db, response, user, settings)
    return _user_out(user, settings)


@router.post("/auth/login", response_model=UserOut)
def login(body: LoginIn, request: Request, response: Response, db: Session = Depends(get_db),
          settings: Settings = Depends(app_settings)):
    email, ip = _email(body.email), client_ip(request, settings)
    # locking the row makes parallel guesses queue up, so they can't all slip under the limit
    user = db.scalar(select(User).where(User.email == email).with_for_update())
    check_lockout(db, email, ip)
    if not verify_password(user.password_hash if user else None, body.password) or not user.is_active:
        record_failure(db, email, ip)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Wrong email or password")
    if user.totp_enabled:
        if not body.code:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, CODE_REQUIRED)
        if not use_code(user, body.code):
            record_failure(db, email, ip)
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "That code didn't work")
    start_session(db, response, user, settings)
    return _user_out(user, settings)


@router.post("/auth/logout", status_code=204)
def logout(request: Request, response: Response, db: Session = Depends(get_db)):
    end_session(db, request, response)


@router.get("/auth/me", response_model=UserOut)
def me(user: User = Depends(current_user), settings: Settings = Depends(app_settings)):
    return _user_out(user, settings)


def _confirm_password(db: Session, request: Request, settings: Settings, user: User, password: str) -> None:
    """Re-entering the password is limited like signing in, or a stolen session could guess it."""
    ip = client_ip(request, settings)
    check_lockout(db, user.email, ip)
    if not verify_password(user.password_hash, password):
        record_failure(db, user.email, ip)
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Current password is wrong")


@router.post("/auth/password", status_code=204)
def change_password(body: PasswordChange, request: Request, user: User = Depends(current_user),
                    db: Session = Depends(get_db), settings: Settings = Depends(app_settings)):
    _confirm_password(db, request, settings, user, body.current_password)
    user = db.merge(user)
    user.password_hash = hash_password(body.new_password)
    end_sessions(db, user.id, keep=request)
    db.commit()


@router.post("/auth/2fa/start", response_model=TwoFactorStartOut)
def two_factor_start(body: TwoFactorStart, request: Request, user: User = Depends(current_user),
                     db: Session = Depends(get_db), settings: Settings = Depends(app_settings)):
    _confirm_password(db, request, settings, user, body.password)
    user = db.merge(user)
    if user.totp_enabled:
        raise HTTPException(status.HTTP_409_CONFLICT, "Two-factor codes are already on")
    user.totp_secret = totp.new_secret()
    db.commit()
    link = totp.uri(user.totp_secret, user.email)
    return TwoFactorStartOut(secret=user.totp_secret, uri=link, qr=totp.qr_data_url(link))


@router.post("/auth/2fa/confirm", status_code=204)
def two_factor_confirm(body: TwoFactorConfirm, request: Request, user: User = Depends(current_user),
                       db: Session = Depends(get_db)):
    user = db.merge(user)
    if user.totp_enabled or not use_code(user, body.code):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "That code didn't work")
    user.totp_enabled = True
    end_sessions(db, user.id, keep=request)
    db.commit()


@router.get("/users", response_model=list[UserOut])
def list_users(_: User = Depends(require_admin), db: Session = Depends(get_db),
               settings: Settings = Depends(app_settings)):
    return [_user_out(u, settings) for u in db.scalars(select(User).order_by(User.name))]


@router.post("/users", response_model=UserOut, status_code=201)
def create_user(body: UserCreate, _: User = Depends(require_admin), db: Session = Depends(get_db),
                settings: Settings = Depends(app_settings)):
    email = _email(body.email)
    if db.scalar(select(User).where(User.email == email)):
        raise HTTPException(status.HTTP_409_CONFLICT, "That email is already in use")
    user = User(name=body.name.strip(), email=email, password_hash=hash_password(body.password),
                is_admin=body.is_admin)
    db.add(user)
    db.commit()
    return _user_out(user, settings)


@router.patch("/users/{user_id}", response_model=UserOut)
def update_user(user_id: int, body: UserUpdate, request: Request, admin: User = Depends(require_admin),
                db: Session = Depends(get_db), settings: Settings = Depends(app_settings)):
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such user")
    own = user.id == admin.id
    if body.name is not None:
        user.name = body.name.strip()
    if body.is_admin and not (user.password_hash or body.password):
        # Google sign-in is refused for admins, so they need another way in
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Set a password for them first: admins sign in with one")
    if body.can_upload is not None:
        user.can_upload = body.can_upload
    if body.is_admin is not None:
        if own and not body.is_admin:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "You can't remove your own admin rights")
        user.is_admin = body.is_admin
    if body.is_active is not None:
        if own and not body.is_active:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "You can't disable yourself")
        user.is_active = body.is_active
        # banning takes their recipes off the site; unbanning brings those back
        if body.is_active:
            db.execute(update(Recipe).where(Recipe.created_by == user.id, Recipe.hidden_reason == BANNED)
                       .values(hidden_at=None, hidden_reason=None, updated_at=Recipe.updated_at))
        else:
            db.execute(update(Recipe).where(Recipe.created_by == user.id, Recipe.hidden_at.is_(None))
                       .values(hidden_at=utcnow(), hidden_reason=BANNED, updated_at=Recipe.updated_at))
    if body.password:
        user.password_hash = hash_password(body.password)
    if body.reset_two_factor:
        user.totp_enabled, user.totp_secret, user.totp_last_step = False, None, None
    if body.password or body.reset_two_factor or body.is_active is False:
        end_sessions(db, user.id, keep=request if own else None)
    db.commit()
    return _user_out(user, settings)


@router.delete("/users/{user_id}", status_code=204)
def delete_user(user_id: int, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    if user_id == admin.id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "You can't delete yourself")
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such user")
    if user.google_sub or not user.is_active:
        # a removed account could simply sign up again
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Ban them instead, or they could sign up again")
    db.delete(user)
    db.commit()
