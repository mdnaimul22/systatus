from __future__ import annotations
import os
import uuid
import pytest
from src.config import (
    Settings,
    build_settings_class,
    delete,
    discover_domain_settings,
    discover_env_files,
    get_env_reloader,
    write_text,
)
from src.config.domain.systatus import SystatusSettings


def test_systatus_settings_discovered_and_loaded_into_global_settings() -> None:
    domain_classes = discover_domain_settings()
    assert SystatusSettings in domain_classes

    env_files = discover_env_files()
    assert any(path.endswith("env/.systatus") for path in env_files)

    composed = build_settings_class()()
    assert composed.SYSTATUS_CONFIG_FILE == "env/.systatus"
    assert composed.SYSTEM_SERVICE_DIRS == ["/etc/systemd/system"]
    assert composed.USER_SERVICE_DIRS == ["~/.config/systemd/user"]
    assert composed.DEFAULT_LOG_LINES == 100
    assert composed.MAX_LOG_LINES == 1000
    assert composed.SYSTATUS_COMMAND_TIMEOUT_SEC == 10.0
    assert composed.SYSTATUS_PRIVILEGED_TIMEOUT_SEC == 15.0
    assert composed.SYSTATUS_INITIAL_STREAM_LINES == 20
    assert composed.AUTH_USERNAME == "admin"
    assert composed.AUTH_EMAIL == "admin@systatus.local"


def test_systatus_settings_parses_comma_and_json_dir_lists_and_validates_bounds() -> None:
    comma = SystatusSettings(
        SYSTEM_SERVICE_DIRS="/etc/systemd/system, /opt/systatus/units ",
        USER_SERVICE_DIRS='["~/.config/systemd/user", "/tmp/u"]',
    )
    assert comma.SYSTEM_SERVICE_DIRS == ["/etc/systemd/system", "/opt/systatus/units"]
    assert comma.USER_SERVICE_DIRS == ["~/.config/systemd/user", "/tmp/u"]

    with pytest.raises(ValueError):
        SystatusSettings(DEFAULT_LOG_LINES=500, MAX_LOG_LINES=100)


def test_systatus_env_hot_reload_updates_settings_safely() -> None:
    rel_cfg = f"tmp/test_tmp/systatus_cfg_{os.getpid()}_{uuid.uuid4().hex[:6]}.env"
    orig_lines = Settings.DEFAULT_LOG_LINES
    orig_dirs = list(Settings.SYSTEM_SERVICE_DIRS)
    orig_env_lines = os.environ.get("DEFAULT_LOG_LINES")
    orig_env_dirs = os.environ.get("SYSTEM_SERVICE_DIRS")
    reloader = get_env_reloader()
    reloader.register("systatus_test", lambda: rel_cfg, exact_keys=("DEFAULT_LOG_LINES", "SYSTEM_SERVICE_DIRS"))
    try:
        reloader.sync_entry("systatus_test")
        write_text(rel_cfg, "DEFAULT_LOG_LINES=250\nSYSTEM_SERVICE_DIRS=/etc/systemd/system,/opt/custom\n")
        changes = reloader.check_entry_sync("systatus_test")
        assert "DEFAULT_LOG_LINES" in changes
        assert "SYSTEM_SERVICE_DIRS" in changes
        assert Settings.DEFAULT_LOG_LINES == 250
        assert Settings.SYSTEM_SERVICE_DIRS == ["/etc/systemd/system", "/opt/custom"]
    finally:
        reloader.unregister("systatus_test")
        Settings.__dict__["DEFAULT_LOG_LINES"] = orig_lines
        Settings.__dict__["SYSTEM_SERVICE_DIRS"] = orig_dirs
        if orig_env_lines is None:
            os.environ.pop("DEFAULT_LOG_LINES", None)
        else:
            os.environ["DEFAULT_LOG_LINES"] = orig_env_lines
        if orig_env_dirs is None:
            os.environ.pop("SYSTEM_SERVICE_DIRS", None)
        else:
            os.environ["SYSTEM_SERVICE_DIRS"] = orig_env_dirs
        delete(rel_cfg)
