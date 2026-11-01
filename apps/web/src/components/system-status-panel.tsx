"use client";

import { useEffect, useState } from "react";
import { api } from "@/lib/api";

const POLL_INTERVAL_MS = 10_000;

const COMPONENTS = [
  { key: "api", label: "API" },
  { key: "database", label: "Banco de dados" },
  { key: "migrations", label: "Migrações do banco" },
  { key: "redis", label: "Fila (Redis)" },
  { key: "worker", label: "Worker" },
  { key: "scheduler", label: "Agendador" },
] as const;

type ComponentKey = (typeof COMPONENTS)[number]["key"];
type ComponentState = "up" | "down";

type SystemStatus = Record<ComponentKey, ComponentState> & {
  status: "ok" | "degraded";
  version: string;
};

type LoadState =
  | { kind: "loading" }
  | { kind: "unreachable" }
  | { kind: "loaded"; data: SystemStatus };

function summaryOf(state: LoadState): string {
  switch (state.kind) {
    case "loading":
      return "Verificando…";
    case "unreachable":
      return "API inacessível";
    case "loaded":
      return state.data.status === "ok" ? "Tudo funcionando" : "Há componentes fora do ar";
  }
}

export function SystemStatusPanel() {
  const [state, setState] = useState<LoadState>({ kind: "loading" });

  useEffect(() => {
    let active = true;

    async function refresh() {
      try {
        const data = await api<SystemStatus>("/system/status");
        if (active) setState({ kind: "loaded", data });
      } catch {
        if (active) setState({ kind: "unreachable" });
      }
    }

    refresh();
    const timer = setInterval(refresh, POLL_INTERVAL_MS);
    return () => {
      active = false;
      clearInterval(timer);
    };
  }, []);

  return (
    <section aria-label="Componentes" className="rounded-lg border border-border bg-surface">
      <p role="status" className="border-b border-border px-5 py-4 text-sm text-muted">
        {summaryOf(state)}
      </p>

      <ul className="divide-y divide-border">
        {COMPONENTS.map(({ key, label }) => (
          <li key={key} className="flex items-center justify-between px-5 py-3">
            <span>{label}</span>
            <ComponentBadge state={state.kind === "loaded" ? state.data[key] : undefined} />
          </li>
        ))}
      </ul>

      {state.kind === "loaded" && (
        <footer className="border-t border-border px-5 py-3 text-sm text-muted">
          Versão {state.data.version}
        </footer>
      )}
    </section>
  );
}

function ComponentBadge({ state }: { state: ComponentState | undefined }) {
  if (state === undefined) {
    return <span className="text-sm text-muted">—</span>;
  }
  const isUp = state === "up";
  return (
    <span className={`text-sm font-medium ${isUp ? "text-up" : "text-down"}`}>
      {isUp ? "Operacional" : "Fora do ar"}
    </span>
  );
}
