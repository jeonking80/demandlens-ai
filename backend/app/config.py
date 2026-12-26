from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings
from sqlalchemy import URL


class Settings(BaseSettings):
    """환경변수로 받는 설정. 비밀값은 SecretStr이라 로그에 그대로 찍히지 않는다."""

    db_host: str = "db"
    db_port: int = 5432
    db_name: str = "demandlens"
    db_password: SecretStr
    db_ro_password: SecretStr

    # 데모 계정 2개와 로그인 쿠키 서명 키
    staff_username: str = Field(min_length=1)
    staff_password: SecretStr = Field(min_length=8)
    admin_username: str = Field(min_length=1)
    admin_password: SecretStr = Field(min_length=8)
    session_secret: SecretStr = Field(min_length=32)

    data_dir: Path = Path("/srv/data/raw")
    model_dir: Path = Path("/srv/models")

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
