// S10-F5 (cobertura del portal): los errores del portal en palabras de la pantalla. Cada rama dice lo que el socio lee;
// nunca el texto técnico del api ("Mensaje del api.").
import { API_ERROR_CODES, CLIENT_ERROR_CODES } from "../../core/api/errorCodes";
import { ApiError, GENERIC_MESSAGES } from "../../core/api/errors";
import { SESSION_CHANGED_MESSAGE } from "./api";
import {
  benchmarksError,
  homeError,
  membershipBoxError,
  metricsError,
  moreProgressError,
  morePaymentsError,
  moreResultsError,
  passwordSaveError,
  paymentsError,
  PASSWORD_SAVE_MESSAGES,
  PORTAL_ERROR_MESSAGES,
  PROFILE_ERROR_MESSAGES,
  profileError,
  profileSaveError,
  PROGRESS_ERROR_MESSAGES,
  recordsError,
  resultsError,
  rmsError,
  seriesError,
  submitMessage,
  SUBMIT_MESSAGES,
  todayError,
  weightSaveError,
  WEIGHT_SAVE_MESSAGES,
  wodDetailError,
} from "./portalErrors";
import { WEIGHT_MESSAGES } from "./schemas";

const fail = (
  status: number,
  code = "x",
  extra: { field?: string; retryAfterS?: number } = {},
): ApiError => new ApiError({ status, code, message: "Mensaje del api.", ...extra });

describe("portalErrors · lecturas", () => {
  const readers = [
    [homeError, PORTAL_ERROR_MESSAGES.homeFailed],
    [membershipBoxError, PORTAL_ERROR_MESSAGES.membershipFailed],
    [paymentsError, PORTAL_ERROR_MESSAGES.paymentsFailed],
    [morePaymentsError, PORTAL_ERROR_MESSAGES.morePaymentsFailed],
    [wodDetailError, PORTAL_ERROR_MESSAGES.wodDetailFailed],
    [resultsError, PORTAL_ERROR_MESSAGES.resultsFailed],
    [moreResultsError, PORTAL_ERROR_MESSAGES.moreResultsFailed],
    [todayError, PORTAL_ERROR_MESSAGES.todayFailed],
    [recordsError, PROGRESS_ERROR_MESSAGES.recordsFailed],
    [rmsError, PROGRESS_ERROR_MESSAGES.rmsFailed],
    [benchmarksError, PROGRESS_ERROR_MESSAGES.benchmarksFailed],
    [seriesError, PROGRESS_ERROR_MESSAGES.seriesFailed],
    [moreProgressError, PROGRESS_ERROR_MESSAGES.moreFailed],
    [metricsError, PROGRESS_ERROR_MESSAGES.metricsFailed],
    [profileError, PROFILE_ERROR_MESSAGES.readFailed],
  ] as const;

  it.each(readers)("un 500 de %o dice qué pasó, sin el texto del api", (reader, generic) => {
    expect(reader(fail(500))?.message).toBe(generic);
  });

  it.each(readers)("sin error no hay mensaje (%o)", (reader) => {
    expect(reader(null)).toBeNull();
  });

  it.each(readers)("un error ajeno al cliente del api usa el mensaje de la pantalla (%o)", (reader, generic) => {
    expect(reader(new Error("boom"))?.message).toBe(generic);
  });

  it.each(readers)("un 403 dice que la cuenta no es de un socio (%o)", (reader) => {
    expect(reader(fail(403))?.message).toBe(PORTAL_ERROR_MESSAGES.noMemberProfile);
  });

  it.each(readers)("un 429 dice cuánto esperar (%o)", (reader) => {
    expect(reader(fail(429, "rate_limited", { retryAfterS: 30 }))?.message).toBe(
      PORTAL_ERROR_MESSAGES.tooManyReads("30 segundos"),
    );
  });

  it("sin respuesta del servidor, el mensaje de conexión", () => {
    expect(homeError(fail(0, CLIENT_ERROR_CODES.unknown))?.message).toBe(GENERIC_MESSAGES.network_error);
  });
});

describe("metricsError · medidas cifradas", () => {
  it("sin autorización de datos (409) pide la autorización en recepción", () => {
    expect(metricsError(fail(409, API_ERROR_CODES.consentRequired))?.message).toBe(PROGRESS_ERROR_MESSAGES.consentRead);
  });

  it("con el custodio de llaves sellado (503) explica que están cifradas", () => {
    expect(metricsError(fail(503, API_ERROR_CODES.cryptoUnavailable))?.message).toBe(PROGRESS_ERROR_MESSAGES.cryptoDown);
  });

  it("un 409 de otro código cae en el fallo genérico", () => {
    expect(metricsError(fail(409, "otro"))?.message).toBe(PROGRESS_ERROR_MESSAGES.metricsFailed);
  });
});

