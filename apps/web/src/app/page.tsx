import { SystemStatusPanel } from "@/components/system-status-panel";

export default function HomePage() {
  return (
    <main className="mx-auto w-full max-w-2xl px-6 py-16">
      <h1 className="text-3xl font-semibold tracking-tight">ClipForge</h1>
      <p className="mt-2 text-muted">
        Linha de produção de cortes com origem e autorização rastreadas.
      </p>
      <SystemStatusPanel />
    </main>
  );
}
