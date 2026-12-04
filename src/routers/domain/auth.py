from __future__ import annotations
from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession
from src.apps.auth import Principal, get_current_user
from src.db import get_session
from src.helpers import RateLimiter
from src.schema.auth import UserProfileResponse
from src.schema.domain.systatus import (
    AdminLoginRequest,
    AdminTokenResponse,
    SudoStatusResponse,
    SudoVerifyRequest,
    SudoVerifyResponse,
)
from src.services.apps import auth as app_auth
from src.services.domain import auth as domain_auth

router = APIRouter(prefix="/api/auth", tags=["auth"])
_login_limiter = RateLimiter(max_calls=5, window_seconds=60)


@router.post("/login", response_model=AdminTokenResponse)
async def login(
    body: AdminLoginRequest,
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_session),
) -> AdminTokenResponse:
    _login_limiter.check(request)
    response.headers["Cache-Control"] = "no-store"
    return await domain_auth.login_with_credentials(body.username, body.password, session)


@router.get("/me", response_model=UserProfileResponse)
async def me(
    response: Response,
    user: Principal = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> UserProfileResponse:
    response.headers["Cache-Control"] = "no-store"
    profile = await app_auth.get_user_profile(user, session)
    return UserProfileResponse(**profile)


@router.get("/sudo-status", response_model=SudoStatusResponse)
async def get_sudo_status(
    _user: Principal = Depends(get_current_user),
) -> SudoStatusResponse:
    nopasswd = await domain_auth.get_sudo_status()
    return SudoStatusResponse(nopasswd=nopasswd)


@router.post("/sudo-verify", response_model=SudoVerifyResponse)
async def verify_sudo(
    payload: SudoVerifyRequest,
    _user: Principal = Depends(get_current_user),
) -> SudoVerifyResponse:
    await domain_auth.confirm_sudo_password(payload.sudo_password)
    return SudoVerifyResponse(valid=True, message="Sudo authentication confirmed")
