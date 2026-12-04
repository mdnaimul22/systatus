from __future__ import annotations
import asyncio
from typing import Optional
from src.config import Settings, setup_logger
from src.helpers.exceptions import AppError, ErrorClassification

logger = setup_logger(Settings.LOG_DIR / "helper.log", name="helpers.domain.subprocess")


class CmdExecError(AppError):
    def __init__(self, command: str, exit_code: int, stderr: str) -> None:
        super().__init__(
            message=f"Command '{command}' failed with exit code {exit_code}: {stderr.strip()}",
            status_code=500,
            error_code="COMMAND_EXECUTION_ERROR",
            classification=ErrorClassification.SYSTEM_ERROR,
        )
        self.command = command
        self.exit_code = exit_code
        self.stderr = stderr


class SudoRequiredError(AppError):
    def __init__(self, message: str = "Root authentication required. Sudo password needed.") -> None:
        super().__init__(
            message,
            status_code=403,
            details={"error": "sudo_required"},
            error_code="sudo_required",
            classification=ErrorClassification.AUTH_ERROR,
        )


class SudoPasswordError(AppError):
    def __init__(self, message: str = "Incorrect sudo password. Please try again.") -> None:
        super().__init__(
            message,
            status_code=401,
            details={"error": "invalid_password"},
            error_code="invalid_password",
            classification=ErrorClassification.AUTH_ERROR,
        )


SudoAuthenticationRequiredError = SudoRequiredError
SudoInvalidPasswordError = SudoPasswordError


async def run_command_async(
    args: list[str],
    timeout_seconds: float = 10.0,
) -> tuple[int, str, str]:
    if not args:
        raise AppError("Cannot run empty command argument list", status_code=400, error_code="VALIDATION_ERROR")
    process: Optional[asyncio.subprocess.Process] = None
    try:
        process = await asyncio.create_subprocess_exec(
            *args,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout_b, stderr_b = await asyncio.wait_for(process.communicate(), timeout=timeout_seconds)
        stdout = stdout_b.decode("utf-8", errors="replace")
        stderr = stderr_b.decode("utf-8", errors="replace")
        returncode = process.returncode if process.returncode is not None else -1
        return returncode, stdout, stderr
    except asyncio.TimeoutError as exc:
        logger.error(f"Command timed out after {timeout_seconds}s: {' '.join(args)}")
        if process is not None:
            try:
                process.kill()
            except OSError:
                pass
        raise AppError(
            message=f"System command timed out after {timeout_seconds} seconds",
            status_code=504,
            error_code="COMMAND_TIMEOUT",
        ) from exc
    except Exception as exc:
        logger.error(f"Failed to execute command '{' '.join(args)}': {exc}")
        raise AppError(
            message=f"Failed to execute command: {exc}",
            status_code=500,
            error_code="COMMAND_EXECUTION_ERROR",
        ) from exc


async def check_passwordless_sudo() -> bool:
    try:
        process = await asyncio.create_subprocess_exec(
            "sudo",
            "-n",
            "true",
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
        await asyncio.wait_for(process.communicate(), timeout=3.0)
        return process.returncode == 0
    except Exception:
        return False


async def verify_sudo_password(password: str) -> bool:
    if not password:
        return False
    try:
        process = await asyncio.create_subprocess_exec(
            "sudo",
            "-S",
            "-k",
            "-p",
            "",
            "true",
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE,
        )
        await asyncio.wait_for(
            process.communicate(input=(password + "\n").encode("utf-8")),
            timeout=5.0,
        )
        return process.returncode == 0
    except Exception:
        return False


async def run_privileged_async(
    args: list[str],
    sudo_password: Optional[str] = None,
    timeout_seconds: float = 15.0,
) -> tuple[int, str, str]:
    if await check_passwordless_sudo():
        return await run_command_async(["sudo", *args], timeout_seconds=timeout_seconds)
    if not sudo_password:
        raise SudoRequiredError("Root privileges required to control system services.")
    full_cmd = ["sudo", "-S", "-p", "", *args]
    try:
        process = await asyncio.create_subprocess_exec(
            *full_cmd,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout_b, stderr_b = await asyncio.wait_for(
            process.communicate(input=(sudo_password + "\n").encode("utf-8")),
            timeout=timeout_seconds,
        )
        stdout = stdout_b.decode("utf-8", errors="replace")
        stderr = stderr_b.decode("utf-8", errors="replace")
        returncode = process.returncode if process.returncode is not None else -1
        if returncode != 0:
            lower_err = stderr.lower()
            if "incorrect password" in lower_err or "authentication failure" in lower_err:
                raise SudoPasswordError()
        return returncode, stdout, stderr
    except asyncio.TimeoutError as exc:
        raise AppError(
            f"Privileged command timed out after {timeout_seconds}s",
            status_code=504,
            error_code="COMMAND_TIMEOUT",
        ) from exc
    except (SudoRequiredError, SudoPasswordError):
        raise
    except Exception as exc:
        logger.error(f"Privileged execution error: {exc}")
        raise AppError(
            f"Failed to execute privileged command: {exc}",
            status_code=500,
            error_code="COMMAND_EXECUTION_ERROR",
        ) from exc


CommandExecutionError = CmdExecError
is_passwordless_sudo_available = check_passwordless_sudo
run_privileged_command_async = run_privileged_async


__all__ = [
    "CmdExecError",
    "CommandExecutionError",
    "SudoAuthenticationRequiredError",
    "SudoInvalidPasswordError",
    "SudoPasswordError",
    "SudoRequiredError",
    "check_passwordless_sudo",
    "is_passwordless_sudo_available",
    "run_command_async",
    "run_privileged_async",
    "run_privileged_command_async",
    "verify_sudo_password",
]
