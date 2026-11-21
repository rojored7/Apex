// S2-F5 (US-055, US-057, US-058; blueprint F5): lectura y guardado de las secciones de
// configuración que habilita el Sprint 2 (gym, privacy y memberships, S2-D15).
// - GET /settings/{key} con la clave de caché ["settings", key]; la respuesta se valida con
//   Zod antes de usarla (una forma inesperada es un error, no datos).
// - PATCH /settings/{key} reemplaza la sección completa con { value, version }, donde version
//   es la que se leyó (0 si nunca se guardó). Al salir bien se actualiza solo la caché de esa
//   clave: las otras pestañas no se recargan (US-055, criterio 4).
// - 409 version_conflict: isConflict y sin reintento (las mutaciones no se reintentan);
//   reload() limpia el conflicto y vuelve a leer, sin sobrescribir lo de la otra persona.
// - Nada se guarda en localStorage: la única copia local es la caché de TanStack Query.
import { keepPreviousData, useMutation, useQuery, useQueryClient, type QueryClient, type UseMutationResult, type UseQueryResult } from "@tanstack/react-query";
import { z } from "zod";
import { api } from "../../core/api/client";
import { API_ERROR_CODES, CLIENT_ERROR_CODES } from "../../core/api/errorCodes";
import { ApiError, isApiError } from "../../core/api/errors";
import type { Page } from "../../core/api/page";
import { listParams } from "../../core/api/query";
import { parseResponse } from "../../core/api/response";
import { HTTP_CONFLICT, HTTP_NOT_FOUND } from "../../core/api/status";
import { useSensitiveMutation } from "../../core/api/useSensitiveMutation";
import { isUuid } from "../../shared/lib/ids";
import { SUMMARY_PARAMS } from "./cryptoFilters";
import { KEYS_MESSAGES, rotateError } from "./keysErrors";
import {
  LINK_PURPOSES,
  auditDetailSchema,
  auditPageSchema,
  lastVerificationSchema,
  cryptoJobsPageSchema,
  cryptoOpsPageSchema,
  keysPageSchema,
  rotationStartedSchema,
  userOutSchema,
  usersPageSchema,
  signaturesLatestSchema,
  verifyResultSchema,
  verifyStartedSchema,
  type AuditDetailView,
  type AuditRowView,
  type CryptoJobsPageView,
  type CryptoOpsPageView,
  type KeysPageView,
  type RotationStartedView,
  type CreateUserForm,
  type LinkPurpose,
  type UserRowView,
  type UserView,
  type SignaturesLatestView,
  type VerifyResultView,
} from "./schemas";

// S3-F4 (US-056, D24): `payment_methods` se suma a las tres del Sprint 2.
// S5-F2 (US-122, S5-D30): `channels` suma los canales de aviso y trae `credentials_present` (S5-D204).
// S7-F1 (US-154, S7-D8): `hours` y `classes`.
// S8-F5 (US-175, S8-D30): `tv` (la vista sin el hash; el token se genera y se revoca por rutas propias).
export type SettingsKey = "gym" | "privacy" | "memberships" | "payment_methods" | "channels" | "hours" | "classes" | "tv";

export const CONFLICT_MESSAGE = "Otra persona cambió esta sección. Recarga para ver los cambios.";
const NOT_LOADED_MESSAGE = "La sección todavía no se ha cargado. Espera un momento e intenta de nuevo.";

// Los campos opcionales del api llegan como null; `default(null)` cubre una clave ausente.
const text = z.string().nullable().default(null);
const integer = z.number().int();

const gymValueSchema = z.object({
  name: z.string(),
  nit: text,
  address: text,
  city: text,
  phone: text,
  whatsapp: text,
  email: text,
});

const privacyValueSchema = z.object({
  policy_version: text,
  policy_text: text,
  retention_years: integer,
  consent_required_from: text,
});

const membershipsValueSchema = z.object({
  expiring_days: integer,
  max_freeze_days_per_membership: integer,
  max_freezes_per_membership: integer,
  max_retroactive_days: integer,
});

// S3-F4 (D24, S3-D55): tres medios fijos, cada uno con su etiqueta y su ayuda.
const methodLabelSchema = z.object({ label: z.string(), hint: z.string() });

