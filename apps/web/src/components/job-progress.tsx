"use client";

import { useEffect, useState } from "react";
import type { Job } from "@/lib/api";

/** O que o componente precisa de um job: serve para a lista de jobs e para os cortes. */
export type JobLike = Pick<Job, "status" | "started_at" | "progress" | "created_at"> & {
  duration_ms?: number | null;
};
import { formatClock } from "@/lib/labels";

const TICK_MS = 1_000;
// Abaixo disso, a estimativa de tempo restante ainda é só ruído.
const MIN_PROGRESS_FOR_ESTIMATE = 0.03;

/** Relógio que avança a cada segundo enquanto o componente estiver ativo. */
function useNow(active: boolean): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!active) return;
    const timer = setInterval(() => setNow(Date.now()), TICK_MS);
    return () => clearInterval(timer);
  }, [active]);
  return now;
}

function secondsBetween(from: string, to: number): number {
  return Math.max(0, (to - new Date(from).getTime()) / 1000);
}

/**
 * Duração de um job: relógio ao vivo e barra de progresso enquanto roda, tempo de espera
 * enquanto está na fila e a duração total depois de terminar.
 */
export function JobProgress({ job }: { job: JobLike }) {
  const running = job.status === "RUNNING";
  const waiting = job.status === "QUEUED" || job.status === "RETRYING";
  const now = useNow(running || waiting);

  if (running && job.started_at) {
    const elapsed = secondsBetween(job.started_at, now);
    const progress = job.progress;
    const known = progress !== null && progress > 0;
    const remaining =
      known && progress >= MIN_PROGRESS_FOR_ESTIMATE ? (elapsed * (1 - progress)) / progress : null;
    return (
      <div className="min-w-44">
        <div className="flex items-baseline justify-between gap-3">
          <span className="font-mono tabular-nums" title="Tempo decorrido">
            {formatClock(elapsed)}
          </span>
          {known && (
            <span className="tabular-nums text-muted">{Math.floor(progress * 100)}%</span>
          )}
        </div>
        <div
          className="mt-1 h-1.5 overflow-hidden rounded-full bg-border"
          role="progressbar"
          aria-label="Andamento do job"
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={known ? Math.floor(progress * 100) : undefined}
        >
          {known ? (
            <div
              className="h-full rounded-full bg-foreground transition-[width] duration-700"
              style={{ width: `${Math.max(2, progress * 100)}%` }}
            />
          ) : (
            <div className="h-full w-full animate-pulse rounded-full bg-muted" />
          )}
        </div>
        <p className="mt-1 text-xs text-muted">
          {remaining !== null
            ? `faltam cerca de ${formatClock(remaining)}`
            : known
              ? "calculando o tempo restante…"
              : "em andamento"}
        </p>
      </div>
    );
  }

  if (waiting) {
    return (
      <span className="text-muted" title="Tempo na fila">
        na fila há <span className="font-mono tabular-nums">{formatClock(secondsBetween(job.created_at, now))}</span>
      </span>
    );
  }

  return (
    <span className="font-mono tabular-nums">
      {job.duration_ms == null ? "—" : formatClock(job.duration_ms / 1000)}
    </span>
  );
}
