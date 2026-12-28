# Will's Recipes

Community recipe PWA. FastAPI + SQLAlchemy + PostgreSQL in `backend/`, React + TypeScript +
Tailwind (Vite) in `frontend/`. Production is Render with a Supabase database.

See `README.md` for features and layout, and `DEPLOY.md` for hosting, backups and admin jobs.

## Commands

```sh
make install     # venv and npm packages
make dev         # API on :8000, Vite on :5173
make test        # pytest, then vitest
make build       # type-check and build into frontend/dist
```

- Backend tests need PostgreSQL and **wipe** the database in `RECIPE_TEST_DATABASE_URL`
  (default `recipe_test`). Never point it at real data.
- `config.ini` is read at import time, so a syntax error in it stops the tests too.
  `RECIPE_CONFIG=/dev/null` skips it.
- `config.ini` holds credentials. Don't print it or commit it.

## Before you finish a change

- **Frontend changed:** run `make build` and include `frontend/dist`. It is committed because
  Render serves it as is.
- **Schema changed:** add a migration in `backend/alembic/versions/`. Never edit one that has
  run live.
- **New data stored or sent anywhere:** update `frontend/src/pages/PrivacyPage.tsx`.
- **New table with a `user_id`:** handle it in `services/purge.py`. A purged account is kept, so
  foreign key cascades don't remove its rows.
- **New Python dependency:** follow "Updating Python dependencies" in `README.md`.

## Rules the code relies on

- The web app connects as the restricted `recipe_app` role. It can't delete recipes, or change
  or delete history and photos (`services/dbsecurity.py`). Deleting a recipe sets `deleted_at`.
- Every change to a recipe's content is recorded with `versions.record`. Thumbs and comments
  are not part of history.
- Anything showing recipes or reviews must respect `deleted_at`, `hidden_at` and banned users.
  Hidden content is visible only to its author and admins.
- Text from non-admins is screened (`services/moderation.py`). Flagged content is hidden for an
  admin to review, not refused or erased.
- Admin powers need two-factor codes in production: use `require_admin` or `has_admin_powers`,
  not `is_admin` alone.
- Other users must never see email addresses. Admins and exports are the exception.
- The app runs as one process: rate limits and the ingredient matcher live in memory.
- The content security policy is in `security.py`. Scripts from other sites are blocked.
