// S10-F2 · US-189: el estado de un resultado propio, siempre con texto («Por validar», «Validado», «Descartado»); el borde y el color solo lo refuerzan.
import { cx } from "../../../shared/ui/cx";
import type { MeResultView } from "../schemas";
import styles from "./ResultState.module.css";

export const RESULT_STATE_LABELS = { pending: "Por validar", validated: "Validado", rejected: "Descartado" } as const satisfies Record<MeResultView["status"], string>;

export function ResultState({ status }: { status: MeResultView["status"] }) {
  return <span className={cx(styles.state, styles[status])}>{RESULT_STATE_LABELS[status]}</span>;
}
