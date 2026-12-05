"""create clips and add brand settings to channel profiles

Revision ID: 0009
Revises: 0008
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None

STATUSES = (
    "'EDITING', 'RENDERED', 'READY_FOR_REVIEW', 'APPROVED', 'SCHEDULED', "
    "'PUBLISHED', 'REJECTED', 'FAILED'"
)


def upgrade() -> None:
    op.add_column(
        "channel_profiles",
        sa.Column(
            "brand_colors",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
    )
    op.add_column("channel_profiles", sa.Column("brand_icon", sa.String(200), nullable=True))
    op.create_table(
        "clips",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("candidate_id", sa.Uuid(), nullable=False),
        sa.Column("source_video_id", sa.Uuid(), nullable=False),
        sa.Column("channel_profile_id", sa.Uuid(), nullable=True),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("start_ms", sa.Integer(), nullable=False),
        sa.Column("end_ms", sa.Integer(), nullable=False),
        sa.Column(
            "chapters",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("version", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("render_storage_key", sa.String(300), nullable=True),
        sa.Column("width", sa.Integer(), nullable=True),
        sa.Column("height", sa.Integer(), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.Column("size_bytes", sa.BigInteger(), nullable=True),
        sa.Column("sha256", sa.String(64), nullable=True),
        sa.Column("qc_report", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("render_settings", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("rejection_reason", sa.Text(), nullable=True),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint("end_ms > start_ms", name=op.f("ck_clips_end_after_start")),
        sa.CheckConstraint(f"status IN ({STATUSES})", name=op.f("ck_clips_status_valid")),
        sa.ForeignKeyConstraint(
            ["candidate_id"],
            ["clip_candidates.id"],
            name=op.f("fk_clips_candidate_id_clip_candidates"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["source_video_id"],
            ["source_videos.id"],
            name=op.f("fk_clips_source_video_id_source_videos"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["channel_profile_id"],
            ["channel_profiles.id"],
            name=op.f("fk_clips_channel_profile_id_channel_profiles"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
            name=op.f("fk_clips_created_by_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_clips")),
        sa.UniqueConstraint("candidate_id", name=op.f("uq_clips_candidate_id")),
    )
    op.create_index(op.f("ix_clips_source_video_id"), "clips", ["source_video_id"])
    op.create_index(op.f("ix_clips_status"), "clips", ["status"])


def downgrade() -> None:
    op.drop_index(op.f("ix_clips_status"), table_name="clips")
    op.drop_index(op.f("ix_clips_source_video_id"), table_name="clips")
    op.drop_table("clips")
    op.drop_column("channel_profiles", "brand_icon")
    op.drop_column("channel_profiles", "brand_colors")
