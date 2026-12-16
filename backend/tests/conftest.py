import os
import tempfile
import uuid

from cryptography.fernet import Fernet

_tmp = tempfile.mkdtemp(prefix="agencypilot-tests-")
# SQLite by default; TEST_DATABASE_URL runs the suite on PostgreSQL (see docker-compose.sandbox.yml).
_db_url = os.environ.get("TEST_DATABASE_URL") or f"sqlite:///{_tmp}/test.db"
if "test" not in _db_url.rsplit("/", 1)[-1]:
    # Every test drops and recreates all tables: refuse anything that isn't clearly a throwaway database.
    raise RuntimeError("TEST_DATABASE_URL must name a throwaway database containing 'test'")
os.environ.update(
    DATABASE_URL=_db_url,
    ENCRYPTION_KEY=Fernet.generate_key().decode(),
    META_APP_SECRET="test-app-secret",
    META_MODE="fake",
    LLM_ENABLED="false",
    JWT_SECRET="test-jwt-secret-that-is-at-least-32-bytes-long",
    META_WEBHOOK_VERIFY_TOKEN="verify-me",
    # Never let a test reach a real AI provider, even if backend/.env holds a key.
    OPENAI_API_KEY="",
    ANTHROPIC_API_KEY="",
    LLM_PROVIDER="openai",
)

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import select  # noqa: E402

from app.agents.optimizer import snapshot_of  # noqa: E402
from app.core.db import Base, SessionLocal, engine, utcnow  # noqa: E402
from app.core.security import create_access_token, hash_password  # noqa: E402
from app.main import app  # noqa: E402
from app.meta.fake import reset_fake_world  # noqa: E402
from app.models import AdAccount, AdSet, Agency, AgencyMember, Recommendation, User  # noqa: E402


@pytest.fixture(autouse=True)
def fresh_db():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    reset_fake_world()
    yield


@pytest.fixture
def api():
    return TestClient(app)


@pytest.fixture
def db():
    with SessionLocal() as s:
        yield s


def make_agency(name: str, email: str) -> tuple[uuid.UUID, dict]:
    """Create an extra agency + owner directly (bootstrap only works once)."""
    with SessionLocal() as s:
        agency = Agency(name=name, slug=name.lower().replace(" ", "-"))
        user = User(email=email, password_hash=hash_password("password-12345"))
        s.add_all([agency, user])
        s.flush()
        s.add(AgencyMember(agency_id=agency.id, user_id=user.id, role="owner"))
        s.commit()
        return agency.id, {"Authorization": f"Bearer {create_access_token(str(user.id), str(agency.id))}"}


def add_member(api, headers: dict, email: str, role: str) -> dict:
    api.post("/api/v1/auth/users", json={"email": email, "password": "password-12345", "role": role},
             headers=headers).raise_for_status()
    token = api.post("/api/v1/auth/login", json={"email": email, "password": "password-12345"}).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def agency(api):
    """Agency #1 with 3 clients, a fake Meta connection, mapped accounts and synced data."""
    r = api.post("/api/v1/auth/bootstrap", json={"agency_name": "Our Org", "email": "owner@test.com",
                                                   "password": "password-12345"})
    r.raise_for_status()
    headers = {"Authorization": f"Bearer {r.json()['access_token']}"}
    clients = {}
    for name, acct in [("Sunrise", "act_1001"), ("BrightPath", "act_1002"), ("CarePlus", "act_1003")]:
        clients[acct] = api.post("/api/v1/clients", json={"name": name}, headers=headers).json()
    conn = api.post("/api/v1/meta/connections", json={"label": "BM", "access_token": "fake-token-abc"},
                    headers=headers).json()
    for a in conn["ad_accounts"]:
        api.post(f"/api/v1/meta/ad-accounts/{a['id']}/link",
                 json={"client_id": clients[a["meta_account_id"]]["id"]}, headers=headers).raise_for_status()
    api.post("/api/v1/meta/sync", json={"wait": True}, headers=headers).raise_for_status()
    return {"headers": headers, "clients": clients, "connection": conn, "agency_id": uuid.UUID(r.json()["agency_id"])}


def get_adset(db, meta_adset_id: str) -> AdSet:
    return db.scalar(select(AdSet).where(AdSet.meta_adset_id == meta_adset_id))


def make_rec(db, meta_adset_id: str, action_type: str, params: dict) -> Recommendation:
    """Create a pending recommendation directly, as if the optimizer had proposed it."""
    adset = get_adset(db, meta_adset_id)
    acct = db.get(AdAccount, adset.ad_account_id)
    rec = Recommendation(
        agency_id=adset.agency_id, client_id=acct.client_id, ad_account_id=acct.id, adset_id=adset.id,
        action_type=action_type, params=params, snapshot=snapshot_of(adset), evidence={}, finding_codes=[],
        title=f"test {action_type} {meta_adset_id}", reason="test", priority=1, status="pending",
        idempotency_key=f"test:{uuid.uuid4()}", expires_at=utcnow().replace(year=utcnow().year + 1),
    )
    db.add(rec)
    db.commit()
    return rec
