import logging
from html import escape
from typing import Annotated

import httpx
import sqlalchemy as sa
from pydantic import BaseModel, Field, StringConstraints

from . import acquisition as ac
from . import db, features, security
from .content import FAQ, PROVIDER_LINKS, bot_url, examples, number, toman
from .provider import catalog

MaxID = Annotated[int, Field(gt=0, le=2**52)]
STATUS = {
    "pending": "در صف بررسی",
    "verified": "تأییدشده",
    "rejected": "ردشده",
    "reversed": "برگشت‌خورده",
}
CUSTOMER = {
    "new": "عضو آوای",
    "requested": "درخواست راه‌اندازی ثبت شده",
    "assisted": "در حال راه‌اندازی",
    "verified": "خریدار تأییدشده",
}
LABELS = [
    [("خرید اعتبار", "buy"), ("مدل‌ها و تعرفه‌ها", "models")],
    [("کلیدهای API", "keys"), ("کیف پول من", "wallet")],
    [("گزارش مصرف", "usage"), ("راهنمای اتصال", "guide")],
    [("دعوت از دوستان", "refer"), ("پشتیبانی", "support")],
    [("پروفایل", "profile"), ("اطلاعیه‌ها", "news")],
]


class User(BaseModel):
    id: MaxID
    first_name: Annotated[str, StringConstraints(max_length=150)]
    username: Annotated[str, StringConstraints(max_length=64)] | None = None
    is_bot: bool = False


class Chat(BaseModel):
    id: int
    type: str


class Message(BaseModel):
    message_id: MaxID
    chat: Chat
    sender: User | None = Field(None, alias="from")
    text: Annotated[str, StringConstraints(max_length=8192)] | None = None


class Callback(BaseModel):
    id: Annotated[str, StringConstraints(max_length=100)]
    sender: User = Field(alias="from")
    message: Message | None = None
    data: Annotated[str, StringConstraints(max_length=64)] | None = None


class Update(BaseModel):
    update_id: MaxID
    message: Message | None = None
    callback_query: Callback | None = None


def keyboard(rows):
    return {
        "inline_keyboard": [
            [
                {
                    "text": text,
                    "url" if target.startswith("https://") else "callback_data": target,
                }
                for text, target in row
            ]
            for row in rows
        ]
    }


def queue(connection, method, payload):
    connection.execute(db.outbox.insert().values(method=method, payload=payload))


def menu(text="آوای | دسترسی به API هوش مصنوعی"):
    return text, LABELS


def render_models(connection, models, offset=None):
    buttons = [[(model["name"], f"model_{model['id']}")] for model in models]
    if offset is not None:
        pages = []
        if offset:
            pages.append(("صفحه قبل", f"models_{offset - 8}"))
        if len(models) == 8 and catalog(connection, limit=1, offset=offset + 8):
            pages.append(("صفحه بعد", f"models_{offset + 8}"))
        if pages:
            buttons.append(pages)
    buttons.extend(
        [[("دسته‌بندی", "categories"), ("جست‌وجو", "search")], [("منوی اصلی", "home")]]
    )
    return (
        "مدل‌ها و نرخ‌های مرجع دی‌روتر" if models else "مدلی در این فهرست پیدا نشد."
    ), buttons


