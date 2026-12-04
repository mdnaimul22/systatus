from __future__ import annotations
import os
from typing import Optional
import uuid
from src.config import Settings, delete, setup_logger, sys_exists, sys_is_file, sys_read_text, write_text
from src.core.systatus import (
    DiscoveredUnit,
    ServiceAction,
    ServiceScope,
    ServiceStatus,
    build_action_cmd,
    build_disable_cmd,
    build_reload_cmd,
    build_reset_cmd,
    build_show_cmd,
    format_action_result,
    parse_show_props,
    scan_unit_dirs,
    to_service_status,
)
from src.helpers import NotFoundError
from src.helpers.domain.subprocess import run_command_async, run_privileged_async

logger = setup_logger(Settings.LOG_DIR / "provider.log", name="providers.domain.systemd")


class SystemdProvider:
    def discover_units(self) -> list[DiscoveredUnit]:
        return scan_unit_dirs(Settings.SYSTEM_SERVICE_DIRS, Settings.USER_SERVICE_DIRS)

    def discover_tuples(self) -> list[tuple[str, ServiceScope, str]]:
        return [(u.unit_name, u.scope, u.file_path) for u in self.discover_units()]

    discover_custom_service_files = discover_tuples

    async def get_unit_properties(self, unit_name: str, scope: ServiceScope) -> dict[str, str]:
        cmd = build_show_cmd(unit_name, scope)
        returncode, stdout, stderr = await run_command_async(cmd, timeout_seconds=Settings.SYSTATUS_COMMAND_TIMEOUT_SEC)
        if returncode != 0:
            logger.warning(f"systemctl show failed for {unit_name} ({scope}): {stderr.strip()}")
            return {}
        return parse_show_props(stdout)

    async def get_service_status(
        self,
        unit_name: str,
        scope: ServiceScope,
        file_path: Optional[str] = None,
    ) -> ServiceStatus:
        props = await self.get_unit_properties(unit_name, scope)
        return to_service_status(unit_name, scope, props, file_path=file_path)

    async def _run_scoped_cmd(
        self,
        cmd: list[str],
        scope: ServiceScope,
        sudo_password: Optional[str],
    ) -> tuple[int, str, str]:
        if scope == ServiceScope.USER:
            return await run_command_async(cmd, timeout_seconds=Settings.SYSTATUS_PRIVILEGED_TIMEOUT_SEC)
        return await run_privileged_async(
            cmd,
            sudo_password=sudo_password,
            timeout_seconds=Settings.SYSTATUS_PRIVILEGED_TIMEOUT_SEC,
        )

    async def execute_action(
        self,
        unit_name: str,
        action: ServiceAction,
        scope: ServiceScope,
        sudo_password: Optional[str] = None,
    ) -> tuple[bool, str]:
        cmd = build_action_cmd(unit_name, action, scope)
        returncode, stdout, stderr = await self._run_scoped_cmd(cmd, scope, sudo_password)
        ok, message = format_action_result(unit_name, action, returncode, stdout, stderr)
        if not ok:
            logger.error(f"Action '{action.value}' failed on {unit_name}: {message}")
        return ok, message

    execute_service_action = execute_action

    async def daemon_reload(
        self,
        scope: ServiceScope,
        sudo_password: Optional[str] = None,
    ) -> tuple[bool, str]:
        cmd = build_reload_cmd(scope)
        returncode, stdout, stderr = await self._run_scoped_cmd(cmd, scope, sudo_password)
        if returncode == 0:
            return True, "Daemon reloaded successfully"
        return False, stderr.strip() or stdout.strip() or f"Exited with code {returncode}"

    async def disable_unit(
        self,
        unit_name: str,
        scope: ServiceScope,
        sudo_password: Optional[str] = None,
    ) -> tuple[bool, str]:
        cmd = build_disable_cmd(unit_name, scope)
        returncode, stdout, stderr = await self._run_scoped_cmd(cmd, scope, sudo_password)
        if returncode == 0:
            return True, f"Unit {unit_name} disabled"
        return False, stderr.strip() or stdout.strip()

    async def reset_failed(
        self,
        unit_name: str,
        scope: ServiceScope,
        sudo_password: Optional[str] = None,
    ) -> tuple[bool, str]:
        cmd = build_reset_cmd(unit_name, scope)
        returncode, stdout, stderr = await self._run_scoped_cmd(cmd, scope, sudo_password)
        if returncode == 0:
            return True, f"Reset failed state for {unit_name}"
        return False, stderr.strip() or stdout.strip()

    async def read_unit_file(self, file_path: str) -> tuple[str, bool]:
        resolved = os.path.expanduser(file_path)
        if not sys_exists(resolved) or not sys_is_file(resolved):
            raise NotFoundError(resource=f"Unit file at '{file_path}'")
        content = sys_read_text(resolved)
        is_writable = os.access(resolved, os.W_OK)
        return content, is_writable

    async def write_unit_file(
        self,
        file_path: str,
        content: str,
        sudo_password: Optional[str] = None,
    ) -> None:
        resolved = os.path.expanduser(file_path)
        if not sys_exists(resolved):
            raise NotFoundError(resource=f"Unit file at '{file_path}'")
        rel_stage = f"tmp/systatus_stage_{os.getpid()}_{uuid.uuid4().hex[:8]}"
        abs_stage = str(Settings.TEMP_DIR / rel_stage.removeprefix("tmp/"))
        try:
            write_text(rel_stage, content)
            if os.access(resolved, os.W_OK):
                code, _, stderr = await run_command_async(
                    ["cp", abs_stage, resolved],
                    timeout_seconds=Settings.SYSTATUS_COMMAND_TIMEOUT_SEC,
                )
                if code != 0:
                    raise NotFoundError(resource=f"Failed writing '{file_path}': {stderr.strip()}")
                return
            await run_privileged_async(
                ["mv", abs_stage, resolved],
                sudo_password=sudo_password,
                timeout_seconds=Settings.SYSTATUS_PRIVILEGED_TIMEOUT_SEC,
            )
            await run_privileged_async(
                ["chmod", "644", resolved],
                sudo_password=sudo_password,
                timeout_seconds=Settings.SYSTATUS_PRIVILEGED_TIMEOUT_SEC,
            )
        finally:
            if sys_exists(abs_stage):
                delete(rel_stage)

    async def remove_unit_file(
        self,
        file_path: str,
        sudo_password: Optional[str] = None,
    ) -> None:
        resolved = os.path.expanduser(file_path)
        if not sys_exists(resolved):
            return
        parent_dir = os.path.dirname(resolved)
        if os.access(resolved, os.W_OK) and os.access(parent_dir, os.W_OK):
            await run_command_async(
                ["rm", "-f", resolved],
                timeout_seconds=Settings.SYSTATUS_COMMAND_TIMEOUT_SEC,
            )
            return
        await run_privileged_async(
            ["rm", "-f", resolved],
            sudo_password=sudo_password,
            timeout_seconds=Settings.SYSTATUS_PRIVILEGED_TIMEOUT_SEC,
        )


__all__ = ["SystemdProvider"]
