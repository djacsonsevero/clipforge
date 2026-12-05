import { AiSpendPanel } from "@/components/ai-spend-panel";
import { StoragePanel } from "@/components/storage-panel";
import { SystemStatusPanel } from "@/components/system-status-panel";
import { PageTitle } from "@/components/ui";

export default function StatusPage() {
  return (
    <div className="max-w-2xl">
      <PageTitle title="Status do sistema" />
      <SystemStatusPanel />
      <div className="mt-6">
        <StoragePanel />
      </div>
      <div className="mt-6">
        <AiSpendPanel />
      </div>
    </div>
  );
}
