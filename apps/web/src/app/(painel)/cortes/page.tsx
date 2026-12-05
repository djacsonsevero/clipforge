"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { JobProgress } from "@/components/job-progress";
import { useIsAdmin } from "@/components/session";
import {
  Button,
  Card,
  ErrorMessage,
  Field,
  Input,
  PageTitle,
  Select,
  StatusText,
  Textarea,
} from "@/components/ui";
import { api, type Clip } from "@/lib/api";
import {
  CLIP_STATUS_LABELS,
  formatBytes,
  formatClock,
  formatDateTime,
  PRIVACY_LABELS,
  PUBLICATION_STATUS_LABELS,
} from "@/lib/labels";

const POLL_ACTIVE_MS = 5_000;

export default function ClipsPage() {
  const [clips, setClips] = useState<Clip[] | null>(null);
  const [status, setStatus] = useState("");
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    const params = new URLSearchParams({ limit: "100" });
    if (status) params.set("status", status);
    try {
      setClips(await api<Clip[]>(`/clips?${params}`));
      setError(null);
    } catch (err) {
      setError((err as Error).message);
    }
  }, [status]);

  const rendering = clips?.some((clip) => clip.status === "EDITING") ?? false;

  useEffect(() => {
    load();
  }, [load]);

  useEffect(() => {
    if (!rendering) return;
    const timer = setInterval(load, POLL_ACTIVE_MS);
    return () => clearInterval(timer);
  }, [rendering, load]);

  return (
    <>
      <PageTitle title="Cortes" />
      <p className="mb-6 max-w-3xl text-sm text-muted">
        Vídeos finais, em 1920×1080, com abertura, crédito ao programa original, encerramento e
        áudio em -14 LUFS. Silêncios longos são encurtados e os capítulos já vêm no tempo do vídeo
        final. Para gerar um, use <strong>Gerar vídeo</strong> num corte sugerido, no detalhe do
        vídeo.
      </p>
      <div className="mb-4 max-w-xs">
        <Field label="Situação">
          <Select value={status} onChange={(e) => setStatus(e.target.value)}>
            <option value="">Todas</option>
            {Object.entries(CLIP_STATUS_LABELS).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </Select>
        </Field>
      </div>
      <ErrorMessage message={error} />
      {clips?.length === 0 && (
        <p className="rounded-lg border border-border bg-surface p-8 text-center text-sm text-muted">
          Nenhum corte gerado ainda.
        </p>
      )}
      <div className="space-y-6">
        {clips?.map((clip) => (
          <ClipCard key={clip.id} clip={clip} onChanged={load} />
        ))}
      </div>
    </>
  );
}

