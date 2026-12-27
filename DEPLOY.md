# Deploying to Render and Supabase

```
phones --https--> Render web service (FastAPI + the built app)
                        |
                        +--postgres over SSL--> Supabase PostgreSQL (Session pooler)
UptimeRobot --> /api/health?db=1 every 5 minutes
```

Supabase is only a PostgreSQL database: the app doesn't use its API, logins or storage.
Recipes, photos and history are all in that database.

It's set up like churchapp: Render's Python runtime, `render-build.sh` updates the database,
and the built frontend is committed.

Reading recipes from **photos and scans doesn't work on Render**: it needs Tesseract, which
Render's Python runtime doesn't have. Web links, pasted text, and PDF or Word files with real
text still import.

Service limits and dashboard wording change. These steps haven't been run against Render or
Supabase, so where a screen differs, follow the screen.

## Two database logins

| Login | Can | Used by |
| --- | --- | --- |
| `postgres` (owner) | Everything | Render's build (to update tables), and you: admin jobs, backups |
| `recipe_app` | Read and write recipes; **add to** history, never change or delete it | The running web app |

The running app never gets the owner's password, so a bug in it can't destroy the recipe
history. Render does hold that password, for the build. Someone who took over the Render
account, or the whole server, could get it: use two-factor sign-in on Render and GitHub, and
keep your own backups (step 6).

## 1. Supabase

1. Create a project in a region near the one you'll use on Render. Make the database password
   long, with only letters and digits, and save it in a password manager.
2. Turn **off** the Data API (Project Settings, Data API).
3. Click **Connect**, choose the **Session pooler** string (port 5432), put in your password
   and add `?sslmode=require`. This is the **owner URL**.

## 2. Create the tables, the app's login and your admin account

On your computer, after `make install`. Type the URL at the prompt so it isn't saved in your
shell history:

```sh
cd ~/code/recipe/backend
read -rs -p "Owner DATABASE_URL: " DATABASE_URL && export DATABASE_URL
.venv/bin/python -m app.manage migrate          # tables, permissions, starter ingredients
.venv/bin/python -m app.manage setup-app-role   # prints the URL for Render
.venv/bin/python -m app.manage create-admin
unset DATABASE_URL
```

`setup-app-role` prints a URL whose user is `recipe_app.<project-ref>`. Copy it for the next
step, adding `?sslmode=require` if it isn't there. Running the command again makes a new
password, so update Render afterwards.

## 3. Render

1. Build the frontend, commit it and push to GitHub:
   `make build && git add frontend/dist && git commit`.
2. **New, Blueprint**, pick the repository. Render reads `render.yaml`.
3. When asked, paste the **`recipe_app`** URL as `DATABASE_URL` and the **owner** URL as
   `MIGRATE_DATABASE_URL`.
4. Wait for the build (it runs `render-build.sh`), then open the site and sign in.
5. Go to **Settings, Two-factor codes** straight away. Admin features stay off until you do,
   and until then your password alone is enough to set them up.
6. Add family members under Settings.

## 4. Check after the first deploy

- **Lockout sees real addresses.** Try a wrong password once, then look in Render's logs for
  `Failed sign-in from ...`. It should be your public IP address. If it is a Render-internal
  one, change `RECIPE_PROXY_HOPS` (try `2`) and redeploy.
- **The app login connects.** A `password authentication failed` or `tenant not found` error
  means the `recipe_app.<project-ref>` user name or password is wrong.

## 5. UptimeRobot

Add an HTTP monitor for `https://<your-service>.onrender.com/api/health?db=1`, every 5
minutes. It keeps Render awake and Supabase active. 503 means the database didn't answer.

## 6. Backups

History protects against bad edits. It doesn't help if the whole database is lost, so keep
your own copies. `pg_dump` must be at least as new as Supabase's PostgreSQL (check under
Project Settings); install e.g. `postgresql-client-17` if yours is older.

```sh
mkdir -p ~/.config/recipe-box && chmod 700 ~/.config/recipe-box
cd ~/.config/recipe-box
openssl rand -base64 32 > passphrase            # ALSO save this in your password manager
nano backup.env                                  # the two lines below
chmod 600 passphrase backup.env
```

```
BACKUP_DATABASE_URL=<owner URL>
BACKUP_PASSPHRASE_FILE=/home/will/.config/recipe-box/passphrase
```

Then install the nightly timer (check the paths in the service file first):

```sh
sudo cp deploy/recipe-box-backup.service deploy/recipe-box-backup.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now recipe-box-backup.timer
sudo systemctl start recipe-box-backup.service   # test it now
```

Copies go to `~/recipe-backups`, and the last 14 are kept.

### Restoring

Into a new, empty Supabase project (try this once before you rely on it):

```sh
read -rs -p "Owner URL of the new project: " URL
gpg -d ~/recipe-backups/recipes-<date>.dump.gpg | pg_restore --no-owner --no-privileges -d "$URL"
DATABASE_URL="$URL" backend/.venv/bin/python -m app.manage migrate
DATABASE_URL="$URL" backend/.venv/bin/python -m app.manage setup-app-role
unset URL
```

`pg_restore` reports that the schema `public` already exists, and that the role `recipe_app`
doesn't. Both are expected; the last two commands set the permissions.

## Moving recipes in and out

**Settings, Export and import** (admins) downloads every recipe as a zip, or adds the recipes
from one. It previews first, only ever adds, and skips recipes that are already there. The
zip has ingredients and photos, but no accounts or history.

To bring over recipes from the earlier SQLite version, convert the database, then import the
file it writes:

```sh
cd backend
.venv/bin/python -m app.manage export-sqlite data/recipes.db data/recipes-export.zip
```

A recipe keeps its owner if an account with the same email exists; otherwise it belongs to
whoever imports it.

## Updating the site

1. Change the code and run `make test`.
2. If you changed `frontend/`, run `make build` and commit `frontend/dist`.
3. If there is a new file in `backend/alembic/versions/`, take a backup first. Never edit a
   migration that has run live.
4. Push. Render builds, updates the database, then switches over. If a migration fails, the
   old version keeps running.

## If something goes wrong

| What happened | Do this |
| --- | --- |
| Someone's account was misused | Settings: **Disable** them. Then Recipe history: **Undo one person's changes** |
| A recipe was deleted or spoiled | Recipe history, open it, **Restore this version** |
| Lost the phone with your codes | `manage reset-2fa you@example.com` with the owner URL |
| Locked out after wrong passwords | Wait 15 minutes |
| The database password leaked | Change it in Supabase, run `manage setup-app-role`, update both URLs in Render |
