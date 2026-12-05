"""add review fields to clips

Revision ID: 0013
Revises: 0012
"""

import sqlalchemy as sa
from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("clips", sa.Column("reviewed_by", sa.Uuid(), nullable=True))
    op.add_column("clips", sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column(
        "clips",
        sa.Column(
            "contains_synthetic_media", sa.Boolean(), server_default=sa.false(), nullable=False
        ),
    )
    op.create_foreign_key(
        op.f("fk_clips_reviewed_by_users"),
        "clips",
        "users",
        ["reviewed_by"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint(op.f("fk_clips_reviewed_by_users"), "clips", type_="foreignkey")
    op.drop_column("clips", "contains_synthetic_media")
    op.drop_column("clips", "reviewed_at")
    op.drop_column("clips", "reviewed_by")
