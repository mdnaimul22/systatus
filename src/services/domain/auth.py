from __future__ import annotations
import hmac
from typing import Optional
from sqlalchemy.ext.asyncio import AsyncSession
from src.apps.auth import (
    create_token,
    hash_password,
    invalidate_user_cache,
)
from src.config import Settings, setup_logger
from src.db import IdentityRepository, User, UserRepository
from src.helpers import AuthenticationError
from src.helpers.domain.subprocess import (
    SudoPasswordError,
    check_passwordless_sudo,
    verify_sudo_password,
)
from src.schema.domain.systatus import AdminTokenResponse
from src.services.apps import auth as app_auth

logger = setup_logger(Settings.LOG_DIR / "service.log", name="services.domain.auth")


def _admin_scopes(tier: str) -> tuple[str, ...]:
    return ("admin",) if tier == "admin" else ()


async def _cache_user_for_guards(user: User) -> None:
    try:
        await invalidate_user_cache(str(user.id))
    except Exception as exc:
        logger.debug(f"Auth cache invalidation skipped for {user.id}: {exc}")


async def sync_env_admin(session: AsyncSession) -> Optional[User]:
    admin_user = (Settings.AUTH_USERNAME or "").strip()
    admin_pass = (Settings.AUTH_PASSWORD or "").strip()
    if not admin_user or not admin_pass:
        return None
    admin_email = (Settings.AUTH_EMAIL or f"{admin_user}@systatus.local").strip().lower()
    admin_name = (Settings.AUTH_NAME or admin_user.capitalize()).strip()
    pw_hash = hash_password(admin_pass) if len(admin_pass) >= 6 else None

    user_repo = UserRepository(session)
    ident_repo = IdentityRepository(session)
    user = await user_repo.find_by_email(admin_email)
    if user is None:
        user = User(email=admin_email, name=admin_name, tier="admin", status="active")
        session.add(user)
        await session.flush()
    else:
        user.name = admin_name
        user.tier = "admin"
        user.status = "active"

    if pw_hash is not None:
        identity = await ident_repo.find_for_user(user.id, "local")
        if identity is None:
            user_repo_upsert = user_repo.upsert_oauth_user(
                provider="local",
                subject=admin_email,
                email=admin_email,
                name=admin_name,
                access_token_enc=pw_hash,
            )
            user, _ = await user_repo_upsert
            user.tier = "admin"
        else:
            identity.access_token_enc = pw_hash

    await session.commit()
    await session.refresh(user)
    await _cache_user_for_guards(user)
    logger.info(f"Admin user '{admin_user}' synchronized with systatus config")
    return user


async def _issue_admin_bundle(user: User) -> AdminTokenResponse:
    await _cache_user_for_guards(user)
    scopes = _admin_scopes(user.tier)
    access_ttl = Settings.JWT_EXPIRY_HOURS * 3600
    refresh_ttl = Settings.JWT_EXPIRY_HOURS * 3600 * 4
    access_tok = create_token(
        user.id,
        tier=user.tier,
        expires_in_seconds=access_ttl,
        scopes=scopes,
    )
    refresh_tok = create_token(
        user.id,
        tier=user.tier,
        expires_in_seconds=refresh_ttl,
        token_type="refresh",
        scopes=scopes,
    )
    return AdminTokenResponse(
        token=access_tok,
        access_token=access_tok,
        refresh_token=refresh_tok,
        user_id=user.id,
        name=user.name,
        email=user.email,
        tier=user.tier,
    )


async def login_with_credentials(
    identifier: str,
    password: str,
    session: AsyncSession,
) -> AdminTokenResponse:
    clean_id = identifier.strip().lower()
    env_user = (Settings.AUTH_USERNAME or "").strip().lower()
    env_email = (Settings.AUTH_EMAIL or "").strip().lower()
    env_pass = Settings.AUTH_PASSWORD or ""

    if env_user and clean_id in (env_user, env_email):
        if hmac.compare_digest(password, env_pass):
            admin = await sync_env_admin(session)
            if admin is not None:
                logger.info(f"Admin logged in via systatus credentials: {admin.email}")
                return await _issue_admin_bundle(admin)
        raise AuthenticationError("Invalid username or password")

    bundle = await app_auth.login(clean_id, password, session)
    user = await UserRepository(session).get(bundle["user_id"])
    if user is not None:
        await _cache_user_for_guards(user)
    return AdminTokenResponse(
        token=bundle["token"],
        access_token=bundle["access_token"],
        refresh_token=bundle["refresh_token"],
        user_id=bundle["user_id"],
        name=bundle["name"],
        email=bundle["email"],
        tier=bundle["tier"],
    )


async def get_sudo_status() -> bool:
    return await check_passwordless_sudo()


async def confirm_sudo_password(sudo_password: str) -> bool:
    valid = await verify_sudo_password(sudo_password)
    if not valid:
        raise SudoPasswordError()
    return True


__all__ = [
    "confirm_sudo_password",
    "get_sudo_status",
    "login_with_credentials",
    "sync_env_admin",
]
