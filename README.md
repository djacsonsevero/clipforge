# ClipForge

Plataforma que automatiza a produção de vídeos curtos para o YouTube a partir de conteúdo **cuja utilização está autorizada**, com origem rastreada, controle de qualidade e revisão humana por padrão. Meta operacional: cerca de 10 vídeos por semana.

**Estado atual:** Fases 1 a 11 de 13 concluídas no código (avisos pelo Telegram, playlist e calendário automático pendentes). Já há login, papéis, auditoria, cadastro de fontes, portão de permissão, descoberta automática de vídeos do YouTube (só metadados), radar de audiência (quanto cada vídeo rendeu em relação ao próprio canal), recebimento de arquivos, transcrição com tempo por palavra e **seleção de cortes longos por IA** (12 a 35 minutos, só de episódios completos dos canais originais, nunca de canais de cortes), guiada por perfil de canal, com início, fim e capítulos conferidos na transcrição e limite de gasto. Para a seleção funcionar, defina `ANTHROPIC_API_KEY` no `.env`. O editor já gera o vídeo final em 1920×1080, com abertura, crédito ao programa original, encerramento, capítulos e áudio em -14 LUFS. Cada corte sai também com legendas SRT e VTT sincronizadas com a capa 1280×720 na identidade do canal e com títulos, descrição com crédito e o medidor de autenticidade. A revisão humana aprova ou rejeita cada corte no painel. O corte aprovado é publicado ou agendado no canal do YouTube conectado ao perfil, com capa e legenda; falta só validar com o seu cliente OAuth do Google. Veja o [roadmap](docs/06-roadmap.md).

## Início rápido

```bash
cp .env.example .env   # depois preencha as senhas e o administrador inicial
docker compose up -d --build --wait
```

Abra <http://127.0.0.1:8080>. Detalhes e soluções para problemas comuns estão no [guia de instalação](docs/07-instalacao.md).

## Documentação

1. [Análise de requisitos](docs/01-analise-de-requisitos.md): restrições externas, ambiguidades e riscos. **Comece por aqui.**
2. [Arquitetura](docs/02-arquitetura.md)
3. [Modelo de dados](docs/03-modelo-de-dados.md)
4. [Fluxo de processamento](docs/04-fluxo-de-processamento.md)
5. [Variáveis de ambiente](docs/05-configuracao.md)
6. [Roadmap](docs/06-roadmap.md)
7. [Instalação e operação](docs/07-instalacao.md)

As decisões de arquitetura estão registradas em [docs/adr/](docs/adr/).

## Estrutura

```text
apps/api             API FastAPI
apps/worker          Workers Celery
apps/web             Painel Next.js
packages/core        Configuração, logs, banco, modelos e fila
packages/ai          Adaptador do modelo de linguagem (Anthropic)
packages/storage     Armazenamento de arquivos
packages/transcription  Transcrição (faster-whisper)
packages/video       Editor: execução do plano de corte com FFmpeg
packages/youtube     Metadados da YouTube Data API
infrastructure       Docker Compose, Dockerfile Python, Nginx
tests                Testes de unidade e integração
docs                 Documentação e ADRs
```

## Princípios inegociáveis

- Nada é baixado ou processado sem autorização válida registrada; na dúvida, o sistema nega.
- A origem do material nunca é escondida.
- Falas não são alteradas nem inventadas; especulação nunca vira fato em título ou descrição.
- A publicação exige aprovação humana, a menos que o administrador decida o contrário.
- Sem evasão de DRM, paywalls, Content ID ou mecanismos de proteção.
