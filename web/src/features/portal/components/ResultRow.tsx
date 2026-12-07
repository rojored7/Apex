// S10-F2 · US-189 (Portal_WODs.html, «Mi historial»): una fila de mis resultados. Título del WOD, fecha y tipo de marca, la marca con su nivel
// y el estado. Un envío descartado dice por qué, con el texto de la lista cerrada (S10-D34).
// DESIGN-GAP: el diseño marca «PR» y «Benchmark» en la fila; MeResultRow no trae ni el récord ni el benchmark. «Pedir corrección» no tiene ruta en el api.
import { formatDate } from "../../../core/i18n/format";
import { isScoreKind, SCORE_TYPE_LABELS } from "../../../shared/data/score";
import { markText } from "../markText";
import { REJECT_REASON_TEXT } from "../portalErrors";
import type { MeResultView } from "../schemas";
import { ResultState } from "./ResultState";
import styles from "./ResultRow.module.css";

export function ResultRow({ result }: { result: MeResultView }) {
  const type = isScoreKind(result.score_type) ? SCORE_TYPE_LABELS[result.score_type] : "";
  return (
    <li className={styles.row}>
      <div className={styles.body}>
        <b className={styles.title}>{result.wod_title}</b>
        <span className={styles.note}>
          <span>{formatDate(result.wod_date)}</span>
          {type === "" ? null : <span>{type}</span>}
        </span>
        {result.status === "rejected" && result.reject_reason !== null ? <span className={styles.reason}>{REJECT_REASON_TEXT[result.reject_reason]}</span> : null}
      </div>
      <div className={styles.side}>
        <b>{markText(result.score_type, result)}</b>
        <ResultState status={result.status} />
      </div>
    </li>
  );
}
