from typing import Annotated

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, Field

from app.api.errors import ApiError
from app.auth import COOKIE, SESSION_SECONDS, User, authenticate, create_token, require_user
from app.config import Settings, get_settings

router = APIRouter(prefix="/api/auth", tags=["auth"])


class LoginRequest(BaseModel):
    username: str = Field(max_length=100)
    password: str = Field(max_length=200)


@router.post("/login")
def login(body: LoginRequest, response: Response, settings: Annotated[Settings, Depends(get_settings)]) -> User:
    user = authenticate(settings, body.username, body.password)
    if user is None:
        raise ApiError(401, "INVALID_CREDENTIALS", "아이디나 비밀번호가 맞지 않습니다.")
    response.set_cookie(COOKIE, create_token(settings, user), max_age=SESSION_SECONDS, httponly=True, samesite="lax")
    return user


@router.post("/logout", status_code=204)
def logout(response: Response) -> None:
    response.delete_cookie(COOKIE, httponly=True, samesite="lax")


@router.get("/me")
def me(user: Annotated[User, Depends(require_user)]) -> User:
    return user
