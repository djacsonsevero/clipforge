"use client";

import { type FormEvent, useState } from "react";
import { Button, ErrorMessage, Field, Input, Select, Textarea } from "@/components/ui";
import { api, type Source } from "@/lib/api";
import { LICENSE_LABELS, STATUS_LABELS } from "@/lib/labels";

function toIso(value: string): string | null {
  return value ? new Date(value).toISOString() : null;
}

export function PermissionForm({
  sourceId,
  onSaved,
}: {
  sourceId: string;
  onSaved: (source: Source) => void;
}) {
  const [status, setStatus] = useState("AUTHORIZED");
  const [license, setLicense] = useState("EXPLICIT_PERMISSION");
  const [reference, setReference] = useState("");
  const [grantedBy, setGrantedBy] = useState("");
  const [validFrom, setValidFrom] = useState("");
  const [validUntil, setValidUntil] = useState("");
  const [commercial, setCommercial] = useState(false);
  const [derivatives, setDerivatives] = useState(false);
  const [attribution, setAttribution] = useState(true);
  const [shareAlike, setShareAlike] = useState(false);
  const [notes, setNotes] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const isExplicit = license === "EXPLICIT_PERMISSION";
  const isShareAlike = license.endsWith("_SA");

  async function submit(event: FormEvent) {
    event.preventDefault();
    setSaving(true);
    setError(null);
    try {
      const source = await api<Source>(`/sources/${sourceId}/permissions`, {
        method: "POST",
        body: {
          status,
          license_type: license,
          permission_reference: reference || null,
          granted_by: grantedBy || null,
          valid_from: toIso(validFrom),
          valid_until: toIso(validUntil),
          allows_commercial_use: commercial,
          allows_derivatives: derivatives,
          requires_attribution: attribution,
          share_alike_accepted: isShareAlike && shareAlike,
          notes: notes || null,
        },
      });
      setReference("");
      setNotes("");
      onSaved(source);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setSaving(false);
    }
  }

  return (
    <form onSubmit={submit} className="grid gap-4 sm:grid-cols-2">
      <Field label="Status">
        <Select value={status} onChange={(e) => setStatus(e.target.value)}>
          {Object.entries(STATUS_LABELS).map(([value, label]) => (
            <option key={value} value={value}>
              {label}
            </option>
          ))}
        </Select>
      </Field>
      <Field label="Tipo de licença">
        <Select value={license} onChange={(e) => setLicense(e.target.value)}>
          {Object.entries(LICENSE_LABELS).map(([value, label]) => (
            <option key={value} value={value}>
              {label}
            </option>
          ))}
        </Select>
      </Field>
      <div className="sm:col-span-2">
        <Field
          label="Referência da permissão"
          hint="Link da licença, número do contrato, e-mail de autorização. Obrigatória para autorizar."
        >
          <Textarea rows={2} value={reference} onChange={(e) => setReference(e.target.value)} />
        </Field>
      </div>
      <Field label="Concedida por">
        <Input maxLength={200} value={grantedBy} onChange={(e) => setGrantedBy(e.target.value)} />
      </Field>
      <div className="hidden sm:block" />
      <Field label="Válida a partir de">
        <Input type="datetime-local" value={validFrom} onChange={(e) => setValidFrom(e.target.value)} />
      </Field>
      <Field label="Válida até">
        <Input type="datetime-local" value={validUntil} onChange={(e) => setValidUntil(e.target.value)} />
      </Field>

      {isExplicit && (
        <fieldset className="space-y-2 sm:col-span-2">
          <legend className="mb-1 text-sm font-medium">O que o titular autorizou</legend>
          <Check label="Criar cortes e adaptações" checked={derivatives} onChange={setDerivatives} />
          <Check label="Uso em canal monetizado" checked={commercial} onChange={setCommercial} />
          <Check label="Exige crédito ao titular" checked={attribution} onChange={setAttribution} />
        </fieldset>
      )}
      {isShareAlike && (
        <div className="sm:col-span-2">
          <Check
            label="Aceito publicar os cortes sob a mesma licença"
            checked={shareAlike}
            onChange={setShareAlike}
          />
        </div>
      )}

      <div className="sm:col-span-2">
        <Field label="Observações">
          <Textarea rows={2} value={notes} onChange={(e) => setNotes(e.target.value)} />
        </Field>
      </div>
      <div className="flex items-center gap-3 sm:col-span-2">
        <Button type="submit" disabled={saving}>
          {saving ? "Registrando…" : "Registrar permissão"}
        </Button>
        <ErrorMessage message={error} />
      </div>
    </form>
  );
}

function Check({
  label,
  checked,
  onChange,
}: {
  label: string;
  checked: boolean;
  onChange: (value: boolean) => void;
}) {
  return (
    <label className="flex items-center gap-2 text-sm">
      <input type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)} />
      {label}
    </label>
  );
}