const paymentMethodsValueSchema = z.object({
  cash: methodLabelSchema,
  nequi: methodLabelSchema,
  breb: methodLabelSchema,
});

// S5-F2 (US-122): sin secretos. `reply_to` llega null si no hay; `credentials_present` nunca trae valores.
const channelsValueSchema = z.object({
  email: z.object({ enabled: z.boolean(), sender_name: z.string(), reply_to: text }),
  whatsapp: z.object({ enabled: z.boolean(), country_code: z.string() }),
  telegram: z.object({ enabled: z.boolean() }),
  // S10-D5: una fila guardada antes de v1.0 llega sin `push`; el intervalo solo lo cambia la consola.
  push: z.object({ enabled: z.boolean(), send_interval_s: integer }).default({ enabled: false, send_interval_s: 300 }),
});

// S7-F1 (US-154): de 0 a 2 rangos `HH:MM` por día; lista vacía = cerrado. Un día ausente es cerrado.
const timeRangeSchema = z.object({ open: z.string(), close: z.string() });
const dayRangesSchema = z.array(timeRangeSchema).default([]);

export const WEEK_DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"] as const;
export type WeekDay = (typeof WEEK_DAYS)[number];

const hoursValueSchema = z.object({
  monday: dayRangesSchema,
  tuesday: dayRangesSchema,
  wednesday: dayRangesSchema,
  thursday: dayRangesSchema,
  friday: dayRangesSchema,
  saturday: dayRangesSchema,
  sunday: dayRangesSchema,
});

const classesValueSchema = z.object({ default_capacity: integer, checkin_window_min: integer });

// S8-F5 (US-175): `has_token` dice si hay token; `token_last4` y `rotated_at` son null sin token. Nunca el token ni el hash.
const tvValueSchema = z.object({
  has_token: z.boolean(),
  refresh_seconds: integer,
  rotated_at: z.string().nullable(),
  show_leaderboard: z.boolean(),
  token_last4: z.string().nullable(),
});

const credentialsPresentSchema = z.object({ email: z.boolean(), telegram: z.boolean() });

function sectionSchema<K extends SettingsKey, V extends z.ZodType>(key: K, value: V) {
  return z.object({
    key: z.literal(key),
    value,
    version: z.number().int().nonnegative(),
    updated_at: z.string().nullable(),
    updated_by: z.string().nullable(),
  });
}

const SECTION_SCHEMAS = {
  gym: sectionSchema("gym", gymValueSchema),
  privacy: sectionSchema("privacy", privacyValueSchema),
  memberships: sectionSchema("memberships", membershipsValueSchema),
  payment_methods: sectionSchema("payment_methods", paymentMethodsValueSchema),
  channels: sectionSchema("channels", channelsValueSchema).extend({ credentials_present: credentialsPresentSchema }),
  hours: sectionSchema("hours", hoursValueSchema),
  classes: sectionSchema("classes", classesValueSchema),
  tv: sectionSchema("tv", tvValueSchema),
} as const;

export type GymSettings = z.infer<typeof gymValueSchema>;
/** Lo que se lee de `privacy`: sin publicar, versión y texto son null. */
export type PrivacyView = z.infer<typeof privacyValueSchema>;
export type MembershipsSettings = z.infer<typeof membershipsValueSchema>;
export type PaymentMethodsSettings = z.infer<typeof paymentMethodsValueSchema>;
export type ChannelsSettings = z.infer<typeof channelsValueSchema>;
export type HoursSettings = z.infer<typeof hoursValueSchema>;
export type ClassesSettings = z.infer<typeof classesValueSchema>;
export type TvView = z.infer<typeof tvValueSchema>;
/** Lo único que el admin edita de la TV (S8-D30): el refresco y si muestra el ranking. */
export interface TvInput {
  refresh_seconds: number;
  show_leaderboard: boolean;
}
export type CredentialsPresent = z.infer<typeof credentialsPresentSchema>;

/** Lo que se escribe en `privacy`: publicar exige versión y texto. */
export interface PrivacyInput {
  policy_version: string;
  policy_text: string;
  retention_years: number;
  consent_required_from: string | null;
}

