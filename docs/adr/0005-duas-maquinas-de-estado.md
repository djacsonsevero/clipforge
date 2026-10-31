# ADR-0005: Duas máquinas de estado

**Status:** aceita (31/10/2026)

**Contexto.** A lista de estados pedida é uma sequência única, de `DISCOVERED` a `PUBLISHED`. Mas um vídeo gera vários cortes, cada um podendo estar em um ponto diferente: um publicado, outro rejeitado, outro em edição. Um único campo não representaria isso.

**Decisão.** `source_videos.processing_status` vai de `DISCOVERED` a `CANDIDATES_FOUND`. `clips.status` vai de `EDITING` a `PUBLISHED`. `REJECTED` e `FAILED` existem nos dois. Foi acrescentado `AWAITING_ASSET` ao vídeo-fonte ([ADR-0004](0004-aquisicao-de-arquivos.md)). As transições permitidas ficam em uma tabela no domínio, e qualquer transição fora dela gera erro.

**Consequências.** Todos os estados pedidos continuam existindo, só que divididos. O dashboard soma as duas tabelas para os seus cards. O status de permissão continua separado do status de processamento: revogar uma permissão não reescreve o histórico de processamento, mas bloqueia os próximos passos.
