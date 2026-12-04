from __future__ import annotations
import asyncio
import json
from typing import AsyncGenerator
from unittest.mock import AsyncMock, MagicMock, patch
import httpx
import pytest
from fastapi import FastAPI
from sse_starlette.sse import AppStatus
from src.apps.auth import create_token
from src.apps.auth.helpers.cache import CachedAuthUser
from src.apps.sse import SseManager
from src.config import Settings, setup_logger
from src.helpers import (
    SudoAuthenticationRequiredError,
    register_error_handlers,
    run_command_async,
    run_privileged_command_async,
)
from src.providers import JournalProvider, SystemdProvider
from src.routers import domain_routers, sse_router
from src.routers.domain import auth as domain_auth_router
from src.routers.domain import logs as domain_logs_router
from src.routers.domain import services as domain_services_router
from src.routers.domain import system as domain_system_router
from src.core.systatus import DiscoveredUnit
from src.schema.domain import (
    LogQueryFilter,
    ServiceAction,
    ServiceScope,
    ServiceStatus,
)
from src.services.apps.sse import EventStreamService, clear_sse_guards, get_sse_service
from src.services.domain.log_manager import (
    LogManager,
    register_systatus_sse,
    systatus_channel_guard,
)
from src.services.domain.service_manager import ServiceManager
from src.services.domain.system_manager import HostSystemManager


class _InMemoryBus:
    def __init__(self) -> None:
        self._channels: dict[str, set[asyncio.Queue[str]]] = {}

    async def publish(self, channel: str, message: str) -> int:
        queues = tuple(self._channels.get(channel, ()))
        for q in queues:
            await q.put(message)
        return len(queues)

    async def subscribe(self, channel: str) -> AsyncGenerator[str, None]:
        q: asyncio.Queue[str] = asyncio.Queue()
        self._channels.setdefault(channel, set()).add(q)
        try:
            while True:
                yield await q.get()
        except asyncio.CancelledError:
            return
        finally:
            subs = self._channels.get(channel)
            if subs is not None:
                subs.discard(q)
                if not subs:
                    self._channels.pop(channel, None)


def _parse_sse(raw_lines: list[str]) -> list[dict[str, str]]:
    events: list[dict[str, str]] = []
    current: dict[str, str] = {}
    for line in raw_lines:
        clean = line.rstrip("\r\n")
        if not clean:
            if current:
                events.append(current)
                current = {}
            continue
        if clean.startswith(":"):
            continue
        if ":" in clean:
            k, v = clean.split(":", 1)
            current[k.strip()] = v.lstrip()
    if current:
        events.append(current)
    return events


@pytest.fixture(autouse=True)
def _reset_sse() -> None:
    AppStatus.should_exit = False
    SseManager.reset_instance()
    clear_sse_guards()
    yield
    AppStatus.should_exit = False
    SseManager.reset_instance()
    clear_sse_guards()


def test_main_app_mounts_all_systatus_domain_routes_and_pep562_exports() -> None:
    from main import app

    assert SystemdProvider is not None
    assert JournalProvider is not None
    assert run_command_async is not None
    assert SudoAuthenticationRequiredError is not None

    paths = {route.path for route in app.routes}
    expected = {
        "/health",
        "/api/v1/events/{channel}/stream",
        "/api/auth/login",
        "/api/auth/me",
        "/api/auth/sudo-status",
        "/api/auth/sudo-verify",
        "/api/services",
        "/api/services/{unit_name}",
        "/api/services/{unit_name}/action",
        "/api/services/{unit_name}/file",
        "/api/services/{unit_name}/logs",
        "/api/services/{unit_name}/logs/stream",
        "/api/system/overview",
    }
    assert expected.issubset(paths)