interface SectionInputs {
  gym: GymSettings;
  privacy: PrivacyInput;
  memberships: MembershipsSettings;
  payment_methods: PaymentMethodsSettings;
  channels: ChannelsSettings;
  hours: HoursSettings;
  classes: ClassesSettings;
  tv: TvInput;
}

export type SettingsSection<K extends SettingsKey> = z.infer<(typeof SECTION_SCHEMAS)[K]>;

// S3-D105: con Zod 4, indexar SECTION_SCHEMAS con una K genérica ya no da un esquema de
// SettingsSection<K>; este mapa tipado lo comprueba clave por clave y parseSection lo indexa.
const SECTION_PARSERS: { readonly [K in SettingsKey]: z.ZodType<SettingsSection<K>> } = SECTION_SCHEMAS;
export type SectionValue<K extends SettingsKey> = SettingsSection<K>["value"];
export type SectionInput<K extends SettingsKey> = SectionInputs[K];

export interface SettingsSectionApi<K extends SettingsKey> {
  query: UseQueryResult<SettingsSection<K>>;
  /**
   * PATCH con la versión leída (o con `version`, la que tenía el formulario al armarse);
   * rechaza con el ApiError del servidor.
   */
  save: (value: SectionInput<K>, version?: number) => Promise<SettingsSection<K>>;
  isSaving: boolean;
  isConflict: boolean;
  /** Limpia el conflicto y vuelve a leer la sección; devuelve lo leído. */
  reload: () => Promise<SettingsSection<K> | undefined>;
}

export function settingsQueryKey(key: SettingsKey): readonly ["settings", SettingsKey] {
  return ["settings", key];
}

export function isVersionConflict(error: unknown): boolean {
  return isApiError(error) && error.status === HTTP_CONFLICT && error.code === API_ERROR_CODES.versionConflict;
}

function parseSection<K extends SettingsKey>(key: K, raw: unknown): SettingsSection<K> {
  return parseResponse(SECTION_PARSERS[key], raw);
}

const pathOf = (key: SettingsKey): string => `/settings/${key}`;

export function useSettingsSection<K extends SettingsKey>(key: K): SettingsSectionApi<K> {
  const queryClient = useQueryClient();
  const queryKey = settingsQueryKey(key);

  const query = useQuery({
    queryKey,
    queryFn: async ({ signal }) => parseSection(key, await api.get<unknown>(pathOf(key), { signal })),
    // Volver a la ventana no debe pisar lo que el admin está escribiendo.
    refetchOnWindowFocus: false,
  });

  const mutation = useMutation({
    mutationFn: async ({ value, version }: { value: SectionInput<K>; version: number }) =>
      parseSection(key, await api.patch<unknown>(pathOf(key), { body: { value, version } })),
    onSuccess: (saved) => {
      queryClient.setQueryData(queryKey, saved);
    },
  });

  const save = (value: SectionInput<K>, version?: number): Promise<SettingsSection<K>> => {
    const current = query.data;
    if (!current) return Promise.reject(new ApiError({ status: 0, code: CLIENT_ERROR_CODES.notLoaded, message: NOT_LOADED_MESSAGE }));
    return mutation.mutateAsync({ value, version: version ?? current.version });
  };

  const reload = async (): Promise<SettingsSection<K> | undefined> => {
    // refetch no lanza: si falla, result.data es la copia vieja. El conflicto sigue a la vista
    // y no se entrega nada que reemplace lo escrito.
    const result = await query.refetch();
    if (result.isError) return undefined;
    mutation.reset();
    return result.data;
  };

  return { query, save, isSaving: mutation.isPending, isConflict: isVersionConflict(mutation.error), reload };
}

// ---------------------------------------------------------------------------------------
// S8-F5 · US-175 (S8-D30, S8-D32, L-4): el token de la TV.
// - useRegenerateTvToken(): POST /settings/tv/regenerate-token → { token, url, token_last4, rotated_at, version }. El token y el enlace se
//   ven UNA vez: la mutación pasa por useSensitiveMutation (gcTime 0, reset al terminar) y solo entrega el enlace a quien la llama; nada
//   de la respuesta se escribe en la caché de consultas. Al terminar se relee ["settings", "tv"] (la vista, que nunca trae el token).
// - useRevokeTvToken(): POST /settings/tv/revoke-token → la vista nueva (has_token = false), que sí se guarda en la caché de la sección.
const tvTokenSchema = z.object({
  token: z.string().min(1),
  url: z.string().min(1),
  token_last4: z.string(),
  rotated_at: z.string(),
  version: integer,
});

