import io
import json

import httpx
import pytest
from docx import Document
from PIL import Image

from app.routers import imports as imports_router
from app.services.importer import ai as ai_module
from app.services.importer import ocr as ocr_module
from app.services.importer import repair
from app.services.importer import fetch as fetch_module
from app.services.importer import pipeline
from app.services.importer.ai import AiSettings, Backend
from app.services.importer.draft import RecipeDraft
from app.services.importer.fetch import FetchError
from app.services.importer.structured import iso_minutes
from app.services.importer.text import clean, metadata

NO_AI = AiSettings()

RECIPE_PAGE = """<!doctype html><html><head><title>Lemon Bars | Jenny's Kitchen</title>
<meta property="og:image" content="https://example.com/og.jpg">
<script type="application/ld+json">{"@context":"https://schema.org","@graph":[
 {"@type":"WebSite","name":"Jenny's Kitchen"},
 {"@type":["Recipe"],"name":"Lemon Bars","description":"Tart &amp; buttery.",
  "recipeYield":["16","16 bars"],"prepTime":"PT15M","totalTime":"PT55M",
  "recipeCategory":"Dessert","recipeCuisine":["American"],
  "image":{"@type":"ImageObject","url":"https://example.com/bars.jpg"},
  "recipeIngredient":["1 cup unsalted butter, softened","2 cups all-purpose flour","4 large eggs",
                      "2/3 cup fresh lemon juice"],
  "recipeInstructions":[
   {"@type":"HowToSection","name":"Crust","itemListElement":[
     {"@type":"HowToStep","text":"Mix butter and flour."},{"@type":"HowToStep","text":"Bake 20 minutes."}]},
   {"@type":"HowToSection","name":"Filling","itemListElement":[
     {"@type":"HowToStep","text":"Whisk eggs and <b>lemon juice</b>, pour over crust."}]}]}
]}</script></head><body><nav>Home</nav><p>Story about lemons...</p></body></html>"""

LEMON_TEXT = """The BEST Lemon Bars
Yield: 16 bars  Prep Time: 15 minutes  Cook Time: 40 minutes
Ingredients
Crust
1 cup (2 sticks) unsalted butter, softened
1/2 cup granulated sugar
2 cups all-purpose flour
Filling
4 large eggs
2/3 cup fresh lemon juice
Instructions
Preheat the oven to 350°F and line a 9x13 pan.
Press the crust into the pan and bake 20
minutes until golden.
Pour the filling over and bake 20 more minutes.
Notes
Dust with powdered sugar.
"""

MESSY_TEXT = """Easy Fried Rice
Prep/Total Time: 30 Min.
4 Servings
•
2 large eggs, beaten
•
4 cups cooked rice
•
3 tablespoons soy sauce
https://www.example.com/recipes/easy-fried-rice/print/
1 of 2
Directions
Nutrition Facts
476 calories
Scramble the eggs. Stir-fry the rice 5 minutes, add soy sauce and the eggs.
"""


def fake_ai(monkeypatch, answer: dict, *, llamacpp: str = "off"):
    """Pretend Ollama is running and answers with `answer`.

    llamacpp: "off" (not answering, so skipped), "up" (answers too), or "broken" (looks up,
    then fails mid-request, so Ollama has to step in).
    """
    calls = []
    monkeypatch.setattr(pipeline, "available", lambda settings: [
        b for b in settings.backends if b.kind == "ollama" or llamacpp != "off"
    ])

    def post(url, json=None, headers=None, **kw):
        calls.append((url, json))
        request = httpx.Request("POST", url)
        if url.endswith("/v1/chat/completions"):
            if llamacpp == "broken":
                raise httpx.ConnectError("unreachable", request=request)
            content = __import__("json").dumps(answer)
            return httpx.Response(200, json={"choices": [{"message": {"content": content}}]}, request=request)
        return httpx.Response(200, json={"response": __import__("json").dumps(answer)}, request=request)

    monkeypatch.setattr(ai_module.httpx, "post", post)
    return calls



