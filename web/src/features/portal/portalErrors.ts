// S10-F1: errores del portal en palabras de la pantalla («qué pasó y qué hacer»). Nunca el texto técnico del api.
// - homeError: GET /me/summary en Inicio. 403: la cuenta no es de un socio (un admin o un coach que llegó por una URL).
// - membershipBoxError: GET /me/summary en el cuadro «Membresía actual» de Pagos (la lista sigue aunque falle).
// - paymentsError y morePaymentsError: GET /me/payments (la primera página y las siguientes).
// - resultsError y moreResultsError (S10-F2): GET /me/results (la primera página y las siguientes).
// - submitMessage (S10-F2): POST /me/results (409 `result_exists`, 422 por campo, 404, 403, 429 y red).
// - REJECT_REASON_TEXT: el motivo de un descarte (lista cerrada, S10-D34) en palabras del socio; nunca quién lo descartó.
// - recordsError, rmsError, benchmarksError y metricsError (S10-F3): GET /me/records, /me/rms, /me/benchmarks y /me/metrics (las medidas suman el 409 de
//   autorización de datos y el 503 del custodio de llaves); moreProgressError: «Cargar más» de cualquiera de las tres listas.
// - weightSaveError (S10-F3): POST /me/metrics en el formulario «Registrar mi peso», con el campo cuando el 422 lo trae.
// - profileError, profileSaveError y passwordSaveError (S10-F4): GET /me, PATCH /me (con el campo cuando el 422 lo trae) y POST /me/password.
// - wodDetailError: GET /me/wod-today (la descripción; el WOD se ve igual con su título).
import { API_ERROR_CODES, CLIENT_ERROR_CODES } from "../../core/api/errorCodes";
import { isApiError, type ApiError } from "../../core/api/errors";
import {
  HTTP_CONFLICT,
  HTTP_FORBIDDEN,
  HTTP_NOT_FOUND,
  HTTP_SERVICE_UNAVAILABLE,
  HTTP_TOO_MANY,
  HTTP_UNPROCESSABLE,
} from "../../core/api/status";
import {
  connectionMessage,
  statusMessage,
  toScreenError,
  waitText,
} from "../../shared/lib/apiMessages";
import { SESSION_CHANGED_MESSAGE } from "./api";
import { WEIGHT_MESSAGES, type RejectReason } from "./schemas";

export const PORTAL_ERROR_MESSAGES = {
  homeFailed: "No pudimos cargar tu inicio. Intenta de nuevo en un momento.",
  noMemberProfile: "Esta cuenta no tiene un perfil de socio.",
  tooManyReads: (wait: string): string =>
    `Hiciste muchas consultas seguidas. Espera ${wait} e intenta de nuevo.`,
  membershipFailed:
    "No pudimos cargar tu membresía. Intenta de nuevo en un momento.",
  paymentsFailed:
    "No pudimos cargar tus pagos. Intenta de nuevo en un momento.",
  morePaymentsFailed: "No pudimos cargar más pagos. Intenta de nuevo.",
  wodDetailFailed: "No pudimos cargar el detalle del WOD.",
  resultsFailed:
    "No pudimos cargar tus resultados. Intenta de nuevo en un momento.",
  moreResultsFailed: "No pudimos cargar más resultados. Intenta de nuevo.",
  todayFailed:
    "No pudimos cargar el WOD de hoy. Intenta de nuevo en un momento.",
} as const;

export const PROGRESS_ERROR_MESSAGES = {
  recordsFailed:
    "No pudimos cargar tus récords. Intenta de nuevo en un momento.",
  rmsFailed: "No pudimos cargar tus RMs. Intenta de nuevo en un momento.",
  benchmarksFailed:
    "No pudimos cargar tus benchmarks. Intenta de nuevo en un momento.",
  seriesFailed: "No pudimos cargar tus intentos de este benchmark.",
  metricsFailed:
    "No pudimos cargar tus medidas. Intenta de nuevo en un momento.",
  moreFailed: "No pudimos cargar más filas. Intenta de nuevo.",
  consentRead:
    "Para ver tus medidas necesitamos tu autorización de datos. Pídela en recepción y vuelve a intentarlo.",
  cryptoDown:
    "Tus medidas están cifradas y el servicio que las abre no está disponible por ahora. Intenta de nuevo en unos minutos.",
} as const;

