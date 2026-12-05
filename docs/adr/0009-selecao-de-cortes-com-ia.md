# ADR-0009: Seleção de cortes com IA

**Status:** aceita (05/12/2026). O formato curto (30 a 90 s, gancho, contexto e conclusão) foi substituído pelos cortes longos do [ADR-0010](0010-cortes-longos-de-episodios-completos.md); conferência literal, score, alegações, política de conteúdo e custo continuam valendo.

**Contexto.** Com a transcrição pronta (Fase 4), falta escolher que trechos viram cortes. Um modelo de linguagem lê bem uma conversa e percebe onde há gancho, tensão e conclusão. Mas ele também **inventa** com confiança: cita frases que ninguém disse, erra os tempos e dá nota alta ao próprio trabalho. Além disso, a transcrição é texto de terceiros, e pode conter instruções escritas para enganar o modelo. O custo é por token, e um vídeo de duas horas pode custar caro se for enviado inteiro.

**Decisão.**

1. **O modelo sugere, o código decide.** Regras ficam em `clipforge_core.domain.clips`, sem SDK nem banco. A resposta do modelo é tratada como texto não confiável:
   - gancho, contexto, desenvolvimento (opcional) e conclusão precisam aparecer **literalmente** na transcrição, na ordem da fala. A comparação ignora caixa e pontuação, mas não acentos, e quebra as palavras também em hífen e travessão: o Whisper transcreve "disse -lhes" e o modelo cita "disse-lhes", e as duas formas precisam casar. Basta uma palavra trocada para o candidato ser **descartado**, e ele nem é guardado;
   - os tempos saem das palavras transcritas, nunca da resposta. O corte recua até o início da frase (no máximo 10 s) e avança até o fim dela (no máximo 5 s), com uma folga de 150 ms e 300 ms que não invade a palavra vizinha;
   - só cortes contíguos e dentro de `CLIP_MIN_SECONDS`–`CLIP_MAX_SECONDS`.
2. **Score híbrido** de 0 a 100. Semântica (25), retenção (25), completude (20) e emoção (15) vêm do modelo, limitadas à escala. A parte **linguística (15) é calculada pelo código**, a partir do ritmo da fala, da confiança da transcrição e das pausas longas. Completude abaixo de 50 descarta, porque um corte que não fecha a ideia frustra quem assiste; abaixo de `CLIP_MIN_SCORE` também descarta. Os descartados ficam registrados com o motivo, para calibrar o score com os dados de retenção da Fase 12.
3. **Alegações.** O modelo lista as alegações do trecho; o código mantém só as que estão no trecho, palavra por palavra. Sem fonte registrada, `FACT` vira `UNVERIFIED` e guarda o que o modelo declarou. O sistema classifica e sinaliza, mas não atesta verdade (docs/01, A10).
4. **Política de conteúdo** em `content_policies`, uma linha por categoria (`allow`, `flag` ou `block`). `flag` exige revisão humana mesmo com publicação automática. Conteúdo sexual envolvendo menores é **bloqueio definitivo**: um gatilho no banco recusa alterar ou apagar essa linha, e só uma migração revisada mudaria isso. Tema religioso ou controverso nunca é categoria sensível por si só (docs/01, A11).
5. **Perfil de canal** (`channel_profiles`): nicho, público, tom, temas a evitar, glossário, estilo de edição, modelo de thumbnail e horários. A fonte aponta para um perfil; sem ele, vale o perfil padrão, que é único (índice parcial). O perfil entra nas instruções do modelo, e os campos de edição, thumbnail e horário já ficam prontos para as Fases 6, 8 e 11.
6. **Defesa contra instruções na transcrição.** A transcrição vai na mensagem do usuário, dentro de `<transcricao>`. As instruções estáveis ficam no `system` e mandam ignorar qualquer pedido que apareça no conteúdo. Como a saída é um JSON com schema fechado e tudo é conferido pelo código, uma injeção bem-sucedida, no pior caso, produz candidatos descartados.
7. **Um único job, `ai.select_clips`,** na fila `ai`, encadeado após a transcrição e com a prioridade herdada da fila de mídia. Ele substitui `analyze_content` e `generate_candidates` previstos no fluxo original, porque os dois liam o mesmo texto e dividiam o mesmo orçamento.
8. **Vídeos longos.** A transcrição é dividida em blocos de cerca de 6 minutos que terminam em fim de segmento e se sobrepõem em 1 minuto, para não perder um momento na divisa. Até `ANALYSIS_MAX_BLOCKS` (12), todos são analisados. Acima disso, o modelo barato (`LLM_MODEL_CHEAP`) faz uma triagem por interesse, e só os melhores vão ao modelo principal. Se a triagem falhar, uma amostra espalhada mantém o custo previsível. Candidatos que se sobrepõem em mais da metade são o mesmo momento, e fica o de maior score.
9. **Custo.**
   - Toda chamada é gravada em `llm_calls`, com tokens, custo e o modelo que de fato respondeu, e confirmada na hora: o gasto não some se o job falhar depois.
   - O orçamento diário e o mensal (`COST_LIMIT_DAILY_USD` e `COST_LIMIT_MONTHLY_USD`, contados em UTC) são conferidos **antes** de cada chamada. Uma única chamada pode passar um pouco do limite, nunca duas.
   - No limite, o vídeo volta para `TRANSCRIBED` e o job termina como pulado (`BUDGET_EXCEEDED`), sem falhar. O despachante horário retoma até 5 vídeos quando o limite renova, e o que já foi pago fica no cache.
   - **Cache por hash** do pedido (modelo, esforço, instruções, conteúdo, schema): repetir a análise do mesmo texto não paga de novo.
   - Um modelo fora da tabela de preços é cobrado pelo maior preço conhecido, para o controle pausar cedo em vez de estourar.
