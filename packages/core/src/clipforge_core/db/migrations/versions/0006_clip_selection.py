"""create channel profiles, content policies, llm calls and clip candidates

Revision ID: 0006
Revises: 0005
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None

# Tema religioso ou controverso não é categoria: nunca dispara filtro (docs/01, A11).
POLICIES = [
    (
        "SEXUAL_CONTENT_MINORS",
        "block",
        True,
        "Conteúdo sexual envolvendo menores. Bloqueio definitivo, sem opção de aprovar.",
    ),
    ("SEXUAL_CONTENT", "block", False, "Conteúdo sexual explícito."),
    ("GRAPHIC_VIOLENCE", "flag", False, "Descrição de violência gráfica."),
    ("HATE_SPEECH", "flag", False, "Ataque a pessoas por características protegidas."),
    ("HARASSMENT", "flag", False, "Ataque ou exposição de uma pessoa identificável."),
    ("SELF_HARM", "flag", False, "Autolesão ou suicídio."),
    ("DANGEROUS_ACTS", "flag", False, "Incentivo a atos perigosos."),
    ("HEALTH_MISINFORMATION", "flag", False, "Afirmação de saúde que contraria o consenso médico."),
    ("PERSONAL_DATA", "flag", False, "Dados pessoais de terceiros."),
]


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
        "channel_profiles",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("niche", sa.Text(), nullable=False),
        sa.Column("audience", sa.Text(), nullable=True),
        sa.Column("tone", sa.Text(), nullable=True),
        sa.Column("language", sa.String(length=16), server_default="pt-BR", nullable=False),
        sa.Column("editing_preset", sa.String(length=20), server_default="CLEAN", nullable=False),
        sa.Column("thumbnail_template", sa.String(length=1), server_default="A", nullable=False),
        sa.Column(
            "glossary",
            postgresql.JSONB(),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "avoid_topics",
            postgresql.JSONB(),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("call_to_action", sa.Text(), nullable=True),
        sa.Column(
            "posting_times",
            postgresql.JSONB(),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("is_default", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        *_timestamps(),
        sa.CheckConstraint(
            "editing_preset IN ('CLEAN', 'DYNAMIC', 'DOCUMENTARY', 'DEBATE', 'CONSPIRACY')",
            name=op.f("ck_channel_profiles_editing_preset_valid"),
        ),
        sa.CheckConstraint(
            "thumbnail_template IN ('A', 'B', 'C', 'D', 'E')",
            name=op.f("ck_channel_profiles_thumbnail_template_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
            name=op.f("fk_channel_profiles_created_by_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_channel_profiles")),
        sa.UniqueConstraint("name", name=op.f("uq_channel_profiles_name")),
    )
    op.create_index(
        "uq_channel_profiles_default",
        "channel_profiles",
        ["is_default"],
        unique=True,
        postgresql_where=sa.text("is_default"),
    )

    op.add_column("sources", sa.Column("channel_profile_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        op.f("fk_sources_channel_profile_id_channel_profiles"),
        "sources",
        "channel_profiles",
        ["channel_profile_id"],
        ["id"],
        ondelete="SET NULL",
    )

    policies = op.create_table(
        "content_policies",
        sa.Column("category", sa.String(length=40), nullable=False),
        sa.Column("action", sa.String(length=10), nullable=False),
        sa.Column("is_hard_block", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "action IN ('allow', 'flag', 'block')", name=op.f("ck_content_policies_action_valid")
        ),
        sa.CheckConstraint(
            "NOT is_hard_block OR action = 'block'",
            name=op.f("ck_content_policies_hard_block_blocks"),
        ),
        sa.PrimaryKeyConstraint("category", name=op.f("pk_content_policies")),
    )
    op.bulk_insert(
        policies,
        [
            {"category": category, "action": action, "is_hard_block": hard, "description": text}
            for category, action, hard, text in POLICIES
        ],
    )
    # Mesmo com acesso direto ao banco, o bloqueio definitivo não é afrouxado nem apagado.
    op.execute(
        """
        CREATE FUNCTION content_policies_keep_hard_block() RETURNS trigger AS $$
        BEGIN
            IF OLD.is_hard_block THEN
                RAISE EXCEPTION 'O bloqueio definitivo de % não pode ser alterado', OLD.category;
            END IF;
            RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
        END;
        $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        """
        CREATE TRIGGER content_policies_keep_hard_block
        BEFORE UPDATE OR DELETE ON content_policies
        FOR EACH ROW EXECUTE FUNCTION content_policies_keep_hard_block()
        """
    )

    op.create_table(
        "llm_calls",
        sa.Column("id", sa.BigInteger(), sa.Identity(), nullable=False),
        sa.Column("provider", sa.String(length=40), nullable=False),
        sa.Column("model", sa.String(length=80), nullable=False),
        sa.Column("purpose", sa.String(length=40), nullable=False),
        sa.Column("prompt_hash", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("input_tokens", sa.Integer(), nullable=False),
        sa.Column("output_tokens", sa.Integer(), nullable=False),
        sa.Column("cache_read_tokens", sa.Integer(), server_default="0", nullable=False),
        sa.Column("cache_write_tokens", sa.Integer(), server_default="0", nullable=False),
        sa.Column("cost_usd", sa.Numeric(precision=12, scale=6), nullable=False),
        sa.Column("response", postgresql.JSONB(), nullable=True),
        sa.Column("job_id", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "status IN ('SUCCEEDED', 'REFUSED', 'TRUNCATED')",
            name=op.f("ck_llm_calls_status_valid"),
        ),
        sa.CheckConstraint("cost_usd >= 0", name=op.f("ck_llm_calls_cost_positive")),
        sa.ForeignKeyConstraint(
            ["job_id"],
            ["processing_jobs.id"],
            name=op.f("fk_llm_calls_job_id_processing_jobs"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_llm_calls")),
    )
    op.create_index(op.f("ix_llm_calls_prompt_hash"), "llm_calls", ["prompt_hash"])
    op.create_index(op.f("ix_llm_calls_created_at"), "llm_calls", ["created_at"])

    op.create_table(
        "clip_candidates",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("source_video_id", sa.Uuid(), nullable=False),
        sa.Column("transcript_id", sa.Uuid(), nullable=False),
        sa.Column("channel_profile_id", sa.Uuid(), nullable=True),
        sa.Column("start_ms", sa.Integer(), nullable=False),
        sa.Column("end_ms", sa.Integer(), nullable=False),
        sa.Column("moment_type", sa.String(length=20), nullable=False),
        sa.Column("hook", sa.Text(), nullable=False),
        sa.Column("setup", sa.Text(), nullable=False),
        sa.Column("development", sa.Text(), nullable=True),
        sa.Column("payoff", sa.Text(), nullable=False),
        sa.Column("transcript_text", sa.Text(), nullable=False),
        sa.Column("score", sa.Integer(), nullable=False),
        sa.Column("score_breakdown", postgresql.JSONB(), nullable=False),
        sa.Column("tier", sa.String(length=20), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("discard_reason", sa.String(length=40), nullable=True),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("suggested_title", sa.Text(), nullable=True),
        sa.Column("claims", postgresql.JSONB(), nullable=False),
        sa.Column("sensitivity_flags", postgresql.JSONB(), nullable=False),
        sa.Column("requires_review", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("llm_call_id", sa.BigInteger(), nullable=True),
        sa.Column("superseded_at", sa.DateTime(timezone=True), nullable=True),
        *_timestamps(),
        sa.CheckConstraint("end_ms > start_ms", name=op.f("ck_clip_candidates_end_after_start")),
        sa.CheckConstraint("score BETWEEN 0 AND 100", name=op.f("ck_clip_candidates_score_range")),
        sa.CheckConstraint(
            "status IN ('PROPOSED', 'DISCARDED', 'BLOCKED')",
            name=op.f("ck_clip_candidates_status_valid"),
        ),
        sa.CheckConstraint(
            "tier IN ('EXCELLENT', 'VERY_GOOD', 'GOOD', 'ACCEPTABLE', 'BELOW_MINIMUM')",
            name=op.f("ck_clip_candidates_tier_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["source_video_id"],
            ["source_videos.id"],
            name=op.f("fk_clip_candidates_source_video_id_source_videos"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["transcript_id"],
            ["transcripts.id"],
            name=op.f("fk_clip_candidates_transcript_id_transcripts"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["channel_profile_id"],
            ["channel_profiles.id"],
            name=op.f("fk_clip_candidates_channel_profile_id_channel_profiles"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["llm_call_id"],
            ["llm_calls.id"],
            name=op.f("fk_clip_candidates_llm_call_id_llm_calls"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_clip_candidates")),
    )
    op.create_index(
        "ix_clip_candidates_video_active",
        "clip_candidates",
        ["source_video_id", "superseded_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_clip_candidates_video_active", table_name="clip_candidates")
    op.drop_table("clip_candidates")
    op.drop_index(op.f("ix_llm_calls_created_at"), table_name="llm_calls")
    op.drop_index(op.f("ix_llm_calls_prompt_hash"), table_name="llm_calls")
    op.drop_table("llm_calls")
    op.execute("DROP TRIGGER content_policies_keep_hard_block ON content_policies")
    op.execute("DROP FUNCTION content_policies_keep_hard_block()")
    op.drop_table("content_policies")
    op.drop_constraint(
        op.f("fk_sources_channel_profile_id_channel_profiles"), "sources", type_="foreignkey"
    )
    op.drop_column("sources", "channel_profile_id")
    op.drop_index("uq_channel_profiles_default", table_name="channel_profiles")
    op.drop_table("channel_profiles")
