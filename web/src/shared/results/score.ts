// S10-F2 (US-189; sube de features/results, una feature nunca importa de otra): el modelo del formulario de marca que comparten la
// tablet de resultados (S8-F4, US-169, US-170) y el envío del portal (US-189).
// - scoreFormSchema(scoreType, timeCapS): tiempo mm:ss, rondas, repeticiones y carga en kg (0 a 1.000, hasta dos decimales; el contrato lleva
//   gramos enteros, S8-D41). «No terminó» (capped) solo con tiempo y time cap.
// - toScoreValues: los valores ya validados como los espera el api (`PUT /results` y `POST /me/results` comparten los campos de la marca).
// - scoreFormFrom: el prellenado de una marca ya registrada.
import { z } from "zod";
import type { components } from "../../core/api/types";
import { RESULT_LEVELS, type ResultLevel } from "../data/results";
import { formatClock, gramsToKgInput, isCountUpTo, kgInputToGrams, MAX_REPS, MAX_ROUNDS, parseClock, type ScoreKind, type ScoreValues } from "../data/score";

export { RESULT_LEVELS };
export type { ResultLevel };

export const LEVEL_SHORT: Readonly<Record<ResultLevel, string>> = { rx: "RX", rx_plus: "RX+", scaled: "Esc." };
export const LEVEL_FULL: Readonly<Record<ResultLevel, string>> = { rx: "RX", rx_plus: "RX+", scaled: "Escalado" };

export const SCORING_TYPES = ["time", "rounds_reps", "reps", "load"] as const;
/** Los tipos de marca que se pueden capturar: todos menos «sin marca». */
export type ScoringType = Exclude<ScoreKind, "none">;

/** ¿El tipo de marca tiene formulario? Estrecha el string del api sin cast (V7, TS-L6). */
export function isScoringType(value: string): value is ScoringType {
  return (SCORING_TYPES as readonly string[]).includes(value);
}

/** El código de Zod para una regla propia (no es un código del api). */
const ISSUE_CODE = "custom" as const;

export const SCORE_MESSAGES = {
  time: "Escribe el tiempo como mm:ss, por ejemplo 11:42.",
  overCap: (cap: string, cappedLabel: string): string => `El tiempo supera el límite de ${cap}. Marca «${cappedLabel}».`,
  cappedReps: "Escribe cuántas repeticiones completó.",
  rounds: "Escribe las rondas completas, de 0 a 1.000.",
  reps: "Escribe las repeticiones, de 0 a 100.000.",
  load: "Escribe la carga en kg, de 0 a 1.000, con hasta dos decimales.",
} as const;

export interface ScoreFormValues {
  time: string;
  rounds: string;
  reps: string;
  load: string;
  capped: boolean;
  level: ResultLevel;
  scaled: string[];
}

export const emptyScoreForm: ScoreFormValues = { time: "", rounds: "", reps: "", load: "", capped: false, level: "rx", scaled: [] };

/** Lo que el api recibe de la marca (el WOD, el socio y la sesión los pone la pantalla): los valores de la marca más el nivel y los movimientos escalados. */
export type ScoreSubmission = ScoreValues & Pick<components["schemas"]["ResultIn"], "level"> & { scaled_movement_ids: string[] };

/** Una marca ya registrada: lo que el formulario necesita para prellenarse. */
export interface ScoreSource {
  level: ResultLevel;
  seconds: number | null;
  rounds: number | null;
  reps: number | null;
  load_g: number | null;
  capped: boolean;
  scaled_movement_ids: readonly string[];
}

/** Un movimiento del WOD que se puede marcar como escalado (el portal no los recibe: el api no manda sus ids). */
export interface ScaledMovement {
  movement_id: string;
  movement_name: string;
}

/** Del WOD, lo que el formulario lee: el tipo de marca, el límite de tiempo y los movimientos escalables. */
export interface ScoreFormWod {
  score_type: ScoreKind;
  time_cap_s: number | null;
  movements: readonly ScaledMovement[];
}

export function scoreFormFrom(result: ScoreSource | null): ScoreFormValues {
  if (result === null) return emptyScoreForm;
  return {
    time: result.capped || result.seconds === null ? "" : formatClock(result.seconds),
    rounds: result.rounds === null ? "" : String(result.rounds),
    reps: result.reps === null ? "" : String(result.reps),
    load: gramsToKgInput(result.load_g),
    capped: result.capped,
    level: result.level,
    scaled: [...result.scaled_movement_ids],
  };
}

export function scoreFormSchema(scoreType: ScoringType, timeCapS: number | null, cappedLabel = "No terminó") {
  return z
    .object({
      time: z.string(),
      rounds: z.string(),
      reps: z.string(),
      load: z.string(),
      capped: z.boolean(),
      level: z.enum(RESULT_LEVELS),
      scaled: z.array(z.string()),
    })
    .superRefine((values, ctx) => {
      const fail = (path: keyof ScoreFormValues, message: string): void => {
        ctx.addIssue({ code: ISSUE_CODE, path: [path], message });
      };
      if (scoreType === "time") {
        if (values.capped) {
          if (!isCountUpTo(values.reps, MAX_REPS)) fail("reps", SCORE_MESSAGES.cappedReps);
          return;
        }
        const seconds = parseClock(values.time);
        if (seconds === null) fail("time", SCORE_MESSAGES.time);
        else if (timeCapS !== null && seconds > timeCapS) fail("time", SCORE_MESSAGES.overCap(formatClock(timeCapS), cappedLabel));
      }
      if (scoreType === "rounds_reps") {
        if (!isCountUpTo(values.rounds, MAX_ROUNDS)) fail("rounds", SCORE_MESSAGES.rounds);
        if (!isCountUpTo(values.reps, MAX_REPS)) fail("reps", SCORE_MESSAGES.reps);
      }
      if (scoreType === "reps" && !isCountUpTo(values.reps, MAX_REPS)) fail("reps", SCORE_MESSAGES.reps);
      if (scoreType === "load" && kgInputToGrams(values.load) === null) fail("load", SCORE_MESSAGES.load);
    });
}

/** Valores ya validados a la marca del contrato: solo los campos del tipo de marca (el api rechaza los demás). */
export function toScoreValues(values: ScoreFormValues, scoreType: ScoringType): ScoreSubmission {
  const capped = scoreType === "time" && values.capped;
  return {
    level: values.level,
    seconds: scoreType === "time" && !capped ? parseClock(values.time) : null,
    rounds: scoreType === "rounds_reps" ? Number(values.rounds.trim()) : null,
    reps: scoreType === "rounds_reps" || scoreType === "reps" || capped ? Number(values.reps.trim()) : null,
    load_g: scoreType === "load" ? kgInputToGrams(values.load) : null,
    capped,
    scaled_movement_ids: values.level === "scaled" ? values.scaled : [],
  };
}