FRIED_RICE_ANSWER = {
    "title": "Easy Fried Rice", "description": "Takeout-style fried rice.", "servings": None,
    "prep_minutes": None, "cook_minutes": None,
    "ingredients": ["2 large eggs, beaten", "4 cups cooked rice", "3 tablespoons soy sauce"],
    "steps": ["Scramble the eggs.", "Stir-fry the rice 5 minutes, add soy sauce and the eggs."],
    "notes": "",
}


def minimal_pdf(lines: list[str]) -> bytes:
    """A tiny valid one-page PDF with the given text lines."""
    lines = [ln.replace("•", "-") for ln in lines]  # the built-in PDF fonts are Latin-1
    text = "BT /F1 11 Tf 50 750 Td 14 TL " + " ".join(
        "(" + ln.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)") + ") '" for ln in lines
    ) + " ET"
    objs = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        "/Resources << /Font << /F1 5 0 R >> >> >>",
        f"<< /Length {len(text)} >>\nstream\n{text}\nendstream",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = b"%PDF-1.4\n"
    offsets = []
    for i, body in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n{body}\nendobj\n".encode("latin-1")
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    out += "".join(f"{o:010d} 00000 n \n" for o in offsets).encode()
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return out


# --- pieces ---

def test_iso_durations():
    assert iso_minutes("PT1H30M") == 90
    assert iso_minutes("P0DT0H20M") == 20
    assert iso_minutes("PT0S") is None
    assert iso_minutes("nonsense") is None


def test_clean_undoes_print_layout():
    text, url = clean(MESSY_TEXT)
    assert "2 large eggs, beaten" in text.split("\n")
    assert "•" not in text
    assert "1 of 2" not in text
    assert url == "https://www.example.com/recipes/easy-fried-rice/"


def test_metadata_labels():
    assert metadata(LEMON_TEXT) == {"servings": 16, "prep_minutes": 15, "cook_minutes": 40}
    assert metadata("Serves 6. Prep: 20 minutes Bake: 1 hr 15 min")["cook_minutes"] == 75
    # times inside the method aren't labels
    assert metadata("Bake 45 minutes until bubbly")["cook_minutes"] is None


# --- websites ---

def test_structured_data_needs_no_ai():
    d = pipeline.from_html(RECIPE_PAGE, "https://example.com/lemon-bars", NO_AI)
    assert d.method == "structured"
    assert (d.title, d.servings, d.prep_minutes, d.cook_minutes) == ("Lemon Bars", 16, 15, 40)
    assert d.description == "Tart & buttery."
    assert d.image_url == "https://example.com/bars.jpg"
    assert d.tags == ["dessert", "american"]
    assert d.source_url == "https://example.com/lemon-bars"
    assert d.instructions_markdown() == (
        "**Crust**\n\n1. Mix butter and flour.\n2. Bake 20 minutes.\n\n"
        "**Filling**\n\n1. Whisk eggs and lemon juice, pour over crust."
    )


def test_private_addresses_are_refused():
    for url in ("http://127.0.0.1:8000/api/users", "http://localhost/", "http://192.168.1.1/admin", "file:///etc/passwd"):
        with pytest.raises(FetchError):
            fetch_module.fetch(url)


def test_import_url_endpoint_resolves_ingredients(client, monkeypatch):
    monkeypatch.setattr(pipeline, "fetch", lambda url, max_bytes: (RECIPE_PAGE.encode(), "text/html; charset=utf-8", url))
    r = client.post("/api/import/url", json={"url": "example.com/lemon-bars"})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["title"] == "Lemon Bars" and d["method"] == "structured"
    assert d["source_url"] == "https://example.com/lemon-bars"
    assert [ln["ingredient"] and ln["ingredient"]["name"] for ln in d["lines"]] == [
        "unsalted butter", "all-purpose flour", "egg", "lemon juice",
    ]
    assert d["lines"][0]["note"] == "softened"