@pytest.mark.asyncio
async def test_systemd_provider_actions_via_domain_helpers(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, object] = {}

    async def fake_priv(args: list[str], sudo_password: str | None = None, timeout_seconds: float = 15.0):
        captured["args"] = args
        captured["sudo_password"] = sudo_password
        return 0, "", "Removed symlink for disable"

    monkeypatch.setattr("src.providers.domain.systemd.run_privileged_async", fake_priv)
    ok, msg = await SystemdProvider().execute_action(
        "demo.service", ServiceAction.DISABLE, ServiceScope.SYSTEM, sudo_password="secret"
    )
    assert ok is True
    assert captured["args"] == ["/usr/bin/systemctl", "disable", "demo.service", "--no-pager"]
    assert captured["sudo_password"] == "secret"
    assert "Removed symlink" in msg

    async def fake_no_sudo():
        return False

    monkeypatch.setattr("src.helpers.domain.subprocess.check_passwordless_sudo", fake_no_sudo)
    with pytest.raises(SudoAuthenticationRequiredError):
        await run_privileged_command_async(["systemctl", "restart", "demo.service"], sudo_password=None)


@pytest.mark.asyncio
async def test_journal_provider_fetches_and_parses_entries(monkeypatch: pytest.MonkeyPatch) -> None:
    payload = json.dumps({
        "__REALTIME_TIMESTAMP": "1700000000000000",
        "PRIORITY": "6",
        "_PID": "888",
        "SYSLOG_IDENTIFIER": "demo",
        "MESSAGE": "Worker started",
    })

    async def fake_cmd(args: list[str], timeout_seconds: float = 10.0):
        return 0, f"{payload}\n", ""

    monkeypatch.setattr("src.providers.domain.journal.run_command_async", fake_cmd)
    entries = await JournalProvider().fetch_structured_logs(
        "demo.service", ServiceScope.USER, LogQueryFilter(lines=5)
    )
    assert len(entries) == 1
    assert entries[0].unit == "demo.service"
    assert entries[0].pid == 888
    assert entries[0].message == "Worker started"


