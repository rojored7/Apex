// S10-F1 · US-187 (Portal_Inicio.html, «WOD de hoy»): el título del WOD de hoy (del resumen), su descripción (GET /me/wod-today, solo
// si hay WOD) y mi resultado con el nivel y su estado: «Por validar», «Validado» o «Descartado». Sin resultado: «Aún no registras tu
// resultado de hoy.»; sin WOD: «Hoy no hay WOD publicado.». Si la descripción no carga, el WOD se ve igual con su título y un aviso.
// DESIGN-GAP: «nuevo PR» no tiene dato en el api; el enlace «Ver leaderboard y mi historial» se llama «Ver mis WODs» hasta que F2 dibuje el leaderboard.
import { Link } from "react-router";
import { LEVEL_LABELS } from "../../../shared/data/results";
import { formatScore, isScoreKind } from "../../../shared/data/score";
import { cx } from "../../../shared/ui/cx";
import { usePortalWodToday } from "../api";
import { wodDetailError } from "../portalErrors";
import type { MeMarkView, MeSummaryView } from "../schemas";
import styles from "./WodCard.module.css";

export interface WodCardProps {
  wod: MeSummaryView["wod_today"];
  mark: MeMarkView | null;
}

const LABEL_ID = "portal-wod-label";
const STATE_LABELS = { pending: "Por validar", validated: "Validado", voided: "Descartado" } as const satisfies Record<MeMarkView["status"], string>;

function markText(scoreType: string, mark: MeMarkView): string {
  const score = isScoreKind(scoreType) ? formatScore(scoreType, mark) : "—";
  return `${score} · ${LEVEL_LABELS[mark.level]}`;
}

function Mark({ scoreType, mark }: { scoreType: string; mark: MeMarkView | null }) {
  if (mark === null) return <p className={styles.note}>Aún no registras tu resultado de hoy.</p>;
  return (
    <div className={styles.row}>
      <span>Mi resultado</span>
      <span className={styles.value}>
        <b>{markText(scoreType, mark)}</b>
        <span className={cx(styles.state, styles[mark.status])}>{STATE_LABELS[mark.status]}</span>
      </span>
    </div>
  );
}

function Description() {
  const query = usePortalWodToday();
  const error = wodDetailError(query.error);
  if (error) return <p className={styles.note}>{error.message}</p>;
  if (query.data === undefined || query.data === null) return null;
  return <p className={styles.text}>{query.data.description}</p>;
}

export function WodCard({ wod, mark }: WodCardProps) {
  return (
    <section className={styles.card} aria-labelledby={LABEL_ID}>
      <p id={LABEL_ID} className={styles.label}>
        WOD de hoy
      </p>
      {wod === null ? (
        <p className={styles.text}>Hoy no hay WOD publicado.</p>
      ) : (
        <>
          <h2 className={styles.title}>{wod.title}</h2>
          <Description />
          <Mark scoreType={wod.score_type} mark={mark} />
          <Link className={styles.link} to="/mi/wods">
            Ver mis WODs →
          </Link>
        </>
      )}
    </section>
  );
}
