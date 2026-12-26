"""환경변수로 정한 데모 계정 2개와 서명된 쿠키."""

import hmac
from typing import Annotated, Literal

from fastapi import Depends, Request
from itsdangerous import BadSignature, URLSafeTimedSerializer
from pydantic import BaseModel

from app.api.errors import ApiError
from app.config import Settings, get_settings

COOKIE = "demandlens_session"
SESSION_SECONDS = 12 * 60 * 60


class User(BaseModel):
    username: str
    role: Literal["staff", "admin"]


def _accounts(settings: Settings) -> list[tuple[User, str]]:
    return [
        (User(username=settings.staff_username, role="staff"), settings.staff_password.get_secret_value()),
        (User(username=settings.admin_username, role="admin"), settings.admin_password.get_secret_value()),
    ]


def _serializer(settings: Settings) -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(settings.session_secret.get_secret_value(), salt="session")


def authenticate(settings: Settings, username: str, password: str) -> User | None:
    found = None
    for user, expected in _accounts(settings):
        # 아이디가 틀려도 비밀번호까지 비교해, 걸린 시간으로 계정이 있는지 알 수 없게 한다.
        same_name = hmac.compare_digest(user.username.encode(), username.encode())
        same_password = hmac.compare_digest(expected.encode(), password.encode())
        if same_name and same_password:
            found = user
    return found


def create_token(settings: Settings, user: User) -> str:
    return _serializer(settings).dumps(user.username)


def require_user(request: Request, settings: Annotated[Settings, Depends(get_settings)]) -> User:
    try:
        username = _serializer(settings).loads(request.cookies.get(COOKIE, ""), max_age=SESSION_SECONDS)
    except BadSignature:  # 만료도 여기에 포함된다
        username = None
    # 역할은 쿠키가 아니라 현재 설정에서 읽는다.
    for user, _ in _accounts(settings):
        if user.username == username:
            return user
    raise ApiError(401, "UNAUTHENTICATED", "로그인이 필요합니다.")


def require_admin(user: Annotated[User, Depends(require_user)]) -> User:
    if user.role != "admin":
        raise ApiError(403, "FORBIDDEN", "관리자만 사용할 수 있습니다.")
    return user
