# 5. Variáveis de ambiente

Segredos ficam apenas no `.env` (fora do git). O [.env.example](../.env.example) contém somente as variáveis já em uso; as demais entram nele na fase indicada.

## Em uso

| Variável | Padrão | Descrição |
|----------|--------|-----------|
| `COMPOSE_FILE` | `infrastructure/docker-compose.yml` | Permite rodar `docker compose` da raiz do projeto. |
| `APP_ENV` | `development` | `development`, `test` ou `production`. Em `production` a documentação da API fica desligada. |
| `LOG_LEVEL` | `INFO` | Nível dos logs. |
| `LOG_FORMAT` | `json` | `json` ou `console`. |
| `HTTP_BIND` | `127.0.0.1` | Interface onde o Nginx escuta. |
| `HTTP_PORT` | `8080` | Porta pública. A 80/443 está ocupada pelo Apache do XAMPP nesta máquina. |
| `POSTGRES_DB` | `clipforge` | Nome do banco. |
| `POSTGRES_USER` | `clipforge` | Usuário do banco. |
| `POSTGRES_PASSWORD` | **obrigatória** | Senha do banco; use caracteres seguros para URL (hex). |
| `REDIS_PASSWORD` | **obrigatória** | Senha do Redis; use caracteres seguros para URL (hex). |
| `WORKER_CONCURRENCY` | `2` | Processos do worker. |
| `SESSION_TTL_HOURS` | `12` | Duração da sessão. |
| `ADMIN_EMAIL`, `ADMIN_INITIAL_PASSWORD` | vazias | Criam o primeiro administrador, se o banco não tiver usuários. Troque a senha ao entrar e remova-a do `.env`. Só a API recebe estas variáveis. |
| `YOUTUBE_API_KEY` | vazia | Só metadados. Só o worker recebe. Vazia, a descoberta fica parada e o painel avisa. |
| `YOUTUBE_METADATA_MAX_AGE_DAYS` | `30` | Idade máxima dos dados da API (restrição E2), de 6 a 30. A atualização começa 5 dias antes. |
| `YOUTUBE_QUOTA_DISCOVERY_BUDGET` | `8000` | Unidades por dia para a descoberta. O resto da cota de 10.000 fica para a publicação. |
| `DISCOVERY_MAX_VIDEOS_PER_POLL` | `200` | Máximo de vídeos lidos por consulta. Em um canal grande, a primeira busca só alcança os mais recentes. |
| `STORAGE_MIN_FREE_GB` | `20` | Abaixo deste espaço livre, novos arquivos são recusados. |
| `UPLOAD_MAX_GB` | `20` | Tamanho máximo de cada arquivo, por envio ou link. O Nginx aceita até 50. |
| `WHISPER_MODEL` | `medium` | Modelo da transcrição: `tiny`, `base`, `small`, `medium`, `large-v3`. Baixado na primeira transcrição. |
| `WHISPER_DEVICE`, `WHISPER_COMPUTE_TYPE` | `cpu`, `int8` | Onde e com que precisão rodar. |
| `ANTHROPIC_API_KEY` | vazia | Chave da API da Anthropic para a seleção de cortes. Só o worker recebe. Vazia, os vídeos transcritos esperam a análise. |
| `LLM_MODEL` | `claude-opus-5-5` | Modelo que escolhe os cortes. |
| `LLM_MODEL_CHEAP` | `claude-haiku-5-5` | Modelo da triagem das janelas em vídeos muito longos. |
| `LLM_EFFORT` | `medium` | Profundidade do raciocínio do modelo principal: `low`, `medium`, `high`, `xhigh` ou `max`. Mais esforço, mais custo. |
| `CLIP_MIN_SECONDS`, `CLIP_MAX_SECONDS` | `720`, `2100` | Duração dos cortes longos (12 a 35 minutos). O mínimo precisa ser menor que o máximo. |
| `SOURCE_MIN_DURATION_MINUTES` | `30` | Só episódios completos: vídeos de origem mais curtos são recusados na descoberta e na extração do áudio. |
| `CLIP_MIN_SCORE` | `60` | Abaixo deste score, o candidato é descartado. |
| `ANALYSIS_MAX_BLOCKS` | `4` | Janelas de 2 horas analisadas por vídeo (cerca de 5,5 h). Acima disso, o modelo barato escolhe as melhores. |
| `COST_LIMIT_DAILY_USD`, `COST_LIMIT_MONTHLY_USD` | `5`, `50` | Gasto máximo com IA, contado em UTC. Ao atingir, a análise pausa e volta sozinha quando o limite renovar. |
| `GOOGLE_OAUTH_CLIENT_ID`, `GOOGLE_OAUTH_CLIENT_SECRET` | vazias | Cliente OAuth "Aplicativo da Web" do Google Cloud. API e worker recebem. Vazias, a publicação fica desligada e o painel avisa. |
| `GOOGLE_OAUTH_REDIRECT_URI` | vazia | `https://<domínio>/api/v1/youtube/callback`, igual ao cadastrado no Google. |
| `TOKEN_ENCRYPTION_KEY` | vazia | Chave Fernet que cifra os tokens dos canais. Gere com `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`. Trocar a chave exige reconectar os canais. |
| `YOUTUBE_QUOTA_DAILY_LIMIT` | `10000` | Cota diária comum do projeto; capa e legenda saem dela. O envio de vídeo tem balde próprio de 100 por dia. |
| `YOUTUBE_CATEGORY_ID` | `22` | Categoria dos vídeos publicados (22 é "Pessoas e blogs"). |
| `BRAND_ASSETS_ROOT` | `/app/assets/brand` | Pasta das identidades visuais dentro da imagem do worker; o ícone do perfil precisa estar nela. |
| `DATABASE_URL`, `REDIS_URL`, `MEDIA_ROOT` | montadas no Compose | Lidas pelo código; só defina manualmente fora do Compose. |

## Planejadas

| Fase | Variável | Padrão | Descrição |
|------|----------|--------|-----------|
| — | `OPENAI_API_KEY`, `LOCAL_LLM_BASE_URL` | — | Só se outro fornecedor de LLM for adotado; hoje `LLM_PROVIDER` aceita apenas `anthropic`. |
| 10 | `MEDIA_RETENTION_DAYS` | `30` | Tempo de retenção dos originais após o uso. |
| 11 | `AUTO_MODE` | `false` | Produção automática até a revisão. |
| 11 | `AUTO_PUBLISH` | `false` | Teto da publicação automática. |
| 13 | `STORAGE_BACKEND` | `local` | `local` ou `s3`. |
| 13 | `S3_BUCKET`, `S3_ENDPOINT_URL`, `S3_ACCESS_KEY_ID`, `S3_SECRET_ACCESS_KEY` | — | Para o backend S3. |
