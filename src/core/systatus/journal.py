from __future__ import annotations
from datetime import datetime, timezone
import json
from typing import Optional
from pydantic import JsonValue
from .models import LogQueryFilter, PRIORITY_MAP, ServiceScope, StructuredLogEntry
from .units import validate_unit_name

JOURNALCTL_BIN = "/usr/bin/journalctl"


def build_log_cmd(
    unit_name: str,
    scope: ServiceScope,
    filter_params: LogQueryFilter,
    bin_path: str = JOURNALCTL_BIN,
) -> list[str]:
    clean = validate_unit_name(unit_name)
    cmd = [bin_path]
    if scope == ServiceScope.USER:
        cmd.append("--user")
    cmd.extend(["-u", clean, "-n", str(filter_params.lines), "-o", "json", "--no-pager"])
    if filter_params.since:
        cmd.extend(["--since", filter_params.since])
    if filter_params.priority is not None:
        cmd.extend(["-p", str(filter_params.priority)])
    if filter_params.grep:
        cmd.extend(["-g", filter_params.grep])
    if filter_params.reverse:
        cmd.append("-r")
    return cmd


def build_stream_cmd(
    unit_name: str,
    scope: ServiceScope,
    initial_lines: int = 15,
    bin_path: str = JOURNALCTL_BIN,
) -> list[str]:
    clean = validate_unit_name(unit_name)
    cmd = [bin_path]
    if scope == ServiceScope.USER:
        cmd.append("--user")
    cmd.extend(["-u", clean, "-f", "-n", str(initial_lines), "-o", "json", "--no-pager"])
    return cmd


def _parse_realtime_usec(raw_val: JsonValue) -> tuple[Optional[int], Optional[str]]:
    if raw_val is None or raw_val == "":
        return None, None
    try:
        usec = int(str(raw_val))
        iso_ts = datetime.fromtimestamp(usec / 1_000_000.0, tz=timezone.utc).isoformat()
        return usec, iso_ts
    except (ValueError, TypeError, OverflowError):
        return None, None


def _parse_priority(raw_val: JsonValue) -> tuple[int, str]:
    try:
        prio = int(str(raw_val)) if raw_val is not None else 6
    except (ValueError, TypeError):
        prio = 6
    return prio, PRIORITY_MAP.get(prio, "INFO")


def decode_journal_msg(raw_msg: JsonValue) -> str:
    match raw_msg:
        case list() as byte_vals:
            try:
                ints = [int(b) & 0xFF for b in byte_vals]
                return bytes(ints).decode("utf-8", errors="replace")
            except (ValueError, TypeError):
                return str(byte_vals)
        case None:
            return ""
        case _:
            return str(raw_msg)


def _parse_pid(raw_pid: JsonValue) -> Optional[int]:
    if raw_pid is None:
        return None
    text = str(raw_pid)
    return int(text) if text.isdigit() else None


def parse_journal_line(line: str, unit_name: str) -> Optional[StructuredLogEntry]:
    clean = line.strip()
    if not clean:
        return None
    try:
        raw = json.loads(clean)
    except json.JSONDecodeError:
        return None
    if type(raw) is not dict:
        return None
    realtime_usec, iso_timestamp = _parse_realtime_usec(raw.get("__REALTIME_TIMESTAMP"))
    priority, level = _parse_priority(raw.get("PRIORITY", 6))
    raw_ident = raw.get("SYSLOG_IDENTIFIER") or raw.get("_COMM")
    syslog_ident = str(raw_ident) if raw_ident is not None else None
    return StructuredLogEntry(
        timestamp=iso_timestamp,
        realtime_usec=realtime_usec,
        priority=priority,
        level=level,
        unit=unit_name,
        syslog_identifier=syslog_ident,
        pid=_parse_pid(raw.get("_PID")),
        message=decode_journal_msg(raw.get("MESSAGE", "")),
    )


def parse_journal_batch(stdout: str, unit_name: str) -> list[StructuredLogEntry]:
    entries: list[StructuredLogEntry] = []
    for line in stdout.splitlines():
        entry = parse_journal_line(line, unit_name)
        if entry is not None:
            entries.append(entry)
    return entries


def format_sse_entry(entry: StructuredLogEntry) -> str:
    return f"data: {entry.model_dump_json()}\n\n"
