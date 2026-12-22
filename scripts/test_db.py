"""Run migrations and repository tests only inside a private, temporary PostgreSQL cluster."""
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


def main():
    # Keep the local socket path short enough for macOS. Ignore inherited database settings.
    with TemporaryDirectory(prefix="invoice-", dir="/tmp") as folder:
        data = Path(folder) / "data"
        env = {k: v for k, v in os.environ.items() if not k.startswith("PG")}
        env["DATABASE_URL"] = f"postgresql+psycopg://tester@/postgres?host={folder}"
        env["INVOICE_TEST_CLUSTER"] = folder

        def run(*args):
            subprocess.run(args, env=env, check=True)

        run("initdb", "-D", data, "-U", "tester", "--auth-local=trust", "--auth-host=reject",
            "--locale=C", "--encoding=UTF8", "--no-sync")
        run("pg_ctl", "-D", data, "-l", Path(folder) / "postgres.log", "-w", "start",
            "-o", f"-c listen_addresses='' -k {folder}")
        try:
            migrate = [sys.executable, "-m", "alembic", "-c", "backend/alembic.ini"]
            run(*migrate, "upgrade", "head")
            run(*migrate, "check")
            run(sys.executable, "-m", "unittest", "discover", "-s", "backend/integration_tests", "-v")
            run(*migrate, "downgrade", "base")
            run(*migrate, "upgrade", "head")
            print("PostgreSQL migration round trip passed.")
        finally:
            run("pg_ctl", "-D", data, "-m", "fast", "-w", "stop")


if __name__ == "__main__":
    main()