def test_import_url_blocks_internal_addresses(client):
    r = client.post("/api/import/url", json={"url": "http://127.0.0.1:8000/api/users"})
    assert r.status_code == 422
    assert "private network" in r.json()["detail"]


# --- documents ---

def test_clean_text_splits_on_headings_without_ai(client):
    r = client.post("/api/import/text", json={"text": LEMON_TEXT})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["method"] == "headings"
    assert d["title"] == "The BEST Lemon Bars"
    assert [ln["raw"] for ln in d["lines"]] == [
        "1 cup (2 sticks) unsalted butter, softened", "1/2 cup granulated sugar", "2 cups all-purpose flour",
        "4 large eggs", "2/3 cup fresh lemon juice",
    ]  # "Crust" and "Filling" sub-headings left out
    assert d["instructions"].startswith("1. Preheat the oven")
    assert "2. Press the crust into the pan and bake 20 minutes until golden." in d["instructions"]
    assert d["instructions"].endswith("**Notes:** Dust with powdered sugar.")


def test_messy_text_without_ai_explains_what_to_do(client):
    r = client.post("/api/import/text", json={"text": MESSY_TEXT})
    assert r.status_code == 422
    assert "AI helper" in r.json()["detail"] and "ollama pull test-model" in r.json()["detail"]


def test_pdf_uses_ai_for_messy_layout(client, monkeypatch):
    calls = fake_ai(monkeypatch, FRIED_RICE_ANSWER)
    pdf = minimal_pdf(MESSY_TEXT.splitlines())
    r = client.post("/api/import/file", files={"file": ("fried rice.pdf", pdf, "application/pdf")})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["method"] == "ai" and d["title"] == "Easy Fried Rice"
    # labels in the text fill what the model left out
    assert (d["servings"], d["prep_minutes"]) == (4, 30)
    assert d["source_url"] == "https://www.example.com/recipes/easy-fried-rice/"
    assert [ln["ingredient"]["name"] for ln in d["lines"]] == ["egg", "cooked rice", "soy sauce"]
    # the request keeps memory down: unload right away, small context window
    url, body = calls[0]
    assert url.endswith("/api/generate") and d["engine"] == "Ollama (test-model)"
    assert body["keep_alive"] == "0" and body["options"]["num_ctx"] <= 4096
    assert body["format"]["required"]


def test_invented_ingredients_are_dropped(client, monkeypatch):
    fake_ai(monkeypatch, FRIED_RICE_ANSWER | {
        "ingredients": FRIED_RICE_ANSWER["ingredients"] + ["1 cup shredded mozzarella"],
    })
    r = client.post("/api/import/text", json={"text": MESSY_TEXT})
    d = r.json()
    assert [ln["raw"] for ln in d["lines"]] == FRIED_RICE_ANSWER["ingredients"]
    assert d["warnings"] == ["Left out 1 ingredient line that didn't appear in the original."]


def test_word_document(client, monkeypatch):
    fake_ai(monkeypatch, FRIED_RICE_ANSWER)
    doc = Document()
    for line in MESSY_TEXT.splitlines():
        doc.add_paragraph(line)
    buf = io.BytesIO()
    doc.save(buf)
    r = client.post("/api/import/file", files={"file": ("rice.docx", buf.getvalue(), "application/octet-stream")})
    assert r.status_code == 200, r.text
    assert r.json()["title"] == "Easy Fried Rice"


def test_word_document_with_headings_needs_no_ai(client):
    doc = Document()
    for line in LEMON_TEXT.splitlines():
        doc.add_paragraph(line)
    buf = io.BytesIO()
    doc.save(buf)
    r = client.post("/api/import/file", files={"file": ("bars.docx", buf.getvalue(), "application/octet-stream")})
    assert r.status_code == 200 and r.json()["method"] == "headings"