def navigate(connection, settings, customer, action):
    customer_id = customer["id"]
    back = [[("منوی اصلی", "home")]]
    provider_panel = [[("ورود به دی‌روتر", PROVIDER_LINKS["login"])], *back]
    stages = {"claim": "claim", "ticket": "ticket", "search": "search"}
    ac.set_customer(connection, customer_id, conversation=stages.get(action))
    if action == "buy":
        return (
            "خرید و شارژ حساب مستقیماً در دی‌روتر انجام می‌شود. برای پیگیری در آوای، پس از پرداخت شناسه تراکنش را ثبت کنید.",
            [
                [
                    ("ساخت حساب دی‌روتر", PROVIDER_LINKS["signup"]),
                    ("ورود به دی‌روتر", PROVIDER_LINKS["login"]),
                ],
                [("درخواست راه‌اندازی", "onboard"), ("ثبت شناسه خرید", "claim")],
                [("سوابق خرید", "history")],
                *back,
            ],
        )
    if action == "onboard":
        if customer["state"] == "new":
            ac.set_customer(connection, customer_id, state="requested")
            ac.add_event(
                connection, "onboarding_request", customer["source"], customer_id
            )
        return "وضعیت راه‌اندازی: " + CUSTOMER.get(
            "requested" if customer["state"] == "new" else customer["state"],
        ), [[("پیگیری از پشتیبانی", "support")], *back]
    if action == "claim":
        if not features.enabled(connection, "purchase_claims"):
            ac.set_customer(connection, customer_id, conversation=None)
            return (
                "ثبت شناسه خرید موقتاً متوقف شده است. برای پیگیری با پشتیبانی تماس بگیرید.",
                back,
            )
        return (
            "شناسه تراکنش دی‌روتر را بفرستید. اطلاعات کارت، رمز یا کلید API را ارسال نکنید.",
            back,
        )
    if action == "history":
        purchases = db.rows(
            connection,
            sa.select(db.provider_purchases)
            .where(
                db.provider_purchases.c.customer_id == customer_id,
            )
            .order_by(db.provider_purchases.c.id.desc())
            .limit(8),
        )
        lines = "\n".join(
            f"{p['claimed_reference']} · {STATUS[p['status']]}"
            + (f" · {toman(p['amount_irr'])} تومان" if p["amount_irr"] else "")
            for p in purchases
        )
        return (
            "سوابق خرید\n" + lines if lines else "هنوز خریدی برای بررسی ثبت نشده است."
        ), [[("خرید اعتبار", "buy")], *back]
    if action in {"keys", "wallet", "usage"}:
        messages = {
            "keys": "کلید API را در پنل دی‌روتر بسازید و مدیریت کنید. کلید را در ربات وارد نکنید.",
            "wallet": "موجودی واقعی در حساب دی‌روتر قابل مشاهده است.",
            "usage": "مصرف توکن و هزینه را در گزارش مصرف حساب دی‌روتر ببینید.",
        }
        return messages[action], provider_panel
    if action == "profile":
        return (
            f"{customer['display_name']}\n{CUSTOMER[customer['state']]}\nشناسه آوای: {number(customer_id)}",
            [
                [("سوابق خرید", "history"), ("تنظیم اعلان", "notify")],
                *back,
            ],
        )
    if action == "notify":
        enabled = not customer["notifications"]
        ac.set_customer(connection, customer_id, notifications=enabled)
        return (
            "اعلان‌های وضعیت فعال شد." if enabled else "اعلان‌های وضعیت غیرفعال شد.",
            back,
        )
    if action == "guide":
        languages = list(examples())
        return (
            "ابتدا در دی‌روتر کلید بسازید. شناسه مدل و کلید دی‌روتر را در متغیرهای محیطی نمونه قرار دهید.",
            [
                [(lang, f"code_{index}") for index, lang in enumerate(languages)],
                [("راهنمای دی‌روتر", PROVIDER_LINKS["docs"]), ("سؤالات متداول", "faq")],
                *back,
            ],
        )
    if action in {"code_0", "code_1", "code_2"}:
        language, sample = list(examples().items())[int(action[-1])]
        return (
            f"{language}\n<pre>{escape(sample)}</pre>",
            [[("راهنمای اتصال", "guide")], *back],
        )
    if action == "faq":
        return "\n\n".join(f"{q}\n{a}" for q, a in FAQ), back
    if action == "refer":
        link = bot_url(settings.telegram_username, f"r_{customer['referral_code']}")
        invited = connection.scalar(
            sa.select(sa.func.count())
            .select_from(db.customers)
            .where(
                db.customers.c.referred_by == customer_id,
            )
        )
        return f"لینک دعوت شما\n{link}\nعضویت از این لینک: {number(invited)}", back
    if action == "news":
        if not features.enabled(connection, "announcements"):
            return "اطلاعیه فعالی وجود ندارد.", back
        news = connection.scalars(
            sa.select(db.announcements.c.body)
            .where(
                db.announcements.c.active.is_(True),
            )
            .order_by(db.announcements.c.id.desc())
            .limit(3)
        ).all()
        return "\n\n".join(news) if news else "اطلاعیه فعالی وجود ندارد.", back
    if action == "support":
        tickets = db.rows(
            connection,
            sa.select(db.tickets)
            .where(
                db.tickets.c.customer_id == customer_id,
            )
            .order_by(db.tickets.c.id.desc())
            .limit(3),
        )
        links = [
            (f"تیکت {number(ticket['id'])}", f"ticket_{ticket['id']}")
            for ticket in tickets
        ]
        return "پشتیبانی آوای\nدرخواست جدید ثبت کنید یا پاسخ تیکت قبلی را ببینید.", [
            [("ثبت تیکت", "ticket")],
            *[[link] for link in links],
            *back,
        ]
    if action == "ticket":
        return (
            "متن درخواست خود را بفرستید. کلید API، رمز و اطلاعات کارت را وارد نکنید.",
            back,
        )
    if (
        action.startswith("ticket_")
        and action[7:].isascii()
        and action[7:].isdigit()
        and len(action) <= 24
    ):
        ticket = db.row(
            connection,
            sa.select(db.tickets).where(
                db.tickets.c.id == int(action[7:]),
                db.tickets.c.customer_id == customer_id,
            ),
        )
        if ticket:
            return ticket["body"] + "\n\n" + (
                ticket["reply"] or "در انتظار پاسخ پشتیبانی"
            ), [[("پشتیبانی", "support")], *back]
    if action == "search":
        return "نام مدل، سازنده یا کاربرد را بفرستید.", back
    if action == "categories":
        categories = connection.scalars(
            sa.select(db.models.c.category)
            .where(
                db.models.c.visible.is_(True),
                db.models.c.availability != "unlisted",
            )
            .distinct()
            .order_by(db.models.c.category)
            .limit(30)
        ).all()
        return "دسته‌بندی مدل‌ها", [
            [(category, f"cat_{i}")] for i, category in enumerate(categories)
        ] + back
    if (
        action.startswith("cat_")
        and action[4:].isascii()
        and action[4:].isdigit()
        and len(action) <= 6
    ):
        categories = connection.scalars(
            sa.select(db.models.c.category)
            .where(
                db.models.c.visible.is_(True),
                db.models.c.availability != "unlisted",
            )
            .distinct()
            .order_by(db.models.c.category)
            .offset(int(action[4:]))
            .limit(1)
        ).first()
        if categories:
            return render_models(
                connection, catalog(connection, category=categories, limit=10)
            )
    if action == "models" or (
        action.startswith("models_")
        and action[7:].isascii()
        and action[7:].isdigit()
        and len(action) <= 12
    ):
        offset = 0 if action == "models" else int(action[7:])
        return render_models(
            connection, catalog(connection, limit=8, offset=offset), offset
        )
    if (
        action.startswith("model_")
        and action[6:].isascii()
        and action[6:].isdigit()
        and len(action) <= 24
    ):
        model = db.row(
            connection,
            sa.select(db.models).where(
                db.models.c.id == int(action[6:]),
                db.models.c.visible.is_(True),
                db.models.c.availability != "unlisted",
            ),
        )
        if model:
            pricing = "نرخ واحد تأیید نشده است."
            if model["pricing_source"]:
                pricing = (
                    f"ورودی {number(model['input_hosh_1k'])} · خروجی {number(model['output_hosh_1k'])}"
                    " هوش در هر ۱٬۰۰۰ توکن (نرخ مرجع)"
                )
            return (
                f"{model['name']}\n{model['upstream_id']}\n{model['description']}\n{pricing}",
                [[("فهرست مدل‌ها", "models")], *back],
            )
    return menu()


