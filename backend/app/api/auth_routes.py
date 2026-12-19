from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field

from app.auth import (
    clear_auth_cookies,
    current_session,
    issue_csrf_token,
    login,
    logout,
    set_csrf_cookie,
    set_session_cookie,
)
from app.config import get_settings

router = APIRouter(prefix="/api/v1/auth")


class LoginRequest(BaseModel):
    username: str = Field(default="", max_length=120)
    password: str = Field(default="", max_length=256)


@router.get("/csrf")
def csrf(response: Response) -> dict[str, str]:
    token = issue_csrf_token()
    set_csrf_cookie(response, token)
    return {"csrf_token": token}


@router.post("/login")
def login_admin(payload: LoginRequest, request: Request, response: Response) -> dict[str, str]:
    if not payload.username.strip() or not payload.password:
        raise HTTPException(status_code=400, detail="Username and password are required.")
    session_token, csrf_token, username = login(request, payload.username, payload.password)
    set_session_cookie(response, session_token)
    set_csrf_cookie(response, csrf_token)
    return {"username": username, "status": "authenticated"}


@router.post("/logout")
def logout_admin(request: Request, response: Response) -> dict[str, str]:
    logout(request)
    clear_auth_cookies(response)
    return {"status": "signed_out"}


@router.get("/me")
def me(request: Request) -> dict[str, str]:
    session = current_session(request)
    if session is None:
        raise HTTPException(status_code=401, detail="Authentication required.")
    return {"username": session.username}


@router.get("/status")
def platform_status() -> dict[str, object]:
    settings = get_settings()
    return {
        "app_name": settings.app_name,
        "app_env": settings.app_env,
        "mock_llm": settings.mock_llm,
        "extraction_mode": settings.extraction_mode,
        "analysis_mode": settings.analysis_mode,
        "azure_configured": not settings.missing_azure_fields(),
        "allowed_extensions": settings.allowed_extension_list,
        "max_upload_mb": settings.max_upload_mb,
    }
