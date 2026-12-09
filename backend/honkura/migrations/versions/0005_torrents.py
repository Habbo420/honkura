"""torrents: import inbox

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-09 17:00:00
"""
from alembic import op
import sqlalchemy as sa
import honkura.models


revision = '0005'
down_revision = '0004'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('import_inbox',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=True),
    sa.Column('job_id', sa.Integer(), nullable=True),
    sa.Column('path', sa.String(length=1000), nullable=False),
    sa.Column('original_name', sa.String(length=1000), nullable=False),
    sa.Column('format', sa.String(length=16), nullable=False),
    sa.Column('size', sa.Integer(), nullable=False),
    sa.Column('guessed_title', sa.String(length=500), nullable=True),
    sa.Column('guessed_authors', sa.JSON(), nullable=False),
    sa.Column('reason', sa.String(length=1000), nullable=True),
    sa.Column('candidates', sa.JSON(), nullable=False),
    sa.Column('state', sa.String(length=16), nullable=False),
    sa.Column('book_id', sa.Integer(), nullable=True),
    sa.Column('created_at', honkura.models.UTCDateTime(), nullable=False),
    sa.ForeignKeyConstraint(['book_id'], ['book.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['job_id'], ['job.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['user_id'], ['user.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_import_inbox_user_id', 'import_inbox', ['user_id'], unique=False)


def downgrade() -> None:
    op.drop_index('ix_import_inbox_user_id', table_name='import_inbox')
    op.drop_table('import_inbox')
