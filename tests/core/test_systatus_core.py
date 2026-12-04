from __future__ import annotations
import json
import pytest
from src.config import Settings, delete, ensure_dir, write_text
from src.core import (
    DiscoveredUnit,
    LogQueryFilter,
    ServiceAction,
    ServiceScope,
    ServiceStatus,
    build_action_cmd,
    build_disable_cmd,
    build_log_cmd,
    build_reload_cmd,
    build_reset_cmd,
    build_show_cmd,
    build_stream_cmd,
    build_system_overview,
    canonical_unit_name,
    format_action_result,
    format_sse_entry,
    parse_journal_batch,
    parse_journal_line,
    parse_proc_meminfo,
    parse_proc_uptime,
    parse_show_props,
    resolve_unit_target,
    scan_unit_dirs,
    sort_statuses,
    to_service_status,
    validate_unit_name,
)
from src.helpers import ValidationError


def test_unit_name_validation_canonicalization_and_sorting() -> None:
    assert validate_unit_name(" omniroute.service ") == "omniroute.service"
    assert validate_unit_name("user@1000.service") == "user@1000.service"
    assert canonical_unit_name("nginx") == "nginx.service"
    assert canonical_unit_name("nginx.service") == "nginx.service"

    with pytest.raises(ValidationError):
        validate_unit_name("   ")
    with pytest.raises(ValidationError):
        validate_unit_name("; rm -rf /")

    s_inactive = ServiceStatus(id="a.service", name="alpha", is_active=False)
    s_active_b = ServiceStatus(id="b.service", name="beta", is_active=True)
    s_active_a = ServiceStatus(id="z.service", name="aardvark", is_active=True)
    assert [s.id for s in sort_statuses([s_inactive, s_active_b, s_active_a])] == [
        "z.service",
        "b.service",
        "a.service",
    ]


def test_unit_discovery_tilde_expansion(monkeypatch: pytest.MonkeyPatch) -> None:
    usr_dir = Settings.TEMP_DIR / "systatus_tilde_home" / ".config" / "systemd" / "user"
    ensure_dir(usr_dir)
    try:
        write_text(usr_dir / "custom.service", "[Unit]\nDescription=Tilde User Unit\n")
        monkeypatch.setenv("HOME", str(Settings.TEMP_DIR / "systatus_tilde_home"))
        discovered = scan_unit_dirs([], ["~/.config/systemd/user"])
        assert len(discovered) == 1
        assert discovered[0].unit_name == "custom.service"
        assert discovered[0].scope == ServiceScope.USER
        assert discovered[0].file_path == str(usr_dir / "custom.service")
    finally:
        delete(Settings.TEMP_DIR / "systatus_tilde_home")


def test_unit_discovery_dedup_dbus_filter_and_scope_resolution() -> None:
    sys_dir = Settings.TEMP_DIR / "systatus_core_test_sys"
    usr_dir = Settings.TEMP_DIR / "systatus_core_test_usr"
    ensure_dir(sys_dir)
    ensure_dir(usr_dir)
    try:
        write_text(sys_dir / "api.service", "[Unit]\nDescription=API\n")
        write_text(sys_dir / "dbus-org.example.service", "[Unit]\n")
        write_text(usr_dir / "api.service", "[Unit]\nDescription=User API\n")
        write_text(usr_dir / "worker.service", "[Unit]\n")

        discovered = scan_unit_dirs([str(sys_dir), str(sys_dir)], [str(usr_dir)])
        assert [(d.unit_name, d.scope) for d in discovered] == [
            ("api.service", ServiceScope.USER),
            ("worker.service", ServiceScope.USER),
            ("api.service", ServiceScope.SYSTEM),
        ]

        canon, scope, path = resolve_unit_target("api", discovered)
        assert canon == "api.service"
        assert scope == ServiceScope.USER
        assert path is not None and path.endswith("api.service")

        canon2, scope2, path2 = resolve_unit_target("api", discovered, scope=ServiceScope.SYSTEM)
        assert canon2 == "api.service"
        assert scope2 == ServiceScope.SYSTEM
        assert path2 is not None

        canon3, scope3, path3 = resolve_unit_target("missing", discovered)
        assert canon3 == "missing.service"
        assert scope3 == ServiceScope.SYSTEM
        assert path3 is None
    finally:
        delete(sys_dir)
        delete(usr_dir)