export interface IssuedTvLink {
  /** El enlace con el token en el fragmento (`/tv#token=...`). Solo http(s). */
  url: string;
  tokenLast4: string;
  rotatedAt: string;
}

const WEB_URL_PATTERN = /^https?:\/\//i;

export function useRegenerateTvToken() {
  const queryClient = useQueryClient();
  return useSensitiveMutation<IssuedTvLink>({
    mutationFn: async () => {
      try {
        const { url, token_last4, rotated_at } = parseResponse(tvTokenSchema, await api.post<unknown>("/settings/tv/regenerate-token"));
        if (!WEB_URL_PATTERN.test(url)) throw new ApiError({ status: 0, code: CLIENT_ERROR_CODES.invalidResponse, message: "El servidor devolvió un enlace que no se puede usar." });
        return { url, tokenLast4: token_last4, rotatedAt: rotated_at };
      } finally {
        void queryClient.invalidateQueries({ queryKey: settingsQueryKey("tv") });
      }
    },
  });
}

export function useRevokeTvToken() {
  const queryClient = useQueryClient();
  return useSensitiveMutation<SettingsSection<"tv">>({
    mutationFn: async () => parseSection("tv", await api.post<unknown>("/settings/tv/revoke-token")),
    onSuccess: (view) => {
      queryClient.setQueryData(settingsQueryKey("tv"), view);
    },
  });
}

// ---------------------------------------------------------------------------------------
// S2-F4a · US-046, US-047: lista y alta de usuarios.
// - useUsers(params): GET /users con la clave ["users", params]; la página se valida con Zod.
//   Mientras llega la página siguiente se ve la anterior (placeholderData).
// - useCreateUser(): POST /users → 201 con el enlace de activación. L-7: gcTime 0; quien la
//   usa llama reset() al cerrar, así el enlace no queda en la caché. Invalida ["users"].
export interface UsersParams {
  limit: number;
  offset: number;
  q?: string;
  role?: string;
  status?: string;
}

export interface CreatedUser {
  id: string;
  email: string;
  /** null cuando el api lo envió por correo (S5-D37): el token no se muestra. */
  activationUrl: string | null;
  emailSent: boolean;
  expiresAt: string;
}

export const USERS_QUERY_KEY = ["users"] as const;

export function usersQueryKey(params: UsersParams): readonly ["users", UsersParams] {
  return ["users", params];
}

const createdUserSchema = z.object({
  user: z.object({ id: z.string().min(1), email: z.string().min(1) }),
  // Solo http(s): el enlace se muestra y se copia, nunca se interpreta.
  activation_url: z.string().regex(/^https?:\/\/\S+$/),
  expires_at: z.iso.datetime({ offset: true }),
  // S5-F5 (S5-D37): ausente en v0.1; falso deja al admin copiando el enlace.
  email_sent: z.boolean().default(false),
});

export function useUsers(params: UsersParams): UseQueryResult<Page<UserRowView>> {
  return useQuery({
    queryKey: usersQueryKey(params),
    queryFn: async ({ signal }) => parseResponse(usersPageSchema, await api.get<unknown>("/users", { query: listParams({ ...params }), signal })),
    placeholderData: keepPreviousData,
    // L2 (revisión del Sprint 2), como useMembers: una búsqueda por correo no se queda en la
    // caché al dejar de usarse ni se repite al volver a la ventana.
    ...(params.q ? { gcTime: 0, refetchOnWindowFocus: false } : {}),
  });
}

export function useCreateUser(): UseMutationResult<CreatedUser, Error, CreateUserForm> {
  const queryClient = useQueryClient();
  return useMutation<CreatedUser, Error, CreateUserForm>({
    mutationFn: async ({ email, role }) => {
      const { user, activation_url, expires_at, email_sent } = parseResponse(createdUserSchema, await api.post<unknown>("/users", { body: { email, role } }));
      return { id: user.id, email: user.email, activationUrl: email_sent ? null : activation_url, emailSent: email_sent, expiresAt: expires_at };
    },
    gcTime: 0,
    // M3 (revisión del Sprint 2): sin esperar la relectura; el enlace se muestra enseguida.
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: USERS_QUERY_KEY });
    },
  });
}

