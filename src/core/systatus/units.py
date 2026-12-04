from __future__ import annotations
import os
from typing import Optional, Sequence
from src.config import sys_exists, sys_is_dir, sys_is_file, sys_list_dir
from src.helpers import ValidationError
from .models import DiscoveredUnit, ServiceScope, ServiceStatus, UNIT_NAME_PATTERN


def validate_unit_name(unit_name: str) -> str:
    clean_name = unit_name.strip()
    if not clean_name:
        raise ValidationError("Service unit name cannot be empty")
    if not UNIT_NAME_PATTERN.match(clean_name):
        raise ValidationError(
            f"Invalid service unit name '{clean_name}'. Only alphanumeric and . - _ @ characters are allowed."
        )
    return clean_name


def canonical_unit_name(unit_name: str) -> str:
    clean = validate_unit_name(unit_name)
    return clean if clean.endswith(".service") else f"{clean}.service"


def display_unit_name(unit_name: str) -> str:
    return unit_name.removesuffix(".service")


def _scan_dir_entries(
    raw_dir: str,
    scope: ServiceScope,
    seen: set[tuple[str, ServiceScope]],
    skip_dbus: bool,
) -> list[DiscoveredUnit]:
    if not raw_dir:
        return []
    base_dir = os.path.expanduser(raw_dir)
    if not sys_exists(base_dir) or not sys_is_dir(base_dir):
        return []
    found: list[DiscoveredUnit] = []
    for name in sys_list_dir(base_dir):
        if not name.endswith(".service"):
            continue
        if skip_dbus and name.startswith("dbus-"):
            continue
        entry_path = f"{base_dir.rstrip('/')}/{name}"
        if not (sys_is_file(entry_path) or os.path.islink(entry_path)):
            continue
        key = (name, scope)
        if key not in seen:
            seen.add(key)
            found.append(DiscoveredUnit(unit_name=name, scope=scope, file_path=entry_path))
    return found


def scan_unit_dirs(
    system_dirs: Sequence[str],
    user_dirs: Sequence[str],
) -> list[DiscoveredUnit]:
    seen: set[tuple[str, ServiceScope]] = set()
    units: list[DiscoveredUnit] = []
    for raw_dir in user_dirs:
        units.extend(_scan_dir_entries(raw_dir, ServiceScope.USER, seen, skip_dbus=False))
    for raw_dir in system_dirs:
        units.extend(_scan_dir_entries(raw_dir, ServiceScope.SYSTEM, seen, skip_dbus=True))
    return units


def resolve_unit_target(
    unit_name: str,
    discovered: Sequence[DiscoveredUnit],
    scope: Optional[ServiceScope] = None,
) -> tuple[str, ServiceScope, Optional[str]]:
    canonical = canonical_unit_name(unit_name)
    target_lower = canonical.lower()
    for item in discovered:
        cand_lower = canonical_unit_name(item.unit_name).lower()
        if cand_lower == target_lower and (scope is None or item.scope == scope):
            return canonical, item.scope, item.file_path
    resolved_scope = scope if scope is not None else ServiceScope.SYSTEM
    return canonical, resolved_scope, None


def sort_statuses(statuses: Sequence[ServiceStatus]) -> list[ServiceStatus]:
    return sorted(statuses, key=lambda s: (not s.is_active, s.name.lower()))
