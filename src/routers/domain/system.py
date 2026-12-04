from __future__ import annotations
from fastapi import APIRouter, Depends
from src.apps.auth import Principal, get_current_user
from src.core.systatus import SystemOverview
from src.services.domain.system_manager import HostSystemManager

router = APIRouter(
    prefix="/api/system",
    tags=["System"],
    dependencies=[Depends(get_current_user)],
)


def get_host_system_manager() -> HostSystemManager:
    return HostSystemManager()


@router.get("/overview", response_model=SystemOverview)
async def get_system_overview(
    _user: Principal = Depends(get_current_user),
    manager: HostSystemManager = Depends(get_host_system_manager),
) -> SystemOverview:
    return await manager.get_system_overview()
