"""Emailing maintenance bills from a society's own Gmail account

Revision ID: a9d2f4c6e8b1
Revises: f1b8d3a5c7e9
Create Date: 2026-12-27

Two new tables (society_email_settings, bill_email_logs) and three resident columns (bill email opt-out, who recorded
it, and authorised billing recipient). Additive and idempotent: existing residents get false / null.
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision      = 'a9d2f4c6e8b1'
down_revision = 'f1b8d3a5c7e9'
branch_labels = None
depends_on    = None

_IN_FLIGHT = sa.text("status IN ('queued', 'sending')")


def _common():
    return [
        sa.Column('id', UUID(as_uuid=True), primary_key=True),
        sa.Column('created_at', sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column('updated_at', sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column('is_active', sa.Boolean(), nullable=False, server_default=sa.true()),
    ]


def _fk(name, target, ondelete, nullable=True):
    return sa.Column(name, UUID(as_uuid=True), sa.ForeignKey(target, ondelete=ondelete), nullable=nullable)


def upgrade():
    insp = sa.inspect(op.get_bind())
    tables = set(insp.get_table_names())

    if 'society_email_settings' not in tables:
        op.create_table(
            'society_email_settings',
            *_common(),
            _fk('society_id', 'societies.id', 'CASCADE', nullable=False),
            sa.Column('gmail_address', sa.String(255), nullable=False),
            sa.Column('app_password_encrypted', sa.Text(), nullable=False),
            sa.Column('sender_name', sa.String(120), nullable=False),
            sa.Column('reply_to', sa.String(255), nullable=True),
            sa.Column('is_enabled', sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column('daily_limit', sa.Integer(), nullable=False, server_default='400'),
            sa.Column('last_test_at', sa.DateTime(), nullable=True),
            sa.Column('last_test_ok', sa.Boolean(), nullable=True),
            sa.Column('last_test_error', sa.String(300), nullable=True),
            _fk('updated_by', 'users.id', 'SET NULL'),
            sa.UniqueConstraint('society_id', name='uq_society_email_settings_society'),
            sa.CheckConstraint('daily_limit > 0', name='ck_society_email_settings_daily_limit'),
        )

    if 'bill_email_logs' not in tables:
        op.create_table(
            'bill_email_logs',
            *_common(),
            _fk('society_id', 'societies.id', 'CASCADE', nullable=False),
            _fk('bill_id', 'maintenance_bills.id', 'SET NULL'),
            sa.Column('invoice_number', sa.String(30), nullable=False),
            _fk('resident_id', 'residents.id', 'SET NULL'),
            sa.Column('recipient_email', sa.String(255), nullable=True),
            sa.Column('recipient_basis', sa.String(20), nullable=True),
            sa.Column('fallback_reason', sa.String(30), nullable=True),
            sa.Column('skip_reason', sa.String(40), nullable=True),
            sa.Column('subject', sa.String(255), nullable=True),
            sa.Column('status', sa.String(12), nullable=False),
            sa.Column('attempts', sa.Integer(), nullable=False, server_default='0'),
            sa.Column('send_no', sa.Integer(), nullable=True),
            _fk('resend_of_id', 'bill_email_logs.id', 'SET NULL'),
            sa.Column('resend_reason', sa.String(300), nullable=True),
            sa.Column('next_attempt_at', sa.DateTime(), nullable=True),
            sa.Column('locked_until', sa.DateTime(), nullable=True),
            sa.Column('locked_by', sa.String(60), nullable=True),
            sa.Column('sent_at', sa.DateTime(), nullable=True),
            sa.Column('error_code', sa.String(40), nullable=True),
            sa.Column('error_message', sa.String(300), nullable=True),
            sa.Column('batch_id', UUID(as_uuid=True), nullable=True),
            _fk('requested_by', 'users.id', 'SET NULL'),
            sa.UniqueConstraint('bill_id', 'send_no', name='uq_bill_email_logs_bill_send'),
            sa.CheckConstraint("status IN ('queued', 'sending', 'sent', 'failed', 'unconfirmed', 'skipped')",
                               name='ck_bill_email_logs_status'),
            sa.CheckConstraint("send_no IS NOT NULL OR status = 'skipped'", name='ck_bill_email_logs_send_no'),
            sa.CheckConstraint("send_no IS NULL OR send_no = 1 OR (send_no > 1 AND resend_reason IS NOT NULL)",
                               name='ck_bill_email_logs_resend_reason'),
        )
        op.create_index('uq_bill_email_logs_in_flight', 'bill_email_logs', ['bill_id'], unique=True,
                        postgresql_where=_IN_FLIGHT)
        op.create_index('ix_bill_email_logs_queue', 'bill_email_logs', ['society_id', 'status', 'next_attempt_at'])
        op.create_index('ix_bill_email_logs_batch', 'bill_email_logs', ['batch_id'])

    if 'bill_email_opt_out' not in {c['name'] for c in insp.get_columns('residents')}:
        op.add_column('residents', sa.Column('bill_email_opt_out', sa.Boolean(), nullable=False,
                                             server_default=sa.false()))
        op.add_column('residents', sa.Column('bill_email_opt_out_by', sa.String(8), nullable=True))
        op.add_column('residents', sa.Column('is_billing_recipient', sa.Boolean(), nullable=False,
                                             server_default=sa.false()))
        op.create_check_constraint('ck_resident_bill_email_opt_out_by', 'residents',
                                   "bill_email_opt_out_by IN ('resident', 'office')")
        op.create_check_constraint('ck_resident_billing_recipient_type', 'residents',
                                   "is_billing_recipient IS NOT TRUE OR resident_type IN ('owner', 'co_owner')")


def downgrade():
    op.drop_constraint('ck_resident_billing_recipient_type', 'residents', type_='check')
    op.drop_constraint('ck_resident_bill_email_opt_out_by', 'residents', type_='check')
    for column in ('is_billing_recipient', 'bill_email_opt_out_by', 'bill_email_opt_out'):
        op.drop_column('residents', column)
    op.drop_table('bill_email_logs')
    op.drop_table('society_email_settings')
