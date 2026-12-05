"""add progress to processing jobs

Revision ID: 0007
Revises: 0006
"""

import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("processing_jobs", sa.Column("progress", sa.Float(), nullable=True))
    op.create_check_constraint(
        op.f("ck_processing_jobs_progress_range"),
        "processing_jobs",
        "progress IS NULL OR progress BETWEEN 0 AND 1",
    )


def downgrade() -> None:
    op.drop_constraint(op.f("ck_processing_jobs_progress_range"), "processing_jobs", type_="check")
    op.drop_column("processing_jobs", "progress")
