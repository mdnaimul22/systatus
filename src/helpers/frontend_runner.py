"""
Frontend process orchestrator.
Manages the Next.js frontend lifecycle concurrently with the FastAPI backend.
"""
import os
import signal
import subprocess
from typing import Optional
from urllib.parse import urlparse

from src.config import Settings, setup_logger, exists, get_abs_path
from src.helpers.exceptions import ValidationError
from src.helpers.port_utils import kill_pid

logger = setup_logger(Settings.LOG_DIR / "helper.log", name="app.helpers.frontend")

_frontend_proc: Optional[subprocess.Popen] = None


def get_frontend_port() -> int:
    """Returns the explicit port declared in Settings.FRONTEND_URL."""
    url = Settings.FRONTEND_URL.strip()
    try:
        parsed = urlparse(url)
        port = parsed.port
    except ValueError as exc:
        raise ValidationError(f"Invalid FRONTEND_URL '{url}': {exc}") from exc

    if not parsed.scheme or not parsed.hostname:
        raise ValidationError(f"Invalid FRONTEND_URL '{url}': missing scheme or host")
    if port is None:
        raise ValidationError(f"FRONTEND_URL must declare an explicit port: '{url}'")
    return port


def ensure_production_build() -> bool:
    """Builds the Next.js bundle when a valid production build is absent."""
    build_id = get_abs_path("web", ".next", "BUILD_ID")
    if exists(build_id):
        return True

    logger.info("Next.js production build missing in web/.next. Running 'npm run build'...")
    result = subprocess.run(
        ["npm", "run", "build"],
        cwd=get_abs_path("web"),
        capture_output=False
    )
    if result.returncode != 0:
        logger.error(f"Next.js build failed with exit code {result.returncode}")
        return False
    if not exists(build_id):
        logger.error("Next.js build finished but web/.next/BUILD_ID is missing")
        return False
    logger.info("Next.js production build completed successfully")
    return True


def start_frontend() -> Optional[subprocess.Popen]:
    """
    Launches Next.js frontend process in development or production mode
    based on Settings.ENV.
    """
    global _frontend_proc
    web_abs_path = get_abs_path("web")
    port = get_frontend_port()
    is_prod = Settings.is_production
    mode = "production" if is_prod else "development"

    if is_prod and not ensure_production_build():
        logger.error("Aborting frontend start: production build unavailable")
        return None

    # Free the frontend port from any orphaned processes
    kill_pid(port)

    logger.info(f"Starting Next.js frontend in {mode} mode on port {port}...")

    if is_prod:
        cmd = ["npm", "run", "start", "--", "-p", str(port)]
    else:
        cmd = ["npm", "run", "dev", "--", "-p", str(port)]

    try:
        _frontend_proc = subprocess.Popen(
            cmd,
            cwd=web_abs_path,
            # Use process group so terminating kills all child node workers
            preexec_fn=os.setsid if hasattr(os, "setsid") else None
        )
        return _frontend_proc
    except Exception as e:
        logger.error(f"Failed to start frontend process: {e}")
        return None


def stop_frontend():
    """Cleanly terminates the frontend process group and frees the port."""
    global _frontend_proc
    if _frontend_proc and _frontend_proc.poll() is None:
        logger.info("Shutting down frontend process group...")
        try:
            if hasattr(os, "killpg") and hasattr(os, "getpgid"):
                os.killpg(os.getpgid(_frontend_proc.pid), signal.SIGTERM)
            else:
                _frontend_proc.terminate()

            _frontend_proc.wait(timeout=3)
        except Exception as e:
            logger.debug(f"SIGTERM error during frontend shutdown: {e}")
            try:
                if hasattr(os, "killpg") and hasattr(os, "getpgid"):
                    os.killpg(os.getpgid(_frontend_proc.pid), signal.SIGKILL)
                else:
                    _frontend_proc.kill()
            except Exception as kill_err:
                logger.debug(f"SIGKILL notice during frontend shutdown: {kill_err}")
        finally:
            _frontend_proc = None
            port = get_frontend_port()
            kill_pid(port)
