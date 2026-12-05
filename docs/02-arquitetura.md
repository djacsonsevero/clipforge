# 2. Arquitetura

## 2.1 Visão geral

Um monorepo com três aplicações finas sobre pacotes de domínio. A API atende pessoas, os workers fazem o trabalho pesado, e o PostgreSQL guarda toda a verdade de negócio. O Redis só transporta mensagens: perder o Redis pode atrasar trabalho, mas não pode perder estado.

```mermaid
flowchart LR
    U[Navegador] -->|:8080| N[Nginx]
    N -->|/| W[Next.js]
    N -->|/api| A[FastAPI]
    A --> P[(PostgreSQL)]
    A -->|enfileira| R[(Redis)]
    R --> WK[Workers Celery]
    WK --> P
    WK --> S[(Armazenamento<br/>local → S3)]
    A --> S
    B[Celery Beat] -->|a cada minuto| R
    WK -.-> Y[YouTube Data API]
    WK -.-> L[LLM: OpenAI, Anthropic, local]
```

## 2.2 Camadas

A dependência sempre aponta para dentro: integrações e aplicações conhecem o domínio, o domínio não conhece nenhuma delas.

| Camada | Onde fica | Regra |
|--------|-----------|-------|
| Domínio | `packages/core` (`domain/`) | Regras puras: portão de permissão, máquinas de estado, scores, conferência dos cortes. Sem FFmpeg, HTTP ou SDK. |
| Infraestrutura | `packages/core` (`db`, `queue`, `logging`), `packages/storage` | Banco, fila, arquivos. |
| Integrações | `packages/youtube`, `packages/ai`, `packages/transcription` | Cada fornecedor atrás de uma interface (`Protocol`). |
| Processamento | `packages/video`, `packages/thumbnail` | Funções de arquivo para arquivo, testáveis sem banco. |
| API | `apps/api` | Autenticação, validação, serialização. Sem regra de negócio. |
| Tarefas | `apps/worker` | Orquestra, com retry e registro de jobs. Sem regra de negócio. |
| Frontend | `apps/web` | Fala apenas com a API. |

## 2.3 Stack final

| Área | Escolha | Motivo |
|------|---------|--------|
| Linguagem | Python 3.12, gerenciado com **uv** | Versão pedida e melhor suportada pelas bibliotecas de mídia; lockfile único do workspace. |
| API | FastAPI + Uvicorn | Conforme pedido. |
| Banco | PostgreSQL 17 + SQLAlchemy 2 (síncrono, psycopg 3) + Alembic | [ADR-0003](adr/0003-sqlalchemy-sincrono.md). |
| Fila | Redis 8 + **Celery** | Prioridades, retries, limites de tempo e agendamento ([ADR-0002](adr/0002-celery.md)). |
| Frontend | Next.js + TypeScript + Tailwind (saída `standalone`) | Conforme pedido. |
| Mídia | FFmpeg (filtros `crop`, `loudnorm`, `subtitles`, `blackdetect`) | `subtitles` usa ASS para destaque de palavras. |
| Transcrição | faster-whisper, atrás de interface | Rápido em CPU; timestamps por palavra. |
| Enquadramento | OpenCV + detector de rostos (YuNet) | Leve em CPU. Sem detecção confiável, cai em corte central. |
| LLM | Camada própria `LLMProvider` com saída estruturada | Troca de fornecedor sem tocar no domínio; custo registrado em toda chamada. |
| Borda | Nginx (imagem sem root) | Rate limit, cabeçalhos, ponto único de entrada. |
| Logs | structlog em JSON com `request_id` e `job_id` | Correlação entre API e workers. |

## 2.4 Estrutura de diretórios

Segue a estrutura pedida, com uma adição: `packages/core`, porque API e worker precisam compartilhar configuração, modelos e fila sem depender um do outro. As regras de conteúdo (scores, candidatos, alegações), previstas para `packages/content`, ficaram em `packages/core/domain`: elas dependem dos modelos e da transcrição do core, e um pacote à parte criaria dependência circular ([ADR-0009](adr/0009-selecao-de-cortes-com-ia.md)). Os demais pacotes **só passam a existir na fase em que têm código real**, para não acumular módulos vazios.

```text
ClipForge/
├── apps/
│   ├── api/          FastAPI: routers, schemas, autenticação        (Fase 1)
│   ├── worker/       Celery: definição de tarefas                   (Fase 1)
│   └── web/          Next.js: painel                                (Fase 1)
├── packages/
│   ├── core/         config, logs, banco, modelos, fila, domínio    (Fase 1)
│   ├── storage/      interface + local; S3 depois                   (Fase 4)
│   ├── transcription/ interface + faster-whisper                    (Fase 4)
│   ├── ai/           adaptadores de LLMProvider (hoje, Anthropic)   (Fase 5)
│   ├── video/        execução do plano de corte com FFmpeg          (Fase 6)
│   ├── thumbnail/    templates e composição                         (Fase 8)
│   └── youtube/      OAuth, descoberta, upload, analytics           (Fases 3, 11, 12)
├── infrastructure/
│   ├── docker-compose.yml
│   ├── docker/       Dockerfile Python multi-target
│   └── nginx/
├── docs/             estes documentos e as ADRs
└── tests/            unit/ e integration/
```

