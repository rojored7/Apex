// S10-F1: errores del portal en palabras de la pantalla («qué pasó y qué hacer»). Nunca el texto técnico del api.
// - homeError: GET /me/summary en Inicio. 403: la cuenta no es de un socio (un admin o un coach que llegó por una URL).
// - membershipBoxError: GET /me/summary en el cuadro «Membresía actual» de Pagos (la lista sigue aunque falle).
// - paymentsError y morePaymentsError: GET /me/payments (la primera página y las siguientes).
// - resultsError y moreResultsError (S10-F2): GET /me/results (la primera página y las siguientes).
// - submitMessage (S10-F2): POST /me/results (409 `result_exists`, 422 por campo, 404, 403, 429 y red).
// - REJECT_REASON_TEXT: el motivo de un descarte (lista cerrada, S10-D34) en palabras del socio; nunca quién lo descartó.
// - wodDetailError: GET /me/wod-today (la descripción; el WOD se ve igual con su título).
import { API_ERROR_CODES } from "../../core/api/errorCodes";
import { isApiError, type ApiError } from "../../core/api/errors";
import { HTTP_CONFLICT, HTTP_FORBIDDEN, HTTP_NOT_FOUND, HTTP_TOO_MANY, HTTP_UNPROCESSABLE } from "../../core/api/status";
import { connectionMessage, statusMessage, toScreenError, waitText } from "../../shared/lib/apiMessages";
import type { RejectReason } from "./schemas";

export const PORTAL_ERROR_MESSAGES = {
  homeFailed: "No pudimos cargar tu inicio. Intenta de nuevo en un momento.",
  noMemberProfile: "Esta cuenta no tiene un perfil de socio.",
  tooManyReads: (wait: string): string => `Hiciste muchas consultas seguidas. Espera ${wait} e intenta de nuevo.`,
  membershipFailed: "No pudimos cargar tu membresía. Intenta de nuevo en un momento.",
  paymentsFailed: "No pudimos cargar tus pagos. Intenta de nuevo en un momento.",
  morePaymentsFailed: "No pudimos cargar más pagos. Intenta de nuevo.",
  wodDetailFailed: "No pudimos cargar el detalle del WOD.",
  resultsFailed: "No pudimos cargar tus resultados. Intenta de nuevo en un momento.",
  moreResultsFailed: "No pudimos cargar más resultados. Intenta de nuevo.",
  todayFailed: "No pudimos cargar el WOD de hoy. Intenta de nuevo en un momento.",
} as const;

export const SUBMIT_MESSAGES = {
  exists: "Ya tienes un resultado de este WOD. Actualizamos tu lista.",
  window: "Solo puedes enviar el resultado del WOD de hoy o de los últimos 7 días.",
  invalid: "Revisa la marca: el servidor no la aceptó. Corrígela y vuelve a enviar.",
  notScored: "Este WOD no registra resultados.",
  notFound: "Este WOD ya no existe. Actualiza la página.",
  forbidden: "Esta cuenta no tiene un perfil de socio.",
  tooMany: (wait: string): string => `Enviaste muchos resultados seguidos. Espera ${wait} e intenta de nuevo.`,
  failed: "No pudimos enviar tu resultado. Intenta de nuevo en un momento.",
} as const;

export const REJECT_REASON_TEXT: Readonly<Record<RejectReason, string>> = {
  marca_incorrecta: "La marca no coincide con la que anotó el coach.",
  no_asistio: "No aparece que hayas asistido a esa clase.",
  duplicado: "Ya existía un resultado tuyo de este WOD.",
  otro: "El box lo descartó por otro motivo. Pregunta en recepción.",
};

const M = PORTAL_ERROR_MESSAGES;

const readError = (error: unknown, generic: string): ApiError | null =>
  toScreenError(error, (e) => statusMessage(e, { forbidden: M.noMemberProfile, tooMany: M.tooManyReads, generic }), generic);

export const homeError = (error: unknown): ApiError | null => readError(error, M.homeFailed);
export const membershipBoxError = (error: unknown): ApiError | null => readError(error, M.membershipFailed);
export const paymentsError = (error: unknown): ApiError | null => readError(error, M.paymentsFailed);
export const morePaymentsError = (error: unknown): ApiError | null => readError(error, M.morePaymentsFailed);
export const wodDetailError = (error: unknown): ApiError | null => readError(error, M.wodDetailFailed);
export const resultsError = (error: unknown): ApiError | null => readError(error, M.resultsFailed);
export const moreResultsError = (error: unknown): ApiError | null => readError(error, M.moreResultsFailed);
export const todayError = (error: unknown): ApiError | null => readError(error, M.todayFailed);

/** El mensaje de un envío fallido; el formulario lo muestra dentro (`role="alert"`). */
export function submitMessage(error: unknown): string {
  if (!isApiError(error)) return SUBMIT_MESSAGES.failed;
  const connection = connectionMessage(error);
  if (connection !== null) return connection;
  if (error.status === HTTP_CONFLICT) return SUBMIT_MESSAGES.exists;
  if (error.status === HTTP_UNPROCESSABLE) {
    if (error.code === API_ERROR_CODES.wodNotScored) return SUBMIT_MESSAGES.notScored;
    return error.field === "wod_id" ? SUBMIT_MESSAGES.window : SUBMIT_MESSAGES.invalid;
  }
  if (error.status === HTTP_NOT_FOUND) return SUBMIT_MESSAGES.notFound;
  if (error.status === HTTP_FORBIDDEN) return SUBMIT_MESSAGES.forbidden;
  if (error.status === HTTP_TOO_MANY) return SUBMIT_MESSAGES.tooMany(waitText(error.retryAfterS));
  return SUBMIT_MESSAGES.failed;
}
