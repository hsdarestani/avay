from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol

import httpx
import sqlalchemy as sa
from cryptography.fernet import Fernet, InvalidToken
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from . import db

DIR = "https://ai.apiconsole.ir"
BASE = f"{DIR}/api/v1"
PROVIDER = "dirouter"
MAX_MODELS = 2500


class ProviderError(Exception):
    pass


class CapabilityUnavailable(ProviderError):
    pass


@dataclass(frozen=True)
class Capabilities:
    catalog: str
    pricing: str
    availability: str
    accounts: str
    keys: str
    credit: str
    usage: str
    routing: str
    health: str


class ProviderAdapter(Protocol):
    capabilities: Capabilities

    def discover(self, token: str) -> list[str]: ...
    def pricing(self, model: str): ...
    def availability(self, model: str): ...
    def provision_customer(self, customer_id: int): ...
    def provision_key(self, account: str): ...
    def credit(self, account: str, amount: int): ...
    def usage(self, account: str): ...
    def route(self, endpoint: str, payload: dict): ...
    def health(self, token: str) -> bool: ...


class ModelItem(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(
        min_length=1, max_length=200, pattern=r"^[A-Za-z0-9][A-Za-z0-9_./:@+\-]*$"
    )


class ModelList(BaseModel):
    data: list[ModelItem] = Field(max_length=MAX_MODELS)


class DiRouter:
    capabilities = Capabilities(
        catalog="authenticated_model_list",
        pricing="public_snapshot",
        availability="catalog_listing_only",
        accounts="customer_portal_and_manual_link",
        keys="customer_portal",
        credit="customer_portal_checkout",
        usage="customer_portal",
        routing="customer_direct_openai_compatible",
        health="authenticated_catalog_probe",
    )

    def __init__(self, client: httpx.Client | None = None):
        self.client = client

    def discover(self, token):
        if not token:
            raise ProviderError("credential_required")
        try:
            client = self.client or httpx.Client(timeout=12)
            try:
                with client.stream(
                    "GET",
                    f"{BASE}/models",
                    headers={
                        "Authorization": f"Bearer {token}",
                        "Accept": "application/json",
                    },
                    follow_redirects=False,
                ) as response:
                    if response.status_code in (401, 403):
                        raise ProviderError("credential_rejected")
                    if response.status_code != 200:
                        raise ProviderError(f"provider_http_{response.status_code}")
                    payload = bytearray()
                    for chunk in response.iter_bytes():
                        payload.extend(chunk)
                        if len(payload) > 2_000_000:
                            raise ProviderError("invalid_model_response")
            finally:
                if self.client is None:
                    client.close()
            return sorted(
                {item.id for item in ModelList.model_validate_json(payload).data}
            )
        except httpx.HTTPError:
            raise ProviderError("provider_unreachable") from None
        except ValidationError:
            raise ProviderError("invalid_model_response") from None

    def health(self, token):
        self.discover(token)
        return True

    def pricing(self, model):
        raise CapabilityUnavailable("Use source-attributed stored observations")

    def availability(self, model):
        raise CapabilityUnavailable("Catalog listing is not an inference health check")

    def provision_customer(self, customer_id):
        raise CapabilityUnavailable("Customer self-registers in DiRouter")

    def provision_key(self, account):
        raise CapabilityUnavailable("Customer creates keys in DiRouter")

    def credit(self, account, amount):
        raise CapabilityUnavailable("Customer pays at DiRouter")

    def usage(self, account):
        raise CapabilityUnavailable("Customer views usage in DiRouter")

    def route(self, endpoint, payload):
        raise CapabilityUnavailable("Customer calls DiRouter directly")


def credential(connection, encryption_key):
    encrypted = connection.scalar(
        sa.select(db.provider_secrets.c.ciphertext).where(
            db.provider_secrets.c.provider == PROVIDER,
        )
    )
    if not encrypted:
        raise ProviderError("credential_required")
    try:
        return Fernet(encryption_key.encode()).decrypt(encrypted.encode()).decode()
    except (ValueError, InvalidToken):
        raise ProviderError("credential_decryption_failed") from None


def save_credential(connection, encryption_key, value, admin_id):
    if (
        not 12 <= len(value) <= 350
        or not value.isascii()
        or any(c.isspace() for c in value)
    ):
        raise ValueError("قالب کلید معتبر نیست.")
    try:
        encrypted = Fernet(encryption_key.encode()).encrypt(value.encode()).decode()
    except ValueError:
        raise ValueError("کلید رمزگذاری محیط تنظیم نشده است.") from None
    query = db.insert(connection, db.provider_secrets).values(
        provider=PROVIDER,
        ciphertext=encrypted,
        updated_at=db.now(),
    )
    connection.execute(
        query.on_conflict_do_update(
            index_elements=["provider"],
            set_={"ciphertext": encrypted, "updated_at": db.now()},
        )
    )
    db.record_audit(connection, admin_id, "provider_credential_saved", PROVIDER)


def sync_catalog(engine, encryption_key, admin_id, adapter=None):
    adapter = adapter or DiRouter()
    try:
        with engine.connect() as connection:
            token = credential(connection, encryption_key)
        model_ids = adapter.discover(token)
    except ProviderError as error:
        with engine.begin() as connection:
            connection.execute(
                db.provider_jobs.insert().values(
                    provider=PROVIDER,
                    kind="catalog",
                    result=str(error),
                )
            )
            db.record_audit(connection, admin_id, "catalog_sync_failed", PROVIDER)
        return False
    observed = datetime.now(UTC).date().isoformat()
    with engine.begin() as connection:
        if connection.dialect.name == "postgresql":
            connection.execute(sa.text("SELECT pg_advisory_xact_lock(22911002)"))
        for model_id in model_ids:
            query = db.insert(connection, db.models).values(
                provider=PROVIDER,
                upstream_id=model_id,
                name=model_id.split("/")[-1],
                family=model_id.split("/")[0] if "/" in model_id else PROVIDER,
                category="بررسی نشده",
                description="",
                availability="listed",
                observed_on=observed,
                visible=False,
                updated_at=db.now(),
            )
            connection.execute(
                query.on_conflict_do_update(
                    index_elements=["provider", "upstream_id"],
                    set_={
                        "availability": "listed",
                        "observed_on": observed,
                        "updated_at": db.now(),
                    },
                )
            )
        connection.execute(
            sa.update(db.models)
            .where(
                db.models.c.provider == PROVIDER,
                db.models.c.availability.in_(["listed", "unlisted"]),
                db.models.c.upstream_id.not_in(model_ids),
            )
            .values(availability="unlisted", observed_on=observed, updated_at=db.now())
        )
        connection.execute(
            db.provider_jobs.insert().values(
                provider=PROVIDER,
                kind="catalog",
                result="success",
                affected=len(model_ids),
            )
        )
        db.record_audit(
            connection, admin_id, "catalog_synced", PROVIDER, {"models": len(model_ids)}
        )
    return True


def catalog(connection, search="", category="", limit=64, offset=0):
    query = sa.select(db.models).where(
        db.models.c.visible.is_(True),
        db.models.c.availability != "unlisted",
    )
    if search:
        query = query.where(
            sa.or_(
                *(
                    field.icontains(search, autoescape=True)
                    for field in (
                        db.models.c.name,
                        db.models.c.upstream_id,
                        db.models.c.family,
                        db.models.c.description,
                        db.models.c.category,
                    )
                )
            )
        )
    if category:
        query = query.where(db.models.c.category == category)
    return db.rows(
        connection, query.order_by(db.models.c.id).offset(offset).limit(limit)
    )
