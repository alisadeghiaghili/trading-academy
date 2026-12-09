"""Test configuration: run the FastAPI app against SQLite (no PostgreSQL).

Environment variables MUST be set before ``app.core.config`` is imported,
because settings are cached at module import time.
"""

import os
import tempfile
from pathlib import Path

# --- Environment setup (before any app import) ---------------------------
_TMP_DB = Path(tempfile.gettempdir()) / "trading_academy_test.db"
if _TMP_DB.exists():
    _TMP_DB.unlink()

os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{_TMP_DB}"
os.environ["ENVIRONMENT"] = "development"
os.environ["DEBUG"] = "true"
os.environ["SECRET_KEY"] = "test-secret-key-0123456789abcdef0123456789"
os.environ["REDIS_URL"] = "redis://localhost:6399/0"  # unused by these tests

import pytest  # noqa: E402
import pytest_asyncio  # noqa: E402
from httpx import ASGITransport, AsyncClient  # noqa: E402

from app.core import config as config_module  # noqa: E402
from app.core.rate_limit import login_rate_limit, register_rate_limit  # noqa: E402
from app.db import models as _models  # noqa: E402,F401  (registers all tables)
from app.db import gamification_models as _gmodels  # noqa: E402,F401
from app.db.base import Base  # noqa: E402
from app.db.session import engine  # noqa: E402
from app.main import app  # noqa: E402


@pytest_asyncio.fixture(autouse=True)
async def _create_tables():
    """Create a clean schema for every test."""
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    # Reset in-memory rate limiter state between tests.
    register_rate_limit._hits.clear()
    login_rate_limit._hits.clear()
    yield


@pytest_asyncio.fixture
async def client():
    """HTTP client wired directly to the ASGI app (no network)."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac


@pytest_asyncio.fixture
async def auth_client(client: AsyncClient):
    """Client with a registered+logged-in free user (sets Bearer header)."""
    resp = await client.post(
        "/api/v1/auth/register",
        json={
            "email": "student@example.com",
            "password": "StrongPass123!",
            "fullName": "Test Student",
            "locale": "en",
        },
    )
    assert resp.status_code == 201, resp.text

    resp = await client.post(
        "/api/v1/auth/login",
        data={"username": "student@example.com", "password": "StrongPass123!"},
    )
    assert resp.status_code == 200, resp.text
    tokens = resp.json()
    # Contract check: the API returns camelCase token fields.
    assert "accessToken" in tokens and "refreshToken" in tokens

    client.headers.update({"Authorization": f"Bearer {tokens['accessToken']}"})
    return client


@pytest.fixture
def anyio_backend():
    return "asyncio"