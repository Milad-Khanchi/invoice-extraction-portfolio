"""Create tenant-scoped invoice storage."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0001_invoice_storage"
down_revision = None


def upgrade():
    op.create_table(
        'tenants',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('name', sa.String(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_table(
        'users',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('tenant_id', sa.Uuid(), nullable=False),
        sa.Column('username', sa.String(), nullable=False),
        sa.Column('password_hash', sa.String(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('tenant_id', 'id'),
        sa.UniqueConstraint('username')
    )
    op.create_table(
        'invoices',
        sa.Column('invoice_id', sa.Uuid(), nullable=False),
        sa.Column('tenant_id', sa.Uuid(), nullable=False),
        sa.Column('created_by_user_id', sa.Uuid(), nullable=False),
        sa.Column('extraction_json', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column('overall_score', sa.Numeric(precision=9, scale=6), nullable=False),
        sa.Column('score_version', sa.String(), nullable=False),
        sa.Column('status', sa.String(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint("status IN ('ready','needs_review')", name='invoice_status'),
        sa.CheckConstraint('overall_score BETWEEN 0 AND 100', name='invoice_score_range'),
        sa.ForeignKeyConstraint(['tenant_id', 'created_by_user_id'], ['users.tenant_id', 'users.id']),
        sa.PrimaryKeyConstraint('invoice_id'),
        sa.UniqueConstraint('tenant_id', 'created_by_user_id', 'invoice_id'),
        sa.UniqueConstraint('tenant_id', 'invoice_id')
    )
    op.create_index('ix_invoice_history', 'invoices', ['tenant_id', 'created_at', 'invoice_id'], unique=False)
    op.create_table(
        'sessions',
        sa.Column('token_digest', sa.LargeBinary(), nullable=False),
        sa.Column('user_id', sa.Uuid(), nullable=False),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id']),
        sa.PrimaryKeyConstraint('token_digest')
    )
    op.create_index(op.f('ix_sessions_expires_at'), 'sessions', ['expires_at'], unique=False)
    op.create_index(op.f('ix_sessions_user_id'), 'sessions', ['user_id'], unique=False)
    op.create_table(
        'extraction_attempts',
        sa.Column('tenant_id', sa.Uuid(), nullable=False),
        sa.Column('invoice_id', sa.Uuid(), nullable=False),
        sa.Column('attempt_no', sa.Integer(), nullable=False),
        sa.Column('route', sa.String(), nullable=False),
        sa.Column('outcome', sa.String(), nullable=False),
        sa.Column('model', sa.String(), nullable=False),
        sa.Column('engine_version', sa.String(), nullable=False),
        sa.Column('score_version', sa.String(), nullable=True),
        sa.Column('scores_json', postgresql.JSONB(none_as_null=True, astext_type=sa.Text()), nullable=True),
        sa.Column('reason_codes', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column('duration_ms', sa.Integer(), nullable=False),
        sa.Column('input_tokens', sa.Integer(), nullable=True),
        sa.Column('output_tokens', sa.Integer(), nullable=True),
        sa.Column('cost', sa.Numeric(precision=18, scale=10), nullable=True),
        sa.Column('currency', sa.String(length=3), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint("route IN ('text','vision')", name='attempt_route'),
        sa.CheckConstraint('attempt_no > 0 AND duration_ms >= 0', name='attempt_bounds'),
        sa.CheckConstraint('input_tokens >= 0 AND output_tokens >= 0 AND cost >= 0', name='usage_bounds'),
        sa.ForeignKeyConstraint(['tenant_id', 'invoice_id'], ['invoices.tenant_id', 'invoices.invoice_id']),
        sa.PrimaryKeyConstraint('tenant_id', 'invoice_id', 'attempt_no')
    )
    op.create_table(
        'upload_requests',
        sa.Column('tenant_id', sa.Uuid(), nullable=False),
        sa.Column('user_id', sa.Uuid(), nullable=False),
        sa.Column('idempotency_key', sa.String(length=128), nullable=False),
        sa.Column('content_digest', sa.LargeBinary(), nullable=False),
        sa.Column('state', sa.String(), nullable=False),
        sa.Column('lease_until', sa.DateTime(timezone=True), nullable=True),
        sa.Column('attempt_id', sa.Uuid(), nullable=False),
        sa.Column('invoice_id', sa.Uuid(), nullable=True),
        sa.CheckConstraint("(state = 'active') = (lease_until IS NOT NULL)", name='upload_lease'),
        sa.CheckConstraint("(state = 'complete') = (invoice_id IS NOT NULL)", name='upload_result'),
        sa.CheckConstraint("state IN ('active','failed','complete')", name='upload_state'),
        sa.ForeignKeyConstraint(['tenant_id', 'user_id', 'invoice_id'], ['invoices.tenant_id', 'invoices.created_by_user_id', 'invoices.invoice_id']),
        sa.ForeignKeyConstraint(['tenant_id', 'user_id'], ['users.tenant_id', 'users.id']),
        sa.PrimaryKeyConstraint('tenant_id', 'user_id', 'idempotency_key')
    )


def downgrade():
    op.drop_table('upload_requests')
    op.drop_table('extraction_attempts')
    op.drop_table('sessions')
    op.drop_table('invoices')
    op.drop_table('users')
    op.drop_table('tenants')
