// S10-F5 (US-193, US-194): los errores de los avisos y del push en palabras de la pantalla; nunca el texto del api.
import { API_ERROR_CODES, CLIENT_ERROR_CODES } from "../../core/api/errorCodes";
import { ApiError, GENERIC_MESSAGES } from "../../core/api/errors";
import {
  channelSaveError,
  channelsError,
  isSubscriptionGone,
  moreNoticesError,
  noticesError,
  NOTICE_ERROR_MESSAGES,
  pushDisableError,
  pushEnableError,
  PUSH_ERROR_MESSAGES,
} from "./noticeErrors";

const fail = (status: number, code = "x", retryAfterS?: number): ApiError => new ApiError({ status, code, message: "Mensaje del api.", retryAfterS });

describe("noticeErrors · lecturas", () => {
  it.each([
    [channelsError, NOTICE_ERROR_MESSAGES.channelsFailed],
    [noticesError, NOTICE_ERROR_MESSAGES.noticesFailed],
    [moreNoticesError, NOTICE_ERROR_MESSAGES.moreNoticesFailed],
  ])("un 500 dice qué pasó (%o)", (reader, generic) => {
    expect(reader(fail(500))?.message).toBe(generic);
    expect(reader(null)).toBeNull();
    expect(reader(new Error("x"))?.message).toBe(generic);
    expect(reader(fail(403))?.message).toBe(NOTICE_ERROR_MESSAGES.forbidden);
  });
});

describe("channelSaveError", () => {
  it("409 de autorización: la pide en recepción", () => {
    expect(channelSaveError(fail(409, API_ERROR_CODES.consentRequired))).toBe(NOTICE_ERROR_MESSAGES.consent);
  });

  it("un 409 de otro código, un 500 y un error ajeno: fallo genérico", () => {
    expect(channelSaveError(fail(409, "otro"))).toBe(NOTICE_ERROR_MESSAGES.saveFailed);
    expect(channelSaveError(fail(500))).toBe(NOTICE_ERROR_MESSAGES.saveFailed);
    expect(channelSaveError(new Error("x"))).toBe(NOTICE_ERROR_MESSAGES.saveFailed);
  });

  it("403 y 429 con la espera, y sin respuesta el mensaje de conexión", () => {
    expect(channelSaveError(fail(403))).toBe(NOTICE_ERROR_MESSAGES.forbidden);
    expect(channelSaveError(fail(429, "rate_limited", 30))).toBe(NOTICE_ERROR_MESSAGES.tooMany("30 segundos"));
    expect(channelSaveError(fail(0, CLIENT_ERROR_CODES.unknown))).toBe(GENERIC_MESSAGES.network_error);
  });
});

describe("pushEnableError", () => {
  const P = PUSH_ERROR_MESSAGES;

  it.each([
    [fail(409, API_ERROR_CODES.consentRequired), P.consent],
    [fail(409, API_ERROR_CODES.pushEndpointInUse), P.inUse],
    [fail(409, "otro"), P.enableFailed],
    [fail(422, "validation_error"), P.unsupportedService],
    [fail(503, API_ERROR_CODES.pushUnavailable), P.unavailable],
    [fail(503, "otro"), P.enableFailed],
    [fail(403), NOTICE_ERROR_MESSAGES.forbidden],
    [fail(429, "rate_limited", 20), NOTICE_ERROR_MESSAGES.tooMany("20 segundos")],
    [fail(500), P.enableFailed],
    [new Error("push service error"), P.enableFailed],
    [fail(0, CLIENT_ERROR_CODES.unknown), GENERIC_MESSAGES.network_error],
  ])("%o dice %s", (error, message) => {
    expect(pushEnableError(error)).toBe(message);
  });
});

describe("pushDisableError e isSubscriptionGone", () => {
  it.each([
    [fail(403), NOTICE_ERROR_MESSAGES.forbidden],
    [fail(429, "rate_limited"), NOTICE_ERROR_MESSAGES.tooMany("un momento")],
    [fail(500), PUSH_ERROR_MESSAGES.disableFailed],
    [new Error("x"), PUSH_ERROR_MESSAGES.disableFailed],
    [fail(0, CLIENT_ERROR_CODES.unknown), GENERIC_MESSAGES.network_error],
  ])("%o dice %s", (error, message) => {
    expect(pushDisableError(error)).toBe(message);
  });

  it("solo el 404 `push_subscription_not_found` cuenta como «ya no estaba»", () => {
    expect(isSubscriptionGone(fail(404, API_ERROR_CODES.pushSubscriptionNotFound))).toBe(true);
    expect(isSubscriptionGone(fail(404, "otro"))).toBe(false);
    expect(isSubscriptionGone(fail(500, API_ERROR_CODES.pushSubscriptionNotFound))).toBe(false);
    expect(isSubscriptionGone(new Error("x"))).toBe(false);
  });
});
