# Will's Recipes

A self-hosted recipe app for the family. You enter recipes, then search by the ingredients you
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

Install it on the server with `sudo apt install tesseract-ocr`. To use a copy that isn't on the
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

These are environment variables, set in `deploy/recipe-box.service`:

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

## Development

Requires Python 3.12+ and Node 20.19+.

```sh
make install      # backend/.venv from requirements-dev.txt, plus npm install
make dev          # API on :8000 (auto-reload) + Vite on :5173 -> open http://localhost:5173
make test         # pytest + vitest
```

The first time you open the app it asks you to create an admin account. Add family members
under Settings.

npm 10.8 has a peer-dependency resolver bug that crashes `npm install` for this project, so
`frontend/.npmrc` sets `legacy-peer-deps=true`.

## Deploying to a server

These steps assume a Linux server with systemd. The examples use port **8080**; swap in
whichever port you want.

In production the whole app is a single process: the Python server serves both the API and
the built frontend on one port.

### 1. Install the prerequisites

You need Python 3.12+, Node 20.19+ (only for building the frontend) and `make`. On
Debian/Ubuntu:

```sh
sudo apt install python3 python3-venv make tesseract-ocr
# Node 20.19+ from https://nodejs.org or NodeSource if your distro's is older
node --version
```

### 2. Get the code onto the server and build it

```sh
git clone <your-repo-url> ~/wills-recipes     # or copy the project folder over with rsync/scp
cd ~/wills-recipes
make install      # creates backend/.venv (with test tools) and runs npm install
make build        # builds the frontend into frontend/dist
make test         # optional: check everything passes on this machine
```

### 3. Try it on your port

```sh
make run HOST=0.0.0.0 PORT=8080
```

From another device on the network, open `http://<server-ip>:8080`. The first visit asks you
to create the admin account. Stop it with Ctrl+C once it works.

`HOST` sets who can connect:

- `HOST=0.0.0.0`: other machines can reach the port directly.
- `HOST=127.0.0.1` (the default): only programs on the server itself can reach it. Use this
  when Tailscale or Caddy sits in front (step 6).

If the server runs a firewall, open the port:

```sh
sudo ufw allow 8080/tcp
```

You only need that if you're using `HOST=0.0.0.0`.

### 4. Run it as a service (starts on boot, restarts on failure)

Edit `deploy/recipe-box.service`. The lines to change are marked `EDIT`:

- `User=`: the account that owns the project folder.
- `WorkingDirectory=` and the path at the start of `ExecStart=`: where the project lives,
  e.g. `/home/you/wills-recipes/backend`.
- `RECIPE_PORT=8080`: your port.
- `RECIPE_HOST`: `0.0.0.0` for direct access, or `127.0.0.1` behind Tailscale/Caddy.
- `RECIPE_COOKIE_SECURE`: `true` if people use an `https://` address, `false` for plain
  `http://<server-ip>:8080`. With the wrong setting, sign-in silently fails.

Then install and start it:

```sh
sudo cp deploy/recipe-box.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now recipe-box
systemctl status recipe-box          # should say "active (running)"
journalctl -u recipe-box -f          # live logs
```

To change the port later, edit `RECIPE_PORT` in `/etc/systemd/system/recipe-box.service`, then
run:

```sh
sudo systemctl daemon-reload && sudo systemctl restart recipe-box
```

### 5. The AI helper for imports (optional)

Set up Ollama on the server, llama.cpp on a GPU machine, or both, as described in
["Where the model runs"](#where-the-model-runs) above. Set the matching variables in the
service file, then restart the service:

```sh
sudo systemctl restart recipe-box
```

Skip this step if you only import from recipe websites.

### 6. HTTPS (needed to install it on phones)

The app works in any browser over plain `http://`. But phones only offer "Add to Home Screen"
as a real app when it's served over HTTPS. Pick one of these options.

**Tailscale (simplest, private to your family).** Set `RECIPE_HOST=127.0.0.1` and
`RECIPE_COOKIE_SECURE=true` in the service file, then run:

```sh
sudo tailscale serve --bg 8080
```

The app is at `https://<server-name>.<your-tailnet>.ts.net` with a real certificate. Family
members need Tailscale on their phones, and either the same tailnet or this machine shared
with them.

**Caddy (if you have a domain name pointing at the server).** Set the same two values as for
Tailscale. Then put this in `/etc/caddy/Caddyfile`:

```
recipes.example.com {
    reverse_proxy 127.0.0.1:8080
}
```

Run `sudo systemctl reload caddy`. Caddy gets the certificate automatically; ports 80 and 443
must be reachable.

Either way, on the phone open the HTTPS address, then use **Share → Add to Home Screen**
(iOS) or **Install app** (Android/Chrome).

There's no login rate limiting. Keep it on your home network or tailnet rather than exposing
it to the whole internet.

### 7. Nightly backups

Edit `User=` and the paths in `deploy/recipe-box-backup.service` the same way as in step 4,
then run:

```sh
sudo cp deploy/recipe-box-backup.service deploy/recipe-box-backup.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now recipe-box-backup.timer
```

A copy of the database goes to `backend/data/backups/` at 3:30 each night, and the last 14 are
kept. You can also run one by hand with `make backup`.

All data lives in `backend/data/`: `recipes.db` and `photos/`. You can move it with the
`RECIPE_DATA_DIR` environment variable. Photos aren't in the database, so include
`backend/data/photos/` in the machine's regular backups.

### Updating to a new version

```sh
cd ~/wills-recipes
git pull                      # or copy the new files over
make install && make build
sudo systemctl restart recipe-box
```

Database changes apply automatically when the service starts.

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
  routers/              auth+users, ingredients, recipes, search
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
    fts.py              SQLite FTS5 index for text search
  seed/ingredients.csv  starter ingredient list: name, category, staple, aliases
backend/alembic/        migrations
frontend/src/
  components/IngredientInput.tsx   the autocomplete + did-you-mean box
  pages/                           Search (home), recipes, editor, ingredients, settings
deploy/                 systemd units, backup script
```
