// S10-F3 · US-191 (Portal_Progreso.html, «RMs»): GET /me/rms por páginas, el RM vigente de cada movimiento con su carga y su fecha.
// DESIGN-GAP: la línea de «1RM en el tiempo» del diseño no tiene datos: `/me/rms` solo trae el vigente y el portal no ofrece la serie de un
// movimiento (S10-D46); la gráfica por serie sí existe en Benchmarks.
import { formatDate } from "../../../core/i18n/format";
import { formatLoadKg } from "../../../shared/data/score";
import { usePortalRms } from "../api";
import { rmsError } from "../portalErrors";
import type { MeRmView } from "../schemas";
import { PagedPanel } from "./PagedPanel";
import styles from "./Progress.module.css";

function RmRow({ rm }: { rm: MeRmView }) {
  return (
    <li className={styles.row}>
      <b className={styles.title}>{rm.movement_name ?? "—"}</b>
      <div className={styles.side}>
        <b>{formatLoadKg(rm.value_g)}</b>
        <span className={styles.note}>{formatDate(rm.achieved_on)}</span>
      </div>
    </li>
  );
}

export function RmsPanel() {
  const query = usePortalRms();
  return (
    <PagedPanel
      query={query}
      label="Mis RMs"
      loadingText="Cargando tus RMs…"
      toError={rmsError}
      emptyTitle="Aún no tienes RMs"
      emptyNote="Tu RM de cada movimiento aparece cuando tu coach lo anota o lo marcas en un WOD de carga."
      renderRow={(rm) => <RmRow key={rm.record_id} rm={rm} />}
    />
  );
}