def test_unsupported_and_empty_files(client):
    r = client.post("/api/import/file", files={"file": ("old.doc", b"\xd0\xcf\x11\xe0junk", "application/msword")})
    assert r.status_code == 422 and ".docx" in r.json()["detail"]
    r = client.post("/api/import/file", files={"file": ("scan.pdf", minimal_pdf([]), "application/pdf")})
    assert r.status_code == 422 and "scan" in r.json()["detail"]
    r = client.post("/api/import/file", files={"file": ("cat.png", b"\x89PNG....", "image/png")})
    assert r.status_code == 422


def test_ai_status(client, monkeypatch):
    monkeypatch.setattr(imports_router, "ocr_available", lambda: False)
    assert client.get("/api/import/status").json() == {
        "ai_available": False,
        "ocr_available": False,
        "ai_model": None,
        "engines": [
            {"name": "llama.cpp on 127.0.0.1", "available": False},
            {"name": "Ollama (test-model)", "available": False},
        ],
    }
    # llama.cpp still down, Ollama up with the model
    def get(url, timeout):
        if url.endswith("/health"):
            raise httpx.ConnectError("down", request=httpx.Request("GET", url))
        return httpx.Response(200, json={"models": [{"name": "test-model:latest", "model": "test-model:latest"}]},
                              request=httpx.Request("GET", url))
    monkeypatch.setattr(ai_module.httpx, "get", get)
    s = client.get("/api/import/status").json()
    assert s["ai_available"] is True and s["ai_model"] == "Ollama (test-model)"
    # llama.cpp comes up: it's first in line
    monkeypatch.setattr(ai_module.httpx, "get", lambda url, timeout: httpx.Response(
        200, json={"status": "ok"} if url.endswith("/health") else {"models": []},
        request=httpx.Request("GET", url)))
    s = client.get("/api/import/status").json()
    assert s["ai_model"] == "llama.cpp on 127.0.0.1"
    assert [e["available"] for e in s["engines"]] == [True, False]


def test_llamacpp_is_used_first_when_it_answers(client, monkeypatch):
    calls = fake_ai(monkeypatch, FRIED_RICE_ANSWER, llamacpp="up")
    d = client.post("/api/import/text", json={"text": MESSY_TEXT}).json()
    assert d["title"] == "Easy Fried Rice" and d["engine"] == "llama.cpp on 127.0.0.1"
    assert d["warnings"] == []
    assert [url for url, _ in calls] == ["http://127.0.0.1:9/v1/chat/completions"]
    body = calls[0][1]
    assert body["temperature"] == 0 and body["response_format"]["json_schema"]["schema"]["required"]


def test_falls_back_to_ollama_when_llamacpp_fails(client, monkeypatch):
    calls = fake_ai(monkeypatch, FRIED_RICE_ANSWER, llamacpp="broken")
    d = client.post("/api/import/text", json={"text": MESSY_TEXT}).json()
    assert d["title"] == "Easy Fried Rice" and d["engine"] == "Ollama (test-model)"
    assert [url.rsplit("/", 1)[1] for url, _ in calls] == ["completions", "generate"]
    assert d["warnings"] == ["llama.cpp on 127.0.0.1 isn't working (ConnectError). Ollama (test-model) was used instead."]