def accept_update(connection, settings, update):
    callback = update.callback_query
    message = callback.message if callback else update.message
    sender = callback.sender if callback else message.sender if message else None
    if (
        not message
        or not sender
        or sender.is_bot
        or message.chat.type != "private"
        or message.chat.id != sender.id
    ):
        return
    accepted = connection.scalar(
        db.insert(connection, db.updates)
        .values(
            id=update.update_id,
        )
        .on_conflict_do_nothing(index_elements=["id"])
        .returning(db.updates.c.id)
    )
    if accepted is None:
        return
    if not security.rate_allowed(connection, "telegram", str(sender.id), limit=30):
        if callback:
            queue(
                connection,
                "answerCallbackQuery",
                {
                    "callback_query_id": callback.id,
                    "text": "لطفاً چند لحظه صبر کنید.",
                },
            )
        return
    text = (message.text or "").strip()
    words = text.split(maxsplit=1)
    is_start = not callback and bool(words) and words[0].split("@")[0] == "/start"
    start = words[1] if is_start and len(words) > 1 else ""
    customer = ac.register(
        connection, sender.id, sender.first_name, sender.username, start
    )
    customer_id = customer["id"]
    if callback:
        queue(connection, "answerCallbackQuery", {"callback_query_id": callback.id})
        action = callback.data or "home"
        content, buttons = navigate(connection, settings, customer, action)
        params = {"chat_id": sender.id, "message_id": message.message_id}
        if action in {"code_0", "code_1", "code_2"}:
            params["parse_mode"] = "HTML"
        method = "editMessageText"
    else:
        method, params = "sendMessage", {"chat_id": sender.id}
        if is_start:
            ac.add_event(connection, "bot_start", customer["source"], customer_id)
            ac.set_customer(connection, customer_id, conversation=None)
            content, buttons = menu()
        elif text.startswith("/") or not customer["conversation"]:
            ac.set_customer(connection, customer_id, conversation=None)
            content, buttons = menu()
        elif customer["conversation"] == "search":
            ac.set_customer(connection, customer_id, conversation=None)
            content, buttons = render_models(
                connection, catalog(connection, search=text[:80], limit=8)
            )
        elif customer["conversation"] == "claim":
            try:
                if not features.enabled(connection, "purchase_claims"):
                    ac.set_customer(connection, customer_id, conversation=None)
                    raise ValueError("ثبت شناسه خرید موقتاً متوقف شده است.")
                new = ac.claim(connection, customer_id, text)
            except ValueError as error:
                content, buttons = str(error), [[("بازگشت", "buy")]]
            else:
                ac.set_customer(connection, customer_id, conversation=None)
                content = (
                    "خرید برای بررسی ثبت شد." if new else "این شناسه قبلاً ثبت شده است."
                )
                buttons = [[("سوابق خرید", "history"), ("منوی اصلی", "home")]]
        else:
            try:
                body = security.safe_text(text, 1200, 5)
            except ValueError as error:
                content, buttons = str(error), [[("بازگشت", "support")]]
            else:
                ticket_id = connection.execute(
                    db.tickets.insert()
                    .values(
                        customer_id=customer_id,
                        body=body,
                    )
                    .returning(db.tickets.c.id)
                ).scalar_one()
                ac.set_customer(connection, customer_id, conversation=None)
                content, buttons = (
                    f"تیکت {number(ticket_id)} ثبت شد.",
                    [[("پشتیبانی", "support"), ("منوی اصلی", "home")]],
                )
    queue(
        connection,
        method,
        {
            **params,
            "text": content,
            "reply_markup": keyboard(buttons),
            "link_preview_options": {"is_disabled": True},
        },
    )


