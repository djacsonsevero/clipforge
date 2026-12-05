"""long cuts: summary and chapters on clip candidates

Revision ID: 0008
Revises: 0007
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("clip_candidates", sa.Column("summary", sa.Text(), nullable=True))
    op.add_column(
        "clip_candidates",
        sa.Column(
            "chapters",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
    )
    # Corte longo é ancorado só no início e no fim; o "contexto" do formato curto fica opcional.
    op.alter_column("clip_candidates", "setup", existing_type=sa.Text(), nullable=True)


def downgrade() -> None:
    op.execute("UPDATE clip_candidates SET setup = '' WHERE setup IS NULL")
    op.alter_column("clip_candidates", "setup", existing_type=sa.Text(), nullable=False)
    op.drop_column("clip_candidates", "chapters")
    op.drop_column("clip_candidates", "summary")
