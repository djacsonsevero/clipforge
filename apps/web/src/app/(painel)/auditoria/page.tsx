"use client";

import { useEffect, useState } from "react";
import { ErrorMessage, PageTitle } from "@/components/ui";
import { api, type AuditEvent } from "@/lib/api";
import { ACTION_LABELS, formatDateTime } from "@/lib/labels";

export default function AuditPage() {
  const [events, setEvents] = useState<AuditEvent[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api<{ items: AuditEvent[] }>("/audit?limit=100")
      .then((data) => setEvents(data.items))
      .catch((err: Error) => setError(err.message));
  }, []);

  return (
    <>
      <PageTitle title="Auditoria" />
      <ErrorMessage message={error} />
      {events && (
        <div className="overflow-x-auto rounded-lg border border-border bg-surface">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-border text-left text-muted">
                <th className="px-4 py-3 font-medium">Quando</th>
                <th className="px-4 py-3 font-medium">Quem</th>
                <th className="px-4 py-3 font-medium">Ação</th>
                <th className="px-4 py-3 font-medium">Detalhes</th>
                <th className="px-4 py-3 font-medium">IP</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {events.map((event) => (
                <tr key={event.id} className="align-top">
                  <td className="whitespace-nowrap px-4 py-3">{formatDateTime(event.created_at)}</td>
                  <td className="px-4 py-3">{event.actor_email ?? "—"}</td>
                  <td className="px-4 py-3">{ACTION_LABELS[event.action] ?? event.action}</td>
                  <td className="max-w-md break-words px-4 py-3 font-mono text-xs text-muted">
                    {event.after ? JSON.stringify(event.after) : "—"}
                  </td>
                  <td className="px-4 py-3">{event.ip ?? "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}
