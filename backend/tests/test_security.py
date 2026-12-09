"""Security tests: JWT signing gates, license key integrity."""

import pytest
from uuid import uuid4

from app.core import security
from app.core.config import settings
from app.core.licensing import LicenseManager
from app.db.models import License, LicenseStatus, UserRole


# --- JWT environment gates -------------------------------------------------

def test_dev_hs256_roundtrip():
    """In development, tokens are signed/verified with the HS256 fallback."""
    assert settings.ENVIRONMENT == "development"
    token = security.create_access_token(uuid4(), role="free")
    payload = security.decode_token(token)
    assert payload.type == "access"


def test_production_refuses_hs256_fallback(monkeypatch):
    """Outside development, signing without the RSA key pair is a hard error."""
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    with pytest.raises(RuntimeError, match="JWT signing key unavailable"):
        security.create_access_token(uuid4(), role="free")
    with pytest.raises(RuntimeError, match="JWT verification key unavailable"):
        security.decode_token("anything")


def test_validate_security_config_production(monkeypatch):
    """Production startup fails on the default/weak SECRET_KEY."""
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    original = settings.SECRET_KEY
    try:
        object.__setattr__(settings, "SECRET_KEY", "your-super-secret-key-change-in-production")
        with pytest.raises(RuntimeError, match="Production security misconfiguration"):
            security.validate_security_config()
    finally:
        object.__setattr__(settings, "SECRET_KEY", original)


def test_validate_security_config_dev_is_noop(monkeypatch):
    monkeypatch.setattr(settings, "ENVIRONMENT", "development")
    security.validate_security_config()  # must not raise


# --- License key integrity --------------------------------------------------

def test_license_key_checksum_roundtrip():
    mgr = LicenseManager()
    key = mgr.generate_license_key(uuid4(), UserRole.PRO)
    assert key.startswith("TA-PRO-")
    assert mgr.verify_license_key_format(key)
    assert mgr.extract_tier_from_key(key) == UserRole.PRO


def test_license_keys_never_contain_stray_hyphens():
    """Regression: token_urlsafe() can emit '-' which breaks the 4-part
    split in verify_license_key_format, silently invalidating valid keys."""
    mgr = LicenseManager()
    for tier in (UserRole.FREE, UserRole.PRO, UserRole.INSTITUTIONAL):
        for _ in range(200):
            key = mgr.generate_license_key(uuid4(), tier)
            assert len(key.split("-")) == 4, key
            assert mgr.verify_license_key_format(key), key


def test_tampered_license_key_rejected():
    mgr = LicenseManager()
    key = mgr.generate_license_key(uuid4(), UserRole.FREE)
    parts = key.split("-")
    # Flip a character in the random part → checksum must fail
    parts[2] = parts[2][:-1] + ("A" if parts[2][-1] != "A" else "B")
    tampered = "-".join(parts)
    assert not mgr.verify_license_key_format(tampered)


def test_wrong_format_rejected():
    mgr = LicenseManager()
    assert not mgr.verify_license_key_format("garbage")
    assert not mgr.verify_license_key_format("TA-PRO-x")  # missing checksum


def test_validate_license_tier_mismatch():
    mgr = LicenseManager()
    free_key = mgr.generate_license_key(uuid4(), UserRole.FREE)
    license_obj = License(
        id=uuid4(),
        user_id=uuid4(),
        license_key=free_key,
        tier=UserRole.PRO,  # claims PRO but the key says FREE
        status=LicenseStatus.ACTIVE,
        extra={"features": []},
    )
    valid, reason = mgr.validate_license(license_obj)
    assert not valid
    assert "mismatch" in reason.lower()


def test_validate_license_revoked():
    mgr = LicenseManager()
    key = mgr.generate_license_key(uuid4(), UserRole.PRO)
    license_obj = License(
        id=uuid4(),
        user_id=uuid4(),
        license_key=key,
        tier=UserRole.PRO,
        status=LicenseStatus.REVOKED,
        extra={"features": []},
    )
    valid, reason = mgr.validate_license(license_obj)
    assert not valid
    assert "revoked" in reason.lower()


def test_feature_flags():
    assert security.has_feature("free", "basic_lessons")
    assert not security.has_feature("free", "backtesting")
    assert security.has_feature("pro", "backtesting")
    assert security.has_feature("institutional", "sso")
    assert security.has_feature("admin", "anything")