"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { JobProgress } from "@/components/job-progress";
import { ErrorMessage, Field, PageTitle, Select, StatusText } from "@/components/ui";
import { api, type Job } from "@/lib/api";
import {
  formatDateTime,
  JOB_SKIP_LABELS,
  JOB_STATUS_LABELS,
  JOB_TYPE_LABELS,
  jobSummary,
} from "@/lib/labels";

// Com algo em andamento, a lista se atualiza mais vezes para a barra acompanhar o worker.
const POLL_ACTIVE_MS = 5_000;
const POLL_IDLE_MS = 15_000;
const ACTIVE = new Set(["QUEUED", "RUNNING", "RETRYING"]);
const ENTITY_PATHS: Record<string, string> = {
  video: "/videos",
  source: "/fontes",
  clip: "/cortes",
  publication: "/cortes",
};

function EntityLink({ job }: { job: Job }) {
  if (!job.entity_type || !job.entity_id) return <span className="text-muted">—</span>;
  const base = ENTITY_PATHS[job.entity_type];
  const label = job.entity_label ?? job.entity_id;
  if (!base) return <span>{label}</span>;
  return (
    <Link
      href={
        job.entity_type === "clip"
          ? `${base}#${job.entity_id}`
          : job.entity_type === "publication"
            ? base
            : `${base}/${job.entity_id}`
      }
      className="underline decoration-border underline-offset-2"
    >
      {label}
    </Link>
  );
}

function details(job: Job): string {
  if (job.error_message) return job.error_message;
  if (job.status === "SKIPPED" && job.error_type) {
    return JOB_SKIP_LABELS[job.error_type] ?? job.error_type;
  }
  return jobSummary(job.result);
}

export default function JobsPage() {
  const [jobs, setJobs] = useState<Job[] | null>(null);
  const [status, setStatus] = useState("");
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    const params = new URLSearchParams({ limit: "100" });
    if (status) params.set("status", status);
    try {
      const data = await api<{ items: Job[] }>(`/jobs?${params}`);
      setJobs(data.items);
      setError(null);
    } catch (err) {
      setError((err as Error).message);
    }
  }, [status]);

  const hasActive = jobs?.some((job) => ACTIVE.has(job.status)) ?? false;

  useEffect(() => {
    load();
  }, [load]);

  useEffect(() => {
    const timer = setInterval(load, hasActive ? POLL_ACTIVE_MS : POLL_IDLE_MS);
    return () => clearInterval(timer);
  }, [load, hasActive]);

  return (
    <>
      <PageTitle title="Jobs" />
      <div className="mb-4 max-w-xs">
        <Field label="Estado">
          <Select value={status} onChange={(e) => setStatus(e.target.value)}>
            <option value="">Todos</option>
            {Object.entries(JOB_STATUS_LABELS).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </Select>
        </Field>
      </div>
      <ErrorMessage message={error} />

      {jobs?.length === 0 && (
        <p className="rounded-lg border border-border bg-surface p-8 text-center text-sm text-muted">
          Nenhum job encontrado.
        </p>
      )}

      {jobs && jobs.length > 0 && (
        <div className="overflow-x-auto rounded-lg border border-border bg-surface">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-border text-left text-muted">
                <th className="px-4 py-3 font-medium">Criado</th>
                <th className="px-4 py-3 font-medium">Tipo</th>
                <th className="px-4 py-3 font-medium">Vídeo ou fonte</th>
                <th className="px-4 py-3 font-medium">Estado</th>
                <th className="px-4 py-3 font-medium">Tentativa</th>
                <th className="px-4 py-3 font-medium">Duração</th>
                <th className="px-4 py-3 font-medium">Detalhes</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {jobs.map((job) => (
                <tr key={job.id} className="align-top">
                  <td className="whitespace-nowrap px-4 py-3">{formatDateTime(job.created_at)}</td>
                  <td className="px-4 py-3">{JOB_TYPE_LABELS[job.job_type] ?? job.job_type}</td>
                  <td className="max-w-56 break-words px-4 py-3">
                    <EntityLink job={job} />
                  </td>
                  <td className="px-4 py-3">
                    <StatusText status={job.status} label={JOB_STATUS_LABELS[job.status]} />
                  </td>
                  <td className="whitespace-nowrap px-4 py-3">
                    {job.attempt} de {job.max_attempts}
                  </td>
                  <td className="whitespace-nowrap px-4 py-3">
                    <JobProgress job={job} />
                  </td>
                  <td className="max-w-md break-words px-4 py-3 text-muted">{details(job)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}
