from functools import lru_cache

from pydantic import SecretStr
from pydantic_settings import BaseSettings
from sqlalchemy import URL


class Settings(BaseSettings):
    """환경변수로 받는 설정. 비밀값은 SecretStr이라 로그에 그대로 찍히지 않는다."""

    db_host: str = "db"
    db_port: int = 5432
    db_name: str = "demandlens"
    db_password: SecretStr
    db_ro_password: SecretStr

    local_llm_router_url: str
    local_llm_coder_url: str
    gemini_api_key: SecretStr = SecretStr("")

    analysis_deadline_s: float = 240

    def db_url(self, user: str, password: SecretStr) -> URL:
        return URL.create(
            "postgresql+psycopg",
            username=user,
            password=password.get_secret_value(),
            host=self.db_host,
            port=self.db_port,
            database=self.db_name,
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()
