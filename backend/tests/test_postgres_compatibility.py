"""PostgreSQL compatibility, dialect migration, health API, and startup OWNER bootstrap tests.

Uses isolated SQLite temporary databases + PostgreSQL dialect compilation/mocking.
Live PostgreSQL server execution requires an external DATABASE_URL.
"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import sessionmaker
from sqlalchemy.schema import CreateIndex, CreateTable

from app import main as main_module
from app import models  # noqa: F401
from app.config import get_settings
from app.database import (
    Base,
    _ensure_dish_manager_columns,
    _ensure_user_role_column,
    create_db_engine,
    get_db,
    init_db,
    normalize_database_url,
    startup_advisory_lock,
)
from app.init_owner import OwnerBootstrapError, bootstrap_owner_on_startup
from app.models.user import User
from app.security import hash_password, verify_password
from app.seed.seed_db import seed_database


def test_normalize_database_url():
    assert normalize_database_url("postgres://u:p@h:5432/db") == "postgresql+psycopg://u:p@h:5432/db"
    assert normalize_database_url("  postgresql://u:p@h:5432/db  ") == "postgresql+psycopg://u:p@h:5432/db"
    assert normalize_database_url("postgresql+psycopg://u:p@h:5432/db") == "postgresql+psycopg://u:p@h:5432/db"
    assert normalize_database_url("sqlite:///./twiggy_genie.db") == "sqlite:///./twiggy_genie.db"
    assert normalize_database_url("sqlite:///:memory:") == "sqlite:///:memory:"


def test_all_tables_and_indexes_compile_for_postgresql():
    pg_dialect = postgresql.dialect()
    tables = list(Base.metadata.sorted_tables)
    assert len(tables) == 15
    for table in tables:
        ddl = str(CreateTable(table).compile(dialect=pg_dialect))
        upper = ddl.upper()
        assert "AUTOINCREMENT" not in upper, f"{table.name} contains SQLite AUTOINCREMENT"
        assert "DATETIME" not in upper, f"{table.name} contains non-PG DATETIME"
        assert "PRAGMA" not in upper, f"{table.name} contains SQLite PRAGMA"
        for idx in table.indexes:
            idx_sql = str(CreateIndex(idx).compile(dialect=pg_dialect))
            assert "CREATE" in idx_sql.upper()


def test_dialect_aware_boolean_defaults_for_postgresql():
    executed_sql: list[str] = []

    mock_conn = MagicMock()
    mock_conn.execute.side_effect = lambda stmt, *_a, **_kw: executed_sql.append(str(stmt))
    mock_cm = MagicMock()
    mock_cm.__enter__.return_value = mock_conn
    mock_cm.__exit__.return_value = False

    mock_engine = MagicMock()
    mock_engine.dialect.name = "postgresql"
    mock_engine.begin.return_value = mock_cm

    mock_inspector = MagicMock()
    mock_inspector.get_table_names.return_value = ["users", "dishes"]
    mock_inspector.get_columns.return_value = [{"name": "id"}]

    with patch("app.database.inspect", return_value=mock_inspector):
        _ensure_user_role_column(mock_engine)
        _ensure_dish_manager_columns(mock_engine)

    user_active_sql = next(s for s in executed_sql if "is_active" in s)
    dish_avail_sql = next(s for s in executed_sql if "is_available" in s)
    assert "DEFAULT TRUE" in user_active_sql
    assert "DEFAULT 1" not in user_active_sql
    assert "DEFAULT TRUE" in dish_avail_sql
    assert "DEFAULT 1" not in dish_avail_sql


def test_startup_advisory_lock_uses_pg_lock_only_on_postgresql(tmp_path: Path):
    # SQLite: pure no-op
    sq_eng = create_db_engine(f"sqlite:///{(tmp_path / 'lock.db').as_posix()}")
    with startup_advisory_lock(sq_eng):
        pass
    sq_eng.dispose()

    # PostgreSQL (mocked): acquires & releases advisory lock with AUTOCOMMIT
    executed: list[str] = []
    mock_conn = MagicMock()
    mock_conn.execute.side_effect = lambda stmt, *_a, **_kw: executed.append(str(stmt))
    mock_cm = MagicMock()
    mock_cm.__enter__.return_value = mock_conn
    mock_cm.__exit__.return_value = False

    mock_pg_eng = MagicMock()
    mock_pg_eng.dialect.name = "postgresql"
    mock_pg_eng.connect.return_value.execution_options.return_value = mock_cm

    with startup_advisory_lock(mock_pg_eng):
        assert any("pg_advisory_lock" in s for s in executed)
    assert any("pg_advisory_unlock" in s for s in executed)


def test_system_health_returns_database_type_not_sqlite_version(tmp_path: Path):
    db_file = tmp_path / "health_pg_compat.db"
    engine = create_db_engine(f"sqlite:///{db_file.as_posix()}")
    init_db(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)

    with TestingSession() as db:
        seed_database(db, dataset_dir=get_settings().resolved_dataset_dir, fmt="json")
        db.add(
            User(
                email="owner-health@twiggy.example.com",
                password_hash=hash_password("StrongOwnerPass1!"),
                full_name="Owner",
                city="Bengaluru",
                diet="veg",
                allergens=[],
                role="owner",
                is_active=True,
                is_eval_user=False,
            )
        )
        db.commit()

    def override_get_db():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    main_module.app.dependency_overrides[get_db] = override_get_db
    client = TestClient(main_module.app)
    try:
        login = client.post(
            "/api/auth/login",
            json={"email": "owner-health@twiggy.example.com", "password": "StrongOwnerPass1!"},
        )
        assert login.status_code == 200
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
        resp = client.get("/api/admin/system-health", headers=headers)
        assert resp.status_code == 200
        body = resp.json()
        assert body["database_type"] == "sqlite"
        assert "sqlite_version" not in body
        assert body["database_connected"] is True
        assert body["restaurants_count"] == 120
        assert body["dishes_count"] == 3000
    finally:
        main_module.app.dependency_overrides.clear()
        engine.dispose()


def test_bootstrap_owner_on_startup_opt_in_idempotent_and_safe(tmp_path: Path, monkeypatch, caplog):
    db_file = tmp_path / "bootstrap.db"
    engine = create_db_engine(f"sqlite:///{db_file.as_posix()}")
    init_db(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)

    # Seed an existing customer to prove overwrite protection
    with TestingSession() as db:
        db.add(
            User(
                email="existing-cust@example.com",
                password_hash=hash_password("CustomerPass1!"),
                full_name="Customer",
                city="Hyderabad",
                diet="veg",
                allergens=[],
                role="customer",
                is_active=True,
            )
        )
        db.commit()

    # 1. Disabled by default
    monkeypatch.delenv("INIT_OWNER_ON_STARTUP", raising=False)
    monkeypatch.delenv("OWNER_EMAIL", raising=False)
    monkeypatch.delenv("OWNER_PASSWORD", raising=False)
    assert bootstrap_owner_on_startup(TestingSession) == "disabled"

    # 2. Enabled with colliding customer email -> refuses safely
    monkeypatch.setenv("INIT_OWNER_ON_STARTUP", "true")
    monkeypatch.setenv("OWNER_EMAIL", "existing-cust@example.com")
    monkeypatch.setenv("OWNER_PASSWORD", "SuperSecretOwner123!")
    with pytest.raises(OwnerBootstrapError, match="Refusing to overwrite"):
        bootstrap_owner_on_startup(TestingSession)

    # 3. Enabled with invalid/short password -> refuses safely
    monkeypatch.setenv("OWNER_EMAIL", "new-owner@example.com")
    monkeypatch.setenv("OWNER_PASSWORD", "short")
    with pytest.raises(OwnerBootstrapError, match="min 10 characters"):
        bootstrap_owner_on_startup(TestingSession)

    # 4. Valid first-time creation -> creates OWNER and never logs password
    secret_pw = "SuperSecretOwner123!"
    monkeypatch.setenv("OWNER_PASSWORD", secret_pw)
    monkeypatch.setenv("OWNER_NAME", "Platform Owner")
    monkeypatch.setenv("OWNER_CITY", "Bengaluru")
    with caplog.at_level("INFO"):
        assert bootstrap_owner_on_startup(TestingSession) == "created"
    assert secret_pw not in caplog.text

    with TestingSession() as db:
        owners = db.scalars(select(User).where(User.role == "owner")).all()
        assert len(owners) == 1
        assert owners[0].email == "new-owner@example.com"
        assert verify_password(secret_pw, owners[0].password_hash)

    # 5. Subsequent restart after OWNER_PASSWORD is deleted -> safe no-op (does not crash!)
    monkeypatch.delenv("OWNER_PASSWORD", raising=False)
    monkeypatch.delenv("OWNER_EMAIL", raising=False)
    assert bootstrap_owner_on_startup(TestingSession) == "already_exists"

    engine.dispose()


def test_production_refuses_sqlite_fallback(monkeypatch):
    get_settings.cache_clear()
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("DATABASE_URL", "sqlite:///./should_not_be_used.db")
    try:
        with pytest.raises(RuntimeError, match="SQLite fallback is disabled"):
            create_db_engine()
    finally:
        get_settings.cache_clear()
