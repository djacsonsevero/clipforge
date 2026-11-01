# 6. Roadmap

Cada fase termina com testes passando, integração validada, documentação atualizada e commit. Uma fase só começa quando a anterior atende ao critério de saída.

| Fase | Entrega | Critério de saída | Status |
|------|---------|-------------------|--------|
| **1. Infraestrutura** | Docker, PostgreSQL, Redis, FastAPI, Celery, Next.js, Nginx, Alembic, logs, testes | Pilha sobe com um comando; uma tarefa vai da API ao worker e volta; painel exibe o status real | **Concluída** |
| **2. Fontes** | Autenticação, papéis, CSRF, auditoria; CRUD de fontes; `source_permissions`; portão de permissão; painel "Fontes" | Teste comprova que fonte não autorizada nunca avança; alterações ficam auditadas | **Concluída** |
| **3. Discovery** | `source_videos`, `processing_jobs`, Celery Beat, adaptador de YouTube (metadados), deduplicação, pré-score, atualização de 30 dias, estado `AWAITING_ASSET` | Fonte real gera vídeos sem duplicar; cota monitorada | **Concluída** |
| **4. Transcrição** | `packages/storage`, envio manual e `direct_url`, `extract_audio`, faster-whisper, segmentos com palavras, painel de armazenamento. Retenção de originais e anexo de comprovante ficaram para a Fase 10, quando houver cortes e revisão | Vídeo enviado vira transcrição com timestamps por palavra | **Concluída** |
| **5. IA de seleção** | `packages/ai`, `packages/content`, candidatos validados, score híbrido, filtros de conteúdo, classificação de alegações, controle de custos | Conjunto de vídeos de referência gera candidatos revisados; citação alterada é sempre descartada; limite de custo pausa o trabalho | Próxima |
| **6. Editor** | `packages/video`, reenquadramento, presets, branding, normalização | Corte renderizado em 1080×1920 com áudio em -14 LUFS | |
| **7. Legendas** | SRT, VTT, ASS, destaque de palavras, quebra de linha, configuração de estilo | Legenda embutida sincronizada, conferida no QC | |
| **8. Thumbnail** | Templates A–E, conceito por IA, composição | Thumbnail válida para cada corte | |
| **9. Metadata e qualidade** | 5 títulos avaliados, descrição com créditos, `quality_check` completo | Sem crédito ou com erro técnico, não há aprovação | |
| **10. Dashboard e Revisão** | Cards, tela de Revisão (aprovar, editar, rejeitar, regenerar), logs de jobs, custos | Corte percorre do candidato à aprovação pelo painel | |
| **11. YouTube** | OAuth, tokens cifrados, upload, agendamento, playlist, calendário, `AUTO_MODE`/`AUTO_PUBLISH` | Upload real validado (restrição E5); repetir o job não duplica; permissão expirada bloqueia | |
| **12. Analytics** | Coleta diária, `CONTENT_SCORE`, relatórios por tema, duração, hook e horário | Histórico coletado e relatórios explicáveis | |
| **13. Otimização** | Uso das métricas nos scores, S3, GPU opcional | Meta de 10 vídeos/semana sustentada por 4 semanas | |

## Marco de produto

O primeiro resultado que dá valor real é a **Fase 7**: de um vídeo próprio enviado até um corte legendado para baixar, publicando à mão. Convém usá-lo por algumas semanas antes de investir nas fases de automação, pois isso mostra se a seleção de cortes é boa o bastante.

## Pendências fora do código

São decisões do responsável pelo canal, das quais a meta de 10 vídeos/semana depende:

1. **Fonte de arquivos:** garantir acervo próprio ou parceiros que enviem os arquivos, pois o YouTube não permite baixá-los ([ADR-0004](adr/0004-aquisicao-de-arquivos.md)).
2. **Monetização:** definir que contribuição própria os cortes terão, por causa da política de conteúdo reutilizado (risco E3).
3. **Projeto no Google Cloud:** criado, e a chave já atende a descoberta. Se a restrição E5 se confirmar, passar pela auditoria antes da Fase 11.