// ---------------------------------------------------------------------------------------
// S2-F4b · US-049 a US-052: detalle, edición, baja, bloqueo, sesiones y reenvío del enlace.
// - useUser(id): GET /users/{id} (incluye cuentas dadas de baja) con la clave
//   ["users", "detail", id], dentro de ["users"]: toda mutación de cuentas la invalida.
// - Las mutaciones validan la respuesta con Zod (una forma inesperada es un error, no un
//   éxito) e invalidan ["users"] al salir bien.
// - useResendLink(): L-7, gcTime 0; quien la usa llama reset() al cerrar, así el enlace no
//   queda en la caché. Solo enlaces http(s).
export interface UpdateUserChanges {
  email?: string;
  role?: UserView["role"];
}

export interface IssuedLink {
  /** null cuando el api lo envió por correo (S5-D37): el token no se muestra. */
  url: string | null;
  emailSent: boolean;
  purpose: LinkPurpose;
  expiresAt: string;
}

export interface UserTarget {
  id: string;
}

export function userQueryKey(id: string): readonly ["users", "detail", string] {
  return ["users", "detail", id];
}

const userPath = (id: string, action?: string): string => `/users/${encodeURIComponent(id)}${action ? `/${action}` : ""}`;

const revokedSchema = z.object({ revoked: z.number().int().nonnegative() });

const issuedLinkSchema = z.object({
  url: z.string().regex(/^https?:\/\/\S+$/),
  purpose: z.enum(LINK_PURPOSES),
  expires_at: z.iso.datetime({ offset: true }),
  email_sent: z.boolean().default(false),
});

/** Mutación de una cuenta que, al salir bien, invalida toda la familia ["users"]. */
function useUserMutation<TData, TVariables>(
  mutationFn: (variables: TVariables) => Promise<TData>,
  options: { gcTime?: number } = {},
): UseMutationResult<TData, Error, TVariables> {
  const queryClient = useQueryClient();
  return useMutation<TData, Error, TVariables>({
    mutationFn,
    ...options,
    // Sin esperar la relectura: cerrar las propias sesiones termina la sesión enseguida
    // (S2-D37) y la lista se relee en segundo plano.
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: USERS_QUERY_KEY });
    },
    // 404 y 409 dicen que la lista quedó vieja (otra persona la cambió): se relee.
    onError: (error) => {
      if (isApiError(error) && (error.status === HTTP_NOT_FOUND || error.status === HTTP_CONFLICT)) void queryClient.invalidateQueries({ queryKey: USERS_QUERY_KEY });
    },
  });
}

export function useUser(id: string | null): UseQueryResult<UserView> {
  return useQuery({
    queryKey: userQueryKey(id ?? ""),
    queryFn: async ({ signal }) => parseResponse(userOutSchema, await api.get<unknown>(userPath(id ?? ""), { signal })),
    enabled: Boolean(id),
    // Volver a la ventana no debe pisar lo que se está editando; y cada apertura lee la cuenta
    // del servidor (sin copia vieja en caché que luego cambie bajo el formulario).
    refetchOnWindowFocus: false,
    gcTime: 0,
  });
}

export function useUpdateUser(): UseMutationResult<UserView, Error, UserTarget & { changes: UpdateUserChanges }> {
  return useUserMutation(async ({ id, changes }: UserTarget & { changes: UpdateUserChanges }) =>
    parseResponse(userOutSchema, await api.patch<unknown>(userPath(id), { body: changes })),
  );
}

export function useDeleteUser(): UseMutationResult<undefined, Error, UserTarget> {
  return useUserMutation(async ({ id }: UserTarget) => {
    await api.delete<unknown>(userPath(id));
    return undefined;
  });
}

export function useLockUser(): UseMutationResult<UserView, Error, UserTarget> {
  return useUserMutation(async ({ id }: UserTarget) => parseResponse(userOutSchema, await api.post<unknown>(userPath(id, "lock"))));
}

