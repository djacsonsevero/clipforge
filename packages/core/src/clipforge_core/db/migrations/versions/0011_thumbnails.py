"""add thumbnail text to candidates and the thumbnail file to clips

Revision ID: 0011
Revises: 0010
"""

import sqlalchemy as sa
from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("clip_candidates", sa.Column("thumbnail_text", sa.Text(), nullable=True))
    op.add_column("clip_candidates", sa.Column("thumbnail_keyword", sa.Text(), nullable=True))
    op.add_column("clips", sa.Column("thumbnail_storage_key", sa.String(300), nullable=True))
    op.add_column("clips", sa.Column("thumbnail_text", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("clips", "thumbnail_text")
    op.drop_column("clips", "thumbnail_storage_key")
    op.drop_column("clip_candidates", "thumbnail_keyword")
    op.drop_column("clip_candidates", "thumbnail_text")
