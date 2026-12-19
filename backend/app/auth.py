from __future__ import annotations

import hashlib
import hmac
import logging
import secrets
import threading
import time
from dataclasses import dataclass

import bcrypt
from fastapi import HTTPException, Request, Response

from app.config import Settings, get_settings

logger = logging.getLogger(__name__)

SESSION_COOKIE = "abda_session"
CSRF_COOKIE = "abda_csrf"
CSRF_HEADER = "x-csrf-token"
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
PUBLIC_PATHS = {
    ("GET", "/api/v1/health"),
    ("GET", "/api/v1/auth/csrf"),
    ("POST", "/api/v1/auth/login"),
}
PLACEHOLDER_VALUES = {
    "",
    "changeme",
    "change_me",
    "change_me_to_a_strong_password",
    "change_me_to_a_random_secret",
}


class AuthConfigurationError(RuntimeError):
    pass


@dataclass
class SessionRecord:
    session_id: str
    username: str
    expires_at: float


_lock = threading.Lock()
_password_hash: bytes | None = None
_sessions: dict[str, SessionRecord] = {}
_failures: dict[str, list[float]] = {}
_locked_until: dict[str, float] = {}


def reset_auth_state() -> None:
    global _password_hash
    with _lock:
        _password_hash = None
        _sessions.clear()
        _failures.clear()
        _locked_until.clear()


def _normalize(value: str) -> str:
    return value.strip()


def validate_auth_configuration(settings: Settings | None = None) -> None:
    settings = settings or get_settings()
    missing = [
        name
        for name, value in (
            ("ADMIN_USERNAME", settings.admin_username),
            ("ADMIN_PASSWORD", settings.admin_password),
            ("AUTH_SECRET_KEY", settings.auth_secret_key),
        )
        if not _normalize(value)
    ]
    if missing:
        raise AuthConfigurationError(
            "Admin authentication is not configured. Missing: "
            + ", ".join(missing)
            + ". Set these values in the environment; the application will not fall back to default credentials."
        )
    if settings.app_env.lower() in {"production", "prod"}:
        if _normalize(settings.admin_password).lower() in PLACEHOLDER_VALUES:
            raise AuthConfigurationError("ADMIN_PASSWORD must be replaced with a strong password in production.")
        if _normalize(settings.auth_secret_key).lower() in PLACEHOLDER_VALUES or len(settings.auth_secret_key) < 32:
            raise AuthConfigurationError("AUTH_SECRET_KEY must be a random secret of at least 32 characters in production.")
    if len(settings.auth_secret_key) < 16:
        raise AuthConfigurationError("AUTH_SECRET_KEY must be at least 16 characters.")


def initialize_auth(settings: Settings | None = None) -> None:
    global _password_hash
    settings = settings or get_settings()
    validate_auth_configuration(settings)
    hashed = bcrypt.hashpw(settings.admin_password.encode("utf-8"), bcrypt.gensalt())
    with _lock:
        _password_hash = hashed
    logger.info("Admin authentication initialized for the configured administrator account.")


def _ensure_initialized() -> None:
    if _password_hash is None:
        initialize_auth()


def _sign(payload: str, secret: str) -> str:
    return hmac.new(secret.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).hexdigest()


def create_session_token(session_id: str, expires_at: float, secret: str) -> str:
    payload = f"{session_id}.{int(expires_at)}"
    return f"{payload}.{_sign(payload, secret)}"


def parse_session_token(token: str, secret: str) -> tuple[str, int] | None:
    try:
        session_id, expires_raw, signature = token.split(".", 2)
        payload = f"{session_id}.{expires_raw}"
        if not hmac.compare_digest(signature, _sign(payload, secret)):
            return None
        return session_id, int(expires_raw)
    except ValueError:
        return None


