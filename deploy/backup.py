"""Save an encrypted copy of the database on this computer and keep the last N.

    BACKUP_DATABASE_URL=postgresql://... BACKUP_PASSPHRASE_FILE=~/.config/recipe-box/passphrase \
        python deploy/backup.py [--keep 14] [--dest ~/recipe-backups]

Needs pg_dump (at least as new as the server's PostgreSQL) and gpg. To restore, see DEPLOY.md.
"""

import argparse
import os
import subprocess
from datetime import datetime
from pathlib import Path
from urllib.parse import unquote, urlsplit, urlunsplit


def connection(url: str) -> tuple[str, dict]:
    """Take the password out of the URL, so it doesn't show in the list of processes."""
    parts = urlsplit(url.replace("postgresql+psycopg://", "postgresql://"))
    env = dict(os.environ)
    if parts.password:
        env["PGPASSWORD"] = unquote(parts.password)
    netloc = f"{parts.username}@{parts.hostname}:{parts.port or 5432}" if parts.username else parts.netloc
    return urlunsplit(parts._replace(netloc=netloc)), env


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--keep", type=int, default=14)
    parser.add_argument("--dest", type=Path, default=Path.home() / "recipe-backups")
    args = parser.parse_args()

    url = os.environ.get("BACKUP_DATABASE_URL")
    passphrase = Path(os.environ.get("BACKUP_PASSPHRASE_FILE", "")).expanduser()
    if not url or not passphrase.is_file():
        raise SystemExit("Set BACKUP_DATABASE_URL and BACKUP_PASSPHRASE_FILE.")
    url, env = connection(url)

    os.umask(0o077)  # readable only by you
    args.dest.mkdir(parents=True, exist_ok=True)
    target = args.dest / f"recipes-{datetime.now():%Y%m%d-%H%M%S}.dump.gpg"
    partial = target.with_suffix(".partial")
    dump = subprocess.Popen(
        ["pg_dump", "--format=custom", "--schema=public", "--no-owner", "--no-privileges", f"--dbname={url}"],
        stdout=subprocess.PIPE, env=env,
    )
    encrypt = subprocess.run(
        ["gpg", "--batch", "--yes", "--symmetric", "--cipher-algo", "AES256", "--pinentry-mode", "loopback",
         "--passphrase-file", str(passphrase), "--output", str(partial)],
        stdin=dump.stdout,
    )
    dump.stdout.close()
    if dump.wait() != 0 or encrypt.returncode != 0:
        partial.unlink(missing_ok=True)
        raise SystemExit("Backup failed; nothing was saved or removed.")
    partial.rename(target)
    print(f"Backed up to {target}")

    for old in sorted(args.dest.glob("recipes-*.dump.gpg"))[: -args.keep]:
        old.unlink()


if __name__ == "__main__":
    main()
