"""统一错误信封：{error: {code, message, details}}。"""
from __future__ import annotations

from typing import Any


class WorkbenchError(Exception):
    status_code = 400
    code = "BAD_REQUEST"

    def __init__(self, message: str, *, code: str | None = None,
                 status_code: int | None = None, details: Any = None):
        super().__init__(message)
        self.message = message
        if code:
            self.code = code
        if status_code:
            self.status_code = status_code
        self.details = details

    def envelope(self) -> dict:
        body: dict[str, Any] = {"code": self.code, "message": self.message}
        if self.details is not None:
            body["details"] = self.details
        return {"error": body}


class NotFound(WorkbenchError):
    status_code = 404
    code = "NOT_FOUND"


class Conflict(WorkbenchError):
    status_code = 409
    code = "CONFLICT"


class PreconditionFailed(WorkbenchError):
    status_code = 412
    code = "PRECONDITION_FAILED"


class Unprocessable(WorkbenchError):
    status_code = 422
    code = "UNPROCESSABLE"


class Forbidden(WorkbenchError):
    status_code = 403
    code = "FORBIDDEN"


class Locked(WorkbenchError):
    status_code = 423
    code = "LOCKED"


class EngineReadOnly(Forbidden):
    code = "ENGINE_READONLY"


class DiskArtifactConflict(Conflict):
    code = "DISK_ARTIFACT_CONFLICT"
