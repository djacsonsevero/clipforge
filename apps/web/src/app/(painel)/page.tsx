import { SystemStatusPanel } from "@/components/system-status-panel";
import { PageTitle } from "@/components/ui";

export default function StatusPage() {
  return (
    <div className="max-w-2xl">
      <PageTitle title="Status do sistema" />
      <SystemStatusPanel />
    </div>
  );
}