describe("profileError · GET /me", () => {
  it("con el custodio sellado explica que los datos están cifrados", () => {
    expect(profileError(fail(503, API_ERROR_CODES.cryptoUnavailable))?.message).toBe(PROFILE_ERROR_MESSAGES.cryptoRead);
  });
});

describe("weightSaveError · Registrar mi peso", () => {
  it("un error ajeno al api: fallo genérico", () => {
    expect(weightSaveError(new Error("x"))).toEqual({ message: WEIGHT_SAVE_MESSAGES.failed });
  });

  it("sin respuesta: mensaje de conexión", () => {
    expect(weightSaveError(fail(0, CLIENT_ERROR_CODES.unknown)).message).toBe(GENERIC_MESSAGES.network_error);
  });

  it("409 de autorización: pide la autorización", () => {
    expect(weightSaveError(fail(409, API_ERROR_CODES.consentRequired)).message).toBe(WEIGHT_SAVE_MESSAGES.consent);
  });

  it("409 de la segunda medida del día: dice que ya registró ese día", () => {
    expect(weightSaveError(fail(409, API_ERROR_CODES.metricExistsForDay)).message).toBe(WEIGHT_SAVE_MESSAGES.exists);
  });

  it("409 de otro código: fallo genérico", () => {
    expect(weightSaveError(fail(409, "otro")).message).toBe(WEIGHT_SAVE_MESSAGES.failed);
  });

  it("422 del peso va bajo el campo del peso", () => {
    expect(weightSaveError(fail(422, "validation_error", { field: "weight_g" }))).toEqual({
      message: WEIGHT_MESSAGES.weight,
      field: "weight_kg",
    });
  });

  it("422 de la fecha va bajo el campo de la fecha", () => {
    expect(weightSaveError(fail(422, "validation_error", { field: "measured_on" }))).toEqual({
      message: WEIGHT_MESSAGES.date,
      field: "measured_on",
    });
  });

  it("422 sin campo: el servidor no aceptó la medida", () => {
    expect(weightSaveError(fail(422)).message).toBe(WEIGHT_SAVE_MESSAGES.invalid);
  });

  it("503 del custodio: explica que el peso se guarda cifrado", () => {
    expect(weightSaveError(fail(503, API_ERROR_CODES.cryptoUnavailable)).message).toBe(WEIGHT_SAVE_MESSAGES.cryptoDown);
  });

  it("403: la cuenta no es de un socio", () => {
    expect(weightSaveError(fail(403)).message).toBe(WEIGHT_SAVE_MESSAGES.forbidden);
  });

  it("429: dice cuánto esperar", () => {
    expect(weightSaveError(fail(429, "rate_limited", { retryAfterS: 1 })).message).toBe(WEIGHT_SAVE_MESSAGES.tooMany("1 segundo"));
  });

  it("otro status: fallo genérico", () => {
    expect(weightSaveError(fail(500)).message).toBe(WEIGHT_SAVE_MESSAGES.failed);
  });
});

describe("submitMessage · Enviar resultado", () => {
  it("un error ajeno al api: fallo genérico", () => {
    expect(submitMessage(new Error("x"))).toBe(SUBMIT_MESSAGES.failed);
  });

  it("sin respuesta: mensaje de conexión", () => {
    expect(submitMessage(fail(0, CLIENT_ERROR_CODES.unknown))).toBe(GENERIC_MESSAGES.network_error);
  });

  it("409: ya tiene un resultado de ese WOD", () => {
    expect(submitMessage(fail(409))).toBe(SUBMIT_MESSAGES.exists);
  });

  it("422 de WOD sin marcas", () => {
    expect(submitMessage(fail(422, API_ERROR_CODES.wodNotScored))).toBe(SUBMIT_MESSAGES.notScored);
  });

  it("422 del campo wod_id: fuera de la ventana de 7 días", () => {
    expect(submitMessage(fail(422, "validation_error", { field: "wod_id" }))).toBe(SUBMIT_MESSAGES.window);
  });

  it("422 de la marca: pide corregirla", () => {
    expect(submitMessage(fail(422, "validation_error", { field: "score" }))).toBe(SUBMIT_MESSAGES.invalid);
  });

  it("404: el WOD ya no existe", () => {
    expect(submitMessage(fail(404))).toBe(SUBMIT_MESSAGES.notFound);
  });

  it("403: la cuenta no es de un socio", () => {
    expect(submitMessage(fail(403))).toBe(SUBMIT_MESSAGES.forbidden);
  });

  it("429: dice cuánto esperar", () => {
    expect(submitMessage(fail(429, "rate_limited", { retryAfterS: 12 }))).toBe(SUBMIT_MESSAGES.tooMany("12 segundos"));
  });

  it("otro status: fallo genérico", () => {
    expect(submitMessage(fail(500))).toBe(SUBMIT_MESSAGES.failed);
  });
});

