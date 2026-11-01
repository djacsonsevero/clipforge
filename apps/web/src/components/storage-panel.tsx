"use client";

import { useEffect, useState } from "react";
import { Card, ErrorMessage } from "@/components/ui";
import { api, type StorageStatus } from "@/lib/api";
import { formatBytes } from "@/lib/labels";

export function StoragePanel() {
  const [storage, setStorage] = useState<StorageStatus | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api<StorageStatus>("/discovery/storage")
      .then(setStorage)
      .catch((err: Error) => setError(err.message));
  }, []);

  return (
    <Card title="Armazenamento">
      <ErrorMessage message={error} />
      {storage && (
        <>
          {storage.free_bytes < storage.min_free_bytes && (
            <p role="alert" className="mb-3 text-sm font-medium text-down">
              Pouco espaço livre: novos arquivos serão recusados.
            </p>
          )}
          <dl className="grid gap-x-6 gap-y-3 text-sm sm:grid-cols-2">
            <div>
              <dt className="text-muted">Livre</dt>
              <dd>
                {formatBytes(storage.free_bytes)} de {formatBytes(storage.total_bytes)}
              </dd>
            </div>
            <div>
              <dt className="text-muted">Originais</dt>
              <dd>
                {formatBytes(storage.original_bytes)} em {storage.original_count}{" "}
                {storage.original_count === 1 ? "arquivo" : "arquivos"}
              </dd>
            </div>
            <div>
              <dt className="text-muted">Áudios extraídos</dt>
              <dd>{formatBytes(storage.audio_bytes)}</dd>
            </div>
          </dl>
        </>
      )}
    </Card>
  );
}
