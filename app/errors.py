"""统一错误模型。

所有对外错误都走 ApiError，保证响应体形状一致（便于前端与验收脚本处理）。
"""

from __future__ import annotations

from typing import Any

from fastapi import Request
from fastapi.responses import JSONResponse


class ApiError(Exception):
    """带业务错误码的 HTTP 错误。"""

    def __init__(self, status_code: int, code: str, message: str, **extra: Any) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.extra = extra

    def to_payload(self) -> dict[str, Any]:
        body: dict[str, Any] = {"error": {"code": self.code, "message": self.message}}
        body["error"].update(self.extra)
        return body


async def api_error_handler(request: Request, exc: Exception) -> JSONResponse:
    """注册到 app.add_exception_handler(ApiError, api_error_handler)。"""
    if not isinstance(exc, ApiError):
        raise exc
    return JSONResponse(status_code=exc.status_code, content=exc.to_payload())