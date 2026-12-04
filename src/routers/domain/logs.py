from __future__ import annotations
from typing import Optional
from fastapi import APIRouter, Depends, Path, Query, Request
from sse_starlette import EventSourceResponse
from src.apps.auth import Principal, get_current_user
from src.core.systatus import LogQueryFilter, ServiceScope, StructuredLogEntry
from src.services.domain.log_manager import LogManager, systatus_channel_guard

router = APIRouter(
    prefix="/api/services",
    tags=["Logs"],
)


def get_log_manager() -> LogManager:
    return LogManager()


@router.get("/{unit_name}/logs", response_model=list[StructuredLogEntry])
async def get_service_logs(
    unit_name: str = Path(..., description="Service unit name e.g. omniroute.service"),
    scope: Optional[ServiceScope] = Query(None, description="Scope: system or user"),
    lines: int = Query(100, ge=1, le=2000, description="Max lines to retrieve"),
    since: Optional[str] = Query(None, description="Time filter e.g. '1 hour ago'"),
    priority: Optional[int] = Query(None, ge=0, le=7, description="Max priority (0-7)"),
    grep: Optional[str] = Query(None, description="Text filter string"),
    reverse: bool = Query(False, description="Order descending"),
    _user: Principal = Depends(get_current_user),
    manager: LogManager = Depends(get_log_manager),
) -> list[StructuredLogEntry]:
    filter_params = LogQueryFilter(
        lines=lines,
        since=since,
        priority=priority,
        grep=grep,
        reverse=reverse,
    )
    return await manager.get_logs(unit_name, scope, filter_params)


@router.get("/{unit_name}/logs/stream")
async def stream_service_logs(
    request: Request,
    unit_name: str = Path(..., description="Service unit name e.g. omniroute.service"),
    scope: Optional[ServiceScope] = Query(None, description="Scope: system or user"),
    initial_lines: int = Query(20, ge=0, le=200, description="Initial historical lines to replay"),
    manager: LogManager = Depends(get_log_manager),
) -> EventSourceResponse:
    await systatus_channel_guard(request, unit_name)
    return await manager.stream_events(request, unit_name, scope, initial_lines=initial_lines)
