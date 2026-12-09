"""novels: series.media and installed novel plugins

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-09 20:00:00
"""
from alembic import op
import sqlalchemy as sa
import honkura.models


revision = '0006'
down_revision = '0005'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table('series') as batch:
        batch.add_column(sa.Column('media', sa.String(length=16), nullable=False, server_default='manga'))
    op.create_table('novel_plugin',
    sa.Column('id', sa.String(length=100), nullable=False),
    sa.Column('name', sa.String(length=200), nullable=False),
    sa.Column('site', sa.String(length=500), nullable=True),
    sa.Column('lang', sa.String(length=64), nullable=True),
    sa.Column('version', sa.String(length=64), nullable=False),
    sa.Column('repo_url', sa.String(length=1000), nullable=True),
    sa.Column('icon_url', sa.String(length=1000), nullable=True),
    sa.Column('installed_at', honkura.models.UTCDateTime(), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )


def downgrade() -> None:
    op.drop_table('novel_plugin')
    with op.batch_alter_table('series') as batch:
        batch.drop_column('media')
