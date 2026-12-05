export const STATUS_LABELS: Record<string, string> = {
  PENDING: "Pendente",
  AUTHORIZED: "Autorizada",
  REJECTED: "Rejeitada",
  EXPIRED: "Expirada",
  UNKNOWN: "Desconhecida",
};

export const LICENSE_LABELS: Record<string, string> = {
  OWN_CONTENT: "Conteúdo próprio",
  EXPLICIT_PERMISSION: "Permissão explícita do titular",
  PUBLIC_DOMAIN: "Domínio público",
  CC0: "CC0",
  CC_BY: "CC BY",
  CC_BY_SA: "CC BY-SA",
  CC_BY_NC: "CC BY-NC",
  CC_BY_NC_SA: "CC BY-NC-SA",
  CC_BY_ND: "CC BY-ND",
  CC_BY_NC_ND: "CC BY-NC-ND",
  STANDARD_COPYRIGHT: "Direitos reservados (padrão)",
  UNKNOWN: "Desconhecida",
};

export const CATEGORY_LABELS: Record<string, string> = {
  RELIGION: "Religião",
  SPIRITUALITY: "Espiritualidade",
  HISTORY_OF_RELIGIONS: "História das religiões",
  RELIGIOUS_PHILOSOPHY: "Filosofia religiosa",
  RELIGIOUS_DEBATES: "Debates religiosos",
  MYSTERIES: "Mistérios",
  CONSPIRACY_THEORIES: "Teorias da conspiração",
  HISTORICAL_EVENTS: "Acontecimentos históricos",
  INTERVIEWS_PODCASTS: "Entrevistas e podcasts",
  OTHER: "Outros",
};

export const PLATFORM_LABELS: Record<string, string> = {
  YOUTUBE: "YouTube",
  INTERNET_ARCHIVE: "Internet Archive",
  WIKIMEDIA_COMMONS: "Wikimedia Commons",
  OTHER: "Outra",
};

export const DENIAL_LABELS: Record<string, string> = {
  SOURCE_ARCHIVED: "A fonte está arquivada.",
  NO_PERMISSION_RECORD: "Não há permissão registrada.",
  STATUS_NOT_AUTHORIZED: "A fonte não está autorizada.",
  NOT_YET_VALID: "A autorização ainda não começou a valer.",
  EXPIRED: "A autorização expirou.",
  LICENSE_NOT_USABLE: "Esta licença não permite reutilização.",
  DERIVATIVES_NOT_ALLOWED: "A licença não permite criar obras derivadas, como cortes.",
  COMMERCIAL_USE_NOT_ALLOWED: "A licença não permite uso em canal monetizado.",
  SHARE_ALIKE_NOT_ACCEPTED: "É preciso aceitar a obrigação de compartilhar pela mesma licença.",
  VIDEO_LICENSE_MISMATCH: "O vídeo não declara na plataforma a licença registrada para a fonte.",
  VIDEO_CLAIMED_BY_PARTNER: "O vídeo foi reivindicado por um parceiro de conteúdo do YouTube.",
  CUT_CHANNEL: "O canal é de cortes: só episódios completos dos canais originais são usados.",
  CUT_VIDEO: "O vídeo já é um corte: só episódios completos são usados.",
  NOT_FULL_EPISODE: "O vídeo é curto demais para ser um episódio completo.",
};

export const ACTION_LABELS: Record<string, string> = {
  "auth.login": "Entrou no sistema",
  "auth.login_failed": "Tentativa de login falhou",
  "auth.logout": "Saiu do sistema",
  "user.created": "Criou usuário",
  "user.updated": "Alterou usuário",
  "user.password_changed": "Trocou a senha",
  "source.created": "Criou fonte",
  "source.updated": "Alterou fonte",
  "source.archived": "Arquivou fonte",
  "source.permission_recorded": "Registrou permissão",
  "source.discovery_requested": "Pediu busca de vídeos",
  "video.created": "Criou vídeo de acervo",
  "video.asset_uploaded": "Enviou arquivo",
  "video.asset_url_requested": "Pediu download por link",
  "video.retry_requested": "Pediu nova tentativa",
  "video.analysis_requested": "Pediu análise de cortes",
  "channel_profile.created": "Criou perfil de canal",
  "channel_profile.updated": "Alterou perfil de canal",
  "clip.render_requested": "Pediu o vídeo de um corte",
  "clip.approved": "Aprovou um corte",
  "clip.rejected": "Rejeitou um corte",
  "clip.publication_requested": "Pediu a publicação de um corte",
  "youtube.channel_connected": "Conectou um canal do YouTube",
};

