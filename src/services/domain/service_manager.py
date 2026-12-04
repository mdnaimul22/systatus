from __future__ import annotations
import asyncio
from typing import Optional
from src.config import Settings, setup_logger
from src.core.systatus import (
    ServiceAction,
    ServiceScope,
    ServiceStatus,
    resolve_unit_target,
    sort_statuses,
)
from src.helpers import NotFoundError
from src.providers.domain.systemd import SystemdProvider
from src.schema.domain.systatus import (
    ActionResult,
    ServiceFileContent,
    UnitFileOpResult,
)
from src.services.apps.sse import get_sse_service

logger = setup_logger(Settings.LOG_DIR / "service.log", name="services.domain.service_manager")


class ServiceManager:
    def __init__(self, systemd_provider: Optional[SystemdProvider] = None) -> None:
        self.provider = systemd_provider or SystemdProvider()

    async def _emit_service_event(
        self,
        event_type: str,
        unit_id: str,
        scope: ServiceScope,
        success: bool,
        message: str,
    ) -> None:
        await get_sse_service().emit(
            "systatus",
            "services",
            event_type,
            entity_id=unit_id,
            scope=unit_id,
            meta={
                "unit": unit_id,
                "scope": scope.value,
                "success": success,
                "message": message[:200],
            },
        )

    async def list_services(self) -> list[ServiceStatus]:
        discovered = self.provider.discover_units()
        if not discovered:
            return []
        tasks = [
            self.provider.get_service_status(item.unit_name, item.scope, item.file_path)
            for item in discovered
        ]
        statuses = await asyncio.gather(*tasks, return_exceptions=False)
        return sort_statuses(statuses)

    async def get_service(
        self,
        unit_name: str,
        scope: Optional[ServiceScope] = None,
    ) -> ServiceStatus:
        discovered = self.provider.discover_units()
        canonical, resolved_scope, file_path = resolve_unit_target(unit_name, discovered, scope=scope)
        status = await self.provider.get_service_status(canonical, resolved_scope, file_path)
        if status.load_state == "not-found" and not file_path:
            raise NotFoundError(resource=f"Service '{unit_name.strip()}'")
        return status

    async def perform_action(
        self,
        unit_name: str,
        action: ServiceAction,
        scope: Optional[ServiceScope] = None,
        sudo_password: Optional[str] = None,
    ) -> ActionResult:
        service = await self.get_service(unit_name, scope)
        success, message = await self.provider.execute_action(
            unit_name=service.id,
            action=action,
            scope=service.scope,
            sudo_password=sudo_password,
        )
        await self._emit_service_event(action.value, service.id, service.scope, success, message)
        return ActionResult(
            success=success,
            service_id=service.id,
            action=action.value,
            message=message,
        )

    async def get_unit_file(
        self,
        unit_name: str,
        scope: Optional[ServiceScope] = None,
    ) -> ServiceFileContent:
        service = await self.get_service(unit_name, scope)
        if not service.unit_file_path:
            raise NotFoundError(resource=f"Unit file path for '{unit_name}'")
        content, is_writable = await self.provider.read_unit_file(service.unit_file_path)
        return ServiceFileContent(
            unit_name=service.id,
            path=service.unit_file_path,
            content=content,
            is_writable=is_writable,
        )

    async def update_unit_file(
        self,
        unit_name: str,
        content: str,
        scope: Optional[ServiceScope] = None,
        restart_after_update: bool = False,
        sudo_password: Optional[str] = None,
    ) -> UnitFileOpResult:
        service = await self.get_service(unit_name, scope)
        if not service.unit_file_path:
            raise NotFoundError(resource=f"Unit file path for '{unit_name}'")
        await self.provider.write_unit_file(service.unit_file_path, content, sudo_password=sudo_password)
        logger.info(f"Unit file updated for {service.id} at {service.unit_file_path}")
        await self.provider.daemon_reload(service.scope, sudo_password=sudo_password)
        restart_msg = ""
        if restart_after_update and service.is_active:
            _, re_info = await self.provider.execute_action(
                service.id,
                ServiceAction.RESTART,
                service.scope,
                sudo_password=sudo_password,
            )
            restart_msg = f" | Restart: {re_info}"
        msg = f"Unit file updated and daemon reloaded{restart_msg}"
        await self._emit_service_event("unit_updated", service.id, service.scope, True, msg)
        return UnitFileOpResult(
            success=True,
            unit_name=service.id,
            message=msg,
            path=service.unit_file_path,
        )

    async def delete_unit_file(
        self,
        unit_name: str,
        scope: Optional[ServiceScope] = None,
        sudo_password: Optional[str] = None,
    ) -> UnitFileOpResult:
        service = await self.get_service(unit_name, scope)
        if not service.unit_file_path:
            raise NotFoundError(resource=f"Unit file path for '{unit_name}'")
        target_path = service.unit_file_path
        if service.is_active:
            logger.info(f"Stopping service {service.id} before deletion")
            await self.provider.execute_action(
                service.id,
                ServiceAction.STOP,
                service.scope,
                sudo_password=sudo_password,
            )
        await self.provider.disable_unit(service.id, service.scope, sudo_password=sudo_password)
        await self.provider.remove_unit_file(target_path, sudo_password=sudo_password)
        await self.provider.daemon_reload(service.scope, sudo_password=sudo_password)
        await self.provider.reset_failed(service.id, service.scope, sudo_password=sudo_password)
        msg = f"Service '{service.id}' stopped, disabled, and file deleted successfully"
        await self._emit_service_event("unit_deleted", service.id, service.scope, True, msg)
        return UnitFileOpResult(
            success=True,
            unit_name=service.id,
            message=msg,
            path=target_path,
        )


__all__ = ["ServiceManager"]
