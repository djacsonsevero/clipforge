"use client";

import { useEffect, useState } from "react";
import { Card, ErrorMessage } from "@/components/ui";
import { type AiSpend, api } from "@/lib/api";
import { formatUsd } from "@/lib/labels";

function percent(value: string, limit: string): number {
  const max = Number(limit);
  return max > 0 ? Math.min(100, Math.round((Number(value) / max) * 100)) : 100;
}

function Meter({ label, value, limit }: { label: string; value: string; limit: string }) {
  const used = percent(value, limit);
  return (
    <div>
      <dt className="text-muted">{label}</dt>
      <dd>
        {formatUsd(value)} de {formatUsd(limit)}
        <span
          className="mt-1 block h-1.5 rounded-full bg-border"
          role="meter"
          aria-label={label}
          aria-valuenow={used}
          aria-valuemin={0}
          aria-valuemax={100}
        >
          <span
            className={`block h-1.5 rounded-full ${used >= 100 ? "bg-down" : "bg-foreground"}`}
            style={{ width: `${used}%` }}
          />
        </span>
      </dd>
    </div>
  );
}

export function AiSpendPanel() {
  const [spend, setSpend] = useState<AiSpend | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api<AiSpend>("/ai/spend")
      .then(setSpend)
      .catch((err: Error) => setError(err.message));
  }, []);

  return (
    <Card title="Gasto com IA">
      <ErrorMessage message={error} />
      {spend && (
        <>
          {spend.exhausted_reason && (
            <p role="alert" className="mb-3 text-sm font-medium text-down">
              {spend.exhausted_reason} As análises voltam sozinhas quando o limite renovar.
            </p>
          )}
          <dl className="grid gap-x-6 gap-y-3 text-sm sm:grid-cols-2">
            <Meter label="Hoje (UTC)" value={spend.today_usd} limit={spend.daily_limit_usd} />
            <Meter label="Este mês (UTC)" value={spend.month_usd} limit={spend.monthly_limit_usd} />
            <div>
              <dt className="text-muted">Chamadas hoje</dt>
              <dd>{spend.calls_today}</dd>
            </div>
            <div>
              <dt className="text-muted">Modelos</dt>
              <dd>
                {spend.model} · triagem {spend.model_cheap}
              </dd>
            </div>
          </dl>
        </>
      )}
    </Card>
  );
}
