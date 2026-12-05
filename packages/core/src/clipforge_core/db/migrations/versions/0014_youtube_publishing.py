"""create youtube channels and publications

Revision ID: 0014
Revises: 0013
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None


def _timestamps() -> list[sa.Column]:  # type: ignore[type-arg]
    return [
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    ]


def upgrade() -> None:
    op.create_table(
        "youtube_channels",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("channel_external_id", sa.String(64), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("encrypted_refresh_token", sa.Text(), nullable=False),
        sa.Column("scopes", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("authorized_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("channel_profile_id", sa.Uuid(), nullable=True),
        sa.Column("is_active", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        *_timestamps(),
        sa.ForeignKeyConstraint(
            ["channel_profile_id"],
            ["channel_profiles.id"],
            name=op.f("fk_youtube_channels_channel_profile_id_channel_profiles"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
            name=op.f("fk_youtube_channels_created_by_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_youtube_channels")),
        sa.UniqueConstraint(
            "channel_external_id", name=op.f("uq_youtube_channels_channel_external_id")
        ),
        sa.UniqueConstraint(
            "channel_profile_id", name=op.f("uq_youtube_channels_channel_profile_id")
        ),
    )
    op.create_table(
        "youtube_publications",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("clip_id", sa.Uuid(), nullable=False),
        sa.Column("youtube_channel_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("upload_key", sa.String(100), nullable=False),
        sa.Column("upload_session_uri", sa.Text(), nullable=True),
        sa.Column("youtube_video_id", sa.String(32), nullable=True),
        sa.Column("privacy_status", sa.String(20), nullable=True),
        sa.Column("publish_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("uploaded_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("thumbnail_set", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("captions_set", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("permission_snapshot", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        *_timestamps(),
        sa.CheckConstraint(
            "status IN ('QUEUED', 'UPLOADING', 'WAITING_QUOTA', 'PUBLISHED', 'FAILED')",
            name=op.f("ck_youtube_publications_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["clip_id"],
            ["clips.id"],
            name=op.f("fk_youtube_publications_clip_id_clips"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["youtube_channel_id"],
            ["youtube_channels.id"],
            name=op.f("fk_youtube_publications_youtube_channel_id_youtube_channels"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
            name=op.f("fk_youtube_publications_created_by_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_youtube_publications")),
        sa.UniqueConstraint("clip_id", name=op.f("uq_youtube_publications_clip_id")),
        sa.UniqueConstraint("upload_key", name=op.f("uq_youtube_publications_upload_key")),
        sa.UniqueConstraint(
            "youtube_video_id", name=op.f("uq_youtube_publications_youtube_video_id")
        ),
    )
    op.create_index(op.f("ix_youtube_publications_status"), "youtube_publications", ["status"])
    op.create_index(
        op.f("ix_youtube_publications_youtube_channel_id"),
        "youtube_publications",
        ["youtube_channel_id"],
    )


def downgrade() -> None:
    op.drop_table("youtube_publications")
    op.drop_table("youtube_channels")
