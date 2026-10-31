# ADR-0002: Celery em vez de Dramatiq

**Status:** aceita (31/10/2026)

**Contexto.** Cada job precisa de retry, timeout, prioridade e agendamento periódico. O pedido aceitava Celery ou Dramatiq.

**Decisão.** Celery com Redis como broker.

**Motivos.** O Beat cobre o agendamento sem dependência extra, e há roteamento por fila, limites de tempo e prioridades prontos. O Dramatiq tem uma API mais simples, mas exigiria um agendador externo.

**Consequências.**

- A combinação Celery + Redis + `acks_late` entrega de novo qualquer tarefa que ultrapasse o `visibility_timeout`. Mantemos esse valor (5 h) acima do limite máximo de tarefa (4 h), e um teste garante isso.
- Tarefas precisam ser idempotentes, pois podem rodar mais de uma vez após uma queda.
- O estado de negócio dos jobs fica em `processing_jobs` no PostgreSQL. O backend de resultados do Celery é só um transporte de curta duração.
