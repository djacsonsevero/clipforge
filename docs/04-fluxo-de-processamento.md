# 4. Fluxo de processamento

## 4.1 Vídeo-fonte

Um vídeo-fonte percorre estes estados até gerar candidatos.

```mermaid
stateDiagram-v2
    [*] --> DISCOVERED
    DISCOVERED --> AUTHORIZED: portão de permissão aprovado
    DISCOVERED --> REJECTED: não autorizado
    AUTHORIZED --> AWAITING_ASSET: sem origem automática de arquivo
    AWAITING_ASSET --> DOWNLOADING: arquivo enviado ou disponível
    AWAITING_ASSET --> REJECTED: vídeo perdeu a licença declarada
    REJECTED --> AUTHORIZED: vídeo ganhou a licença declarada
    AUTHORIZED --> DOWNLOADING
    DOWNLOADING --> DOWNLOADED
    DOWNLOADED --> TRANSCRIBING
    TRANSCRIBING --> TRANSCRIBED
    TRANSCRIBED --> ANALYZING
    ANALYZING --> CANDIDATES_FOUND
    DOWNLOADING --> FAILED
    DOWNLOADED --> FAILED
    TRANSCRIBING --> FAILED
    ANALYZING --> FAILED
    FAILED --> DOWNLOADED: nova tentativa, com arquivo
    FAILED --> AWAITING_ASSET: nova tentativa, sem arquivo
```

`AWAITING_ASSET` não constava da lista original; é necessário por causa da restrição E1 ([ADR-0004](adr/0004-aquisicao-de-arquivos.md)).

## 4.2 Corte

Cada candidato aprovado vira um corte com ciclo próprio.

```mermaid
stateDiagram-v2
    [*] --> EDITING: score >= mínimo
    EDITING --> RENDERED
    RENDERED --> READY_FOR_REVIEW: quality check aprovado
    RENDERED --> FAILED: quality check reprovado
    READY_FOR_REVIEW --> APPROVED: humano, ou AUTO_PUBLISH sem sinalização
    READY_FOR_REVIEW --> REJECTED
    READY_FOR_REVIEW --> EDITING: editar ou regenerar
    APPROVED --> SCHEDULED: vaga no calendário
    SCHEDULED --> PUBLISHED: portão e QC reconfirmados
    SCHEDULED --> FAILED
    EDITING --> FAILED
```

## 4.3 Sequência de jobs

| # | Job | Fila | Entrada → saída | Tempo limite | Tentativas |
|---|-----|------|-----------------|--------------|------------|
| 1 | `discovery.discover_source` | default | fonte autorizada → `source_videos` | 5 min | 3 |
| — | `discovery.refresh_metadata` | default | metadados com mais de 25 dias → atualizados ou expurgados | 10 min | 3 |
| 2 | `media.download_asset` | media | **portão** + link direto → `video_assets` com SHA-256. O envio manual faz o mesmo pela API, sem job | 2 h | 3 |
| 3 | `media.extract_audio` | media | **portão** + vídeo → validação do arquivo e WAV 16 kHz mono | 15 min | 2 |
| 4 | `media.transcribe` | media | **portão** + áudio → segmentos e palavras; **portão** de novo antes de gravar | 4 h | 2, mas estourar o tempo não repete |
| 5–6 | `ai.select_clips` | ai | **portão** + transcrição → blocos → `clip_candidates` conferidos; **portão** de novo antes de gravar. Sem chave ou sem orçamento, é pulado e o vídeo espera transcrito | 30 min | 3 |
| 7 | `media.render_clip` | media | **portão** + candidato aprovado → MP4 1920×1080 (16:9) com abertura, crédito, encerramento e -14 LUFS; checagem técnica no arquivo; **portão** de novo antes de gravar | 3 h | 2, mas estourar o tempo não repete |
| 8 | `generate_caption` | media | palavras → SRT, VTT, ASS | 5 min | 2 |
| 9 | `generate_thumbnail` | media | quadro + conceito → imagem | 5 min | 2 |
| 10 | `generate_metadata` | default | corte → 5 títulos, descrição, créditos, hashtags | 5 min | 3 |
| 11 | `quality_check` | default | render + metadados → relatório | 10 min | 1 |
| 12 | `publish_video` | publish | **portão + QC** → vídeo no YouTube | 1 h | 5 |
| 13 | `collect_analytics` | default | publicações → `analytics` | 10 min | 5 |

Todo job grava uma linha em `processing_jobs` com status, tentativa, prioridade, erro, duração e custo. Os jobs de mídia herdam a prioridade do pré-score do vídeo: com um job por vez, o vídeo de maior demanda é transcrito primeiro. Retries usam espera exponencial com variação aleatória. Erros permanentes (permissão negada, arquivo corrompido) não são repetidos.

**Todo job é idempotente.** A `idempotency_key` (por exemplo, `render_clip:<clip_id>:<versão>`) impede o trabalho duplicado, e isso é o que torna seguro repetir um job depois de uma queda. Uma mensagem reentregue não executa o job de novo, e um job que não terminou (como o de um worker que morreu) é encerrado como `STALE` pelo ciclo seguinte do agendador.

