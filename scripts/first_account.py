"""Provision a workspace and its first account in the private database. Log no account data."""
import json
import os
import sys
from ipaddress import ip_address, ip_network

from sqlalchemy import select, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from invoices.persistence.database import database_engine
from invoices.persistence.models import Tenant, User
from invoices.services.sessions import hasher


class AccountConflict(RuntimeError):
    """Fixed diagnostics safe for job logs."""


def account(payload):
    data = json.loads(payload)
    tenant, username, encoded = data["tenant"], data["username"], data["hash"]
    if any(not isinstance(s, str) or not 1 <= len(s) <= 128 or s.strip() != s
           or not s.isprintable() for s in (tenant, username)):
        raise ValueError("Invalid account details")
    if not encoded.startswith("$argon2id$") or hasher.check_needs_rehash(encoded):
        raise ValueError("Unexpected password hash")
    return tenant, username, encoded


def insert_first(db, payload):
    _insert(db, payload, initial=True)


def insert_tenant(db, payload):
    _insert(db, payload, initial=False)


def _insert(db, payload, *, initial):
    tenant, username, encoded = account(payload)
    db.execute(text("LOCK TABLE tenants, users IN SHARE ROW EXCLUSIVE MODE"))
    # Serialize the name check as tenant names have no unique database constraint.
    if initial:
        if db.scalar(select(Tenant.id).limit(1)) or db.scalar(select(User.id).limit(1)):
            raise AccountConflict("Workspace already exists")
    else:
        if not db.scalar(select(User.id).limit(1)):
            raise AccountConflict("First account required")
        if db.scalar(select(Tenant.id).where(Tenant.name == tenant).limit(1)):
            raise AccountConflict("Workspace name already exists")
        if db.scalar(select(User.id).where(User.username == username)):
            raise AccountConflict("Username already exists")
    workspace = Tenant(name=tenant)
    db.add(workspace)
    db.flush()
    db.add(User(tenant_id=workspace.id, username=username, password_hash=encoded))
    db.flush()


def main():
    stage = "target"
    try:
        url = make_url(os.environ["DATABASE_URL"])
        if (url.drivername != "postgresql+psycopg" or url.username != "invoice_migrator"
                or url.database != "invoices" or url.port != 5432 or not url.password
                or url.query != {"sslmode": "require"}
                or ip_address(url.host) not in ip_network("10.80.1.0/24")):
            raise ValueError
        stage = "connect"
        with Session(database_engine()) as db, db.begin():
            if not db.scalar(text("SELECT current_user='invoice_migrator' AND current_database()='invoices'")):
                raise ValueError
            stage = "create"
            if sys.argv[1:] == ["create-tenant"]:
                insert_tenant(db, os.environ["NEW_TENANT"])
            elif not sys.argv[1:]:
                insert_first(db, os.environ["FIRST_ACCOUNT"])
            else:
                raise ValueError
        print("Workspace and account committed.")
    except AccountConflict as error:
        sys.exit(str(error))
    except Exception:
        sys.exit(f"Account setup stopped during {stage}. Check execution before retrying.")


if __name__ == "__main__":
    main()
