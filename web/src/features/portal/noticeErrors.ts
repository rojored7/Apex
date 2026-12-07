// S10-F5 (US-193, US-194): errores de los avisos y del push en palabras de la pantalla («qué pasó y qué hacer»). Nunca el texto del api.
// - channelsError y noticesError: GET /me/channels y GET /me/notifications; moreNoticesError: «Cargar más» de los recibidos.
// - channelSaveError: PATCH /me/channels (409 `consent_required`, 429 con la espera, 5xx).
// - pushEnableError y pushDisableError: activar (llave, permiso, alta) y desactivar (baja) el push de este celular.
import { API_ERROR_CODES } from "../../core/api/errorCodes";
import { isApiError, type ApiError } from "../../core/api/errors";
import { HTTP_CONFLICT, HTTP_FORBIDDEN, HTTP_NOT_FOUND, HTTP_SERVICE_UNAVAILABLE, HTTP_TOO_MANY, HTTP_UNPROCESSABLE } from "../../core/api/status";
import { connectionMessage, statusMessage, toScreenError, waitText } from "../../shared/lib/apiMessages";
import { PORTAL_ERROR_MESSAGES } from "./portalErrors";

export const NOTICE_ERROR_MESSAGES = {
  channelsFailed: "No pudimos cargar tus canales. Intenta de nuevo en un momento.",
  noticesFailed: "No pudimos cargar tus avisos. Intenta de nuevo en un momento.",
  moreNoticesFailed: "No pudimos cargar más avisos. Intenta de nuevo.",
  consent: "Para activar este aviso necesitamos tu autorización de datos. Pídela en recepción y vuelve a intentarlo.",
  saveFailed: "No pudimos guardar el cambio. Intenta de nuevo en un momento.",
  forbidden: "Esta cuenta no tiene un perfil de socio.",
  tooMany: (wait: string): string => `Hiciste muchos cambios seguidos. Espera ${wait} e intenta de nuevo.`,
} as const;

export const PUSH_ERROR_MESSAGES = {
  dismissed: "No diste el permiso, así que no activamos las notificaciones. Puedes intentarlo de nuevo.",
  consent: "Para recibir notificaciones necesitamos tu autorización de datos. Pídela en recepción y vuelve a intentarlo.",
  inUse: "Este celular ya está registrado con otra cuenta de APEX.",
  unsupportedService: "Este navegador usa un servicio de notificaciones que APEX no admite.",
  unavailable: "Las notificaciones no están disponibles en el box por ahora. Intenta más tarde.",
  enableFailed: "No pudimos activar las notificaciones. Intenta de nuevo en un momento.",
  disableFailed: "No pudimos desactivar las notificaciones. Intenta de nuevo en un momento.",
} as const;

const N = NOTICE_ERROR_MESSAGES;
const PE = PUSH_ERROR_MESSAGES;

const readError = (error: unknown, generic: string): ApiError | null =>
  toScreenError(error, (e) => statusMessage(e, { forbidden: N.forbidden, tooMany: PORTAL_ERROR_MESSAGES.tooManyReads, generic }), generic);

export const channelsError = (error: unknown): ApiError | null => readError(error, N.channelsFailed);
export const noticesError = (error: unknown): ApiError | null => readError(error, N.noticesFailed);
export const moreNoticesError = (error: unknown): ApiError | null => readError(error, N.moreNoticesFailed);

/** El error de cambiar un canal en palabras de la pantalla. */
export function channelSaveError(error: unknown): string {
  if (!isApiError(error)) return N.saveFailed;
  const connection = connectionMessage(error);
  if (connection !== null) return connection;
  if (error.status === HTTP_CONFLICT && error.code === API_ERROR_CODES.consentRequired) return N.consent;
  if (error.status === HTTP_FORBIDDEN) return N.forbidden;
  if (error.status === HTTP_TOO_MANY) return N.tooMany(waitText(error.retryAfterS));
  return N.saveFailed;
}

/** El error de activar el push (la llave, el alta o un fallo del navegador) en palabras de la pantalla. */
export function pushEnableError(error: unknown): string {
  if (!isApiError(error)) return PE.enableFailed;
  const connection = connectionMessage(error);
  if (connection !== null) return connection;
  if (error.status === HTTP_CONFLICT) {
    if (error.code === API_ERROR_CODES.consentRequired) return PE.consent;
    return error.code === API_ERROR_CODES.pushEndpointInUse ? PE.inUse : PE.enableFailed;
  }
  if (error.status === HTTP_UNPROCESSABLE) return PE.unsupportedService;
  if (error.status === HTTP_SERVICE_UNAVAILABLE && error.code === API_ERROR_CODES.pushUnavailable) return PE.unavailable;
  if (error.status === HTTP_FORBIDDEN) return N.forbidden;
  if (error.status === HTTP_TOO_MANY) return N.tooMany(waitText(error.retryAfterS));
  return PE.enableFailed;
}

/** El api ya no tenía la suscripción (404): para el socio es lo mismo que darla de baja. */
export function isSubscriptionGone(error: unknown): boolean {
  return isApiError(error) && error.status === HTTP_NOT_FOUND && error.code === API_ERROR_CODES.pushSubscriptionNotFound;
}

/** El error de desactivar el push en palabras de la pantalla. */
export function pushDisableError(error: unknown): string {
  if (!isApiError(error)) return PE.disableFailed;
  const connection = connectionMessage(error);
  if (connection !== null) return connection;
  if (error.status === HTTP_FORBIDDEN) return N.forbidden;
  if (error.status === HTTP_TOO_MANY) return N.tooMany(waitText(error.retryAfterS));
  return PE.disableFailed;
}
