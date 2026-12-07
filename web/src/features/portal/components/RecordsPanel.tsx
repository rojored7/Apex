// S10-F3 · US-191 (Portal_Progreso.html, «Récords recientes»): GET /me/records por páginas. Un RM dice «Back Squat 1RM» con su carga; un récord de
// benchmark, su nombre con la marca y el nivel. «Actual» marca el mejor vigente con texto (los anteriores quedan como historia).
// DESIGN-GAP: «unidad: kg · cambiar» no existe (el api guarda cargas en gramos y no hay preferencia de unidad, S10-D46).
import { cx } from "../../../shared/ui/cx";
import { formatDate } from "../../../core/i18n/format";
import { formatLoadKg } from "../../../shared/data/score";
import { usePortalRecords } from "../api";
import { markText, scoreText } from "../markText";
import { recordsError } from "../portalErrors";
import type { MeRecordView } from "../schemas";
import { PagedPanel } from "./PagedPanel";
import styles from "./Progress.module.css";

const EMPTY = "—";

function recordTitle(record: MeRecordView): string {
  return record.kind === "rm"
    ? `${record.movement_name ?? EMPTY} 1RM`
    : (record.benchmark_name ?? EMPTY);
}

/** «85 kg» (RM) o la marca con su nivel («11:42 · RX»). */
function recordValue(record: MeRecordView): string {
  if (record.kind === "rm")
    return record.value_g === null ? EMPTY : formatLoadKg(record.value_g);
  const type = record.score_type ?? "none";
  return record.level === null
    ? scoreText(type, { ...record, level: "rx" })
    : markText(type, { ...record, level: record.level });
}

function RecordRow({ record }: { record: MeRecordView }) {
  return (
    <li className={styles.row}>
      <div className={styles.body}>
        <b className={styles.title}>{recordTitle(record)}</b>
        <span className={styles.meta}>
          {record.kind === "benchmark" ? (
            <span className={cx(styles.tag, styles.kind)}>benchmark</span>
          ) : null}
          {record.is_current ? (
            <span className={styles.tag}>Actual</span>
          ) : null}
        </span>
      </div>
      <div className={styles.side}>
        <b>{recordValue(record)}</b>
        <span className={styles.note}>{formatDate(record.achieved_on)}</span>
      </div>
    </li>
  );
}

export function RecordsPanel() {
  const query = usePortalRecords();
  return (
    <PagedPanel
      query={query}
      label="Mis récords"
      loadingText="Cargando tus récords…"
      toError={recordsError}
      emptyTitle="Aún no tienes récords"
      emptyNote="Cuando registres un resultado o tu coach anote una marca, tus mejores marcas aparecerán aquí."
      renderRow={(record) => <RecordRow key={record.id} record={record} />}
    />
  );
}
