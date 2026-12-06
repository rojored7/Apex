// S10-F1 (US-187, US-188): contrato del portal del socio. Las respuestas de GET /me/summary, /me/wod-today y /me/payments
// (MeSummaryOut, MeWodOut, MePaymentOut de S10-B1 y B2) se validan con Zod antes de usarse. Ninguna lleva el motivo de una
// anulación, quién registró un pago ni un dato de otro socio: el api ya los proyecta campo a campo (S10-D29).
import { z } from "zod";

const CIVIL_DATE = /^\d{4}-\d{2}-\d{2}$/;

// Los estados se cierran con el contrato (types.ts): un valor nuevo del api cambia el contrato y entra en este mismo cambio.
export const PLAN_STATUSES = ["active", "expiring", "expired", "frozen", "cancelled", "pending_payment"] as const;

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

export const mePaymentMethodSchema = z.object({ code: z.string().min(1), label: z.string().min(1), hint: z.string() });

export const meSummarySchema = z.object({
  first_name: z.string().min(1),
  status: z.enum([...PLAN_STATUSES, "none"]),
  membership: mePlanSchema.nullable(),
  future_membership: mePlanSchema.nullable(),
  balance_cop: z.number().int().nullable(),
  last_payment: z.object({ amount_cop: z.number().int(), method: z.string(), paid_at: z.string() }).nullable(),
  payment_methods: z.array(mePaymentMethodSchema),
  wod_today: z.object({ title: z.string().min(1), score_type: z.string().min(1) }).nullable(),
  my_result: meMarkSchema.nullable(),
});
export type MeSummaryView = z.infer<typeof meSummarySchema>;

// El WOD de hoy: del portal solo se pinta el título y la descripción; el resto (movimientos, tope) llega con F2.
export const meWodSchema = z.object({
  id: z.string().min(1),
  title: z.string().min(1),
  score_type: z.string().min(1),
  description: z.string(),
});
export type MeWodView = z.infer<typeof meWodSchema>;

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
