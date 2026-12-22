"""Demo authentication. Only token digests and password hashes enter PostgreSQL."""
from dataclasses import dataclass
from datetime import timedelta
from functools import lru_cache
from hashlib import sha256
from secrets import token_urlsafe
from uuid import UUID

from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerificationError
from sqlalchemy import Engine, delete, func, select
from sqlalchemy.orm import Session

from ..persistence.models import LoginSession, Tenant, User

MIN_PASSWORD_LENGTH = 6
MAX_PASSWORD_LENGTH = 256
TTL = timedelta(hours=8)
hasher = PasswordHasher(type=Type.ID)


@dataclass(frozen=True)
class Identity:
    user_id: UUID
    username: str
    tenant_id: UUID
    tenant_name: str


def digest(token: str) -> bytes:
    return sha256(token.encode()).digest()


@lru_cache(maxsize=1)
def _dummy_hash():
    return hasher.hash(token_urlsafe(32))


def provision(engine: Engine, tenant: str, username: str, password: str):
    """Create a new local workspace and its first account in one transaction."""
    if not tenant.strip() or not 1 <= len(username.strip()) <= 128:
        raise ValueError("Provide a workspace and a username of 1–128 characters.")
    if not MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH:
        raise ValueError(f"Password must be {MIN_PASSWORD_LENGTH}–{MAX_PASSWORD_LENGTH} characters.")
    encoded = hasher.hash(password)
    with Session(engine) as db, db.begin():
        workspace = Tenant(name=tenant.strip())
        db.add(workspace)
        db.flush()
        db.add(User(tenant_id=workspace.id, username=username.strip(), password_hash=encoded))


def login(engine: Engine, username: str, password: str, previous: str | None):
    fallback = _dummy_hash()
    with Session(engine) as db:
        row = db.execute(select(User.id, User.username, User.tenant_id, Tenant.name, User.password_hash)
                         .join(Tenant).where(User.username == username.strip())).one_or_none()
    try:
        hasher.verify(row.password_hash if row else fallback, password)
    except (InvalidHashError, VerificationError):
        return None
    if not row:
        return None
    token = token_urlsafe(32)
    with Session(engine) as db, db.begin():
        if previous:
            db.execute(delete(LoginSession).where(LoginSession.token_digest == digest(previous)))
        db.execute(delete(LoginSession).where(LoginSession.user_id == row.id,
                                              LoginSession.expires_at <= func.now()))
        db.add(LoginSession(token_digest=digest(token), user_id=row.id, expires_at=func.now() + TTL))
    return Identity(row.id, row.username, row.tenant_id, row.name), token


def resolve(engine: Engine, token: str) -> Identity | None:
    with Session(engine) as db:
        row = db.execute(
            select(User.id, User.username, User.tenant_id, Tenant.name)
            .select_from(LoginSession).join(User).join(Tenant)
            .where(LoginSession.token_digest == digest(token), LoginSession.expires_at > func.now())
        ).one_or_none()
        return Identity(*row) if row else None


def logout(engine: Engine, token: str):
    with Session(engine) as db, db.begin():
        db.execute(delete(LoginSession).where(LoginSession.token_digest == digest(token)))
