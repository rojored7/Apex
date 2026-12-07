// S10-F2 · US-189 (Portal_WODs.html, tarjeta del WOD de hoy): el WOD con su tipo de marca, descripción, movimientos y límite de tiempo,
// «Tu mejor Helen» si es un benchmark, y mi resultado de hoy.
// - Sin resultado de hoy, o con uno descartado: el formulario de envío (tras un descarte se puede enviar otro, S10-D34).
// - Con uno «Por validar» o «Validado»: su marca y su estado, sin formulario (el api respondería 409).
// - Un WOD sin marca (`score_type = none`) no pide resultado.
import { formatDate, formatLongDate } from "../../../core/i18n/format";
import { formatClock, formatLoadKg, isScoreKind, SCORE_TYPE_LABELS } from "../../../shared/data/score";
import { useMyBenchmark } from "../api";
import { LEVEL_LABELS } from "../../../shared/data/results";
import { markText, scoreText } from "../markText";
import { REJECT_REASON_TEXT } from "../portalErrors";
import type { MeBenchmarkView, MeResultView, MeWodView } from "../schemas";
import { ResultForm } from "./ResultForm";
import { ResultState } from "./ResultState";
import styles from "./TodayWod.module.css";

const LABEL_ID = "portal-wods-today";

export interface TodayWodProps {
  wod: MeWodView;
  /** Mi resultado de hoy (vigente o el último envío descartado); null si no he enviado. */
  mine: MeResultView | null;
}

function loadsText(movement: MeWodView["movements"][number]): string {
  const loads = [movement.load_rx_m_g, movement.load_rx_f_g].filter((grams): grams is number => grams !== null);
  return loads.length === 0 ? "" : ` · ${loads.map(formatLoadKg).join(" / ")}`;
}

function bestAttempt(series: MeBenchmarkView | undefined) {
  return series?.attempts.find((attempt) => attempt.is_best) ?? null;
}

/** «Tu mejor Helen: 12:10 RX (12 mar 2026)»; es un dato de apoyo, sin intentos o con error no se dibuja. */
function BestMark({ wod }: { wod: MeWodView }) {
  const query = useMyBenchmark(wod.benchmark_id);
  const best = bestAttempt(query.data);
  if (best === null || query.data === undefined) return null;
  const name = wod.benchmark_name ?? query.data.name;
  return <p className={styles.note}>{`Tu mejor ${name}: ${scoreText(query.data.score_type, best)} ${LEVEL_LABELS[best.level]} (${formatDate(best.wod_date)})`}</p>;
}

function Mine({ wod, mine }: { wod: MeWodView; mine: MeResultView }) {
  return (
    <div className={styles.mine}>
      <div className={styles.row}>
        <span>Mi resultado</span>
        <span className={styles.value}>
          <b>{markText(wod.score_type, mine)}</b>
          <ResultState status={mine.status} />
        </span>
      </div>
      {mine.status === "rejected" && mine.reject_reason !== null ? (
        <>
          <p className={styles.reason}>{REJECT_REASON_TEXT[mine.reject_reason]}</p>
          <p className={styles.note}>Puedes enviar otro resultado.</p>
        </>
      ) : null}
    </div>
  );
}

export function TodayWod({ wod, mine }: TodayWodProps) {
  const scored = isScoreKind(wod.score_type) && wod.score_type !== "none";
  const canSend = scored && (mine === null || mine.status === "rejected");
  return (
    <section className={styles.card} aria-labelledby={LABEL_ID}>
      <p id={LABEL_ID} className={styles.label}>
        WOD de hoy
      </p>
      <p className={styles.note}>{`Hoy · ${formatLongDate(wod.date)}`}</p>
      <h2 className={styles.title}>{wod.title}</h2>
      <p className={styles.tags}>
        {wod.benchmark_id === null ? null : <span className={styles.tag}>Benchmark</span>}
        {isScoreKind(wod.score_type) ? <span className={styles.tag}>{SCORE_TYPE_LABELS[wod.score_type]}</span> : null}
        {wod.time_cap_s === null ? null : <span className={styles.tag}>{`Límite ${formatClock(wod.time_cap_s)}`}</span>}
      </p>
      {wod.description === "" ? null : <p className={styles.text}>{wod.description}</p>}
      {wod.movements.length === 0 ? null : (
        <ul className={styles.movements} aria-label="Movimientos">
          {wod.movements.map((movement) => (
            <li key={movement.position}>{`${movement.reps} ${movement.movement_name}${loadsText(movement)}`.trim()}</li>
          ))}
        </ul>
      )}
      {wod.benchmark_id === null ? null : <BestMark wod={wod} />}
      {mine === null ? null : <Mine wod={wod} mine={mine} />}
      {!scored ? <p className={styles.note}>Este WOD no registra resultados.</p> : null}
      {canSend ? <ResultForm wod={wod} /> : null}
    </section>
  );
}
