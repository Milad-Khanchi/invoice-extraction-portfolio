"""Session endpoints and the trusted identity boundary for saved invoices."""
from collections import deque
from functools import lru_cache
import os
from threading import Lock
from time import monotonic

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, ConfigDict, Field, SecretStr
from sqlalchemy import Engine

from ..persistence.database import database_engine
from ..persistence.repository import InvoiceRepository, Scope
from ..services import sessions
from .service import Failure

router = APIRouter(prefix="/v1/session", tags=["Session"])
COOKIE = "invoice_session"
attempts = deque()
lock = Lock()


def saved_mode():
    return os.getenv("INVOICE_MODE", "local") == "saved"


@lru_cache(maxsize=1)
def engine() -> Engine:
    return database_engine()


def trusted_origin(request: Request):
    # Only the configured browser origin can mutate cookie-authenticated state.
    expected = os.getenv("APP_ORIGIN", "http://127.0.0.1:5173")
    if not expected or request.headers.getlist("origin") != [expected]:
        raise Failure(403, "invalid_origin", "Use the configured invoice app.")


def secure_cookie(request: Request):
    return request.url.scheme == "https" or os.getenv("APP_ORIGIN", "").startswith("https://")


class Credentials(BaseModel):
    model_config = ConfigDict(extra="forbid")
    username: str = Field(min_length=1, max_length=128)
    password: SecretStr = Field(min_length=1, max_length=sessions.MAX_PASSWORD_LENGTH)


def current_user(request: Request) -> sessions.Identity:
    token = request.cookies.get(COOKIE)
    user = sessions.resolve(engine(), token) if saved_mode() and token else None
    if user is None:
        raise Failure(401, "authentication_required", "Sign in to access stored invoices.")
    return user


def current_repository(request: Request) -> InvoiceRepository:
    user = current_user(request)
    if request.method != "GET":
        trusted_origin(request)
    return InvoiceRepository(engine(), Scope(user.tenant_id, user.user_id))


@router.get("")
def session(request: Request):
    if not saved_mode():
        return {"mode": "local", "user": None}
    return {"mode": "saved", "user": current_user(request)}


@router.post("")
def sign_in(request: Request, response: Response, credentials: Credentials):
    if not saved_mode():
        raise Failure(403, "local_mode", "Start the saved workspace to sign in.")
    trusted_origin(request)
    # A local single-worker limit bounds password verification work.
    with lock:
        now = monotonic()
        while attempts and now - attempts[0] >= 60:
            attempts.popleft()
        if len(attempts) >= 20:
            raise Failure(429, "login_limit", "Wait a minute before trying again.")
        attempts.append(now)
    result = sessions.login(engine(), credentials.username, credentials.password.get_secret_value(),
                            request.cookies.get(COOKIE))
    if result is None:
        raise Failure(401, "invalid_credentials", "Invalid username or password.")
    user, token = result
    response.set_cookie(COOKIE, token, max_age=int(sessions.TTL.total_seconds()), path="/v1",
                        httponly=True, samesite="strict", secure=secure_cookie(request))
    return {"mode": "saved", "user": user}


@router.delete("", status_code=204)
def sign_out(request: Request, response: Response):
    trusted_origin(request)
    token = request.cookies.get(COOKIE)
    if saved_mode() and token:
        sessions.logout(engine(), token)
    response.delete_cookie(COOKIE, path="/v1", httponly=True, samesite="strict",
                           secure=secure_cookie(request))
