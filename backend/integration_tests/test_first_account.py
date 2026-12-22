import json

from database_case import DatabaseCase
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from invoices.persistence.models import Tenant, User
from invoices.services.sessions import hasher
from scripts.first_account import insert_first, insert_tenant


class FirstAccountTests(DatabaseCase):
    def test_create_once(self):
        payload = json.dumps(dict(tenant="Demo", username="owner", hash=hasher.hash("synthetic password")))
        with Session(self.engine) as db:
            for table in ("tenants", "users"):
                db.execute(text(f"CREATE TEMP TABLE {table} (LIKE public.{table} INCLUDING ALL) ON COMMIT DROP"))
            with self.assertRaisesRegex(RuntimeError, "First account required"):
                insert_tenant(db, payload)
            insert_first(db, payload)
            with self.assertRaises(RuntimeError):
                insert_first(db, payload)
            user = db.scalars(select(User)).one()
            self.assertEqual(user.tenant_id, db.scalars(select(Tenant)).one().id)
            self.assertTrue(hasher.verify(user.password_hash, "synthetic password"))

            def additional(name, login):
                insert_tenant(db, json.dumps(dict(tenant=name, username=login, hash=user.password_hash)))

            additional("Second", "second-owner")
            with self.assertRaisesRegex(RuntimeError, "Workspace name"):
                additional("Second", "other")
            with self.assertRaisesRegex(RuntimeError, "Username"):
                additional("Third", "owner")
            self.assertEqual(sorted(db.scalars(select(Tenant.name))), ["Demo", "Second"])
            accounts = db.execute(select(Tenant.name, User.username).join(User)).all()
            self.assertCountEqual(accounts, [("Demo", "owner"), ("Second", "second-owner")])