@pytest.mark.asyncio
async def test_services_routers_use_scaffold_auth_and_emit_systatus_sse() -> None:
    bus = _InMemoryBus()
    sse_mgr = SseManager(redis_client=bus)
    await sse_mgr.start()
    sse_svc = EventStreamService(sse=sse_mgr)

    fake_provider = MagicMock()
    demo_status = ServiceStatus(
        id="demo.service",
        name="demo",
        description="Demo Service",
        load_state="loaded",
        active_state="active",
        sub_state="running",
        scope=ServiceScope.SYSTEM,
        is_active=True,
        unit_file_path="/etc/systemd/system/demo.service",
    )
    fake_provider.discover_units.return_value = [
        DiscoveredUnit(unit_name="demo.service", scope=ServiceScope.SYSTEM, file_path="/etc/systemd/system/demo.service")
    ]
    fake_provider.get_service_status = AsyncMock(return_value=demo_status)
    fake_provider.execute_action = AsyncMock(return_value=(True, "Restarted demo.service"))

    svc_mgr = ServiceManager(systemd_provider=fake_provider)
    host_mgr = HostSystemManager(service_manager=svc_mgr)

    app = FastAPI()
    register_error_handlers(app, setup_logger(Settings.LOG_DIR / "router.log", name="test.systatus"))
    app.dependency_overrides[domain_services_router.get_service_manager] = lambda: svc_mgr
    app.dependency_overrides[domain_system_router.get_host_system_manager] = lambda: host_mgr
    app.dependency_overrides[get_sse_service] = lambda: sse_svc
    for r in (
        domain_auth_router.router,
        domain_services_router.router,
        domain_logs_router.router,
        domain_system_router.router,
        sse_router,
    ):
        app.include_router(r)

    token = create_token("usr_admin", tier="admin", scopes=("admin",))
    cached_user = CachedAuthUser(
        user_id="usr_admin",
        tier="admin",
        is_active=True,
        email="admin@systatus.local",
        name="Admin",
        avatar_url=None,
        access_token_enc=None,
    )

    with patch("src.services.domain.service_manager.get_sse_service", return_value=sse_svc), \
         patch("src.services.domain.system_manager.get_sse_service", return_value=sse_svc), \
         patch("src.services.domain.log_manager.get_sse_service", return_value=sse_svc), \
         patch("src.apps.auth.helpers.guards.fetch_auth_cache", new_callable=AsyncMock, return_value=(False, True, cached_user)), \
         patch("src.services.domain.log_manager.is_jti_revoked_cached", new_callable=AsyncMock, return_value=False):

        register_systatus_sse()
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            assert (await client.get("/api/services")).status_code == 401
            assert (await client.get("/api/system/overview")).status_code == 401

            headers = {"Authorization": f"Bearer {token}"}
            list_resp = await client.get("/api/services", headers=headers)
            assert list_resp.status_code == 200
            assert list_resp.json()[0]["id"] == "demo.service"

            ov_resp = await client.get("/api/system/overview", headers=headers)
            assert ov_resp.status_code == 200
            assert ov_resp.json()["total_services_monitored"] == 1
            assert ov_resp.json()["active_services"] == 1

            src_resp = await client.get("/api/v1/events/systatus/sources", headers=headers)
            assert src_resp.status_code == 200
            assert {s["name"] for s in src_resp.json()} == {"logs", "overview", "services"}

            lines: list[str] = []

            async def _consume() -> None:
                async with client.stream(
                    "GET", f"/api/v1/events/systatus/stream?sources=services&scope=demo.service&token={token}"
                ) as resp:
                    assert resp.status_code == 200
                    async for line in resp.aiter_lines():
                        lines.append(line)
                        if "server_shutdown" in line:
                            break

            consumer = asyncio.create_task(_consume())
            for _ in range(50):
                if sse_mgr.stats().active_connections == 1:
                    break
                await asyncio.sleep(0.02)

            act_resp = await client.post(
                "/api/services/demo.service/action",
                json={"action": "restart", "scope": "system"},
                headers=headers,
            )
            assert act_resp.status_code == 200
            assert act_resp.json()["success"] is True

            await asyncio.sleep(0.05)
            await sse_mgr.stop()
            await asyncio.wait_for(consumer, timeout=5.0)

            events = _parse_sse(lines)
            assert [ev.get("event") for ev in events] == ["connected", "services.restart", "shutdown"]

            fake_provider.execute_action = AsyncMock(side_effect=SudoAuthenticationRequiredError())
            sudo_resp = await client.post(
                "/api/services/demo.service/action",
                json={"action": "disable", "scope": "system"},
                headers=headers,
            )
            assert sudo_resp.status_code == 403
            assert sudo_resp.json()["error_code"] == "sudo_required"

            from src.core.systatus import StructuredLogEntry

            fake_journal = MagicMock()
            sample_log = StructuredLogEntry(
                timestamp="2026-12-04T00:00:00+00:00",
                priority=6,
                level="INFO",
                unit="demo.service",
                message="Service ready",
            )
            fake_journal.fetch_structured_logs = AsyncMock(return_value=[sample_log])

            async def _fake_stream(unit_name: str, scope: ServiceScope, initial_lines: int = 20):
                yield sample_log

            fake_journal.stream_structured_logs = _fake_stream
            log_mgr = LogManager(journal_provider=fake_journal, service_manager=svc_mgr)
            app.dependency_overrides[domain_logs_router.get_log_manager] = lambda: log_mgr

            logs_resp = await client.get("/api/services/demo.service/logs?lines=10", headers=headers)
            assert logs_resp.status_code == 200
            assert logs_resp.json()[0]["message"] == "Service ready"

            stream_lines: list[str] = []
            async with client.stream(
                "GET", f"/api/services/demo.service/logs/stream?token={token}"
            ) as s_resp:
                assert s_resp.status_code == 200
                async for line in s_resp.aiter_lines():
                    stream_lines.append(line)
                    if "Service ready" in line:
                        break
            assert any("logs.entry" in ln for ln in stream_lines)