export function useUnlockUser(): UseMutationResult<UserView, Error, UserTarget> {
  return useUserMutation(async ({ id }: UserTarget) => parseResponse(userOutSchema, await api.post<unknown>(userPath(id, "unlock"))));
}

/** Devuelve cuántas sesiones cerró el api ({revoked}). */
export function useRevokeSessions(): UseMutationResult<number, Error, UserTarget> {
  return useUserMutation(async ({ id }: UserTarget) => parseResponse(revokedSchema, await api.post<unknown>(userPath(id, "revoke-sessions"))).revoked);
}

export function useResendLink(): UseMutationResult<IssuedLink, Error, UserTarget> {
  return useUserMutation(
    async ({ id }: UserTarget) => {
      const { url, purpose, expires_at, email_sent } = parseResponse(issuedLinkSchema, await api.post<unknown>(userPath(id, "resend-link")));
      return { url: email_sent ? null : url, emailSent: email_sent, purpose, expiresAt: expires_at };
    },
    { gcTime: 0 },
  );
}

// ---------------------------------------------------------------------------------------
// S4A-F1 · US-102 a US-104: auditoría (S4A-D31, S4A-D35, S4A-D58).
// - useAudit(params): GET /audit con los parámetros ya validados por auditFilters.toApiParams
//   (URLSearchParams); la clave es ["audit", "list", <query>]. Con búsqueda no queda en caché.
// - useAuditEntry(seq): GET /audit/{seq} solo con un `seq` entero seguro >= 1; `gcTime: 0` (el
//   detalle trae los valores antes y después) y sin relectura al volver a la ventana.
// - useLastVerification({ polling, baseline }): GET /audit/verify/last; `refetchInterval` solo mientras
//   la pantalla espera una verificación en segundo plano y la última terminada sigue siendo `baseline`
//   (su `finished_at`); un error lo frena y `maxUpdates` lo corta tras VERIFY_MAX_POLLS lecturas. El
//   tope en tiempo (VERIFY_MAX_MS) lo aplica quien sondea.
// - useVerifyChain(): POST /audit/verify por useSensitiveMutation (S3-D104): 200 con el resultado
//   o 202 con la última terminada; nada queda en la caché de mutaciones.
export const AUDIT_QUERY_KEY = ["audit"] as const;
export const SIGNATURE_LATEST_KEY = ["audit", "signatures", "latest"] as const;
export const LAST_VERIFICATION_KEY = ["audit", "verify", "last"] as const;
/** Cada cuánto se pregunta por la verificación en segundo plano. */
export const VERIFY_POLL_MS = 3_000;
/** VERIFY_MAX_SECONDS del api (core/audit_verify.py): después de esto la verificación no terminó. */
export const VERIFY_MAX_MS = 900_000;
export const VERIFY_MAX_POLLS = VERIFY_MAX_MS / VERIFY_POLL_MS;

export type VerifyOutcome = { kind: "done"; result: VerifyResultView } | { kind: "started"; last: VerifyResultView | null };

const verifyOutcomeSchema = z.union([
  verifyResultSchema.transform((result): VerifyOutcome => ({ kind: "done", result })),
  verifyStartedSchema.transform(({ last }): VerifyOutcome => ({ kind: "started", last })),
]);

export function useAudit(params: URLSearchParams): UseQueryResult<Page<AuditRowView>> {
  const query = params.toString();
  return useQuery({
    queryKey: [...AUDIT_QUERY_KEY, "list", query],
    queryFn: async ({ signal }) => parseResponse(auditPageSchema, await api.get<unknown>("/audit", { query: Object.fromEntries(params), signal })),
    placeholderData: keepPreviousData,
    ...(params.has("q") ? { gcTime: 0, refetchOnWindowFocus: false } : {}),
  });
}

export function useAuditEntry(seq: number | null): UseQueryResult<AuditDetailView> {
  return useQuery({
    queryKey: [...AUDIT_QUERY_KEY, "entry", seq ?? 0],
    queryFn: async ({ signal }) => parseResponse(auditDetailSchema, await api.get<unknown>(`/audit/${String(seq ?? 0)}`, { signal })),
    enabled: seq !== null,
    gcTime: 0,
    refetchOnWindowFocus: false,
  });
}

