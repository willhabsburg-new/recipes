#!/usr/bin/env bash
# Render's build step: install, then update the database.
# (frontend/dist is committed, so no Node is needed. Render's free plan has
# no pre-deploy command or shell, so migrations run here.)
set -euo pipefail

python -m pip install --upgrade pip
pip install -r backend/requirements.txt

cd backend
: "${MIGRATE_DATABASE_URL:?Set MIGRATE_DATABASE_URL to the Supabase owner URL}"
DATABASE_URL="$MIGRATE_DATABASE_URL" python -m app.manage migrate