@pytest.mark.asyncio
async def test_auth_domain_login_me_sudo_and_startup_domain_hooks(monkeypatch: pytest.MonkeyPatch) -> None:
    from src.db.system.models import User
    from src.services.domain import auth as dom_auth
    import main as main_mod

    fake_user = User(id="usr_env_admin", email="admin@systatus.local", name="Admin", tier="admin", status="active")
    monkeypatch.setattr(Settings, "AUTH_USERNAME", "admin")
    monkeypatch.setattr(Settings, "AUTH_PASSWORD", "admin")
    monkeypatch.setattr(Settings, "AUTH_EMAIL", "admin@systatus.local")

    app = FastAPI()
    register_error_handlers(app, setup_logger(Settings.LOG_DIR / "router.log", name="test.systatus.auth"))
    app.include_router(domain_auth_router.router)

    fake_session = AsyncMock()
    app.dependency_overrides[domain_auth_router.get_session] = lambda: fake_session

    async def _fake_sync(_sess):
        return fake_user

    monkeypatch.setattr(dom_auth, "sync_env_admin", _fake_sync)
    monkeypatch.setattr(dom_auth, "_cache_user_for_guards", AsyncMock())
    monkeypatch.setattr("src.services.domain.auth.check_passwordless_sudo", AsyncMock(return_value=True))
    monkeypatch.setattr("src.services.domain.auth.verify_sudo_password", AsyncMock(return_value=False))

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        bad = await client.post("/api/auth/login", json={"username": "admin", "password": "wrong"})
        assert bad.status_code == 401

        ok = await client.post("/api/auth/login", json={"username": "admin", "password": "admin"})
        assert ok.status_code == 200
        tok_data = ok.json()
        assert tok_data["email"] == "admin@systatus.local"
        assert tok_data["tier"] == "admin"
        headers = {"Authorization": f"Bearer {tok_data['token']}"}

        cached_user = CachedAuthUser(
            user_id="usr_env_admin",
            tier="admin",
            is_active=True,
            email="admin@systatus.local",
            name="Admin",
            avatar_url=None,
            access_token_enc=None,
        )
        with patch("src.apps.auth.helpers.guards.fetch_auth_cache", new_callable=AsyncMock, return_value=(False, True, cached_user)), \
             patch("src.routers.domain.auth.app_auth.get_user_profile", new_callable=AsyncMock, return_value={
                 "id": "usr_env_admin",
                 "email": "admin@systatus.local",
                 "name": "Admin",
                 "avatar_url": None,
                 "tier": "admin",
                 "created_at": "2026-12-04T00:00:00+00:00",
                 "metadata": {},
             }):
            me_resp = await client.get("/api/auth/me", headers=headers)
            assert me_resp.status_code == 200
            assert me_resp.json()["email"] == "admin@systatus.local"

            sudo_st = await client.get("/api/auth/sudo-status", headers=headers)
            assert sudo_st.status_code == 200
            assert sudo_st.json() == {"nopasswd": True}

            sudo_bad = await client.post("/api/auth/sudo-verify", json={"sudo_password": "bad"}, headers=headers)
            assert sudo_bad.status_code == 401
            assert sudo_bad.json()["error_code"] == "invalid_password"

    sse_mgr = SseManager(redis_client=_InMemoryBus())
    sse_svc = EventStreamService(sse=sse_mgr)
    with patch("src.services.domain.log_manager.get_sse_service", return_value=sse_svc), \
         patch.object(main_mod.db_manager, "session_scope", side_effect=RuntimeError("no db")):
        await main_mod._startup_domain()
        assert sse_mgr.has_channel("systatus") is True
        await main_mod._shutdown_domain()
