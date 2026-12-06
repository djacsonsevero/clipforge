# 6. Roadmap

Cada fase termina com testes passando, integração validada, documentação atualizada e commit. Uma fase só começa quando a anterior atende ao critério de saída.

| Fase | Entrega | Critério de saída | Status |
|------|---------|-------------------|--------|
| **1. Infraestrutura** | Docker, PostgreSQL, Redis, FastAPI, Celery, Next.js, Nginx, Alembic, logs, testes | Pilha sobe com um comando; uma tarefa vai da API ao worker e volta; painel exibe o status real | **Concluída** |
| **2. Fontes** | Autenticação, papéis, CSRF, auditoria; CRUD de fontes; `source_permissions`; portão de permissão; painel "Fontes" | Teste comprova que fonte não autorizada nunca avança; alterações ficam auditadas | **Concluída** |
| **3. Discovery** | `source_videos`, `processing_jobs`, Celery Beat, adaptador de YouTube (metadados), deduplicação, pré-score, atualização de 30 dias, estado `AWAITING_ASSET` | Fonte real gera vídeos sem duplicar; cota monitorada | **Concluída** |
| **4. Transcrição** | `packages/storage`, envio manual e `direct_url`, `extract_audio`, faster-whisper, segmentos com palavras, painel de armazenamento. Retenção de originais e anexo de comprovante ficaram para a Fase 10, quando houver cortes e revisão | Vídeo enviado vira transcrição com timestamps por palavra | **Concluída** |
| **4.5 Radar de audiência** | Views na mesma chamada de metadados, razão de outlier por canal, fator de demanda no pré-score, prioridade na fila de mídia ([ADR-0008](adr/0008-radar-de-audiencia.md)) | Vídeo acima da mediana do canal sobe na fila sem gastar cota extra; o expurgo de 30 dias apaga as views | **Concluída** |
| **5. IA de seleção** | `packages/ai` (Anthropic), regras em `core/domain`, candidatos conferidos por citação literal, score híbrido, política de conteúdo com bloqueio definitivo, classificação de alegações, controle de custos com cache, **perfil de canal** (nicho, tom, preset, modelo de thumbnail, glossário, horários), que o prompt de seleção usa ([ADR-0009](adr/0009-selecao-de-cortes-com-ia.md)) | Citação alterada é sempre descartada; limite de custo pausa e retoma o trabalho (testados). Validada com 3 vídeos de referência em domínio público: 31 cortes propostos por US$ 0,75 | **Concluída** |
| **5.1 Cortes longos** | Formato de 12 a 35 min, seleção por assunto em janelas de 2 h, âncoras de início e fim, capítulos conferidos, recusa de canais de cortes e de vídeos que não são episódios completos ([ADR-0010](adr/0010-cortes-longos-de-episodios-completos.md)) | Corte proposto só com início, fim e capítulos conferidos; canal de cortes nunca vira fonte. **Validado em 05/12/2026:** sermão de 47 min (2 cortes, US$ 0,17) e conversa de 113 min com várias vozes (Castálio Ep. 100: 6 cortes de 12,5 a 21,3 min, sem sobreposição, 4 a 7 capítulos cada, US$ 0,41). Um corte de 15 min renderizado em 4 min 19 s, com -14,3 LUFS e controle de qualidade aprovado | **Concluída** |
| **6. Editor** | `packages/video`, corte 16:9 sem reenquadramento, silêncios longos encurtados pela transcrição, abertura com contexto, crédito ao programa, ícone da marca, encerramento, capítulos no tempo final, loudness em duas passadas | Corte longo renderizado em 1920×1080 com áudio em -14 LUFS, conferido por checagem técnica no próprio arquivo ([ADR-0011](adr/0011-editor-de-cortes-longos.md)) | **Concluída no código** |
| **7. Legendas** | Legendas SRT e VTT em arquivo, no tempo do vídeo final, com regras de legibilidade; glossário do perfil passado ao Whisper ([ADR-0012](adr/0012-legendas-em-arquivo.md)). Legenda embutida com destaque de palavras fica opcional | Legenda sincronizada com o vídeo final, sem invadir a seguinte, entregue no painel e pronta para o YouTube | **Concluída no código** (legenda embutida opcional) |
| **8. Thumbnail** | Capa 1280×720 com a identidade do perfil: texto de 3 a 5 palavras sugerido pela IA na mesma chamada da seleção, palavra de destaque, quadro do trecho ou símbolo da marca, crédito do programa ([ADR-0013](adr/0013-capa-dos-cortes.md)). Modelos B a E e rosto recortado ficam para depois | Capa válida (1280×720, até 2 MB) para cada corte | **Concluída no código** (modelo único) |
| **9. Metadata e qualidade** | Até 5 títulos fiéis ao conteúdo, descrição com resumo, capítulos, crédito com link do original e linha de licença ou autorização, checagem técnica do vídeo e da capa, **medidor de autenticidade** contra os cortes recentes do canal ([ADR-0014](adr/0014-metadados-e-autenticidade.md)) | Sem crédito ou com erro técnico, não há aprovação | **Concluída no código** (avaliação de títulos por dados fica para a Fase 12) |
| **10. Dashboard e Revisão** | Tela de Revisão em **Cortes** (aprovar com escolha e edição de título e descrição, declarar mídia sintética, rejeitar com motivo, gerar de novo), auditoria da revisão, logs de jobs com progresso, custos de IA ([ADR-0015](adr/0015-revisao-humana-dos-cortes.md)). **Pendente:** avisos pelo Telegram (bot próprio sem LLM), que dependem do token do bot | Corte percorre do candidato à aprovação pelo painel | **Concluída no código** (Telegram pendente) |
| **11. YouTube** | OAuth por perfil de canal, token de renovação cifrado, envio retomável e idempotente, capa, legenda, agendamento com `publishAt`, cota nos dois baldes com espera e retomada, cópia da permissão no envio ([ADR-0016](adr/0016-publicacao-no-youtube.md)). **Pendente:** playlist, calendário automático e `AUTO_PUBLISH` | Upload real validado; repetir o job não duplica; permissão expirada bloqueia | **Concluída no código** (falta validar com o OAuth real) |
| **12. Analytics** | Coleta diária, `CONTENT_SCORE`, relatórios por tema, duração, hook e horário, receita estimada e custo por corte publicado | Histórico coletado e relatórios explicáveis | |
| **13. Otimização** | Uso das métricas nos scores, S3, GPU opcional | Meta de 10 vídeos/semana sustentada por 4 semanas | |

