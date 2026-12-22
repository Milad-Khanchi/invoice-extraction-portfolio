# PostgreSQL storage

The [repository](../src/invoices/persistence/repository.py) stores invoice results, ordered attempts and upload claims. The CLI and stateless extraction API still run without a database. The saved-upload endpoint requires a trusted repository scope. In saved mode the server derives that scope from a verified session. See [account setup](../../README.md#run-with-docker-compose).

## Start a development database

Install Docker with Compose and run these commands from the repository root.

```sh
make setup
make db-up
make db-migrate
make db-check
```

The [Compose service](../../infra/local/compose.yaml) runs PostgreSQL 16 on `127.0.0.1:55432`. The first start generates credentials in the ignored root `.env.db` with owner-only permissions. Keep this file with the local volume. Recreating the file does not change an existing database password.

`make db-migrate` applies pending revisions. `make db-check` prints the current revision and compares the schema with SQLAlchemy metadata. An exported `DATABASE_URL` takes precedence over the local file. Check your target before migrating. Use `make db-down` to stop the service and retain its volume.

Revision `0002_originals` adds file metadata without changing older invoices. Back up original files separately. Downgrading drops file references and leaves the objects in storage.

## Run isolated tests

Install PostgreSQL tools with `initdb` and `pg_ctl` on PATH. Run `make test-db` as a regular user on macOS or Linux. The runner creates a temporary cluster with a private Unix socket, overrides any application connection URL and removes the cluster after shutdown. Docker and the model API are unnecessary.

The suite exercises upgrade, schema comparison, tenant isolation, duplicate claims, expired leases, atomic rollback, score snapshots and stable pagination. It also submits a public benchmark PDF through FastAPI with mocked model responses, covering replay, retry and timeout behavior. It then downgrades to base and upgrades again. Run this separately from `make check`.

## Change the schema

1. Update [models.py](../src/invoices/persistence/models.py).
2. Start from a migrated development database. Generate a new revision from the repository root.

   ```sh
   uv run --no-active --project backend --locked --env-file .env.db \
     alembic -c backend/alembic.ini revision --autogenerate -m "Describe the change"
   ```

3. Review both directions under `versions/`. Keep previously shipped revisions unchanged.
4. Run `make test-db`, then `make db-migrate` and `make db-check` on the development database.

The initial downgrade drops the six tables and their data. Use a disposable cluster for round-trip checks.
