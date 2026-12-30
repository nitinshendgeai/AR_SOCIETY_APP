"""R11 remediation: hybrid RBAC architecture schema (additive only)

Revision ID: a3f5c7e9b1d4
Revises: f1b8d3a5c7e9
Create Date: 2026-12-30

Adds the tables and columns behind the Hybrid Permission Architecture (RBAC Remediation Revisions 18-18.4): role
templates, the three-tier permission classification, the obligation/template slot tables used to serialize
concurrent grant/revoke/override operations, the grant-events provenance ledger, and the emergency-override and
restoration-obligation tables.

This migration changes NO existing access-control behaviour: every new column is nullable or carries a safe default
(`permissions.tier` defaults to society_configurable, i.e. today's behaviour), and nothing in the application reads
or writes these new tables or columns yet. `role_permissions.originating_grant_event_id` and
`role_forms.originating_grant_event_id` stay nullable here deliberately -- the historical backfill (tagging every
existing row with a MIGRATION_PRESERVED grant event) and tightening both to NOT NULL happen in a later, separate
migration, after the backfill has run and been verified, not in this additive step.

D18 (independent ledger location and backup-lifecycle decoupling) is an explicitly OPEN owner decision. grant_events
is created in the application's primary database/schema as the conservative default; this is not a final placement
decision and D18 is not resolved by this migration.

Idempotent: every create_table/add_column is guarded so a partial re-run or an out-of-band hand-applied piece does
not error.
"""
import uuid
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision      = 'a3f5c7e9b1d4'
down_revision = 'f1b8d3a5c7e9'
branch_labels = None
depends_on    = None


def _has_table(name):
    return name in sa.inspect(op.get_bind()).get_table_names()


def _has_col(table, name):
    if not _has_table(table):
        return False
    return name in {c['name'] for c in sa.inspect(op.get_bind()).get_columns(table)}


def _std_cols():
    return [
        sa.Column('id',         UUID(as_uuid=True), primary_key=True, default=uuid.uuid4),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.Column('is_active',  sa.Boolean(), nullable=False, server_default='true'),
    ]