## 2.5 Filas e isolamento de carga

| Fila | Tarefas | Concorrência | Motivo |
|------|---------|--------------|--------|
| `default` | `discovery.*`, `generate_metadata`, `quality_check`, `collect_analytics` | 4 | Rápidas, limitadas por I/O. |
| `media` | `media.*` (inclui `media.render_clip`), `generate_caption`, `generate_thumbnail` | 1 | Usam CPU intensamente. |
| `ai` | `ai.select_clips` | 2 | Depende do orçamento e tem limite de taxa do fornecedor. |
| `publish` | `publish_video` | 1 | Serial, para evitar duplicidade de upload e respeitar a cota. |

Dentro de cada fila, a prioridade do Celery decide a ordem. Na fila `media`, ela vem do pré-score do vídeo, para o que tem mais demanda ser transcrito primeiro ([ADR-0008](adr/0008-radar-de-audiencia.md)).

O serviço `worker` atende `default`, `ai` e `publish`. O `worker-media` atende só `media`, com um job por vez: a transcrição usa toda a CPU e alguns GB de memória, e não pode atrasar o agendador. O modelo é carregado a cada job, para a memória voltar ao sistema ao terminar.

Com Redis como broker e `acks_late`, uma tarefa mais longa que o `visibility_timeout` seria entregue de novo e rodaria duas vezes. Por isso o `visibility_timeout` (5 h) é sempre maior que o limite máximo de uma tarefa (4 h), e um teste garante essa relação.

## 2.6 Segurança

- **Na borda:** apenas o Nginx publica porta, e só em `127.0.0.1` por padrão. PostgreSQL e Redis ficam em rede interna, sem porta publicada. Redis exige senha. Só `worker` e `worker-media` têm saída para a internet (rede `egress`), e só o `worker` recebe a chave do YouTube.
- **Segredos:** somente em variáveis de ambiente, nunca em código ou no git. Tipados como `SecretStr` para não aparecerem em logs. Tokens OAuth do YouTube ficam cifrados no banco (Fernet com chave fora do banco, Fase 11).
- **Contêineres:** processos sem root.
- **Aplicação:** sessão revogável em cookie `HttpOnly`/`SameSite`, CSRF, senhas com Argon2id, limite de login por IP e por conta, Content-Security-Policy no painel, auditoria somente de inserção ([ADR-0006](adr/0006-sessoes-e-status-de-permissao.md)).
- **Endpoints públicos:** só `/api/health/*` e o login. Detalhes de erro vão para o log, nunca para a resposta. Um teste percorre todas as rotas e exige autenticação e CSRF, então uma rota nova já nasce coberta.

## 2.7 Decisões registradas

- [ADR-0001](adr/0001-monorepo-uv-pacote-core.md) — Monorepo uv com pacote `core`
- [ADR-0002](adr/0002-celery.md) — Celery em vez de Dramatiq
- [ADR-0003](adr/0003-sqlalchemy-sincrono.md) — SQLAlchemy síncrono em toda a base
- [ADR-0004](adr/0004-aquisicao-de-arquivos.md) — Aquisição de arquivos apenas por canais autorizados
- [ADR-0005](adr/0005-duas-maquinas-de-estado.md) — Duas máquinas de estado
- [ADR-0006](adr/0006-sessoes-e-status-de-permissao.md) — Sessões no servidor e status de permissão sempre calculado
- [ADR-0007](adr/0007-regras-da-descoberta.md) — Regras da descoberta
- [ADR-0008](adr/0008-radar-de-audiencia.md) — Radar de audiência
- [ADR-0009](adr/0009-selecao-de-cortes-com-ia.md) — Seleção de cortes com IA
- [ADR-0010](adr/0010-cortes-longos-de-episodios-completos.md) — Cortes longos, só de episódios completos
- [ADR-0011](adr/0011-editor-de-cortes-longos.md) — Editor de cortes longos
- [ADR-0012](adr/0012-legendas-em-arquivo.md) — Legendas em arquivo para os cortes longos
- [ADR-0013](adr/0013-capa-dos-cortes.md) — Capa dos cortes
- [ADR-0014](adr/0014-metadados-e-autenticidade.md) — Metadados do corte e medidor de autenticidade
- [ADR-0015](adr/0015-revisao-humana-dos-cortes.md) — Revisão humana dos cortes
- [ADR-0016](adr/0016-publicacao-no-youtube.md) — Publicação no YouTube