def _client_key(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def _is_locked(client_key: str, now: float) -> bool:
    until = _locked_until.get(client_key, 0)
    return until > now


def _register_failure(client_key: str, settings: Settings, now: float) -> None:
    window_start = now - settings.login_lockout_seconds
    attempts = [stamp for stamp in _failures.get(client_key, []) if stamp >= window_start]
    attempts.append(now)
    _failures[client_key] = attempts
    if len(attempts) >= settings.login_max_attempts:
        _locked_until[client_key] = now + settings.login_lockout_seconds


def _clear_failures(client_key: str) -> None:
    _failures.pop(client_key, None)
    _locked_until.pop(client_key, None)


def issue_csrf_token() -> str:
    return secrets.token_urlsafe(32)


def set_csrf_cookie(response: Response, token: str, settings: Settings | None = None) -> None:
    settings = settings or get_settings()
    response.set_cookie(
        CSRF_COOKIE,
        token,
        httponly=False,
        secure=settings.cookie_secure,
        samesite="lax",
        max_age=settings.session_ttl_seconds,
        path="/",
    )


def set_session_cookie(response: Response, token: str, settings: Settings | None = None) -> None:
    settings = settings or get_settings()
    response.set_cookie(
        SESSION_COOKIE,
        token,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        max_age=settings.session_ttl_seconds,
        path="/",
    )


def clear_auth_cookies(response: Response, settings: Settings | None = None) -> None:
    settings = settings or get_settings()
    response.delete_cookie(SESSION_COOKIE, path="/", secure=settings.cookie_secure, samesite="lax")
    response.delete_cookie(CSRF_COOKIE, path="/", secure=settings.cookie_secure, samesite="lax")


def login(request: Request, username: str, password: str) -> tuple[str, str, str]:
    _ensure_initialized()
    settings = get_settings()
    now = time.time()
    client_key = _client_key(request)
    with _lock:
        if _is_locked(client_key, now):
            raise HTTPException(status_code=429, detail="Too many failed sign-in attempts. Try again later.")
        username_ok = hmac.compare_digest(username.strip(), settings.admin_username.strip())
        password_ok = bool(_password_hash) and bcrypt.checkpw(password.encode("utf-8"), _password_hash)
        if not username_ok or not password_ok:
            _register_failure(client_key, settings, now)
            raise HTTPException(status_code=401, detail="Invalid username or password.")
        _clear_failures(client_key)
        session_id = secrets.token_urlsafe(24)
        expires_at = now + settings.session_ttl_seconds
        _sessions[session_id] = SessionRecord(session_id=session_id, username=settings.admin_username, expires_at=expires_at)
    token = create_session_token(session_id, expires_at, settings.auth_secret_key)
    csrf = issue_csrf_token()
    return token, csrf, settings.admin_username


def logout(request: Request) -> None:
    settings = get_settings()
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        return
    parsed = parse_session_token(token, settings.auth_secret_key)
    if not parsed:
        return
    session_id, _expires = parsed
    with _lock:
        _sessions.pop(session_id, None)


def current_session(request: Request) -> SessionRecord | None:
    settings = get_settings()
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        return None
    parsed = parse_session_token(token, settings.auth_secret_key)
    if not parsed:
        return None
    session_id, expires_at = parsed
    now = time.time()
    if expires_at < now:
        with _lock:
            _sessions.pop(session_id, None)
        return None
    with _lock:
        record = _sessions.get(session_id)
        if record is None or record.expires_at < now:
            _sessions.pop(session_id, None)
            return None
        return record


def require_session(request: Request) -> SessionRecord:
    record = current_session(request)
    if record is None:
        raise HTTPException(status_code=401, detail="Authentication required.")
    return record


def csrf_valid(request: Request) -> bool:
    cookie_token = request.cookies.get(CSRF_COOKIE) or ""
    header_token = request.headers.get(CSRF_HEADER) or ""
    if not cookie_token or not header_token:
        return False
    return hmac.compare_digest(cookie_token, header_token)


def enforce_request_auth(request: Request) -> None:
    path = request.url.path
    method = request.method.upper()
    if method == "OPTIONS" or not path.startswith("/api/v1"):
        return
    if (method, path) in PUBLIC_PATHS:
        if method == "POST" and path == "/api/v1/auth/login" and not csrf_valid(request):
            raise HTTPException(status_code=403, detail="CSRF validation failed.")
        return
    require_session(request)
    if method not in SAFE_METHODS and not csrf_valid(request):
        raise HTTPException(status_code=403, detail="CSRF validation failed.")


def expire_session_for_tests(session_id: str) -> None:
    with _lock:
        record = _sessions.get(session_id)
        if record:
            record.expires_at = time.time() - 1
