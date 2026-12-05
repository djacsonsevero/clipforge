# ADR-0011: Editor de cortes longos

**Status:** aceita (05/12/2026)

**Contexto.** Com os cortes longos escolhidos e conferidos ([ADR-0010](0010-cortes-longos-de-episodios-completos.md)), falta transformar o trecho num vídeo publicável:

- horizontal, com a identidade do canal;
- com crédito ao programa original, exigido pelas autorizações e pelas licenças CC BY-SA;
- com áudio em volume consistente;
- sem os silêncios longos que derrubam a atenção num vídeo de 30 minutos.

Tudo isso roda na CPU da VPS e precisa ser verificável sem alguém assistir ao vídeo inteiro.

**Decisão.**

1. **O plano é do domínio, a execução é do pacote de vídeo.** `clipforge_core.domain.editing` decide o que entra e onde caem os capítulos, sem FFmpeg. `packages/video` só executa. O plano é testado em milissegundos, e o FFmpeg em testes de integração.
2. **Silêncios pela transcrição.** Pausas entre palavras acima de 2 s viram 0,6 s. Os tempos vêm das palavras, não de um detector de áudio: não há risco de cortar uma fala baixa, e o mesmo mapa reposiciona os capítulos. O que foi dito não muda; só a pausa encurta.
3. **Estrutura do vídeo, em 1920×1080 a 30 fps, H.264 e AAC 48 kHz:**
   - **Abertura de 7 s:** título, o resumo do corte como contexto e "Trecho de <programa>". Quando o corte tem alegações não verificadas, a abertura mostra também o aviso "relato pessoal".
   - **O trecho:** com fonte de vídeo, ajustado a 16:9 com faixas na cor da marca. Com fonte só de áudio, fundo da marca com o título e a forma de onda da fala.
   - **Marca e crédito:** ícone da marca no canto com 60% de opacidade, e crédito nos 10 primeiros e nos 10 últimos segundos, com a nota da licença ("com autorização" ou "licença CC BY-SA, trecho editado").
   - **Encerramento de 5 s:** "Episódio completo: <programa>" e a chamada para ação do perfil.
4. **Capítulos no tempo do vídeo final.** O primeiro fica em 0:00 e cobre também a abertura, porque um capítulo só da abertura teria menos dos 10 s exigidos. Os demais andam 7 s e descontam as pausas removidas. O painel entrega o texto pronto para a descrição.
5. **Loudness em -14 LUFS** (pico real de -1,5 dBTP), com o `loudnorm` em duas passadas. A primeira mede o áudio já sem os silêncios; a segunda aplica a correção linear. O YouTube não publica um alvo oficial, mas normaliza a reprodução perto desse valor. Entregar já nele evita que o vídeo fique baixo ao lado dos concorrentes ou seja comprimido.
6. **Textos fora da linha de comando.** Títulos, contexto e créditos vão para o FFmpeg por arquivo (`textfile`), e o grafo de filtros vai por `-filter_complex_script`. Um título com aspas, dois-pontos ou quebra de linha não altera o filtro. O arquivo de origem continua sob os mesmos limites de formato da extração ([ADR-0004](0004-aquisicao-de-arquivos.md)). Uma capa embutida num MP3 não é tratada como vídeo.
7. **Identidade no perfil de canal.** `brand_colors` guarda as cores em hex, com fallback neutro para valores inválidos. `brand_icon` aponta um arquivo de `assets/brand`, que vai na imagem do worker, e só arquivos dentro dessa pasta são aceitos. As fontes são Montserrat e Inter, sob a licença OFL e empacotadas no Debian.
8. **Checagem técnica no arquivo final:**
   - **O que mede:** resolução, codecs, duração (±1,5 s do plano), loudness integrado (±1,5 LU de -14) e pico (até -0,5 dBFS), medidos com `ffprobe` e `ebur128` no próprio MP4.
   - **Aprovado:** o corte vai para `READY_FOR_REVIEW`.
   - **Reprovado:** o corte vai para `FAILED`, com os problemas listados.
9. **Ciclo e fila.**
   - `clips` guarda uma linha por candidato. Gerar de novo cria uma nova versão, com outro arquivo e nova chave de idempotência.
   - O job `media.render_clip` roda no `worker-media`, com um job por vez, a prioridade do vídeo e até 3 h de limite.
   - O progresso vem do `-progress` do FFmpeg.
   - Uma falha marca o corte como `FAILED`, e o portão de permissão é conferido antes e depois de renderizar.

**Fora do escopo desta fase:**

- Legendas embutidas, que vêm na Fase 7.
- Introdução narrada.
- Recorte de rosto (rastreio), dispensável no formato 16:9.
- Aprovação e rejeição pela tela de revisão (Fase 10). Até lá, o corte fica em `READY_FOR_REVIEW` e pode ser baixado.

**Consequências.**

- Um corte de 35 minutos em 1080p leva da ordem da própria duração para renderizar na CPU, e ocupa o `worker-media`, que também transcreve.
- Com o volume da meta (10 vídeos por semana), cabe na mesma máquina. Na VPS, o `worker-media` precisa de limite de CPU próprio, para não afetar as outras aplicações.
- O vídeo final já atende às condições da CC BY-SA (crédito, nota de licença e aviso de modificação) e do aviso de relato pessoal. A descrição completa, com links, vem na Fase 9.

## Referências

- FFmpeg. *Filters documentation*: `loudnorm`, `ebur128`, `drawtext`, `showwaves`, `concat`, `overlay`. <https://ffmpeg.org/ffmpeg-filters.html>
- ITU-R. *Recommendation BS.1770-5: Algorithms to measure audio programme loudness and true-peak audio level*, 2023. <https://www.itu.int/rec/R-REC-BS.1770>
- EBU. *R 128: Loudness normalisation and permitted maximum level of audio signals*, 2023. <https://tech.ebu.ch/publications/r128>
- AES. *TD1008: Recommendations for Loudness of Internet Audio Streaming and On-Demand Distribution*, 2021. <https://www.aes.org/technical/documentDownloads.cfm?docID=731>
- Google. *Configurações de codificação recomendadas para upload no YouTube*. <https://support.google.com/youtube/answer/1722171>
- Google. *Capítulos de vídeo*. <https://support.google.com/youtube/answer/9884579>
- Creative Commons. *Attribution-ShareAlike 4.0 International: Legal Code* (crédito, indicação de licença e de modificação). <https://creativecommons.org/licenses/by-sa/4.0/legalcode>
