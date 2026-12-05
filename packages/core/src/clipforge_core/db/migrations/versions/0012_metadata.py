"""add title options, description and authenticity report

Revision ID: 0012
Revises: 0011
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def _jsonb_list(name: str) -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(
        name,
        postgresql.JSONB(astext_type=sa.Text()),
        server_default=sa.text("'[]'::jsonb"),
        nullable=False,
    )


def upgrade() -> None:
    op.add_column("clip_candidates", _jsonb_list("title_options"))
    op.add_column("clips", _jsonb_list("title_options"))
    op.add_column("clips", sa.Column("description", sa.Text(), nullable=True))
    op.add_column(
        "clips", sa.Column("authenticity", postgresql.JSONB(astext_type=sa.Text()), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("clips", "authenticity")
    op.drop_column("clips", "description")
    op.drop_column("clips", "title_options")
    op.drop_column("clip_candidates", "title_options")