export const WEIGHT_SAVE_MESSAGES = {
  consent:
    "Para guardar tus medidas necesitamos tu autorización de datos. Pídela en recepción y vuelve a intentarlo.",
  exists:
    "Ya registraste tu peso de ese día. Si te equivocaste, pídele al coach que lo anule y vuelve a registrarlo.",
  invalid: "El servidor no aceptó la medida. Revisa el peso y la fecha.",
  cryptoDown:
    "Tu peso se guarda cifrado y el servicio que lo cifra no está disponible por ahora. Intenta de nuevo en unos minutos.",
  forbidden: "Esta cuenta no tiene un perfil de socio.",
  tooMany: (wait: string): string =>
    `Registraste muchas medidas seguidas. Espera ${wait} e intenta de nuevo.`,
  failed: "No pudimos guardar tu peso. Intenta de nuevo en un momento.",
} as const;

export const SUBMIT_MESSAGES = {
  exists: "Ya tienes un resultado de este WOD. Actualizamos tu lista.",
  window:
    "Solo puedes enviar el resultado del WOD de hoy o de los últimos 7 días.",
  invalid:
    "Revisa la marca: el servidor no la aceptó. Corrígela y vuelve a enviar.",
  notScored: "Este WOD no registra resultados.",
  notFound: "Este WOD ya no existe. Actualiza la página.",
  forbidden: "Esta cuenta no tiene un perfil de socio.",
  tooMany: (wait: string): string =>
    `Enviaste muchos resultados seguidos. Espera ${wait} e intenta de nuevo.`,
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
  toScreenError(
    error,
    (e) =>
      statusMessage(e, {
        forbidden: M.noMemberProfile,
        tooMany: M.tooManyReads,
        generic,
      }),
    generic,
  );

export const homeError = (error: unknown): ApiError | null =>
  readError(error, M.homeFailed);
export const membershipBoxError = (error: unknown): ApiError | null =>
  readError(error, M.membershipFailed);
export const paymentsError = (error: unknown): ApiError | null =>
  readError(error, M.paymentsFailed);
export const morePaymentsError = (error: unknown): ApiError | null =>
  readError(error, M.morePaymentsFailed);
export const wodDetailError = (error: unknown): ApiError | null =>
  readError(error, M.wodDetailFailed);
export const resultsError = (error: unknown): ApiError | null =>
  readError(error, M.resultsFailed);
export const moreResultsError = (error: unknown): ApiError | null =>
  readError(error, M.moreResultsFailed);
const P = PROGRESS_ERROR_MESSAGES;
export const recordsError = (error: unknown): ApiError | null =>
  readError(error, P.recordsFailed);
export const rmsError = (error: unknown): ApiError | null =>
  readError(error, P.rmsFailed);
export const benchmarksError = (error: unknown): ApiError | null =>
  readError(error, P.benchmarksFailed);
export const seriesError = (error: unknown): ApiError | null =>
  readError(error, P.seriesFailed);
export const moreProgressError = (error: unknown): ApiError | null =>
  readError(error, P.moreFailed);

const isCryptoDown = (error: ApiError): boolean =>
  error.status === HTTP_SERVICE_UNAVAILABLE &&
  error.code === API_ERROR_CODES.cryptoUnavailable;

/** Las medidas están cifradas: sin autorización de datos (409) o con el custodio sellado (503) la pantalla lo explica en lugar de un fallo genérico. */
export function metricsError(error: unknown): ApiError | null {
  return toScreenError(
    error,
    (e) => {
      if (
        e.status === HTTP_CONFLICT &&
        e.code === API_ERROR_CODES.consentRequired
      )
        return P.consentRead;
      if (isCryptoDown(e)) return P.cryptoDown;
      return statusMessage(e, {
        forbidden: M.noMemberProfile,
        tooMany: M.tooManyReads,
        generic: P.metricsFailed,
      });
    },
    P.metricsFailed,
  );
}

export const todayError = (error: unknown): ApiError | null =>
  readError(error, M.todayFailed);

export interface WeightSaveError {
  message: string;
  /** El campo del formulario al que pertenece el error (un 422 del api), si lo trae. */
  field?: "weight_kg" | "measured_on";
}

/** El error de «Registrar mi peso» en palabras de la pantalla: nunca el texto del api. */
export function weightSaveError(error: unknown): WeightSaveError {
  const W = WEIGHT_SAVE_MESSAGES;
  if (!isApiError(error)) return { message: W.failed };
  const connection = connectionMessage(error);
  if (connection !== null) return { message: connection };
  if (error.status === HTTP_CONFLICT) {
    if (error.code === API_ERROR_CODES.consentRequired)
      return { message: W.consent };
    return {
      message:
        error.code === API_ERROR_CODES.metricExistsForDay ? W.exists : W.failed,
    };
  }
  if (error.status === HTTP_UNPROCESSABLE) {
    if (error.field === "weight_g")
      return { message: WEIGHT_MESSAGES.weight, field: "weight_kg" };
    if (error.field === "measured_on")
      return { message: WEIGHT_MESSAGES.date, field: "measured_on" };
    return { message: W.invalid };
  }
  if (isCryptoDown(error)) return { message: W.cryptoDown };
  if (error.status === HTTP_FORBIDDEN) return { message: W.forbidden };
  if (error.status === HTTP_TOO_MANY)
    return { message: W.tooMany(waitText(error.retryAfterS)) };
  return { message: W.failed };
}

/** El mensaje de un envío fallido; el formulario lo muestra dentro (`role="alert"`). */
export function submitMessage(error: unknown): string {
  if (!isApiError(error)) return SUBMIT_MESSAGES.failed;
  const connection = connectionMessage(error);
  if (connection !== null) return connection;
  if (error.status === HTTP_CONFLICT) return SUBMIT_MESSAGES.exists;
  if (error.status === HTTP_UNPROCESSABLE) {
    if (error.code === API_ERROR_CODES.wodNotScored)
      return SUBMIT_MESSAGES.notScored;
    return error.field === "wod_id"
      ? SUBMIT_MESSAGES.window
      : SUBMIT_MESSAGES.invalid;
  }
  if (error.status === HTTP_NOT_FOUND) return SUBMIT_MESSAGES.notFound;
  if (error.status === HTTP_FORBIDDEN) return SUBMIT_MESSAGES.forbidden;
  if (error.status === HTTP_TOO_MANY)
    return SUBMIT_MESSAGES.tooMany(waitText(error.retryAfterS));
  return SUBMIT_MESSAGES.failed;
}

export const PROFILE_ERROR_MESSAGES = {
  readFailed: "No pudimos cargar tus datos. Intenta de nuevo en un momento.",
  cryptoRead:
    "Tus datos están cifrados y el servicio que los abre no está disponible por ahora. Intenta de nuevo en unos minutos.",
  saveFailed: "No pudimos guardar tus datos. Intenta de nuevo en un momento.",
  cryptoSave:
    "Tus datos se guardan cifrados y el servicio que los cifra no está disponible por ahora. Intenta de nuevo en unos minutos.",
  conflict:
    "Tu ficha no admite cambios en este momento. Pregunta en recepción.",
  phone: "El servidor no aceptó el teléfono. Revísalo: solo números.",
  email: "El servidor no aceptó el correo. Revísalo e intenta de nuevo.",
  contact:
    "El servidor no aceptó el contacto de emergencia. Revisa el nombre, el teléfono y el parentesco.",
  invalid: "El servidor no aceptó los datos. Revísalos e intenta de nuevo.",
  forbidden: "Esta cuenta no tiene un perfil de socio.",
  tooMany: (wait: string): string =>
    `Hiciste muchos cambios seguidos. Espera ${wait} e intenta de nuevo.`,
} as const;

const PE = PROFILE_ERROR_MESSAGES;

/** GET /me: el 503 del custodio de llaves se explica (los datos están cifrados). */
export function profileError(error: unknown): ApiError | null {
  return toScreenError(
    error,
    (e) =>
      isCryptoDown(e)
        ? PE.cryptoRead
        : statusMessage(e, {
            forbidden: M.noMemberProfile,
            tooMany: M.tooManyReads,
            generic: PE.readFailed,
          }),
    PE.readFailed,
  );
}

const CONTACT_FIELDS: Readonly<Record<string, "contactName" | "contactPhone" | "contactRelationship">> = {
  "emergency_contact.name": "contactName",
  "emergency_contact.phone": "contactPhone",
  "emergency_contact.relationship": "contactRelationship",
};

export interface ProfileSaveError {
  message: string;
  /** El campo del formulario al que pertenece el error (un 422 del api), si lo trae. */
  field?: "phone" | "email" | "contactName" | "contactPhone" | "contactRelationship";
}

/** El error de «Guardar» en «Mis datos» en palabras de la pantalla: nunca el texto del api. */
export function profileSaveError(error: unknown): ProfileSaveError {
  if (!isApiError(error)) return { message: PE.saveFailed };
  const connection = connectionMessage(error);
  if (connection !== null) return { message: connection };
  if (error.status === HTTP_UNPROCESSABLE) {
    if (error.field === "phone") return { message: PE.phone, field: "phone" };
    if (error.field === "email") return { message: PE.email, field: "email" };
    const sub = CONTACT_FIELDS[error.field ?? ""];
    if (sub) return { message: PE.contact, field: sub };
    if (error.field?.startsWith("emergency_contact") === true)
      return { message: PE.contact };
    return { message: PE.invalid };
  }
  if (error.status === HTTP_CONFLICT) return { message: PE.conflict };
  if (isCryptoDown(error)) return { message: PE.cryptoSave };
  if (error.status === HTTP_FORBIDDEN) return { message: PE.forbidden };
  if (error.status === HTTP_TOO_MANY)
    return { message: PE.tooMany(waitText(error.retryAfterS)) };
  return { message: PE.saveFailed };
}

export const PASSWORD_SAVE_MESSAGES = {
  currentWrong:
    "La contraseña actual no es correcta. Revísala e intenta de nuevo.",
  rejected: "El servidor no aceptó esta contraseña. Elige otra.",
  newRejected:
    "Esa contraseña no se acepta: es muy común o muy parecida a la actual. Elige otra.",
  forbidden: "Esta cuenta no tiene un perfil de socio.",
  tooMany: (wait: string): string =>
    `Hiciste muchos intentos seguidos. Espera ${wait} e intenta de nuevo.`,
  failed:
    "No pudimos cambiar tu contraseña. Revisa lo escrito e intenta de nuevo en un momento.",
} as const;

export interface PasswordSaveError {
  message: string;
  /** El campo de la contraseña al que pertenece el error (un 422 del api), si lo trae. */
  field?: "currentPassword" | "newPassword";
}

/** El error de «Cambiar contraseña»: el 429 dice cuánto esperar; el 422 va bajo su campo. */
export function passwordSaveError(error: unknown): PasswordSaveError {
  const S = PASSWORD_SAVE_MESSAGES;
  if (!isApiError(error)) return { message: S.failed };
  if (error.code === CLIENT_ERROR_CODES.sessionChanged)
    return { message: SESSION_CHANGED_MESSAGE };
  const connection = connectionMessage(error);
  if (connection !== null) return { message: connection };
  if (error.status === HTTP_UNPROCESSABLE) {
    if (error.field === "current_password")
      return { message: S.currentWrong, field: "currentPassword" };
    if (error.field === "new_password")
      return { message: S.newRejected, field: "newPassword" };
    return { message: S.rejected };
  }
  if (error.status === HTTP_FORBIDDEN) return { message: S.forbidden };
  if (error.status === HTTP_TOO_MANY)
    return { message: S.tooMany(waitText(error.retryAfterS)) };
  return { message: S.failed };
}

