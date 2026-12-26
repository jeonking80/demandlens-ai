from functools import lru_cache

from sqlalchemy import Engine, create_engine
from sqlalchemy.pool import NullPool

from app.config import get_settings

# DB가 꺼져 있을 때 요청이 오래 멈추지 않게 한다.
CONNECT_ARGS = {"connect_timeout": 3}


@lru_cache
def app_engine() -> Engine:
    """읽기와 쓰기를 하는 앱 계정."""
    settings = get_settings()
    url = settings.db_url("demandlens", settings.db_password)
    return create_engine(url, pool_pre_ping=True, connect_args=CONNECT_ARGS)


@lru_cache
def worker_engine() -> Engine:
    """워커의 전용 연결."""
    settings = get_settings()
    url = settings.db_url("demandlens", settings.db_password)
    # 작업이 오래 걸리는 동안 끊긴 연결을 알아챌 수 있게 한다.
    keepalive = {"keepalives_idle": 10, "keepalives_interval": 5, "keepalives_count": 3}
    return create_engine(url, poolclass=NullPool, connect_args=CONNECT_ARGS | keepalive)


@lru_cache
def ro_engine() -> Engine:
    """LLM이 만든 SQL만 실행하는 읽기 전용 계정. 계정은 Task 3에서 만든다."""
    settings = get_settings()
    url = settings.db_url("demandlens_ro", settings.db_ro_password)
    return create_engine(url, pool_pre_ping=True, connect_args=CONNECT_ARGS)
