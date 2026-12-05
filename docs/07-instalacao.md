# 7. Instalação e operação

## Requisitos

Docker Desktop (ou Docker Engine) com Compose v2. Python e Node não são necessários na máquina: tudo roda em contêineres.

## Primeira execução

Na raiz do projeto:

```bash
cp .env.example .env
```

Substitua `POSTGRES_PASSWORD` e `REDIS_PASSWORD` no `.env` por valores gerados com `openssl rand -hex 32`, defina `ADMIN_EMAIL` e `ADMIN_INITIAL_PASSWORD` (mínimo de 12 caracteres) e suba a pilha:

```bash
docker compose up -d --build --wait
```

As migrações rodam sozinhas antes da API e do worker. Abra <http://127.0.0.1:8080> e entre com o administrador: todos os componentes devem aparecer como "Operacional". Em seguida, troque a senha em **Conta** e apague `ADMIN_INITIAL_PASSWORD` do `.env`.

| Endereço | Conteúdo |
|----------|----------|
| <http://127.0.0.1:8080> | Painel |
| <http://127.0.0.1:8080/api/docs> | Documentação da API (desligada com `APP_ENV=production`) |
| <http://127.0.0.1:8080/api/health/ready> | Prontidão: `200` ou `503` |
| <http://127.0.0.1:8080/api/v1/system/status> | Estado de cada componente (exige login) |

## Chave do YouTube

