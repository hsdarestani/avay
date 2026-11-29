import re
import secrets
from decimal import Decimal, InvalidOperation

import sqlalchemy as sa
from fastapi import APIRouter, HTTPException, Request
from sqlalchemy.exc import IntegrityError
from starlette.concurrency import run_in_threadpool

from . import acquisition as ac
from . import db, features, finance, provider, security
from .web import form_fields, page, redirect

SECTIONS = {
    "overview": "نمای کلی",
    "customers": "مشتریان",
    "purchases": "بررسی خرید",
    "models": "مدل‌ها و تعرفه‌ها",
    "support": "پشتیبانی",
    "finance": "مالی",
    "system": "تنظیمات و گزارش‌ها",
}
ACTIONS = {
    "assisted": ("operator", "customers"),
    "note": ("operator", "customers"),
    "purchase": ("operator", "purchases"),
    "ticket": ("operator", "support"),
    "visibility": ("operator", "models"),
    "model_details": ("operator", "models"),
    "markup": ("owner", "models"),
    "credential": ("owner", "system"),
    "sync": ("owner", "system"),
    "flag": ("owner", "system"),
    "announcement": ("operator", "system"),
    "archive": ("operator", "system"),
    "logout": ("analyst", "overview"),
}
ROLE = {"analyst": 0, "operator": 1, "owner": 2}
LOGIN_COOKIE = "avay_login"
SESSION_COOKIE = "avay_session"


def parse_int(raw, maximum=10**15, minimum=1):
    raw = raw.translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789"))
    if not re.fullmatch(r"[0-9]{1,19}", raw) or not minimum <= int(raw) <= maximum:
        raise ValueError("عدد خارج از محدوده یا قالب معتبر است.")
    return int(raw)


def price(raw):
    if not raw:
        return None
    if not re.fullmatch(r"[0-9]{1,12}(?:\.[0-9]{1,8})?", raw):
        raise ValueError("نرخ نامعتبر است. رقم لاتین و نقطه اعشار وارد کنید.")
    try:
        return Decimal(raw)
    except InvalidOperation:
        raise ValueError("نرخ نامعتبر است.") from None


def require_row(connection, table, target):
    result = db.row(connection, sa.select(table).where(table.c.id == target))
    if not result:
        raise ValueError("رکورد پیدا نشد.")
    return result


def apply_action(connection, settings, admin, action, data):
    actor = admin["id"]
    target = (
        parse_int(data.get("id", ""), 2**63 - 1)
        if action
        in {
            "assisted",
            "note",
            "purchase",
            "ticket",
            "visibility",
            "model_details",
            "markup",
            "archive",
        }
        else None
    )
    if action == "assisted":
        customer = require_row(connection, db.customers, target)
        changed = connection.scalar(
            db.customers.update()
            .where(
                db.customers.c.id == target,
                db.customers.c.state.in_(["new", "requested"]),
            )
            .values(state="assisted")
            .returning(db.customers.c.id)
        )
        if changed is not None:
            ac.notify(
                connection, customer["id"], "درخواست راه‌اندازی شما در حال پیگیری است."
            )
    elif action == "note":
        require_row(connection, db.customers, target)
        note = security.safe_text(data.get("note", ""), 500)
        connection.execute(
            db.notes.insert().values(customer_id=target, admin_id=actor, body=note)
        )
    elif action == "purchase":
        decision = data.get("decision", "")
        evidence = security.safe_text(data.get("evidence", ""), 350, 10)
        amount_irr = None
        if decision == "verify":
            amount_irr = finance.normalize_amount(
                parse_int(data.get("amount", "")), data.get("unit", "")
            )
        ac.review_purchase(
            connection,
            target,
            actor,
            decision,
            evidence,
            data.get("reference", "").strip(),
            data.get("account", "").strip(),
            amount_irr,
            data.get("paid_on", ""),
        )
        return
    elif action == "ticket":
        ticket = require_row(connection, db.tickets, target)
        reply = security.safe_text(data.get("reply", ""), 1200, 3)
        updated = connection.scalar(
            db.tickets.update()
            .where(
                db.tickets.c.id == target,
                db.tickets.c.status == "open",
            )
            .values(reply=reply, status="closed")
            .returning(db.tickets.c.id)
        )
        if updated is None:
            raise ValueError("تیکت قبلاً پاسخ داده شده است.")
        ac.notify(connection, ticket["customer_id"], f"پاسخ تیکت {target}\n{reply}")
    elif action in {"visibility", "model_details", "markup"}:
        require_row(connection, db.models, target)
        if action == "visibility":
            connection.execute(
                db.models.update()
                .where(db.models.c.id == target)
                .values(
                    visible=data.get("visible") == "1",
                    updated_at=db.now(),
                )
            )
        elif action == "model_details":
            price_in = price(data.get("input", ""))
            price_out = price(data.get("output", ""))
            if (price_in is not None or price_out is not None) and data.get(
                "confirmed"
            ) != "yes":
                raise ValueError("منبع نرخ را در صفحه عمومی دی‌روتر بررسی و تأیید کنید.")
            connection.execute(
                db.models.update()
                .where(db.models.c.id == target)
                .values(
                    name=security.safe_text(data.get("name", ""), 150),
                    category=security.safe_text(data.get("category", ""), 60),
                    description=security.safe_text(data.get("description", ""), 400),
                    input_hosh_1k=price_in,
                    output_hosh_1k=price_out,
                    pricing_source="https://ai.apiconsole.ir/#models"
                    if price_in is not None or price_out is not None
                    else None,
                    updated_at=db.now(),
                )
            )
        else:

            def optional_cost(field):
                raw = data.get(field, "")
                return parse_int(raw, minimum=0) if raw else None

            connection.execute(
                db.pricing_rules.insert().values(
                    model_id=target,
                    admin_id=actor,
                    effective_at=db.now(),
                    markup_bps=parse_int(data.get("markup", ""), 100000, 0),
                    input_cost_irr_1m=optional_cost("input_cost"),
                    output_cost_irr_1m=optional_cost("output_cost"),
                )
            )
    elif action == "credential":
        provider.save_credential(
            connection, settings.credential_key, data.get("credential", ""), actor
        )
        return
    elif action == "flag":
        if data.get("enabled") not in {"0", "1"}:
            raise ValueError("وضعیت نامعتبر است.")
        features.save(connection, data.get("name", ""), data["enabled"] == "1", actor)
        return
    elif action == "announcement":
        body = security.safe_text(data.get("body", ""), 600, 3)
        connection.execute(db.announcements.insert().values(body=body))
    elif action == "archive":
        require_row(connection, db.announcements, target)
        connection.execute(
            db.announcements.update()
            .where(db.announcements.c.id == target)
            .values(active=False)
        )
    db.record_audit(connection, actor, action, target if target else "settings")


