from __future__ import annotations
from typing import Sequence
from .models import ServiceStatus, SystemOverview


def parse_proc_uptime(raw: str) -> float:
    parts = raw.strip().split()
    if not parts:
        return 0.0
    try:
        return float(parts[0])
    except ValueError:
        return 0.0


def parse_proc_meminfo(raw: str) -> tuple[int, int]:
    mem_total = 0
    mem_available = 0
    for line in raw.splitlines():
        parts = line.split()
        if len(parts) < 2 or not parts[1].isdigit():
            continue
        if line.startswith("MemTotal:"):
            mem_total = int(parts[1]) * 1024
        elif line.startswith("MemAvailable:"):
            mem_available = int(parts[1]) * 1024
    return mem_total, mem_available


def build_system_overview(
    hostname: str,
    uptime_seconds: float,
    load_average: list[float],
    cpu_count: int,
    mem_total_bytes: int,
    mem_available_bytes: int,
    services: Sequence[ServiceStatus],
) -> SystemOverview:
    active_count = sum(1 for s in services if s.is_active)
    failed_count = sum(1 for s in services if s.is_failed)
    inactive_count = max(0, len(services) - active_count - failed_count)
    return SystemOverview(
        hostname=hostname,
        uptime_seconds=uptime_seconds,
        total_services_monitored=len(services),
        active_services=active_count,
        failed_services=failed_count,
        inactive_services=inactive_count,
        memory_total_bytes=mem_total_bytes,
        memory_available_bytes=mem_available_bytes,
        cpu_count=cpu_count,
        load_average=load_average,
    )
