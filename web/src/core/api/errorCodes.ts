// Revisión del Sprint 2 (M7 de la revisión general, parte front): los `code` del envelope de
// error que el front reconoce, en un solo lugar. Antes vivían como strings sueltos en cada
// pantalla. errorCodes.test.ts comprueba que cada código de API_ERROR_CODES existe como
// literal en api/src: si el backend renombra uno, la prueba falla antes que la pantalla.
// - API_ERROR_CODES: los que emite el api (core/errors.py, core/security.py y los
//   exceptions.py de cada módulo).
// - CLIENT_ERROR_CODES: los que arma el propio front (sin respuesta, respuesta inválida...).
export const API_ERROR_CODES = {
  // core
  unauthorized: "unauthorized",
  tokenExpired: "token_expired",
  forbidden: "forbidden",
  notFound: "not_found",
  validationError: "validation_error",
  rateLimited: "rate_limited",
  // S7-D41: el modo quiosco del servidor niega la ruta (403).
  kioskMode: "kiosk_mode",
  invalidPassword: "invalid_password",
  internalError: "internal_error",
  passwordChangeRequired: "password_change_required",
  tooLong: "too_long",
  // auth y usuarios
  invalidCredentials: "invalid_credentials",
  invalidRefresh: "invalid_refresh",
  invalidToken: "invalid_token",
  emailTaken: "email_taken",
  lastAdmin: "last_admin",
  cannotLockSelf: "cannot_lock_self",
  alreadyLocked: "already_locked",
  notLocked: "not_locked",
  userNotEligible: "user_not_eligible",
  userNotFound: "user_not_found",
  // S10-A3 (US-185): cuenta de portal del socio; `member_not_found` ya existe más abajo.
  portalAccountExists: "portal_account_exists",
  memberEmailMissing: "member_email_missing",
  // configuración
  versionConflict: "version_conflict",
  sectionNotAvailable: "section_not_available",
  // avisos (S8-V5b): abrir WhatsApp de un socio sin teléfono (422)
  memberWithoutPhone: "member_without_phone",
  // S9-X1 (L4): teléfono que no es un celular (p. ej. un fijo con indicativo) aunque can_whatsapp sea true (422).
  invalidPhone: "invalid_phone",
  // S9-D45: omitir un aviso que una pasada del job está enviando (409).
  notificationInFlight: "notification_in_flight",
  // S9-D29: registrar medidas de un socio sin autorización de datos (409; athletes/exceptions.py).
  consentRequired: "consent_required",
  // S10-F5 (US-194): el push web del socio (notifications/exceptions.py y members/exceptions.py).
  pushUnavailable: "push_unavailable",
  pushEndpointInUse: "push_endpoint_in_use",
  pushSubscriptionNotFound: "push_subscription_not_found",
  // S10-F3 (US-191): una segunda medida propia el mismo día (409; athletes/exceptions.py).
  metricExistsForDay: "metric_exists_for_day",
  // S9-F1 (S9-D15, S9-D13): mostrar o anular una medición anulada (409; athletes/exceptions.py).
  metricVoided: "metric_voided",
  metricAlreadyVoided: "metric_already_voided",
  // S9-B1 (L1): el mismo récord manual dos veces (409; athletes/exceptions.py).
  recordDuplicate: "record_duplicate",
  // S9-B5 (S9-D13): invalidar un récord manual (athletes/exceptions.py).
  recordNotFound: "record_not_found",
  recordIsDerived: "record_is_derived",
  recordAlreadyInvalidated: "record_already_invalidated",
  // socios y planes
  memberDocumentDuplicated: "member_document_duplicated",
  memberNotFound: "member_not_found",
  planNameDuplicated: "plan_name_duplicated",
  planNotFound: "plan_not_found",
  // S3-F3: la base no dio el candado a tiempo (503, S3-D67; core/db.py).
  busy: "busy",
  // S5-F5: el custodio de llaves está sellado o inalcanzable (503, S5-D14; core/errors.py).
  cryptoUnavailable: "crypto_unavailable",
  // S5-F4: exportaciones CSV (S5-D41, S5-D82; core/export.py).
  exportInProgress: "export_in_progress",
  exportTooLarge: "export_too_large",
  // S3-F3: membresías (vender y renovar, US-084, US-088).
  memberInactive: "member_inactive",
  planInvalid: "plan_invalid",
  planInactive: "plan_inactive",
  startDateTooRetroactive: "start_date_too_retroactive",
  startDateTooFar: "start_date_too_far",
  membershipConflict: "membership_conflict",
  membershipOverlap: "membership_overlap",
  futureMembershipExists: "future_membership_exists",
  membershipNotFound: "membership_not_found",
  // S3-F3: pagos (primer pago de la venta, US-085; S3-D41).
  paymentExceedsBalance: "payment_exceeds_balance",
  paymentPossibleDuplicate: "payment_possible_duplicate",
  paymentLimitReached: "payment_limit_reached",
  paidAtTooRetroactive: "paid_at_too_retroactive",
  // S3-F4: registrar y anular pagos (US-095, US-097; payments/exceptions.py).
  membershipCancelled: "membership_cancelled",
  paymentNotFound: "payment_not_found",
  paymentAlreadyVoided: "payment_already_voided",
  // S3-F5: congelar y anular membresías (US-089, US-090; D14, memberships/exceptions.py).
  membershipNotFreezable: "membership_not_freezable",
  freezeAlreadyScheduled: "freeze_already_scheduled",
  freezeLimitReached: "freeze_limit_reached",
  freezeDaysExceeded: "freeze_days_exceeded",
  freezeTooRetroactive: "freeze_too_retroactive",
  freezeOutsideValidity: "freeze_outside_validity",
  overlapsFutureMembership: "overlaps_future_membership",
  membershipAlreadyCancelled: "membership_already_cancelled",
  // S3-F1: revelar, editar, dar de baja y reactivar socios (US-074 a US-076; members/exceptions.py).
  forbiddenField: "forbidden_field",
  memberDeactivated: "member_deactivated",
  memberAlreadyDeactivated: "member_already_deactivated",
  memberNotDeactivated: "member_not_deactivated",
  consentCannotBeWithdrawn: "consent_cannot_be_withdrawn",
  // S4A-F1: auditoría (US-103, US-104; audit/exceptions.py, S4A-D35).
  verificationRunning: "verification_running",
  auditEntryNotFound: "audit_entry_not_found",
  // S4A-F4: dar de baja un plan con membresías activas (US-082; plans/exceptions.py, S4A-D24).
  planHasActiveMemberships: "plan_has_active_memberships",
  // S6-F4: subir la foto o la autorización firmada (attachments/exceptions.py, members/exceptions.py).
  fileTooLarge: "file_too_large",
  unsupportedType: "unsupported_type",
  uploadTimeout: "upload_timeout",
  privacyVersionMissing: "privacy_version_missing",
  // S7-F2 y S7-F3: franjas y sesiones de clases (classes/exceptions.py).
  slotConflict: "slot_conflict",
  coachInvalid: "coach_invalid",
  slotNotFound: "slot_not_found",
  sessionNotFound: "session_not_found",
  sessionAlreadyCancelled: "session_already_cancelled",
  sessionFinished: "session_finished",
  sessionDuplicate: "session_duplicate",
  // S7-F4: check-in y quitar asistencia (classes/exceptions.py).
  alreadyCheckedIn: "already_checked_in",
  sessionCancelled: "session_cancelled",
  attendanceNotFound: "attendance_not_found",
  attendanceLocked: "attendance_locked",
  // S8-F1: catálogo de movimientos y benchmarks (wods/exceptions.py).
  movementExists: "movement_exists",
  movementNotFound: "movement_not_found",
  benchmarkExists: "benchmark_exists",
  benchmarkNotFound: "benchmark_not_found",
  scoreTypeLocked: "score_type_locked",
  // S9-B2: récords personales vivos bloquean la unidad y el tipo de marca (wods/exceptions.py).
  lockedByRecords: "locked_by_records",
  // S8-F2: WODs (wods/exceptions.py).
  wodNotFound: "wod_not_found",
  wodDateTaken: "wod_date_taken",
  scoreTypeMismatch: "score_type_mismatch",
  lockedByResults: "locked_by_results",
  // S8-F3 y S8-F4: resultados (results/exceptions.py).
  wodNotScored: "wod_not_scored",
  resultExists: "result_exists",
  invalidSupersedes: "invalid_supersedes",
  leaderboardTooLarge: "leaderboard_too_large",
  resultNotFound: "result_not_found",
  resultAlreadyVoided: "result_already_voided",
  resultNotVoidable: "result_not_voidable",
} as const;

/** S3-F3: mensaje genérico del 503 `busy` (S3-D67); toda pantalla lo muestra igual. */
export const BUSY_MESSAGE = "El sistema está ocupado; intenta de nuevo.";

export const CLIENT_ERROR_CODES = {
  networkError: "network_error",
  timeout: "timeout",
  invalidResponse: "invalid_response",
  /** La sesión cambió mientras se guardaba la contraseña (S2-D37). */
  sessionChanged: "session_changed",
  /** La sección de configuración todavía no se leyó. */
  notLoaded: "not_loaded",
  /** Un error que no vino del cliente del api. */
  unknown: "unknown",
  /** S5-F4: una descarga cuyo Content-Type no es PDF ni CSV. */
  unexpectedContentType: "unexpected_content_type",
} as const;

export type ApiErrorCode = (typeof API_ERROR_CODES)[keyof typeof API_ERROR_CODES];
export type ClientErrorCode = (typeof CLIENT_ERROR_CODES)[keyof typeof CLIENT_ERROR_CODES];