def upgrade():
    bind = op.get_bind()

    # 1. role_templates
    if not _has_table('role_templates'):
        op.create_table(
            'role_templates',
            *_std_cols(),
            sa.Column('name', sa.String(100), nullable=False),
            sa.Column('description', sa.Text(), nullable=True),
        )
        op.create_index('ix_role_templates_name', 'role_templates', ['name'], unique=True)

    # 2. role_template_permissions
    if not _has_table('role_template_permissions'):
        op.create_table(
            'role_template_permissions',
            *_std_cols(),
            sa.Column('role_template_id', UUID(as_uuid=True),
                     sa.ForeignKey('role_templates.id', ondelete='CASCADE'), nullable=False),
            sa.Column('permission_id', UUID(as_uuid=True),
                     sa.ForeignKey('permissions.id', ondelete='CASCADE'), nullable=False),
            sa.UniqueConstraint('role_template_id', 'permission_id', name='uq_role_template_permission'),
        )
        op.create_index('ix_role_template_permissions_role_template_id', 'role_template_permissions',
                        ['role_template_id'])
        op.create_index('ix_role_template_permissions_permission_id', 'role_template_permissions', ['permission_id'])

    # 3. role_template_forms
    if not _has_table('role_template_forms'):
        op.create_table(
            'role_template_forms',
            *_std_cols(),
            sa.Column('role_template_id', UUID(as_uuid=True),
                     sa.ForeignKey('role_templates.id', ondelete='CASCADE'), nullable=False),
            sa.Column('form_id', UUID(as_uuid=True),
                     sa.ForeignKey('forms.id', ondelete='CASCADE'), nullable=False),
            sa.UniqueConstraint('role_template_id', 'form_id', name='uq_role_template_form'),
        )
        op.create_index('ix_role_template_forms_role_template_id', 'role_template_forms', ['role_template_id'])
        op.create_index('ix_role_template_forms_form_id', 'role_template_forms', ['form_id'])

    # 4. permissions.tier
    if not _has_col('permissions', 'tier'):
        tier_enum = sa.Enum('platform_mandatory', 'platform_controlled', 'society_configurable',
                            name='permission_tier')
        tier_enum.create(bind, checkfirst=True)
        op.add_column('permissions', sa.Column('tier', tier_enum, nullable=False,
                                               server_default='society_configurable'))

    # 5. mandatory_applicability_rules
    if not _has_table('mandatory_applicability_rules'):
        op.create_table(
            'mandatory_applicability_rules',
            *_std_cols(),
            sa.Column('permission_id', UUID(as_uuid=True),
                     sa.ForeignKey('permissions.id', ondelete='CASCADE'), nullable=False),
            sa.Column('applies_to_role_name', sa.String(100), nullable=True),
            sa.UniqueConstraint('permission_id', 'applies_to_role_name', name='uq_mandatory_rule_scope'),
        )
        op.create_index('ix_mandatory_applicability_rules_permission_id', 'mandatory_applicability_rules',
                        ['permission_id'])
        op.create_index('ix_mandatory_applicability_rules_applies_to_role_name', 'mandatory_applicability_rules',
                        ['applies_to_role_name'])

    # 6. user_mandatory_exceptions
    if not _has_table('user_mandatory_exceptions'):
        op.create_table(
            'user_mandatory_exceptions',
            *_std_cols(),
            sa.Column('user_id', UUID(as_uuid=True), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
            sa.Column('permission_id', UUID(as_uuid=True),
                     sa.ForeignKey('permissions.id', ondelete='CASCADE'), nullable=False),
            sa.Column('reason', sa.String(500), nullable=False),
            sa.Column('granted_by_user_id', UUID(as_uuid=True), sa.ForeignKey('users.id'), nullable=False),
            sa.Column('expires_at', sa.DateTime(), nullable=True),
            sa.Column('revoked_at', sa.DateTime(), nullable=True),
        )
        op.create_index('ix_user_mandatory_exceptions_user_id', 'user_mandatory_exceptions', ['user_id'])
        op.create_index('ix_user_mandatory_exceptions_permission_id', 'user_mandatory_exceptions', ['permission_id'])

    # 7. role_template_permission_slots
    if not _has_table('role_template_permission_slots'):
        op.create_table(
            'role_template_permission_slots',
            *_std_cols(),
            sa.Column('role_template_id', UUID(as_uuid=True),
                     sa.ForeignKey('role_templates.id', ondelete='CASCADE'), nullable=False),
            sa.Column('permission_id', UUID(as_uuid=True),
                     sa.ForeignKey('permissions.id', ondelete='CASCADE'), nullable=False),
            sa.Column('version', sa.Integer(), nullable=False, server_default='0'),
            sa.UniqueConstraint('role_template_id', 'permission_id', name='uq_template_slot'),
        )
        op.create_index('ix_role_template_permission_slots_role_template_id', 'role_template_permission_slots',
                        ['role_template_id'])
        op.create_index('ix_role_template_permission_slots_permission_id', 'role_template_permission_slots',
                        ['permission_id'])

    # 8. role_permission_obligation_slots
    if not _has_table('role_permission_obligation_slots'):
        op.create_table(
            'role_permission_obligation_slots',
            *_std_cols(),
            sa.Column('role_id', UUID(as_uuid=True), sa.ForeignKey('roles.id', ondelete='CASCADE'), nullable=False),
            sa.Column('permission_id', UUID(as_uuid=True),
                     sa.ForeignKey('permissions.id', ondelete='CASCADE'), nullable=False),
            sa.Column('version', sa.Integer(), nullable=False, server_default='0'),
            sa.UniqueConstraint('role_id', 'permission_id', name='uq_obligation_slot'),
        )
        op.create_index('ix_role_permission_obligation_slots_role_id', 'role_permission_obligation_slots',
                        ['role_id'])
        op.create_index('ix_role_permission_obligation_slots_permission_id', 'role_permission_obligation_slots',
                        ['permission_id'])

    # 9. grant_events
    if not _has_table('grant_events'):
        event_type_enum = sa.Enum('ordinary_grant', 'template_copy', 'migration_preserved', 'emergency_override',
                                  'mandatory_enforced', name='grant_event_type')
        # Not pre-created here: create_table below creates the enum type itself as part of the table DDL. Calling
        # .create() first (as the standalone add_column case below correctly does) would try to create it twice.
        op.create_table(
            'grant_events',
            *_std_cols(),
            sa.Column('event_type', event_type_enum, nullable=False),
            sa.Column('role_id', UUID(as_uuid=True), sa.ForeignKey('roles.id'), nullable=False),
            sa.Column('permission_id', UUID(as_uuid=True), sa.ForeignKey('permissions.id'), nullable=True),
            sa.Column('form_id', UUID(as_uuid=True), sa.ForeignKey('forms.id'), nullable=True),
            sa.Column('actor_user_id', UUID(as_uuid=True), sa.ForeignKey('users.id'), nullable=True),
            sa.Column('context', sa.JSON(), nullable=True),
        )
        op.create_index('ix_grant_events_event_type', 'grant_events', ['event_type'])
        op.create_index('ix_grant_events_role_id', 'grant_events', ['role_id'])
        op.create_index('ix_grant_events_permission_id', 'grant_events', ['permission_id'])
        op.create_index('ix_grant_events_form_id', 'grant_events', ['form_id'])

    # 10. roles.source_template_id
    if not _has_col('roles', 'source_template_id'):
        with op.batch_alter_table('roles') as batch:
            batch.add_column(sa.Column('source_template_id', UUID(as_uuid=True), nullable=True))
            batch.create_foreign_key('fk_roles_source_template_id', 'role_templates',
                                     ['source_template_id'], ['id'], ondelete='SET NULL')
        op.create_index('ix_roles_source_template_id', 'roles', ['source_template_id'])

    # 11/12. originating_grant_event_id on role_permissions and role_forms (nullable -- backfilled later)
    if not _has_col('role_permissions', 'originating_grant_event_id'):
        with op.batch_alter_table('role_permissions') as batch:
            batch.add_column(sa.Column('originating_grant_event_id', UUID(as_uuid=True), nullable=True))
            batch.create_foreign_key('fk_role_permissions_grant_event', 'grant_events',
                                     ['originating_grant_event_id'], ['id'])
        op.create_index('ix_role_permissions_originating_grant_event_id', 'role_permissions',
                        ['originating_grant_event_id'])

    if not _has_col('role_forms', 'originating_grant_event_id'):
        with op.batch_alter_table('role_forms') as batch:
            batch.add_column(sa.Column('originating_grant_event_id', UUID(as_uuid=True), nullable=True))
            batch.create_foreign_key('fk_role_forms_grant_event', 'grant_events',
                                     ['originating_grant_event_id'], ['id'])
        op.create_index('ix_role_forms_originating_grant_event_id', 'role_forms',
                        ['originating_grant_event_id'])

    # 13. emergency_override_activations
    if not _has_table('emergency_override_activations'):
        clearance_enum = sa.Enum('active', 'cleared', name='clearance_state')
        # Not pre-created here, for the same reason as grant_event_type above.
        op.create_table(
            'emergency_override_activations',
            *_std_cols(),
            sa.Column('role_id', UUID(as_uuid=True), sa.ForeignKey('roles.id'), nullable=False),
            sa.Column('permission_id', UUID(as_uuid=True), sa.ForeignKey('permissions.id'), nullable=False),
            sa.Column('reason', sa.String(500), nullable=False),
            sa.Column('activated_by_user_id', UUID(as_uuid=True), sa.ForeignKey('users.id'), nullable=False),
            sa.Column('clearance_state', clearance_enum, nullable=False, server_default='active'),
            sa.Column('cleared_at', sa.DateTime(), nullable=True),
            sa.Column('cleared_by_user_id', UUID(as_uuid=True), sa.ForeignKey('users.id'), nullable=True),
        )
        op.create_index('ix_emergency_override_activations_role_id', 'emergency_override_activations', ['role_id'])
        op.create_index('ix_emergency_override_activations_permission_id', 'emergency_override_activations',
                        ['permission_id'])
        op.create_index('ix_emergency_override_activations_clearance_state', 'emergency_override_activations',
                        ['clearance_state'])

    # 14. restoration_obligations
    if not _has_table('restoration_obligations'):
        op.create_table(
            'restoration_obligations',
            *_std_cols(),
            sa.Column('activation_id', UUID(as_uuid=True),
                     sa.ForeignKey('emergency_override_activations.id', ondelete='CASCADE'), nullable=False),
            sa.Column('resolved_at', sa.DateTime(), nullable=True),
            sa.UniqueConstraint('activation_id', name='uq_obligation_per_activation'),
        )
        op.create_index('ix_restoration_obligations_activation_id', 'restoration_obligations', ['activation_id'])

    # 15. restoration_obligation_activations
    if not _has_table('restoration_obligation_activations'):
        op.create_table(
            'restoration_obligation_activations',
            *_std_cols(),
            sa.Column('obligation_id', UUID(as_uuid=True),
                     sa.ForeignKey('restoration_obligations.id', ondelete='CASCADE'), nullable=False),
            sa.Column('milestone', sa.String(50), nullable=False),
        )
        op.create_index('ix_restoration_obligation_activations_obligation_id',
                        'restoration_obligation_activations', ['obligation_id'])


def downgrade():
    bind = op.get_bind()
    if _has_table('restoration_obligation_activations'):
        op.drop_table('restoration_obligation_activations')
    if _has_table('restoration_obligations'):
        op.drop_table('restoration_obligations')
    if _has_table('emergency_override_activations'):
        op.drop_table('emergency_override_activations')
        sa.Enum(name='clearance_state').drop(bind, checkfirst=True)
    if _has_col('role_forms', 'originating_grant_event_id'):
        with op.batch_alter_table('role_forms') as batch:
            batch.drop_constraint('fk_role_forms_grant_event', type_='foreignkey')
            batch.drop_column('originating_grant_event_id')
    if _has_col('role_permissions', 'originating_grant_event_id'):
        with op.batch_alter_table('role_permissions') as batch:
            batch.drop_constraint('fk_role_permissions_grant_event', type_='foreignkey')
            batch.drop_column('originating_grant_event_id')
    if _has_col('roles', 'source_template_id'):
        with op.batch_alter_table('roles') as batch:
            batch.drop_constraint('fk_roles_source_template_id', type_='foreignkey')
            batch.drop_column('source_template_id')
    if _has_table('grant_events'):
        op.drop_table('grant_events')
        sa.Enum(name='grant_event_type').drop(bind, checkfirst=True)
    if _has_table('role_permission_obligation_slots'):
        op.drop_table('role_permission_obligation_slots')
    if _has_table('role_template_permission_slots'):
        op.drop_table('role_template_permission_slots')
    if _has_table('user_mandatory_exceptions'):
        op.drop_table('user_mandatory_exceptions')
    if _has_table('mandatory_applicability_rules'):
        op.drop_table('mandatory_applicability_rules')
    if _has_col('permissions', 'tier'):
        op.drop_column('permissions', 'tier')
        sa.Enum(name='permission_tier').drop(bind, checkfirst=True)
    if _has_table('role_template_forms'):
        op.drop_table('role_template_forms')
    if _has_table('role_template_permissions'):
        op.drop_table('role_template_permissions')
    if _has_table('role_templates'):
        op.drop_table('role_templates')
