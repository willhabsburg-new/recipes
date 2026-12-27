#!/usr/bin/env bash
# Create the local development and test databases. DEVELOPMENT machines only: the password
# is public. The live database is on Supabase (DEPLOY.md).
#   sudo ./deploy/setup_dev_db.sh
set -euo pipefail

sudo -u postgres psql -X -q -v ON_ERROR_STOP=1 <<'SQL'
SELECT 'CREATE ROLE recipe' WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'recipe') \gexec
-- CREATEROLE lets the tests create the restricted recipe_app role
ALTER ROLE recipe WITH LOGIN CREATEROLE PASSWORD 'recipe';
SELECT format('CREATE DATABASE %I OWNER recipe', d)
  FROM unnest(ARRAY['recipes', 'recipe_test']) AS d
 WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = d) \gexec
SQL
echo "Databases 'recipes' and 'recipe_test' are ready."
