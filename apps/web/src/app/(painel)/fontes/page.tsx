"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { useIsAdmin } from "@/components/session";
import { SourceForm } from "@/components/source-form";
import { Button, Card, ErrorMessage, Field, Input, PageTitle, Select, StatusText } from "@/components/ui";
import { api, type Source } from "@/lib/api";
import { CATEGORY_LABELS, LICENSE_LABELS, PLATFORM_LABELS, STATUS_LABELS } from "@/lib/labels";

export default function SourcesPage() {
  const isAdmin = useIsAdmin();
  const [sources, setSources] = useState<Source[] | null>(null);
  const [total, setTotal] = useState(0);
  const [status, setStatus] = useState("");
  const [category, setCategory] = useState("");
  const [search, setSearch] = useState("");
  const [creating, setCreating] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    const params = new URLSearchParams();
    if (status) params.set("status", status);
    if (category) params.set("category", category);
    if (search) params.set("q", search);
    try {
      const data = await api<{ items: Source[]; total: number }>(`/sources?${params}`);
      setSources(data.items);
      setTotal(data.total);
      setError(null);
    } catch (err) {
      setError((err as Error).message);
    }
  }, [status, category, search]);

  useEffect(() => {
    load();
  }, [load]);

  return (
    <>
      <PageTitle
        title="Fontes"
        action={
          isAdmin &&
          !creating && <Button onClick={() => setCreating(true)}>Nova fonte</Button>
        }
      />

      {creating && (
        <div className="mb-6">
          <Card title="Nova fonte">
            <p className="mb-4 text-sm text-muted">
              Toda fonte começa como pendente e não é processada até uma autorização ser registrada.
            </p>
            <SourceForm
              onCancel={() => setCreating(false)}
              onSaved={() => {
                setCreating(false);
                load();
              }}
            />
          </Card>
        </div>
      )}

      <div className="mb-4 grid gap-3 sm:grid-cols-3">
        <Field label="Buscar por nome">
          <Input value={search} onChange={(e) => setSearch(e.target.value)} />
        </Field>
        <Field label="Autorização">
          <Select value={status} onChange={(e) => setStatus(e.target.value)}>
            <option value="">Todas</option>
            {Object.entries(STATUS_LABELS).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </Select>
        </Field>
        <Field label="Categoria">
          <Select value={category} onChange={(e) => setCategory(e.target.value)}>
            <option value="">Todas</option>
            {Object.entries(CATEGORY_LABELS).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </Select>
        </Field>
      </div>

      <ErrorMessage message={error} />

      {sources?.length === 0 && (
        <p className="rounded-lg border border-border bg-surface p-8 text-center text-sm text-muted">
          Nenhuma fonte encontrada.
        </p>
      )}

      {sources && sources.length > 0 && (
        <div className="overflow-x-auto rounded-lg border border-border bg-surface">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-border text-left text-muted">
                <th className="px-4 py-3 font-medium">Nome</th>
                <th className="px-4 py-3 font-medium">Plataforma</th>
                <th className="px-4 py-3 font-medium">Categoria</th>
                <th className="px-4 py-3 font-medium">Licença</th>
                <th className="px-4 py-3 font-medium">Autorização</th>
                <th className="px-4 py-3 font-medium">Uso</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {sources.map((source) => (
                <tr key={source.id}>
                  <td className="px-4 py-3">
                    <Link href={`/fontes/${source.id}`} className="font-medium underline">
                      {source.name}
                    </Link>
                    {source.channel_name && (
                      <span className="block text-xs text-muted">{source.channel_name}</span>
                    )}
                  </td>
                  <td className="px-4 py-3">{PLATFORM_LABELS[source.platform]}</td>
                  <td className="px-4 py-3">{CATEGORY_LABELS[source.category]}</td>
                  <td className="px-4 py-3">
                    {source.permission ? LICENSE_LABELS[source.permission.license_type] : "—"}
                  </td>
                  <td className="px-4 py-3">
                    <StatusText
                      status={source.decision.effective_status}
                      label={STATUS_LABELS[source.decision.effective_status]}
                    />
                  </td>
                  <td className="px-4 py-3">
                    {source.decision.allowed ? (
                      <span className="font-medium text-up">Liberado</span>
                    ) : (
                      <span className="font-medium text-down">Bloqueado</span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="border-t border-border px-4 py-3 text-xs text-muted">
            {total} {total === 1 ? "fonte" : "fontes"}
          </p>
        </div>
      )}
    </>
  );
}
