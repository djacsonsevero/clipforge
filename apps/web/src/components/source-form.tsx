"use client";

import { type FormEvent, useEffect, useState } from "react";
import { Button, ErrorMessage, Field, Input, Select, Textarea } from "@/components/ui";
import { api, type ChannelProfile, type Source } from "@/lib/api";
import { CATEGORY_LABELS } from "@/lib/labels";

export function SourceForm({
  source,
  onSaved,
  onCancel,
}: {
  source?: Source;
  onSaved: (saved: Source) => void;
  onCancel: () => void;
}) {
  const [name, setName] = useState(source?.name ?? "");
  const [url, setUrl] = useState(source?.url ?? "");
  const [channelName, setChannelName] = useState(source?.channel_name ?? "");
  const [category, setCategory] = useState(source?.category ?? "RELIGION");
  const [language, setLanguage] = useState(source?.language ?? "pt-BR");
  const [interval, setInterval] = useState(source?.poll_interval_minutes ?? 360);
  const [notes, setNotes] = useState(source?.notes ?? "");
  const [profileId, setProfileId] = useState(source?.channel_profile_id ?? "");
  const [profiles, setProfiles] = useState<ChannelProfile[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    api<ChannelProfile[]>("/channel-profiles")
      .then(setProfiles)
      .catch(() => setProfiles([]));
  }, []);

  const fallback = profiles.find((profile) => profile.is_default);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setSaving(true);
    setError(null);
    const body = {
      name,
      url,
      channel_name: channelName || null,
      category,
      language,
      poll_interval_minutes: interval,
      notes: notes || null,
      channel_profile_id: profileId || null,
    };
    try {
      const saved = await (source
        ? api<Source>(`/sources/${source.id}`, { method: "PUT", body })
        : api<Source>("/sources", { method: "POST", body }));
      onSaved(saved);
    } catch (err) {
      setError((err as Error).message);
      setSaving(false);
    }
  }

  return (
    <form onSubmit={submit} className="grid gap-4 sm:grid-cols-2">
      <Field label="Nome">
        <Input required maxLength={200} value={name} onChange={(e) => setName(e.target.value)} />
      </Field>
      <Field label="URL">
        <Input type="url" required value={url} onChange={(e) => setUrl(e.target.value)} />
      </Field>
      <Field label="Canal">
        <Input maxLength={200} value={channelName} onChange={(e) => setChannelName(e.target.value)} />
      </Field>
      <Field label="Categoria">
        <Select value={category} onChange={(e) => setCategory(e.target.value)}>
          {Object.entries(CATEGORY_LABELS).map(([value, label]) => (
            <option key={value} value={value}>
              {label}
            </option>
          ))}
        </Select>
      </Field>
      <Field label="Idioma" hint="Exemplos: pt-BR, en, es">
        <Input required value={language} onChange={(e) => setLanguage(e.target.value)} />
      </Field>
      <Field label="Frequência de consulta (minutos)" hint="De 15 a 10080 (7 dias)">
        <Input
          type="number"
          required
          min={15}
          max={10080}
          value={interval}
          onChange={(e) => setInterval(Number(e.target.value))}
        />
      </Field>
      <Field
        label="Perfil de canal"
        hint="Guia a IA na escolha dos cortes. Em branco, vale o perfil padrão."
      >
        <Select value={profileId} onChange={(e) => setProfileId(e.target.value)}>
          <option value="">{fallback ? `Padrão (${fallback.name})` : "Nenhum"}</option>
          {profiles.map((profile) => (
            <option key={profile.id} value={profile.id}>
              {profile.name}
            </option>
          ))}
        </Select>
      </Field>
      <div className="sm:col-span-2">
        <Field label="Observações">
          <Textarea value={notes} onChange={(e) => setNotes(e.target.value)} />
        </Field>
      </div>
      <div className="flex items-center gap-3 sm:col-span-2">
        <Button type="submit" disabled={saving}>
          {saving ? "Salvando…" : "Salvar"}
        </Button>
        <Button variant="secondary" onClick={onCancel}>
          Cancelar
        </Button>
        <ErrorMessage message={error} />
      </div>
    </form>
  );
}