10. **Fornecedor.** O domínio conhece só a interface `LLMProvider` (`clipforge_core.domain.llm`). Por enquanto há só o adaptador da Anthropic (`packages/ai`). Ele usa:
    - saída estruturada (`output_config.format`), que garante um JSON válido contra o schema;
    - `effort` para dosar o raciocínio (padrão `medium`; `low` na triagem);
    - `cache_control` nas instruções estáveis;
    - a reserva de recusa no servidor (`fallbacks: "default"`) nos modelos que a oferecem, com o custo calculado pelo modelo que respondeu.

    Recusa e resposta cortada não geram candidatos e ficam contadas no resultado do job. Erros de chave, modelo ou pedido inválido viram mensagens fixas, e o detalhe do fornecedor fica só no log.
11. **Sem chave, sem erro.** A chave fica só no `worker`, e não na API. Sem `ANTHROPIC_API_KEY`, o job termina pulado (`LLM_NOT_CONFIGURED`) e o vídeo espera transcrito. Configurada a chave, o despachante horário retoma os pendentes.

**Fora do escopo desta fase.**

- O **score final de relevância** (A6), que combinaria o pré-score com os candidatos, fica para quando houver dados de retenção.
- O adaptador **OpenAI ou local**.
- A **tela de revisão** dos candidatos, que vem na Fase 10. Até lá, o painel mostra os candidatos no detalhe do vídeo.

**Validação com vídeos de referência (05/12/2026).** Três leituras em domínio público da LibriVox (um sermão de Vieira e dois trechos de Gênesis, 64 minutos no total) geraram 35 sugestões, das quais 31 viraram cortes propostos, de 35 a 89 segundos, com notas de 63 a 81. Custo: US$ 0,75, cerca de US$ 0,25 por vídeo de 20 minutos com `claude-opus-5-5` e esforço `medium`. A primeira rodada descartou 19 citações corretas por causa dos pronomes ligados por hífen. A regra foi corrigida e a conferência foi refeita a partir do cache, sem novo gasto. Os erros que sobram são da transcrição, em nomes próprios ("meu kizedec" no lugar de Melquisedeque).

**Consequências.**

- Nenhum corte entra no sistema com fala inventada ou tempos inventados, e isso é testado.
- O gasto é previsível e auditável por chamada.
- O pior caso de um modelo ruim ou de uma injeção é **perder** bons cortes, nunca publicar um ruim.
- O preço é que paráfrases legítimas do modelo também são descartadas: as instruções pedem citação exata.
- O cache de prompt do fornecedor só vale acima de um tamanho mínimo de prefixo, e as instruções atuais podem ficar abaixo dele; o cache próprio por hash não depende disso.

## Referências

- Anthropic. *Structured outputs*. Documentação da Claude API. <https://platform.claude.com/docs/en/build-with-claude/structured-outputs>
- Anthropic. *Prompt caching*. Documentação da Claude API. <https://platform.claude.com/docs/en/build-with-claude/prompt-caching>
- Anthropic. *Effort*. Documentação da Claude API. <https://platform.claude.com/docs/en/build-with-claude/effort>
- Anthropic. *Handling stop reasons* (recusa e `max_tokens`). Documentação da Claude API. <https://platform.claude.com/docs/en/build-with-claude/handling-stop-reasons>
- Anthropic. *Pricing*. Documentação da Claude API, consultada em 05/12/2026. <https://platform.claude.com/docs/en/about-claude/pricing>
- JI, Z. et al. Survey of Hallucination in Natural Language Generation. *ACM Computing Surveys*, v. 55, n. 12, 2023. DOI: 10.1145/3571730.
- GRESHAKE, K. et al. Not What You've Signed Up For: Compromising Real-World LLM-Integrated Applications with Indirect Prompt Injection. *AISec '23 (ACM CCS Workshop)*, 2023. DOI: 10.1145/3605764.3623985.
- OWASP. *Top 10 for LLM Applications 2025*: LLM01 Prompt Injection. <https://genai.owasp.org/llmrisk/llm01-prompt-injection/>
- ZHENG, L. et al. Judging LLM-as-a-Judge with MT-Bench and Chatbot Arena. *NeurIPS 2023 Datasets and Benchmarks*, 2023. arXiv:2306.05685.
- Google. *Políticas de monetização do YouTube* (conteúdo reutilizado e inautêntico). <https://support.google.com/youtube/answer/1311392>
