# ADR-0012: Legendas em arquivo para os cortes longos

**Status:** aceita (05/12/2026)

**Contexto.** O plano original previa legendas embutidas na imagem, com destaque palavra a palavra, o estilo dos cortes verticais curtos. No formato longo e horizontal ([ADR-0010](0010-cortes-longos-de-episodios-completos.md)), a legenda gravada na imagem cobre o vídeo por 30 minutos e não pode ser desligada por quem não quer.

Já a legenda **em arquivo**, enviada ao YouTube:
- pode ser ligada e desligada pela pessoa;
- tem tamanho ajustável;
- pode ser traduzida pelo próprio YouTube;
- é lida pelo sistema de busca da plataforma.

**Decisão.**

1. **Legendas em arquivo, não gravadas.** Cada corte gera SRT (para enviar ao YouTube na Fase 11) e VTT (para o player do painel), ao lado do MP4 e com o mesmo nome.
2. **Das palavras transcritas, no tempo do vídeo final.** Os tempos de cada palavra passam pelo mesmo mapa da edição, que soma a abertura de 7 s e desconta os silêncios encurtados ([ADR-0011](0011-editor-de-cortes-longos.md)). A legenda fica sincronizada sem nova transcrição.
3. **Regras de legibilidade usuais em legendagem:**
   - até 2 linhas de 42 caracteres;
   - de 1 a 7 segundos por legenda;
   - quebra preferida em fim de frase ou em pausa de 0,7 s ou mais;
   - linhas equilibradas;
   - nenhuma legenda invade a seguinte.
4. **Nomes próprios melhores na origem.** O glossário do perfil do canal vai ao Whisper como dica de vocabulário (`hotwords`, até 400 caracteres). Nomes como "Chico Xavier" ou "Melquisedeque" foram o erro mais comum na validação da Fase 5.

**Fora do escopo:**

- Legenda embutida com destaque de palavras (ASS). Fica como opção futura, se as métricas da Fase 12 mostrarem ganho.
- Revisão manual do texto da legenda, que vem com a tela de revisão da Fase 10.

**Consequências.** A legenda reflete a transcrição. Erros do Whisper que o glossário não corrige aparecem nela, e a revisão humana antes da publicação continua necessária.

## Referências

- W3C. *WebVTT: The Web Video Text Tracks Format*. <https://www.w3.org/TR/webvtt1/>
- Google. *Adicionar legendas e legendas ocultas* (formatos aceitos, inclusive SRT). <https://support.google.com/youtube/answer/2734796>
- Netflix. *Timed Text Style Guide: General Requirements* (42 caracteres por linha, 2 linhas, duração de 5/6 s a 7 s). <https://partnerhelp.netflixstudios.com/hc/en-us/articles/215758617>
- BBC. *Subtitle Guidelines* (quebra de linha e sincronia). <https://www.bbc.co.uk/accessibility/forproducts/guides/subtitles/>
- SYSTRAN. *faster-whisper*: parâmetros `hotwords` e `initial_prompt`. <https://github.com/SYSTRAN/faster-whisper>
