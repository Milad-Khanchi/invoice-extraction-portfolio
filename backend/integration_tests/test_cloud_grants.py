"""Exercise the cloud grant statements only in the disposable test cluster."""

from database_case import DatabaseCase
from scripts.migrate_cloud import check_target, grant_access


class CloudGrantTests(DatabaseCase):
    def test_runtime_permissions_are_repeatable_and_limited(self):
        with self.engine.connect() as conn:
            # Roll back the test role and grants when the connection closes.
            conn.exec_driver_sql("CREATE ROLE invoice_runtime")
            conn.exec_driver_sql("REVOKE CREATE ON SCHEMA public FROM PUBLIC")
            grant_access(conn)
            grant_access(conn)
            conn.exec_driver_sql("SET LOCAL ROLE invoice_runtime")
            conn.exec_driver_sql("SELECT 1 FROM sessions LIMIT 0")
            conn.exec_driver_sql("SELECT 1 FROM upload_requests LIMIT 0 FOR UPDATE")
            self.assertTrue(conn.exec_driver_sql("""
                SELECT has_table_privilege('sessions','DELETE')
                    AND has_table_privilege('invoices','INSERT')
                    AND NOT has_table_privilege('invoices','UPDATE,DELETE')
                    AND NOT has_table_privilege('users','INSERT,UPDATE,DELETE')
                    AND NOT has_schema_privilege('public','CREATE')
                    AND NOT has_table_privilege('alembic_version','SELECT')
            """).scalar_one())

    def test_migration_destination(self):
        url = "postgresql+psycopg://invoice_migrator:fake@10.80.1.7:5432/invoices?sslmode=require"
        check_target(url)
        for old, new in [("migrator", "runtime"), ("10.80.1", "10.80.0"), ("require", "disable")]:
            with self.assertRaises(ValueError):
                check_target(url.replace(old, new))
