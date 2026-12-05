# ADR-0010: Cortes longos, só de episódios completos

**Status:** aceita (05/12/2026). Substitui o formato curto do [ADR-0009](0009-selecao-de-cortes-com-ia.md); as regras de conferência, custo e política de conteúdo continuam valendo.

**Contexto.** O planejamento inicial assumiu cortes verticais de 30 a 90 segundos (Shorts). Não foi isso que o responsável pediu. O objetivo é **publicar cortes de podcasts e programas de temas diversos para monetizar vários canais do YouTube**, no formato dos canais de cortes: vídeos horizontais de vários minutos.

Esse formato também é o que remunera melhor. Vídeos longos de 8 minutos ou mais aceitam anúncios no meio, e a entrada no Programa de Parcerias conta horas assistidas de vídeos longos. Shorts pagam pouco por visualização e servem mais para descoberta.

Há ainda um segundo risco. Canais de cortes copiam uns dos outros, e cortar um corte multiplica o risco de conteúdo reutilizado e de reivindicação pelo Content ID.

**Decisão.**

1. **Duração de 12 a 35 minutos** (`CLIP_MIN_SECONDS=720`, `CLIP_MAX_SECONDS=2100`), configurável. O corte é horizontal, 16:9.
2. **Seleção por assunto, não por momento.**
   - A IA recebe o episódio inteiro, em janelas de 2 horas sobrepostas em 40 minutos. Assim, um corte de até 35 minutos sempre cabe inteiro numa janela, e um episódio de até 2 horas é lido numa chamada só.
   - Ela propõe até 6 assuntos completos por janela.
   - Acima de `ANALYSIS_MAX_BLOCKS` janelas (padrão 4, cerca de 5,5 h), o modelo barato faz a triagem, como antes.
3. **Âncoras literais.** Cada corte é definido só por `start_quote` e `end_quote`, as primeiras e as últimas 8 a 20 palavras, copiadas da transcrição. O código confere as duas na ordem da fala, com no mínimo 5 palavras cada, para a frase não se repetir no episódio. O corte é tudo o que fica entre elas. Tempos, fronteiras de frase, score, alegações e política seguem o ADR-0009.
4. **Capítulos conferidos.** O modelo propõe de 3 a 8 capítulos, cada um com título e a citação de onde começa.
   - O código mantém só os que conferem dentro do corte, em ordem e com pelo menos 10 s entre si.
   - O primeiro sempre começa em 0:00, como o YouTube exige.
   - Um capítulo inválido é descartado sem descartar o corte.
   - Os capítulos ficam prontos para a descrição (Fase 9).
5. **Só episódios completos dos canais originais.** Isso vale como regra do sistema, não como recomendação:
   - **Cadastro da fonte:** um nome, canal ou endereço que se apresenta como canal de cortes ("Cortes do…", `@cortesdo…`, "…Clips", "Highlights", "Melhores momentos") é recusado com a orientação de cadastrar o canal original.
   - **Descoberta:** um vídeo de canal de cortes (`CUT_CHANNEL`), um título que é um corte ("- Corte", "(Corte)", "#shorts", "melhores momentos") (`CUT_VIDEO`) ou um vídeo mais curto que `SOURCE_MIN_DURATION_MINUTES` (padrão 30) (`NOT_FULL_EPISODE`) entra como recusado, com o motivo visível no painel.
   - **Arquivo enviado:** a duração é conferida de novo na extração do áudio, e um arquivo curto demais falha com a explicação.
   - **Padrões estreitos:** "corte", no singular e solto, não dispara a regra, para não recusar "O corte de gastos" ou "Corte de cabelo".
6. **Pré-score.** O fator de duração passa a premiar episódios de 45 minutos a 3 horas, que rendem vários cortes longos.

**O que não muda.** Baixar do YouTube continua fora, mesmo com o aval do criador ([ADR-0004](0004-aquisicao-de-arquivos.md)). Os arquivos vêm do criador, de programas oficiais de cortes ou de outra origem que permita o download. O portão de permissão continua sendo a única regra legal.

**Consequências.**

- O editor (Fase 6) fica mais simples: mantém o 16:9 e troca o reenquadramento vertical por remoção de silêncios, abertura e vinhetas.
- A thumbnail (Fase 8) e a contribuição própria (introdução com contexto, capítulos e créditos, Fase 9) ganham peso, porque são o que diferencia o canal e protege a monetização.
- O custo de IA por hora de áudio fica parecido ou menor, porque o episódio é lido em poucas chamadas grandes.
- Os vídeos de referência da validação da Fase 5 (17 a 25 minutos) passam a ser curtos demais para o formato. A seleção longa precisa ser validada com um episódio de pelo menos 45 minutos.
- As heurísticas de canal de cortes podem errar nos dois sentidos. Um falso negativo ainda passa pela revisão humana, e um falso positivo aparece no painel com o motivo, para o administrador avaliar.

## Referências

- Google. *Programa de Parcerias do YouTube: visão geral e requisitos*. <https://support.google.com/youtube/answer/72851>
- Google. *Anúncios no meio do vídeo (mid-roll) em vídeos de 8 minutos ou mais*. <https://support.google.com/youtube/answer/6175006>
- Google. *Políticas de monetização do YouTube* (conteúdo reutilizado). <https://support.google.com/youtube/answer/1311392>
- Google. *Como funciona o Content ID*. <https://support.google.com/youtube/answer/2797370>
- Google. *Capítulos de vídeo* (primeiro em 0:00, pelo menos três, de 10 segundos ou mais). <https://support.google.com/youtube/answer/9884579>
- YouTube. *Políticas para desenvolvedores*, III.E.1 e III.I.14. <https://developers.google.com/youtube/terms/developer-policies>