Para a descoberta de vídeos, crie um projeto no [Google Cloud](https://console.cloud.google.com/), ative a **YouTube Data API v3**, gere uma chave de API e restrinja-a a essa API. Coloque-a no `.env` como `YOUTUBE_API_KEY` e aplique com `docker compose up -d worker`. A chave só lê metadados públicos e nunca é usada para baixar vídeos.

Toda fonte precisa ser autorizada em **Fontes** antes de ser consultada. URLs aceitas: canal (`youtube.com/@nome`, `youtube.com/channel/UC...`, `youtube.com/user/nome`) e vídeo (`youtube.com/watch?v=...`, `youtu.be/...`).

## Enviar arquivos e transcrever

Em uma fonte do YouTube, os vídeos vêm da descoberta. Em um acervo, abra a fonte autorizada e use **Adicionar vídeo**. Na página do vídeo, envie o arquivo ou informe um link direto. O YouTube não permite baixar vídeos, nem com licença Creative Commons, então o arquivo precisa vir do titular ou de um acervo que permita o download.

A primeira transcrição baixa o modelo do Whisper (cerca de 1,5 GB no `medium`). Ela fica guardada no volume `models_data`. Na CPU, um job ocupa toda a máquina enquanto roda.

## Seleção de cortes com IA

Depois da transcrição, o worker pede à IA os melhores trechos e confere cada citação na transcrição ([ADR-0009](adr/0009-selecao-de-cortes-com-ia.md)). Para isso, crie uma chave em [console.anthropic.com](https://console.anthropic.com/), coloque-a no `.env` como `ANTHROPIC_API_KEY` e aplique com `docker compose up -d worker`. A chave fica só no worker. Os vídeos que esperavam são retomados em até uma hora, ou na hora pelo botão **Analisar agora**.

Cadastre antes um **perfil de canal** em **Perfis** e marque-o como padrão: ele diz à IA o nicho, o público e o tom do canal. O gasto aparece em **Status** e para sozinho em `COST_LIMIT_DAILY_USD` e `COST_LIMIT_MONTHLY_USD`.

## Antivírus ou proxy que inspeciona HTTPS

Se o build falhar com `invalid peer certificate: UnknownIssuer` ou erro parecido, algo na máquina está interceptando o HTTPS com uma CA que os contêineres não conhecem. É comum com o Avast. **Não desligue a verificação de TLS.** Exporte a CA pública em formato PEM, com extensão `.crt`, para `infrastructure/docker/extra-ca/`. Essa pasta fica fora do git e é opcional.

No PowerShell, para a CA do Avast:

```powershell
$c = Get-ChildItem Cert:\LocalMachine\Root | Where-Object Subject -Match 'Avast'
$pem = "-----BEGIN CERTIFICATE-----`n" + [Convert]::ToBase64String($c.RawData, 'InsertLineBreaks').Replace("`r`n", "`n") + "`n-----END CERTIFICATE-----`n"
[IO.File]::WriteAllText("$PWD\infrastructure\docker\extra-ca\avast-local.crt", $pem)
```

Depois reconstrua com `docker compose build`. As imagens passam a confiar nessa CA, então não as publique em um registro. Em servidores, deixe a pasta vazia.

## Testes

```bash
# Todos (a pilha precisa estar no ar)
docker compose --profile test run --rm --build --no-deps tests pytest

# Somente unidade (não precisa da pilha)
docker compose --profile test run --rm --build --no-deps tests pytest tests/unit

# Lint, formatação e tipos
docker compose --profile test run --rm --no-deps tests ruff check .
docker compose --profile test run --rm --no-deps tests ruff format --check .
docker compose --profile test run --rm --no-deps tests mypy
```

Os testes de integração usam a pilha real, mas não alteram seus dados: as migrações são testadas em um banco temporário, removido no final.

## Operação diária

| Tarefa | Comando |
|--------|---------|
| Ver o estado | `docker compose ps` |
| Acompanhar os logs | `docker compose logs -f api worker` |
| Aplicar uma mudança de código | `docker compose up -d --build --wait` |
| Aplicar uma mudança no Nginx | `docker compose up -d --force-recreate --wait nginx` |
| Parar, mantendo os dados | `docker compose down` |
| Criar uma migração | ver abaixo |

**Atenção:** `docker compose down -v` apaga banco, fila e mídia.

Para criar uma migração, com a pilha no ar (o arquivo aparece em `versions/`; revise-o antes de usar):

```bash
docker compose run --rm --no-deps --user root -v "$(pwd)/packages/core/src/clipforge_core/db/migrations/versions:/app/packages/core/src/clipforge_core/db/migrations/versions" migrate alembic -c packages/core/alembic.ini revision --autogenerate -m "descricao"
```

## Problemas comuns

| Sintoma | Causa provável | O que fazer |
|---------|----------------|-------------|
| `defina POSTGRES_PASSWORD no .env` | `.env` ausente ou incompleto | Criar conforme a seção "Primeira execução". |
| `port is already allocated` | Porta 8080 em uso | Trocar `HTTP_PORT` no `.env`. |
| `password authentication failed` após trocar a senha | O volume mantém a senha original | Voltar a senha anterior, ou apagar o volume se não houver dados a preservar. |
| Administrador não foi criado | Já existia usuário no banco, ou a senha tem menos de 12 caracteres | `docker compose logs api` e procure `initial_admin`. |
| "Muitas tentativas" no login | Limite por IP ou por conta | Aguarde até 15 minutos. |
| "Worker: Fora do ar" no painel | Worker parado ou reiniciando | `docker compose logs worker`. |
| Vídeo parado em "Na fila" | `worker-media` parado, ou outro job em andamento | `docker compose logs worker-media`; a fila atende um job por vez. |
| Transcrição falhou com "Interrompido" | O processo morreu, geralmente por falta de memória | Aumentar a memória do Docker ou usar um `WHISPER_MODEL` menor, e usar **Tentar de novo**. |
| "Agendador: Fora do ar" no painel | Beat ou worker parado; o ciclo roda a cada minuto | `docker compose logs beat worker`. |
| "Sem chave da API" em Vídeos | `YOUTUBE_API_KEY` vazia | Preencher no `.env` e rodar `docker compose up -d worker`. |
| "O YouTube recusou a chave" em Jobs | Chave errada, ou API não ativada no projeto | Revisar a chave no Google Cloud. |
| Vídeo parado em "Transcrito", análise "Ignorado" | `ANTHROPIC_API_KEY` vazia, ou limite de gasto atingido | Preencher a chave e rodar `docker compose up -d worker`; ou aguardar o limite renovar (UTC). |
| "A Anthropic recusou a chave da API" | Chave errada ou revogada | Gerar outra chave no console da Anthropic. |
| Todos os vídeos de uma fonte CC rejeitados | Os vídeos não têm o selo Creative Commons no YouTube | É o comportamento esperado. Ver [ADR-0007](adr/0007-regras-da-descoberta.md). |
| "Migrações: Fora do ar" no painel | Banco desatualizado em relação ao código | `docker compose up -d --build --wait`. |
