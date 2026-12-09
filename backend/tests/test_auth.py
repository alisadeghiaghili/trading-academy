"""Auth flow tests: register → login → me → refresh, plus account-state rules."""

import pytest


async def test_register_login_me_refresh(client):
    # Register
    resp = await client.post(
        "/api/v1/auth/register",
        json={
            "email": "flow@example.com",
            "password": "StrongPass123!",
            "fullName": "Flow User",
            "locale": "fa",
        },
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["email"] == "flow@example.com"
    assert "hashedPassword" not in body  # never leak the hash

    # Login (OAuth2 form)
    resp = await client.post(
        "/api/v1/auth/login",
        data={"username": "flow@example.com", "password": "StrongPass123!"},
    )
    assert resp.status_code == 200, resp.text
    tokens = resp.json()
    # Contract: camelCase response fields.
    assert set(tokens) >= {"accessToken", "refreshToken", "tokenType", "expiresIn"}

    # /auth/me with Bearer token
    client.headers["Authorization"] = f"Bearer {tokens['accessToken']}"
    resp = await client.get("/api/v1/auth/me")
    assert resp.status_code == 200, resp.text
    me = resp.json()
    assert me["email"] == "flow@example.com"
    assert "licenseTier" in me  # camelCase contract

    # Refresh grants a new token pair
    resp = await client.post(
        "/api/v1/auth/refresh", json={"refreshToken": tokens["refreshToken"]}
    )
    assert resp.status_code == 200, resp.text
    assert "accessToken" in resp.json()


async def test_duplicate_register_rejected(client):
    payload = {
        "email": "dupe@example.com",
        "password": "StrongPass123!",
        "fullName": "Dupe",
    }
    assert (await client.post("/api/v1/auth/register", json=payload)).status_code == 201
    resp = await client.post("/api/v1/auth/register", json=payload)
    assert resp.status_code == 400


async def test_weak_password_rejected(client):
    resp = await client.post(
        "/api/v1/auth/register",
        json={"email": "weak@example.com", "password": "short", "fullName": "W"},
    )
    assert resp.status_code == 422  # pydantic min_length=8


async def test_wrong_password_rejected(client):
    await client.post(
        "/api/v1/auth/register",
        json={"email": "pw@example.com", "password": "StrongPass123!", "fullName": "P"},
    )
    resp = await client.post(
        "/api/v1/auth/login", data={"username": "pw@example.com", "password": "wrong"}
    )
    assert resp.status_code == 401


async def test_disabled_user_cannot_use_token(client, auth_client):
    # auth_client is logged in as student@example.com
    resp = await auth_client.get("/api/v1/auth/me")
    assert resp.status_code == 200

    # Deactivate the account directly in the DB (simulating DELETE /users/me)
    from sqlalchemy import select, update

    from app.db.models import User
    from app.db.session import async_session_maker

    async with async_session_maker() as session:
        await session.execute(
            update(User).where(User.email == "student@example.com").values(is_active=False)
        )
        await session.commit()

    # Existing access token must now be rejected.
    resp = await auth_client.get("/api/v1/auth/me")
    assert resp.status_code == 401


async def test_rate_limit_on_register(client):
    # register_rate_limit allows 5/min per IP+path
    for i in range(5):
        resp = await client.post(
            "/api/v1/auth/register",
            json={
                "email": f"rl{i}@example.com",
                "password": "StrongPass123!",
                "fullName": "RL",
            },
        )
        assert resp.status_code == 201, resp.text
    resp = await client.post(
        "/api/v1/auth/register",
        json={"email": "rl6@example.com", "password": "StrongPass123!", "fullName": "RL"},
    )
    assert resp.status_code == 429
    assert "Retry-After" in resp.headers