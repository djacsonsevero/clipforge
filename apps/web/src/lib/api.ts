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
  created_at: string;
};
