# ADR-0014: Metadados do corte e medidor de autenticidade

**Status:** aceita (05/12/2026)

**Contexto.** Um corte pronto para o YouTube precisa de título, descrição com crédito ao original e capítulos. Para o canal continuar monetizado, a sequência de cortes também não pode parecer produção em série (risco E3, conteúdo reutilizado ou repetitivo). A política do YouTube avalia o canal como um todo, não um vídeo isolado.

**Decisão.**

1. **Títulos da mesma chamada da seleção.** A IA devolve 4 títulos alternativos, com as mesmas regras do principal: fiéis ao que foi dito e sem apresentar especulação como fato.
   - O sistema guarda até 5 opções, com o principal primeiro.
   - Descarta vazios, repetidos (sem diferença de maiúsculas) e títulos acima de 100 caracteres, o limite do YouTube.
2. **Descrição montada pelo código, não escrita pela IA.** Ela reúne o que já foi conferido, nesta ordem:
   - resumo;
   - capítulos no tempo do vídeo final;
   - crédito ("Trecho do episódio X, de Y", com o link do episódio completo);
   - a linha de licença ou autorização;
   - o aviso de relato pessoal, quando houver;
   - a chamada para ação.

   O crédito vem antes da chamada: se for preciso cortar para caber nos 5.000 caracteres do YouTube, corta-se o final. A linha de licença cumpre as condições da CC BY-SA (indicar a licença, avisar a edição e manter a mesma licença) e registra a autorização explícita quando é o caso.
3. **Medidor de autenticidade.** Ele compara o corte com os 20 mais recentes do mesmo canal (prontos para revisão, aprovados, agendados ou publicados):
   - **título parecido:** semelhança de Jaccard das palavras significativas de 60% ou mais (-35);
   - **mesmo episódio repetido:** 3 ou mais cortes recentes do mesmo episódio (-25);
   - **um programa só:** mais de 60% dos cortes recentes do mesmo programa, a partir de 4 comparados (-20).

   O resultado é uma nota de 0 a 100 com os motivos. **É um alerta para a revisão, não um bloqueio:** a decisão de publicar continua humana.

**Fora do escopo:** avaliação de títulos com dados de clique, que exige histórico da Fase 12, e semelhança entre capas e entre presets visuais.

**Consequências.** O corte sai do editor com tudo o que um upload manual precisa. O medidor dá ao responsável um sinal objetivo de quando diversificar programas e episódios, que é a principal defesa contra a desmonetização de canais de cortes.

## Referências

- Google. *Políticas de monetização do YouTube* (conteúdo reutilizado e repetitivo). <https://support.google.com/youtube/answer/1311392>
- Google. *Adicionar capítulos*, *título e descrição* (limites de 100 e 5.000 caracteres). <https://support.google.com/youtube/answer/57404>
- Creative Commons. *Attribution-ShareAlike 4.0: Legal Code*, seção 3 (atribuição, indicação de modificação e mesma licença). <https://creativecommons.org/licenses/by-sa/4.0/legalcode>
- JACCARD, P. Étude comparative de la distribution florale dans une portion des Alpes et du Jura. *Bulletin de la Société Vaudoise des Sciences Naturelles*, v. 37, p. 547–579, 1901.
