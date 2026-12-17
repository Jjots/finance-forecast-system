from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str, field: str | None = None):
        self.status, self.code, self.message, self.field = status, code, message, field


def _body(code: str, message: str, details: list) -> dict:
    return {"code": code, "message": message, "details": details}


async def api_error(_: Request, e: ApiError):
    d = [{"field": e.field, "message": e.message}] if e.field else []
    return JSONResponse(_body(e.code, e.message, d), e.status)


async def validation_error(_: Request, e: RequestValidationError):
    d = [{"field": ".".join(str(x) for x in i["loc"][1:]), "message": "Некорректное значение"} for i in e.errors()]
    fields = ", ".join(x["field"] for x in d)
    return JSONResponse(_body("VALIDATION", f"Проверьте поля: {fields}", d), 422)
