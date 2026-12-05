"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { type FormEvent, useCallback, useEffect, useState } from "react";
import { CandidatesPanel } from "@/components/candidates-panel";
import { JobProgress } from "@/components/job-progress";
import { useIsAdmin } from "@/components/session";
import { Button, Card, ErrorMessage, Field, Input, PageTitle, StatusText } from "@/components/ui";
import {
  api,
  type Asset,
  type Candidates,
  type Job,
  type Transcript,
  uploadFile,
  type Video,
} from "@/lib/api";
import {
  DENIAL_LABELS,
  formatBytes,
  formatDateTime,
  formatDuration,
  formatTimestamp,
  JOB_SKIP_LABELS,
  JOB_STATUS_LABELS,
  JOB_TYPE_LABELS,
  LICENSE_LABELS,
  VIDEO_STATUS_LABELS,
} from "@/lib/labels";

const POLL_INTERVAL_MS = 5_000;
const IN_PROGRESS = new Set(["DOWNLOADING", "DOWNLOADED", "TRANSCRIBING", "ANALYZING"]);
// Estados em que o vídeo já tem transcrição e pode ter cortes sugeridos.
const TRANSCRIBED = new Set(["TRANSCRIBED", "ANALYZING", "CANDIDATES_FOUND"]);
const LOW_CONFIDENCE = 0.5;
const ACCEPTED_FILES = ".mp4,.mov,.m4v,.mkv,.webm,.avi,.mp3,.wav,.m4a,.flac,.ogg,.aac";