function ClipCard({ clip, onChanged }: { clip: Clip; onChanged: () => void }) {
  const [copied, setCopied] = useState(false);
  const qc = clip.qc_report;
  const job = clip.last_job;

  async function copyChapters() {
    await navigator.clipboard.writeText(clip.chapters_text);
    setCopied(true);
    setTimeout(() => setCopied(false), 2_000);
  }

  return (
    <section id={clip.id} className="scroll-mt-6">
      <Card>
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <h2 className="font-medium">{clip.title}</h2>
          <StatusText status={clip.status} label={CLIP_STATUS_LABELS[clip.status] ?? clip.status} />
        </div>
        <p className="mt-1 text-sm text-muted">
          De{" "}
          <Link href={`/videos/${clip.source_video_id}`} className="underline">
            {clip.video_title ?? "vídeo de origem"}
          </Link>{" "}
          · versão {clip.version} · atualizado {formatDateTime(clip.updated_at)}
        </p>

        {clip.status === "EDITING" && job && (
          <div className="mt-4 max-w-sm text-sm">
            <JobProgress job={job} />
          </div>
        )}
        {clip.rejection_reason && (
          <p className="mt-3 text-sm text-down">{clip.rejection_reason}</p>
        )}
        {clip.reviewed_at && (
          <p className="mt-1 text-sm text-muted">Revisado em {formatDateTime(clip.reviewed_at)}</p>
        )}

        {clip.has_thumbnail && (
          <div className="mt-4">
            <p className="mb-2 text-sm text-muted">Capa (1280×720)</p>
            <img
              src={`/api/v1/clips/${clip.id}/thumbnail.jpg?v=${clip.version}`}
              alt={`Capa: ${clip.thumbnail_text ?? clip.title}`}
              className="w-full max-w-md rounded-md border border-border"
            />
          </div>
        )}

        {clip.has_file && (
          <>
            <video
              controls
              preload="metadata"
              src={`/api/v1/clips/${clip.id}/video`}
              className="mt-4 w-full rounded-md bg-black"
            >
              {clip.has_captions && (
                <track
                  kind="subtitles"
                  srcLang="pt"
                  label="Português"
                  src={`/api/v1/clips/${clip.id}/captions.vtt`}
                  default
                />
              )}
            </video>
            <dl className="mt-3 grid gap-x-6 gap-y-2 text-sm sm:grid-cols-4">
              <Item
                label="Duração"
                value={clip.duration_ms === null ? "—" : formatClock(clip.duration_ms / 1000)}
              />
              <Item
                label="Tamanho"
                value={clip.size_bytes === null ? "—" : formatBytes(clip.size_bytes)}
              />
              <Item
                label="Loudness"
                value={
                  qc?.integrated_lufs == null ? "—" : `${qc.integrated_lufs.toFixed(1)} LUFS`
                }
              />
              <Item
                label="Checagem técnica"
                value={qc ? (qc.passed ? "Aprovada" : "Reprovada") : "—"}
              />
            </dl>
            {qc && qc.problems.length > 0 && (
              <ul className="mt-2 list-disc pl-5 text-sm text-down">
                {qc.problems.map((problem) => (
                  <li key={problem}>{problem}</li>
                ))}
              </ul>
            )}
            <div className="mt-3 flex flex-wrap gap-3">
              <a
                href={`/api/v1/clips/${clip.id}/video?download=true`}
                className="rounded-md border border-border px-3 py-2 text-sm font-medium"
              >
                Baixar MP4
              </a>
              {clip.has_thumbnail && (
                <a
                  href={`/api/v1/clips/${clip.id}/thumbnail.jpg?download=true`}
                  className="rounded-md border border-border px-3 py-2 text-sm font-medium"
                >
                  Baixar capa
                </a>
              )}
              {clip.has_captions && (
                <a
                  href={`/api/v1/clips/${clip.id}/captions.srt?download=true`}
                  className="rounded-md border border-border px-3 py-2 text-sm font-medium"
                >
                  Baixar legenda (SRT)
                </a>
              )}
            </div>
          </>
        )}

        {clip.authenticity && (
          <div className="mt-4 text-sm">
            <p>
              <span className="text-muted">Autenticidade em relação aos cortes recentes: </span>
              <span className={clip.authenticity.score >= 70 ? "text-up" : "text-down"}>
                {clip.authenticity.score}/100
              </span>
              <span className="text-muted"> ({clip.authenticity.compared} comparados)</span>
            </p>
            {clip.authenticity.warnings.length > 0 && (
              <ul className="mt-1 list-disc pl-5 text-down">
                {clip.authenticity.warnings.map((warning) => (
                  <li key={warning}>{warning}</li>
                ))}
              </ul>
            )}
          </div>
        )}

        {clip.title_options.length > 0 && (
          <div className="mt-4">
            <p className="text-sm text-muted">Opções de título</p>
            <ol className="mt-1 list-decimal space-y-1 pl-5 text-sm">
              {clip.title_options.map((title) => (
                <li key={title}>{title}</li>
              ))}
            </ol>
          </div>
        )}

        {clip.description && <CopyBlock label="Descrição para o YouTube" text={clip.description} />}

        {clip.chapters.length > 0 && (
          <div className="mt-4">
            <div className="flex items-center justify-between gap-3">
              <p className="text-sm text-muted">Capítulos para a descrição do YouTube</p>
              <Button variant="secondary" onClick={copyChapters}>
                {copied ? "Copiado" : "Copiar"}
              </Button>
            </div>
            <pre className="mt-2 whitespace-pre-wrap rounded-md border border-border p-3 text-sm">
              {clip.chapters_text}
            </pre>
          </div>
        )}
        {clip.publication && <PublicationInfo clip={clip} />}
        {clip.status === "READY_FOR_REVIEW" && <ReviewForm clip={clip} onDone={onChanged} />}
        {clip.status === "APPROVED" && <PublishForm clip={clip} onDone={onChanged} />}
        {["READY_FOR_REVIEW", "REJECTED", "FAILED"].includes(clip.status) && (
          <Regenerate clip={clip} onDone={onChanged} />
        )}
      </Card>
    </section>
  );
}

