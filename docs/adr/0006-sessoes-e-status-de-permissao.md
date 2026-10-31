# ADR-0006: Sessões no servidor e status de permissão sempre calculado

**Status:** aceita (31/10/2026)

## Sessões

**Contexto.** O painel precisa de login. JWT em cookie é comum, mas não pode ser revogado antes de expirar, e o sistema precisa encerrar o acesso na hora ao desativar um usuário ou trocar uma senha.

**Decisão.** Sessões em `user_sessions`, com um token aleatório em cookie `HttpOnly` e `SameSite=Lax`, e só o hash SHA-256 no banco. O token CSRF é um HMAC do token da sessão, enviado no cabeçalho `X-CSRF-Token`. Toda escrita também recusa `Origin` de outro host. Senhas usam Argon2id.

**Consequências.** Uma consulta ao banco por requisição, irrelevante para um painel com poucos usuários. Quem obtém uma cópia do banco não consegue usar as sessões. O cookie exige HTTPS quando `APP_ENV=production`. O limite de login é duplo: por IP no Nginx e por conta no Redis. Sem Redis, o limite por conta deixa de valer, mas o login continua funcionando, porque bloquear todos os usuários seria pior; o limite por IP permanece.

## Status de permissão

**Contexto.** A proposta inicial guardava `sources.permission_status` como cópia, para filtrar mais rápido. Essa cópia pode ficar desatualizada: uma autorização vence sem que ninguém grave nada no banco. Em uma regra legal, um valor velho é um risco real.

**Decisão.** Não guardar cópia. A fonte da verdade é a linha mais recente de `source_permissions` (maior `id`), e o status efetivo é calculado na leitura: autorização com validade vencida conta como `EXPIRED`. As linhas são imutáveis, garantidas por gatilho no banco, assim como `audit_events`. Essas duas tabelas usam `bigint` como chave, em vez de UUID, para que a ordem de gravação seja inequívoca.

**Consequências.** O portão nunca depende de um job de expiração. O custo é um `JOIN` na listagem, desprezível no volume esperado de fontes.