export default function VideoDetailPage() {
  const { id } = useParams<{ id: string }>();
  const isAdmin = useIsAdmin();
  const [video, setVideo] = useState<Video | null>(null);
  const [assets, setAssets] = useState<Asset[]>([]);
  const [job, setJob] = useState<Job | null>(null);
  const [transcript, setTranscript] = useState<Transcript | null>(null);
  const [candidates, setCandidates] = useState<Candidates | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const [loaded, files, jobs] = await Promise.all([
        api<Video>(`/discovery/videos/${id}`),
        api<Asset[]>(`/discovery/videos/${id}/assets`),
        api<{ items: Job[] }>(`/jobs?entity_id=${id}&limit=1`),
      ]);
      setVideo(loaded);
      setAssets(files);
      setJob(jobs.items[0] ?? null);
      if (TRANSCRIBED.has(loaded.processing_status)) {
        const [text, cuts] = await Promise.all([
          api<Transcript>(`/discovery/videos/${id}/transcript?limit=500`),
          api<Candidates>(`/discovery/videos/${id}/candidates`),
        ]);
        setTranscript(text);
        setCandidates(cuts);
      }
    } catch (err) {
      setError((err as Error).message);
    }
  }, [id]);

  const inProgress = video !== null && IN_PROGRESS.has(video.processing_status);

  useEffect(() => {
    load();
  }, [load]);

  useEffect(() => {
    if (!inProgress) return;
    const timer = setInterval(load, POLL_INTERVAL_MS);
    return () => clearInterval(timer);
  }, [inProgress, load]);

  async function retry() {
    setError(null);
    try {
      await api(`/discovery/videos/${id}/retry`, { method: "POST" });
      await load();
    } catch (err) {
      setError((err as Error).message);
    }
  }

  async function analyze() {
    setError(null);
    try {
      await api(`/discovery/videos/${id}/analyze`, { method: "POST" });
      await load();
    } catch (err) {
      setError((err as Error).message);
    }
  }

  if (!video) {
    return error ? <ErrorMessage message={error} /> : <p className="text-sm text-muted">Carregando…</p>;
  }

  const { decision } = video;
  const isFailed = video.processing_status === "FAILED";
  const canReceive = isAdmin && video.processing_status === "AWAITING_ASSET" && decision.allowed;

  return (
    <>
      <p className="mb-2 text-sm">
        <Link href="/videos" className="text-muted underline">
          Vídeos
        </Link>
      </p>
      <PageTitle title={video.title ?? video.source_video_id} />
      <ErrorMessage message={error} />

      <div className="space-y-6">
        <Card title="Situação">
          <p>
            <StatusText
              status={video.processing_status}
              label={VIDEO_STATUS_LABELS[video.processing_status]}
            />
            {" · "}
            <span className={decision.allowed ? "text-up" : "text-down"}>
              {decision.allowed ? "Uso liberado" : "Uso bloqueado"}
            </span>
          </p>
          {decision.reason && (
            <p className="mt-1 text-sm text-muted">{DENIAL_LABELS[decision.reason]}</p>
          )}
          {video.processing_status === "REJECTED" &&
            video.rejection_reason &&
            video.rejection_reason !== decision.reason && (
              <p className="mt-1 text-sm text-muted">
                {DENIAL_LABELS[video.rejection_reason] ?? video.rejection_reason}
              </p>
            )}
          {job && (
            <p className="mt-2 text-sm text-muted">
              {JOB_TYPE_LABELS[job.job_type] ?? job.job_type}:{" "}
              {JOB_STATUS_LABELS[job.status] ?? job.status}
              {job.error_message && ` — ${job.error_message}`}
              {job.status === "SKIPPED" && job.error_type &&
                ` — ${JOB_SKIP_LABELS[job.error_type] ?? job.error_type}`}
            </p>
          )}
          {job && ["QUEUED", "RUNNING", "RETRYING"].includes(job.status) && (
            <div className="mt-2 max-w-sm text-sm">
              <JobProgress job={job} />
            </div>
          )}
          {inProgress && (
            <p className="mt-2 text-sm text-muted">
              Processando. Vídeos longos podem levar horas na CPU, e esta página se atualiza sozinha.
            </p>
          )}
          {isFailed && isAdmin && (
            <div className="mt-3">
              <Button variant="secondary" onClick={retry}>
                Tentar de novo
              </Button>
            </div>
          )}
          <dl className="mt-4 grid gap-x-6 gap-y-3 text-sm sm:grid-cols-2">
            <Item label="Licença" value={LICENSE_LABELS[video.license_type]} />
            <Item label="Duração" value={formatDuration(video.duration_seconds)} />
            <Item label="Canal" value={video.source_channel ?? "—"} />
            <Item label="Origem" value={video.source_url} />
            <Item
              label="Views"
              value={video.view_count === null ? "—" : video.view_count.toLocaleString("pt-BR")}
            />
            <Item
              label="Audiência em relação ao canal"
              value={
                video.outlier_ratio === null
                  ? "Ainda sem comparação"
                  : `${video.outlier_ratio.toLocaleString("pt-BR")}× a mediana`
              }
            />
          </dl>
        </Card>

        {canReceive && <ReceiveFile videoId={id} onDone={load} />}

        {TRANSCRIBED.has(video.processing_status) && (
          <CandidatesPanel
            candidates={candidates}
            canAnalyze={
              isAdmin &&
              decision.allowed &&
              ["TRANSCRIBED", "CANDIDATES_FOUND"].includes(video.processing_status)
            }
            canRender={isAdmin && decision.allowed && assets.some((item) => item.kind === "original")}
            analyzing={video.processing_status === "ANALYZING"}
            onAnalyze={analyze}
          />
        )}

        {assets.length > 0 && (
          <Card title="Arquivos">
            <ul className="divide-y divide-border text-sm">
              {assets.map((asset) => (
                <li key={asset.id} className="py-3 first:pt-0 last:pb-0">
                  <span className="font-medium">
                    {asset.kind === "original" ? "Original" : "Áudio extraído"}
                  </span>
                  {" · "}
                  {formatBytes(asset.size_bytes)}
                  {asset.codec && ` · ${asset.codec}`}
                  {asset.width && ` · ${asset.width}×${asset.height}`}
                  {asset.duration_seconds !== null && ` · ${formatDuration(asset.duration_seconds)}`}
                  {asset.kind === "original" && asset.acquired_from && (
                    <span className="block break-words text-xs text-muted">
                      Origem: {asset.acquired_from}
                    </span>
                  )}
                  <span className="block break-all font-mono text-xs text-muted">
                    SHA-256 {asset.sha256}
                  </span>
                </li>
              ))}
            </ul>
          </Card>
        )}

        {transcript && (
          <Card title="Transcrição">
            <p className="mb-4 text-sm text-muted">
              {transcript.total_segments} trechos · idioma {transcript.language} · modelo{" "}
              {transcript.model} · confiança média{" "}
              {transcript.avg_confidence === null
                ? "—"
                : `${Math.round(transcript.avg_confidence * 100)}%`}{" "}
              · processada em {formatDuration(transcript.processing_seconds)} ·{" "}
              {formatDateTime(transcript.created_at)}
            </p>
            <ol className="space-y-2 text-sm">
              {transcript.segments.map((segment) => (
                <li key={segment.seq} className="grid grid-cols-[6rem_1fr] gap-3">
                  <span className="font-mono text-xs leading-5 text-muted">
                    {formatTimestamp(segment.start_ms)}
                  </span>
                  <span
                    className={
                      segment.confidence !== null && segment.confidence < LOW_CONFIDENCE
                        ? "text-muted"
                        : undefined
                    }
                    title={
                      segment.confidence === null
                        ? undefined
                        : `Confiança ${Math.round(segment.confidence * 100)}%`
                    }
                  >
                    {segment.text}
                  </span>
                </li>
              ))}
            </ol>
            {transcript.total_segments > transcript.segments.length && (
              <p className="mt-4 text-xs text-muted">
                Exibindo os primeiros {transcript.segments.length} trechos.
              </p>
            )}
          </Card>
        )}
      </div>
    </>
  );
}