def dashboard_data(connection, section, query, page_number):
    context = {}
    offset = (page_number - 1) * 30
    if section in {"overview", "finance"}:
        context["margin"] = db.row(
            connection,
            sa.select(
                sa.func.sum(db.usage.c.retail_irr).label("retail"),
                sa.func.sum(db.usage.c.wholesale_irr).label("wholesale"),
            ),
        )
    if section == "overview":
        context["metrics"] = ac.snapshot(connection)
    elif section == "customers":
        statement = sa.select(db.customers, db.provider_accounts.c.reference).outerjoin(
            db.provider_accounts,
            sa.and_(
                db.provider_accounts.c.customer_id == db.customers.c.id,
                db.provider_accounts.c.provider == ac.PROVIDER,
            ),
        )
        if query:
            columns = (
                db.customers.c.display_name,
                db.customers.c.username,
                db.provider_accounts.c.reference,
                sa.cast(db.customers.c.telegram_id, sa.String),
            )
            statement = statement.where(
                sa.or_(
                    *(column.icontains(query, autoescape=True) for column in columns)
                )
            )
        context["customers"] = entries = db.rows(
            connection,
            statement.order_by(
                db.customers.c.id.desc(),
            )
            .offset(offset)
            .limit(31),
        )
        ids = [customer["id"] for customer in entries[:30]]
        for name, table in (
            ("notes", db.notes),
            ("history", db.provider_purchases),
            ("ticket_history", db.tickets),
        ):
            versions = (
                sa.select(
                    table,
                    sa.func.row_number()
                    .over(
                        partition_by=table.c.customer_id,
                        order_by=table.c.id.desc(),
                    )
                    .label("position"),
                )
                .where(table.c.customer_id.in_(ids))
                .subquery()
            )
            context[name] = db.rows(
                connection,
                sa.select(versions)
                .where(
                    versions.c.position <= 5,
                )
                .order_by(versions.c.customer_id, versions.c.position),
            )
    elif section == "purchases":
        context["purchases"] = entries = db.rows(
            connection,
            sa.select(
                db.provider_purchases,
                db.customers.c.display_name,
                db.provider_accounts.c.reference.label("account_reference"),
            )
            .join(
                db.customers, db.customers.c.id == db.provider_purchases.c.customer_id
            )
            .outerjoin(
                db.provider_accounts,
                sa.and_(
                    db.provider_accounts.c.customer_id == db.customers.c.id,
                    db.provider_accounts.c.provider == db.provider_purchases.c.provider,
                ),
            )
            .order_by(
                sa.case((db.provider_purchases.c.status == "pending", 0), else_=1),
                db.provider_purchases.c.id.desc(),
            )
            .offset(offset)
            .limit(31),
        )
    elif section == "models":
        statement = sa.select(db.models)
        if query:
            statement = statement.where(
                db.models.c.upstream_id.icontains(query, autoescape=True)
            )
        context["models"] = entries = db.rows(
            connection,
            statement.order_by(
                db.models.c.id,
            )
            .offset(offset)
            .limit(31),
        )
        latest = (
            sa.select(
                db.pricing_rules.c.model_id,
                sa.func.max(db.pricing_rules.c.id).label("id"),
            )
            .where(db.pricing_rules.c.model_id.in_([m["id"] for m in entries[:30]]))
            .group_by(
                db.pricing_rules.c.model_id,
            )
            .subquery()
        )
        context["rules"] = {
            rule["model_id"]: rule
            for rule in db.rows(
                connection,
                sa.select(db.pricing_rules).join(
                    latest,
                    latest.c.id == db.pricing_rules.c.id,
                ),
            )
        }
        context["retail_prices"] = {
            model_id: [
                finance.retail_price(rule[field], rule["markup_bps"])
                if rule[field] is not None
                else None
                for field in ("input_cost_irr_1m", "output_cost_irr_1m")
            ]
            for model_id, rule in context["rules"].items()
        }
    elif section == "support":
        context["tickets"] = entries = db.rows(
            connection,
            sa.select(
                db.tickets,
                db.customers.c.display_name,
            )
            .join(db.customers, db.customers.c.id == db.tickets.c.customer_id)
            .order_by(
                sa.case((db.tickets.c.status == "open", 0), else_=1),
                db.tickets.c.id.desc(),
            )
            .offset(offset)
            .limit(31),
        )
    elif section == "finance":
        for name, table, ordering in (
            ("intents", db.payment_intents, db.payment_intents.c.id),
            ("wallets", db.wallets, db.wallets.c.customer_id),
            ("entries", db.ledger, db.ledger.c.id),
            ("refunds", db.refunds, db.refunds.c.id),
            ("reconciliations", db.reconciliations, db.reconciliations.c.id),
        ):
            context[name] = db.rows(
                connection, sa.select(table).order_by(ordering.desc()).limit(30)
            )
    else:
        context["flags"] = [
            (name, label, features.enabled(connection, name))
            for name, label in features.PILOT_FLAGS.items()
        ]
        context["announcements"] = db.rows(
            connection,
            sa.select(db.announcements)
            .order_by(
                db.announcements.c.id.desc(),
            )
            .limit(30),
        )
        context["audit"] = db.rows(
            connection, sa.select(db.audit).order_by(db.audit.c.id.desc()).limit(30)
        )
        context["provider_jobs"] = db.rows(
            connection,
            sa.select(db.provider_jobs)
            .order_by(
                db.provider_jobs.c.id.desc(),
            )
            .limit(15),
        )
        context["outbox"] = db.rows(
            connection,
            sa.select(
                db.outbox.c.state,
                db.outbox.c.error_code,
                sa.func.count().label("count"),
            ).group_by(db.outbox.c.state, db.outbox.c.error_code),
        )
        context["oldest_queued"] = connection.scalar(
            sa.select(sa.func.min(db.outbox.c.created_at)).where(
                db.outbox.c.state == "queued"
            )
        )
        context["has_credential"] = bool(
            connection.scalar(sa.select(db.provider_secrets.c.provider))
        )
    paged = {
        "customers": "customers",
        "purchases": "purchases",
        "models": "models",
        "support": "tickets",
    }
    if section in paged:
        key = paged[section]
        context["has_next"] = len(context[key]) == 31
        context[key] = context[key][:30]
    return context