## Marco de produto

O primeiro resultado que dá valor real é a **Fase 7**: de um vídeo próprio enviado até um corte legendado para baixar, publicando à mão. Convém usá-lo por algumas semanas antes de investir nas fases de automação, pois isso mostra se a seleção de cortes é boa o bastante.

## Implantação na VPS (no radar)

O ClipForge vai rodar na VPS do responsável, que já hospeda outras aplicações, e será acessado por **`clipforge.devnture.com.br`**. Ainda não foi feito; estas são as condições para fazer sem afetar o que já está lá:

1. **Levantamento antes de tudo, sem alterar nada:** o que já roda na VPS, portas ocupadas, proxy reverso existente, CPU, memória e disco livres, versão do Docker.
2. **Isolamento:** projeto Compose próprio (`name: clipforge`, já configurado), redes e volumes próprios, comandos sempre com `-p clipforge`. O único serviço com porta é o Nginx, ligado só a `127.0.0.1`. Nada de `network_mode: host` nem de mexer em contêineres alheios.
3. **Limites de recursos:** `cpus` e `mem_limit` por serviço, sobretudo no `worker-media`, já que a transcrição ocupa toda a CPU que encontrar. Os valores saem do levantamento do item 1. Referência medida em 05/12/2026: a transcrição de um episódio de 2 h usa cerca de 1,5 GB, e a renderização de 1080p mais 1 GB. O `worker-media` precisa de pelo menos 4 GB só para ele. Numa máquina de 8 GB, rodar testes ou builds ao lado de uma transcrição já fez o sistema encerrar o processo por falta de memória. Na VPS, não rodar a suíte de testes junto da produção.
4. **Borda:** o proxy reverso da VPS encaminha o subdomínio para `127.0.0.1:8080`, com TLS (Let's Encrypt). Se não houver proxy, um Caddy ou Nginx do host faz esse papel.
5. **DNS:** na zona do domínio na HostGator, um registro `A` para `clipforge` apontando para o IP da VPS. A HostGator só resolve o nome; o tráfego vai direto para a VPS.
6. **Segredos:** o `.env` fica só na VPS, com permissão restrita, nunca no repositório.

## Pendências fora do código

São decisões do responsável pelo canal, das quais a meta de 10 vídeos/semana depende:

1. **Fonte de arquivos:** garantir acervo próprio ou parceiros que enviem os arquivos, pois o YouTube não permite baixá-los ([ADR-0004](adr/0004-aquisicao-de-arquivos.md)).
2. **Monetização:** definir que contribuição própria os cortes terão, por causa da política de conteúdo reutilizado (risco E3).
3. **Projeto no Google Cloud:** criado, e a chave já atende a descoberta. Para publicar, criar um cliente OAuth "Aplicativo da Web" com o redirecionamento `https://clipforge.devnture.com.br/api/v1/youtube/callback` e preencher `GOOGLE_OAUTH_*` e `TOKEN_ENCRYPTION_KEY`. A auditoria deixou de ser necessária (E5 superada em 02/11/2026).
