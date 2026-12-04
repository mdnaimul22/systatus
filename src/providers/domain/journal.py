from __future__ import annotations
import asyncio
from typing import AsyncGenerator
from src.config import Settings, setup_logger
from src.core.systatus import (
    LogQueryFilter,
    ServiceScope,
    StructuredLogEntry,
    build_log_cmd,
    build_stream_cmd,
    parse_journal_batch,
    parse_journal_line,
)
from src.helpers import AppError
from src.helpers.domain.subprocess import run_command_async

logger = setup_logger(Settings.LOG_DIR / "provider.log", name="providers.domain.journal")


class JournalProvider:
    async def fetch_structured_logs(
        self,
        unit_name: str,
        scope: ServiceScope,
        filter_params: LogQueryFilter,
    ) -> list[StructuredLogEntry]:
        cmd = build_log_cmd(unit_name, scope, filter_params)
        returncode, stdout, stderr = await run_command_async(
            cmd,
            timeout_seconds=Settings.SYSTATUS_COMMAND_TIMEOUT_SEC,
        )
        if returncode != 0:
            logger.error(f"journalctl query failed for {unit_name}: {stderr.strip()}")
            raise AppError(
                message=f"Failed to read journal logs for {unit_name}: {stderr.strip()}",
                status_code=500,
                error_code="JOURNAL_QUERY_FAILED",
            )
        return parse_journal_batch(stdout, unit_name)

    async def stream_structured_logs(
        self,
        unit_name: str,
        scope: ServiceScope,
        initial_lines: int = 15,
    ) -> AsyncGenerator[StructuredLogEntry, None]:
        cmd = build_stream_cmd(unit_name, scope, initial_lines=initial_lines)
        process = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            while process.stdout is not None:
                line_b = await process.stdout.readline()
                if not line_b:
                    break
                line = line_b.decode("utf-8", errors="replace").strip()
                if not line:
                    continue
                entry = parse_journal_line(line, unit_name)
                if entry is not None:
                    yield entry
        except asyncio.CancelledError:
            logger.info(f"Log stream cancelled for {unit_name}")
        finally:
            try:
                process.terminate()
                await process.wait()
            except Exception as term_err:
                logger.debug(f"Log stream process cleanup note: {term_err}")


__all__ = ["JournalProvider"]
