"""Jobs done from your own computer, with the database owner's connection in DATABASE_URL.

    python -m app.manage migrate          create or update the tables
    python -m app.manage setup-app-role   create the restricted role the web app connects as
    python -m app.manage create-admin     add an admin account
    python -m app.manage reset-2fa EMAIL  for a lost phone
    python -m app.manage purge-user EMAIL permanently erase someone's recipes and photos, and ban them
    python -m app.manage export-sqlite OLD.db OUT.zip
                                          convert the old SQLite database to an import file
"""

import argparse
import getpass
import secrets
import sys
from pathlib import Path

from sqlalchemy import delete, select, text
from sqlalchemy.engine import make_url

from .auth import MIN_PASSWORD, hash_password
from .config import get_settings
from .db import get_engine, init_engine, session_factory
from .models import User, UserSession
from .services import archive, sqlite_export
from .services.dbsecurity import APP_ROLE, secure
from .services.purge import purge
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


def purge_user(email: str) -> None:
    with session_factory() as db:
        user = db.scalar(select(User).where(User.email == email.strip().lower()))
        if not user:
            sys.exit("No such user.")
        if user.is_admin:
            sys.exit("That's an admin. Remove their admin rights first.")
        print(f"This permanently erases every recipe and photo added by {user.name} <{user.email}>.")
        if input("Type their email address to go ahead: ").strip().lower() != user.email:
            sys.exit("Nothing was changed.")
        recipes, photos = purge(db, user)
        db.commit()
    print(f"Erased {recipes} recipes and {photos} photos. The account is banned.")


def export_sqlite(source: str, target: str) -> None:
    data, count, warnings = sqlite_export.convert(Path(source))
    archive.save(Path(target), data)
    for warning in warnings:
        print(f"Warning: {warning}")
    print(f"Wrote {count} recipes to {target}")


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m app.manage", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["migrate", "setup-app-role", "create-admin", "reset-2fa", "purge-user", "export-sqlite"])
    parser.add_argument("args", nargs="*", help="EMAIL for reset-2fa and purge-user; OLD.db OUT.zip for export-sqlite")
    args = parser.parse_args()
    if args.command == "export-sqlite":  # reads a file: no database server involved
        if len(args.args) != 2:
            parser.error("export-sqlite needs the old database and the file to write")
        return export_sqlite(*args.args)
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
    elif len(args.args) != 1:
        parser.error(f"{args.command} needs an email address")
    elif args.command == "purge-user":
        purge_user(args.args[0])
    else:
        reset_2fa(args.args[0])


if __name__ == "__main__":
    main()
