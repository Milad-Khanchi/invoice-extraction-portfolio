"""Explicit connection configuration. Importing the CLI never opens a database."""
import os

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine, make_url


def database_engine() -> Engine:
    url = os.environ.get("DATABASE_URL")
    if not url:
        raise RuntimeError("Set DATABASE_URL to a PostgreSQL database")
    parsed = make_url(url)
    if parsed.get_backend_name() != "postgresql":
        raise ValueError("PostgreSQL is required")
    return create_engine(parsed.set(drivername="postgresql+psycopg"),
                         pool_pre_ping=True, hide_parameters=True,
                         connect_args={"options": "-c timezone=UTC", "connect_timeout": 5})
