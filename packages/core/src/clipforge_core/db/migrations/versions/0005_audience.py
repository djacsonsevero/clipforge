"""add audience signal to source videos

Revision ID: 0005
Revises: 0004
"""

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("source_videos", sa.Column("view_count", sa.BigInteger(), nullable=True))
    op.add_column("source_videos", sa.Column("outlier_ratio", sa.Float(), nullable=True))
    op.create_check_constraint(
        op.f("ck_source_videos_view_count_positive"),
        "source_videos",
        "view_count IS NULL OR view_count >= 0",
    )
    op.create_check_constraint(
        op.f("ck_source_videos_outlier_ratio_positive"),
        "source_videos",
        "outlier_ratio IS NULL OR outlier_ratio >= 0",
    )
    # A mediana é calculada por canal a cada página da descoberta.
    op.create_index(
        op.f("ix_source_videos_source_channel_id"), "source_videos", ["source_channel_id"]
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_source_videos_source_channel_id"), table_name="source_videos")
    op.drop_constraint(
        op.f("ck_source_videos_outlier_ratio_positive"), "source_videos", type_="check"
    )
    op.drop_constraint(op.f("ck_source_videos_view_count_positive"), "source_videos", type_="check")
    op.drop_column("source_videos", "outlier_ratio")
    op.drop_column("source_videos", "view_count")
