"""create video assets and transcripts

Revision ID: 0004
Revises: 0003
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("processing_jobs", sa.Column("payload", postgresql.JSONB(), nullable=True))
    op.create_table(
        "video_assets",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("source_video_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column("acquisition_method", sa.String(length=30), nullable=False),
        sa.Column("acquired_from", sa.Text(), nullable=True),
        sa.Column("acquired_by", sa.Uuid(), nullable=True),
        sa.Column("storage_key", sa.String(length=500), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("codec", sa.String(length=40), nullable=True),
        sa.Column("width", sa.Integer(), nullable=True),
        sa.Column("height", sa.Integer(), nullable=True),
        sa.Column("duration_seconds", sa.Integer(), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "kind IN ('original', 'audio')", name=op.f("ck_video_assets_kind_valid")
        ),
        sa.CheckConstraint(
            "acquisition_method IN ('manual_upload', 'direct_url', 'derived')",
            name=op.f("ck_video_assets_acquisition_method_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["acquired_by"],
            ["users.id"],
            name=op.f("fk_video_assets_acquired_by_users"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["source_video_id"],
            ["source_videos.id"],
            name=op.f("fk_video_assets_source_video_id_source_videos"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_video_assets")),
        sa.UniqueConstraint(
            "source_video_id", "kind", name=op.f("uq_video_assets_source_video_id_kind")
        ),
        sa.UniqueConstraint("storage_key", name=op.f("uq_video_assets_storage_key")),
    )
    op.create_index(op.f("ix_video_assets_source_video_id"), "video_assets", ["source_video_id"])
    op.create_index(
        "uq_video_assets_original_sha256",
        "video_assets",
        ["sha256"],
        unique=True,
        postgresql_where=sa.text("kind = 'original'"),
    )

    op.create_table(
        "transcripts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("source_video_id", sa.Uuid(), nullable=False),
        sa.Column("engine", sa.String(length=40), nullable=False),
        sa.Column("model", sa.String(length=80), nullable=False),
        sa.Column("language", sa.String(length=16), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("avg_confidence", sa.Float(), nullable=True),
        sa.Column("processing_seconds", sa.Integer(), nullable=True),
        sa.Column("cost_usd", sa.Numeric(12, 6), server_default=sa.text("0"), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["source_video_id"],
            ["source_videos.id"],
            name=op.f("fk_transcripts_source_video_id_source_videos"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_transcripts")),
    )
    op.create_index(op.f("ix_transcripts_source_video_id"), "transcripts", ["source_video_id"])
    op.create_index(
        "uq_transcripts_active_video",
        "transcripts",
        ["source_video_id"],
        unique=True,
        postgresql_where=sa.text("is_active"),
    )

    op.create_table(
        "transcript_segments",
        sa.Column("id", sa.BigInteger(), sa.Identity(), nullable=False),
        sa.Column("transcript_id", sa.Uuid(), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("start_ms", sa.Integer(), nullable=False),
        sa.Column("end_ms", sa.Integer(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=True),
        sa.Column("speaker", sa.String(length=40), nullable=True),
        sa.Column("words", postgresql.JSONB(), nullable=False),
        sa.CheckConstraint(
            "end_ms > start_ms", name=op.f("ck_transcript_segments_end_after_start")
        ),
        sa.ForeignKeyConstraint(
            ["transcript_id"],
            ["transcripts.id"],
            name=op.f("fk_transcript_segments_transcript_id_transcripts"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_transcript_segments")),
        sa.UniqueConstraint(
            "transcript_id", "seq", name=op.f("uq_transcript_segments_transcript_id_seq")
        ),
    )
    op.create_index(
        "ix_transcript_segments_start", "transcript_segments", ["transcript_id", "start_ms"]
    )


def downgrade() -> None:
    op.drop_index("ix_transcript_segments_start", table_name="transcript_segments")
    op.drop_table("transcript_segments")
    op.drop_index("uq_transcripts_active_video", table_name="transcripts")
    op.drop_index(op.f("ix_transcripts_source_video_id"), table_name="transcripts")
    op.drop_table("transcripts")
    op.drop_index("uq_video_assets_original_sha256", table_name="video_assets")
    op.drop_index(op.f("ix_video_assets_source_video_id"), table_name="video_assets")
    op.drop_table("video_assets")
    op.drop_column("processing_jobs", "payload")
