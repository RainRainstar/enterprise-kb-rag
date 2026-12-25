import logging
import sqlite3

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from openai import APIError, APITimeoutError
from starlette.exceptions import HTTPException

logger = logging.getLogger("app")


class ModelError(Exception):
    def __init__(self, message, status=502):
        super().__init__(message)
        self.status = status


def failure(status, detail, headers=None):
    return JSONResponse({"detail": detail}, status_code=status, headers=headers)


def install_handlers(app: FastAPI):
    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException):
        return failure(exc.status_code, exc.detail, exc.headers)

    @app.exception_handler(RequestValidationError)
    async def invalid_input(request: Request, exc: RequestValidationError):
        # 只返回错误定位信息，避免将密码等输入原样回显。
        return failure(422, [
            {key: err[key] for key in ("loc", "type", "msg")} for err in exc.errors()
        ])

    @app.exception_handler(ModelError)
    async def model_error(request: Request, exc: ModelError):
        return failure(exc.status, str(exc))

    @app.exception_handler(APIError)
    async def upstream(request: Request, exc: APIError):
        logger.warning("model failure %s", type(exc).__name__)
        if isinstance(exc, APITimeoutError):
            return failure(504, "模型响应超时")
        return failure(502, "模型服务请求失败")

    @app.exception_handler(sqlite3.Error)
    async def db_error(request: Request, exc: sqlite3.Error):
        logger.error("database failure %s", type(exc).__name__)
        if getattr(exc, "sqlite_errorcode", None) in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
            return failure(503, "数据库繁忙，请稍后重试")
        return failure(500, "数据库操作失败")

    @app.exception_handler(Exception)
    async def unexpected(request: Request, exc: Exception):
        logger.error("unexpected failure %s %s", request.url.path, type(exc).__name__)
        return failure(500, "服务内部错误")
