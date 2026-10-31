# ADR-0001: Monorepo uv com pacote `core`

**Status:** aceita (31/10/2026)

**Contexto.** API e worker compartilham configuração, modelos e definição da fila, mas instalam dependências diferentes: o worker terá FFmpeg, Whisper e OpenCV, e a API não deve carregar nada disso. A estrutura pedida não previa um lugar para o código comum.

**Decisão.** Workspace do uv com um único `uv.lock`, um `pyproject.toml` por aplicação ou pacote, e um novo pacote `packages/core`. Os demais pacotes são criados na fase em que recebem código.

**Consequências.** Versões consistentes em toda a base, e imagens menores porque cada uma instala só o seu pacote. O `core` pode virar depósito de tudo; para evitar, ele só recebe o que API e worker usam em comum, além das regras de domínio. O restante fica no pacote especializado.
