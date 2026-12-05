"""Perfis de canal, políticas de conteúdo, chamadas de IA, candidatos e cortes (Fases 5 e 6)."""

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    false,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from clipforge_core.db.base import Base, TimestampMixin


class ChannelProfile(TimestampMixin, Base):
    """O canal de destino: nicho, tom e estilo que a seleção de cortes deve seguir."""

    __tablename__ = "channel_profiles"
    __table_args__ = (
        CheckConstraint(
            "editing_preset IN ('CLEAN', 'DYNAMIC', 'DOCUMENTARY', 'DEBATE', 'CONSPIRACY')",
            name="editing_preset_valid",
        ),
        CheckConstraint(
            "thumbnail_template IN ('A', 'B', 'C', 'D', 'E')", name="thumbnail_template_valid"
        ),
        # No máximo um perfil padrão: é o usado pelas fontes sem perfil próprio.
        Index(
            "uq_channel_profiles_default",
            "is_default",
            unique=True,
            postgresql_where=text("is_default"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(120), unique=True)
    niche: Mapped[str] = mapped_column(Text)
    audience: Mapped[str | None] = mapped_column(Text)
    tone: Mapped[str | None] = mapped_column(Text)
    language: Mapped[str] = mapped_column(String(16), server_default=text("'pt-BR'"))
    editing_preset: Mapped[str] = mapped_column(String(20), server_default=text("'CLEAN'"))
    thumbnail_template: Mapped[str] = mapped_column(String(1), server_default=text("'A'"))
    # Nomes próprios e termos que a transcrição e a legenda precisam grafar certo.
    glossary: Mapped[list[str]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    # Temas que este canal prefere não publicar. Não substitui a política de conteúdo.
    avoid_topics: Mapped[list[str]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    call_to_action: Mapped[str | None] = mapped_column(Text)
    # Horários locais preferidos, como "18:00"; o calendário usa na Fase 11.
    posting_times: Mapped[list[str]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    is_default: Mapped[bool] = mapped_column(Boolean, server_default=false())
    # Identidade visual usada pelo editor (docs/adr/0011): cores em hex e o ícone, um arquivo de
    # assets/brand. Sem elas, o editor usa uma identidade neutra.
    brand_colors: Mapped[dict[str, str]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    brand_icon: Mapped[str | None] = mapped_column(String(200))
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )


class ContentPolicy(Base):
    """O que fazer com cada categoria sensível. A linha de bloqueio definitivo não muda."""

    __tablename__ = "content_policies"
    __table_args__ = (
        CheckConstraint("action IN ('allow', 'flag', 'block')", name="action_valid"),
        CheckConstraint("NOT is_hard_block OR action = 'block'", name="hard_block_blocks"),
    )

    category: Mapped[str] = mapped_column(String(40), primary_key=True)
    action: Mapped[str] = mapped_column(String(10))
    is_hard_block: Mapped[bool] = mapped_column(Boolean, server_default=false())
    description: Mapped[str] = mapped_column(Text)


class LlmCall(Base):
    """Somente inserção. Base do controle de custos e do cache por hash do pedido."""

    __tablename__ = "llm_calls"
    __table_args__ = (
        CheckConstraint("status IN ('SUCCEEDED', 'REFUSED', 'TRUNCATED')", name="status_valid"),
        CheckConstraint("cost_usd >= 0", name="cost_positive"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    provider: Mapped[str] = mapped_column(String(40))
    model: Mapped[str] = mapped_column(String(80))
    purpose: Mapped[str] = mapped_column(String(40))
    prompt_hash: Mapped[str] = mapped_column(String(64), index=True)
    status: Mapped[str] = mapped_column(String(20))
    input_tokens: Mapped[int] = mapped_column(Integer)
    output_tokens: Mapped[int] = mapped_column(Integer)
    cache_read_tokens: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    cache_write_tokens: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    cost_usd: Mapped[Decimal] = mapped_column(Numeric(12, 6))
    # A resposta já validada como JSON, para não pagar de novo pelo mesmo pedido.
    response: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    job_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("processing_jobs.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )


class ClipCandidate(TimestampMixin, Base):
    """Trecho contíguo da transcrição, com hook, setup e payoff conferidos como citação literal."""

    __tablename__ = "clip_candidates"
    __table_args__ = (
        CheckConstraint("end_ms > start_ms", name="end_after_start"),
        CheckConstraint("score BETWEEN 0 AND 100", name="score_range"),
        CheckConstraint("status IN ('PROPOSED', 'DISCARDED', 'BLOCKED')", name="status_valid"),
        CheckConstraint(
            "tier IN ('EXCELLENT', 'VERY_GOOD', 'GOOD', 'ACCEPTABLE', 'BELOW_MINIMUM')",
            name="tier_valid",
        ),
        Index("ix_clip_candidates_video_active", "source_video_id", "superseded_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    source_video_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("source_videos.id", ondelete="RESTRICT")
    )
    transcript_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("transcripts.id", ondelete="RESTRICT")
    )
    channel_profile_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("channel_profiles.id", ondelete="SET NULL")
    )
    start_ms: Mapped[int] = mapped_column(Integer)
    end_ms: Mapped[int] = mapped_column(Integer)
    moment_type: Mapped[str] = mapped_column(String(20))
    # No corte longo (docs/adr/0010), hook é a citação de abertura e payoff a de fechamento.
    hook: Mapped[str] = mapped_column(Text)
    setup: Mapped[str | None] = mapped_column(Text)
    development: Mapped[str | None] = mapped_column(Text)
    payoff: Mapped[str] = mapped_column(Text)
    summary: Mapped[str | None] = mapped_column(Text)
    # Sugestão de 3 a 5 palavras para a capa e a palavra de destaque (docs/adr/0013).
    thumbnail_text: Mapped[str | None] = mapped_column(Text)
    thumbnail_keyword: Mapped[str | None] = mapped_column(Text)
    title_options: Mapped[list[str]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    # Capítulos conferidos na transcrição: título, início relativo ao corte e citação.
    chapters: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, server_default=text("'[]'::jsonb")
    )
    # O trecho inteiro, tirado das palavras da transcrição e não do modelo.
    transcript_text: Mapped[str] = mapped_column(Text)
    score: Mapped[int] = mapped_column(Integer)
    score_breakdown: Mapped[dict[str, Any]] = mapped_column(JSONB)
    tier: Mapped[str] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(20))
    discard_reason: Mapped[str | None] = mapped_column(String(40))
    reason: Mapped[str] = mapped_column(Text)
    suggested_title: Mapped[str | None] = mapped_column(Text)
    claims: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    sensitivity_flags: Mapped[list[str]] = mapped_column(JSONB)
    # Alguma categoria sinalizada: a revisão humana é obrigatória, mesmo com auto-publicação.
    requires_review: Mapped[bool] = mapped_column(Boolean, server_default=false())
    llm_call_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("llm_calls.id", ondelete="SET NULL")
    )
    # Uma nova análise do vídeo substitui as anteriores sem apagá-las.
    superseded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Clip(TimestampMixin, Base):
    """Um candidato aprovado para edição: o vídeo final, com seu próprio ciclo (docs/adr/0005)."""

    __tablename__ = "clips"
    __table_args__ = (
        CheckConstraint("end_ms > start_ms", name="end_after_start"),
        CheckConstraint(
            "status IN ('EDITING', 'RENDERED', 'READY_FOR_REVIEW', 'APPROVED', 'SCHEDULED', "
            "'PUBLISHED', 'REJECTED', 'FAILED')",
            name="status_valid",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    # Um corte por candidato: gerar de novo reaproveita a mesma linha, com nova versão.
    candidate_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("clip_candidates.id", ondelete="CASCADE"), unique=True
    )
    source_video_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("source_videos.id", ondelete="CASCADE"), index=True
    )
    channel_profile_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("channel_profiles.id", ondelete="SET NULL")
    )
    status: Mapped[str] = mapped_column(String(20), index=True)
    title: Mapped[str] = mapped_column(Text)
    # Trecho no tempo do arquivo original.
    start_ms: Mapped[int] = mapped_column(Integer)
    end_ms: Mapped[int] = mapped_column(Integer)
    # Capítulos no tempo do vídeo editado, já contando a abertura.
    chapters: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, server_default=text("'[]'::jsonb")
    )
    version: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    render_storage_key: Mapped[str | None] = mapped_column(String(300))
    width: Mapped[int | None] = mapped_column(Integer)
    height: Mapped[int | None] = mapped_column(Integer)
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    size_bytes: Mapped[int | None] = mapped_column(BigInteger)
    sha256: Mapped[str | None] = mapped_column(String(64))
    # Relatório da checagem técnica: resolução, codecs, duração e loudness medidos no arquivo.
    qc_report: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    render_settings: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    # Legendas em arquivo ao lado do vídeo: {"srt": chave, "vtt": chave} (docs/adr/0012).
    captions: Mapped[dict[str, str]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    # Capa 1280x720 em JPEG e o texto usado nela (docs/adr/0013).
    thumbnail_storage_key: Mapped[str | None] = mapped_column(String(300))
    thumbnail_text: Mapped[str | None] = mapped_column(Text)
    # Metadados para o upload (docs/adr/0014): títulos, descrição com crédito e o medidor de
    # autenticidade, que compara o corte com os recentes do mesmo canal.
    title_options: Mapped[list[str]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    description: Mapped[str | None] = mapped_column(Text)
    authenticity: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    # Revisão humana (docs/adr/0015). A declaração de mídia sintética vai junto no upload (E6).
    reviewed_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    contains_synthetic_media: Mapped[bool] = mapped_column(Boolean, server_default=false())
    rejection_reason: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
