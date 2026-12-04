from __future__ import annotations
from typing import AsyncGenerator, Optional
from sse_starlette import EventSourceResponse, JSONServerSentEvent
from starlette.requests import Request
from src.apps.auth import decode_token_claims, is_jti_revoked_cached
from src.apps.sse import SseSourceSpec
from src.config import Settings, setup_logger
from src.core.systatus import (
    LogQueryFilter,
    ServiceScope,
    StructuredLogEntry,
    format_sse_entry,
)
from src.helpers import AuthenticationError
from src.providers.domain.journal import JournalProvider
from src.services.apps.sse import get_sse_service
from .service_manager import ServiceManager

logger = setup_logger(Settings.LOG_DIR / "service.log", name="services.domain.log_manager")

_SYSTATUS_SSE_SOURCES: tuple[SseSourceSpec, ...] = (
    SseSourceSpec(
        name="services",
        description="Systemd service lifecycle actions and unit file operations",
        event_types=["start", "stop", "restart", "reload", "enable", "disable", "unit_updated", "unit_deleted"],
    ),
    SseSourceSpec(
        name="logs",
        description="Live structured journalctl log entries scoped by unit name",
        event_types=["entry"],
    ),
    SseSourceSpec(
        name="overview",
        description="Host system overview telemetry snapshots",
        event_types=["snapshot"],
    ),
)


def _extract_stream_token(request: Request) -> Optional[str]:
    auth_header = request.headers.get("authorization", "").strip()
    if auth_header.lower().startswith("bearer "):
        tok = auth_header[7:].strip()
        if tok:
            return tok
    cookie_tok = request.cookies.get("access_token", "").strip()
    if cookie_tok:
        return cookie_tok[7:].strip() if cookie_tok.lower().startswith("bearer ") else cookie_tok
    query_tok = request.query_params.get("token", "").strip()
    if query_tok:
        return query_tok[7:].strip() if query_tok.lower().startswith("bearer ") else query_tok
    return None


async def systatus_channel_guard(request: Request, scope: str) -> str:
    token = _extract_stream_token(request)
    if not token:
        raise AuthenticationError("Authentication required for systatus SSE channel")
    claims = decode_token_claims(token, expected_type="access")
    if claims.jti and await is_jti_revoked_cached(claims.jti):
        raise AuthenticationError("Token has been revoked")
    return scope.strip()


def register_systatus_sse() -> None:
    get_sse_service().register_channel(
        "systatus",
        _SYSTATUS_SSE_SOURCES,
        guard=systatus_channel_guard,
    )


class LogManager:
    def __init__(
        self,
        journal_provider: Optional[JournalProvider] = None,
        service_manager: Optional[ServiceManager] = None,
    ) -> None:
        self.journal_provider = journal_provider or JournalProvider()
        self.service_manager = service_manager or ServiceManager()

    async def get_logs(
        self,
        unit_name: str,
        scope: Optional[ServiceScope],
        filter_params: LogQueryFilter,
    ) -> list[StructuredLogEntry]:
        service = await self.service_manager.get_service(unit_name, scope)
        return await self.journal_provider.fetch_structured_logs(
            unit_name=service.id,
            scope=service.scope,
            filter_params=filter_params,
        )

    async def stream_sse_logs(
        self,
        unit_name: str,
        scope: Optional[ServiceScope],
        initial_lines: int = 20,
    ) -> AsyncGenerator[str, None]:
        service = await self.service_manager.get_service(unit_name, scope)
        logger.info(f"Starting SSE live log stream for {service.id} ({service.scope})")
        async for entry in self.journal_provider.stream_structured_logs(
            unit_name=service.id,
            scope=service.scope,
            initial_lines=initial_lines,
        ):
            yield format_sse_entry(entry)

    async def stream_events(
        self,
        request: Request,
        unit_name: str,
        scope: Optional[ServiceScope],
        initial_lines: int = 20,
    ) -> EventSourceResponse:
        service = await self.service_manager.get_service(unit_name, scope)
        sse_service = get_sse_service()
        logger.info(f"Starting scaffold EventSource log stream for {service.id} ({service.scope})")

        async def _generator() -> AsyncGenerator[JSONServerSentEvent, None]:
            try:
                async for entry in self.journal_provider.stream_structured_logs(
                    unit_name=service.id,
                    scope=service.scope,
                    initial_lines=initial_lines,
                ):
                    if await request.is_disconnected():
                        break
                    data = entry.model_dump(mode="json")
                    await sse_service.emit(
                        "systatus",
                        "logs",
                        "entry",
                        entity_id=service.id,
                        scope=service.id,
                        payload=data,
                    )
                    yield JSONServerSentEvent(data=data, event="logs.entry")
            except Exception as exc:
                logger.debug(f"Log SSE stream terminated for {service.id}: {exc}")

        return EventSourceResponse(
            _generator(),
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )


__all__ = [
    "LogManager",
    "register_systatus_sse",
    "systatus_channel_guard",
]
