"use client";

import Link from "next/link";
import { useState } from "react";
import { Button, Card, ErrorMessage } from "@/components/ui";
import { api, type Candidate, type Candidates } from "@/lib/api";
import {
  CANDIDATE_STATUS_LABELS,
  CLAIM_LABELS,
  DISCARD_LABELS,
  formatClock,
  formatDateTime,
  JOB_SKIP_LABELS,
  JOB_STATUS_LABELS,
  jobSummary,
  MOMENT_LABELS,
  SENSITIVITY_LABELS,
  TIER_LABELS,
} from "@/lib/labels";

const STATUS_TONE: Record<string, string> = {
  PROPOSED: "text-up",
  DISCARDED: "text-muted",
  BLOCKED: "text-down",
};

export function CandidatesPanel({
  candidates,
  canAnalyze,
  canRender,
  analyzing,
  onAnalyze,
}: {
  candidates: Candidates | null;
  canAnalyze: boolean;
  canRender: boolean;
  analyzing: boolean;
  onAnalyze: () => void;
}) {
  const items = candidates?.items ?? [];
  const proposed = items.filter((item) => item.status === "PROPOSED");
  const others = items.filter((item) => item.status !== "PROPOSED");
  const job = candidates?.last_job ?? null;

  return (
    <Card title="Cortes sugeridos">
      <p className="mb-4 text-sm text-muted">
        A IA propõe assuntos completos de 12 a 35 minutos; o sistema confere o início, o fim e os
        capítulos na transcrição, calcula os tempos pelas palavras e descarta o que não confere.
        Nada é publicado sem revisão.
      </p>
      {job && (
        <p className="mb-4 text-sm text-muted">
          Última análise: {JOB_STATUS_LABELS[job.status] ?? job.status}
          {job.finished_at && ` em ${formatDateTime(job.finished_at)}`}
          {job.status === "SUCCEEDED" && ` · ${jobSummary(job.result)}`}
          {job.status === "SKIPPED" &&
            job.error_type &&
            ` · ${JOB_SKIP_LABELS[job.error_type] ?? job.error_type}`}
          {job.error_message && ` · ${job.error_message}`}
        </p>
      )}
      {canAnalyze && (
        <div className="mb-4">
          <Button variant="secondary" onClick={onAnalyze} disabled={analyzing}>
            {analyzing ? "Analisando…" : items.length > 0 ? "Analisar de novo" : "Analisar agora"}
          </Button>
        </div>
      )}
      {items.length === 0 && !analyzing && (
        <p className="text-sm text-muted">Nenhum corte sugerido ainda.</p>
      )}
      <ul className="space-y-4">
        {proposed.map((item) => (
          <CandidateItem key={item.id} candidate={item} canRender={canRender} />
        ))}
      </ul>
      {others.length > 0 && (
        <details className="mt-4">
          <summary className="cursor-pointer text-sm text-muted">
            {others.length} descartados ou bloqueados
          </summary>
          <ul className="mt-3 space-y-4">
            {others.map((item) => (
              <CandidateItem key={item.id} candidate={item} canRender={false} />
            ))}
          </ul>
        </details>
      )}
    </Card>
  );
}

function CandidateItem({ candidate, canRender }: { candidate: Candidate; canRender: boolean }) {
  const seconds = (candidate.end_ms - candidate.start_ms) / 1000;
  const [renderState, setRenderState] = useState<"idle" | "sending" | "queued">("idle");
  const [error, setError] = useState<string | null>(null);

  async function renderVideo() {
    setRenderState("sending");
    setError(null);
    try {
      await api(`/discovery/candidates/${candidate.id}/render`, { method: "POST" });
      setRenderState("queued");
    } catch (err) {
      setError((err as Error).message);
      setRenderState("idle");
    }
  }
  return (
    <li className="rounded-md border border-border p-4 text-sm">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <span className="font-medium">
          {candidate.suggested_title ?? MOMENT_LABELS[candidate.moment_type]}
        </span>
        <span>
          <span className="text-lg font-semibold">{candidate.score}</span>
          <span className="text-muted"> · {TIER_LABELS[candidate.tier] ?? candidate.tier}</span>
        </span>
      </div>
      <p className="mt-1 text-muted">
        <span className="font-mono text-xs">
          {formatClock(candidate.start_ms / 1000)} → {formatClock(candidate.end_ms / 1000)}
        </span>{" "}
        · duração <span className="font-mono">{formatClock(seconds)}</span> ·{" "}
        {MOMENT_LABELS[candidate.moment_type] ?? candidate.moment_type} ·{" "}
        <span className={STATUS_TONE[candidate.status]}>
          {CANDIDATE_STATUS_LABELS[candidate.status]}
        </span>
        {candidate.discard_reason &&
          ` · ${DISCARD_LABELS[candidate.discard_reason] ?? candidate.discard_reason}`}
      </p>
      {candidate.requires_review && (
        <p className="mt-2 font-medium text-down">
          Revisão humana obrigatória:{" "}
          {candidate.sensitivity_flags
            .map((flag) => SENSITIVITY_LABELS[flag] ?? flag)
            .join(", ")}
        </p>
      )}
      {candidate.summary && <p className="mt-3">{candidate.summary}</p>}
      <dl className="mt-3 space-y-2">
        <Quote label="Abertura" text={candidate.hook} />
        <Quote label="Fechamento" text={candidate.payoff} />
        <div>
          <dt className="text-muted">Por que funciona</dt>
          <dd>{candidate.reason}</dd>
        </div>
      </dl>
      {candidate.chapters.length > 0 && (
        <div className="mt-3">
          <p className="text-muted">Capítulos (prontos para a descrição do YouTube)</p>
          <ol className="mt-1 space-y-0.5">
            {candidate.chapters.map((chapter) => (
              <li key={`${chapter.start_ms}-${chapter.title}`}>
                <span className="font-mono text-xs">{formatClock(chapter.start_ms / 1000)}</span>{" "}
                {chapter.title}
              </li>
            ))}
          </ol>
        </div>
      )}
      {candidate.claims.length > 0 && (
        <div className="mt-3">
          <p className="text-muted">Alegações no trecho (sem checagem de fatos)</p>
          <ul className="mt-1 list-disc space-y-1 pl-5">
            {candidate.claims.map((claim) => (
              <li key={claim.text}>
                “{claim.text}” — {CLAIM_LABELS[claim.kind] ?? claim.kind}
                {claim.declared_as && ` (a IA classificou como ${CLAIM_LABELS[claim.declared_as]})`}
              </li>
            ))}
          </ul>
        </div>
      )}
      {canRender && candidate.status === "PROPOSED" && (
        <div className="mt-3 flex flex-wrap items-center gap-3">
          {renderState === "queued" ? (
            <p className="text-up">
              Vídeo na fila. Acompanhe em{" "}
              <Link href="/cortes" className="underline">
                Cortes
              </Link>
              .
            </p>
          ) : (
            <Button onClick={renderVideo} disabled={renderState === "sending"}>
              {renderState === "sending" ? "Enviando…" : "Gerar vídeo"}
            </Button>
          )}
          <ErrorMessage message={error} />
        </div>
      )}
      <details className="mt-3">
        <summary className="cursor-pointer text-muted">Texto do corte</summary>
        <p className="mt-2 whitespace-pre-wrap">{candidate.transcript_text}</p>
      </details>
    </li>
  );
}

function Quote({ label, text }: { label: string; text: string }) {
  return (
    <div>
      <dt className="text-muted">{label}</dt>
      <dd>“{text}”</dd>
    </div>
  );
}