def test_ai_settings_from_env(monkeypatch):
    for k in ("RECIPE_LLAMACPP_URL", "RECIPE_OLLAMA_MODEL", "RECIPE_OLLAMA_URL"):
        monkeypatch.delenv(k, raising=False)
    assert [b.kind for b in AiSettings.from_env().backends] == ["ollama"]

    monkeypatch.setenv("RECIPE_LLAMACPP_URL", "http://WillPC:8080/")
    s = AiSettings.from_env()
    assert [(b.kind, b.url) for b in s.backends] == [
        ("llamacpp", "http://WillPC:8080"), ("ollama", "http://127.0.0.1:11434"),
    ]
    assert s.backends[0].label == "llama.cpp on willpc" and s.backends[0].api_key == ""
    monkeypatch.setenv("RECIPE_LLAMACPP_API_KEY", "sekrit")
    assert AiSettings.from_env().backends[0].api_key == "sekrit"
    assert "sekrit" not in repr(AiSettings.from_env())

    monkeypatch.setenv("RECIPE_OLLAMA_MODEL", "off")
    assert [b.kind for b in AiSettings.from_env().backends] == ["llamacpp"]
    monkeypatch.delenv("RECIPE_LLAMACPP_URL")
    assert not AiSettings.from_env().enabled


def test_photo_from_url(client, monkeypatch):
    from app.routers import recipes as recipes_router
    from conftest import make_recipe
    from test_recipes import picture

    png = picture((400, 300))
    monkeypatch.setattr(recipes_router, "fetch", lambda url, max_bytes: (png, "image/png", url))
    recipe = make_recipe(client, "Toast", ["bread"])
    r = client.post(f"/api/recipes/{recipe['id']}/photo-url", json={"url": "https://example.com/toast.png"})
    assert r.status_code == 200
    assert client.get(r.json()["photo_url"]).headers["content-type"] == "image/webp"

    monkeypatch.setattr(recipes_router, "fetch", lambda url, max_bytes: (b"<html>", "text/html", url))
    r = client.post(f"/api/recipes/{recipe['id']}/photo-url", json={"url": "https://example.com/page"})
    assert r.status_code == 415


CARD_OCR = """Thai Stir Fry
Serves 1.
INGREDIENTS
STIR FRY PEANUT SAUCE 1t maple syrup
1/2ccookedbrownrice 2tpeanut butter 1T rice vinegar
2c veggies 1/2t sesame oil 1t lime juice (optional)
10jumbo shrimp 2t soy sauce 1t Sriracha (optional)
DIRECTIONS
1. Prepare brown rice according to package directions and measure it cooked.
2. Stir fry the veggies with coconut oil spray until they are tender.
TIPS: You can sub noodles for brown rice.
"""


def picture_bytes(fmt="PNG", size=(800, 1000)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, "white").save(buf, fmt)
    return buf.getvalue()


def fake_tesseract(monkeypatch, text=CARD_OCR):
    seen = []

    def run(png, threshold=0):
        seen.append(png)
        return text.strip()

    monkeypatch.setattr(ocr_module, "_tesseract", run)
    monkeypatch.setattr(ocr_module, "ocr_available", lambda: True)
    return seen


def test_ocr_repairs():
    assert repair.split_columns("2c veggies 1/2t sesame oil") == ["2c veggies", "1/2t sesame oil"]
    assert repair.split_columns("STIR FRY 1t maple syrup") == ["1t maple syrup"]
    assert repair.split_columns("1 1/2 cups flour") == ["1 1/2 cups flour"]
    assert repair.fix_fractions("V2 cup mayonnaise") == "1/2 cup mayonnaise"
    assert repair.fix_fractions("W/2 red onion") == "1/2 red onion"
    assert repair.fix_fractions("1/zc rice") == "1/2c rice"
    assert repair.fix_fractions("Vanilla 2 tsp") == "Vanilla 2 tsp"
    draft = RecipeDraft(ingredients=["1/4 teaspoon black pepper i", "For the rest: |", "6 pitas"])
    repair.repair_draft(draft)
    assert draft.ingredients == ["1/4 teaspoon black pepper", "6 pitas"]
    assert repair.unglue("2tpeanut butter") == "2t peanut butter"
    assert repair.unglue("1/2ccookedbrownrice") == "1/2c cooked brown rice"
    assert repair.unglue("10jumbo shrimp") == "10 jumbo shrimp"
    assert repair.unglue("2tomatoes") == "2 tomatoes"
    assert repair.unglue("3xqzvb stuff") == "3xqzvb stuff"  # unsure: left alone


