"""One-shot Cloud Run job. No passwords, connection strings or SQL errors in logs."""

import os
import re
import sys
from ipaddress import ip_address, ip_network

import psycopg
from psycopg import sql
from sqlalchemy.engine import make_url


def credentials(env):
    users = {}
    hosts = set()
    for name, user in (("DATABASE_URL", "invoice_runtime"),
                       ("MIGRATION_DATABASE_URL", "invoice_migrator")):
        url = make_url(env[name])
        if (url.drivername != "postgresql+psycopg" or url.username != user
                or url.database != "invoices" or url.port != 5432
                or url.query != {"sslmode": "require"}
                or ip_address(url.host) not in ip_network("10.80.1.0/24")):
            raise ValueError("Invalid private database destination")
        hosts.add(url.host)
        users[user] = url.password
    passwords = [*users.values(), env["SQL_BOOTSTRAP_PASSWORD"]]
    if (len(hosts) != 1 or len(set(passwords)) != 3
            or not all(re.fullmatch(r"[A-Za-z0-9_-]{48}", p or "") for p in passwords)):
        raise ValueError("Invalid setup credentials")
    return hosts.pop(), users


def initialize(conn, users):
    # Create both logins atomically. Never change passwords on pre-existing roles.
    with conn.transaction():
        if conn.execute("SELECT 1 FROM pg_database WHERE datname = 'invoices'").fetchone():
            raise RuntimeError("Database already exists")
        for role, password in users.items():
            verifier = conn.pgconn.encrypt_password(password.encode(), role.encode(), b"scram-sha-256")
            conn.execute(sql.SQL("CREATE ROLE {} LOGIN NOCREATEDB NOCREATEROLE PASSWORD {}").format(
                sql.Identifier(role), sql.Literal(verifier.decode())))
        conn.execute("GRANT invoice_migrator TO invoice_bootstrap WITH SET TRUE")
    # PostgreSQL requires CREATE DATABASE outside a transaction.
    conn.execute("CREATE DATABASE invoices OWNER invoice_migrator")
    conn.execute("SET ROLE invoice_migrator")
    try:
        with conn.transaction():
            conn.execute("REVOKE ALL ON DATABASE invoices FROM PUBLIC")
            conn.execute("GRANT CONNECT ON DATABASE invoices TO invoice_runtime")
    finally:
        conn.execute("RESET ROLE")


def main():
    stage = "validate"
    try:
        host, users = credentials(os.environ)
        options = dict(host=host, port=5432, sslmode="require", connect_timeout=15, autocommit=True)
        stage = "connect"
        with psycopg.connect(**options, dbname="postgres", user="invoice_bootstrap",
                             password=os.environ["SQL_BOOTSTRAP_PASSWORD"]) as conn:
            stage = "initialize"
            initialize(conn, users)
        for role, password in users.items():
            stage = f"verify-{role}"
            with psycopg.connect(**options, dbname="invoices", user=role, password=password) as conn:
                result = conn.execute("""
                    SELECT current_user, rolcreatedb, rolcreaterole, rolsuper,
                           pg_has_role(current_user, 'cloudsqlsuperuser', 'MEMBER'),
                           has_schema_privilege('public', 'CREATE')
                    FROM pg_roles WHERE rolname = current_user
                """).fetchone()
                if result != (role, False, False, False, False, role == "invoice_migrator"):
                    raise RuntimeError("Unexpected privileges")
        print("Invoice database created. Both logins and schema privileges verified.")
    except Exception as error:
        state = error.sqlstate if isinstance(error, psycopg.Error) else None
        sys.exit(f"Database setup stopped during {stage}. SQLSTATE {state or 'unavailable'}.")


if __name__ == "__main__":
    main()
