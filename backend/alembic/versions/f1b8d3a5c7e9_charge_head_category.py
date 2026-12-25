"""A charge head can be in the society's own category

Revision ID: f1b8d3a5c7e9
Revises: e7c1a9d4b2f6
Create Date: 2026-12-25

One nullable column. Heads made from an element already in a custom category take it over. Idempotent.
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision      = 'f1b8d3a5c7e9'
down_revision = 'e7c1a9d4b2f6'
branch_labels = None
depends_on    = None


def upgrade():
    if 'category_id' in {c['name'] for c in sa.inspect(op.get_bind()).get_columns('maintenance_charge_configs')}:
        return
    with op.batch_alter_table('maintenance_charge_configs') as batch:
        batch.add_column(sa.Column('category_id', UUID(as_uuid=True), nullable=True))
        batch.create_foreign_key('fk_maintenance_charge_configs_category', 'maintenance_categories',
                                 ['category_id'], ['id'], ondelete='SET NULL')
    # Only where the head's type still agrees with the element's: a type changed on the head stays.
    op.execute("""
        UPDATE maintenance_charge_configs SET category_id = (
            SELECT e.category_id FROM maintenance_elements e
             WHERE e.id = maintenance_charge_configs.element_id
               AND CAST(e.category AS VARCHAR(30)) = CAST(maintenance_charge_configs.charge_type AS VARCHAR(30)))
    """)


def downgrade():
    if 'category_id' in {c['name'] for c in sa.inspect(op.get_bind()).get_columns('maintenance_charge_configs')}:
        with op.batch_alter_table('maintenance_charge_configs') as batch:
            batch.drop_column('category_id')
