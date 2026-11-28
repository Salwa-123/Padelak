import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text

from app.core.config import BASE_DIR, settings
from app.deps import DbSession

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
from app.routers import (
    auth,
    coaches,
    courts,
    fake_provider,
    home,
    owner,
    pages,
    partners,
    payments,
    profile,
    reservations,
    shop,
    tournaments,
    webhooks,
)

settings.media_dir.mkdir(parents=True, exist_ok=True)

app = FastAPI(
    title=settings.app_name,
    version="0.1.0",
    description="Padelak API: courts, partners, coaches, shop and tournaments.",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router)
app.include_router(home.router)
app.include_router(profile.router)
app.include_router(courts.router)
app.include_router(reservations.router)
app.include_router(tournaments.router)
app.include_router(partners.router)
app.include_router(partners.me)
app.include_router(coaches.public)
app.include_router(coaches.sessions)
app.include_router(shop.catalog)
app.include_router(shop.cart)
app.include_router(payments.cards)
app.include_router(payments.orders)
app.include_router(webhooks.router)
app.include_router(owner.router)
app.include_router(coaches.me)
if settings.payment_provider == "fake" and settings.environment != "production":
    app.include_router(fake_provider.router)
app.include_router(pages.router)
app.include_router(pages.admin_router)
app.include_router(shop.admin)
app.include_router(tournaments.admin)

app.mount(settings.media_url, StaticFiles(directory=settings.media_dir), name="media")

# A phone-sized test web app (web/index.html) for trying Padelak in a browser.
# Development only: the real mobile app replaces it.
WEB_DIR = BASE_DIR / "web"
if settings.environment != "production" and WEB_DIR.is_dir():
    app.mount("/app", StaticFiles(directory=WEB_DIR, html=True), name="web")

    @app.get("/", include_in_schema=False)
    def open_test_app():
        return RedirectResponse("/app/")


@app.get("/meta", tags=["health"])
def meta():
    """Lets the app know which mode the server runs in (e.g. to show a "live demo" banner)."""
    return {"app": settings.app_name, "environment": settings.environment, "demo": settings.is_demo}


@app.get("/health", tags=["health"])
def health(db: DbSession):
    """For uptime monitors / load balancers: 503 if the database can't be reached."""
    try:
        db.execute(text("SELECT 1"))
    except Exception:
        logging.getLogger(__name__).exception("Health check: database unreachable")
        return JSONResponse({"status": "error", "app": settings.app_name, "database": "unreachable"}, status_code=503)
    return {"status": "ok", "app": settings.app_name}
