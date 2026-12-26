from alembic import context
from sqlalchemy import create_engine

from app.config import get_settings


def database_url():
    if url := context.config.attributes.get("url"):  # 테스트용 임시 DB
        return url
    settings = get_settings()
    return settings.db_url("demandlens", settings.db_password)


engine = create_engine(database_url())
with engine.connect() as connection:
    context.configure(connection=connection)
    with context.begin_transaction():
        context.run_migrations()
engine.dispose()