class TelegramClient:
    def __init__(self, token):
        # HTTPX INFO request logs include the bot token in the Telegram URL.
        logging.getLogger("httpx").setLevel(logging.WARNING)
        logging.getLogger("httpcore").setLevel(logging.WARNING)
        self.endpoint = f"https://api.telegram.org/bot{token}"
        self.client = httpx.Client(timeout=10, follow_redirects=False)

    def call(self, method, payload):
        with_response = self.client.post(f"{self.endpoint}/{method}", json=payload)
        response = with_response.json()
        if not isinstance(response, dict):
            raise ValueError("Malformed Telegram response")
        return with_response.status_code, response


def send_next(engine, telegram):
    with engine.begin() as connection:
        pending = db.outbox.c
        item = db.row(
            connection,
            sa.select(db.outbox)
            .where(
                pending.state == "queued",
                pending.next_at <= db.now(),
            )
            .order_by(pending.id)
            .limit(1)
            .with_for_update(skip_locked=True),
        )
        if not item:
            return False
        attempt = item["attempts"] + 1
        lease = db.now() + 60
        connection.execute(
            db.outbox.update()
            .where(pending.id == item["id"])
            .values(
                attempts=attempt,
                next_at=lease,
            )
        )
    try:
        code, body = telegram.call(item["method"], item["payload"])
    except (httpx.HTTPError, ValueError):
        code, body = 503, {}
    state, error, delay = "sent", None, 0
    parameters = body.get("parameters")
    if (
        code == 429
        and isinstance(parameters, dict)
        and type(parameters.get("retry_after")) is int
    ):
        delay = min(max(parameters["retry_after"], 2), 3600)
    if not body.get("ok"):
        if (
            code == 400
            and item["method"] == "editMessageText"
            and "message is not modified" in str(body.get("description", ""))
        ):
            pass
        elif (code >= 500 or code == 429) and attempt < 6:
            state, error, delay = "queued", f"telegram_{code}", delay or 2**attempt
        else:
            state, error = "failed", f"telegram_{code}"
    with engine.begin() as connection:
        connection.execute(
            db.outbox.update()
            .where(
                pending.id == item["id"],
                pending.attempts == attempt,
                pending.next_at == lease,
            )
            .values(
                state=state,
                error_code=error,
                next_at=db.now() + delay,
                payload=item["payload"] if state == "queued" else {},
            )
        )
    return True
