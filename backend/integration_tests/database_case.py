"""Shared fixtures for the disposable cluster."""
import os
from unittest import TestCase
from uuid import uuid4

from sqlalchemy.orm import Session

from invoices.persistence.database import database_engine
from invoices.persistence.models import Tenant, User
from invoices.persistence.repository import InvoiceRepository, Scope


class DatabaseCase(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine = database_engine()
        cls.addClassCleanup(cls.engine.dispose)
        socket = os.environ.get("INVOICE_TEST_CLUSTER")
        if not socket or cls.engine.url.query.get("host") != socket:
            raise RuntimeError("Use make test-db")

    def member(self, tenant_id=None):
        with Session(self.engine) as db, db.begin():
            if tenant_id is None:
                tenant_id = uuid4()
                db.add(Tenant(id=tenant_id, name="Demo"))
                db.flush()
            user_id = uuid4()
            db.add(User(id=user_id, tenant_id=tenant_id, username=str(user_id), password_hash="fixture"))
        return InvoiceRepository(self.engine, Scope(tenant_id, user_id))

    def setUp(self):
        self.repo = self.member()
        self.other = self.member()
