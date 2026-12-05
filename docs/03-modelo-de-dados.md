# 3. Modelo de dados

Proposta completa. As tabelas são criadas por migrações do Alembic na fase em que passam a ser usadas. Já existem: `settings`, `users`, `user_sessions`, `audit_events`, `sources`, `source_permissions`, `source_videos`, `processing_jobs`, `processing_logs`, `api_quota_usage`, `video_assets`, `transcripts` e `transcript_segments`.

**Convenções:** chave primária UUID (`id`), exceto em tabelas somente de inserção, que usam `bigint` para preservar a ordem de gravação; `created_at` e `updated_at` em `timestamptz` UTC, enums como `text` com `CHECK` (mais fáceis de migrar que enums nativos), JSONB só para dados de formato variável, valores monetários em `numeric(12,6)` USD.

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
| `user_sessions` *(adicionada)* | `user_id`, `token_hash` (único), `expires_at` |
| `settings` | `key` (PK), `value` (JSONB), `description`, `updated_by` |
| `content_policies` | `category` (PK), `action` (`allow`/`flag`/`block`), `is_hard_block`, `description`. Um gatilho recusa alterar ou apagar a linha de bloqueio definitivo ([ADR-0009](adr/0009-selecao-de-cortes-com-ia.md)) |
| `channel_profiles` *(adicionada)* | `name` (único), `niche`, `audience`, `tone`, `language`, `editing_preset`, `thumbnail_template` (`A`–`E`), `glossary`, `avoid_topics`, `call_to_action`, `posting_times`, `is_default` (no máximo um, por índice parcial). Usado no prompt de seleção; as fontes apontam para ele por `channel_profile_id` |
| `audit_events` *(adicionada)* | `actor_id`, `action`, `entity_type`, `entity_id`, `before`, `after`, `ip` — somente inserção |

### Fontes e autorização

| Tabela | Campos principais |
|--------|-------------------|
| `sources` | `name`, `url`, `platform`, `channel_name`, `category`, `language`, `poll_interval_minutes`, `notes`, `last_polled_at`, `archived_at`, `created_by`. URL única entre as fontes ativas |
| `source_permissions` | `source_id`, `status` (`PENDING`/`AUTHORIZED`/`REJECTED`/`EXPIRED`/`UNKNOWN`), `license_type`, `permission_reference`, `granted_by`, `valid_from`, `valid_until`, `allows_commercial_use`, `allows_derivatives`, `requires_attribution`, `share_alike_accepted`, `notes`, `recorded_by`; na Fase 10, `evidence_key` para anexar o comprovante — **somente inserção**: revogar é inserir uma nova linha, preservando o histórico |

O status de uma fonte não é guardado: vem sempre da permissão mais recente, e autorização vencida conta como `EXPIRED` ([ADR-0006](adr/0006-sessoes-e-status-de-permissao.md)).

### Vídeos e arquivos

| Tabela | Campos principais |
|--------|-------------------|
| `source_videos` | `source_id`, `source_url`, `source_channel`, `source_channel_id`, `source_video_id`, `title`, `description`, `published_at`, `duration_seconds`, `platform_license`, `licensed_content`, `permission_status`, `license_type`, `permission_reference`, `permission_id`, `processing_status`, `rejection_reason`, `relevance_score`, `relevance_breakdown`, `view_count`, `outlier_ratio` (views ÷ mediana do canal, [ADR-0008](adr/0008-radar-de-audiencia.md)), `metadata_refreshed_at`, `metadata_purged_at`, `unavailable_at`. **`UNIQUE (source_id, source_video_id)`** garante a não duplicação. As colunas de permissão registram a última avaliação; o uso é sempre decidido por `check_video_usage` |
| `video_assets` | `source_video_id`, `kind` (`original`/`audio`), `acquisition_method` (`manual_upload`/`direct_url`/`derived`; `partner_drop` e os acervos entram quando implementados), `acquired_from`, `acquired_by`, `storage_key`, `sha256`, `size_bytes`, `codec`, `width`, `height`, `duration_seconds`, `expires_at`. Um arquivo de cada tipo por vídeo; o mesmo original não entra em dois vídeos (`sha256` único) |

### Transcrição

| Tabela | Campos principais |
|--------|-------------------|
| `transcripts` | `source_video_id`, `engine`, `model`, `language`, `is_active` (no máximo uma ativa por vídeo), `avg_confidence`, `processing_seconds`, `cost_usd` |
| `transcript_segments` | `transcript_id`, `seq`, `start_ms`, `end_ms`, `text`, `confidence`, `speaker`, `words` (JSONB com timestamps por palavra). Índice em `(transcript_id, start_ms)` |

### Cortes

