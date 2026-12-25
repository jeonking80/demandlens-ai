import secrets
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text

from app.config import get_settings

BACKEND = Path(__file__).parent.parent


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
