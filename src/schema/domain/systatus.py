from __future__ import annotations
from typing import Optional
from pydantic import AliasChoices, BaseModel, Field, field_validator
from src.core.systatus import (
    LogQueryFilter,
    PRIORITY_MAP,
    ServiceAction,
    ServiceScope,
    ServiceStatus,
    StructuredLogEntry,
    SystemOverview,
)
from src.helpers import ValidationError


class ServiceActionRequest(BaseModel):
    action: ServiceAction = Field(..., description="Action to perform: start, stop, restart, reload, enable, disable")
    scope: ServiceScope = Field(default=ServiceScope.SYSTEM, description="Scope: system or user")
    sudo_password: Optional[str] = Field(default=None, description="Optional sudo password for system units")


class ActionResult(BaseModel):
    success: bool
    service_id: str
    action: str
    message: str
    details: Optional[str] = None


class ServiceFileContent(BaseModel):
    unit_name: str
    path: str
    content: str
    is_writable: bool


class UnitFileUpdate(BaseModel):
    content: str = Field(..., description="New unit file configuration content")
    scope: Optional[ServiceScope] = None
    restart_after_update: bool = Field(default=False, description="Automatically restart service after reload")
    sudo_password: Optional[str] = Field(default=None, description="Optional sudo password for system units")


class UnitFileOpResult(BaseModel):
    success: bool
    unit_name: str
    message: str
    path: Optional[str] = None


ServiceActionResponse = ActionResult
ServiceFileUpdateRequest = UnitFileUpdate
ServiceFileOperationResponse = UnitFileOpResult


class SudoVerifyRequest(BaseModel):
    sudo_password: str = Field(..., description="Sudo password to verify")


class SudoVerifyResponse(BaseModel):
    valid: bool
    message: str


class SudoStatusResponse(BaseModel):
    nopasswd: bool


class AdminLoginRequest(BaseModel):
    username: str = Field(
        validation_alias=AliasChoices("username", "email", "identifier"),
        min_length=1,
        max_length=255,
    )
    password: str = Field(min_length=1)

    @field_validator("username")
    @classmethod
    def validate_username(cls, v: str) -> str:
        clean = v.strip()
        if not clean:
            raise ValidationError("Username or email cannot be empty")
        return clean


class AdminTokenResponse(BaseModel):
    token: str
    access_token: str
    refresh_token: str
    user_id: str
    name: str
    email: str
    tier: str = "admin"


__all__ = [
    # core.systatus
    "LogQueryFilter",
    "PRIORITY_MAP",
    "ServiceAction",
    "ServiceScope",
    "ServiceStatus",
    "StructuredLogEntry",
    "SystemOverview",
    # domain schemas
    "ActionResult",
    "AdminLoginRequest",
    "AdminTokenResponse",
    "ServiceActionRequest",
    "ServiceActionResponse",
    "ServiceFileContent",
    "ServiceFileOperationResponse",
    "ServiceFileUpdateRequest",
    "SudoStatusResponse",
    "SudoVerifyRequest",
    "SudoVerifyResponse",
    "UnitFileOpResult",
    "UnitFileUpdate",
]