def router(settings, engine):
    panel = APIRouter(prefix="/admin", include_in_schema=False)

    def read_admin(request):
        with engine.connect() as connection:
            return security.session(connection, request.cookies.get(SESSION_COOKIE))

    def login_view(error=None, status=200):
        nonce = secrets.token_urlsafe(24)
        response = page(
            "login.html",
            settings,
            status,
            nonce=nonce,
            error=error,
            title="ورود مدیریت",
        )
        response.set_cookie(
            LOGIN_COOKIE,
            nonce,
            max_age=600,
            path="/admin",
            httponly=True,
            secure=settings.secure,
            samesite="strict",
        )
        return response

    @panel.get("/login")
    def login_get(request: Request):
        return redirect("/admin") if read_admin(request) else login_view()

    @panel.post("/login")
    async def login_post(request: Request):
        data = await form_fields(request, settings)
        nonce = request.cookies.get(LOGIN_COOKIE, "")
        supplied = data.get("csrf", "")
        if (
            not nonce
            or not supplied.isascii()
            or not secrets.compare_digest(nonce, supplied)
        ):
            raise HTTPException(403, "Invalid login token")
        username = data.get("username", "").strip().lower()
        password = data.get("password", "")
        address = request.client.host if request.client else "unavailable"

        def authenticate():
            with engine.begin() as connection:
                if not security.rate_allowed(
                    connection, "login_ip", address, limit=15, window=600
                ):
                    return 429, None
                if not security.rate_allowed(
                    connection, "login_account", username[:80], limit=8, window=600
                ):
                    return 429, None
            with engine.begin() as connection:
                return 401, security.sign_in(connection, username, password)

        status, token = await run_in_threadpool(authenticate)
        if not token:
            error = (
                "درخواست‌ها زیاد است. کمی بعد دوباره تلاش کنید."
                if status == 429
                else "نام کاربری یا رمز عبور معتبر نیست."
            )
            return login_view(error, status)
        response = redirect("/admin")
        response.delete_cookie(LOGIN_COOKIE, path="/admin")
        response.set_cookie(
            SESSION_COOKIE,
            token,
            max_age=security.SESSION_SECONDS,
            path="/admin",
            httponly=True,
            secure=settings.secure,
            samesite="strict",
        )
        return response

    def show_dashboard(request, section, *, error=None, status=200):
        if section not in SECTIONS:
            raise HTTPException(404)
        admin = read_admin(request)
        if not admin:
            return redirect("/admin/login")
        if admin["role"] == "analyst" and section != "overview":
            raise HTTPException(403, "Access denied")
        query = request.query_params.get("q", "").strip()[:80]
        try:
            number = parse_int(request.query_params.get("page", "1"), 10000)
        except ValueError:
            raise HTTPException(400, "Invalid page") from None
        with engine.connect() as connection:
            context = dashboard_data(connection, section, query, number)
        return page(
            "admin.html",
            settings,
            status,
            title=SECTIONS[section],
            sections=SECTIONS,
            current=section,
            admin=admin,
            q=query,
            page_number=number,
            error=error,
            request_saved=request.query_params.get("saved") == "1",
            **context,
        )

    @panel.get("")
    def dashboard(request: Request):
        return show_dashboard(request, "overview")

    @panel.get("/{section}")
    def section_page(section: str, request: Request):
        return show_dashboard(request, section)

    @panel.post("/actions/{action}")
    async def action_post(action: str, request: Request):
        if action not in ACTIONS:
            raise HTTPException(404)
        admin = await run_in_threadpool(read_admin, request)
        if not admin:
            raise HTTPException(401)
        required, section = ACTIONS[action]
        if ROLE[admin["role"]] < ROLE[required]:
            raise HTTPException(403, "Access denied")
        data = await form_fields(request, settings)
        supplied = data.get("csrf", "")
        if not supplied.isascii() or not secrets.compare_digest(
            admin["csrf"], supplied
        ):
            raise HTTPException(403, "Invalid form token")

        def handle():
            if action == "sync":
                if not provider.sync_catalog(
                    engine, settings.credential_key, admin["id"]
                ):
                    raise ValueError(
                        "همگام‌سازی انجام نشد. نتیجه را در سوابق بررسی کنید."
                    )
                return
            with engine.begin() as connection:
                if action == "logout":
                    security.sign_out(connection, request.cookies[SESSION_COOKIE])
                    db.record_audit(
                        connection, admin["id"], "admin_logout", admin["username"]
                    )
                else:
                    apply_action(connection, settings, admin, action, data)

        try:
            await run_in_threadpool(handle)
        except ValueError as error:
            message = (
                str(error)
                if not isinstance(error, finance.FinancialConflict)
                else "مبلغ یا واحد پول معتبر نیست."
            )
            return await run_in_threadpool(
                show_dashboard, request, section, error=message, status=400
            )
        except IntegrityError:
            return await run_in_threadpool(
                show_dashboard,
                request,
                section,
                error="این شناسه حساب یا تراکنش قبلاً ثبت شده است.",
                status=409,
            )
        if action == "logout":
            response = redirect("/admin/login")
            response.delete_cookie(SESSION_COOKIE, path="/admin")
            return response
        response = redirect(f"/admin/{section}?saved=1")
        return response

    return panel
