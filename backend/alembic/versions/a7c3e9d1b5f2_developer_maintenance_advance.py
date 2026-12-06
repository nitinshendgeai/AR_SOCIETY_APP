"""Developer maintenance advance

Revision ID: a7c3e9d1b5f2
Revises: e8a9c1d3f5b7
Create Date: 2026-12-06

Tables for the developer maintenance advance (migration batches, advance records, adjustments, recoveries, recovery
allocations, the flat-wise movement sub-ledger, approval history, documents, developers), plus the nine permissions the
feature adds, granted to the roles that hold the matching tier. Additive and idempotent: nothing existing is altered
or dropped; the two control ledgers and the clearing ledger are created lazily per society by the chart of accounts.
"""
import uuid
from datetime import datetime

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision      = 'a7c3e9d1b5f2'
down_revision = 'e8a9c1d3f5b7'
branch_labels = None
depends_on    = None

_PLATFORM    = ("Platform Admin",)
_SOCIETY     = ("Society Admin",)
_COMMITTEE   = ("Committee Chairman", "Committee Secretary", "Committee Treasurer", "Committee Member")
_MANAGER     = ("Manager",)
_RUNNERS = (*_PLATFORM, *_SOCIETY, *_COMMITTEE, *_MANAGER)
_DECIDERS = (*_PLATFORM, *_SOCIETY, *_COMMITTEE)

PERMISSIONS = [
    ("view_developer_advance",       "View developer advance",       "See the developer advance register, recoveries and reports", _RUNNERS),
    ("import_developer_advance",     "Import developer advance",     "Import developer advance records and submit them for approval", _RUNNERS),
    ("verify_developer_advance",     "Verify developer advance",     "Verify advance records against their supporting documents", _RUNNERS),
    ("approve_developer_advance",    "Approve developer advance",    "Approve or reject a migration batch; authorise a developer settlement", _DECIDERS),
    ("post_developer_advance",       "Post developer advance",       "Post the opening vouchers of an approved batch", _DECIDERS),
    ("view_advance_adjustments",     "View advance adjustments",     "See bills settled against a developer advance", _RUNNERS),
    ("record_developer_recovery",    "Record developer recovery",    "Record money received from the developer", _DECIDERS),
    ("allocate_developer_recovery",  "Allocate developer recovery",  "Allocate a developer recovery to flats", _DECIDERS),
    ("reverse_developer_advance",    "Reverse developer advance",    "Reverse advance records, adjustments and recoveries", _DECIDERS),
]


