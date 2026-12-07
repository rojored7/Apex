// S10-F1 (US-187, US-188): contrato del portal del socio. Las respuestas de GET /me/summary, /me/wod-today y /me/payments
// (MeSummaryOut, MeWodOut, MePaymentOut de S10-B1 y B2) se validan con Zod antes de usarse. Ninguna lleva el motivo de una
// anulación, quién registró un pago ni un dato de otro socio: el api ya los proyecta campo a campo (S10-D29).
import { z } from "zod";
import { todayBogota } from "../../core/i18n/format";
import { weightInputToGrams } from "../../shared/data/score";

const CIVIL_DATE = /^\d{4}-\d{2}-\d{2}$/;

// Los estados se cierran con el contrato (types.ts): un valor nuevo del api cambia el contrato y entra en este mismo cambio.
export const PLAN_STATUSES = [
  "active",
  "expiring",
  "expired",
  "frozen",
  "cancelled",
  "pending_payment",
] as const;

export const mePlanSchema = z.object({
  plan_name: z.string().min(1),
  status: z.enum(PLAN_STATUSES),
  start_date: z.string().regex(CIVIL_DATE),
  end_date: z.string().regex(CIVIL_DATE),
  classes_remaining: z.number().int().nullable(),
  agreed_price_cop: z.number().int(),
  paid_cop: z.number().int().nullable(),
});
export type MePlanView = z.infer<typeof mePlanSchema>;

export const RESULT_STATUSES = ["validated", "pending", "voided"] as const;

export const meMarkSchema = z.object({
  level: z.enum(["rx", "rx_plus", "scaled"]),
  seconds: z.number().int().nullable(),
  rounds: z.number().int().nullable(),
  reps: z.number().int().nullable(),
  load_g: z.number().int().nullable(),
  capped: z.boolean(),
  status: z.enum(RESULT_STATUSES),
});
export type MeMarkView = z.infer<typeof meMarkSchema>;

export const mePaymentMethodSchema = z.object({
  code: z.string().min(1),
  label: z.string().min(1),
  hint: z.string(),
});

export const meSummarySchema = z.object({
  first_name: z.string().min(1),
  status: z.enum([...PLAN_STATUSES, "none"]),
  membership: mePlanSchema.nullable(),
  future_membership: mePlanSchema.nullable(),
  balance_cop: z.number().int().nullable(),
  last_payment: z
    .object({
      amount_cop: z.number().int(),
      method: z.string(),
      paid_at: z.string(),
    })
    .nullable(),
  payment_methods: z.array(mePaymentMethodSchema),
  wod_today: z
    .object({ title: z.string().min(1), score_type: z.string().min(1) })
    .nullable(),
  my_result: meMarkSchema.nullable(),
});
export type MeSummaryView = z.infer<typeof meSummarySchema>;

// El WOD de hoy (MeWodOut, S10-D29): sin ids de movimiento ni conteo de resultados. Portal_WODs lo pinta completo y arma el formulario de marca.
export const meWodSchema = z.object({
  id: z.string().min(1),
  date: z.string().regex(CIVIL_DATE),
  title: z.string().min(1),
  score_type: z.string().min(1),
  time_cap_s: z.number().int().nullable(),
  description: z.string(),
  benchmark_id: z.string().nullable(),
  benchmark_name: z.string().nullable(),
  movements: z.array(
    z.object({
      movement_name: z.string().min(1),
      position: z.number().int(),
      reps: z.string(),
      load_rx_m_g: z.number().int().nullable(),
      load_rx_f_g: z.number().int().nullable(),
      notes: z.string(),
      is_primary: z.boolean(),
    }),
  ),
});
export type MeWodView = z.infer<typeof meWodSchema>;

// GET /me/results y POST /me/results (MeResultRow): un resultado vigente o el último envío descartado de un WOD. Sin quién lo registró,
// validó o descartó, sin sesión y sin origen (S10-D34).
export const REJECT_REASONS = [
  "marca_incorrecta",
  "no_asistio",
  "duplicado",
  "otro",
] as const;
export type RejectReason = (typeof REJECT_REASONS)[number];

export const meResultSchema = z.object({
  id: z.string().min(1),
  wod_id: z.string().min(1),
  wod_title: z.string(),
  wod_date: z.string().regex(CIVIL_DATE),
  score_type: z.string(),
  level: z.enum(["rx", "rx_plus", "scaled"]),
  seconds: z.number().int().nullable(),
  rounds: z.number().int().nullable(),
  reps: z.number().int().nullable(),
  load_g: z.number().int().nullable(),
  capped: z.boolean(),
  status: z.enum(["pending", "validated", "rejected"]),
  reject_reason: z.enum(REJECT_REASONS).nullable(),
});
export type MeResultView = z.infer<typeof meResultSchema>;

// GET /me/benchmarks/{id}: solo se usa el mejor intento para «Tu mejor Helen» (F3 dibuja la serie completa).
export const meBenchmarkSchema = z.object({
  benchmark_id: z.string().min(1),
  name: z.string(),
  score_type: z.string(),
  truncated: z.boolean(),
  attempts: z.array(
    z.object({
      level: z.enum(["rx", "rx_plus", "scaled"]),
      seconds: z.number().int().nullable(),
      rounds: z.number().int().nullable(),
      reps: z.number().int().nullable(),
      load_g: z.number().int().nullable(),
      capped: z.boolean(),
      wod_id: z.string(),
      wod_date: z.string().regex(CIVIL_DATE),
      is_best: z.boolean(),
      level_changed: z.boolean(),
    }),
  ),
});
export type MeBenchmarkView = z.infer<typeof meBenchmarkSchema>;

