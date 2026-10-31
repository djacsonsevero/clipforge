# 3. Modelo de dados

Proposta completa. As tabelas são criadas por migrações do Alembic na fase em que passam a ser usadas; a Fase 1 cria apenas `settings`.

**Convenções:** chave primária UUID (`id`), `created_at` e `updated_at` em `timestamptz` UTC, enums como `text` com `CHECK` (mais fáceis de migrar que enums nativos), JSONB só para dados de formato variável, valores monetários em `numeric(12,6)` USD.

## 3.1 Relações

```mermaid
erDiagram
    users ||--o{ source_permissions : registra
    sources ||--o{ source_permissions : possui
    sources ||--o{ source_videos : origina
    source_permissions ||--o{ source_videos : autoriza
    source_videos ||--o{ video_assets : tem
    source_videos ||--o{ transcripts : tem
    transcripts ||--o{ transcript_segments : contem
    source_videos ||--o{ clip_candidates : gera
    clip_candidates ||--o| clips : vira
    clips ||--o{ captions : tem
    clips ||--o{ thumbnails : tem
    clips ||--o{ content_metadata : tem
    clips ||--o| publishing_queue : entra
    clips ||--o{ youtube_publications : publica
    youtube_channels ||--o{ youtube_publications : recebe
    youtube_publications ||--o{ analytics : mede
    processing_jobs ||--o{ processing_logs : registra
```

## 3.2 Tabelas

### Identidade e configuração

| Tabela | Campos principais |
|--------|-------------------|
| `users` | `email` (único), `password_hash`, `role` (`admin`/`reviewer`), `is_active`, `last_login_at` |
| `settings` | `key` (PK), `value` (JSONB), `description`, `updated_by` |
| `content_policies` | `category`, `action` (`allow`/`flag`/`block`), `threshold`, `is_hard_block`, `is_active` |
| `audit_events` *(adicionada)* | `actor_id`, `action`, `entity_type`, `entity_id`, `before`, `after`, `ip` — somente inserção |

### Fontes e autorização

| Tabela | Campos principais |
|--------|-------------------|
| `sources` | `name`, `url`, `platform`, `channel_name`, `channel_external_id`, `category`, `language`, `poll_interval_minutes`, `permission_status`, `license_type`, `notes`, `last_polled_at` |
| `source_permissions` | `source_id`, `status` (`PENDING`/`AUTHORIZED`/`REJECTED`/`EXPIRED`/`UNKNOWN`), `license_type`, `permission_reference`, `evidence_path`, `granted_by`, `valid_from`, `valid_until`, `allows_commercial_use`, `allows_derivatives`, `requires_attribution`, `recorded_by` — **somente inserção**: revogar é inserir uma nova linha, preservando o histórico |

`sources.permission_status` é um valor derivado da permissão vigente, guardado para filtrar rápido.

### Vídeos e arquivos

| Tabela | Campos principais |
|--------|-------------------|
| `source_videos` | `source_id`, `source_url`, `source_channel`, `source_video_id`, `title`, `published_at`, `duration_seconds`, `permission_status`, `license_type`, `permission_reference`, `permission_id`, `processing_status`, `relevance_score`, `relevance_breakdown`, `metadata_refreshed_at`. **`UNIQUE (source_id, source_video_id)`** garante a não duplicação |
| `video_assets` | `source_video_id`, `kind` (`original`/`audio`/`proxy`), `acquisition_method` (`manual_upload`/`direct_url`/`partner_drop`/`internet_archive`/`wikimedia_commons`), `acquired_from`, `storage_key`, `sha256`, `size_bytes`, `codec`, `width`, `height`, `duration_seconds`, `expires_at` |

### Transcrição

| Tabela | Campos principais |
|--------|-------------------|
| `transcripts` | `source_video_id`, `engine`, `model`, `language`, `is_active`, `avg_confidence`, `cost_usd` |
| `transcript_segments` | `transcript_id`, `seq`, `start_ms`, `end_ms`, `text`, `confidence`, `speaker`, `words` (JSONB com timestamps por palavra). Índice em `(transcript_id, start_ms)` |

### Cortes