/** El tope del sondeo para una espera que empieza ahora: lecturas hechas más VERIFY_MAX_POLLS. */
export function lastVerificationPollLimit(client: QueryClient): number {
  return (client.getQueryState(LAST_VERIFICATION_KEY)?.dataUpdateCount ?? 0) + VERIFY_MAX_POLLS;
}

export interface LastVerificationOptions {
  /** La pantalla espera una verificación en segundo plano. */
  polling: boolean;
  /** `finished_at` de la última terminada al empezar a esperar (null si no había ninguna). */
  baseline?: string | null;
  /**
   * `dataUpdateCount` de la consulta a partir del cual se deja de sondear: el de cuando empezó la
   * espera más VERIFY_MAX_POLLS (lastVerificationPollLimit).
   */
  maxUpdates?: number;
}

export function useLastVerification({ polling, baseline = null, maxUpdates }: LastVerificationOptions): UseQueryResult<VerifyResultView | null> {
  return useQuery({
    queryKey: LAST_VERIFICATION_KEY,
    queryFn: async ({ signal }) => parseResponse(lastVerificationSchema, await api.get<unknown>("/audit/verify/last", { signal })),
    // Se pregunta solo mientras la última terminada siga siendo la de antes: al llegar otra, se para.
    // Revisión de seguridad de F1 (MEDIUM 1): un error (429, 5xx, red) frena el sondeo, y nunca pasa
    // de `maxUpdates` lecturas (las del inicio más VERIFY_MAX_POLLS) aunque `finished_at` no cambie.
    refetchInterval: (query) => {
      const { state } = query;
      if (!polling || state.status === "error" || state.fetchFailureCount > 0) return false;
      if (maxUpdates !== undefined && state.dataUpdateCount >= maxUpdates) return false;
      return (state.data?.finished_at ?? null) === baseline ? VERIFY_POLL_MS : false;
    },
    refetchIntervalInBackground: polling,
  });
}

/** S6-F1 · US-142: GET /audit/signatures/latest; el estado lo decide el api, el front no recalcula nada. */
export function useLatestSignature(): UseQueryResult<SignaturesLatestView> {
  return useQuery({
    queryKey: SIGNATURE_LATEST_KEY,
    queryFn: async ({ signal }) => parseResponse(signaturesLatestSchema, await api.get<unknown>("/audit/signatures/latest", { signal })),
  });
}

export function useVerifyChain(): UseMutationResult<VerifyOutcome, Error, void> {
  const queryClient = useQueryClient();
  return useSensitiveMutation<VerifyOutcome>({
    mutationFn: async () => parseResponse(verifyOutcomeSchema, await api.post<unknown>("/audit/verify")),
    // 200: el resultado ya es la última verificación. 202: la última terminada que trae la respuesta es
    // la referencia del sondeo (así una copia vieja de la caché no se toma por el resultado nuevo).
    onSuccess: (outcome) => {
      queryClient.setQueryData(LAST_VERIFICATION_KEY, outcome.kind === "done" ? outcome.result : outcome.last);
      // La relectura del estado de la firma (S6-F1) la hace VerifyChainButton al llegar a «done»: cubre el 200 y el sondeo del 202 con una sola petición.
    },
  });
}

