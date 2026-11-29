from decimal import Decimal

from .provider import BASE, DIR

PACKAGES = (
    ("استارتر", 5000, 1450000),
    ("حرفه‌ای", 20000, 5800000),
    ("سازمانی", 100000, 29000000),
)
SNAPSHOT_DATE = "2026-11-29"
FAQ = (
    (
        "پرداخت کجا انجام می‌شود؟",
        "در این مرحله حساب و پرداخت شما مستقیماً در دی‌روتر است. آوای در انتخاب مدل، اتصال و پیگیری خرید همراهتان است.",
    ),
    (
        "کلید، اعتبار و گزارش مصرف را کجا می‌بینم؟",
        "پس از ورود به پنل دی‌روتر، کلید API بسازید و اعتبار و گزارش مصرف همان حساب را ببینید. کلید را در ربات یا تیکت ارسال نکنید.",
    ),
    (
        "قیمت مدل‌ها چگونه نمایش داده می‌شود؟",
        "نرخ‌های هوش از صفحه عمومی دی‌روتر ثبت شده‌اند. قیمت نهایی، دوره محاسبه و وضعیت مدل را در پنل ارائه‌دهنده بررسی کنید.",
    ),
    (
        "چطور خرید را برای پیگیری ثبت کنم؟",
        "در ربات به «خرید اعتبار» بروید و شناسه تراکنش ارائه‌دهنده را ثبت کنید. نتیجه بررسی در بخش سوابق خرید دیده می‌شود.",
    ),
)


def fa(value):
    return str(value).translate(str.maketrans("0123456789,.", "۰۱۲۳۴۵۶۷۸۹٬٫"))


def number(value):
    if value is None:
        return "—"
    if isinstance(value, Decimal):
        plain = format(value, "f")
        whole, _, fraction = plain.partition(".")
        fraction = fraction.rstrip("0")
        display = format(int(whole), ",") + (f".{fraction}" if fraction else "")
        if whole == "-0":
            display = "-" + display
        return fa(display)
    if isinstance(value, float):
        return fa(f"{value:,.1f}")
    return fa(f"{value:,}")


def toman(value_irr):
    return number(Decimal(value_irr) / 10) if value_irr is not None else "—"


def examples():
    return {
        "Python": f'''import os
from openai import OpenAI

client = OpenAI(
    base_url="{BASE}",
    api_key=os.environ["DIROUTER_API_KEY"],
)
response = client.chat.completions.create(
    model=os.environ["DIROUTER_MODEL"],
    messages=[{{"role": "user", "content": "سلام!"}}],
)
print(response.choices[0].message.content)''',
        "JavaScript": f'''import OpenAI from "openai";

const client = new OpenAI({{
  baseURL: "{BASE}",
  apiKey: process.env.DIROUTER_API_KEY,
}});
const response = await client.chat.completions.create({{
  model: process.env.DIROUTER_MODEL,
  messages: [{{ role: "user", content: "سلام!" }}],
}});
console.log(response.choices[0].message.content);''',
        "cURL": f'''jq -n --arg model "$DIROUTER_MODEL" \\
  '{{model: $model, messages: [{{role: "user", content: "سلام!"}}]}}' |
curl --fail-with-body "{BASE}/chat/completions" \\
  -H "Authorization: Bearer $DIROUTER_API_KEY" \\
  -H "Content-Type: application/json" --data-binary @-''',
    }


def bot_url(username, payload):
    return f"https://t.me/{username}?start={payload}" if username else None


PROVIDER_LINKS = {
    "signup": f"{DIR}/register",
    "login": f"{DIR}/login",
    "docs": f"{DIR}/docs",
}