function ReceiveFile({ videoId, onDone }: { videoId: string; onDone: () => void }) {
  const [file, setFile] = useState<File | null>(null);
  const [url, setUrl] = useState("");
  const [progress, setProgress] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function upload(event: FormEvent) {
    event.preventDefault();
    if (!file) return;
    setError(null);
    setProgress(0);
    try {
      await uploadFile(`/discovery/videos/${videoId}/asset`, file, setProgress);
      onDone();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setProgress(null);
    }
  }

  async function fetchFromUrl(event: FormEvent) {
    event.preventDefault();
    setError(null);
    try {
      await api(`/discovery/videos/${videoId}/asset-url`, { method: "POST", body: { url } });
      onDone();
    } catch (err) {
      setError((err as Error).message);
    }
  }

  return (
    <Card title="Enviar o arquivo">
      <p className="mb-4 text-sm text-muted">
        Use somente arquivos recebidos do titular ou de um acervo que permita o download. O YouTube
        não permite baixar vídeos, nem com licença Creative Commons.
      </p>
      <form onSubmit={upload} className="space-y-3">
        <Field label="Arquivo de vídeo ou áudio">
          <Input
            type="file"
            accept={ACCEPTED_FILES}
            onChange={(e) => setFile(e.target.files?.[0] ?? null)}
          />
        </Field>
        <Button type="submit" disabled={!file || progress !== null}>
          {progress === null ? "Enviar arquivo" : `Enviando… ${progress}%`}
        </Button>
      </form>
      <form onSubmit={fetchFromUrl} className="mt-6 space-y-3 border-t border-border pt-5">
        <Field label="Ou link direto para o arquivo" hint="Link fornecido pelo titular ou por um acervo aberto.">
          <Input type="url" value={url} onChange={(e) => setUrl(e.target.value)} />
        </Field>
        <Button type="submit" variant="secondary" disabled={!url}>
          Baixar do link
        </Button>
      </form>
      <div className="mt-3">
        <ErrorMessage message={error} />
      </div>
    </Card>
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
