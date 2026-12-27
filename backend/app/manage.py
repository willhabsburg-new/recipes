"""Jobs done from your own computer, with the database owner's connection in DATABASE_URL.

    python -m app.manage migrate          create or update the tables
    python -m app.manage setup-app-role   create the restricted role the web app connects as
    python -m app.manage create-admin     add an admin account
    python -m app.manage reset-2fa EMAIL  for a lost phone
"""

import argparse
import getpass
import secrets
import sys

from sqlalchemy import delete, select, text
from sqlalchemy.engine import make_url

from .auth import MIN_PASSWORD, hash_password
from .config import get_settings
from .db import get_engine, init_engine, session_factory
from .models import User, UserSession
from .services.dbsecurity import APP_ROLE, secure
from .setup_db import upgrade


def setup_app_role() -> None:
    password = secrets.token_urlsafe(32)  # letters, digits, - and _: nothing to escape in a URL
    with get_engine().begin() as conn:
        exists = conn.scalar(text("SELECT 1 FROM pg_roles WHERE rolname = :n"), {"n": APP_ROLE})
        verb = "ALTER" if exists else "CREATE"
        # the password is our own URL-safe text, so it can't break out of the quotes
        conn.exec_driver_sql(f"{verb} ROLE {APP_ROLE} LOGIN PASSWORD '{password}'")
        secure(conn)
    url = make_url(get_settings().database_url)
    # Supabase's pooler wants "role.project-ref" as the user name
    _, dot, project = (url.username or "").partition(".")
    app_url = url.set(drivername="postgresql", username=APP_ROLE + dot + project, password=password)
    print("The web app's DATABASE_URL (put it in Render; it is not shown again):\n")
    print(app_url.render_as_string(hide_password=False))


def create_admin() -> None:
    name = input("Name: ").strip()
    email = input("Email: ").strip().lower()
    password = getpass.getpass(f"Password (at least {MIN_PASSWORD} characters): ")
    if not name or not email or len(password) < MIN_PASSWORD:
        sys.exit("Name, email and a long enough password are all needed.")
    with session_factory() as db:
        if db.scalar(select(User).where(User.email == email)):
            sys.exit("That email is already in use.")
        db.add(User(name=name, email=email, password_hash=hash_password(password), is_admin=True))
        db.commit()
    print("Admin created.")


def reset_2fa(email: str) -> None:
    with session_factory() as db:
        user = db.scalar(select(User).where(User.email == email.strip().lower()))
        if not user:
            sys.exit("No such user.")
        user.totp_enabled, user.totp_secret, user.totp_last_step = False, None, None
        db.execute(delete(UserSession).where(UserSession.user_id == user.id))
        db.commit()
    print("Two-factor codes reset. They'll be set up again at the next sign-in.")


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m app.manage", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["migrate", "setup-app-role", "create-admin", "reset-2fa"])
    parser.add_argument("email", nargs="?")
    args = parser.parse_args()
    url = get_settings().database_url
    init_engine(url)
    host = make_url(url).host
    print(f"Database: {make_url(url).database} on {host}", file=sys.stderr)
    if args.command == "migrate":
        upgrade(url)
        print("Database is up to date.")
    elif args.command == "setup-app-role":
        setup_app_role()
    elif args.command == "create-admin":
        create_admin()
    elif not args.email:
        parser.error("reset-2fa needs an email address")
    else:
        reset_2fa(args.email)


if __name__ == "__main__":
    main()