@pytest.mark.parametrize("name,fmt", [("card.jpg", "JPEG"), ("card.png", "PNG"), ("card.webp", "WEBP")])
def test_picture_of_a_recipe_needs_no_ai(client, monkeypatch, name, fmt):
    seen = fake_tesseract(monkeypatch)
    r = client.post("/api/import/file", files={"file": (name, picture_bytes(fmt), "image/*")})
    assert r.status_code == 200, r.text
    d = r.json()
    assert seen and d["method"] == "headings" and d["title"] == "Thai Stir Fry" and d["servings"] == 1
    raws = [ln["raw"] for ln in d["lines"]]
    assert len(raws) == 10 and "1/2c cooked brown rice" in raws and "2t peanut butter" in raws
    assert "Read from a picture" in d["warnings"][0]
    assert "TIPS" not in d["instructions"] and "sub noodles" in d["instructions"]


def test_best_of_several_readings_is_kept(monkeypatch):
    readings = iter(["nothing useful here at all, sorry about that friend", CARD_OCR.strip(), "x", "y"])
    monkeypatch.setattr(ocr_module, "_tesseract", lambda png, threshold=0: next(readings))
    assert ocr_module.image_text(picture_bytes()) == CARD_OCR.strip()


def test_small_pictures_are_enlarged(monkeypatch):
    seen = fake_tesseract(monkeypatch)
    ocr_module.image_text(picture_bytes(size=(700, 1400)))
    assert max(Image.open(io.BytesIO(seen[0])).size) == 3500


def test_word_document_that_is_just_a_picture(client, monkeypatch):
    fake_tesseract(monkeypatch)
    doc = Document()
    doc.add_picture(io.BytesIO(picture_bytes()))
    buf = io.BytesIO()
    doc.save(buf)
    d = client.post("/api/import/file", files={"file": ("card.docx", buf.getvalue(), "application/octet-stream")}).json()
    assert len(d["lines"]) == 10 and "Read from a picture" in d["warnings"][0]


def test_pdf_that_is_just_a_picture(client, monkeypatch):
    fake_tesseract(monkeypatch)
    buf = io.BytesIO()
    Image.new("RGB", (800, 1000), "white").save(buf, "PDF")
    d = client.post("/api/import/file", files={"file": ("card.pdf", buf.getvalue(), "application/pdf")}).json()
    assert len(d["lines"]) == 10 and "Read from a picture" in d["warnings"][0]


def test_document_with_real_text_skips_ocr(client, monkeypatch):
    seen = fake_tesseract(monkeypatch)
    doc = Document()
    for line in LEMON_TEXT.splitlines():
        doc.add_paragraph(line)
    doc.add_picture(io.BytesIO(picture_bytes()))
    buf = io.BytesIO()
    doc.save(buf)
    d = client.post("/api/import/file", files={"file": ("bars.docx", buf.getvalue(), "application/octet-stream")}).json()
    assert not seen and d["method"] == "headings" and d["warnings"] == []


def test_picture_problems_explain_themselves(client, monkeypatch):
    fake_tesseract(monkeypatch, "a blur")
    r = client.post("/api/import/file", files={"file": ("x.jpg", picture_bytes("JPEG"), "image/jpeg")})
    assert r.status_code == 422 and "Handwriting" in r.json()["detail"]
    r = client.post("/api/import/file", files={"file": ("x.heic", b"....ftypheic", "image/heic")})
    assert r.status_code == 422 and "JPEG" in r.json()["detail"]
    monkeypatch.undo()
    monkeypatch.setenv("RECIPE_TESSERACT", "/nonexistent/tesseract")
    r = client.post("/api/import/file", files={"file": ("x.jpg", picture_bytes("JPEG"), "image/jpeg")})
    assert r.status_code == 422 and "apt install tesseract-ocr" in r.json()["detail"]
