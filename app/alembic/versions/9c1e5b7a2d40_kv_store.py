"""kv_store table (Postgres replacement for Redis in serverless mode)

Revision ID: 9c1e5b7a2d40
Revises: 724dd4afcc22
Create Date: 2026-11-17 07:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '9c1e5b7a2d40'
down_revision = '724dd4afcc22'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('kv_store',
    sa.Column('key', sa.String(length=255), nullable=False),
    sa.Column('value', sa.String(), nullable=False, server_default=''),
    sa.Column('expires_at', sa.DateTime(timezone=True), nullable=True),
    sa.PrimaryKeyConstraint('key')
    )
    op.create_index(op.f('ix_kv_store_expires_at'), 'kv_store', ['expires_at'], unique=False)


def downgrade():
    op.drop_index(op.f('ix_kv_store_expires_at'), table_name='kv_store')
    op.drop_table('kv_store')
