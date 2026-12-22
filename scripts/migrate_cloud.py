"""Apply the image's Alembic migrations and reconcile runtime grants inside the VPC."""

import os
import sys
from ipaddress import ip_address, ip_network

from alembic import command
from alembic.config import Config
from sqlalchemy.engine import make_url

from invoices.persistence.database import database_engine

ACCESS = {
    "tenants": {"SELECT"},
    "users": {"SELECT"},
    "sessions": {"SELECT", "INSERT", "DELETE"},
    "invoices": {"SELECT", "INSERT"},
    "invoice_originals": {"SELECT", "INSERT"},
    "extraction_attempts": {"SELECT", "INSERT"},
    "upload_requests": {"SELECT", "INSERT", "UPDATE"},
    "alembic_version": set(),
}


def check_target(value):
    url = make_url(value)
    if (url.drivername != "postgresql+psycopg" or url.username != "invoice_migrator"
            or url.database != "invoices" or url.port != 5432 or not url.password
            or url.query != {"sslmode": "require"}
            or ip_address(url.host) not in ip_network("10.80.1.0/24")):
        raise ValueError("Unexpected migration target")


def grant_access(conn):
    # Identifiers and privileges are constants from the application schema.
    conn.exec_driver_sql("GRANT USAGE ON SCHEMA public TO invoice_runtime")
    for table, allowed in ACCESS.items():
        conn.exec_driver_sql(f"REVOKE ALL ON TABLE public.{table} FROM invoice_runtime")
        if allowed:
            privileges = ", ".join(sorted(allowed))
            conn.exec_driver_sql(f"GRANT {privileges} ON TABLE public.{table} TO invoice_runtime")
        actual = set(conn.exec_driver_sql("""
            SELECT privilege FROM unnest(ARRAY['SELECT','INSERT','UPDATE','DELETE',
                'TRUNCATE','REFERENCES','TRIGGER']) AS p(privilege)
            WHERE has_table_privilege('invoice_runtime', %s, privilege)
        """, (f"public.{table}",)).scalars())
        if actual != allowed:
            raise RuntimeError("Unexpected effective runtime permissions")


def main():
    engine = None
    stage = "validate"
    try:
        check_target(os.environ["DATABASE_URL"])
        engine = database_engine()
        # Hold a session lock while Alembic uses its own database connections.
        stage = "preflight"
        with engine.connect() as conn:
            if not conn.exec_driver_sql("""
                SELECT current_user = 'invoice_migrator' AND current_database() = 'invoices'
                    AND NOT has_schema_privilege('invoice_runtime','public','CREATE')
                    AND pg_try_advisory_lock(48815012)
            """).scalar_one():
                raise RuntimeError("Database identity, privileges or migration lock unexpected")
            conn.commit()
            config = Config("alembic.ini")
            stage = "upgrade"
            command.upgrade(config, "head")
            stage = "schema-check"
            command.check(config)
            stage = "runtime-grants"
            with conn.begin():
                grant_access(conn)
        print("Alembic upgrade, schema check and runtime grants passed.")
    except Exception as error:
        state = getattr(getattr(error, "orig", None), "sqlstate", None)
        sys.exit(f"Migration stopped during {stage}. SQLSTATE {state or 'unavailable'}.")
    finally:
        if engine is not None:
            engine.dispose()


if __name__ == "__main__":
    main()
