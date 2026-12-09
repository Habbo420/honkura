"""catalogue: server settings, check errors on series sources

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-09 16:00:00
"""
from alembic import op
import sqlalchemy as sa
import honkura.models


revision = '0004'
down_revision = '0003'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('app_setting',
    sa.Column('key', sa.String(length=100), nullable=False),
    sa.Column('value', sa.JSON(), nullable=False),
    sa.Column('updated_at', honkura.models.UTCDateTime(), nullable=False),
    sa.PrimaryKeyConstraint('key')
    )
    with op.batch_alter_table('series_source', schema=None) as batch_op:
        batch_op.add_column(sa.Column('last_error', sa.String(length=1000), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('series_source', schema=None) as batch_op:
        batch_op.drop_column('last_error')
    op.drop_table('app_setting')
