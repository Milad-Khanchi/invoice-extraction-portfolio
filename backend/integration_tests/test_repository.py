"""Run with make test-db. No application database is used."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from decimal import Decimal
from threading import Barrier

from sqlalchemy import func, update
from sqlalchemy.exc import IntegrityError

from database_case import DatabaseCase
from invoices.persistence.models import Attempt, InvoiceRecord, UploadRequest
from invoices.persistence.repository import Claim, InvoiceRepository, Replay, Scope, Snapshot, UploadConflict

SCORES = {"policy": "hybrid-v2", "overall": 97.125, "components": {"headers": 95}}
RESULT = {"scores": SCORES, "needs_review": False}
TEXT = Snapshot("text", "accepted", "test-model", "1", 100, SCORES, cost=Decimal("0.00012345"))


class RepositoryTests(DatabaseCase):
    def save(self, key="a", review=False):
        claim = self.repo.claim(key, b"document")
        return self.repo.complete(claim, dict(RESULT, needs_review=review), [TEXT])

    def test_tenant_boundaries_and_membership(self):
        invoice = self.save()
        self.assertIsNone(self.other.get(invoice))
        self.assertEqual(self.other.summaries(), [])
        self.assertEqual(self.other.attempts(invoice), [])
        colleague = self.member(self.repo.scope.tenant_id)
        self.assertEqual(colleague.get(invoice).invoice_id, invoice)
        forged = InvoiceRepository(self.engine, Scope(self.other.scope.tenant_id, self.repo.scope.user_id))
        with self.assertRaises(PermissionError):
            forged.get(invoice)
        self.assertIsInstance(colleague.claim("a", b"different"), Claim)
        self.assertIsInstance(self.other.claim("a", b"different"), Claim)

    def test_composite_keys_enforce_tenant(self):
        invoice = self.save()
        with self.assertRaises(IntegrityError), self.engine.begin() as db:
            db.execute(update(Attempt).where(Attempt.invoice_id == invoice)
                       .values(tenant_id=self.other.scope.tenant_id))
        with self.assertRaises(IntegrityError), self.engine.begin() as db:
            db.execute(update(InvoiceRecord).where(InvoiceRecord.invoice_id == invoice)
                       .values(created_by_user_id=self.other.scope.user_id))

    def test_concurrent_claim_has_one_owner(self):
        barrier = Barrier(2)

        def claim():
            barrier.wait(timeout=5)
            try:
                return self.repo.claim("race", b"same")
            except UploadConflict:
                return None

        with ThreadPoolExecutor(max_workers=2) as pool:
            jobs = [pool.submit(claim) for _ in range(2)]
            self.assertEqual(sum(isinstance(job.result(), Claim) for job in jobs), 1)

    def test_failed_expired_and_late_requests(self):
        first = self.repo.claim("a", b"x")
        self.repo.fail(first)
        second = self.repo.claim("a", b"x")
        with self.engine.begin() as db:
            db.execute(update(UploadRequest).where(UploadRequest.attempt_id == second.attempt_id)
                       .values(lease_until=func.now()))
        third = self.repo.claim("a", b"x")
        with self.assertRaises(UploadConflict):
            self.repo.complete(second, RESULT, [TEXT])
        with self.assertRaises(UploadConflict):
            self.repo.fail(first)
        invoice = self.repo.complete(third, RESULT, [TEXT])
        self.assertEqual(self.repo.claim("a", b"x"), Replay(invoice))
        with self.assertRaises(UploadConflict):
            self.repo.claim("a", b"y")
        self.assertEqual(len(self.repo.summaries()), 1)

    def test_atomic_rollback_on_invalid_attempt(self):
        claim = self.repo.claim("a", b"x")
        with self.assertRaises(IntegrityError):
            self.repo.complete(claim, RESULT, [replace(TEXT, duration_ms=-1)])
        self.assertEqual(self.repo.summaries(), [])
        self.repo.complete(claim, RESULT, [TEXT])

    def test_ordered_attempts_and_saved_score(self):
        claim = self.repo.claim("a", b"x")
        failed = Snapshot("vision", "timeout", "test-model", "1", 500, None, ("timeout",))
        invoice = self.repo.complete(claim, dict(RESULT, needs_review=True),
                                     [replace(TEXT, outcome="escalated"), failed])
        record = self.repo.get(invoice)
        self.assertEqual(record.status, "needs_review")
        self.assertEqual(record.overall_score, Decimal("97.125"))
        self.assertEqual(record.score_version, SCORES["policy"])
        self.assertEqual(record.extraction_json["scores"], SCORES)
        attempts = self.repo.attempts(invoice)
        self.assertEqual([a.route for a in attempts], ["text", "vision"])
        self.assertEqual(attempts[0].cost, TEXT.cost)
        self.assertEqual(attempts[0].scores_json, SCORES)
        self.assertIsNone(attempts[1].scores_json)
        self.assertIsNone(attempts[1].cost)
        self.assertEqual(attempts[1].reason_codes, ["timeout"])

    def test_pagination_handles_equal_timestamps(self):
        ids = [self.save("a"), self.save("b", review=True)]
        with self.engine.begin() as db:
            db.execute(update(InvoiceRecord).where(InvoiceRecord.invoice_id.in_(ids))
                       .values(created_at=func.now()))
        first = self.repo.summaries(limit=1)[0]
        rest = self.repo.summaries(before=(first["created_at"], first["invoice_id"]))
        self.assertEqual([first["invoice_id"], rest[0]["invoice_id"]], sorted(ids, reverse=True))
        self.assertEqual(len(self.repo.summaries(status="needs_review")), 1)
        self.assertNotIn("extraction_json", first)
