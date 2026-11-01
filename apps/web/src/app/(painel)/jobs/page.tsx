"use client";

import { useCallback, useEffect, useState } from "react";
import { ErrorMessage, Field, PageTitle, Select, StatusText } from "@/components/ui";
import { api, type Job } from "@/lib/api";
import {
  formatDateTime,
  JOB_SKIP_LABELS,
  JOB_STATUS_LABELS,
  JOB_TYPE_LABELS,
  jobSummary,
} from "@/lib/labels";

const POLL_INTERVAL_MS = 10_000;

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

  useEffect(() => {
    load();
    const timer = setInterval(load, POLL_INTERVAL_MS);
    return () => clearInterval(timer);
  }, [load]);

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
                  <td className="px-4 py-3">
                    <StatusText status={job.status} label={JOB_STATUS_LABELS[job.status]} />
                  </td>
                  <td className="whitespace-nowrap px-4 py-3">
                    {job.attempt} de {job.max_attempts}
                  </td>
                  <td className="whitespace-nowrap px-4 py-3">
                    {job.duration_ms === null ? "—" : `${(job.duration_ms / 1000).toFixed(1)} s`}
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
