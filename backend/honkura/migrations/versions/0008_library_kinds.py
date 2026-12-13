"""each person can hide manga/comics or books from their own library

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-13 09:00:00
"""
from alembic import op
import sqlalchemy as sa


revision = '0008'
down_revision = '0007'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table('user') as batch:
        batch.add_column(sa.Column('show_manga', sa.Boolean(), nullable=False, server_default='1'))
        batch.add_column(sa.Column('show_books', sa.Boolean(), nullable=False, server_default='1'))


def downgrade() -> None:
    with op.batch_alter_table('user') as batch:
        batch.drop_column('show_books')
        batch.drop_column('show_manga')
