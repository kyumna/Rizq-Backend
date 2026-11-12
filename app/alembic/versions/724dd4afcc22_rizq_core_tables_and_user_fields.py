"""rizq core tables and user fields

Revision ID: 724dd4afcc22
Revises: 275df7dadd97
Create Date: 2026-11-11 04:59:13.047446

"""
from alembic import op
import sqlalchemy as sa
import sqlmodel.sql.sqltypes


# revision identifiers, used by Alembic.
revision = '724dd4afcc22'
down_revision = '275df7dadd97'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('expenses',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('user_id', sa.Uuid(), nullable=False),
    sa.Column('amount', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('category', sqlmodel.sql.sqltypes.AutoString(length=50), nullable=False),
    sa.Column('description', sqlmodel.sql.sqltypes.AutoString(), nullable=True),
    sa.Column('date', sa.Date(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_expenses_user_date', 'expenses', ['user_id', 'date'], unique=False)
    op.create_index(op.f('ix_expenses_user_id'), 'expenses', ['user_id'], unique=False)
    op.create_table('incomes',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('user_id', sa.Uuid(), nullable=False),
    sa.Column('amount', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('source', sqlmodel.sql.sqltypes.AutoString(length=50), nullable=False),
    sa.Column('description', sqlmodel.sql.sqltypes.AutoString(), nullable=True),
    sa.Column('date', sa.Date(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_incomes_user_date', 'incomes', ['user_id', 'date'], unique=False)
    op.create_index(op.f('ix_incomes_user_id'), 'incomes', ['user_id'], unique=False)
    op.create_table('monthly_summaries',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('user_id', sa.Uuid(), nullable=False),
    sa.Column('year', sa.Integer(), nullable=False),
    sa.Column('month', sa.Integer(), nullable=False),
    sa.Column('total_income', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('total_expenses', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('monthly_savings', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('cumulative_savings', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('report_generated', sa.Boolean(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('user_id', 'year', 'month', name='uq_summary_user_month')
    )
    op.create_index(op.f('ix_monthly_summaries_user_id'), 'monthly_summaries', ['user_id'], unique=False)
    op.create_table('zakat_records',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('user_id', sa.Uuid(), nullable=False),
    sa.Column('hawl_start_date', sa.Date(), nullable=False),
    sa.Column('zakat_due_date', sa.Date(), nullable=False),
    sa.Column('savings_at_hawl', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('nisab_value_at_hawl', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('zakat_amount', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('paid', sa.Boolean(), nullable=False),
    sa.Column('paid_date', sa.Date(), nullable=True),
    sa.Column('paid_amount', sa.Numeric(precision=14, scale=2), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('user_id', 'hawl_start_date', name='uq_zakat_user_hawl')
    )
    op.create_index(op.f('ix_zakat_records_user_id'), 'zakat_records', ['user_id'], unique=False)
    op.add_column('users', sa.Column('monthly_income', sa.Float(), nullable=False, server_default='0'))
    op.add_column('users', sa.Column('zakatable_assets', sa.Float(), nullable=False, server_default='0'))
    op.add_column('users', sa.Column('hawl_start_date', sa.Date(), nullable=True))
    op.add_column('users', sa.Column('hawl_broken', sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column('users', sa.Column('timezone', sqlmodel.sql.sqltypes.AutoString(length=64), nullable=False, server_default='Asia/Karachi'))
    op.add_column('users', sa.Column('is_demo', sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column('users', sa.Column('reminder_enabled', sa.Boolean(), nullable=False, server_default=sa.true()))
    op.create_index(op.f('ix_users_is_demo'), 'users', ['is_demo'], unique=False)


def downgrade():
    op.drop_index(op.f('ix_users_is_demo'), table_name='users')
    op.drop_column('users', 'reminder_enabled')
    op.drop_column('users', 'is_demo')
    op.drop_column('users', 'timezone')
    op.drop_column('users', 'hawl_broken')
    op.drop_column('users', 'hawl_start_date')
    op.drop_column('users', 'zakatable_assets')
    op.drop_column('users', 'monthly_income')
    op.drop_index(op.f('ix_zakat_records_user_id'), table_name='zakat_records')
    op.drop_table('zakat_records')
    op.drop_index(op.f('ix_monthly_summaries_user_id'), table_name='monthly_summaries')
    op.drop_table('monthly_summaries')
    op.drop_index(op.f('ix_incomes_user_id'), table_name='incomes')
    op.drop_index('ix_incomes_user_date', table_name='incomes')
    op.drop_table('incomes')
    op.drop_index(op.f('ix_expenses_user_id'), table_name='expenses')
    op.drop_index('ix_expenses_user_date', table_name='expenses')
    op.drop_table('expenses')
