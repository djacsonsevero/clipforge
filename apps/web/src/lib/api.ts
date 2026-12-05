export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
  }
}

let csrfToken: string | null = null;

export function setCsrfToken(token: string | null) {
  csrfToken = token;
}

type RequestOptions = {
  method?: "GET" | "POST" | "PUT" | "PATCH" | "DELETE";
  body?: unknown;
  // A tela de login trata o 401 como senha errada, sem redirecionar.
  redirectOnUnauthorized?: boolean;
};

function errorMessage(payload: unknown, status: number): string {
  const detail = (payload as { detail?: unknown } | null)?.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail) && typeof detail[0]?.msg === "string") {
    const field = detail[0].loc?.at(-1);
    return field ? `${field}: ${detail[0].msg}` : detail[0].msg;
  }
  if (status === 429) return "Muitas tentativas. Aguarde um pouco e tente de novo.";
  return "Não foi possível concluir a operação.";
}

export async function api<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const { method = "GET", body, redirectOnUnauthorized = true } = options;
  const headers: Record<string, string> = {};
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (method !== "GET" && csrfToken) headers["X-CSRF-Token"] = csrfToken;

  const response = await fetch(`/api/v1${path}`, {
    method,
    headers,
    body: body === undefined ? undefined : JSON.stringify(body),
    cache: "no-store",
  });

  if (response.status === 401 && redirectOnUnauthorized) {
    window.location.assign("/login");
  }
  if (!response.ok) {
    const payload = await response.json().catch(() => null);
    throw new ApiError(response.status, errorMessage(payload, response.status));
  }
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

export type User = {
  id: string;
  email: string;
  role: "admin" | "reviewer";
  is_active: boolean;
  last_login_at: string | null;
};

export type SessionInfo = { user: User; csrf_token: string };

export type Permission = {
  id: number;
  status: string;
  license_type: string;
  permission_reference: string | null;
  granted_by: string | null;
  valid_from: string | null;
  valid_until: string | null;
  allows_commercial_use: boolean;
  allows_derivatives: boolean;
  requires_attribution: boolean;
  share_alike_accepted: boolean;
  notes: string | null;
  created_at: string;
};

export type Decision = {
  allowed: boolean;
  effective_status: string;
  reason: string | null;
  requires_attribution: boolean;
  requires_share_alike: boolean;
};

export type Source = {
  id: string;
  name: string;
  url: string;
  platform: string;
  channel_name: string | null;
  category: string;
  language: string;
  poll_interval_minutes: number;
  notes: string | null;
  channel_profile_id: string | null;
  last_polled_at: string | null;
  archived_at: string | null;
  created_at: string;
  permission: Permission | null;
  decision: Decision;
};

export type AuditEvent = {
  id: number;
  action: string;
  actor_email: string | null;
  entity_type: string | null;
  entity_id: string | null;
  before: Record<string, unknown> | null;
  after: Record<string, unknown> | null;
  ip: string | null;
  created_at: string;
};

export type Video = {
  id: string;
  source_id: string;
  source_video_id: string;
  source_url: string;
  source_channel: string | null;
  title: string | null;
  published_at: string | null;
  duration_seconds: number | null;
  platform_license: string | null;
  licensed_content: boolean;
  license_type: string;
  processing_status: string;
  rejection_reason: string | null;
  relevance_score: number | null;
  relevance_breakdown: Record<string, unknown> | null;
  view_count: number | null;
  outlier_ratio: number | null;
  metadata_refreshed_at: string;
  metadata_purged_at: string | null;
  unavailable_at: string | null;
  created_at: string;
  decision: Decision;
};

export type DiscoveryStatus = {
  scheduler_up: boolean;
  youtube_key_configured: boolean | null;
  quota: { day: string; units: number; calls: number; budget: number; exhausted: boolean };
  videos_by_status: Record<string, number>;
};

export type Job = {
  id: string;
  job_type: string;
  entity_type: string | null;
  entity_id: string | null;
  entity_label: string | null;
  queue: string;
  status: string;
  attempt: number;
  max_attempts: number;
  error_type: string | null;
  error_message: string | null;
  result: Record<string, unknown> | null;
  started_at: string | null;
  finished_at: string | null;
  duration_ms: number | null;
  progress: number | null;
  created_at: string;
};

export type Asset = {
  id: string;
  kind: "original" | "audio";
  acquisition_method: string;
  acquired_from: string | null;
  sha256: string;
  size_bytes: number;
  codec: string | null;
  width: number | null;
  height: number | null;
  duration_seconds: number | null;
  created_at: string;
};

export type TranscriptSegment = {
  seq: number;
  start_ms: number;
  end_ms: number;
  text: string;
  confidence: number | null;
};

export type Transcript = {
  id: string;
  engine: string;
  model: string;
  language: string;
  avg_confidence: number | null;
  processing_seconds: number | null;
  created_at: string;
  segments: TranscriptSegment[];
  total_segments: number;
};

