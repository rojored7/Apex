// S10-F3 · US-191 (Portal_Progreso.html): las cuatro pestañas de «Mi progreso» en la URL (`?tab=records|rms|benchmarks|metrics`, «Récords» por omisión).
// Cada pestaña monta solo lo suyo al abrirse: Medidas (datos de salud en claro) no se pide hasta que el socio la abre.
import { Tabs, type TabItem } from "../../../shared/ui/Tabs";
import { BenchmarksPanel } from "./BenchmarksPanel";
import { MetricsPanel } from "./MetricsPanel";
import { RecordsPanel } from "./RecordsPanel";
import { RmsPanel } from "./RmsPanel";

export const PROGRESS_TABS: readonly TabItem[] = [
  { id: "records", label: "Récords" },
  { id: "rms", label: "RMs" },
  { id: "benchmarks", label: "Benchmarks" },
  { id: "metrics", label: "Medidas" },
];

function Panel({ tab }: { tab: string }) {
  switch (tab) {
    case "rms":
      return <RmsPanel />;
    case "benchmarks":
      return <BenchmarksPanel />;
    case "metrics":
      return <MetricsPanel />;
    default:
      return <RecordsPanel />;
  }
}

export function ProgressTabs() {
  return (
    <Tabs label="Mi progreso" variant="pills" tabs={[...PROGRESS_TABS]}>
      {(active) => <Panel tab={active} />}
    </Tabs>
  );
}
