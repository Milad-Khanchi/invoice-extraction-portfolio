"""Provision a demo workspace without accepting passwords on the command line."""
from getpass import getpass
import sys

from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from .persistence.database import database_engine
from .services.sessions import MAX_PASSWORD_LENGTH, MIN_PASSWORD_LENGTH, provision


def main():
    if not sys.stdin.isatty():
        raise SystemExit("Use an interactive terminal.")
    tenant = input("New workspace name: ")
    username = input("Username: ")
    password = getpass(f"Password ({MIN_PASSWORD_LENGTH}–{MAX_PASSWORD_LENGTH} characters): ")
    if password != getpass("Confirm password: "):
        raise SystemExit("Passwords do not match.")
    engine = database_engine()
    try:
        provision(engine, tenant, username, password)
    except IntegrityError:
        raise SystemExit("Account creation failed. Choose a unique username.") from None
    except SQLAlchemyError:
        raise SystemExit("Check database connectivity and migrations.") from None
    except ValueError as exc:
        raise SystemExit(str(exc)) from None
    finally:
        engine.dispose()
    print("Workspace and account created.")


if __name__ == "__main__":
    main()