def _base():
    return [
        sa.Column('id', UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.Column('is_active', sa.Boolean(), nullable=False, server_default=sa.true()),
    ]


def _fk(col, target, ondelete, nullable=False):
    return sa.Column(col, UUID(as_uuid=True), sa.ForeignKey(target, ondelete=ondelete), nullable=nullable)


def _ix(bind, table, name, cols, **kw):
    if name not in {i['name'] for i in sa.inspect(bind).get_indexes(table)}:
        op.create_index(name, table, cols, **kw)


def _money(name, nullable=False, default=True):
    return sa.Column(name, sa.Numeric(14, 2), nullable=nullable, server_default='0' if default else None)


def upgrade():
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())

    if 'developers' not in tables:
        op.create_table(
            'developers', *_base(), _fk('society_id', 'societies.id', 'CASCADE'),
            sa.Column('name', sa.String(200), nullable=False),
            sa.Column('contact_person', sa.String(150)), sa.Column('phone', sa.String(30)),
            sa.Column('email', sa.String(255)), sa.Column('notes', sa.Text()),
            sa.UniqueConstraint('society_id', 'name', name='uq_developers_society_name'))
    _ix(bind, 'developers', 'ix_developers_society_id', ['society_id'])

    if 'developer_advance_batches' not in tables:
        op.create_table(
            'developer_advance_batches', *_base(), _fk('society_id', 'societies.id', 'CASCADE'),
            _fk('developer_id', 'developers.id', 'RESTRICT'),
            _fk('created_by', 'users.id', 'SET NULL', True), _fk('submitted_by', 'users.id', 'SET NULL', True),
            _fk('approved_by', 'users.id', 'SET NULL', True), _fk('posted_by', 'users.id', 'SET NULL', True),
            _fk('opening_voucher_id', 'vouchers.id', 'SET NULL', True),
            sa.Column('batch_number', sa.String(30), nullable=False),
            sa.Column('title', sa.String(200)),
            sa.Column('status', sa.String(24), nullable=False, server_default='IMPORTED'),
            sa.Column('handover_acceptance', sa.String(12), nullable=False, server_default='pending'),
            sa.Column('handover_reference', sa.String(200)),
            sa.Column('source_file_name', sa.String(255)),
            sa.Column('posting_date', sa.Date()),
            _money('total_amount'), sa.Column('record_count', sa.Integer(), nullable=False, server_default='0'),
            sa.Column('submitted_at', sa.DateTime()), sa.Column('approved_at', sa.DateTime()),
            sa.Column('approval_note', sa.Text()), sa.Column('posted_at', sa.DateTime()),
            sa.Column('rejected_reason', sa.Text()),
            sa.UniqueConstraint('society_id', 'batch_number', name='uq_dev_adv_batch_number'))
    _ix(bind, 'developer_advance_batches', 'ix_developer_advance_batches_society_id', ['society_id'])
    _ix(bind, 'developer_advance_batches', 'ix_developer_advance_batches_developer_id', ['developer_id'])
    _ix(bind, 'developer_advance_batches', 'ix_developer_advance_batches_status', ['status'])

    if 'developer_advance_records' not in tables:
        op.create_table(
            'developer_advance_records', *_base(), _fk('society_id', 'societies.id', 'CASCADE'),
            _fk('batch_id', 'developer_advance_batches.id', 'RESTRICT'), _fk('developer_id', 'developers.id', 'RESTRICT'),
            _fk('wing_id', 'wings.id', 'SET NULL', True), _fk('flat_id', 'flats.id', 'RESTRICT'),
            _fk('resident_id', 'residents.id', 'SET NULL', True),
            _fk('verified_by', 'users.id', 'SET NULL', True), _fk('created_by', 'users.id', 'SET NULL', True),
            _fk('approved_by', 'users.id', 'SET NULL', True),
            _fk('opening_voucher_id', 'vouchers.id', 'SET NULL', True),
            _fk('reversal_voucher_id', 'vouchers.id', 'SET NULL', True),
            sa.Column('line_no', sa.Integer(), nullable=False, server_default='0'),
            sa.Column('source_record_id', sa.String(60)),
            sa.Column('import_key', sa.String(200), nullable=False),
            _money('original_amount', default=False), _money('already_consumed'),
            _money('recognised_amount', default=False), _money('remaining_amount', default=False),
            sa.Column('original_payment_date', sa.Date(), nullable=False),
            sa.Column('payment_reference', sa.String(100)),
            sa.Column('start_period', sa.Date(), nullable=False), sa.Column('end_period', sa.Date(), nullable=False),
            sa.Column('supporting_document', sa.String(300)), sa.Column('notes', sa.Text()),
            sa.Column('verification_status', sa.String(12), nullable=False, server_default='pending'),
            sa.Column('verified_at', sa.DateTime()),
            sa.Column('status', sa.String(24), nullable=False, server_default='IMPORTED'),
            sa.Column('approved_at', sa.DateTime()), sa.Column('posted_at', sa.DateTime()),
            sa.Column('reversed_at', sa.DateTime()), sa.Column('reversal_reason', sa.Text()),
            sa.Column('needs_owner_review', sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.UniqueConstraint('society_id', 'import_key', name='uq_dev_adv_record_import_key'),
            sa.CheckConstraint('remaining_amount >= 0 AND remaining_amount <= recognised_amount', name='ck_dev_adv_remaining'))
    for col in ('society_id', 'batch_id', 'developer_id', 'wing_id', 'flat_id', 'resident_id', 'status'):
        _ix(bind, 'developer_advance_records', f'ix_developer_advance_records_{col}', [col])
    _ix(bind, 'developer_advance_records', 'ix_dev_adv_rec_flat_status', ['society_id', 'flat_id', 'status'])

    if 'developer_advance_adjustments' not in tables:
        op.create_table(
            'developer_advance_adjustments', *_base(), _fk('society_id', 'societies.id', 'CASCADE'),
            _fk('advance_id', 'developer_advance_records.id', 'RESTRICT'),
            _fk('bill_id', 'maintenance_bills.id', 'RESTRICT'), _fk('flat_id', 'flats.id', 'RESTRICT'),
            _fk('resident_id', 'residents.id', 'SET NULL', True), _fk('developer_id', 'developers.id', 'RESTRICT'),
            _fk('voucher_id', 'vouchers.id', 'SET NULL', True), _fk('created_by', 'users.id', 'SET NULL', True),
            _fk('reversed_by', 'users.id', 'SET NULL', True), _fk('reversal_voucher_id', 'vouchers.id', 'SET NULL', True),
            _money('amount', default=False), sa.Column('adjusted_on', sa.Date(), nullable=False),
            _money('outstanding_before', default=False), _money('outstanding_after', default=False),
            sa.Column('idempotency_key', sa.String(120), nullable=False),
            sa.Column('reversed_at', sa.DateTime()), sa.Column('reversal_reason', sa.Text()),
            sa.UniqueConstraint('society_id', 'idempotency_key', name='uq_dev_adv_adj_idempotency'))
    for col in ('society_id', 'advance_id', 'bill_id', 'flat_id', 'adjusted_on'):
        _ix(bind, 'developer_advance_adjustments', f'ix_developer_advance_adjustments_{col}', [col])
    _ix(bind, 'developer_advance_adjustments', 'uq_dev_adv_adj_live_pair', ['bill_id', 'advance_id'], unique=True,
        postgresql_where=sa.text('reversed_at IS NULL'), sqlite_where=sa.text('reversed_at IS NULL'))

    if 'developer_recoveries' not in tables:
        op.create_table(
            'developer_recoveries', *_base(), _fk('society_id', 'societies.id', 'CASCADE'),
            _fk('developer_id', 'developers.id', 'RESTRICT'),
            _fk('batch_id', 'developer_advance_batches.id', 'SET NULL', True),
            _fk('bank_account_id', 'accounts.id', 'SET NULL', True),
            _fk('settlement_account_id', 'accounts.id', 'SET NULL', True),
            _fk('voucher_id', 'vouchers.id', 'SET NULL', True), _fk('created_by', 'users.id', 'SET NULL', True),
            _fk('reversed_by', 'users.id', 'SET NULL', True), _fk('reversal_voucher_id', 'vouchers.id', 'SET NULL', True),
            sa.Column('recovery_number', sa.String(30), nullable=False),
            sa.Column('kind', sa.String(12), nullable=False, server_default='recovery'),
            sa.Column('received_on', sa.Date(), nullable=False), _money('amount', default=False),
            sa.Column('reference', sa.String(100)), sa.Column('supporting_document', sa.String(300)),
            sa.Column('notes', sa.Text()), sa.Column('idempotency_key', sa.String(120)),
            sa.Column('reversed_at', sa.DateTime()), sa.Column('reversal_reason', sa.Text()),
            sa.UniqueConstraint('society_id', 'recovery_number', name='uq_dev_recovery_number'))
    for col in ('society_id', 'developer_id', 'received_on'):
        _ix(bind, 'developer_recoveries', f'ix_developer_recoveries_{col}', [col])
    _ix(bind, 'developer_recoveries', 'uq_dev_recovery_idem', ['society_id', 'idempotency_key'], unique=True)

    if 'developer_recovery_allocations' not in tables:
        op.create_table(
            'developer_recovery_allocations', *_base(), _fk('society_id', 'societies.id', 'CASCADE'),
            _fk('recovery_id', 'developer_recoveries.id', 'RESTRICT'),
            _fk('advance_id', 'developer_advance_records.id', 'RESTRICT'), _fk('flat_id', 'flats.id', 'RESTRICT'),
            _fk('voucher_id', 'vouchers.id', 'SET NULL', True), _fk('allocated_by', 'users.id', 'SET NULL', True),
            _fk('reversal_voucher_id', 'vouchers.id', 'SET NULL', True),
            _money('amount', default=False), sa.Column('mode', sa.String(10), nullable=False, server_default='direct'),
            sa.Column('allocated_on', sa.Date(), nullable=False),
            sa.Column('reversed_at', sa.DateTime()), sa.Column('reversal_reason', sa.Text()))
    for col in ('society_id', 'recovery_id', 'advance_id', 'flat_id'):
        _ix(bind, 'developer_recovery_allocations', f'ix_developer_recovery_allocations_{col}', [col])

    if 'developer_advance_movements' not in tables:
        op.create_table(
            'developer_advance_movements', *_base(), _fk('society_id', 'societies.id', 'CASCADE'),
            _fk('flat_id', 'flats.id', 'RESTRICT'), _fk('wing_id', 'wings.id', 'SET NULL', True),
            _fk('resident_id', 'residents.id', 'SET NULL', True), _fk('developer_id', 'developers.id', 'RESTRICT'),
            _fk('advance_id', 'developer_advance_records.id', 'RESTRICT'),
            _fk('batch_id', 'developer_advance_batches.id', 'SET NULL', True),
            _fk('bill_id', 'maintenance_bills.id', 'SET NULL', True), _fk('voucher_id', 'vouchers.id', 'SET NULL', True),
            _fk('created_by', 'users.id', 'SET NULL', True),
            sa.Column('txn_type', sa.String(24), nullable=False), sa.Column('txn_date', sa.Date(), nullable=False),
            sa.Column('fiscal_year', sa.String(7), nullable=False),
            _money('resident_liability'), _money('developer_recoverable'),
            sa.Column('source_type', sa.String(40)), sa.Column('source_id', UUID(as_uuid=True)),
            sa.Column('reference', sa.String(100)))
    for col in ('society_id', 'flat_id', 'developer_id', 'advance_id', 'bill_id', 'voucher_id', 'txn_type'):
        _ix(bind, 'developer_advance_movements', f'ix_developer_advance_movements_{col}', [col])
    _ix(bind, 'developer_advance_movements', 'ix_dev_adv_mv_flat_date', ['society_id', 'flat_id', 'txn_date'])
    _ix(bind, 'developer_advance_movements', 'ix_dev_adv_mv_society_fy', ['society_id', 'fiscal_year'])

    if 'developer_advance_events' not in tables:
        op.create_table(
            'developer_advance_events', *_base(), _fk('society_id', 'societies.id', 'CASCADE'),
            _fk('user_id', 'users.id', 'SET NULL', True),
            sa.Column('entity_type', sa.String(30), nullable=False), sa.Column('entity_id', UUID(as_uuid=True), nullable=False),
            sa.Column('action', sa.String(40), nullable=False), sa.Column('from_status', sa.String(24)),
            sa.Column('to_status', sa.String(24)), sa.Column('note', sa.Text()))
    for col in ('society_id', 'entity_type', 'entity_id'):
        _ix(bind, 'developer_advance_events', f'ix_developer_advance_events_{col}', [col])

    if 'developer_advance_documents' not in tables:
        op.create_table(
            'developer_advance_documents', *_base(), _fk('society_id', 'societies.id', 'CASCADE'),
            _fk('uploaded_by', 'users.id', 'SET NULL', True),
            sa.Column('owner_type', sa.String(30), nullable=False), sa.Column('owner_id', UUID(as_uuid=True), nullable=False),
            sa.Column('file_name', sa.String(255), nullable=False), sa.Column('mime_type', sa.String(100), nullable=False),
            sa.Column('size_bytes', sa.Integer(), nullable=False), sa.Column('data', sa.LargeBinary(), nullable=False))
    for col in ('society_id', 'owner_id'):
        _ix(bind, 'developer_advance_documents', f'ix_developer_advance_documents_{col}', [col])

    _seed_permissions(bind)


def _seed_permissions(bind):
    """Add the nine permissions and grant them to the roles of the matching tier (as rbac_seed does for new roles)."""
    now = datetime.utcnow()
    for code, name, description, roles in PERMISSIONS:
        row = bind.execute(sa.text("SELECT id FROM permissions WHERE code = :c"), {"c": code}).first()
        if row:
            perm_id = row[0]
        else:
            perm_id = uuid.uuid4()
            bind.execute(sa.text("""
                INSERT INTO permissions (id, code, name, description, created_at, updated_at, is_active)
                VALUES (:id, :code, :name, :description, :now, :now, true)
            """), {"id": perm_id, "code": code, "name": name, "description": description, "now": now})
        missing = bind.execute(sa.text("""
            SELECT r.id FROM roles r
            WHERE r.name = ANY(:names)
              AND NOT EXISTS (SELECT 1 FROM role_permissions x WHERE x.role_id = r.id AND x.permission_id = :pid)
        """), {"names": list(roles), "pid": perm_id}).fetchall()
        for (role_id,) in missing:
            bind.execute(sa.text("""
                INSERT INTO role_permissions (id, role_id, permission_id, created_at, updated_at, is_active)
                VALUES (:id, :rid, :pid, :now, :now, true)
            """), {"id": uuid.uuid4(), "rid": role_id, "pid": perm_id, "now": now})


def downgrade():
    bind = op.get_bind()
    codes = [p[0] for p in PERMISSIONS]
    for code in codes:
        op.execute(sa.text("DELETE FROM role_permissions WHERE permission_id IN (SELECT id FROM permissions WHERE code = :c)").bindparams(c=code))
        op.execute(sa.text("DELETE FROM permissions WHERE code = :c").bindparams(c=code))
    tables = set(sa.inspect(bind).get_table_names())
    for t in ('developer_advance_documents', 'developer_advance_events', 'developer_advance_movements',
              'developer_recovery_allocations', 'developer_recoveries', 'developer_advance_adjustments',
              'developer_advance_records', 'developer_advance_batches', 'developers'):
        if t in tables:
            op.drop_table(t)
