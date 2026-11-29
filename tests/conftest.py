import os
import uuid

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from avay import db, security
from avay.config import Settings
from avay.main import create_app

ORIGIN = "http://testserver"
TOKEN = "100000:isolated_fake_telegram_token_for_testing"
SECRET = "isolated-telegram-webhook-secret-for-tests"
PASSWORD = "isolated-admin-password-for-tests"


@pytest.fixture(params=["sqlite", "postgresql"])
def database(request, monkeypatch, tmp_path):
    test_id = "avay_test_" + uuid.uuid4().hex
    control = None
    if request.param == "postgresql":
        base = os.getenv("AVAY_TEST_POSTGRES_URL")
        if not base:
            pytest.skip(
                "Set AVAY_TEST_POSTGRES_URL for isolated PostgreSQL integration tests"
            )
        control = db.engine_for(base)
        with control.connect().execution_options(
            isolation_level="AUTOCOMMIT"
        ) as connection:
            connection.execute(sa.text(f'CREATE DATABASE "{test_id}"'))
        url = (
            sa.make_url(base)
            .set(database=test_id)
            .render_as_string(hide_password=False)
        )
    else:
        url = f"sqlite:///{tmp_path / 'test.db'}"
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("APP_ENV", "test")
    command.upgrade(Config("alembic.ini"), "head")
    engine = db.engine_for(url)
    yield engine, url
    engine.dispose()
    if control:
        with control.connect().execution_options(
            isolation_level="AUTOCOMMIT"
        ) as connection:
            connection.execute(sa.text(f'DROP DATABASE "{test_id}" WITH (FORCE)'))
        control.dispose()


@pytest.fixture
def instance(database):
    engine, url = database
    settings = Settings(
        database_url=url,
        mode="test",
        public_url=ORIGIN,
        telegram_username="AvayTestBot",
        telegram_token=TOKEN,
        telegram_secret=SECRET,
        credential_key=Fernet.generate_key().decode(),
    )
    with engine.begin() as connection:
        for role in ("owner", "operator", "analyst"):
            security.make_admin(connection, role, PASSWORD, role)
    with TestClient(create_app(settings, engine), base_url=ORIGIN) as client:
        yield client, engine, settings