describe("profileSaveError · Guardar Mis datos", () => {
  const P = PROFILE_ERROR_MESSAGES;

  it("un error ajeno al api: fallo genérico", () => {
    expect(profileSaveError(new Error("x"))).toEqual({ message: P.saveFailed });
  });

  it("sin respuesta: mensaje de conexión", () => {
    expect(profileSaveError(fail(0, CLIENT_ERROR_CODES.unknown)).message).toBe(GENERIC_MESSAGES.network_error);
  });

  it.each([
    ["phone", P.phone, "phone"],
    ["email", P.email, "email"],
    ["emergency_contact.name", P.contact, "contactName"],
    ["emergency_contact.phone", P.contact, "contactPhone"],
    ["emergency_contact.relationship", P.contact, "contactRelationship"],
  ] as const)("422 de %s va bajo su campo", (apiField, message, field) => {
    expect(profileSaveError(fail(422, "validation_error", { field: apiField }))).toEqual({ message, field });
  });

  it("422 del contacto de emergencia sin subcampo: mensaje del contacto sin campo", () => {
    expect(profileSaveError(fail(422, "validation_error", { field: "emergency_contact" }))).toEqual({ message: P.contact });
  });

  it("422 de otro campo: el servidor no aceptó los datos", () => {
    expect(profileSaveError(fail(422, "validation_error", { field: "otro" }))).toEqual({ message: P.invalid });
  });

  it("422 sin campo: el servidor no aceptó los datos", () => {
    expect(profileSaveError(fail(422))).toEqual({ message: P.invalid });
  });

  it("409: la ficha no admite cambios", () => {
    expect(profileSaveError(fail(409)).message).toBe(P.conflict);
  });

  it("503 del custodio: explica que se guardan cifrados", () => {
    expect(profileSaveError(fail(503, API_ERROR_CODES.cryptoUnavailable)).message).toBe(P.cryptoSave);
  });

  it("403: la cuenta no es de un socio", () => {
    expect(profileSaveError(fail(403)).message).toBe(P.forbidden);
  });

  it("429: dice cuánto esperar", () => {
    expect(profileSaveError(fail(429, "rate_limited", { retryAfterS: 5 })).message).toBe(P.tooMany("5 segundos"));
  });

  it("otro status: fallo genérico", () => {
    expect(profileSaveError(fail(500)).message).toBe(P.saveFailed);
  });
});

describe("passwordSaveError · Cambiar contraseña", () => {
  const S = PASSWORD_SAVE_MESSAGES;

  it("un error ajeno al api: fallo genérico", () => {
    expect(passwordSaveError(new Error("x"))).toEqual({ message: S.failed });
  });

  it("sesión cambiada: el aviso de sesión", () => {
    expect(passwordSaveError(fail(0, CLIENT_ERROR_CODES.sessionChanged))).toEqual({ message: SESSION_CHANGED_MESSAGE });
  });

  it("sin respuesta: mensaje de conexión", () => {
    expect(passwordSaveError(fail(0, CLIENT_ERROR_CODES.unknown)).message).toBe(GENERIC_MESSAGES.network_error);
  });

  it("422 de la contraseña actual va bajo su campo", () => {
    expect(passwordSaveError(fail(422, "validation_error", { field: "current_password" }))).toEqual({
      message: S.currentWrong,
      field: "currentPassword",
    });
  });

  it("422 de la nueva contraseña va bajo su campo", () => {
    expect(passwordSaveError(fail(422, "validation_error", { field: "new_password" }))).toEqual({
      message: S.newRejected,
      field: "newPassword",
    });
  });

  it("422 sin campo: el servidor no aceptó la contraseña", () => {
    expect(passwordSaveError(fail(422)).message).toBe(S.rejected);
  });

  it("403: la cuenta no es de un socio", () => {
    expect(passwordSaveError(fail(403)).message).toBe(S.forbidden);
  });

  it("429: dice cuánto esperar", () => {
    expect(passwordSaveError(fail(429, "rate_limited", { retryAfterS: 60 })).message).toBe(S.tooMany("60 segundos"));
  });

  it("otro status: fallo genérico", () => {
    expect(passwordSaveError(fail(500)).message).toBe(S.failed);
  });
});
