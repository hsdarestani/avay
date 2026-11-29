import hashlib
import re
import secrets

import sqlalchemy as sa
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from . import db

PASSWORDS = PasswordHasher()
DUMMY_HASH = PASSWORDS.hash(secrets.token_urlsafe(32))
SESSION_SECONDS = 8 * 3600
SECRET_PATTERN = re.compile(
    r"(?i)(?:\bsk-[A-Za-z0-9_-]{10,}|\bbearer\s+[A-Za-z0-9_.-]{10,}|\d{5,16}:[A-Za-z0-9_-]{25,})"
)
USERNAME = re.compile(r"[a-z0-9][a-z0-9_.-]{2,79}")


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def safe_text(value, maximum, minimum=1):
    value = value.strip()
    if not minimum <= len(value) <= maximum:
        raise ValueError(f"طول متن باید بین {minimum} و {maximum} نویسه باشد.")
    if SECRET_PATTERN.search(value) or any(
        ord(char) < 32 and char not in "\r\n\t" for char in value
    ):
        raise ValueError("کلید یا رمز عبور را در این بخش وارد نکنید.")
    return value


def rate_allowed(connection, scope, key, *, limit, window=60):
    bucket = db.now() // window * window
    query = (
        db.insert(connection, db.rate_windows)
        .values(
            scope=scope,
            key=digest(key),
            bucket=bucket,
            count=1,
        )
        .on_conflict_do_update(
            index_elements=["scope", "key", "bucket"],
            set_={"count": db.rate_windows.c.count + 1},
            where=db.rate_windows.c.count < limit,
        )
    )
    return connection.scalar(query.returning(db.rate_windows.c.count)) is not None


def make_admin(connection, username, password, role):
    if not USERNAME.fullmatch(username) or not 16 <= len(password) <= 128:
        raise ValueError("Use a valid username and a 16–128 character password")
    if role not in {"owner", "operator", "analyst"}:
        raise ValueError("Unknown role")
    connection.execute(
        db.admins.insert().values(
            username=username,
            password_hash=PASSWORDS.hash(password),
            role=role,
        )
    )


def sign_in(connection, username, password):
    if len(username) > 80 or len(password) > 128:
        return None
    admin = db.row(
        connection, sa.select(db.admins).where(db.admins.c.username == username)
    )
    password_hash = admin["password_hash"] if admin else DUMMY_HASH
    try:
        PASSWORDS.verify(password_hash, password)
    except (InvalidHashError, VerificationError):
        return None
    if not admin or not admin["active"]:
        return None
    token = secrets.token_urlsafe(32)
    connection.execute(
        db.sessions.insert().values(
            digest=digest(token),
            csrf=secrets.token_urlsafe(24),
            expires_at=db.now() + SESSION_SECONDS,
            admin_id=admin["id"],
        )
    )
    if PASSWORDS.check_needs_rehash(password_hash):
        connection.execute(
            db.admins.update()
            .where(db.admins.c.id == admin["id"])
            .values(
                password_hash=PASSWORDS.hash(password),
            )
        )
    db.record_audit(connection, admin["id"], "admin_login", admin["username"])
    return token


def session(connection, token):
    if not token or len(token) != 43:
        return None
    return db.row(
        connection,
        sa.select(
            db.admins.c.id,
            db.admins.c.username,
            db.admins.c.role,
            db.sessions.c.csrf,
        )
        .join(db.sessions, db.sessions.c.admin_id == db.admins.c.id)
        .where(
            db.sessions.c.digest == digest(token),
            db.sessions.c.expires_at > db.now(),
            db.admins.c.active.is_(True),
        ),
    )


def sign_out(connection, token):
    connection.execute(
        db.sessions.delete().where(db.sessions.c.digest == digest(token))
    )