export const VIDEO_STATUS_LABELS: Record<string, string> = {
  DISCOVERED: "Descoberto",
  AUTHORIZED: "Autorizado",
  AWAITING_ASSET: "Aguardando arquivo",
  DOWNLOADING: "Obtendo arquivo",
  DOWNLOADED: "Arquivo recebido",
  TRANSCRIBING: "Transcrevendo",
  TRANSCRIBED: "Transcrito",
  ANALYZING: "Analisando",
  CANDIDATES_FOUND: "Candidatos prontos",
  REJECTED: "Rejeitado",
  FAILED: "Falhou",
};

export const JOB_STATUS_LABELS: Record<string, string> = {
  QUEUED: "Na fila",
  RUNNING: "Executando",
  RETRYING: "Vai repetir",
  SUCCEEDED: "Concluído",
  FAILED: "Falhou",
  SKIPPED: "Ignorado",
};

export const JOB_TYPE_LABELS: Record<string, string> = {
  "discovery.discover_source": "Buscar vídeos da fonte",
  "discovery.refresh_metadata": "Atualizar metadados",
  "media.download_asset": "Baixar arquivo do link",
  "media.extract_audio": "Extrair áudio",
  "media.transcribe": "Transcrever",
  "ai.select_clips": "Selecionar cortes com IA",
  "media.render_clip": "Gerar vídeo do corte",
  "youtube.publish": "Publicar no YouTube",
};

export const JOB_SKIP_LABELS: Record<string, string> = {
  ...DENIAL_LABELS,
  PLATFORM_NOT_SUPPORTED: "A descoberta automática ainda só atende fontes do YouTube.",
  LLM_NOT_CONFIGURED: "A chave da IA não está configurada no worker; o vídeo espera transcrito.",
  BUDGET_EXCEEDED: "O limite de gasto com IA foi atingido; a análise volta quando ele renovar.",
  QUOTA_EXHAUSTED: "A cota do YouTube acabou; a publicação volta depois da meia-noite do Pacífico.",
  OAUTH_NOT_CONFIGURED: "A publicação no YouTube não está configurada (OAuth do Google).",
  QC_FAILED: "O corte não passou na checagem técnica.",
};

export function jobSummary(result: Record<string, unknown> | null): string {
  if (!result) return "—";
  if ("inserted" in result) {
    return `${result.inserted} novos, ${result.already_known} já conhecidos, ${result.rejected} rejeitados`;
  }
  if ("refreshed" in result) {
    return `${result.refreshed} atualizados, ${result.unavailable} indisponíveis, ${result.purged} expurgados`;
  }
  if ("segments" in result) {
    return `${result.segments} trechos em ${formatDuration(Number(result.processing_seconds))}`;
  }
  if ("blocked_by_gate" in result) return "Bloqueado pelo portão de permissão";
  if ("qc_passed" in result) {
    const lufs = result.integrated_lufs === null ? "—" : Number(result.integrated_lufs).toFixed(1);
    const check = result.qc_passed ? "checagem aprovada" : "checagem reprovada";
    return `Vídeo de ${formatClock(Number(result.duration_seconds))} · ${lufs} LUFS · ${check}`;
  }
  if ("proposed" in result) {
    const cost = Number(result.cost_usd ?? 0);
    return `${result.proposed} propostos de ${result.suggested} sugeridos · US$ ${cost.toFixed(4)}`;
  }
  if ("duration_seconds" in result) return `Áudio de ${formatDuration(Number(result.duration_seconds))}`;
  if ("size_bytes" in result) return formatBytes(Number(result.size_bytes));
  return "—";
}

export function formatBytes(bytes: number): string {
  const units = ["B", "KB", "MB", "GB", "TB"];
  let value = bytes;
  let unit = 0;
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024;
    unit += 1;
  }
  return `${unit === 0 ? value : value.toFixed(1)} ${units[unit]}`;
}

export function formatTimestamp(ms: number): string {
  const total = Math.floor(ms / 1000);
  return `${formatDuration(total)}.${String(ms % 1000).padStart(3, "0")}`;
}

