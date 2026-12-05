# 1. Análise de requisitos

O ClipForge é uma linha de produção que transforma vídeos **cuja utilização está autorizada** em cortes longos e horizontais, de 12 a 35 minutos, prontos para publicação ([ADR-0010](adr/0010-cortes-longos-de-episodios-completos.md)): cerca de 10 por semana (2 por dia útil), com revisão humana por padrão e rastreabilidade de origem do começo ao fim.

Prioridade de engenharia, na ordem definida para o produto: **funcionar → ser estável → ser automático → ser escalável**.

## 1.1 Restrições externas que mudam o projeto

Estes fatos vêm de documentação oficial consultada em 31/10/2026. Eles têm mais peso que qualquer preferência de arquitetura, por isso aparecem primeiro.

| # | Fato | Impacto no ClipForge |
|---|------|----------------------|
| E1 | As [Developer Policies do YouTube](https://developers.google.com/youtube/terms/developer-policies) (III.E.1) proíbem clientes da API de baixar ou armazenar cópias de conteúdo audiovisual do YouTube sem aprovação prévia por escrito do YouTube. A seção III.I.14 proíbe usar tecnologia que não seja a API para acessar esse conteúdo. | **A permissão do dono do canal não basta para baixar do YouTube.** A descoberta pode usar a API para metadados, mas o arquivo tem de chegar por outro caminho autorizado. Ver [ADR-0004](adr/0004-aquisicao-de-arquivos.md). |
| E2 | A mesma política (III.E.4) limita a 30 dias a retenção de dados da API sem atualização, e exige reconfirmar a autorização do usuário a cada 30 dias para dados de analytics. | Metadados de canais de terceiros precisam de um job de atualização ou expurgo. O analytics do próprio canal precisa revalidar o OAuth a cada 30 dias. |
| E3 | A [política de monetização](https://support.google.com/youtube/answer/1311392) trata "conteúdo reutilizado" e "conteúdo inautêntico" no nível do **canal inteiro**. Reutilização é aceitável quando há diferença significativa em relação ao original. Conteúdo feito em massa a partir de templates genéricos é inelegível. | **É o maior risco de negócio do produto**, mesmo com todas as licenças em dia: uma permissão de uso não torna o canal elegível para monetização. Os cortes precisam de contribuição editorial própria, e o modo automático não pode gerar peças indistinguíveis entre si. Ver seção 1.4. |
| E4 | [Cotas da Data API](https://developers.google.com/youtube/v3/determine_quota_cost), revisadas em junho/2026: `videos.insert` e `search.list` têm buckets próprios de 100 chamadas/dia; o restante divide 10.000 unidades/dia; `thumbnails.set` e `playlistItems.insert` custam 50 unidades. | A cota é suficiente para 2 vídeos/dia. A descoberta deve usar `playlistItems.list` + `videos.list` (1 unidade cada) em vez de `search.list`. |
| E5 | **Ponto contraditório na documentação oficial.** A [página do `videos.insert`](https://developers.google.com/youtube/v3/docs/videos/insert) diz que vídeos de projetos não verificados *não* ficam restritos a privado. O [histórico de revisões](https://developers.google.com/youtube/v3/revision_history) registra a regra de 2020 que os restringia e exigia auditoria. | Validar com um upload real logo no início da Fase 11. Reservar prazo para a auditoria de conformidade caso a trava ainda exista. |
| E6 | O campo `status.containsSyntheticMedia` existe no upload, e `status.publishAt` faz o agendamento. | O agendamento é nativo. A declaração de mídia sintética vira um campo obrigatório na revisão quando houver elemento gerado por IA que pareça real. |

As licenças Creative Commons também limitam o que o sistema pode fazer, e cada uma tem uma regra diferente:

| Licença | Cortar e adaptar | Canal monetizado | Tratamento no sistema |
|---------|------------------|------------------|-----------------------|
| CC0 / domínio público | Sim | Sim | Permitida |
| CC BY | Sim, com crédito | Sim | Permitida; crédito obrigatório na descrição |
| CC BY-SA | Sim, com crédito e mesma licença | Sim | Bloqueada por padrão até o administrador aceitar a obrigação de compartilhamento pela mesma licença |
| CC BY-NC, BY-NC-SA | Sim, sem uso comercial | **Não** | Bloqueada se o canal for monetizado |
| CC BY-ND, BY-NC-ND | **Não**: corte legendado e reenquadrado tende a ser adaptação | Não se aplica | Bloqueada, exceto com permissão específica registrada |

Esta matriz é uma regra de engenharia conservadora e não substitui orientação jurídica. Os casos duvidosos ficam com status `PENDING` até uma pessoa decidir.

## 1.2 Ambiguidades e decisões tomadas

Decisões já tomadas para o trabalho não parar. Todas podem ser revistas; as que têm custo alto de reversão têm ADR.

| # | Ambiguidade no pedido | Decisão |
|---|----------------------|---------|
| A1 | A lista de estados mistura o ciclo do vídeo-fonte com o do corte, mas um vídeo gera vários cortes. | **Duas máquinas de estado**, uma para `source_videos` e outra para `clips` ([ADR-0005](adr/0005-duas-maquinas-de-estado.md)). |
| A2 | `AUTHORIZED` é estado do pipeline e também status de permissão. | São coisas separadas. `permission_status` é a fonte da verdade legal; o estado `AUTHORIZED` só registra que o vídeo passou pelo portão. |
| A3 | Vídeo autorizado, mas sem caminho legítimo para obter o arquivo (consequência de E1). | **Novo estado `AWAITING_ASSET`**: o sistema aguarda upload manual ou envio pelo parceiro, e a revisão mostra a pendência. |
| A4 | Permissão no nível da fonte ou do vídeo? | Nos dois. A permissão da fonte é herdada; o vídeo pode restringi-la com uma licença própria. Vale sempre a mais restritiva. |
| A5 | A permissão pode expirar depois do render. | O portão roda no download, no render e **de novo imediatamente antes da publicação**. |
| A6 | O `RELEVANCE_SCORE` usa qualidade de áudio e densidade de informação, indisponíveis antes de obter o arquivo. | **Duas etapas**: pré-score por metadados na descoberta; score final após a transcrição. |
| A7 | Pesos do `clip_score` não definidos. | Padrão configurável: semântico 25, retenção 25, completude 20, linguístico 15, emocional 15. Completude abaixo de 50 rejeita o corte, qualquer que seja o total. |
| A8 | "Hook em 0–3 s" pode induzir a reordenar a fala, o que entra em conflito com "não alterar o significado". | **Só cortes contíguos na v1**: nada de cold open nem de reordenação. Remoção de silêncios e vícios só em edição explícita. |
| A9 | Como impedir citações falsas de um LLM? | Hook, setup e payoff devem ser **citações literais da transcrição**, conferidas por código. Candidato que não confere é descartado. Título e descrição passam pela classificação CLAIM/OPINION/FACT/SPECULATION/UNVERIFIED. |
| A10 | A verificação de desinformação parece prometer checagem de fatos. | O sistema **classifica e sinaliza**, não atesta verdade. `FACT` significa "apresentado como fato verificável pela fonte citada" e exige fonte registrada; sem ela, a afirmação fica `UNVERIFIED`. |
| A11 | "Marcar para revisão" vale para tudo? | Não vale para um caso: **conteúdo sexual envolvendo menores tem bloqueio definitivo**, sem opção de aprovar. Os demais vão para revisão. Tema religioso ou controverso, por si só, nunca dispara filtro. |
| A12 | Thumbnail "para CTR alto". | **Revisto pelo [ADR-0010](adr/0010-cortes-longos-de-episodios-completos.md):** o produto são cortes longos horizontais, em que a thumbnail decide o clique e é prioridade. Texto original: o YouTube dá pouco controle sobre a capa exibida em Shorts. O gerador é útil para cortes publicados também como vídeo normal; o valor em Shorts será medido na Fase 12, sem presumir ganho. |
| A13 | "IA de aprendizado" com 10 vídeos por semana. | Cerca de 40 amostras/mês não sustentam um modelo treinado. Começar com **estatística descritiva e encolhimento bayesiano** por tema, duração, hook e horário. Modelos só depois de centenas de publicações. |
| A14 | CTR nem sempre está disponível pela API. | Campo opcional; nenhuma regra pode depender dele. |
| A15 | `AUTO_PUBLISH` por variável de ambiente ou pelo painel? | Precisa dos dois: a variável é o **teto** (`false` impede tudo) e o painel é o interruptor, com registro de auditoria. Conteúdo sinalizado sempre exige revisão, mesmo com auto-publish ligado. |
| A16 | Idioma e fuso não definidos. | Saída em **pt-BR** e calendário em **America/Sao_Paulo**, ambos configuráveis. Traduzir conteúdo fica fora de escopo. |
| A17 | Whisper local ou por API? | Interface única; padrão **faster-whisper local em CPU** (a máquina tem 12 núcleos e 8 GB para o Docker). Timestamps por palavra são obrigatórios para as legendas. |
| A18 | Papéis de usuário não definidos. | `admin` e `reviewer`. Só `admin` altera permissões, limites e auto-publish. |
| A19 | Limites de custo sem valor. | Padrão de US$ 5/dia e US$ 50/mês, ajustável. Ao atingir o limite, jobs pagos pausam; publicação e analytics continuam. |
| A20 | Várias funcionalidades não têm fase no roteiro: autenticação, revisão, filtros, custos, qualidade, calendário. | Distribuídas no [roadmap](06-roadmap.md). Autenticação entra na Fase 2, antes de existir qualquer dado para proteger. |

## 1.3 Fora de escopo

Evasão de DRM, paywalls ou Content ID; download de vídeos do YouTube sem aprovação escrita dele; geração de falas ou vídeos sintéticos de pessoas reais; tradução e dublagem; plataformas além do YouTube.

## 1.4 Riscos principais

| Risco | Prob. | Impacto | Mitigação |
|-------|-------|---------|-----------|
| Canal desmonetizado por conteúdo reutilizado ou inautêntico (E3) | Alta | Alto | Presets variados, contexto editorial próprio, revisão humana padrão, medir o percentual de conteúdo próprio por canal e dar prioridade a ele. |
| Oferta insuficiente de vídeos autorizados (E1) | Alta | Alto | A meta de 10/semana depende de **acordos com parceiros que enviem arquivos** e de acervo próprio. Painel mostra quantos vídeos aguardam arquivo. |
| Transcrição errada vira legenda errada | Média | Médio | Confiança por palavra, destaque na revisão, nomes próprios em glossário religioso. |
| Corte tira uma fala de contexto em tema sensível | Média | Alto | Score de completude, classificação de alegações, revisão humana. |
| Disco cheio por causa dos arquivos de mídia | Alta | Médio | Política de retenção, painel de armazenamento, recusa de download abaixo de um limite de espaço. |
| Custo de LLM sem controle | Média | Médio | Orçamento conferido antes de cada chamada, cache por hash de transcrição, limites diário e mensal. |
