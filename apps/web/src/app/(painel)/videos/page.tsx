"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { ErrorMessage, Field, Input, PageTitle, Select, StatusText } from "@/components/ui";
import { api, type DiscoveryStatus, type Video } from "@/lib/api";
import {
  DENIAL_LABELS,
  formatDateTime,
  formatDuration,
  LICENSE_LABELS,
  VIDEO_STATUS_LABELS,
} from "@/lib/labels";

function scoreDetails(video: Video): string | undefined {
  const details = video.relevance_breakdown;
  if (!details) return undefined;
  const demand = details.demand ?? "sem dado";
  return `Tema ${details.theme} · Demanda ${demand} · Duração ${details.duration} · Novidade ${details.novelty} · Interesse ${details.interest}`;
}

const views = new Intl.NumberFormat("pt-BR", { notation: "compact" });
const ratio = new Intl.NumberFormat("pt-BR", { maximumFractionDigits: 1 });

// Razão acima disto marca o vídeo como outlier no painel.
const OUTLIER_HIGHLIGHT = 2;

function Audience({ video }: { video: Video }) {
  if (video.outlier_ratio === null) {
    const reason =
      video.view_count === null
        ? "Sem contagem pública de views"
        : "Vídeo recente ou canal com poucos vídeos para comparar";
    return (
      <span className="text-muted" title={reason}>
        {video.view_count === null ? "—" : views.format(video.view_count)}
      </span>
    );
  }
  const outlier = video.outlier_ratio >= OUTLIER_HIGHLIGHT;
  return (
    <span title="Views divididas pela mediana dos vídeos do canal com mais de 14 dias">
      <span className={outlier ? "font-medium text-up" : undefined}>
        {ratio.format(video.outlier_ratio)}×
      </span>
      <span className="block text-xs text-muted">
        {views.format(video.view_count ?? 0)} views
      </span>
    </span>
  );
}