export type StorageStatus = {
  total_bytes: number;
  free_bytes: number;
  min_free_bytes: number;
  original_bytes: number;
  audio_bytes: number;
  original_count: number;
};

export type ChannelProfile = {
  id: string;
  name: string;
  niche: string;
  audience: string | null;
  tone: string | null;
  language: string;
  editing_preset: string;
  thumbnail_template: string;
  glossary: string[];
  avoid_topics: string[];
  call_to_action: string | null;
  posting_times: string[];
  is_default: boolean;
  created_at: string;
  updated_at: string;
};

export type Chapter = { title: string; start_ms: number; quote: string };

export type Claim = { text: string; kind: string; declared_as?: string };

export type Candidate = {
  id: string;
  start_ms: number;
  end_ms: number;
  moment_type: string;
  hook: string;
  setup: string | null;
  development: string | null;
  payoff: string;
  summary: string | null;
  chapters: Chapter[];
  transcript_text: string;
  score: number;
  score_breakdown: Record<string, unknown>;
  tier: string;
  status: "PROPOSED" | "DISCARDED" | "BLOCKED";
  discard_reason: string | null;
  reason: string;
  suggested_title: string | null;
  claims: Claim[];
  sensitivity_flags: string[];
  requires_review: boolean;
  channel_profile_id: string | null;
  created_at: string;
};

export type SelectionJob = {
  id: string;
  status: string;
  result: Record<string, unknown> | null;
  error_type: string | null;
  error_message: string | null;
  finished_at: string | null;
};

export type Candidates = { items: Candidate[]; last_job: SelectionJob | null };

export type ClipJob = {
  id: string;
  status: string;
  progress: number | null;
  started_at: string | null;
  created_at: string;
  error_message: string | null;
};

export type QcReport = {
  passed: boolean;
  width: number | null;
  height: number | null;
  video_codec: string | null;
  audio_codec: string | null;
  duration_seconds: number | null;
  integrated_lufs: number | null;
  true_peak_db: number | null;
  problems: string[];
};

export type Publication = {
  status: string;
  youtube_video_id: string | null;
  url: string | null;
  privacy_status: string | null;
  publish_at: string | null;
  uploaded_at: string | null;
  error_message: string | null;
};

export type YouTubeChannel = {
  id: string;
  channel_external_id: string;
  title: string;
  channel_profile_id: string | null;
  is_active: boolean;
  authorized_at: string;
};

export type YouTubeStatus = { configured: boolean; channels: YouTubeChannel[] };

export type Clip = {
  id: string;
  candidate_id: string;
  source_video_id: string;
  video_title: string | null;
  status: string;
  title: string;
  start_ms: number;
  end_ms: number;
  version: number;
  duration_ms: number | null;
  size_bytes: number | null;
  width: number | null;
  height: number | null;
  chapters: Chapter[];
  chapters_text: string;
  qc_report: QcReport | null;
  render_settings: Record<string, unknown> | null;
  rejection_reason: string | null;
  has_file: boolean;
  has_captions: boolean;
  has_thumbnail: boolean;
  thumbnail_text: string | null;
  title_options: string[];
  description: string | null;
  authenticity: { score: number; warnings: string[]; compared: number } | null;
  contains_synthetic_media: boolean;
  reviewed_at: string | null;
  publication: Publication | null;
  last_job: ClipJob | null;
  created_at: string;
  updated_at: string;
};

export type AiSpend = {
  model: string;
  model_cheap: string;
  today_usd: string;
  month_usd: string;
  daily_limit_usd: string;
  monthly_limit_usd: string;
  calls_today: number;
  exhausted_reason: string | null;
};

/** O fetch não informa o progresso de um envio; em arquivos de horas, isso faz falta. */
export function uploadFile(path: string, file: File, onProgress: (percent: number) => void) {
  return new Promise<void>((resolve, reject) => {
    const request = new XMLHttpRequest();
    request.open("PUT", `/api/v1${path}?filename=${encodeURIComponent(file.name)}`);
    if (csrfToken) request.setRequestHeader("X-CSRF-Token", csrfToken);
    request.upload.onprogress = (event) => {
      if (event.lengthComputable) onProgress(Math.floor((event.loaded / event.total) * 100));
    };
    request.onload = () => {
      if (request.status >= 200 && request.status < 300) {
        resolve();
        return;
      }
      if (request.status === 502) {
        reject(new ApiError(502, "O envio foi recusado. Recarregue a página e confira o vídeo."));
        return;
      }
      let payload: unknown = null;
      try {
        payload = JSON.parse(request.responseText);
      } catch {}
      reject(new ApiError(request.status, errorMessage(payload, request.status)));
    };
    // A API recusa sem ler o arquivo (sessão expirada, vídeo bloqueado), o que corta a conexão.
    request.onerror = () =>
      reject(new ApiError(0, "O envio foi interrompido. Recarregue a página e confira o vídeo."));
    request.send(file);
  });
}