function ReviewForm({ clip, onDone }: { clip: Clip; onDone: () => void }) {
  const options = clip.title_options.length > 0 ? clip.title_options : [clip.title];
  const [title, setTitle] = useState(options[0]);
  const [description, setDescription] = useState(clip.description ?? "");
  const [synthetic, setSynthetic] = useState(false);
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function send(path: string, body: unknown) {
    setBusy(true);
    setError(null);
    try {
      await api(`/clips/${clip.id}/${path}`, { method: "POST", body });
      onDone();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="mt-6 space-y-4 border-t border-border pt-5">
      <h3 className="font-medium">Revisão</h3>
      <fieldset className="space-y-2 text-sm">
        <legend className="mb-1 text-muted">Título</legend>
        {options.map((option) => (
          <label key={option} className="flex items-start gap-2">
            <input
              type="radio"
              name={`titulo-${clip.id}`}
              checked={title === option}
              onChange={() => setTitle(option)}
              className="mt-1"
            />
            {option}
          </label>
        ))}
        <Input
          aria-label="Título final"
          maxLength={100}
          value={title}
          onChange={(e) => setTitle(e.target.value)}
        />
        <span className="block text-xs text-muted">{title.length}/100</span>
      </fieldset>
      <Field label="Descrição" hint={`${description.length}/5000`}>
        <Textarea
          rows={10}
          maxLength={5000}
          value={description}
          onChange={(e) => setDescription(e.target.value)}
        />
      </Field>
      <label className="flex items-start gap-2 text-sm">
        <input
          type="checkbox"
          checked={synthetic}
          onChange={(e) => setSynthetic(e.target.checked)}
          className="mt-1"
        />
        O vídeo tem mídia sintética realista (pessoa, voz ou cena gerada por IA que pareça real).
        Será declarado no upload.
      </label>
      <div className="flex flex-wrap items-center gap-3">
        <Button
          disabled={busy || !title.trim() || !description.trim()}
          onClick={() =>
            send("approve", { title, description, contains_synthetic_media: synthetic })
          }
        >
          Aprovar
        </Button>
      </div>
      <div className="flex flex-wrap items-end gap-3">
        <div className="min-w-64 flex-1">
          <Field label="Motivo da rejeição">
            <Input value={reason} maxLength={1000} onChange={(e) => setReason(e.target.value)} />
          </Field>
        </div>
        <Button
          variant="danger"
          disabled={busy || !reason.trim()}
          onClick={() => send("reject", { reason })}
        >
          Rejeitar
        </Button>
      </div>
      <ErrorMessage message={error} />
    </div>
  );
}

function PublicationInfo({ clip }: { clip: Clip }) {
  const publication = clip.publication;
  if (!publication) return null;
  return (
    <div className="mt-4 text-sm">
      <p>
        <span className="text-muted">YouTube: </span>
        {PUBLICATION_STATUS_LABELS[publication.status] ?? publication.status}
        {publication.privacy_status &&
          ` · ${PRIVACY_LABELS[publication.privacy_status] ?? publication.privacy_status}`}
        {publication.publish_at && ` · agendado para ${formatDateTime(publication.publish_at)}`}
      </p>
      {publication.url && (
        <a href={publication.url} target="_blank" rel="noreferrer" className="underline">
          Abrir no YouTube
        </a>
      )}
      {publication.error_message && <p className="text-down">{publication.error_message}</p>}
    </div>
  );
}

function PublishForm({ clip, onDone }: { clip: Clip; onDone: () => void }) {
  const isAdmin = useIsAdmin();
  const [privacy, setPrivacy] = useState("public");
  const [when, setWhen] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  if (!isAdmin) return null;

  async function publish() {
    setBusy(true);
    setError(null);
    try {
      await api(`/clips/${clip.id}/publish`, {
        method: "POST",
        body: { privacy, publish_at: when ? new Date(when).toISOString() : null },
      });
      onDone();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="mt-6 space-y-3 border-t border-border pt-5">
      <h3 className="font-medium">Publicar no YouTube</h3>
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Visibilidade" hint="Com agendamento, o vídeo sobe privado e abre no horário.">
          <Select value={privacy} onChange={(e) => setPrivacy(e.target.value)} disabled={!!when}>
            {Object.entries(PRIVACY_LABELS).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </Select>
        </Field>
        <Field label="Agendar para (opcional)" hint="Horário local; em branco, publica ao terminar o envio.">
          <Input type="datetime-local" value={when} onChange={(e) => setWhen(e.target.value)} />
        </Field>
      </div>
      <Button onClick={publish} disabled={busy}>
        {when ? "Agendar publicação" : "Publicar"}
      </Button>
      <ErrorMessage message={error} />
    </div>
  );
}

function Regenerate({ clip, onDone }: { clip: Clip; onDone: () => void }) {
  const isAdmin = useIsAdmin();
  const [error, setError] = useState<string | null>(null);
  if (!isAdmin) return null;

  async function regenerate() {
    setError(null);
    try {
      await api(`/discovery/candidates/${clip.candidate_id}/render`, { method: "POST" });
      onDone();
    } catch (err) {
      setError((err as Error).message);
    }
  }

  return (
    <div className="mt-4 flex flex-wrap items-center gap-3">
      <Button variant="secondary" onClick={regenerate}>
        Gerar de novo
      </Button>
      <ErrorMessage message={error} />
    </div>
  );
}

function CopyBlock({ label, text }: { label: string; text: string }) {
  const [copied, setCopied] = useState(false);

  async function copy() {
    await navigator.clipboard.writeText(text);
    setCopied(true);
    setTimeout(() => setCopied(false), 2_000);
  }

  return (
    <div className="mt-4">
      <div className="flex items-center justify-between gap-3">
        <p className="text-sm text-muted">{label}</p>
        <Button variant="secondary" onClick={copy}>
          {copied ? "Copiado" : "Copiar"}
        </Button>
      </div>
      <pre className="mt-2 max-h-72 overflow-auto whitespace-pre-wrap rounded-md border border-border p-3 text-sm">
        {text}
      </pre>
    </div>
  );
}

function Item({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <dt className="text-muted">{label}</dt>
      <dd>{value}</dd>
    </div>
  );
}