| Tabela | Campos principais |
|--------|-------------------|
| `clip_candidates` | `source_video_id`, `transcript_id`, `channel_profile_id`, `start_ms`, `end_ms`, `moment_type`, `hook`, `setup`, `development`, `payoff`, `transcript_text`, `score`, `score_breakdown` (linguístico, semântico, emocional, retenção, completude e pesos), `tier`, `status` (`PROPOSED`/`DISCARDED`/`BLOCKED`), `discard_reason`, `reason`, `suggested_title`, `claims` (JSONB: texto + classe), `sensitivity_flags`, `requires_review`, `llm_call_id`, `superseded_at` (uma nova análise substitui a anterior sem apagá-la) |
| `clips` | `candidate_id` (único: gerar de novo cria nova `version`), `source_video_id`, `channel_profile_id`, `status`, `title`, `start_ms`, `end_ms` (no tempo do original), `chapters` (no tempo do vídeo final), `version`, `render_storage_key`, `width`, `height`, `duration_ms`, `size_bytes`, `sha256`, `qc_report` (medido no MP4), `render_settings`, `rejection_reason`, `created_by` ([ADR-0011](adr/0011-editor-de-cortes-longos.md)). Também `captions`, `thumbnail_storage_key`, `thumbnail_text`, `title_options`, `description`, `authenticity` e a revisão (`reviewed_by`, `reviewed_at`, `contains_synthetic_media`) (ADRs 0012 a 0015) |
| `captions` | `clip_id`, `format` (`srt`/`vtt`/`ass`), `storage_key`, `style`, `is_burned_in` |
| `thumbnails` | `clip_id`, `template` (`A`–`E`), `headline`, `concept`, `storage_key`, `is_selected` |
| `content_metadata` | `clip_id`, `titles` (JSONB: 5 opções + avaliação), `title`, `description`, `hashtags`, `tags`, `credits`, `source_attribution`, `contains_synthetic_media`, `edited_by` |
| *(identidade visual)* | Em vez de uma tabela `branding_profiles`, o perfil de canal guarda `brand_colors` e `brand_icon` (arquivo de `assets/brand`) ([ADR-0011](adr/0011-editor-de-cortes-longos.md)) |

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
| `processing_jobs` | `job_type`, `entity_type`, `entity_id`, `celery_task_id`, `queue`, `status`, `priority`, `attempt`, `max_attempts`, `timeout_seconds`, `error_type`, `error_message`, `payload`, `result`, `started_at`, `finished_at`, `duration_ms`, `cost_usd`, `idempotency_key` (único) |
| `processing_logs` | `job_id`, `level`, `message`, `context`, `logged_at` |
| `api_quota_usage` *(adicionada)* | `provider`, `usage_date`, `units`, `calls`, `exhausted_at`. Chave primária `(provider, usage_date)`, no dia do fornecedor |
| `llm_calls` *(adicionada)* | `provider`, `model` (o que de fato respondeu), `purpose`, `prompt_hash`, `status` (`SUCCEEDED`/`REFUSED`/`TRUNCATED`), `input_tokens`, `output_tokens`, `cache_read_tokens`, `cache_write_tokens`, `cost_usd`, `response`, `job_id` — base do controle de custos e do cache |

## 3.3 Regras garantidas no banco

- `CHECK (end_ms > start_ms)` em segmentos, candidatos e cortes.
- `CHECK (score BETWEEN 0 AND 100)` nos scores.
- `UNIQUE (source_id, source_video_id)`, `UNIQUE (clip_id)` em `publishing_queue`, `UNIQUE (youtube_video_id)`.
- `upload_key` único em `youtube_publications`: repetir o job não reenvia o vídeo.
- `ON DELETE RESTRICT` de `source_permissions` e `source_videos`: não se apaga o rastro de origem de algo publicado.
- Gatilho recusa `UPDATE` e `DELETE` em `source_permissions` e `audit_events`.
- `CHECK` recusa `AUTHORIZED` sem referência ou com licença que não concede nada, mesmo que algum código contorne o serviço.

## 3.4 Portão de permissão

Implementado em [permissions.py](../packages/core/src/clipforge_core/domain/permissions.py). Toda etapa que usa o material de uma fonte chama `check_source_usage`, de [services/sources.py](../packages/core/src/clipforge_core/services/sources.py). Só permite se todas as condições valerem:

1. a fonte não está arquivada;
2. existe permissão registrada, com status `AUTHORIZED`;
3. a validade já começou e não terminou;
4. a licença concede reutilização e permite obras derivadas;
5. a licença permite uso comercial, se o canal for monetizado;
6. a obrigação de compartilhar pela mesma licença foi aceita, quando houver.

Vale sempre o mais restritivo entre a licença e o registro, e a ausência de registro equivale a não autorizado. Até a Fase 11 não há cadastro de canais, então o canal é tratado como monetizado: fontes CC BY-NC ficam bloqueadas.

Para um vídeo, `check_video_usage`, de [services/discovery.py](../packages/core/src/clipforge_core/services/discovery.py), soma a isso a licença declarada na plataforma ([ADR-0007](adr/0007-regras-da-descoberta.md)).
