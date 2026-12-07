// S8-F4 · US-169 y US-170 (front): resultados en la tablet.
// - Respuestas (SessionAttendanceOut, ResultOut) validadas con Zod antes de usarse.
// DESIGN-GAP: «Nota (opcional)» y «anterior en Helen» no están en el contrato (EP-24); el récord automático llega con EP-24.

import { z } from "zod";
import { formatClock, formatLoadKg } from "../../shared/data/score";
import { LEVEL_FULL, LEVEL_SHORT, RESULT_LEVELS, SCORING_TYPES, type ResultLevel, type ScoreValues, type ScoringType } from "../../shared/results/score";

// S10-F2: el modelo del formulario de marca subió a shared/results/score.ts; se reexporta para no mover las importaciones de la feature.
export { LEVEL_FULL, LEVEL_SHORT, RESULT_LEVELS, SCORING_TYPES };
export type { ResultLevel, ScoreValues, ScoringType };

export const resultSchema = z.object({
  id: z.string().min(1),
  wod_id: z.string().min(1),
  member_id: z.string().min(1),
  session_id: z.string().nullable(),
  level: z.enum(RESULT_LEVELS),
  seconds: z.number().int().nullable(),
  rounds: z.number().int().nullable(),
  reps: z.number().int().nullable(),
  load_g: z.number().int().nullable(),
  capped: z.boolean(),
  scaled_movement_ids: z.array(z.string()),
  is_current: z.boolean(),
  status: z.enum(["validated", "pending", "voided"]),
  source: z.enum(["desk", "kiosk", "portal"]),
  supersedes_id: z.string().nullable(),
});
export type ResultView = z.infer<typeof resultSchema>;

const scoringWodSchema = z.object({
  id: z.string().min(1),
  title: z.string(),
  score_type: z.enum(["time", "rounds_reps", "reps", "load", "none"]),
  time_cap_s: z.number().int().nullable(),
  movements: z.array(z.object({ movement_id: z.string().min(1), movement_name: z.string(), reps: z.string() })),
});
export type ScoringWod = z.infer<typeof scoringWodSchema>;

const attendeeResultSchema = z.object({
  member_id: z.string().min(1),
  first_name: z.string(),
  last_name: z.string(),
  has_result: z.boolean(),
  result: resultSchema.nullable(),
});
export type AttendeeResultView = z.infer<typeof attendeeResultSchema>;

export const sessionAttendanceSchema = z.object({
  session: z.object({
    id: z.string().min(1),
    session_date: z.string(),
    starts_at: z.string(),
    status: z.enum(["scheduled", "cancelled", "done"]),
    cancel_reason: z.string().nullable(),
    capacity: z.number().int(),
  }),
  wod: scoringWodSchema.nullable(),
  items: z.array(attendeeResultSchema),
  total: z.number().int().nonnegative(),
});
export type SessionAttendanceView = z.infer<typeof sessionAttendanceSchema>;

export const attendeeName = (attendee: Pick<AttendeeResultView, "first_name" | "last_name">): string => `${attendee.first_name} ${attendee.last_name}`.trim();

/** «10:58 RX», «DNF · 135 reps», «5 + 12 Esc.»: la marca de la lista de asistentes. */
export function markText(result: ResultView, scoreType: ScoringType): string {
  const level = LEVEL_SHORT[result.level];
  if (result.capped) return `DNF · ${String(result.reps ?? 0)} reps ${level}`;
  switch (scoreType) {
    case "time":
      return `${result.seconds === null ? "—" : formatClock(result.seconds)} ${level}`;
    case "rounds_reps":
      return `${String(result.rounds ?? 0)} + ${String(result.reps ?? 0)} ${level}`;
    case "reps":
      return `${String(result.reps ?? 0)} reps ${level}`;
    case "load":
      return `${result.load_g === null ? "—" : formatLoadKg(result.load_g)} ${level}`;
  }
}

// S8-F5 · US-173: una fila de GET /members/{id}/results (MemberResultRow): el WOD copiado (título y fecha) y la marca.
export const memberResultRowSchema = z.object({
  id: z.string().min(1),
  wod_id: z.string().min(1),
  wod_title: z.string(),
  wod_date: z.string(),
  benchmark_id: z.string().nullable(),
  is_benchmark: z.boolean(),
  score_type: z.enum(["time", "rounds_reps", "reps", "load", "none"]),
  level: z.enum(RESULT_LEVELS),
  seconds: z.number().int().nullable(),
  rounds: z.number().int().nullable(),
  reps: z.number().int().nullable(),
  load_g: z.number().int().nullable(),
  capped: z.boolean(),
  status: z.enum(["validated", "pending", "voided"]),
  source: z.enum(["desk", "kiosk", "portal"]),
  session_id: z.string().nullable(),
  created_at: z.string(),
});
export type MemberResultRowView = z.infer<typeof memberResultRowSchema>;
