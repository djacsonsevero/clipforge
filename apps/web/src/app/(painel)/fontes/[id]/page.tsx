"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { DiscoveryCard } from "@/components/discovery-card";
import { PermissionForm } from "@/components/permission-form";
import { useIsAdmin } from "@/components/session";
import { SourceForm } from "@/components/source-form";
import { Button, Card, ErrorMessage, PageTitle, StatusText } from "@/components/ui";
import { api, type Permission, type Source } from "@/lib/api";
import {
  CATEGORY_LABELS,
  DENIAL_LABELS,
  formatDateTime,
  LICENSE_LABELS,
  PLATFORM_LABELS,
  STATUS_LABELS,
} from "@/lib/labels";

export default function SourceDetailPage() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const isAdmin = useIsAdmin();
  const [source, setSource] = useState<Source | null>(null);
  const [history, setHistory] = useState<Permission[]>([]);
  const [editing, setEditing] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const [loaded, permissions] = await Promise.all([
        api<Source>(`/sources/${id}`),
        api<Permission[]>(`/sources/${id}/permissions`),
      ]);
      setSource(loaded);
      setHistory(permissions);
    } catch (err) {
      setError((err as Error).message);
    }
  }, [id]);

  useEffect(() => {
    load();
  }, [load]);

  async function archive() {
    if (!window.confirm("Arquivar esta fonte? Ela deixará de ser usada, mas o histórico fica guardado.")) {
      return;
    }
    try {
      await api<void>(`/sources/${id}`, { method: "DELETE" });
      router.push("/fontes");
    } catch (err) {
      setError((err as Error).message);
    }
  }

  if (!source) {
    return error ? <ErrorMessage message={error} /> : <p className="text-sm text-muted">Carregando…</p>;
  }

  const { decision } = source;
  const archived = source.archived_at !== null;
  const canEdit = isAdmin && !archived;

  return (
    <>
      <p className="mb-2 text-sm">
        <Link href="/fontes" className="text-muted underline">
          Fontes
        </Link>
      </p>
      <PageTitle
        title={source.name}
        action={
          canEdit &&
          !editing && (
            <div className="flex gap-2">
              <Button variant="secondary" onClick={() => setEditing(true)}>
                Editar
              </Button>
              <Button variant="danger" onClick={archive}>
                Arquivar
              </Button>
            </div>
          )
        }
      />
      <ErrorMessage message={error} />

      <div className="space-y-6">
        <Card title="Uso desta fonte">
          <p className={`font-medium ${decision.allowed ? "text-up" : "text-down"}`}>
            {decision.allowed ? "Liberada para processamento" : "Bloqueada para processamento"}
          </p>
          {decision.reason && (
            <p className="mt-1 text-sm text-muted">{DENIAL_LABELS[decision.reason]}</p>
          )}
          {decision.allowed && decision.requires_attribution && (
            <p className="mt-1 text-sm text-muted">Os cortes precisam creditar o titular.</p>
          )}
          {decision.allowed && decision.requires_share_alike && (
            <p className="mt-1 text-sm text-muted">Os cortes precisam sair sob a mesma licença.</p>
          )}
        </Card>

        <DiscoveryCard source={source} canRun={canEdit} />

        <Card title="Dados da fonte">
          {editing ? (
            <SourceForm
              source={source}
              onCancel={() => setEditing(false)}
              onSaved={(saved) => {
                setSource(saved);
                setEditing(false);
              }}
            />
          ) : (
            <dl className="grid gap-x-6 gap-y-3 text-sm sm:grid-cols-2">
              <Item label="URL" value={source.url} />
              <Item label="Plataforma" value={PLATFORM_LABELS[source.platform]} />
              <Item label="Canal" value={source.channel_name ?? "—"} />
              <Item label="Categoria" value={CATEGORY_LABELS[source.category]} />
              <Item label="Idioma" value={source.language} />
              <Item label="Consulta a cada" value={`${source.poll_interval_minutes} minutos`} />
              <Item label="Observações" value={source.notes ?? "—"} />
            </dl>
          )}
        </Card>

        {canEdit && (
          <Card title="Registrar permissão">
            <p className="mb-4 text-sm text-muted">
              O registro anterior é preservado. Para revogar, registre um novo status.
            </p>
            <PermissionForm
              sourceId={source.id}
              onSaved={(saved) => {
                setSource(saved);
                load();
              }}
            />
          </Card>
        )}

        <Card title="Histórico de permissões">
          <ol className="divide-y divide-border">
            {history.map((item) => (
              <li key={item.id} className="py-3 text-sm first:pt-0 last:pb-0">
                <div className="flex flex-wrap items-baseline justify-between gap-2">
                  <span>
                    <StatusText status={item.status} label={STATUS_LABELS[item.status]} />
                    {" · "}
                    {LICENSE_LABELS[item.license_type]}
                  </span>
                  <span className="text-xs text-muted">{formatDateTime(item.created_at)}</span>
                </div>
                {item.permission_reference && (
                  <p className="mt-1 break-words text-muted">{item.permission_reference}</p>
                )}
                {item.valid_until && (
                  <p className="mt-1 text-xs text-muted">
                    Válida até {formatDateTime(item.valid_until)}
                  </p>
                )}
                {item.notes && <p className="mt-1 text-xs text-muted">{item.notes}</p>}
              </li>
            ))}
          </ol>
        </Card>
      </div>
    </>
  );
}

function Item({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <dt className="text-muted">{label}</dt>
      <dd className="break-words">{value}</dd>
    </div>
  );
}