export const mePaymentSchema = z.object({
  id: z.string().min(1),
  paid_at: z.string().min(1),
  amount_cop: z.number().int(),
  method: z.string().min(1),
  reference: z.string().nullable(),
  voided: z.boolean(),
  plan_name: z.string().min(1),
});
export type MePaymentView = z.infer<typeof mePaymentSchema>;

/** Tamaño de página de «Cargar más» (regla de datos 6; máximo 200). */
export const PAYMENTS_PAGE_SIZE = 25;
/** Tamaño de página de «Cargar más» en mis resultados. */
export const RESULTS_PAGE_SIZE = 25;

// S10-F3 (US-191): progreso del socio. Las filas de GET /me/records, /me/rms, /me/benchmarks y /me/metrics (MeRecordOut, MeRmOut, MeBenchmarkRowOut,
// MeMetricOut, S10-B3 y B4) se validan antes de usarse. Las medidas llegan EN CLARO (Q6): nunca viajan a una clave, a la URL ni a un registro.
const levelSchema = z.enum(["rx", "rx_plus", "scaled"]);

export const meRecordSchema = z.object({
  id: z.string().min(1),
  kind: z.enum(["rm", "benchmark"]),
  movement_name: z.string().nullable(),
  benchmark_name: z.string().nullable(),
  score_type: z.string().nullable(),
  value_g: z.number().int().nullable(),
  level: levelSchema.nullable(),
  seconds: z.number().int().nullable(),
  rounds: z.number().int().nullable(),
  reps: z.number().int().nullable(),
  load_g: z.number().int().nullable(),
  capped: z.boolean(),
  achieved_on: z.string().regex(CIVIL_DATE),
  is_current: z.boolean(),
});
export type MeRecordView = z.infer<typeof meRecordSchema>;

export const meRmSchema = z.object({
  record_id: z.string().min(1),
  movement_id: z.string().min(1),
  movement_name: z.string().nullable(),
  value_g: z.number().int().nonnegative(),
  achieved_on: z.string().regex(CIVIL_DATE),
});
export type MeRmView = z.infer<typeof meRmSchema>;

export const meBenchmarkRowSchema = z.object({
  benchmark_id: z.string().min(1),
  name: z.string(),
  score_type: z.string(),
  attempts: z.number().int().nonnegative(),
  best: z.object({
    level: levelSchema,
    seconds: z.number().int().nullable(),
    rounds: z.number().int().nullable(),
    reps: z.number().int().nullable(),
    load_g: z.number().int().nullable(),
    capped: z.boolean(),
  }),
  last_on: z.string().regex(CIVIL_DATE),
});
export type MeBenchmarkRowView = z.infer<typeof meBenchmarkRowSchema>;

export const meMetricSchema = z.object({
  measured_on: z.string().regex(CIVIL_DATE),
  weight_g: z.number().int().nullable(),
  height_cm: z.number().int().nullable(),
  body_fat_pct: z.number().int().nullable(),
  notes: z.string().nullable(),
  recorded_by_me: z.boolean(),
});
export type MeMetricView = z.infer<typeof meMetricSchema>;

/** El acuse del alta (MeMetricCreatedOut): no repite los valores. */
export const meMetricCreatedSchema = z.object({
  measured_on: z.string().regex(CIVIL_DATE),
  has_weight: z.boolean(),
  has_notes: z.boolean(),
  recorded_by_me: z.boolean(),
});

/** Tamaño de página de «Cargar más» en récords, RMs y benchmarks. */
export const PROGRESS_PAGE_SIZE = 25;
/** El api topa `GET /me/metrics` en 50 filas por petición (S10-D31). */
export const METRICS_LIMIT = 50;

export const WEIGHT_MESSAGES = {
  weight: "Escribe tu peso en kg con un decimal, de 20 a 400.",
  date: "La fecha debe estar entre el 1 ene 2000 y hoy.",
  notes: "Las notas admiten hasta 500 caracteres.",
} as const;

const MIN_DATE = "2000-01-01";
const DATE_PATTERN = /^\d{4}-\d{2}-\d{2}$/;
export const WEIGHT_NOTES_MAX = 500;

/** El formulario «Registrar mi peso»: fecha civil de Bogotá (no futura), peso en kg con un decimal y notas opcionales. */
export const weightFormSchema = z.object({
  measured_on: z
    .string()
    .refine(
      (text) =>
        DATE_PATTERN.test(text) && text >= MIN_DATE && text <= todayBogota(),
      WEIGHT_MESSAGES.date,
    ),
  weight_kg: z
    .string()
    .refine(
      (text) => weightInputToGrams(text) !== null,
      WEIGHT_MESSAGES.weight,
    ),
  notes: z
    .string()
    .refine(
      (text) => Array.from(text.trim()).length <= WEIGHT_NOTES_MAX,
      WEIGHT_MESSAGES.notes,
    ),
});
export type WeightFormValues = z.infer<typeof weightFormSchema>;

export const EMPTY_WEIGHT_FORM = (): WeightFormValues => ({
  measured_on: todayBogota(),
  weight_kg: "",
  notes: "",
});

/** El cuerpo de POST /me/metrics: solo `measured_on`, `weight_g` y, si hay, `notes` (el api rechaza cualquier otra clave). */
export function parseWeightForm(values: WeightFormValues): {
  measured_on: string;
  weight_g: number;
  notes?: string;
} {
  const grams = weightInputToGrams(values.weight_kg);
  const notes = values.notes.trim();
  if (grams === null)
    throw new Error(
      "El peso del formulario no es válido: el esquema debe validarlo antes.",
    );
  return {
    measured_on: values.measured_on,
    weight_g: grams,
    ...(notes === "" ? {} : { notes }),
  };
}
