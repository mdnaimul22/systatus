from __future__ import annotations
from typing import Optional
from .models import ServiceAction, ServiceScope, ServiceStatus
from .units import display_unit_name, validate_unit_name

SYSTEMCTL_BIN = "/usr/bin/systemctl"
_UNSET_SYSTEMD_U64 = "18446744073709551615"

SYSTEMCTL_PROPS: tuple[str, ...] = (
    "Id",
    "Description",
    "LoadState",
    "ActiveState",
    "SubState",
    "UnitFileState",
    "ExecMainPID",
    "MainPID",
    "MemoryCurrent",
    "CPUUsageNSec",
)


def _base_ctl_cmd(scope: ServiceScope, bin_path: str) -> list[str]:
    cmd = [bin_path]
    if scope == ServiceScope.USER:
        cmd.append("--user")
    return cmd


def build_show_cmd(unit_name: str, scope: ServiceScope, bin_path: str = SYSTEMCTL_BIN) -> list[str]:
    clean = validate_unit_name(unit_name)
    cmd = _base_ctl_cmd(scope, bin_path)
    cmd.extend(["show", clean, f"--property={','.join(SYSTEMCTL_PROPS)}", "--no-pager"])
    return cmd


def _build_unit_op_cmd(
    op: str,
    unit_name: str,
    scope: ServiceScope,
    bin_path: str,
) -> list[str]:
    clean = validate_unit_name(unit_name)
    cmd = _base_ctl_cmd(scope, bin_path)
    cmd.extend([op, clean, "--no-pager"])
    return cmd


def build_action_cmd(
    unit_name: str,
    action: ServiceAction,
    scope: ServiceScope,
    bin_path: str = SYSTEMCTL_BIN,
) -> list[str]:
    return _build_unit_op_cmd(action.value, unit_name, scope, bin_path)


def build_reload_cmd(scope: ServiceScope, bin_path: str = SYSTEMCTL_BIN) -> list[str]:
    cmd = _base_ctl_cmd(scope, bin_path)
    cmd.extend(["daemon-reload", "--no-pager"])
    return cmd


def build_disable_cmd(unit_name: str, scope: ServiceScope, bin_path: str = SYSTEMCTL_BIN) -> list[str]:
    return _build_unit_op_cmd("disable", unit_name, scope, bin_path)


def build_reset_cmd(unit_name: str, scope: ServiceScope, bin_path: str = SYSTEMCTL_BIN) -> list[str]:
    return _build_unit_op_cmd("reset-failed", unit_name, scope, bin_path)


def parse_show_props(stdout: str) -> dict[str, str]:
    props: dict[str, str] = {}
    for line in stdout.splitlines():
        if "=" in line:
            key, _, value = line.partition("=")
            props[key.strip()] = value.strip()
    return props


def parse_u64_prop(props: dict[str, str], key: str) -> Optional[int]:
    raw = props.get(key)
    if raw and raw.isdigit() and raw != _UNSET_SYSTEMD_U64:
        return int(raw)
    return None


def to_service_status(
    unit_name: str,
    scope: ServiceScope,
    props: dict[str, str],
    file_path: Optional[str] = None,
) -> ServiceStatus:
    active_state = props.get("ActiveState", "unknown")
    sub_state = props.get("SubState", "unknown")
    load_state = props.get("LoadState", "unknown")
    raw_pid = props.get("MainPID") or props.get("ExecMainPID")
    main_pid = int(raw_pid) if (raw_pid and raw_pid.isdigit()) else 0
    result = props.get("Result", "success")
    is_crash_loop = sub_state == "auto-restart"
    is_failed = (
        active_state == "failed"
        or sub_state in ("failed", "auto-restart")
        or (result not in ("success", "") and active_state != "active")
    )
    return ServiceStatus(
        id=props.get("Id", unit_name),
        name=display_unit_name(unit_name),
        description=props.get("Description", ""),
        load_state=load_state,
        active_state=active_state,
        sub_state=sub_state,
        unit_file_state=props.get("UnitFileState"),
        main_pid=main_pid,
        memory_bytes=parse_u64_prop(props, "MemoryCurrent"),
        cpu_usage_nsec=parse_u64_prop(props, "CPUUsageNSec"),
        scope=scope,
        is_active=(active_state == "active" and sub_state == "running"),
        is_failed=is_failed,
        is_crash_loop=is_crash_loop,
        unit_file_path=file_path or props.get("FragmentPath") or None,
    )


def format_action_result(
    unit_name: str,
    action: ServiceAction,
    returncode: int,
    stdout: str,
    stderr: str,
) -> tuple[bool, str]:
    clean = validate_unit_name(unit_name)
    if returncode == 0:
        base = f"Successfully executed '{action.value}' on {clean}"
        is_state = action in (ServiceAction.ENABLE, ServiceAction.DISABLE)
        detail = (stderr.strip() or stdout.strip()) if is_state else ""
        return True, (f"{base}: {detail}" if detail else base)
    err_msg = stderr.strip() or stdout.strip() or f"Exited with code {returncode}"
    return False, err_msg
