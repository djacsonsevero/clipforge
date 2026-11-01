"""create source videos, jobs and quota usage

Revision ID: 0003
Revises: 0002
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "source_videos",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("source_id", sa.Uuid(), nullable=False),
        sa.Column("source_video_id", sa.String(length=64), nullable=False),
        sa.Column("source_url", sa.String(length=2048), nullable=False),
        sa.Column("source_channel", sa.Text(), nullable=True),
        sa.Column("source_channel_id", sa.String(length=64), nullable=True),
        sa.Column("title", sa.Text(), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("duration_seconds", sa.Integer(), nullable=True),
        sa.Column("platform_license", sa.String(length=40), nullable=True),
        sa.Column("licensed_content", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("permission_status", sa.String(length=20), nullable=False),
        sa.Column("license_type", sa.String(length=40), nullable=False),
        sa.Column("permission_reference", sa.Text(), nullable=True),
        sa.Column("permission_id", sa.BigInteger(), nullable=True),
        sa.Column("processing_status", sa.String(length=30), nullable=False),
        sa.Column("rejection_reason", sa.String(length=40), nullable=True),
        sa.Column("relevance_score", sa.Integer(), nullable=True),
        sa.Column("relevance_breakdown", postgresql.JSONB(), nullable=True),
        sa.Column("metadata_refreshed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("metadata_purged_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("unavailable_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "processing_status IN ('DISCOVERED', 'AUTHORIZED', 'AWAITING_ASSET', 'DOWNLOADING', "
            "'DOWNLOADED', 'TRANSCRIBING', 'TRANSCRIBED', 'ANALYZING', 'CANDIDATES_FOUND', "
            "'REJECTED', 'FAILED')",
            name=op.f("ck_source_videos_processing_status_valid"),
        ),
        sa.CheckConstraint(
            "relevance_score IS NULL OR relevance_score BETWEEN 0 AND 100",
            name=op.f("ck_source_videos_relevance_score_range"),
        ),
        sa.ForeignKeyConstraint(
            ["permission_id"],
            ["source_permissions.id"],
            name=op.f("fk_source_videos_permission_id_source_permissions"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["source_id"],
            ["sources.id"],
            name=op.f("fk_source_videos_source_id_sources"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_source_videos")),
        sa.UniqueConstraint(
            "source_id", "source_video_id", name=op.f("uq_source_videos_source_id_source_video_id")
        ),
    )
    op.create_index(
        op.f("ix_source_videos_processing_status"), "source_videos", ["processing_status"]
    )
    op.create_index(
        op.f("ix_source_videos_metadata_refreshed_at"), "source_videos", ["metadata_refreshed_at"]
    )

    op.create_table(
        "processing_jobs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("job_type", sa.String(length=60), nullable=False),
        sa.Column("entity_type", sa.String(length=40), nullable=True),
        sa.Column("entity_id", sa.String(length=64), nullable=True),
        sa.Column("celery_task_id", sa.String(length=64), nullable=True),
        sa.Column("queue", sa.String(length=20), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("priority", sa.Integer(), server_default=sa.text("5"), nullable=False),
        sa.Column("attempt", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("max_attempts", sa.Integer(), nullable=False),
        sa.Column("timeout_seconds", sa.Integer(), nullable=False),
        sa.Column("error_type", sa.String(length=60), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("result", postgresql.JSONB(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.Column("cost_usd", sa.Numeric(12, 6), server_default=sa.text("0"), nullable=False),
        sa.Column("idempotency_key", sa.String(length=200), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "status IN ('QUEUED', 'RUNNING', 'RETRYING', 'SUCCEEDED', 'FAILED', 'SKIPPED')",
            name=op.f("ck_processing_jobs_status_valid"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_processing_jobs")),
        sa.UniqueConstraint("idempotency_key", name=op.f("uq_processing_jobs_idempotency_key")),
    )
    op.create_index("ix_processing_jobs_entity", "processing_jobs", ["entity_type", "entity_id"])
    op.create_index(op.f("ix_processing_jobs_status"), "processing_jobs", ["status"])

    op.create_table(
        "processing_logs",
        sa.Column("id", sa.BigInteger(), sa.Identity(), nullable=False),
        sa.Column("job_id", sa.Uuid(), nullable=False),
        sa.Column("level", sa.String(length=10), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("context", postgresql.JSONB(), nullable=True),
        sa.Column(
            "logged_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["job_id"],
            ["processing_jobs.id"],
            name=op.f("fk_processing_logs_job_id_processing_jobs"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_processing_logs")),
    )
    op.create_index(op.f("ix_processing_logs_job_id"), "processing_logs", ["job_id"])

    op.create_table(
        "api_quota_usage",
        sa.Column("provider", sa.String(length=40), nullable=False),
        sa.Column("usage_date", sa.Date(), nullable=False),
        sa.Column("units", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("calls", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("exhausted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.PrimaryKeyConstraint("provider", "usage_date", name=op.f("pk_api_quota_usage")),
    )


def downgrade() -> None:
    op.drop_table("api_quota_usage")
    op.drop_index(op.f("ix_processing_logs_job_id"), table_name="processing_logs")
    op.drop_table("processing_logs")
    op.drop_index(op.f("ix_processing_jobs_status"), table_name="processing_jobs")
    op.drop_index("ix_processing_jobs_entity", table_name="processing_jobs")
    op.drop_table("processing_jobs")
    op.drop_index(op.f("ix_source_videos_metadata_refreshed_at"), table_name="source_videos")
    op.drop_index(op.f("ix_source_videos_processing_status"), table_name="source_videos")
    op.drop_table("source_videos")