export function formatDuration(seconds: number | null): string {
  if (seconds === null) return "—";
  const hours = Math.floor(seconds / 3600);
  const minutes = Math.floor((seconds % 3600) / 60);
  const rest = seconds % 60;
  const pad = (value: number) => String(value).padStart(2, "0");
  return hours > 0 ? `${hours}:${pad(minutes)}:${pad(rest)}` : `${minutes}:${pad(rest)}`;
}

/** Sempre h:mm:ss, para tempos de job lidos de relance e comparáveis entre si. */
export function formatClock(seconds: number | null): string {
  if (seconds === null || !Number.isFinite(seconds)) return "—";
  const total = Math.max(0, Math.round(seconds));
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  const rest = total % 60;
  const pad = (value: number) => String(value).padStart(2, "0");
  return `${hours}:${pad(minutes)}:${pad(rest)}`;
}

export function formatDateTime(value: string | null): string {
  if (!value) return "—";
  return new Date(value).toLocaleString("pt-BR", { dateStyle: "short", timeStyle: "short" });
}

export const MOMENT_LABELS: Record<string, string> = {
  REVELATION: "Revelação",
  CONFLICT: "Conflito",
  QUESTION: "Pergunta",
  STORY: "História",
  INSIGHT: "Ideia",
  EXPLANATION: "Explicação",
  EMOTION: "Emoção",
  HUMOR: "Humor",
  OTHER: "Outro",
};

export const TIER_LABELS: Record<string, string> = {
  EXCELLENT: "Excelente",
  VERY_GOOD: "Muito bom",
  GOOD: "Bom",
  ACCEPTABLE: "Aceitável",
  BELOW_MINIMUM: "Abaixo do mínimo",
};

export const CANDIDATE_STATUS_LABELS: Record<string, string> = {
  PROPOSED: "Proposto",
  DISCARDED: "Descartado",
  BLOCKED: "Bloqueado",
};

export const DISCARD_LABELS: Record<string, string> = {
  INCOMPLETE: "Ideia incompleta",
  LOW_SCORE: "Score abaixo do mínimo",
  QUOTE_NOT_FOUND: "Citação não encontrada na transcrição",
  QUOTE_TOO_SHORT: "Citação curta demais",
  TOO_SHORT: "Curto demais",
  TOO_LONG: "Longo demais",
  DUPLICATE: "Repetido",
};

export const SENSITIVITY_LABELS: Record<string, string> = {
  SEXUAL_CONTENT_MINORS: "Conteúdo sexual envolvendo menores",
  SEXUAL_CONTENT: "Conteúdo sexual",
  GRAPHIC_VIOLENCE: "Violência explícita",
  HATE_SPEECH: "Discurso de ódio",
  HARASSMENT: "Assédio",
  SELF_HARM: "Automutilação",
  DANGEROUS_ACTS: "Atos perigosos",
  HEALTH_MISINFORMATION: "Desinformação de saúde",
  PERSONAL_DATA: "Dados pessoais",
};

export const CLAIM_LABELS: Record<string, string> = {
  CLAIM: "Alegação",
  OPINION: "Opinião",
  FACT: "Fato",
  SPECULATION: "Especulação",
  UNVERIFIED: "Não verificado",
};

export const EDITING_PRESET_LABELS: Record<string, string> = {
  CLEAN: "Limpo",
  DYNAMIC: "Dinâmico",
  DOCUMENTARY: "Documental",
  DEBATE: "Debate",
  CONSPIRACY: "Mistério",
};

export function formatUsd(value: string | number): string {
  return `US$ ${Number(value).toLocaleString("pt-BR", { minimumFractionDigits: 2, maximumFractionDigits: 4 })}`;
}

export const CLIP_STATUS_LABELS: Record<string, string> = {
  EDITING: "Gerando vídeo",
  RENDERED: "Vídeo gerado",
  READY_FOR_REVIEW: "Pronto para revisão",
  APPROVED: "Aprovado",
  SCHEDULED: "Agendado",
  PUBLISHED: "Publicado",
  REJECTED: "Rejeitado",
  FAILED: "Falhou",
};

export const PUBLICATION_STATUS_LABELS: Record<string, string> = {
  QUEUED: "Na fila de publicação",
  UPLOADING: "Enviando ao YouTube",
  WAITING_QUOTA: "Aguardando a cota do YouTube",
  PUBLISHED: "Enviado ao YouTube",
  FAILED: "Falhou",
};

export const PRIVACY_LABELS: Record<string, string> = {
  public: "Público",
  unlisted: "Não listado",
  private: "Privado",
};
