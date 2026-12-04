from __future__ import annotations
import json
from typing import Annotated
from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode

DirList = Annotated[list[str], NoDecode]


class SystatusSettings(BaseSettings):
    SYSTATUS_CONFIG_FILE: str = Field(default="env/.systatus", validation_alias="SYSTATUS_CONFIG_FILE")

    SYSTEM_SERVICE_DIRS: DirList = Field(
        default_factory=lambda: ["/etc/systemd/system"],
        validation_alias="SYSTEM_SERVICE_DIRS",
    )
    USER_SERVICE_DIRS: DirList = Field(
        default_factory=lambda: ["~/.config/systemd/user"],
        validation_alias="USER_SERVICE_DIRS",
    )

    DEFAULT_LOG_LINES: int = Field(default=100, ge=1, le=2000, validation_alias="DEFAULT_LOG_LINES")
    MAX_LOG_LINES: int = Field(default=1000, ge=1, le=5000, validation_alias="MAX_LOG_LINES")
    SYSTATUS_COMMAND_TIMEOUT_SEC: float = Field(default=10.0, ge=1.0, le=120.0, validation_alias="SYSTATUS_COMMAND_TIMEOUT_SEC")
    SYSTATUS_PRIVILEGED_TIMEOUT_SEC: float = Field(default=15.0, ge=1.0, le=120.0, validation_alias="SYSTATUS_PRIVILEGED_TIMEOUT_SEC")
    SYSTATUS_INITIAL_STREAM_LINES: int = Field(default=20, ge=0, le=200, validation_alias="SYSTATUS_INITIAL_STREAM_LINES")

    AUTH_USERNAME: str = Field(default="admin", validation_alias="AUTH_USERNAME")
    AUTH_PASSWORD: str = Field(default="admin", validation_alias="AUTH_PASSWORD")
    AUTH_NAME: str = Field(default="Admin", validation_alias="AUTH_NAME")
    AUTH_EMAIL: str = Field(default="admin@systatus.local", validation_alias="AUTH_EMAIL")

    @field_validator("SYSTEM_SERVICE_DIRS", "USER_SERVICE_DIRS", mode="before")
    @classmethod
    def validate_dir_list(cls, raw: str | list[str]) -> list[str]:
        match raw:
            case list() as items:
                return [str(item).strip() for item in items if str(item).strip()]
            case str() as text:
                cleaned = text.strip()
                if not cleaned:
                    return []
                if cleaned.startswith("["):
                    parsed = json.loads(cleaned)
                    match parsed:
                        case list() as json_items:
                            return [str(item).strip() for item in json_items if str(item).strip()]
                        case _:
                            return []
                return [part.strip() for part in cleaned.split(",") if part.strip()]
            case _:
                return []

    @model_validator(mode="after")
    def validate_log_bounds(self) -> SystatusSettings:
        if self.DEFAULT_LOG_LINES > self.MAX_LOG_LINES:
            raise ValueError("DEFAULT_LOG_LINES cannot exceed MAX_LOG_LINES")
        return self
