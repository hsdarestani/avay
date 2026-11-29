import re
import secrets

import sqlalchemy as sa
from alembic.config import Config
from alembic.script import ScriptDirectory
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, PlainTextResponse
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.staticfiles import StaticFiles

from . import admin, db, provider, telegram
from .config import Settings
from .web import (
    LOGGER,
    ROOT,
    bot_target,
    campaign_from,
    public_page,
    redirect,
    request_body,
    track,
)

EXPECTED_REVISION = ScriptDirectory.from_config(
    Config(str(ROOT.parent / "alembic.ini"))
).get_current_head()


def create_app(settings=None, engine=None):
    settings = settings or Settings.from_env()
    engine = engine or db.engine_for(settings.database_url)
    app = FastAPI(title="AVAY", docs_url=None, redoc_url=None, openapi_url=None)
    allowed_hosts = (
        [settings.host]
        if settings.mode == "production"
        else [settings.host, "localhost", "127.0.0.1", "testserver"]
    )
    app.add_middleware(
        TrustedHostMiddleware, allowed_hosts=allowed_hosts, www_redirect=False
    )
    app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")
    app.include_router(admin.router(settings, engine))

    @app.middleware("http")
    async def response_headers(request, call_next):
        response = await call_next(request)
        response.headers["Content-Security-Policy"] = (
            "default-src 'none'; script-src 'self'; style-src 'self'; font-src 'self'; "
            "img-src 'self' data:; connect-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'"
        )
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = (
            "camera=(), microphone=(), geolocation=()"
        )
        if settings.secure:
            response.headers["Strict-Transport-Security"] = "max-age=31536000"
        if request.url.path.startswith("/admin"):
            response.headers["Cache-Control"] = "no-store"
            response.headers["X-Robots-Tag"] = "noindex, nofollow"
        return response

    @app.exception_handler(sa.exc.SQLAlchemyError)
    async def database_error(request, error):
        LOGGER.error(
            "database_request_failed method=%s error_type=%s",
            request.method,
            type(error).__name__,
        )
        return JSONResponse(
            {"detail": "Data service temporarily unavailable"}, status_code=503
        )

    @app.get("/healthz")
    def health():
        return {"status": "ok"}

    @app.get("/readyz")
    def ready():
        try:
            with engine.connect() as connection:
                revision = connection.scalar(
                    sa.text("select version_num from alembic_version")
                )
            if revision == EXPECTED_REVISION:
                return {"status": "ready"}
        except sa.exc.SQLAlchemyError:
            pass
        return JSONResponse({"status": "unavailable"}, status_code=503)

    @app.get("/")
    def landing(request: Request):
        campaign = campaign_from(request)
        track(
            engine,
            request,
            "landing_view",
            f"campaign:{campaign}" if campaign else "website",
        )
        query = request.query_params.get("q", "").strip()[:80]
        category = request.query_params.get("category", "").strip()[:60]
        raw_page = request.query_params.get("page", "1")
        page_number = int(raw_page) if re.fullmatch(r"[1-9][0-9]{0,2}", raw_page) else 1
        with engine.connect() as connection:
            models = provider.catalog(
                connection, query, category, limit=25, offset=(page_number - 1) * 24
            )
            categories = connection.scalars(
                sa.select(db.models.c.category)
                .where(
                    db.models.c.visible.is_(True),
                    db.models.c.availability != "unlisted",
                )
                .distinct()
                .order_by(db.models.c.category)
            ).all()
        return public_page(
            "landing.html",
            settings,
            title="آوای | دسترسی یکپارچه به مدل‌های هوش مصنوعی از طریق API",
            canonical=f"{settings.public_url}/",
            models=models[:24],
            categories=categories,
            query=query,
            chosen=category,
            campaign=campaign,
            page_number=page_number,
            has_next=len(models) > 24,
        )

    @app.get("/start")
    def start(request: Request):
        campaign = campaign_from(request)
        target = bot_target(settings, campaign)
        if target:
            track(
                engine,
                request,
                "bot_click",
                f"campaign:{campaign}" if campaign else "website",
            )
            return redirect(target)
        track(
            engine,
            request,
            "provider_click",
            f"campaign:{campaign}" if campaign else "website",
        )
        return redirect(f"{provider.DIR}/register")

    @app.get("/privacy")
    def privacy():
        return public_page(
            "policy.html",
            settings,
            title="حریم خصوصی",
            policy="privacy",
            canonical=f"{settings.public_url}/privacy",
        )

    @app.get("/terms")
    def terms():
        return public_page(
            "policy.html",
            settings,
            title="شرایط استفاده",
            policy="terms",
            canonical=f"{settings.public_url}/terms",
        )

    @app.get("/robots.txt")
    def robots():
        return PlainTextResponse(
            f"User-agent: *\nDisallow: /admin\nSitemap: {settings.public_url}/sitemap.xml\n"
        )

    @app.get("/sitemap.xml")
    def sitemap():
        from xml.sax.saxutils import escape

        paths = "".join(
            f"<url><loc>{escape(settings.public_url + path)}</loc></url>"
            for path in ("/", "/terms", "/privacy")
        )
        return PlainTextResponse(
            f'<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{paths}</urlset>',
            media_type="application/xml",
        )

    @app.post("/webhooks/telegram")
    async def telegram_webhook(request: Request):
        supplied = request.headers.get("X-Telegram-Bot-Api-Secret-Token", "")
        if not settings.telegram_token:
            raise HTTPException(404)
        if not supplied.isascii() or not secrets.compare_digest(
            settings.telegram_secret, supplied
        ):
            raise HTTPException(403)
        try:
            update = telegram.Update.model_validate_json(
                await request_body(request, 65_536)
            )
        except ValidationError:
            raise HTTPException(400, "Invalid Telegram update") from None

        def process():
            with engine.begin() as connection:
                telegram.accept_update(connection, settings, update)

        await run_in_threadpool(process)
        return {"ok": True}

    return app
