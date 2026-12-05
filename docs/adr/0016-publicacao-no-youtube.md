# ADR-0016: Publicação no YouTube

**Status:** aceita (05/12/2026)

**Contexto.** Depois da revisão humana ([ADR-0015](0015-revisao-humana-dos-cortes.md)), o corte aprovado precisa chegar ao canal certo com vídeo, capa, legenda, título, descrição e agendamento, sem duplicar se a conexão cair e sem estourar a cota do projeto no Google. A consulta à documentação oficial, em 05/12/2026, mudou duas premissas do plano:

- **`videos.insert` tem cota própria:** 1 unidade por chamada, num balde separado de 100 envios por dia. Não consome mais as 10.000 unidades diárias. Capa (`thumbnails.set`, 50 unidades) e legenda (`captions.insert`, 400) continuam no balde comum.
- **A restrição E5 caiu.** Em 02/11/2026, o Google reverteu a regra de 2020 que deixava privados os vídeos enviados por projetos não verificados. Não é mais preciso passar pela auditoria antes de publicar.

**Decisão.**

1. **Um canal do YouTube por perfil de canal**, conectado pelo administrador via OAuth 2.0:
   - `access_type=offline` e `prompt=consent`, para receber o token de renovação;
   - escopo `youtube.force-ssl`, o único que cobre vídeo, capa e legenda;
   - o retorno do Google só é aceito com um estado assinado (HMAC), válido por 10 minutos e do mesmo usuário que iniciou a conexão.
2. **Token de renovação só cifrado** (Fernet), com a chave `TOKEN_ENCRYPTION_KEY` no `.env`. Um vazamento do banco sozinho não entrega os canais. Autorização revogada no Google desativa o canal e pede reconexão.
3. **Publicar exige:** corte `APPROVED`, OAuth configurado, canal ativo no perfil do corte e portão de permissão liberado. Agendamento entre 15 minutos e 180 dias à frente. Agendado, o vídeo sobe privado com `publishAt`; sem agendamento, com a visibilidade escolhida (público, não listado ou privado).
4. **Envio idempotente e retomável** (job `youtube.publish`, fila `publish`, com um envio por vez):
   - **Ordem e gravação:** sessão de envio, vídeo criado, capa e legenda, cada etapa gravada assim que termina. A nova tentativa consulta o YouTube (`Content-Range: bytes */total`) e continua de onde parou.
   - **Sem duplicar:** um vídeo já criado não é enviado de novo. A chave `upload_key` é única por corte e versão.
   - **Sessão expirada (404):** a próxima tentativa recomeça do início.
   - **Declarações:** o vídeo leva `containsSyntheticMedia` da revisão e `selfDeclaredMadeForKids=false`.
   - **Rastro legal:** uma cópia da permissão no momento do envio fica na publicação.
5. **Cota:** reserva atômica antes de cada chamada, no balde de envios (100 por dia) e no balde comum (capa e legenda), contados no dia do Pacífico. Sem cota, a publicação fica em `WAITING_QUOTA`, e o agendador a retoma uma vez por hora, até 5 por vez.
6. **Falha definitiva** (autorização revogada, permissão perdida, pedido recusado): a publicação registra o motivo e o corte volta a `APPROVED`, para tentar de novo sem renderizar.
7. **Sem SDK do Google.** O adaptador fala HTTP direto (`packages/youtube`), com o transporte trocado por um simulado nos testes. Os testes cobrem OAuth, envio retomado no meio, sessão expirada, cota e legenda multipart.

**Fora do escopo:**

- **Playlist:** `playlistItems.insert`, 50 unidades.
- **Publicação automática:** `AUTO_PUBLISH`, com o teto no `.env` e o interruptor auditado no painel.
- **Calendário automático:** os horários do perfil já estão guardados, mas ainda não são usados para agendar.
- **Validação contra a API real:** depende do cliente OAuth do responsável no Google Cloud.

**Consequências.** O ciclo do corte vai da sugestão da IA até o vídeo no canal, com capa, legenda, capítulos e crédito, todo dentro do painel. Com a cota padrão, cabem cerca de 20 publicações completas por dia (450 unidades cada no balde comum), bem acima da meta de 10 por semana.

## Referências

- Google. *YouTube Data API: Quota Calculator*. <https://developers.google.com/youtube/v3/determine_quota_cost>
- Google. *Videos: insert* (balde de envios, 100 por dia). <https://developers.google.com/youtube/v3/docs/videos/insert>
- Google. *Resumable Uploads*. <https://developers.google.com/youtube/v3/guides/using_resumable_upload_protocol>
- Google. *Videos resource* (`privacyStatus`, `publishAt`, `selfDeclaredMadeForKids`, `containsSyntheticMedia`). <https://developers.google.com/youtube/v3/docs/videos>
- Google. *YouTube Data API: Revision History*, 02/11/2026 (fim da restrição a vídeos privados para projetos não verificados). <https://developers.google.com/youtube/v3/revision_history>
- Google. *Using OAuth 2.0 for Web Server Applications*. <https://developers.google.com/identity/protocols/oauth2/web-server>
- Google. *Thumbnails: set* e *Captions: insert*. <https://developers.google.com/youtube/v3/docs/thumbnails/set>, <https://developers.google.com/youtube/v3/docs/captions/insert>
- Python Cryptographic Authority. *Fernet (symmetric encryption)*. <https://cryptography.io/en/latest/fernet/>