// S6-F2 · US-143 a US-146: llaves de cifrado (solo admin).
// - useCryptoKeys(params): GET /crypto/keys (página del inventario más `summary`); la búsqueda `q` viaja al api (no queda en la URL) y no se conserva en la
//   caché (`gcTime: 0`). useKeysSummary(): la misma lectura con limit 200 para las tarjetas (el inventario
//   completo es corto) y las pestañas; clave propia para no depender de la página del inventario.
// - useCryptoOps(params): GET /crypto/ops, bitácora inmutable.
// - useCryptoJobs(params): GET /crypto/jobs; `refetchInterval` de JOBS_POLL_MS solo mientras haya un trabajo
//   pendiente o en curso; un error o una lectura fallida lo frena y nunca sondea en segundo plano.
// - useRotateKey(): POST /crypto/keys/{id}/rotate por useSensitiveMutation (el motivo no queda en la caché de
//   mutaciones); `confirm` es el texto fijo ROTAR (el api lo exige exacto) y el id debe ser un UUID. Al 202 se
//   invalida todo ["crypto"].
// El CBOM no tiene hook de consulta: se baja con useBlobDownload (la mutación no cachea el archivo).
// Ningún material de llave llega aquí: el contrato no lo trae y Zod `.strict()` rechaza campos extra.
export const CRYPTO_QUERY_KEY = ["crypto"] as const;
export const KEYS_QUERY_KEY = ["crypto", "keys"] as const;
/** Cada cuánto se relee la tabla de trabajos mientras hay uno pendiente o en curso (S6-D16). */
export const JOBS_POLL_MS = 5_000;
/** El texto que el api exige en `confirm` para rotar (S6-D121). */
export const ROTATE_CONFIRM = "ROTAR";

export function useCryptoKeys(params: URLSearchParams): UseQueryResult<KeysPageView> {
  const query = params.toString();
  return useQuery({
    queryKey: [...KEYS_QUERY_KEY, "list", query],
    queryFn: async ({ signal }) => parseResponse(keysPageSchema, await api.get<unknown>("/crypto/keys", { query: Object.fromEntries(params), signal })),
    placeholderData: keepPreviousData,
    ...(params.has("q") ? { gcTime: 0, refetchOnWindowFocus: false } : {}),
  });
}

export function useKeysSummary(): UseQueryResult<KeysPageView> {
  return useQuery({
    queryKey: [...KEYS_QUERY_KEY, "all"],
    queryFn: async ({ signal }) => parseResponse(keysPageSchema, await api.get<unknown>("/crypto/keys", { query: Object.fromEntries(SUMMARY_PARAMS), signal })),
  });
}

export function useCryptoOps(params: URLSearchParams): UseQueryResult<CryptoOpsPageView> {
  const query = params.toString();
  return useQuery({
    queryKey: [...CRYPTO_QUERY_KEY, "ops", query],
    queryFn: async ({ signal }) => parseResponse(cryptoOpsPageSchema, await api.get<unknown>("/crypto/ops", { query: Object.fromEntries(params), signal })),
    placeholderData: keepPreviousData,
    ...(params.has("q") ? { gcTime: 0, refetchOnWindowFocus: false } : {}),
  });
}

/** ¿Hay un trabajo que todavía no termina (pendiente o en curso)? */
export function hasActiveJob(page: CryptoJobsPageView | undefined): boolean {
  return page?.items.some((job) => job.status === "running" || job.status === "pending") ?? false;
}

export function useCryptoJobs(params: URLSearchParams): UseQueryResult<CryptoJobsPageView> {
  const query = params.toString();
  return useQuery({
    queryKey: [...CRYPTO_QUERY_KEY, "jobs", query],
    queryFn: async ({ signal }) => parseResponse(cryptoJobsPageSchema, await api.get<unknown>("/crypto/jobs", { query: Object.fromEntries(params), signal })),
    placeholderData: keepPreviousData,
    refetchInterval: (observed) => {
      const { state } = observed;
      if (state.status === "error" || state.fetchFailureCount > 0) return false;
      return hasActiveJob(state.data) ? JOBS_POLL_MS : false;
    },
  });
}

export interface RotateKeyInput {
  keyId: string;
  reason: string;
}

export function useRotateKey(): UseMutationResult<RotationStartedView, Error, RotateKeyInput> {
  const queryClient = useQueryClient();
  return useSensitiveMutation<RotationStartedView, Error, RotateKeyInput>({
    mutationFn: async ({ keyId, reason }) => {
      if (!isUuid(keyId)) throw new ApiError({ status: 0, code: CLIENT_ERROR_CODES.unknown, message: KEYS_MESSAGES.rotateInvalidKey });
      try {
        return parseResponse(rotationStartedSchema, await api.post<unknown>(`/crypto/keys/${keyId}/rotate`, { body: { reason: reason.trim(), confirm: ROTATE_CONFIRM } }));
      } catch (error) {
        throw rotateError(error);
      }
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: CRYPTO_QUERY_KEY });
    },
  });
}