**Arquivos não confiáveis.** O FFmpeg só abre formatos de arquivo único e só lê do disco, o que recusa playlists disfarçadas de vídeo. Um link direto precisa apontar para um IP público a cada redirecionamento, e links do YouTube são recusados.

**Agendamento.** O Beat dispara `discovery.dispatch` a cada minuto. Esse ciclo encerra jobs travados e cria os jobs vencidos a partir do banco, sem chamar APIs externas. Ele também retoma, uma vez por hora e até 5 por vez, os vídeos transcritos que esperam análise por falta de chave ou de orçamento.

## 4.4 Seleção de cortes

A implementação e os limites estão no [ADR-0009](adr/0009-selecao-de-cortes-com-ia.md), e o formato longo no [ADR-0010](adr/0010-cortes-longos-de-episodios-completos.md): a IA lê o episódio inteiro, em janelas de 2 horas, e propõe assuntos completos de 12 a 35 minutos, ancorados no início e no fim por citação literal, com capítulos também conferidos. Os passos abaixo descrevem a conferência, comum aos dois formatos.

1. **Pré-segmentação determinística.** Divide a transcrição em blocos de cerca de 6 minutos, com 1 minuto de sobreposição, terminando em fim de segmento. Acima de `ANALYSIS_MAX_BLOCKS`, um modelo barato faz a triagem dos blocos mais promissores.
2. **Análise por LLM com saída estruturada.** Para cada bloco: tipo de momento (revelação, conflito, pergunta, história…), hook, setup, development, payoff, justificativa e notas por dimensão.
3. **Validação por código,** e é ela que protege contra alucinação:
   - os textos de hook, setup e payoff devem existir literalmente na transcrição;
   - os timestamps são recalculados a partir das palavras, sem confiar nos valores do LLM;
   - o início é ajustado para o limite de frase mais próximo, recuando se faltar contexto;
   - as durações respeitam `CLIP_MIN_SECONDS` e `CLIP_MAX_SECONDS` (padrão 12 a 35 minutos, [ADR-0010](adr/0010-cortes-longos-de-episodios-completos.md)).
4. **Score híbrido.** Semântica 25, retenção 25, completude 20 e emoção 15 vêm do LLM; a parte linguística (15) é calculada pelo código (ritmo, confiança da transcrição e pausas). As notas do LLM tendem a ser otimistas: as instruções trazem uma régua explícita, e a calibração com dados reais de retenção fica para a Fase 12. Completude abaixo de 50 descarta o corte.
5. **Classificação de alegações e conteúdo sensível.** Registra CLAIM, OPINION, FACT, SPECULATION ou UNVERIFIED; sinalizações mandam o corte para revisão obrigatória.

| Score | Classe | Ação |
|-------|--------|------|
| 90–100 | Excelente | Segue |
| 80–89 | Muito bom | Segue |
| 70–79 | Bom | Segue |
| 60–69 | Aceitável | Segue só se faltar material para a meta da semana |
| < 60 | — | Rejeitado automaticamente |

## 4.5 Render

`seleção → remoção de silêncios longos → abertura e vinhetas → marca → legendas (opcionais) → loudnorm (-14 LUFS) → H.264 + AAC, 1920×1080, 30 fps`. O formato é horizontal, sem reenquadramento ([ADR-0010](adr/0010-cortes-longos-de-episodios-completos.md)).

Os presets (`CLEAN`, `DYNAMIC`, `DOCUMENTARY`, `DEBATE`, `CONSPIRACY`) são dados, não código: cada um é um conjunto validado de parâmetros de enquadramento, legenda e marca. `CONSPIRACY` e `DEBATE` exibem por padrão o aviso "alegação não verificada" quando houver afirmação sem fonte.

## 4.6 Quality check

Se qualquer item falhar, **o corte não é publicado**.

| Área | Verificação | Ferramenta |
|------|-------------|------------|
| Técnica | resolução 1920×1080, H.264/AAC, decodificação completa sem erros | `ffprobe`, `ffmpeg -f null` |
| Técnica | duração dentro do limite e igual à esperada (±0,5 s) | `ffprobe` |
| Áudio | loudness dentro da meta, sem silêncio prolongado, sem clipping | `ebur128`, `silencedetect` |
| Vídeo | sem trechos pretos ou congelados | `blackdetect`, `freezedetect` |
| Legenda | presente, sincronizada, sem linhas além do limite | análise do ASS |
| Metadados | thumbnail, título, descrição, categoria e créditos preenchidos | código |
| Editorial | título não afirma como fato o que foi classificado como SPECULATION/UNVERIFIED | código + LLM |
| Legal | origem registrada, permissão válida **neste momento** | portão de permissão |

## 4.7 Modos de operação

| `AUTO_MODE` | `AUTO_PUBLISH` | Comportamento |
|-------------|----------------|---------------|
| `false` | `false` | Cada etapa é disparada manualmente. |
| `true` | `false` | **Padrão recomendado.** Tudo é produzido e aguarda aprovação na tela de Revisão. |
| `true` | `true` | Publica o que passar no QC, exceto cortes sinalizados, que continuam exigindo revisão. Ligar exige ação do administrador e fica auditado. |
