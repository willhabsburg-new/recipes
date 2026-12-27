"""Who may do what inside the database. Run by the owner after every migration.

- The app connects as APP_ROLE, which can add to the history tables but never change or
  delete them, and can't delete recipes at all. Someone who breaks into the web server gets
  that role, not the owner's, so they can't destroy the history.
- Supabase puts a public REST API in front of the database, used by the roles `anon` and
  `authenticated`. This app doesn't use it, so those roles get nothing.
"""

from sqlalchemy import Connection, text

APP_ROLE = "recipe_app"
API_ROLES = ("anon", "authenticated")

# tables where the app gets less than full read and write
_LIMITED = {
    "recipe_versions": "SELECT, INSERT",
    "recipe_photos": "SELECT, INSERT",
    "recipes": "SELECT, INSERT, UPDATE",
    "alembic_version": "SELECT",
}


def _roles(conn: Connection) -> set[str]:
    return set(conn.scalars(text("SELECT rolname FROM pg_roles")))


def secure(conn: Connection) -> None:
    """Safe to run again and again."""
    roles = _roles(conn)
    tables = list(conn.scalars(text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")))

    # row level security with no policy shuts out everyone except the owner
    for table in tables:
        conn.execute(text(f'ALTER TABLE public."{table}" ENABLE ROW LEVEL SECURITY'))

    for role in API_ROLES:
        if role not in roles:
            continue
        for kind in ("TABLES", "SEQUENCES", "FUNCTIONS"):
            conn.execute(text(f"REVOKE ALL ON ALL {kind} IN SCHEMA public FROM {role}"))
            conn.execute(text(f"ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON {kind} FROM {role}"))

    if APP_ROLE not in roles:
        return
    conn.execute(text(f"GRANT USAGE ON SCHEMA public TO {APP_ROLE}"))
    conn.execute(text(f"GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {APP_ROLE}"))
    for table in tables:
        conn.execute(text(f'REVOKE ALL ON public."{table}" FROM {APP_ROLE}'))
        privileges = _LIMITED.get(table, "SELECT, INSERT, UPDATE, DELETE")
        conn.execute(text(f'GRANT {privileges} ON public."{table}" TO {APP_ROLE}'))
        conn.execute(text(f'DROP POLICY IF EXISTS app_access ON public."{table}"'))
        conn.execute(text(f'CREATE POLICY app_access ON public."{table}" TO {APP_ROLE} '
                          "USING (true) WITH CHECK (true)"))
