import secrets
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text

from app.config import get_settings

BACKEND = Path(__file__).parent.parent
FIRST_WEEK, WEEKS = date(2010, 12, 6), 52


@pytest.fixture(scope="session")
def test_db_urls():
    """개발용 데이터를 건드리지 않도록 임시 DB를 만들어 쓰고 끝나면 지운다."""
    settings = get_settings()
    name = f"demandlens_test_{secrets.token_hex(4)}"
    admin_url = settings.db_url("demandlens", settings.db_password)
    admin = create_engine(admin_url, isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text(f"CREATE DATABASE {name}"))
    urls = {
        "app": admin_url.set(database=name),
        "ro": settings.db_url("demandlens_ro", settings.db_ro_password).set(database=name),
    }
    config = Config(BACKEND / "alembic.ini")
    config.attributes["url"] = urls["app"]
    try:
        command.upgrade(config, "head")
        yield urls
    finally:
        with admin.connect() as conn:
            conn.execute(text(f"DROP DATABASE {name} WITH (FORCE)"))
        admin.dispose()


@pytest.fixture(scope="session")
def db_engine(test_db_urls):
    engine = create_engine(test_db_urls["app"])
    yield engine
    engine.dispose()


@pytest.fixture
def conn(db_engine):
    """테스트가 끝나면 모두 되돌린다."""
    with db_engine.connect() as connection:
        transaction = connection.begin()
        yield connection
        transaction.rollback()


@pytest.fixture
def clean_db(db_engine):
    """여러 연결을 쓰는 테스트는 되돌릴 수 없으므로 끝난 뒤 모두 비운다."""
    yield
    empty_tables(db_engine)


def empty_tables(engine):
    with engine.begin() as connection:
        names = connection.scalars(text(
            "SELECT string_agg(quote_ident(tablename), ', ') FROM pg_tables "
            "WHERE schemaname = 'public' AND tablename <> 'alembic_version'")).one()
        connection.execute(text(f"TRUNCATE {names} RESTART IDENTITY CASCADE"))


@pytest.fixture
def weekly() -> pd.DataFrame:
    """품목 3개, 52주. LATE는 열 번째 주에 처음 팔린다. 판매가 0인 주도 섞는다."""
    rng = np.random.default_rng(7)
    rows = [
        (sku, FIRST_WEEK + timedelta(weeks=week), units, round(units * price, 2))
        for sku, first, price in (("A", 0, 1.25), ("B", 0, 4.0), ("LATE", 9, 0.85))
        for week in range(first, WEEKS)
        for units in [0 if week > first and week % 11 == 5 else int(rng.integers(1, 500))]
    ]
    return pd.DataFrame(rows, columns=["sku", "week_start", "sold_units", "gross_sales_gbp"])
