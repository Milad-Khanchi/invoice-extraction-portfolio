"""Short transactions around extraction. Never hold a database lock during inference."""
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import Engine, func, select, tuple_
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from .models import Attempt, InvoiceRecord, Original, UploadRequest, User


class UploadConflict(Exception):
    """The key is active, bound to other content or owned by another attempt."""


@dataclass(frozen=True)
class Scope:
    tenant_id: UUID
    user_id: UUID


@dataclass(frozen=True)
class Claim:
    key: str
    attempt_id: UUID


@dataclass(frozen=True)
class Replay:
    invoice_id: UUID


@dataclass(frozen=True)
class Snapshot:
    route: str
    outcome: str
    model: str
    engine_version: str
    duration_ms: int
    scores_json: dict | None
    reason_codes: tuple[str, ...] = ()
    input_tokens: int | None = None
    output_tokens: int | None = None
    cost: Decimal | None = None
    currency: str = "USD"


class InvoiceRepository:
    def __init__(self, engine: Engine, scope: Scope):
        self.engine = engine
        self.scope = scope

    @contextmanager
    def _transaction(self):
        with Session(self.engine, expire_on_commit=False) as db, db.begin():
            member = select(User.id).where(
                User.id == self.scope.user_id, User.tenant_id == self.scope.tenant_id)
            if db.scalar(member) is None:
                raise PermissionError("Invalid tenant membership")
            yield db

    def _locked(self, db, key):
        return db.get(UploadRequest, (self.scope.tenant_id, self.scope.user_id, key),
                      with_for_update=True)

    def claim(self, key: str, digest: bytes, lease_seconds: int = 600) -> Claim | Replay:
        if not key.strip() or len(key) > 128 or not digest or lease_seconds <= 0:
            raise ValueError("Invalid upload identity or lease")
        token = uuid4()
        lease = timedelta(seconds=lease_seconds)
        with self._transaction() as db:
            statement = insert(UploadRequest).values(
                **asdict(self.scope), idempotency_key=key, content_digest=digest,
                state="active", lease_until=func.clock_timestamp() + lease, attempt_id=token,
            ).on_conflict_do_nothing().returning(UploadRequest.attempt_id)
            if db.scalar(statement) is not None:
                return Claim(key, token)
            row = self._locked(db, key)
            if row.content_digest != digest:
                raise UploadConflict("Key already used for different content")
            if row.state == "complete":
                return Replay(row.invoice_id)
            now = db.scalar(select(func.clock_timestamp()))
            if row.state == "active" and row.lease_until > now:
                raise UploadConflict("Upload already active")
            row.state, row.attempt_id, row.lease_until = "active", token, now + lease
            return Claim(key, token)

    def _owned(self, db, claim):
        row = self._locked(db, claim.key)
        if (row is None or row.state != "active" or row.attempt_id != claim.attempt_id
                or row.lease_until <= db.scalar(select(func.clock_timestamp()))):
            raise UploadConflict("Upload lease no longer valid")
        return row

    def fail(self, claim: Claim):
        with self._transaction() as db:
            row = self._owned(db, claim)
            row.state, row.lease_until = "failed", None

    def complete(self, claim: Claim, result: dict, attempts: list[Snapshot],
                 *, original: Original | None = None) -> UUID:
        scores = result["scores"]
        if [a.route for a in attempts] not in (["text"], ["text", "vision"]):
            raise ValueError("Expected text and at most one vision attempt")
        if not any(a.scores_json == scores for a in attempts):
            raise ValueError("Selected result must match a recorded score snapshot")
        if not isinstance(result["needs_review"], bool):
            raise ValueError("Missing review decision")
        with self._transaction() as db:
            row = self._owned(db, claim)
            invoice = InvoiceRecord(
                tenant_id=self.scope.tenant_id, created_by_user_id=self.scope.user_id,
                extraction_json=result, overall_score=Decimal(str(scores["overall"])),
                score_version=scores["policy"], status="needs_review" if result["needs_review"] else "ready",
            )
            db.add(invoice)
            db.flush()
            if original is not None:
                original.tenant_id = self.scope.tenant_id
                original.invoice_id = invoice.invoice_id
                db.add(original)
            for number, snapshot in enumerate(attempts, 1):
                db.add(Attempt(
                    tenant_id=self.scope.tenant_id, invoice_id=invoice.invoice_id, attempt_no=number,
                    score_version=snapshot.scores_json["policy"] if snapshot.scores_json else None,
                    **asdict(snapshot),
                ))
            row.state, row.invoice_id, row.lease_until = "complete", invoice.invoice_id, None
            return invoice.invoice_id

    def get(self, invoice_id: UUID) -> InvoiceRecord | None:
        with self._transaction() as db:
            return db.scalar(select(InvoiceRecord).filter_by(
                tenant_id=self.scope.tenant_id, invoice_id=invoice_id))

    def original(self, invoice_id: UUID) -> Original | None:
        with self._transaction() as db:
            return db.get(Original, (self.scope.tenant_id, invoice_id))

    def attempts(self, invoice_id: UUID) -> list[Attempt]:
        with self._transaction() as db:
            return list(db.scalars(select(Attempt).filter_by(
                tenant_id=self.scope.tenant_id, invoice_id=invoice_id).order_by(Attempt.attempt_no)))

    def summaries(self, *, status: str | None = None, before: tuple[datetime, UUID] | None = None,
                  limit: int = 50, q: str = "", from_date: date | None = None,
                  to_date: date | None = None) -> list[dict]:
        if not 1 <= limit <= 100 or status not in {None, "ready", "needs_review"}:
            raise ValueError("Invalid pagination or status")
        invoice = InvoiceRecord
        vendor = invoice.extraction_json["vendor_name"].astext
        number = invoice.extraction_json["invoice_number"].astext
        query = select(vendor.label("vendor_name"), number.label("invoice_number"),
                       invoice.invoice_id, invoice.created_at, invoice.status, invoice.overall_score,
                       invoice.score_version).where(invoice.tenant_id == self.scope.tenant_id)
        if from_date and to_date and from_date > to_date:
            raise ValueError("Invalid range")
        if from_date:
            query = query.where(invoice.created_at >= datetime.combine(from_date, time.min, UTC))
        if to_date:
            query = query.where(invoice.created_at <= datetime.combine(to_date, time.max, UTC))
        if q.strip():
            query = query.where(vendor.icontains(q.strip(), autoescape=True)
                                | number.icontains(q.strip(), autoescape=True))
        if status:
            query = query.where(invoice.status == status)
        if before:
            query = query.where(tuple_(invoice.created_at, invoice.invoice_id) < before)
        query = query.order_by(invoice.created_at.desc(), invoice.invoice_id.desc()).limit(limit)
        with self._transaction() as db:
            return [dict(row) for row in db.execute(query).mappings()]
