# ADR-0015: Revisão humana dos cortes

**Status:** aceita (05/12/2026)

**Contexto.** O requisito é revisão humana por padrão: nada é publicado sem uma pessoa conferir. A automação completa (`AUTO_PUBLISH`) é opcional e nunca vale para conteúdo sinalizado (docs/01, A11 e A15). Os papéis são dois: `admin`, que altera permissões, limites e publicação automática, e `reviewer`, que revisa (A18). A política de upload exige declarar mídia sintética realista (E6).

**Decisão.**

1. **Aprovar ou rejeitar**, no painel em **Cortes**, cabe ao revisor e ao administrador, e só para um corte `READY_FOR_REVIEW`.
2. **Aprovar exige três coisas:**
   - o portão de permissão liberado no momento da aprovação;
   - a checagem técnica aprovada, com o arquivo existente;
   - um título de 1 a 100 caracteres, escolhido entre as opções ou escrito pela pessoa, e uma descrição de 1 a 5.000 caracteres, editável.

   Quem revisa também declara se há mídia sintética realista. O valor é guardado para o upload da Fase 11.
3. **Rejeitar exige o motivo**, que fica no corte e na auditoria.
4. **Gerar de novo** (nova versão) só para cortes prontos para revisão, rejeitados ou com falha, e só pelo administrador. Um corte aprovado não é regerado, para não trocar o vídeo depois da conferência.
5. **Auditoria:** a aprovação registra o antes e o depois do título, da descrição e do estado. A rejeição registra o motivo. Toda revisão guarda quem revisou e quando (`reviewed_by`, `reviewed_at`).

**Fora do escopo desta etapa:**

- **Avisos pelo Telegram:** dependem de um bot criado pelo responsável. O token não deve passar pelo chat; ele entra no `.env` da VPS.
- **Publicação automática:** vem com o upload da Fase 11.

**Consequências.** O ciclo do corte vai da sugestão da IA até `APPROVED` dentro do painel, com rastro de quem decidiu o quê. O próximo passo, agendar e publicar, depende do OAuth do YouTube (Fase 11).

## Referências

- Google. *Divulgação de conteúdo alterado ou sintético* (`status.containsSyntheticMedia`). <https://support.google.com/youtube/answer/14328491>
- YouTube Data API. *Videos: insert*, propriedades `status.containsSyntheticMedia` e `status.publishAt`. <https://developers.google.com/youtube/v3/docs/videos/insert>
