"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { Button, Card, ErrorMessage, StatusText } from "@/components/ui";
import { api, type Job, type Source } from "@/lib/api";
import {
  formatDateTime,
  JOB_SKIP_LABELS,
  JOB_STATUS_LABELS,
  jobSummary,
} from "@/lib/labels";

const POLL_INTERVAL_MS = 5_000;
const ACTIVE_STATUSES = new Set(["QUEUED", "RUNNING", "RETRYING"]);

export function DiscoveryCard({ source, canRun }: { source: Source; canRun: boolean }) {
  const [job, setJob] = useState<Job | null>(null);
  const [videoCount, setVideoCount] = useState<number | null>(null);
  const [requesting, setRequesting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const [jobs, videos] = await Promise.all([
        api<{ items: Job[] }>(
          `/jobs?entity_id=${source.id}&job_type=discovery.discover_source&limit=1`,
        ),
        api<{ total: number }>(`/discovery/videos?source_id=${source.id}&limit=1`),
      ]);
      setJob(jobs.items[0] ?? null);
      setVideoCount(videos.total);
    } catch (err) {
      setError((err as Error).message);
    }
  }, [source.id]);

  const active = job !== null && ACTIVE_STATUSES.has(job.status);

  useEffect(() => {
    load();
  }, [load]);

  useEffect(() => {
    if (!active) return;
    const timer = setInterval(load, POLL_INTERVAL_MS);
    return () => clearInterval(timer);
  }, [active, load]);

  async function discover() {
    setRequesting(true);
    setError(null);
    try {
      await api(`/sources/${source.id}/discover`, { method: "POST" });
      await load();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setRequesting(false);
    }
  }

  const isYouTube = source.platform === "YOUTUBE";
  const skipReason = job?.status === "SKIPPED" ? job.error_type : null;

  return (
    <Card title="Descoberta de vídeos">
      {!isYouTube && (
        <p className="text-sm text-muted">A busca automática ainda só atende fontes do YouTube.</p>
      )}
      {isYouTube && !source.decision.allowed && (
        <p className="text-sm text-muted">A busca só roda enquanto a fonte estiver liberada.</p>
      )}
      {isYouTube && source.decision.allowed && (
        <p className="text-sm text-muted">
          Última consulta: {formatDateTime(source.last_polled_at)}. Somente metadados: o YouTube não
          permite baixar os vídeos, então cada arquivo precisa chegar por outro canal autorizado.
        </p>
      )}

      {job && (
        <div className="mt-3 text-sm">
          <StatusText status={job.status} label={JOB_STATUS_LABELS[job.status] ?? job.status} />
          {" · "}
          <span className="text-muted">{formatDateTime(job.created_at)}</span>
          <p className="mt-1 text-muted">
            {job.error_message ??
              (skipReason ? JOB_SKIP_LABELS[skipReason] ?? skipReason : jobSummary(job.result))}
          </p>
        </div>
      )}

      <div className="mt-4 flex items-center gap-4">
        {canRun && isYouTube && source.decision.allowed && (
          <Button variant="secondary" onClick={discover} disabled={requesting || active}>
            {active ? "Buscando…" : "Buscar agora"}
          </Button>
        )}
        {videoCount !== null && videoCount > 0 && (
          <Link href={`/videos?fonte=${source.id}`} className="text-sm underline">
            Ver {videoCount} {videoCount === 1 ? "vídeo" : "vídeos"}
          </Link>
        )}
      </div>
      <div className="mt-3">
        <ErrorMessage message={error} />
      </div>
    </Card>
  );
}
