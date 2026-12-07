// S10-F2: el texto de una marca del portal, «11:42 · RX», «DNF · 135 reps · Escalado», «7 + 12 · RX+». Lo comparten Inicio y Mis WODs.
import { LEVEL_LABELS, type ResultLevel } from "../../shared/data/results";
import { formatScore, isScoreKind } from "../../shared/data/score";

export interface PortalMark {
  level: ResultLevel;
  seconds: number | null;
  rounds: number | null;
  reps: number | null;
  load_g: number | null;
  capped: boolean;
}

/** Solo la marca, sin nivel: «11:42», «7 + 12», «DNF · 135 reps». */
export function scoreText(scoreType: string, mark: PortalMark): string {
  return isScoreKind(scoreType) ? formatScore(scoreType, mark) : "—";
}

export function markText(scoreType: string, mark: PortalMark): string {
  return `${scoreText(scoreType, mark)} · ${LEVEL_LABELS[mark.level]}`;
}
