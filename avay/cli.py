import argparse
import getpass
import logging
import time

import sqlalchemy as sa

from . import db, security
from .config import Settings
from .telegram import TelegramClient, send_next

LOGGER = logging.getLogger("avay.worker")


def worker(engine, settings):
    telegram = (
        TelegramClient(settings.telegram_token) if settings.telegram_token else None
    )
    cutoff = 0
    while True:
        try:
            if db.now() > cutoff:
                with engine.begin() as connection:
                    connection.execute(
                        db.sessions.delete().where(db.sessions.c.expires_at <= db.now())
                    )
                    connection.execute(
                        db.rate_windows.delete().where(
                            db.rate_windows.c.bucket < db.now() - 86400
                        )
                    )
                    connection.execute(
                        db.updates.delete().where(
                            db.updates.c.created_at < db.now() - 14 * 86400
                        )
                    )
                    connection.execute(
                        db.outbox.delete().where(
                            db.outbox.c.state.in_(["sent", "failed"]),
                            db.outbox.c.created_at < db.now() - 30 * 86400,
                        )
                    )
                cutoff = db.now() + 3600
            if not telegram or not send_next(engine, telegram):
                time.sleep(1 if telegram else 10)
        except sa.exc.SQLAlchemyError as error:
            LOGGER.error(
                "worker_database_unavailable error_type=%s", type(error).__name__
            )
            time.sleep(5)


def main():
    parser = argparse.ArgumentParser(description="AVAY operator commands")
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("create-admin")
    create.add_argument("username")
    create.add_argument(
        "--role", choices=["owner", "operator", "analyst"], default="owner"
    )
    commands.add_parser("worker")
    commands.add_parser("telegram-webhook")
    commands.add_parser("telegram-status")
    args = parser.parse_args()
    settings = Settings.from_env()
    engine = db.engine_for(settings.database_url)
    if args.command == "create-admin":
        password = getpass.getpass("Password: ")
        if password != getpass.getpass("Confirm password: "):
            raise SystemExit("Passwords differ")
        with engine.begin() as connection:
            security.make_admin(connection, args.username, password, args.role)
        print("Administrator created")
    elif args.command == "worker":
        logging.basicConfig(level=logging.INFO)
        worker(engine, settings)
    else:
        if not settings.telegram_token or not settings.secure:
            raise SystemExit("Configure Telegram and a public HTTPS origin")
        client = TelegramClient(settings.telegram_token)
        try:
            _, identity = client.call("getMe", {})
            if (
                not identity.get("ok")
                or identity.get("result", {}).get("username", "").lower()
                != settings.telegram_username.lower()
            ):
                raise SystemExit(
                    "Telegram bot identity did not match configured username"
                )
            if args.command == "telegram-webhook":
                _, response = client.call(
                    "setWebhook",
                    {
                        "url": f"{settings.public_url}/webhooks/telegram",
                        "secret_token": settings.telegram_secret,
                        "allowed_updates": ["message", "callback_query"],
                    },
                )
                if not response.get("ok"):
                    raise SystemExit("Telegram rejected webhook registration")
            _, info = client.call("getWebhookInfo", {})
            if not info.get("ok"):
                raise SystemExit("Telegram webhook status unavailable")
            value = info["result"]
            configured = value.get("url") == f"{settings.public_url}/webhooks/telegram"
            print(
                f"@{settings.telegram_username}: webhook_match={configured} pending_updates={value.get('pending_update_count', 0)}"
            )
            if not configured:
                raise SystemExit(1)
        except Exception as error:
            raise SystemExit(
                f"Telegram API unavailable ({type(error).__name__})"
            ) from None


if __name__ == "__main__":
    main()