def test_systemd_command_builders_status_parser_and_action_messages() -> None:
    show_cmd = build_show_cmd("demo.service", ServiceScope.SYSTEM)
    assert show_cmd[:3] == ["/usr/bin/systemctl", "show", "demo.service"]
    assert build_action_cmd("demo.service", ServiceAction.DISABLE, ServiceScope.USER) == [
        "/usr/bin/systemctl", "--user", "disable", "demo.service", "--no-pager"
    ]
    assert build_reload_cmd(ServiceScope.SYSTEM) == ["/usr/bin/systemctl", "daemon-reload", "--no-pager"]
    assert build_disable_cmd("demo.service", ServiceScope.SYSTEM) == [
        "/usr/bin/systemctl", "disable", "demo.service", "--no-pager"
    ]
    assert build_reset_cmd("demo.service", ServiceScope.USER) == [
        "/usr/bin/systemctl", "--user", "reset-failed", "demo.service", "--no-pager"
    ]

    props = parse_show_props(
        "Id=demo.service\nDescription=Demo Worker\nLoadState=loaded\n"
        "ActiveState=active\nSubState=running\nMainPID=4242\n"
        "MemoryCurrent=18446744073709551615\nCPUUsageNSec=950000\n"
    )
    status = to_service_status("demo.service", ServiceScope.SYSTEM, props, file_path="/etc/systemd/system/demo.service")
    assert status.name == "demo"
    assert status.main_pid == 4242
    assert status.memory_bytes is None
    assert status.cpu_usage_nsec == 950000
    assert status.is_active is True
    assert status.is_failed is False

    crash_status = to_service_status(
        "flapping.service",
        ServiceScope.USER,
        {"ActiveState": "activating", "SubState": "auto-restart", "LoadState": "loaded"},
    )
    assert crash_status.is_crash_loop is True
    assert crash_status.is_failed is True

    ok_dis, msg_dis = format_action_result("demo.service", ServiceAction.DISABLE, 0, "", "Removed symlink")
    assert ok_dis is True
    assert "Removed symlink" in msg_dis
    ok_rst, msg_rst = format_action_result("demo.service", ServiceAction.RESTART, 0, "", "ignored detail")
    assert ok_rst is True
    assert msg_rst == "Successfully executed 'restart' on demo.service"
    ok_err, msg_err = format_action_result("demo.service", ServiceAction.START, 1, "", "Unit failed")
    assert ok_err is False
    assert msg_err == "Unit failed"


def test_journal_builders_json_byte_decoding_and_telemetry_overview() -> None:
    cmd = build_log_cmd(
        "api.service",
        ServiceScope.USER,
        LogQueryFilter(lines=25, since="1 hour ago", priority=3, reverse=True, grep="timeout"),
    )
    assert cmd == [
        "/usr/bin/journalctl", "--user", "-u", "api.service", "-n", "25",
        "-o", "json", "--no-pager", "--since", "1 hour ago", "-p", "3", "-g", "timeout", "-r",
    ]
    assert build_stream_cmd("api.service", ServiceScope.SYSTEM, initial_lines=10) == [
        "/usr/bin/journalctl", "-u", "api.service", "-f", "-n", "10", "-o", "json", "--no-pager"
    ]

    line_text = json.dumps({
        "__REALTIME_TIMESTAMP": "1700000000000000",
        "PRIORITY": "3",
        "_PID": "512",
        "SYSLOG_IDENTIFIER": "uvicorn",
        "MESSAGE": [72, 101, 108, 108, 111],
    })
    entries = parse_journal_batch(f"\nnot-json\n{line_text}\n", "api.service")
    assert len(entries) == 1
    assert entries[0].level == "ERROR"
    assert entries[0].pid == 512
    assert entries[0].message == "Hello"
    assert entries[0].syslog_identifier == "uvicorn"
    assert format_sse_entry(entries[0]).startswith("data: ")
    assert parse_journal_line("bad", "api.service") is None

    uptime = parse_proc_uptime("1234.56 789.01\n")
    mem_total, mem_avail = parse_proc_meminfo("MemTotal:       1000 kB\nMemAvailable:    400 kB\n")
    assert uptime == pytest.approx(1234.56)
    assert mem_total == 1000 * 1024
    assert mem_avail == 400 * 1024

    overview = build_system_overview(
        hostname="srv-1",
        uptime_seconds=uptime,
        load_average=[0.5, 0.4, 0.3],
        cpu_count=4,
        mem_total_bytes=mem_total,
        mem_available_bytes=mem_avail,
        services=[
            ServiceStatus(id="a.service", name="a", is_active=True),
            ServiceStatus(id="b.service", name="b", is_failed=True),
            ServiceStatus(id="c.service", name="c", is_active=False, is_failed=False),
        ],
    )
    assert overview.total_services_monitored == 3
    assert overview.active_services == 1
    assert overview.failed_services == 1
    assert overview.inactive_services == 1
