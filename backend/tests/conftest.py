"""Test harness: a REAL PostgreSQL database, migrated with the real Alembic revision.

Uses TEST_DATABASE_URL if provided (e.g. the docker-compose Postgres); otherwise starts an
embedded PostgreSQL via the `pgserver` dev dependency. The test database is wiped between tests.
"""
import os
import sys
import tempfile
import uuid
from datetime import datetime, timezone

import pytest

_SECRET = "test-secret-key-test-secret-key-0123456789"
os.environ["SECRET_KEY"] = _SECRET
os.environ["ENVIRONMENT"] = "test"
os.environ["DEMO_MODE"] = "false"
# Keep developer .env settings from changing the default test contract. Individual tests
# (for example the stub-Ollama integration test) explicitly override these values.
os.environ["LLM_PROVIDER"] = "disabled"
os.environ["OLLAMA_ENABLED"] = "false"
os.environ["LLM_TEMPERATURE"] = "0.2"
os.environ["LLM_CONTEXT_TOKENS"] = "2048"
os.environ["LLM_ENABLE_HISTORY"] = "true"


def _start_database() -> str:
    url = os.environ.get("TEST_DATABASE_URL")
    if url:
        return url
    if sys.platform == "win32":
        raise pytest.UsageError(
            "Windows test runs require TEST_DATABASE_URL pointing to a dedicated disposable PostgreSQL database. "
            "The test suite truncates every table in that database."
        )
    import pgserver

    path = tempfile.mkdtemp(prefix="welfare_pg_")
    server = pgserver.get_server(path, cleanup_mode="stop")
    server.psql("CREATE DATABASE welfare_test;")
    pytest.pg_server = server  # keep a reference so it is not garbage-collected
    return f"postgresql+psycopg://postgres:@/welfare_test?host={path}"


def pytest_configure(config):
    os.environ["DATABASE_URL"] = _start_database()


@pytest.fixture(scope="session", autouse=True)
def migrated_database():
    from alembic import command
    from alembic.config import Config

    cfg = Config(os.path.join(os.path.dirname(__file__), "..", "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(os.path.dirname(__file__), "..", "migrations"))
    command.upgrade(cfg, "head")
    yield cfg


@pytest.fixture(autouse=True)
def clean_tables(migrated_database):
    from sqlalchemy import text

    from app.database.base import Base
    from app.database.session import get_engine
    import app.models  # noqa: F401

    tables = ", ".join(t.name for t in Base.metadata.sorted_tables)
    with get_engine().begin() as conn:
        conn.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))  # TRUNCATE bypasses row triggers
    yield


@pytest.fixture
def db():
    from app.database.session import get_sessionmaker

    with get_sessionmaker()() as session:
        yield session


@pytest.fixture
def client():
    from fastapi.testclient import TestClient

    from app.main import create_app

    return TestClient(create_app())


@pytest.fixture
def make_user(db):
    from app.core.enums import Role
    from app.core.security import hash_password
    from app.models import User

    def _make(role: Role = Role.CITIZEN, email: str | None = None, password: str = "correct-horse-battery",
              active: bool = True) -> User:
        u = User(email=email or f"{uuid.uuid4().hex[:10]}@example.com", hashed_password=hash_password(password),
                 role=role, is_active=active)
        db.add(u)
        db.commit()
        return u

    return _make


@pytest.fixture
def auth(client):
    def _auth(user, password: str = "correct-horse-battery") -> dict:
        r = client.post("/api/auth/login", json={"email": user.email, "password": password})
        assert r.status_code == 200, r.text
        return {"Authorization": f"Bearer {r.json()['access_token']}"}

    return _auth


@pytest.fixture
def make_citizen(db):
    from app.models import Citizen
    from app.services.citizen_service import append_state

    def _make(user=None, synthetic: bool = True, attributes: dict | None = None) -> Citizen:
        c = Citizen(synthetic_ref=f"T-{uuid.uuid4().hex[:8]}", display_name="Test (synthetic)",
                    is_synthetic=synthetic, user_id=user.id if user else None)
        db.add(c)
        db.flush()
        append_state(db, c.id, attributes or {"age": 30}, datetime.now(timezone.utc))
        db.commit()
        return c

    return _make


@pytest.fixture
def make_scheme(db):
    from app.core.enums import DataOrigin, GovernmentLevel, ReviewStatus
    from app.models import Scheme

    def _make(code: str | None = None, name: str = "Test Scheme", origin=DataOrigin.MYSCHEME_IMPORT,
              status=ReviewStatus.CANDIDATE, level=GovernmentLevel.STATE, categories=("Education & Learning",),
              tags=()) -> Scheme:
        code = code or f"T-{uuid.uuid4().hex[:8]}"
        s = Scheme(scheme_code=code, slug=code.lower(), name=name, government_level=level,
                   category=categories[0], categories=list(categories), applicability="test",
                   tags=list(tags), data_origin=origin, review_status=status)
        db.add(s)
        db.commit()
        return s

    return _make


@pytest.fixture
def demo(db, tmp_path):
    """Import the synthetic demo fixtures (7 fictional schemes) into the test database."""
    from sqlalchemy import select

    from app.models import Scheme
    from app.services.csv_pipeline import import_dataset
    from app.services.demo_fixtures import write_demo_fixtures

    write_demo_fixtures(tmp_path)
    import_dataset(db, tmp_path)
    return {s.scheme_code: s for s in db.scalars(select(Scheme))}


@pytest.fixture
def make_stateful_citizen(db):
    """Citizen with an initial state created through the real state service (validated, event-backed)."""
    from datetime import timedelta

    from app.models import Citizen
    from app.services.state_service import create_initial_state

    def _make(attributes: dict, user=None, synthetic: bool = True, days_ago: int = 400):
        c = Citizen(synthetic_ref=f"T-{uuid.uuid4().hex[:8]}", display_name="Test (synthetic)", is_synthetic=synthetic,
                    user_id=user.id if user else None)
        db.add(c)
        db.flush()
        create_initial_state(db, c.id, attributes, valid_from=datetime.now(timezone.utc) - timedelta(days=days_ago))
        db.commit()
        return c

    return _make


@pytest.fixture
def embedder():
    from app.retrieval.embeddings import HashingEmbedder
    return HashingEmbedder(384)


@pytest.fixture
def make_source(db):
    from app.core.enums import ReviewStatus, SourceType
    from app.models import SchemeSource

    def _make(scheme, status=ReviewStatus.CANDIDATE, url=None, stype=SourceType.MYSCHEME_PORTAL, retrieved_at=None):
        s = SchemeSource(scheme_id=scheme.id, url=url or f"https://example.org/{scheme.scheme_code}", source_type=stype,
                         verification_status=status, supporting_passage="p", retrieved_at=retrieved_at)
        db.add(s)
        db.commit()
        return s

    return _make
