"""Database engines and transaction-scoped tenant context.

Security model
--------------
* ``ADMIN_ENGINE`` owns the schema and is used only by migrations and seeding.
* ``ENGINE`` uses the restricted runtime role (no superuser, no BYPASSRLS) and is
  used by every API request.
* Tenant context is set with ``set_config(..., is_local=true)`` so it expires
  with the transaction. Connections returned to the pool therefore never carry
  another request's tenant identity.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings
from app.core.errors import AppError

_settings = get_settings()

ENGINE: Engine = create_engine(
    _settings.database_url,
    pool_pre_ping=True,
    pool_size=_settings.db_pool_size,
    max_overflow=_settings.db_max_overflow,
    pool_recycle=1800,
    future=True,
)

ADMIN_ENGINE: Engine = create_engine(
    _settings.database_admin_url,
    pool_pre_ping=True,
    pool_size=2,
    max_overflow=2,
    future=True,
)

SessionLocal = sessionmaker(bind=ENGINE, expire_on_commit=False, future=True)
AdminSessionLocal = sessionmaker(bind=ADMIN_ENGINE, expire_on_commit=False, future=True)


@event.listens_for(ENGINE, "connect")
def _set_session_defaults(dbapi_connection, _connection_record) -> None:  # pragma: no cover
    with dbapi_connection.cursor() as cursor:
        cursor.execute(f"SET statement_timeout = {int(_settings.db_statement_timeout_ms)}")
        cursor.execute("SET row_security = on")
        cursor.execute("SET application_name = 'securerag-api'")


def _apply_context(session: Session, *, tenant_id: str | None, user_id: str | None) -> None:
    # ``true`` => transaction-local; cleared automatically on COMMIT/ROLLBACK.
    session.execute(
        text("SELECT set_config('app.tenant_id', :value, true)"),
        {"value": tenant_id or ""},
    )
    session.execute(
        text("SELECT set_config('app.user_id', :value, true)"),
        {"value": user_id or ""},
    )


def set_tenant_context(session: Session, tenant_id: uuid.UUID | str | None) -> None:
    session.execute(
        text("SELECT set_config('app.tenant_id', :value, true)"),
        {"value": str(tenant_id) if tenant_id else ""},
    )


def set_user_context(session: Session, user_id: uuid.UUID | str | None) -> None:
    session.execute(
        text("SELECT set_config('app.user_id', :value, true)"),
        {"value": str(user_id) if user_id else ""},
    )


@contextmanager
def request_session() -> Iterator[Session]:
    """A session whose context is always cleared when the transaction ends."""
    session = SessionLocal()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        try:
            # Defensive cleanup even if the transaction was externally closed.
            session.execute(text("SELECT set_config('app.tenant_id', '', false)"))
            session.execute(text("SELECT set_config('app.user_id', '', false)"))
            session.commit()
        except Exception:  # pragma: no cover - never mask the original error
            session.rollback()
        session.close()


@contextmanager
def scoped_session(
    *, tenant_id: uuid.UUID | str, user_id: uuid.UUID | str | None = None
) -> Iterator[Session]:
    """Session with an explicit tenant scope (used by background workers/tests)."""
    with request_session() as session:
        _apply_context(session, tenant_id=str(tenant_id), user_id=str(user_id) if user_id else None)
        yield session


@contextmanager
def admin_transaction() -> Iterator[Session]:
    """Schema-owner session. Only for migrations/seeding/tenant provisioning."""
    session = AdminSessionLocal()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def database_health() -> dict[str, object]:
    try:
        with ENGINE.connect() as connection:
            version = connection.execute(text("SHOW server_version")).scalar_one()
            vector = connection.execute(
                text("SELECT extversion FROM pg_extension WHERE extname = 'vector'")
            ).scalar_one_or_none()
            role = connection.execute(text("SELECT current_user")).scalar_one()
        return {
            "status": "up",
            "server_version": version,
            "pgvector": vector,
            "runtime_role": role,
        }
    except Exception as exc:  # pragma: no cover - depends on live infra
        return {"status": "down", "error": type(exc).__name__}


def assert_runtime_role_is_restricted() -> None:
    """Refuse to start the API with a superuser connection."""
    with ENGINE.connect() as connection:
        row = connection.execute(
            text("SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user")
        ).first()
        if row and (row[0] or row[1]):
            raise AppError(
                "Refusing to start: runtime database role is a superuser or has BYPASSRLS. "
                "Use the restricted application role for DATABASE_URL.",
                code="unsafe_database_role",
            )
