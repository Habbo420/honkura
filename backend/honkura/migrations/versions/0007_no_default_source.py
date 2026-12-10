"""remove the built-in MangaDex source (extensions, websites and torrents are used instead)

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-10 13:00:00
"""
from alembic import op


revision = '0007'
down_revision = '0006'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Series and downloaded chapters stay; only the source and its links go.
    ids = "(SELECT id FROM source WHERE adapter = 'mangadex')"
    op.execute(f"DELETE FROM chapter_source WHERE source_id IN {ids}")
    op.execute(f"DELETE FROM series_source WHERE source_id IN {ids}")
    op.execute("DELETE FROM source WHERE adapter = 'mangadex'")


def downgrade() -> None:
    pass
