from __future__ import annotations
import os
import socket
from typing import Optional
from src.config import Settings, setup_logger, sys_exists, sys_read_text
from src.core.systatus import (
    SystemOverview,
    build_system_overview,
    parse_proc_meminfo,
    parse_proc_uptime,
)
from src.services.apps.sse import get_sse_service
from .service_manager import ServiceManager

logger = setup_logger(Settings.LOG_DIR / "service.log", name="services.domain.system_manager")


class HostSystemManager:
    def __init__(self, service_manager: Optional[ServiceManager] = None) -> None:
        self.service_manager = service_manager or ServiceManager()

    def _read_uptime(self) -> float:
        try:
            if sys_exists("/proc/uptime"):
                return parse_proc_uptime(sys_read_text("/proc/uptime"))
        except Exception as exc:
            logger.warning(f"Could not read /proc/uptime: {exc}")
        return 0.0

    def _read_load_avg(self) -> list[float]:
        try:
            return list(os.getloadavg())
        except Exception as exc:
            logger.debug(f"Could not read load average: {exc}")
            return [0.0, 0.0, 0.0]

    def _read_meminfo(self) -> tuple[int, int]:
        try:
            if sys_exists("/proc/meminfo"):
                return parse_proc_meminfo(sys_read_text("/proc/meminfo"))
        except Exception as exc:
            logger.warning(f"Could not read /proc/meminfo: {exc}")
        return 0, 0

    async def get_system_overview(self) -> SystemOverview:
        hostname = socket.gethostname()
        uptime_seconds = self._read_uptime()
        load_avg = self._read_load_avg()
        cpu_count = os.cpu_count() or 1
        mem_total, mem_available = self._read_meminfo()
        services = await self.service_manager.list_services()
        overview = build_system_overview(
            hostname=hostname,
            uptime_seconds=uptime_seconds,
            load_average=load_avg,
            cpu_count=cpu_count,
            mem_total_bytes=mem_total,
            mem_available_bytes=mem_available,
            services=services,
        )
        await get_sse_service().emit(
            "systatus",
            "overview",
            "snapshot",
            entity_id=hostname,
            scope="overview",
            payload=overview.model_dump(mode="json"),
        )
        return overview


SystatusSystemService = HostSystemManager


__all__ = [
    "HostSystemManager",
    "SystatusSystemService",
]
