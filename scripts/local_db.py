"""Generate local-only development settings once. Never rotate existing credentials."""
from pathlib import Path
import os
import secrets


def main():
    target = Path(".env.db")
    port = int(os.getenv("INVOICE_DB_PORT", "55432"))
    if not 1 <= port <= 65535:
        raise SystemExit("INVOICE_DB_PORT must be between 1 and 65535")
    try:
        fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        return
    password = secrets.token_urlsafe(32)
    with os.fdopen(fd, "w") as file:
        file.write(f"INVOICE_DB_PORT={port}\n")
        file.write(f"INVOICE_DB_PASSWORD={password}\n")
        file.write(f"DATABASE_URL=postgresql+psycopg://invoice:{password}@127.0.0.1:{port}/invoice\n")
    print("Created local database settings in .env.db")


if __name__ == "__main__":
    main()