export default function VideosPage() {
  const sourceId = useSearchParams().get("fonte");
  const [videos, setVideos] = useState<Video[] | null>(null);
  const [total, setTotal] = useState(0);
  const [overview, setOverview] = useState<DiscoveryStatus | null>(null);
  const [status, setStatus] = useState("");
  const [search, setSearch] = useState("");
  const [period, setPeriod] = useState("");
  const [order, setOrder] = useState("relevance");
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    const params = new URLSearchParams({ limit: "100" });
    if (sourceId) params.set("source_id", sourceId);
    if (status) params.set("status", status);
    if (search) params.set("q", search);
    if (period) params.set("published_within_days", period);
    params.set("order", order);
    try {
      const [data, current] = await Promise.all([
        api<{ items: Video[]; total: number }>(`/discovery/videos?${params}`),
        api<DiscoveryStatus>("/discovery/status"),
      ]);
      setVideos(data.items);
      setTotal(data.total);
      setOverview(current);
      setError(null);
    } catch (err) {
      setError((err as Error).message);
    }
  }, [sourceId, status, search, period, order]);

  useEffect(() => {
    load();
  }, [load]);

  const exportParams = new URLSearchParams({ order });
  if (sourceId) exportParams.set("source_id", sourceId);
  if (status) exportParams.set("status", status);
  if (period) exportParams.set("published_within_days", period);
  const exportUrl = `/api/v1/discovery/videos/export.csv?${exportParams}`;

  return (
    <>
      <PageTitle title="Vídeos" />

      {overview && (
        <dl className="mb-6 grid gap-3 sm:grid-cols-3">
          <Metric
            label="Aguardando arquivo"
            value={String(overview.videos_by_status.AWAITING_ASSET ?? 0)}
            hint="O YouTube não permite baixar: o arquivo precisa vir do titular ou de um parceiro."
          />
          <Metric
            label="Cota do YouTube hoje"
            value={`${overview.quota.units} de ${overview.quota.budget}`}
            hint={
              overview.quota.exhausted
                ? "Esgotada. Volta à meia-noite do Pacífico."
                : "Unidades reservadas para a descoberta."
            }
          />
          <Metric
            label="Busca automática"
            value={automationLabel(overview)}
            hint={
              overview.youtube_key_configured === false
                ? "Defina YOUTUBE_API_KEY no .env."
                : "Roda só para fontes liberadas."
            }
          />
        </dl>
      )}

      <div className="mb-4 grid gap-3 sm:grid-cols-4">
        <Field label="Buscar por título">
          <Input value={search} onChange={(e) => setSearch(e.target.value)} />
        </Field>
        <Field label="Estado">
          <Select value={status} onChange={(e) => setStatus(e.target.value)}>
            <option value="">Todos</option>
            {Object.entries(VIDEO_STATUS_LABELS).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </Select>
        </Field>
        <Field label="Publicados">
          <Select value={period} onChange={(e) => setPeriod(e.target.value)}>
            <option value="">Em qualquer data</option>
            <option value="30">Nos últimos 30 dias</option>
            <option value="90">Nos últimos 3 meses</option>
            <option value="180">Nos últimos 6 meses</option>
            <option value="365">No último ano</option>
          </Select>
        </Field>
        <Field label="Ordenar por">
          <Select value={order} onChange={(e) => setOrder(e.target.value)}>
            <option value="relevance">Pré-score</option>
            <option value="views">Mais views</option>
            <option value="outlier">Acima da média do canal</option>
            <option value="recent">Mais recentes</option>
          </Select>
        </Field>
      </div>

      <p className="mb-4 text-sm">
        <a href={exportUrl} className="underline">
          Exportar esta lista em CSV
        </a>
        <span className="text-muted"> para pedir os arquivos dos episódios ao criador.</span>
      </p>

      <ErrorMessage message={error} />

      {videos?.length === 0 && (
        <p className="rounded-lg border border-border bg-surface p-8 text-center text-sm text-muted">
          Nenhum vídeo encontrado.
        </p>
      )}

      {videos && videos.length > 0 && (
        <div className="overflow-x-auto rounded-lg border border-border bg-surface">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-border text-left text-muted">
                <th className="px-4 py-3 font-medium">Pré-score</th>
                <th className="px-4 py-3 font-medium">Vídeo</th>
                <th className="px-4 py-3 font-medium">Audiência</th>
                <th className="px-4 py-3 font-medium">Duração</th>
                <th className="px-4 py-3 font-medium">Publicado</th>
                <th className="px-4 py-3 font-medium">Licença</th>
                <th className="px-4 py-3 font-medium">Estado</th>
                <th className="px-4 py-3 font-medium">Uso</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {videos.map((video) => (
                <tr key={video.id} className="align-top">
                  <td className="px-4 py-3 font-medium" title={scoreDetails(video)}>
                    {video.relevance_score ?? "—"}
                  </td>
                  <td className="max-w-md px-4 py-3">
                    <Link href={`/videos/${video.id}`} className="font-medium underline">
                      {video.title ?? video.source_video_id}
                    </Link>
                    <span className="block text-xs text-muted">
                      {video.source_channel ??
                        (video.unavailable_at
                          ? "Indisponível no YouTube"
                          : video.metadata_purged_at
                            ? "Metadados expurgados por idade"
                            : "Acervo")}
                    </span>
                  </td>
                  <td className="whitespace-nowrap px-4 py-3">
                    <Audience video={video} />
                  </td>
                  <td className="whitespace-nowrap px-4 py-3">
                    {formatDuration(video.duration_seconds)}
                  </td>
                  <td className="whitespace-nowrap px-4 py-3">
                    {formatDateTime(video.published_at)}
                  </td>
                  <td className="px-4 py-3">{LICENSE_LABELS[video.license_type]}</td>
                  <td className="px-4 py-3">
                    <StatusText
                      status={video.processing_status}
                      label={VIDEO_STATUS_LABELS[video.processing_status]}
                    />
                  </td>
                  <td className="px-4 py-3">
                    {video.decision.allowed ? (
                      <span className="font-medium text-up">Liberado</span>
                    ) : (
                      <span className="font-medium text-down">Bloqueado</span>
                    )}
                    {video.decision.reason && (
                      <span className="mt-1 block text-xs text-muted">
                        {DENIAL_LABELS[video.decision.reason]}
                      </span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="border-t border-border px-4 py-3 text-xs text-muted">
            {total} {total === 1 ? "vídeo" : "vídeos"}
          </p>
        </div>
      )}
    </>
  );
}

function automationLabel(overview: DiscoveryStatus): string {
  if (!overview.scheduler_up) return "Agendador fora do ar";
  if (overview.youtube_key_configured === false) return "Sem chave da API";
  if (overview.quota.exhausted) return "Pausada pela cota";
  return "Ativa";
}

function Metric({ label, value, hint }: { label: string; value: string; hint: string }) {
  return (
    <div className="rounded-lg border border-border bg-surface p-4">
      <dt className="text-sm text-muted">{label}</dt>
      <dd className="mt-1 text-xl font-semibold">{value}</dd>
      <dd className="mt-1 text-xs text-muted">{hint}</dd>
    </div>
  );
}
