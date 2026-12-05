"use client";

import { useSearchParams } from "next/navigation";
import { type FormEvent, useCallback, useEffect, useState } from "react";
import { useIsAdmin } from "@/components/session";
import {
  Button,
  Card,
  ErrorMessage,
  Field,
  Input,
  PageTitle,
  Select,
  Textarea,
} from "@/components/ui";
import { api, type ChannelProfile, type YouTubeStatus } from "@/lib/api";
import { EDITING_PRESET_LABELS } from "@/lib/labels";

const TEMPLATES = ["A", "B", "C", "D", "E"];

/** Uma entrada por linha: mais fácil de editar que listas separadas por vírgula. */
function toLines(items: string[]): string {
  return items.join("\n");
}

function fromLines(text: string): string[] {
  return text
    .split(/\r?\n/)
    .map((item) => item.trim())
    .filter(Boolean);
}

export default function ProfilesPage() {
  const isAdmin = useIsAdmin();
  const [profiles, setProfiles] = useState<ChannelProfile[]>([]);
  const [editing, setEditing] = useState<ChannelProfile | "new" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [youtube, setYoutube] = useState<YouTubeStatus | null>(null);
  const params = useSearchParams();
  const connected = params.get("youtube");
  const connectMessage = params.get("mensagem");

  const load = useCallback(() => {
    api<ChannelProfile[]>("/channel-profiles")
      .then(setProfiles)
      .catch((err: Error) => setError(err.message));
    api<YouTubeStatus>("/youtube/status")
      .then(setYoutube)
      .catch(() => setYoutube(null));
  }, []);

  async function connect(profileId: string) {
    setError(null);
    try {
      const { authorization_url } = await api<{ authorization_url: string }>("/youtube/connect", {
        method: "POST",
        body: { profile_id: profileId },
      });
      window.location.assign(authorization_url);
    } catch (err) {
      setError((err as Error).message);
    }
  }

  useEffect(load, [load]);

  return (
    <>
      <PageTitle
        title="Perfis de canal"
        action={
          isAdmin &&
          editing === null && <Button onClick={() => setEditing("new")}>Novo perfil</Button>
        }
      />
      <p className="mb-6 max-w-3xl text-sm text-muted">
        O perfil diz à IA para qual canal os cortes são escolhidos: nicho, público, tom e temas a
        evitar. Cada fonte pode usar um perfil; sem ele, vale o perfil padrão.
      </p>
      {connected === "conectado" && (
        <p className="mb-4 text-sm text-up">Canal do YouTube conectado.</p>
      )}
      {connected === "erro" && (
        <p className="mb-4 text-sm text-down">
          Não foi possível conectar o canal{connectMessage ? `: ${connectMessage}` : "."}
        </p>
      )}
      {youtube && !youtube.configured && (
        <p className="mb-4 text-sm text-muted">
          A publicação no YouTube ainda não está configurada: defina GOOGLE_OAUTH_CLIENT_ID,
          GOOGLE_OAUTH_CLIENT_SECRET, GOOGLE_OAUTH_REDIRECT_URI e TOKEN_ENCRYPTION_KEY no .env.
        </p>
      )}
      <ErrorMessage message={error} />

      {editing !== null && (
        <div className="mb-6">
          <Card title={editing === "new" ? "Novo perfil" : `Editar ${editing.name}`}>
            <ProfileForm
              profile={editing === "new" ? undefined : editing}
              onSaved={() => {
                setEditing(null);
                load();
              }}
              onCancel={() => setEditing(null)}
            />
          </Card>
        </div>
      )}

      <div className="space-y-4">
        {profiles.length === 0 && (
          <p className="text-sm text-muted">Nenhum perfil cadastrado ainda.</p>
        )}
        {profiles.map((profile) => (
          <Card key={profile.id}>
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div>
                <h2 className="font-medium">
                  {profile.name}
                  {profile.is_default && (
                    <span className="ml-2 rounded border border-border px-1.5 py-0.5 text-xs text-muted">
                      Padrão
                    </span>
                  )}
                </h2>
                <p className="text-sm">{profile.niche}</p>
              </div>
              {isAdmin && editing === null && (
                <Button variant="secondary" onClick={() => setEditing(profile)}>
                  Editar
                </Button>
              )}
            </div>
            <dl className="mt-3 grid gap-x-6 gap-y-2 text-sm sm:grid-cols-2">
              <Item label="Público" value={profile.audience} />
              <Item label="Tom" value={profile.tone} />
              <Item
                label="Edição e thumbnail"
                value={`${EDITING_PRESET_LABELS[profile.editing_preset] ?? profile.editing_preset} · modelo ${profile.thumbnail_template}`}
              />
              <Item label="Idioma" value={profile.language} />
              <Item label="Temas a evitar" value={profile.avoid_topics.join("; ")} />
              <Item label="Glossário" value={profile.glossary.join("; ")} />
              <Item label="Chamada para ação" value={profile.call_to_action} />
              <Item label="Horários de publicação" value={profile.posting_times.join(", ")} />
            </dl>
            <ChannelLink
              channel={youtube?.channels.find((item) => item.channel_profile_id === profile.id)}
              canConnect={isAdmin && Boolean(youtube?.configured)}
              onConnect={() => connect(profile.id)}
            />
          </Card>
        ))}
      </div>
    </>
  );
}

