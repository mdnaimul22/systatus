import pytest
from httpx import ASGITransport, AsyncClient

from main import app
from src.providers import systemd_provider as sp
from src.providers.systemd_provider import SystemdProvider
from src.routers.services import get_service_manager
from src.schema import ServiceAction, ServiceActionRequest, ServiceScope, ServiceStatus
from src.services import ServiceManager, get_current_user


class FakeProvider:
    def __init__(self, status: ServiceStatus):
        self.status = status
        self.calls = []

    def discover_custom_service_files(self):
        return [("demo.service", ServiceScope.SYSTEM, "/etc/systemd/system/demo.service")]

    async def get_service_status(self, unit_name, scope, file_path=None):
        return self.status

    async def execute_service_action(self, unit_name, action, scope, sudo_password=None):
        self.calls.append((unit_name, action, scope, sudo_password))
        return True, f"Unit {unit_name} {action.value}d"


def test_enable_disable_are_valid_actions():
    assert ServiceAction.ENABLE.value == "enable"
    assert ServiceAction.DISABLE.value == "disable"

    request = ServiceActionRequest(action="disable", scope="system")
    assert request.action is ServiceAction.DISABLE


@pytest.mark.asyncio
@pytest.mark.parametrize("action", [ServiceAction.ENABLE, ServiceAction.DISABLE])
async def test_system_scope_builds_privileged_command(monkeypatch, action):
    captured = {}

    async def fake(args, sudo_password=None, timeout_seconds=15.0):
        captured["args"] = args
        captured["sudo_password"] = sudo_password
        return 0, "", f"Removed symlink for {action.value}"

    monkeypatch.setattr(sp, "run_privileged_command_async", fake)
    ok, message = await SystemdProvider().execute_service_action(
        "demo.service", action, ServiceScope.SYSTEM, sudo_password="secret"
    )

    assert ok is True
    assert captured["args"] == ["/usr/bin/systemctl", action.value, "demo.service", "--no-pager"]
    assert captured["sudo_password"] == "secret"
    assert action.value in message
    assert "Removed symlink" in message


@pytest.mark.asyncio
@pytest.mark.parametrize("action", [ServiceAction.ENABLE, ServiceAction.DISABLE])
async def test_user_scope_builds_unprivileged_command(monkeypatch, action):
    captured = {}

    async def fake(args, timeout_seconds=15.0):
        captured["args"] = args
        return 0, "", ""

    monkeypatch.setattr(sp, "run_command_async", fake)
    ok, message = await SystemdProvider().execute_service_action(
        "demo.service", action, ServiceScope.USER
    )

    assert ok is True
    assert captured["args"] == [
        "/usr/bin/systemctl", "--user", action.value, "demo.service", "--no-pager"
    ]
    assert message == f"Successfully executed '{action.value}' on demo.service"


@pytest.mark.asyncio
async def test_disable_failure_returns_real_exit_error(monkeypatch):
    async def fake(args, sudo_password=None, timeout_seconds=15.0):
        return 1, "", "Failed to disable unit: Unit file demo.service does not exist."

    monkeypatch.setattr(sp, "run_privileged_command_async", fake)
    ok, message = await SystemdProvider().execute_service_action(
        "demo.service", ServiceAction.DISABLE, ServiceScope.SYSTEM, sudo_password="secret"
    )

    assert ok is False
    assert "does not exist" in message


@pytest.mark.asyncio
async def test_manager_forwards_disable_action():
    status = ServiceStatus(
        id="demo.service", name="demo", scope=ServiceScope.SYSTEM, unit_file_state="enabled"
    )
    provider = FakeProvider(status)
    manager = ServiceManager(systemd_provider=provider)

    response = await manager.perform_action(
        "demo.service", ServiceAction.DISABLE, sudo_password="secret"
    )

    assert response.success is True
    assert response.action == "disable"
    assert provider.calls == [
        ("demo.service", ServiceAction.DISABLE, ServiceScope.SYSTEM, "secret")
    ]


@pytest.mark.asyncio
async def test_api_accepts_disable_action():
    status = ServiceStatus(
        id="demo.service", name="demo", scope=ServiceScope.SYSTEM, unit_file_state="enabled"
    )
    provider = FakeProvider(status)
    manager = ServiceManager(systemd_provider=provider)

    app.dependency_overrides[get_current_user] = lambda: object()
    app.dependency_overrides[get_service_manager] = lambda: manager
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as ac:
            response = await ac.post(
                "/api/services/demo.service/action",
                json={"action": "disable", "scope": "system", "sudo_password": "secret"},
            )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    body = response.json()
    assert body["success"] is True
    assert body["action"] == "disable"
    assert provider.calls[0][1] is ServiceAction.DISABLE


@pytest.mark.asyncio
async def test_sudo_required_error_exposes_error_code():
    from src.helpers import SudoAuthenticationRequiredError

    class SudoRequiredProvider(FakeProvider):
        async def execute_service_action(self, unit_name, action, scope, sudo_password=None):
            raise SudoAuthenticationRequiredError()

    status = ServiceStatus(
        id="demo.service", name="demo", scope=ServiceScope.SYSTEM, unit_file_state="enabled"
    )
    manager = ServiceManager(systemd_provider=SudoRequiredProvider(status))

    app.dependency_overrides[get_current_user] = lambda: object()
    app.dependency_overrides[get_service_manager] = lambda: manager
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as ac:
            response = await ac.post(
                "/api/services/demo.service/action",
                json={"action": "disable", "scope": "system"},
            )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 403
    assert response.json()["error_code"] == "sudo_required"

