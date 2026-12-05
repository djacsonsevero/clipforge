# ADR-0013: Capa dos cortes

**Status:** aceita (05/12/2026)

**Contexto.** No formato longo ([ADR-0010](0010-cortes-longos-de-episodios-completos.md)), a capa é o que decide o clique na busca e nas sugestões do YouTube. O plano original previa cinco modelos (A a E) e um conceito gerado por IA. Para o primeiro canal, basta um modelo bem executado com a identidade do canal, que já pode ir para o upload.

**Decisão.**

1. **O texto vem da mesma chamada da seleção.** A IA sugere `thumbnail_text` (3 a 5 palavras, fiéis ao que foi dito) e `thumbnail_keyword` (a palavra de destaque), sem chamada nem custo extra.
   - **Sugestão inválida:** se for vazia, curta (menos de 2 palavras) ou longa (mais de 6), a capa usa as primeiras palavras do título.
   - **Destaque:** só vale se a palavra estiver no texto.
   - **Limite:** a capa nunca leva uma frase que a pessoa não disse; vale para a capa a mesma regra do título.
2. **Modelo único, com a identidade do perfil.** Formato 1280×720 em JPEG.
   - **Texto:** em caixa alta, à esquerda, em Montserrat ExtraBold. A palavra de destaque fica numa linha só dela, na cor de destaque da marca.
   - **Imagem:** com fonte de vídeo, um quadro do trecho (a um terço do corte) entra pela direita com degradê para a cor de fundo. Só com áudio, entra o símbolo da marca.
   - **Rodapé:** o nome do programa original, como crédito.
3. **Checagem antes de aceitar.** Dimensão de 1280×720 e no máximo 2 MB, o limite do YouTube para capa personalizada.
4. **A capa é um extra.** Se ela falhar, o corte segue sem capa e o motivo fica no log. O vídeo, que é o principal, não é perdido por causa dela.

**Fora do escopo:**

- Rosto recortado com contorno, que pede detecção de rosto e só serve para fonte de vídeo.
- Testes A/B de capa. O YouTube oferece o recurso "Testar e comparar", e as métricas entram na Fase 12.
- Os modelos B a E.

**Consequências.** Todo corte gerado já sai com vídeo, legenda e capa no painel, prontos para um upload manual enquanto a Fase 11 não chega. A qualidade do texto da capa depende da sugestão da IA, e a revisão humana continua antes de publicar.

## Referências

- Google. *Adicionar miniaturas de vídeo* (1280×720, até 2 MB, JPG, GIF ou PNG). <https://support.google.com/youtube/answer/72431>
- Google. *Testar e comparar miniaturas e títulos*. <https://support.google.com/youtube/answer/13861714>
- Google. *Políticas de miniaturas* (sem conteúdo enganoso). <https://support.google.com/youtube/answer/9229980>