function ProfileForm({
  profile,
  onSaved,
  onCancel,
}: {
  profile?: ChannelProfile;
  onSaved: () => void;
  onCancel: () => void;
}) {
  const [name, setName] = useState(profile?.name ?? "");
  const [niche, setNiche] = useState(profile?.niche ?? "");
  const [audience, setAudience] = useState(profile?.audience ?? "");
  const [tone, setTone] = useState(profile?.tone ?? "");
  const [language, setLanguage] = useState(profile?.language ?? "pt-BR");
  const [preset, setPreset] = useState(profile?.editing_preset ?? "CLEAN");
  const [template, setTemplate] = useState(profile?.thumbnail_template ?? "A");
  const [avoid, setAvoid] = useState(toLines(profile?.avoid_topics ?? []));
  const [glossary, setGlossary] = useState(toLines(profile?.glossary ?? []));
  const [callToAction, setCallToAction] = useState(profile?.call_to_action ?? "");
  const [times, setTimes] = useState((profile?.posting_times ?? []).join(", "));
  const [isDefault, setIsDefault] = useState(profile?.is_default ?? false);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setSaving(true);
    setError(null);
    const body = {
      name,
      niche,
      audience: audience || null,
      tone: tone || null,
      language,
      editing_preset: preset,
      thumbnail_template: template,
      avoid_topics: fromLines(avoid),
      glossary: fromLines(glossary),
      call_to_action: callToAction || null,
      posting_times: times
        .split(",")
        .map((item) => item.trim())
        .filter(Boolean),
      is_default: isDefault,
    };
    try {
      await (profile
        ? api(`/channel-profiles/${profile.id}`, { method: "PUT", body })
        : api("/channel-profiles", { method: "POST", body }));
      onSaved();
    } catch (err) {
      setError((err as Error).message);
      setSaving(false);
    }
  }

  return (
    <form onSubmit={submit} className="grid gap-4 sm:grid-cols-2">
      <Field label="Nome">
        <Input required maxLength={120} value={name} onChange={(e) => setName(e.target.value)} />
      </Field>
      <Field label="Nicho" hint="Exemplo: pregações e testemunhos para jovens">
        <Input required maxLength={500} value={niche} onChange={(e) => setNiche(e.target.value)} />
      </Field>
      <Field label="Público">
        <Input maxLength={1000} value={audience} onChange={(e) => setAudience(e.target.value)} />
      </Field>
      <Field label="Tom" hint="Exemplo: acolhedor, direto, sem sensacionalismo">
        <Input maxLength={500} value={tone} onChange={(e) => setTone(e.target.value)} />
      </Field>
      <Field label="Idioma" hint="Exemplos: pt-BR, en, es">
        <Input required value={language} onChange={(e) => setLanguage(e.target.value)} />
      </Field>
      <Field label="Estilo de edição">
        <Select value={preset} onChange={(e) => setPreset(e.target.value)}>
          {Object.entries(EDITING_PRESET_LABELS).map(([value, label]) => (
            <option key={value} value={value}>
              {label}
            </option>
          ))}
        </Select>
      </Field>
      <Field label="Modelo de thumbnail">
        <Select value={template} onChange={(e) => setTemplate(e.target.value)}>
          {TEMPLATES.map((value) => (
            <option key={value} value={value}>
              {value}
            </option>
          ))}
        </Select>
      </Field>
      <Field label="Horários de publicação" hint="HH:MM separados por vírgula">
        <Input value={times} onChange={(e) => setTimes(e.target.value)} />
      </Field>
      <Field label="Temas a evitar" hint="Um por linha">
        <Textarea value={avoid} onChange={(e) => setAvoid(e.target.value)} />
      </Field>
      <Field label="Glossário" hint="Grafia correta de nomes e termos, um por linha">
        <Textarea value={glossary} onChange={(e) => setGlossary(e.target.value)} />
      </Field>
      <div className="sm:col-span-2">
        <Field label="Chamada para ação">
          <Input
            maxLength={300}
            value={callToAction}
            onChange={(e) => setCallToAction(e.target.value)}
          />
        </Field>
      </div>
      <label className="flex items-center gap-2 text-sm sm:col-span-2">
        <input type="checkbox" checked={isDefault} onChange={(e) => setIsDefault(e.target.checked)} />
        Perfil padrão para fontes sem perfil próprio
      </label>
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

function ChannelLink({
  channel,
  canConnect,
  onConnect,
}: {
  channel: YouTubeStatus["channels"][number] | undefined;
  canConnect: boolean;
  onConnect: () => void;
}) {
  return (
    <div className="mt-4 flex flex-wrap items-center gap-3 border-t border-border pt-3 text-sm">
      <span className="text-muted">Canal do YouTube:</span>
      {channel ? (
        <span className={channel.is_active ? "text-up" : "text-down"}>
          {channel.title}
          {!channel.is_active && " (autorização revogada: conecte de novo)"}
        </span>
      ) : (
        <span className="text-muted">nenhum conectado</span>
      )}
      {canConnect && (
        <Button variant="secondary" onClick={onConnect}>
          {channel ? "Reconectar" : "Conectar canal do YouTube"}
        </Button>
      )}
    </div>
  );
}

function Item({ label, value }: { label: string; value: string | null }) {
  return (
    <div>
      <dt className="text-muted">{label}</dt>
      <dd className="break-words">{value || "—"}</dd>
    </div>
  );
}
