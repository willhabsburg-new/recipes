import mimetypes
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from .config import Settings, get_settings
from .db import get_db, init_engine
from .routers import auth, google, history, imports, ingredients, moderation, recipes, reviews, search, transfer
from .security import SecurityMiddleware
from .services.matcher import matcher
from .setup_db import check_current, upgrade

mimetypes.add_type("application/manifest+json", ".webmanifest")


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        init_engine(settings.database_url)
        if settings.auto_migrate:
            upgrade(settings.database_url)
        else:
            check_current(settings.database_url)
        matcher.invalidate()
        yield

    # no /docs or /openapi.json: nothing needs them, and they map the API for strangers
    app = FastAPI(title="Will's Recipes", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.settings = settings
    app.add_middleware(SecurityMiddleware, https=settings.cookie_secure)
    for r in (auth.router, google.router, history.router, imports.router, ingredients.router, moderation.router,
              recipes.router, reviews.router, search.router, transfer.router):
        app.include_router(r, prefix="/api")

    @app.api_route("/api/health", methods=["GET", "HEAD"], include_in_schema=False)
    def health(db: int = 0, session: Session = Depends(get_db)):
        """For Render and the uptime monitor. ?db=1 also checks (and so keeps awake) the database."""
        if db:
            try:
                session.execute(text("SELECT 1 FROM users LIMIT 1"))
            except SQLAlchemyError:
                return JSONResponse({"ok": False}, 503)
        return {"ok": True}

    dist = settings.frontend_dist

    @app.get("/{path:path}", include_in_schema=False)
    def frontend(path: str):
        """Serve the built PWA; unknown paths get index.html so client-side routes work."""
        if path == "api" or path.startswith("api/"):
            raise HTTPException(404, "Not found")
        index = dist / "index.html"
        if not index.is_file():
            raise HTTPException(404, "Frontend not built: run `make build`")
        target = (dist / path).resolve()
        if path and target.is_file() and target.is_relative_to(dist.resolve()):
            # hashed assets never change; everything else (index.html, sw.js) must revalidate
            immutable = Path(path).parts[0] == "assets"
            cache = "public, max-age=31536000, immutable" if immutable else "no-cache"
            return FileResponse(target, headers={"Cache-Control": cache})
        return FileResponse(index, headers={"Cache-Control": "no-cache"})

    return app


app = create_app()
