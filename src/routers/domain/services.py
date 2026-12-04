from __future__ import annotations
from typing import Optional
from fastapi import APIRouter, Depends, Header, Path, Query
from src.apps.auth import get_current_user
from src.core.systatus import ServiceScope, ServiceStatus
from src.schema.domain.systatus import (
    ActionResult,
    ServiceActionRequest,
    ServiceFileContent,
    UnitFileOpResult,
    UnitFileUpdate,
)
from src.services.domain.service_manager import ServiceManager

router = APIRouter(
    prefix="/api/services",
    tags=["Services"],
    dependencies=[Depends(get_current_user)],
)


def get_service_manager() -> ServiceManager:
    return ServiceManager()


@router.get("", response_model=list[ServiceStatus])
async def list_services(
    manager: ServiceManager = Depends(get_service_manager),
) -> list[ServiceStatus]:
    return await manager.list_services()


@router.get("/{unit_name}", response_model=ServiceStatus)
async def get_service(
    unit_name: str = Path(..., description="Service unit name e.g. omniroute.service"),
    scope: Optional[ServiceScope] = Query(None, description="Optional scope: system or user"),
    manager: ServiceManager = Depends(get_service_manager),
) -> ServiceStatus:
    return await manager.get_service(unit_name, scope)


@router.post("/{unit_name}/action", response_model=ActionResult)
async def perform_service_action(
    payload: ServiceActionRequest,
    unit_name: str = Path(..., description="Service unit name e.g. omniroute.service"),
    x_sudo_password: Optional[str] = Header(None, alias="X-Sudo-Password"),
    manager: ServiceManager = Depends(get_service_manager),
) -> ActionResult:
    sudo_pwd = payload.sudo_password or x_sudo_password
    return await manager.perform_action(
        unit_name=unit_name,
        action=payload.action,
        scope=payload.scope,
        sudo_password=sudo_pwd,
    )


@router.get("/{unit_name}/file", response_model=ServiceFileContent)
async def get_service_unit_file(
    unit_name: str = Path(..., description="Service unit name e.g. omniroute.service"),
    scope: Optional[ServiceScope] = Query(None, description="Optional scope: system or user"),
    manager: ServiceManager = Depends(get_service_manager),
) -> ServiceFileContent:
    return await manager.get_unit_file(unit_name, scope)


@router.put("/{unit_name}/file", response_model=UnitFileOpResult)
async def update_unit_file_route(
    payload: UnitFileUpdate,
    unit_name: str = Path(..., description="Service unit name e.g. omniroute.service"),
    x_sudo_password: Optional[str] = Header(None, alias="X-Sudo-Password"),
    manager: ServiceManager = Depends(get_service_manager),
) -> UnitFileOpResult:
    sudo_pwd = payload.sudo_password or x_sudo_password
    return await manager.update_unit_file(
        unit_name=unit_name,
        content=payload.content,
        scope=payload.scope,
        restart_after_update=payload.restart_after_update,
        sudo_password=sudo_pwd,
    )


@router.delete("/{unit_name}/file", response_model=UnitFileOpResult)
async def delete_unit_file_route(
    unit_name: str = Path(..., description="Service unit name e.g. omniroute.service"),
    scope: Optional[ServiceScope] = Query(None, description="Optional scope: system or user"),
    x_sudo_password: Optional[str] = Header(None, alias="X-Sudo-Password"),
    manager: ServiceManager = Depends(get_service_manager),
) -> UnitFileOpResult:
    return await manager.delete_unit_file(unit_name, scope, sudo_password=x_sudo_password)
