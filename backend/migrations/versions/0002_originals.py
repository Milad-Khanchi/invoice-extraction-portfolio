"""Optional, tenant-bound metadata for files retained after the original rollout."""
from alembic import op
import sqlalchemy as sa

revision = "0002_originals"
down_revision = "0001_invoice_storage"


def upgrade():
    op.create_table(
        "invoice_originals",
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("invoice_id", sa.Uuid(), nullable=False),
        sa.Column("object_id", sa.Uuid(), nullable=False, unique=True),
        sa.Column("filename", sa.String(255), nullable=False),
        sa.Column("media_type", sa.String(), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.LargeBinary(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("tenant_id", "invoice_id"),
        sa.ForeignKeyConstraint(["tenant_id", "invoice_id"], ["invoices.tenant_id", "invoices.invoice_id"]),
        sa.CheckConstraint("size_bytes BETWEEN 1 AND 20971520", name="original_size"),
        sa.CheckConstraint("media_type IN ('application/pdf','image/jpeg','image/png')", name="original_type"),
    )


def downgrade():
    op.drop_table("invoice_originals")