| Tabela | Campos principais |
|--------|-------------------|
| `clip_candidates` | `source_video_id`, `transcript_id`, `start_ms`, `end_ms`, `hook`, `setup`, `development`, `payoff`, `score`, `score_breakdown` (linguístico, semântico, emocional, retenção, completude), `tier`, `reason`, `suggested_title`, `suggested_caption`, `claims` (JSONB: texto + classe), `sensitivity_flags`, `llm_call_id`, `status` |
| `clips` | `candidate_id`, `source_video_id`, `status`, `start_ms`, `end_ms`, `preset`, `branding_id`, `render_storage_key`, `width`, `height`, `duration_ms`, `content_score`, `qc_report`, `qc_passed_at`, `reviewed_by`, `reviewed_at`, `rejection_reason` |
| `captions` | `clip_id`, `format` (`srt`/`vtt`/`ass`), `storage_key`, `style`, `is_burned_in` |
| `thumbnails` | `clip_id`, `template` (`A`–`E`), `headline`, `concept`, `storage_key`, `is_selected` |
| `content_metadata` | `clip_id`, `titles` (JSONB: 5 opções + avaliação), `title`, `description`, `hashtags`, `tags`, `credits`, `source_attribution`, `contains_synthetic_media`, `edited_by` |
| `branding_profiles` *(adicionada)* | `name`, `logo_key`, `channel_name`, `font`, `colors`, `position`, `watermark`, `caption_style`, `thumbnail_style` |

### Publicação

| Tabela | Campos principais |
|--------|-------------------|
| `publishing_slots` *(adicionada)* | `weekday`, `local_time`, `timezone`, `youtube_channel_id`, `is_active` — grade editável do calendário |
| `publishing_queue` | `clip_id` (único), `youtube_channel_id`, `scheduled_at`, `status`, `attempts`, `last_error` |
| `youtube_channels` | `channel_external_id`, `title`, `encrypted_refresh_token`, `scopes`, `authorized_at`, `reauthorize_by`, `is_monetized`, `default_playlist_id` |
| `youtube_publications` | `clip_id`, `youtube_channel_id`, `youtube_video_id` (único), `privacy_status`, `publish_at`, `published_at`, `upload_key`, `permission_snapshot` (cópia da permissão no momento da publicação) |

### Métricas e operação

| Tabela | Campos principais |
|--------|-------------------|
| `analytics` | `publication_id`, `collected_for` (data), `views`, `likes`, `comments`, `shares`, `average_view_duration_seconds`, `retention_curve`, `ctr` (nulo se indisponível). `UNIQUE (publication_id, collected_for)` |
| `processing_jobs` | `job_type`, `entity_type`, `entity_id`, `celery_task_id`, `queue`, `status`, `priority`, `attempt`, `max_attempts`, `timeout_seconds`, `error_type`, `error_message`, `started_at`, `finished_at`, `duration_ms`, `cost_usd`, `idempotency_key` (único) |
| `processing_logs` | `job_id`, `level`, `message`, `context`, `logged_at` |
| `llm_calls` *(adicionada)* | `provider`, `model`, `purpose`, `prompt_hash`, `input_tokens`, `output_tokens`, `cost_usd`, `job_id` — base do controle de custos e do cache |

## 3.3 Regras garantidas no banco

- `CHECK (end_ms > start_ms)` em segmentos, candidatos e cortes.
- `CHECK (score BETWEEN 0 AND 100)` nos scores.
- `UNIQUE (source_id, source_video_id)`, `UNIQUE (clip_id)` em `publishing_queue`, `UNIQUE (youtube_video_id)`.
- `upload_key` único em `youtube_publications`: repetir o job não reenvia o vídeo.
- `ON DELETE RESTRICT` de `source_permissions` e `source_videos`: não se apaga o rastro de origem de algo publicado.

## 3.4 Portão de permissão

Uma única função de domínio decide, chamada antes de `download_asset`, `render_clip` e `publish_video`:

```python
def evaluate_permission(video, permission, channel, now) -> PermissionDecision:
    """Permite somente se todas as condições valerem; caso contrário devolve o motivo."""
    # status == AUTHORIZED
    # valid_until nulo ou maior que now
    # allows_derivatives é verdadeiro
    # allows_commercial_use é verdadeiro se channel.is_monetized
```

Vale a regra mais restritiva entre fonte e vídeo. O padrão é negar: ausência de registro equivale a não autorizado.
