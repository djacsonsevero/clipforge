# ADR-0003: SQLAlchemy síncrono em toda a base

**Status:** aceita (31/10/2026)

**Contexto.** Os workers Celery são síncronos. Uma API assíncrona exigiria duas versões de sessão e de todo código de domínio que acessa o banco.

**Decisão.** SQLAlchemy 2 síncrono com psycopg 3 na API e no worker. Endpoints que acessam banco são declarados com `def`, e o FastAPI os executa em um pool de threads.

**Consequências.** Um único caminho de código, mais simples de testar e depurar. A capacidade da API é limitada pelo pool de threads, o que é folgado para um painel com poucos usuários. Trabalho demorado nunca roda na API, e sim no worker. O psycopg 3 também tem suporte assíncrono, então um endpoint específico pode migrar mais tarde se precisar.
