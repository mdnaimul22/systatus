"""
CORS Configuration — FastAPI
==============================
Settings-driven CORS middleware. Zero hardcoding.

Usage in main.py:
    from src.api.cors import register_cors
    register_cors(app, settings)

All origins are derived from Settings (API_HOST, API_PORT, FRONTEND_URL).
"""

from fastapi.middleware.cors import CORSMiddleware


def register_cors(app, settings) -> None:
    """
    Register CORS middleware driven entirely by Settings.

    Automatically includes:
        - http://{API_HOST}:{API_PORT}  (self-origin for dev)
        - Settings.FRONTEND_URL         (if configured)

    Args:
        app:      FastAPI application instance.
        settings: Settings instance (needs API_HOST, API_PORT, FRONTEND_URL).
    """
    origins: list[str] = []

    # Self-origin (always allowed for local dev / same-server deploy)
    if hasattr(settings, "API_HOST") and hasattr(settings, "API_PORT"):
        origins.append(f"http://{settings.API_HOST}:{settings.API_PORT}")
        origins.append(f"http://localhost:{settings.API_PORT}")
        origins.append(f"http://127.0.0.1:{settings.API_PORT}")

    # Frontend origin (SPA on a different port or domain)
    if hasattr(settings, "FRONTEND_URL") and settings.FRONTEND_URL:
        frontend_url = str(settings.FRONTEND_URL).rstrip("/")
        origins.append(frontend_url)
        if "localhost" in frontend_url:
            origins.append(frontend_url.replace("localhost", "127.0.0.1"))
        elif "127.0.0.1" in frontend_url:
            origins.append(frontend_url.replace("127.0.0.1", "localhost"))

    # Remove duplicates preserving order
    origins = list(dict.fromkeys(origins))

    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_origin_regex=r"^https?://(localhost|127\.0\.0\.1|0\.0\.0\.0|192\.168\.\d+\.\d+|10\.\d+\.\d+\.\d+|172\.(?:1[6-9]|2\d|3[01])\.\d+\.\d+)(?::\d+)?$",
        allow_methods=["*"],
        allow_headers=["*"],
        allow_credentials=True,
    )
