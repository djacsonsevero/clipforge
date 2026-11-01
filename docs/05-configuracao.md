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
| `DATABASE_URL`, `REDIS_URL`, `MEDIA_ROOT` | montadas no Compose | Lidas pelo código; só defina manualmente fora do Compose. |

## Planejadas

| Fase | Variável | Padrão | Descrição |
|------|----------|--------|-----------|
| 5 | `LLM_PROVIDER` | `anthropic` | `anthropic`, `openai` ou `local`. |
| 5 | `LLM_MODEL`, `LLM_MODEL_CHEAP` | — | Modelo principal e modelo para triagem. |
| 5 | `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `LOCAL_LLM_BASE_URL` | — | Credenciais do fornecedor. |
| 5 | `CLIP_MIN_SECONDS`, `CLIP_MAX_SECONDS` | `30`, `90` | Duração dos cortes. |
| 5 | `CLIP_MIN_SCORE` | `60` | Score mínimo. |
| 5 | `COST_LIMIT_DAILY_USD`, `COST_LIMIT_MONTHLY_USD` | `5`, `50` | Pausa o processamento pago ao atingir. |
| 10 | `MEDIA_RETENTION_DAYS` | `30` | Tempo de retenção dos originais após o uso. |
| 11 | `AUTO_MODE` | `false` | Produção automática até a revisão. |
| 11 | `AUTO_PUBLISH` | `false` | Teto da publicação automática. |
| 11 | `GOOGLE_OAUTH_CLIENT_ID`, `GOOGLE_OAUTH_CLIENT_SECRET`, `GOOGLE_OAUTH_REDIRECT_URI` | — | OAuth do YouTube. |
| 11 | `TOKEN_ENCRYPTION_KEY` | obrigatória | Chave Fernet dos tokens OAuth. |
| 11 | `PUBLISH_TIMEZONE` | `America/Sao_Paulo` | Fuso do calendário. |
| 13 | `STORAGE_BACKEND` | `local` | `local` ou `s3`. |
| 13 | `S3_BUCKET`, `S3_ENDPOINT_URL`, `S3_ACCESS_KEY_ID`, `S3_SECRET_ACCESS_KEY` | — | Para o backend S3. |
