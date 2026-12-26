from __future__ import annotations

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse


# the code is for the app, which words it in the language of the person
class ApiError(HTTPException):
    def __init__(self, status_code: int, code: str, detail: str) -> None:
        super().__init__(status_code, detail)
        self.code = code


async def answer_api_error(request: Request, exc: ApiError) -> JSONResponse:
    return JSONResponse(
        {"detail": exc.detail, "code": exc.code}, status_code=exc.status_code
    )
