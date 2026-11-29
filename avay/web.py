import logging
import re
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qs

import sqlalchemy as sa
from fastapi import HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from jinja2 import Environment, FileSystemLoader, select_autoescape

from . import acquisition, security
from .content import (
    FAQ,
    PACKAGES,
    PROVIDER_LINKS,
    SNAPSHOT_DATE,
    bot_url,
    examples,
    number,
    toman,
)

ROOT = Path(__file__).parent
TEMPLATES = Environment(
    loader=FileSystemLoader(ROOT / "templates"),
    autoescape=select_autoescape(["html"]),
    enable_async=False,
)
TEMPLATES.filters.update(
    number=number,
    toman=toman,
    tehran=lambda value: (
        datetime.fromtimestamp(value, acquisition.TEHRAN).strftime("%Y-%m-%d %H:%M")
        if value
        else "—"
    ),
)
LOGGER = logging.getLogger("avay")
VALID_PERCENT = re.compile(rb"%(?![a-fA-F0-9]{2})")


def page(template, settings, status=200, **context):
    return HTMLResponse(
        TEMPLATES.get_template(template).render(
            settings=settings,
            links=PROVIDER_LINKS,
            **context,
        ),
        status_code=status,
    )


def public_page(template, settings, **context):
    return page(
        template,
        settings,
        packs=PACKAGES,
        faq=FAQ,
        snapshot_date=SNAPSHOT_DATE,
        samples=examples(),
        **context,
    )


def redirect(url):
    return RedirectResponse(url, status_code=303)


async def request_body(request: Request, maximum=32_768):
    length = request.headers.get("content-length")
    if length and (
        not length.isascii()
        or not length.isdecimal()
        or len(length) > 8
        or int(length) > maximum
    ):
        raise HTTPException(413, "Request too large")
    data = bytearray()
    async for chunk in request.stream():
        data.extend(chunk)
        if len(data) > maximum:
            raise HTTPException(413, "Request too large")
    return bytes(data)


async def form_fields(request, settings):
    if request.headers.get("origin") != settings.public_url:
        raise HTTPException(403, "Invalid request origin")
    if (
        request.headers.get("content-type", "").split(";")[0]
        != "application/x-www-form-urlencoded"
    ):
        raise HTTPException(415, "Invalid form encoding")
    payload = await request_body(request, 14_000)
    try:
        if VALID_PERCENT.search(payload):
            raise ValueError("Invalid escape")
        fields = parse_qs(
            payload.decode("ascii"),
            keep_blank_values=True,
            max_num_fields=24,
            encoding="utf-8",
            errors="strict",
            strict_parsing=True,
        )
        if any(len(values) != 1 for values in fields.values()):
            raise ValueError("Duplicate field")
        return {key: values[0] for key, values in fields.items()}
    except (UnicodeError, ValueError):
        raise HTTPException(400, "Invalid form") from None


def track(engine, request, name, source):
    address = request.client.host if request.client else "unavailable"
    try:
        with engine.begin() as connection:
            if security.rate_allowed(connection, name, address, limit=120):
                acquisition.add_event(connection, name, source)
    except sa.exc.SQLAlchemyError:
        LOGGER.warning("analytics_write_unavailable")


def campaign_from(request):
    return acquisition.campaign(request.query_params.get("utm_campaign", ""))


def bot_target(settings, campaign):
    return bot_url(settings.telegram_username, f"c_{campaign}" if campaign else "web")
