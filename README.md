# Will's Recipes

A community recipe collection. You enter recipes, then search by the ingredients you
have: it lists what you can cook now and what's only one or two ingredients away. It's dark by
default and installs on phones as an app (PWA).

## Ingredients stay consistent

Every recipe ingredient is picked from one shared ingredient list, which starts with about 900
common ingredients:

- **Autocomplete with typo tolerance.** Typing `brocolli` still suggests **broccoli**. Plurals
  and alternate names also resolve: `tomatoes` → tomato, `scallions` → green onion.
- **Did you mean?** If you type a name that isn't in the list, it's underlined and you get the
  closest matches. You can pick one and optionally remember your spelling, so it resolves
  automatically next time. Or you can confirm that it really is a new ingredient.
- **Possible duplicates.** Admins have a page (Ingredients → Possible duplicates) that flags
  similar names and merges them. Merging moves every recipe over and keeps the old name working
  as an alias.
- **Spell check.** Titles, descriptions and instructions use the browser's or phone's own spell
  checker.

You can paste a whole ingredient list ("2 cups chopped broccoli…") into the editor. Each line is
split into quantity, unit, ingredient and note, then matched the same way.

## Importing recipes

Go to **Recipes → Import**. You can paste a web link, upload a PDF, Word (.docx) file or
photo, or paste text. The recipe opens in the editor for you to check before anything is saved. Any
ingredient that isn't in your list is underlined, with "did you mean" suggestions, so imports
can't sneak in duplicates.

The importer uses the cheapest method that works:

1. **Recipe data on the page.** Most recipe websites embed their recipe in a standard format
   (schema.org) for search engines. It imports in under a second, exactly, photo included.
   No AI needed.
2. **Headings.** Text or documents with clear "Ingredients" and "Instructions" (or
   "Directions", "Method") headings are split by those. Also instant.
