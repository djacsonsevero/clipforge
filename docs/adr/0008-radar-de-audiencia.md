# ADR-0008: Radar de audiência

**Status:** aceita (05/12/2026)

**Contexto.** O pré-score ([ADR-0007](0007-regras-da-descoberta.md)) ordenava os vídeos só por tema, duração, novidade e palavras do título, sem nenhum sinal de público. Isso importa porque os dois recursos escassos do ClipForge são o **arquivo**, que depende de um parceiro enviar ([ADR-0004](0004-aquisicao-de-arquivos.md)), e a **CPU**: o `worker-media` transcreve um vídeo por vez, e um vídeo longo leva horas. Ferramentas para criadores, como a do concorrente analisado (Genie), usam "outliers" (vídeos que renderam muito acima da média do canal) para achar temas com demanda comprovada.

**Decisão.**

- **Views na mesma chamada.** `videos.list` passa a pedir também `statistics`. A tabela de custos da Data API cobra por método (1 unidade), e não por parte, então não há gasto extra de cota. Só a contagem pública de views é guardada (`view_count`). Canais que a escondem ficam sem o sinal.
- **Razão de outlier por canal** (`domain/audience.py`): views do vídeo ÷ mediana dos vídeos do mesmo canal. Só entram vídeos com 14 dias ou mais de publicação, porque a maior parte das views chega nas primeiras semanas. A base usa os 50 vídeos maduros mais recentes, e exige pelo menos 5. Abaixo disso, a razão fica vazia. O agrupamento é por `source_channel_id`, e não por fonte: uma fonte de vídeo avulso aproveita os demais vídeos do canal. O mesmo vídeo em duas fontes conta uma vez só.
- **Demanda no pré-score.** A razão vira um fator de 0 a 100 em escala logarítmica: a mediana vale 50, dez vezes a mediana vale 100 e um décimo vale 0. O log impede que um único viral esmague a fila. Pesos: tema 30, demanda 30, duração 20, novidade 10, interesse 10. **Fator desconhecido sai da média**, e os pesos dos demais são redistribuídos, para um vídeo novo ou de acervo não ser punido por falta de dado. Sem a demanda, os pesos efetivos ficam próximos dos anteriores.
- **Recalculado por canal** a cada página da descoberta e a cada lote da atualização de 25 dias, porque um vídeo novo muda a mediana dos vizinhos.
- **Prioridade na fila de mídia.** Download, extração e transcrição recebem a prioridade do Celery a partir do pré-score (score 90 a 100 → prioridade 0, a mais alta no Redis; sem score → 5). A transcrição herda a prioridade da extração.
- **Retenção.** `view_count` e `outlier_ratio` são dados da API e são apagados junto com os demais no expurgo de 30 dias.

**O que o sinal não faz.** Ele não autoriza nem rejeita nada: o portão de permissão continua sendo a única regra legal. Também não busca vídeos fora das fontes cadastradas, porque `search.list` tem limite próprio de 100 chamadas por dia, e procurar ideias em canais de terceiros fica para uma fase posterior, se fizer sentido.

**Consequências.** A fila passa a mostrar primeiro o que o público do canal já provou querer, e o painel exibe a razão (por exemplo, "3,2×"). Vídeos de acervo próprio não têm views e dependem só dos demais fatores. As views ficam com até 25 dias de atraso, o que basta para um sinal comparado apenas entre vídeos maduros.
