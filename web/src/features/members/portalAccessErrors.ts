// S10-F6 · US-185: errores de «Acceso al portal» en palabras de la pantalla («qué pasó y qué hacer»).
import { isApiError, type ApiError } from "../../core/api/errors";
import { HTTP_CONFLICT, HTTP_FORBIDDEN, HTTP_NOT_FOUND, HTTP_TOO_MANY, HTTP_UNPROCESSABLE } from "../../core/api/status";
import { connectionMessage, toScreenError, waitText } from "../../shared/lib/apiMessages";

export const PORTAL_ACCESS_MESSAGES = {
  loadFailed: "No pudimos consultar el acceso al portal. Intenta de nuevo en un momento.",
  noEmail: "Este socio no tiene correo registrado. Agrégalo en Editar y vuelve a intentar.",
  alreadyHas: "Este socio ya tiene una cuenta de portal. Actualizamos el estado.",
  memberGone: "Este socio ya no existe. Vuelve a Socios y búscalo de nuevo.",
  forbidden: "Solo un administrador puede abrir el acceso al portal.",
  tooMany: (wait: string): string => `Hiciste muchos intentos seguidos. Espera ${wait} e intenta de nuevo.`,
  createFailed: "No pudimos crear el acceso. Intenta de nuevo en un momento.",
  notPending: "Esa cuenta ya no está pendiente de activar. Actualizamos el estado.",
  accountGone: "Esa cuenta ya no existe. Actualizamos el estado.",
  resendFailed: "No pudimos reenviar la invitación. Intenta de nuevo en un momento.",
} as const;

export function portalAccountLoadError(error: unknown): ApiError | null {
  return toScreenError(error, () => PORTAL_ACCESS_MESSAGES.loadFailed, PORTAL_ACCESS_MESSAGES.loadFailed);
}

function actionMessage(error: unknown, own: { conflict: string; notFound: string; unprocessable: string; failed: string }): string {
  if (!isApiError(error)) return own.failed;
  const connection = connectionMessage(error);
  if (connection !== null) return connection;
  if (error.status === HTTP_UNPROCESSABLE) return own.unprocessable;
  if (error.status === HTTP_CONFLICT) return own.conflict;
  if (error.status === HTTP_NOT_FOUND) return own.notFound;
  if (error.status === HTTP_FORBIDDEN) return PORTAL_ACCESS_MESSAGES.forbidden;
  if (error.status === HTTP_TOO_MANY) return PORTAL_ACCESS_MESSAGES.tooMany(waitText(error.retryAfterS));
  return own.failed;
}

export const createMessage = (error: unknown): string =>
  actionMessage(error, { conflict: PORTAL_ACCESS_MESSAGES.alreadyHas, notFound: PORTAL_ACCESS_MESSAGES.memberGone, unprocessable: PORTAL_ACCESS_MESSAGES.noEmail, failed: PORTAL_ACCESS_MESSAGES.createFailed });

export const resendMessage = (error: unknown): string =>
  actionMessage(error, { conflict: PORTAL_ACCESS_MESSAGES.notPending, notFound: PORTAL_ACCESS_MESSAGES.accountGone, unprocessable: PORTAL_ACCESS_MESSAGES.resendFailed, failed: PORTAL_ACCESS_MESSAGES.resendFailed });
