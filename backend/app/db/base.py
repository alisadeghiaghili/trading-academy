"""SQLAlchemy declarative base isolated to avoid circular imports."""

from sqlalchemy import JSON
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase

# Cross-dialect JSON column: JSONB on PostgreSQL (production), generic JSON
# elsewhere (e.g. SQLite in the test suite).
JSONType = JSON().with_variant(JSONB, "postgresql")


class Base(DeclarativeBase):
    """Base class for all database models."""
