"""모든 오류를 {"error": {"code", "message"}} 형식으로 돌려준다."""

import logging
from collections.abc import Iterator
from contextlib import contextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError
from starlette.exceptions import HTTPException

logger = logging.getLogger(__name__)

ONE_ACTIVE_JOB = {"one_active_import", "one_active_experiment", "one_active_eval"}


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(code)
        self.status = status
        self.code = code
        self.message = message


@contextmanager
def registering_job() -> Iterator[None]:
    """미리 조회하지 않고, 등록할 때 난 유니크 위반을 409로 바꾼다."""
    try:
        yield
    except IntegrityError as error:
        if error.orig.diag.constraint_name in ONE_ACTIVE_JOB:
            raise ApiError(409, "JOB_ALREADY_ACTIVE", "같은 종류의 작업이 이미 대기 중이거나 실행 중입니다.") from error
        raise


def _body(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse({"error": {"code": code, "message": message}}, status_code=status)


def add_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def api_error(request: Request, error: ApiError) -> JSONResponse:
        return _body(error.status, error.code, error.message)

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request: Request, error: RequestValidationError) -> JSONResponse:
        # 입력값은 되돌려주지 않는다. 비밀번호가 섞일 수 있다.
        fields = sorted({".".join(str(part) for part in item["loc"][1:]) or "body" for item in error.errors()})
        return _body(422, "INVALID_REQUEST", f"입력값을 확인하세요: {', '.join(fields)}")

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, error: HTTPException) -> JSONResponse:
        code = {404: "NOT_FOUND", 405: "METHOD_NOT_ALLOWED"}.get(error.status_code, "HTTP_ERROR")
        return _body(error.status_code, code, str(error.detail))

    @app.exception_handler(Exception)
    async def unexpected(request: Request, error: Exception) -> JSONResponse:
        logger.error("처리하지 못한 오류: %s %s", request.method, request.url.path)
        return _body(500, "INTERNAL_ERROR", "서버 오류가 발생했습니다.")
