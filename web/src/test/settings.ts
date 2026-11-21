// Datos de prueba de las secciones de configuración (S2-F5). Imitan las respuestas de
// GET /settings/{gym|privacy|memberships}: defaults con version 0 y updated_* nulos.
import type { ChannelsSettings, ClassesSettings, GymSettings, HoursSettings, MembershipsSettings, PaymentMethodsSettings, PrivacyView, SettingsSection, TvView } from "../features/system/api";
import type { MockReply } from "./server";

export const ADMIN_ID = "00000000-0000-4000-8000-000000000001";

export function gymSection(value: Partial<GymSettings> = {}, version = 0): SettingsSection<"gym"> {
  return {
    key: "gym",
    value: { name: "APEX", nit: null, address: null, city: null, phone: null, whatsapp: null, email: null, ...value },
    version,
    updated_at: version === 0 ? null : "2026-10-21T15:00:00Z",
    updated_by: version === 0 ? null : ADMIN_ID,
  };
}

export function privacySection(value: Partial<PrivacyView> = {}, version = 0): SettingsSection<"privacy"> {
  return {
    key: "privacy",
    value: { policy_version: null, policy_text: null, retention_years: 5, consent_required_from: null, ...value },
    version,
    updated_at: version === 0 ? null : "2026-10-21T15:00:00Z",
    updated_by: version === 0 ? null : ADMIN_ID,
  };
}

export function membershipsSection(value: Partial<MembershipsSettings> = {}, version = 0): SettingsSection<"memberships"> {
  return {
    key: "memberships",
    value: { expiring_days: 7, max_freeze_days_per_membership: 30, max_freezes_per_membership: 2, max_retroactive_days: 7, ...value },
    version,
    updated_at: version === 0 ? null : "2026-10-21T15:00:00Z",
    updated_by: version === 0 ? null : ADMIN_ID,
  };
}

export const CONFLICT_REPLY: MockReply = {
  status: 409,
  body: { error: { code: "version_conflict", message: "Otra persona cambió esta sección. Recarga para ver los cambios." } },
};

export function fieldErrorReply(field: string): MockReply {
  return { status: 422, body: { error: { code: "invalid_settings", message: `El campo ${field} no es válido.`, field } } };
}

export const SERVER_ERROR_REPLY: MockReply = {
  status: 500,
  body: { error: { code: "internal_error", message: "Ocurrió un error inesperado. Intenta de nuevo." } },
};

/** Promesa que la prueba resuelve a mano (para ver el estado "guardando"). */
export function deferred<T>(): { promise: Promise<T>; resolve: (value: T) => void } {
  let resolve: (value: T) => void = () => undefined;
  const promise = new Promise<T>((r) => {
    resolve = r;
  });
  return { promise, resolve };
}

/** S3-F4: GET /settings/payment_methods con las etiquetas por defecto (D24). */
export function paymentMethodsSection(value: Partial<PaymentMethodsSettings> = {}, version = 0): SettingsSection<"payment_methods"> {
  return {
    key: "payment_methods",
    value: {
      cash: { label: "Efectivo", hint: "" },
      nequi: { label: "Nequi", hint: "" },
      breb: { label: "Bre-B", hint: "" },
      ...value,
    },
    version,
    updated_at: version === 0 ? null : "2026-10-21T15:00:00Z",
    updated_by: version === 0 ? null : ADMIN_ID,
  };
}

/** S5-F2 · US-122: GET /settings/channels con todo apagado (default del api) y credentials_present de S5-D204. */
export function channelsSection(
  value: Partial<ChannelsSettings> = {},
  version = 0,
  credentials: { email: boolean; telegram: boolean } = { email: true, telegram: false },
): SettingsSection<"channels"> {
  return {
    key: "channels",
    value: {
      email: { enabled: false, sender_name: "APEX", reply_to: null },
      whatsapp: { enabled: false, country_code: "57" },
      telegram: { enabled: false },
      push: { enabled: false, send_interval_s: 300 },
      ...value,
    },
    version,
    updated_at: version === 0 ? null : "2026-10-21T15:00:00Z",
    updated_by: version === 0 ? null : ADMIN_ID,
    credentials_present: credentials,
  };
}

/** S7-F1 · US-154: GET /settings/hours; sin configurar los siete días llegan vacíos (= cerrado). */
export function hoursSection(value: Partial<HoursSettings> = {}, version = 0): SettingsSection<"hours"> {
  return {
    key: "hours",
    value: { monday: [], tuesday: [], wednesday: [], thursday: [], friday: [], saturday: [], sunday: [], ...value },
    version,
    updated_at: version === 0 ? null : "2026-10-21T15:00:00Z",
    updated_by: version === 0 ? null : ADMIN_ID,
  };
}

/** S7-F1 · US-154: GET /settings/classes con los valores por omisión (15 y 30). */
export function classesSection(value: Partial<ClassesSettings> = {}, version = 0): SettingsSection<"classes"> {
  return {
    key: "classes",
    value: { default_capacity: 15, checkin_window_min: 30, ...value },
    version,
    updated_at: version === 0 ? null : "2026-10-21T15:00:00Z",
    updated_by: version === 0 ? null : ADMIN_ID,
  };
}

/** S8-F5 · US-175: GET /settings/tv (TvSectionOut): la vista sin el hash; `has_token` dice si hay token. */
export function tvSection(value: Partial<TvView> = {}, version = 0): SettingsSection<"tv"> {
  return {
    key: "tv",
    value: { has_token: false, refresh_seconds: 30, rotated_at: null, show_leaderboard: true, token_last4: null, ...value },
    version,
    updated_at: version === 0 ? null : "2026-10-21T15:00:00Z",
    updated_by: version === 0 ? null : ADMIN_ID,
  };
}
