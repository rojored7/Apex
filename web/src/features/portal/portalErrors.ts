// S10-F1: errores del portal en palabras de la pantalla («qué pasó y qué hacer»). Nunca el texto técnico del api.
// - homeError: GET /me/summary en Inicio. 403: la cuenta no es de un socio (un admin o un coach que llegó por una URL).
// - membershipBoxError: GET /me/summary en el cuadro «Membresía actual» de Pagos (la lista sigue aunque falle).
// - paymentsError y morePaymentsError: GET /me/payments (la primera página y las siguientes).
// - wodDetailError: GET /me/wod-today (la descripción; el WOD se ve igual con su título).
import type { ApiError } from "../../core/api/errors";
import { statusMessage, toScreenError } from "../../shared/lib/apiMessages";

export const PORTAL_ERROR_MESSAGES = {
  homeFailed: "No pudimos cargar tu inicio. Intenta de nuevo en un momento.",
  noMemberProfile: "Esta cuenta no tiene un perfil de socio.",
  tooManyReads: (wait: string): string => `Hiciste muchas consultas seguidas. Espera ${wait} e intenta de nuevo.`,
  membershipFailed: "No pudimos cargar tu membresía. Intenta de nuevo en un momento.",
  paymentsFailed: "No pudimos cargar tus pagos. Intenta de nuevo en un momento.",
  morePaymentsFailed: "No pudimos cargar más pagos. Intenta de nuevo.",
  wodDetailFailed: "No pudimos cargar el detalle del WOD.",
} as const;

const M = PORTAL_ERROR_MESSAGES;

const readError = (error: unknown, generic: string): ApiError | null =>
  toScreenError(error, (e) => statusMessage(e, { forbidden: M.noMemberProfile, tooMany: M.tooManyReads, generic }), generic);

export const homeError = (error: unknown): ApiError | null => readError(error, M.homeFailed);
export const membershipBoxError = (error: unknown): ApiError | null => readError(error, M.membershipFailed);
export const paymentsError = (error: unknown): ApiError | null => readError(error, M.paymentsFailed);
export const morePaymentsError = (error: unknown): ApiError | null => readError(error, M.morePaymentsFailed);
export const wodDetailError = (error: unknown): ApiError | null => readError(error, M.wodDetailFailed);
