from __future__ import annotations
from enum import Enum
import re
from typing import Optional
from pydantic import BaseModel, Field, JsonValue

UNIT_NAME_PATTERN = re.compile(r"^[a-zA-Z0-9_\-\.@]+$")

PRIORITY_MAP: dict[int, str] = {
    0: "EMERGENCY",
    1: "ALERT",
    2: "CRITICAL",
    3: "ERROR",
    4: "WARNING",
    5: "NOTICE",
    6: "INFO",
    7: "DEBUG",
}


class ServiceScope(str, Enum):
    SYSTEM = "system"
    USER = "user"


class ServiceAction(str, Enum):
    START = "start"
    STOP = "stop"
    RESTART = "restart"
    RELOAD = "reload"
    ENABLE = "enable"
    DISABLE = "disable"


class DiscoveredUnit(BaseModel):
    unit_name: str
    scope: ServiceScope
    file_path: str


class ServiceStatus(BaseModel):
    id: str = Field(..., description="Full unit name e.g. omniroute.service")
    name: str = Field(..., description="Service display name")
    description: str = Field(default="", description="Unit description from systemd")
    load_state: str = Field(default="unknown", description="Loaded state e.g. loaded, not-found")
    active_state: str = Field(default="unknown", description="Active state e.g. active, inactive, failed")
    sub_state: str = Field(default="unknown", description="Sub state e.g. running, dead, exited")
    unit_file_state: Optional[str] = Field(default=None, description="Enabled state e.g. enabled, disabled, static")
    main_pid: int = Field(default=0, description="Process ID of the main daemon")
    memory_bytes: Optional[int] = Field(default=None, description="Current memory usage in bytes")
    cpu_usage_nsec: Optional[int] = Field(default=None, description="Total CPU time consumed in nanoseconds")
    scope: ServiceScope = Field(default=ServiceScope.SYSTEM, description="Scope: system or user")
    is_active: bool = Field(default=False, description="True if unit is actively running")
    is_failed: bool = Field(default=False, description="True if unit is in a failed state")
    is_crash_loop: bool = Field(default=False, description="True if unit is in auto-restart crash loop")
    unit_file_path: Optional[str] = Field(default=None, description="Path to unit file on filesystem")


class StructuredLogEntry(BaseModel):
    timestamp: Optional[str] = Field(default=None, description="ISO formatted datetime string")
    realtime_usec: Optional[int] = Field(default=None, description="Microseconds since Unix epoch")
    priority: int = Field(default=6, description="Syslog priority number (0-7)")
    level: str = Field(default="INFO", description="Human-readable log level name")
    unit: Optional[str] = Field(default=None, description="Unit name e.g. omniroute.service")
    syslog_identifier: Optional[str] = Field(default=None, description="Syslog tag/binary name")
    pid: Optional[int] = Field(default=None, description="Process ID emitting the log")
    message: str = Field(default="", description="The log line message")
    raw: Optional[dict[str, JsonValue]] = Field(default=None, description="Full raw journal entry fields if requested")


class LogQueryFilter(BaseModel):
    lines: int = Field(default=100, ge=1, le=2000, description="Number of recent lines to retrieve")
    since: Optional[str] = Field(default=None, description="E.g. '1 hour ago', 'yesterday', '2026-09-01'")
    priority: Optional[int] = Field(default=None, ge=0, le=7, description="Filter logs by max priority level")
    reverse: bool = Field(default=False, description="Show newest logs first")
    grep: Optional[str] = Field(default=None, description="Pattern filter for message content")


class SystemOverview(BaseModel):
    hostname: str = Field(..., description="System hostname")
    uptime_seconds: float = Field(..., description="System uptime in seconds")
    total_services_monitored: int = Field(..., description="Number of discovered custom services")
    active_services: int = Field(..., description="Number of currently running services")
    failed_services: int = Field(..., description="Number of failed services")
    inactive_services: int = Field(..., description="Number of stopped/inactive services")
    memory_total_bytes: int = Field(..., description="Total physical RAM in bytes")
    memory_available_bytes: int = Field(..., description="Available RAM in bytes")
    cpu_count: int = Field(..., description="Total logical CPU cores")
    load_average: list[float] = Field(default_factory=list, description="1, 5, 15 minute load averages")