3. **The AI helper.** Anything messier goes to a small local model. Typical examples are PDFs
   printed from websites, recipes in emails, and Word files without headings. The model runs
   on your own machines, in [llama.cpp](https://github.com/ggml-org/llama.cpp) on a PC with a
   GPU, or [Ollama](https://ollama.com) on the server, so nothing is sent to an outside
   service.

**Pictures** (JPEG, PNG, WebP, GIF, BMP, TIFF) are read with
[Tesseract](https://github.com/tesseract-ocr/tesseract), then go through the steps above. That
includes pictures inside a PDF or Word file when the document has little text of its own (under
200 characters), such as a scan. Tesseract needs no GPU, takes a few seconds and uses no memory
between imports. Ingredient lists in side-by-side columns are split apart automatically. The
editor reminds you to check quantities, because OCR can misread fractions.

On your own server, install it with `sudo apt install tesseract-ocr`. Render doesn't have it,
so pictures can't be read there. To use a copy that isn't on the
`PATH`, set `RECIPE_TESSERACT` to its full path.

What it can't read: handwriting, and old `.doc` or iPhone `.heic` files. Save those as `.docx`
or JPEG first. (Choosing a photo from an iPhone's library in the browser normally converts it
to JPEG for you.)

### The AI helper

The default model is **qwen2.5:3b**. It was chosen for a server without a GPU:

- It uses about **2 GB of RAM while it works**, and it's **unloaded right after each import**,
  so it uses no memory between imports.
- On a CPU-only machine, an import takes **roughly 45 seconds to a minute**. Imports that don't
  need the AI are instant.
- In testing, it copied ingredient lines exactly. Smaller models (qwen2.5:1.5b, gemma3:1b)
  dropped or mangled parts of recipes, and llama3.2:3b broke on inch marks (`1"`).

Two safety nets apply to whatever the model returns:

- Ingredient lines that don't appear in the original text are dropped, with a warning in the
  editor.
- Labels in the text ("Serves 4", "Prep Time: 15 min") override the model's reading of them.

### Where the model runs

There are two places the AI can run, and you can use either or both. They're tried in order:

1. **llama.cpp on another machine**, e.g. a desktop with a GPU. With the same model on an
   RTX 3000 laptop GPU, an import takes about **5 seconds** instead of 45. If that machine is
   off or asleep, the importer gives up on it after about 3 seconds. If it fails partway, the
   import goes to Ollama instead, and the editor tells you which engine read the recipe.
2. **Ollama on the server**, as described above: slow without a GPU, but always there.

The Import page shows which engine will be used, and notes any that aren't answering.

#### Ollama on the server

```sh
curl -fsSL https://ollama.com/install.sh | sh     # installs Ollama as a service
ollama pull qwen2.5:3b                            # ~1.9 GB download
```

#### llama.cpp on a GPU machine

Build llama.cpp with GPU support, following
[its build guide](https://github.com/ggml-org/llama.cpp/blob/master/docs/build.md). Then
start the server so other machines can reach it:

```sh
llama-server -hf Qwen/Qwen2.5-3B-Instruct-GGUF:Q4_K_M \
  -ngl 99 -c 8192 --host 0.0.0.0 --port 8080 --api-key <make-up-a-key>
```

- `-hf …` downloads the model the first time. If that machine already has it in Ollama, you
  can use that file instead: `-m $(ollama show qwen2.5:3b --modelfile | awk '/^FROM/{print $2}')`.
- `-ngl 99` puts the whole model on the GPU. It needs about 2.5 GB of video memory.
- `-c 8192` is the context size. Long pages need it.
- `--api-key` is optional, but llama-server answers anyone on the network who can reach the
  port. If you set a key, put the same key in `RECIPE_LLAMACPP_API_KEY`.

Check from the recipe server that it's reachable:

```sh
curl http://WillPC:8080/health      # {"status":"ok"}
```

If the name doesn't resolve, try `WillPC.local`, or use the PC's IP address. A firewall on
the PC needs to let port 8080 in (`sudo ufw allow from <server-ip> to any port 8080`).

To start it automatically on that PC, run it as a systemd service there, or just leave it
running in a terminal when you plan to import a batch of recipes.

#### Settings

These are environment variables, set in `deploy/recipe-box.service`. A server on Render can't
run or reach these models, so the AI helper is off there.

| Variable | Default | |
|---|---|---|
| `RECIPE_LLAMACPP_URL` | *(empty: not used)* | The llama-server address, e.g. `http://WillPC:8080` |
| `RECIPE_LLAMACPP_API_KEY` | *(none)* | Must match llama-server's `--api-key` |
| `RECIPE_LLAMACPP_TIMEOUT` | `120` | Seconds to wait before moving on to Ollama |
| `RECIPE_LLAMACPP_MODEL` | *(empty)* | Only needed if that llama-server serves several models |
| `RECIPE_OLLAMA_URL` | `http://127.0.0.1:11434` | Where Ollama is listening |
| `RECIPE_OLLAMA_MODEL` | `qwen2.5:3b` | Use `off` to use only llama.cpp |
| `RECIPE_OLLAMA_KEEP_ALIVE` | `0` | How long the model stays loaded after an import. For example, `5m` makes a batch of imports faster at the cost of ~2 GB held for 5 minutes. |
| `RECIPE_OLLAMA_TIMEOUT` | `300` | Seconds to wait for an answer |

To use **only Ollama**, leave `RECIPE_LLAMACPP_URL` empty. To use **only llama.cpp**, set
`RECIPE_OLLAMA_MODEL=off`. With neither, the importer still handles websites with recipe
data and documents with headings. The Import page says when no AI helper is available.

## Reviews

Anyone signed in can give a recipe a thumbs-up or thumbs-down and leave comments, and their name
is shown with them. The recipe list is ordered by most thumbs-up; A–Z and Recent are also there,
and **Show my recipes first** puts your own at the top of any of them. Comments are screened and
can be reported, like recipes.

The star on a recipe marks it as a favorite, which only you see. Favorites are listed first;
**Show favorites first** turns that off. With **Show my recipes first** also on, your own come
first, favorites among them leading.

## Who can change what

- Everyone signed in can see every recipe and add new ones, shown under their name. Email
  addresses are visible only to admins.
- People can sign up with Google ([DEPLOY.md](DEPLOY.md), step 7), or an admin can make them a
  password account. Admins always use a password, with two-factor codes on a public server.
- Only the person who added a recipe, or an admin, can edit or delete it.
- Uploading pictures and importing from links or files needs approval, which new people have by
  default. Admins can turn it off for anyone.
- Recipes with bad language or explicit pictures are hidden until an admin looks at them
  (step 8). Anyone can report a recipe.
- Admins can ban people, which also hides their recipes.
- Every change is kept. Admins can open a recipe's **History**, restore any version (deleted
  recipes too), or undo everything one person changed since a given time. Only
  `manage purge-user` erases for good.
- Admins manage people, ingredient names and merges.
- The privacy policy is at `/privacy` and the terms of service, with the rules, at `/terms`. Keep
  [PrivacyPage.tsx](frontend/src/pages/PrivacyPage.tsx) true when the app changes what it stores
  or sends.

## Development

Requires Python 3.12+, Node 20.19+ and PostgreSQL.

```sh
make install      # backend/.venv from requirements-dev.txt, plus npm install
make db           # local databases: recipes and recipe_test (uses sudo)
make dev          # API on :8000 (auto-reload) + Vite on :5173 -> open http://localhost:5173
make test         # pytest + vitest
```

To use a different database, copy `config.ini.sample` to `config.ini` and edit it.

The first time you open the app it asks you to create an admin account. Add family members
under Settings. Tests wipe the database in `RECIPE_TEST_DATABASE_URL` (default `recipe_test`).

npm 10.8 has a peer-dependency resolver bug that crashes `npm install` for this project, so
`frontend/.npmrc` sets `legacy-peer-deps=true`.

## Deploying

To put it on the internet with Render, Supabase and UptimeRobot, follow
[DEPLOY.md](DEPLOY.md), which also covers backups and restoring.

### On your own Linux server

In production the whole app is one process serving the API and the built frontend.

```sh
sudo apt install python3 python3-venv make tesseract-ocr postgresql
make install && make db && make build
make run HOST=0.0.0.0 PORT=8080
```

The database password that `make db` sets is public, so change it before using this for real
data. To start on boot, edit the lines marked `EDIT` in `deploy/recipe-box.service`, copy it
to `/etc/systemd/system/`, then `sudo systemctl enable --now recipe-box`.

Phones only install it as an app over HTTPS. Use `sudo tailscale serve --bg 8080`, or Caddy
with `reverse_proxy 127.0.0.1:8080`, and set `RECIPE_HOST=127.0.0.1` and
`RECIPE_COOKIE_SECURE=true`.

### Settings

| Variable | Default (on Render) | |
|---|---|---|
| `DATABASE_URL` | `config.ini`, else the local `recipes` database | |
| `RECIPE_COOKIE_SECURE` | `false` (`true`) | `true` when people use an `https://` address |
| `RECIPE_AUTO_MIGRATE` | `true` (`false`) | Update tables at startup |
| `RECIPE_WEB_SETUP` | `true` (`false`) | Let the first visitor create the admin |
| `RECIPE_ADMIN_2FA` | `false` (`true`) | Admin features need two-factor codes |
| `RECIPE_PROXY_HOPS` | `0` (`1`) | Proxies adding to `X-Forwarded-For` |

## Python dependencies

The backend's dependencies are declared in two places, which do different jobs:

- **`backend/pyproject.toml`** lists the packages the app uses directly, with minimum versions.
  It's the source of truth.
- **`backend/requirements.txt`** pins every package, including dependencies of dependencies,
  to an exact version. Every install gets the same set, so a server matches what was tested.
- **`backend/requirements-dev.txt`** is `requirements.txt` plus the test tools (pytest,
  httpx2).

`make install` installs the dev set. A server that won't run the tests can use
`make install-prod` instead, which installs only `requirements.txt`. To install by hand
without make:

```sh
cd backend
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt        # or requirements-dev.txt
```

### Updating Python dependencies

After adding or upgrading a package in `pyproject.toml`, regenerate the pins from a clean venv:

```sh
cd backend
python3 -m venv /tmp/pins && /tmp/pins/bin/pip install -e .
/tmp/pins/bin/pip freeze --exclude-editable > /tmp/requirements.txt
```

Copy the new pins into `requirements.txt`, keeping its header comment. Add any new test-only
packages to `requirements-dev.txt`. Then run `make install && make test`, and delete
`/tmp/pins`.

## Layout

```
backend/app/
  main.py               app factory: migrations, seeding, serves frontend/dist
  models.py schemas.py  SQLAlchemy models, API schemas
  manage.py             migrations and admin jobs from the command line
  security.py           headers, origin and size checks
  routers/              auth+users, ingredients, recipes, history, search
  services/
    normalize.py        "Jalapeños " -> "jalapeno" (lowercase, accents, singular)
    matcher.py          in-memory fuzzy index: suggest, did-you-mean, duplicates
    line_parser.py      "1 1/2 cups chopped broccoli" -> qty/unit/name/note
    search.py           ranks recipes by how much of their ingredient list you have
    importer/           web pages, PDF, Word and pasted text -> recipe drafts
      structured.py     schema.org recipe data embedded in web pages
      text.py           page cleanup, "Ingredients"/"Instructions" headings, servings and times
      ocr.py repair.py  reading pictures with Tesseract; fixing merged columns and lost spaces
      ai.py             the AI fallback for messy layouts: llama.cpp, then Ollama
      fetch.py          downloads that refuse private-network addresses
    fts.py              PostgreSQL full-text search
    versions.py         recipe history, restore and rollback
    dbsecurity.py       database permissions
  seed/ingredients.csv  starter ingredient list: name, category, staple, aliases
backend/alembic/        migrations
frontend/src/
  components/IngredientInput.tsx   the autocomplete + did-you-mean box
  pages/                           Recipes (home), Cook (/cook), editor, ingredients, settings
deploy/                 systemd units, backup and local database scripts
render.yaml render-build.sh  the Render service
frontend/dist/          the built app, committed because Render serves it as is
config.ini.sample       settings for your own computer
```
