// S10-F1 (US-187, US-188): datos del portal del socio. Todo sale de `/me/*`: el id del socio lo pone el servidor desde la
// sesión (S10-D29), nunca el cliente; por eso ninguna ruta ni clave lleva un `member_id`.
// - usePortalSummary: GET /me/summary (plan, saldo, WOD de hoy y mi resultado).
// - usePortalWodToday: GET /me/wod-today para la descripción (WodCard solo lo monta si hay WOD hoy).
// - usePortalPayments: GET /me/payments por páginas (`useInfiniteQuery`, offset = páginas ya cargadas × tamaño) con `year` opcional (el valor `todos` es solo de la URL del front; al api no se le manda `year`).
// S10-F2 (US-189): usePortalResults (GET /me/results por páginas), useMyBenchmark (GET /me/benchmarks/{id}, «Tu mejor ...») y
// useSubmitResult (POST /me/results: la marca nace «Por validar»; al terminar se relee todo lo del portal).
// S10-F3 (US-191): usePortalRecords, usePortalRms y usePortalBenchmarks (listas de «Cargar más»); usePortalMetrics (GET /me/metrics, datos de salud en
// claro: gcTime 0 y sin relectura al enfocar, nada queda en la caché al salir de «Medidas») y useAddMyMetric (POST /me/metrics, solo fecha, peso en gramos y notas).
// S10-F4 (US-192): usePortalProfile (GET /me: documento enmascarado, el resto en claro; gcTime 0 y sin relectura al enfocar: cada lectura deja una fila `reveal`),
// useUpdateProfile (PATCH /me, 204: se espera la relectura de GET /me) y useChangeMyPassword (POST /me/password: el access nuevo entra a la sesión).
// El recibo (GET /me/payments/{id}/receipt.pdf) lo baja PaymentRow con `useBlobDownload`: el PDF no pasa por la caché.
import {
  useInfiniteQuery,
  useQuery,
  useQueryClient,
  type InfiniteData,
  type UseInfiniteQueryResult,
  type UseMutationResult,
  type UseQueryResult,
} from "@tanstack/react-query";
import { z } from "zod";
import { api } from "../../core/api/client";
import { pageSchema, type Page } from "../../core/api/page";
import { listParams } from "../../core/api/query";
import { parseResponse } from "../../core/api/response";
import { CLIENT_ERROR_CODES } from "../../core/api/errorCodes";
import { ApiError } from "../../core/api/errors";
import { useSensitiveMutation } from "../../core/api/useSensitiveMutation";
import {
  adoptAccessToken,
  getSession,
  setSession,
} from "../../core/auth/session";
import {
  invalidatePortalViews,
  PORTAL_QUERY_KEY,
} from "../../shared/data/portal";
import type { ScoreSubmission } from "../../shared/results/score";
import {
  meProfileSchema,
  type MeProfileView,
  type ProfilePatch,
} from "./profileSchemas";
import {
  meBenchmarkRowSchema,
  meBenchmarkSchema,
  meMetricCreatedSchema,
  meMetricSchema,
  mePaymentSchema,
  meRecordSchema,
  meResultSchema,
  meRmSchema,
  meSummarySchema,
  meWodSchema,
  METRICS_LIMIT,
  PAYMENTS_PAGE_SIZE,
  PROGRESS_PAGE_SIZE,
  RESULTS_PAGE_SIZE,
  type MeBenchmarkRowView,
  type MeBenchmarkView,
  type MeMetricView,
  type MePaymentView,
  type MeRecordView,
  type MeResultView,
  type MeRmView,
  type MeSummaryView,
  type MeWodView,
} from "./schemas";

export const PORTAL_KEY = PORTAL_QUERY_KEY;

export function usePortalSummary(): UseQueryResult<MeSummaryView> {
  return useQuery({
    queryKey: [...PORTAL_KEY, "summary"],
    queryFn: async ({ signal }) =>
      parseResponse(
        meSummarySchema,
        await api.get<unknown>("/me/summary", { signal }),
      ),
  });
}

export function usePortalWodToday(): UseQueryResult<MeWodView | null> {
  return useQuery({
    queryKey: [...PORTAL_KEY, "wod-today"],
    queryFn: async ({ signal }) =>
      parseResponse(
        meWodSchema.nullable(),
        await api.get<unknown>("/me/wod-today", { signal }),
      ),
  });
}

/** `year` es el año civil de Bogotá; `null` pide todos (sin el parámetro). */
export function usePortalPayments(
  year: number | null,
): UseInfiniteQueryResult<InfiniteData<Page<MePaymentView>, number>> {
  return useInfiniteQuery({
    queryKey: [...PORTAL_KEY, "payments", year],
    initialPageParam: 0,
    queryFn: async ({ pageParam, signal }) =>
      parseResponse(
        pageSchema(mePaymentSchema),
        await api.get<unknown>("/me/payments", {
          query: listParams({
            limit: PAYMENTS_PAGE_SIZE,
            offset: pageParam,
            ...(year === null ? {} : { year }),
          }),
          signal,
        }),
      ),
    getNextPageParam: (last, all) => {
      const loaded = all.reduce((sum, page) => sum + page.items.length, 0);
      return loaded < last.total && last.items.length > 0 ? loaded : undefined;
    },
  });
}

/** GET /me/results por páginas: mis resultados vigentes y el último envío descartado de cada WOD. */
export function usePortalResults(): UseInfiniteQueryResult<
  InfiniteData<Page<MeResultView>, number>
> {
  return useInfiniteQuery({
    queryKey: [...PORTAL_KEY, "results"],
    initialPageParam: 0,
    queryFn: async ({ pageParam, signal }) =>
      parseResponse(
        pageSchema(meResultSchema),
        await api.get<unknown>("/me/results", {
          query: listParams({ limit: RESULTS_PAGE_SIZE, offset: pageParam }),
          signal,
        }),
      ),
    getNextPageParam: (last, all) => {
      const loaded = all.reduce((sum, page) => sum + page.items.length, 0);
      return loaded < last.total && last.items.length > 0 ? loaded : undefined;
    },
  });
}

/** La serie de un benchmark propio; sin `benchmarkId` no pide nada. Es un dato de apoyo: si falla, la pantalla sigue sin él. */
export function useMyBenchmark(
  benchmarkId: string | null,
): UseQueryResult<MeBenchmarkView> {
  return useQuery({
    queryKey: [...PORTAL_KEY, "benchmark", benchmarkId],
    queryFn: async ({ signal }) =>
      parseResponse(
        meBenchmarkSchema,
        await api.get<unknown>(
          `/me/benchmarks/${encodeURIComponent(benchmarkId ?? "")}`,
          { signal },
        ),
      ),
    enabled: benchmarkId !== null,
    retry: false,
  });
}

export interface SubmitResultVariables {
  wodId: string;
  score: ScoreSubmission;
}

/** POST /me/results: el socio sale de la sesión, el cuerpo no lleva `member_id`. Pase lo que pase, el portal se relee (un 409 trae el vigente). */
export function useSubmitResult(): UseMutationResult<
  MeResultView,
  Error,
  SubmitResultVariables
> {
  const queryClient = useQueryClient();
  return useSensitiveMutation<MeResultView, Error, SubmitResultVariables>({
    mutationFn: async ({ wodId, score }) => {
      try {
        return parseResponse(
          meResultSchema,
          await api.post<unknown>("/me/results", {
            body: { wod_id: wodId, ...score },
          }),
        );
      } finally {
        // Se espera la relectura: mientras no termina el formulario sigue ocupado y un segundo clic no manda otro POST (daría 409).
        await invalidatePortalViews(queryClient);
      }
    },
  });
}

type ProgressList<T> = UseInfiniteQueryResult<InfiniteData<Page<T>, number>>;

/** Una lista de «Cargar más» de `/me/<path>`: offset = filas ya cargadas, tamaño fijo. */
function useProgressList<S extends z.ZodType>(
  path: string,
  schema: S,
): ProgressList<z.infer<S>> {
  return useInfiniteQuery({
    queryKey: [...PORTAL_KEY, path],
    initialPageParam: 0,
    queryFn: async ({ pageParam, signal }) =>
      parseResponse(
        pageSchema(schema),
        await api.get<unknown>(`/me/${path}`, {
          query: listParams({ limit: PROGRESS_PAGE_SIZE, offset: pageParam }),
          signal,
        }),
      ),
    getNextPageParam: (last, all) => {
      const loaded = all.reduce((sum, page) => sum + page.items.length, 0);
      return loaded < last.total && last.items.length > 0 ? loaded : undefined;
    },
  });
}

export const usePortalRecords = (): ProgressList<MeRecordView> =>
  useProgressList("records", meRecordSchema);
export const usePortalRms = (): ProgressList<MeRmView> =>
  useProgressList("rms", meRmSchema);
export const usePortalBenchmarks = (): ProgressList<MeBenchmarkRowView> =>
  useProgressList("benchmarks", meBenchmarkRowSchema);

/** Raíz propia, fuera de PORTAL_KEY: enviar un resultado relee todo `["portal"]` y no debe volver a abrir las medidas (una fila `reveal` cada vez). */
const METRICS_KEY = ["portal-health", "metrics"] as const;

/** Mis medidas en claro (tope 50 del api). Sin caché al salir (gcTime 0) ni relectura al enfocar: es un dato de salud. */
export function usePortalMetrics(): UseQueryResult<Page<MeMetricView>> {
  return useQuery({
    queryKey: METRICS_KEY,
    // Sin reintentos: cada lectura deja una fila `reveal`; un 409 o un 503 se explican de una vez.
    retry: false,
    queryFn: async ({ signal }) =>
      parseResponse(
        pageSchema(meMetricSchema),
        await api.get<unknown>("/me/metrics", {
          query: listParams({ limit: METRICS_LIMIT, offset: 0 }),
          signal,
        }),
      ),
    gcTime: 0,
    refetchOnWindowFocus: false,
  });
}

export interface AddMetricVariables {
  measured_on: string;
  weight_g: number;
  notes?: string;
}

/** POST /me/metrics: el socio sale de la sesión. Al terminar bien se relee la lista de medidas; el valor no queda en la caché de mutaciones. */
export function useAddMyMetric(): UseMutationResult<
  unknown,
  Error,
  AddMetricVariables
> {
  const queryClient = useQueryClient();
  return useSensitiveMutation<unknown, Error, AddMetricVariables>({
    mutationFn: async (body) =>
      parseResponse(
        meMetricCreatedSchema,
        await api.post<unknown>("/me/metrics", { body }),
      ),
    // Sin esperar la relectura: el peso ya quedó guardado aunque la lista tarde o falle.
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: METRICS_KEY });
    },
  });
}

/** Raíz propia, fuera de PORTAL_KEY: enviar un resultado no debe volver a abrir «Mis datos» (una fila `reveal` cada vez). */
const PROFILE_KEY = ["portal-health", "profile"] as const;

/** Mis datos (teléfono, correo y contacto en claro; documento enmascarado). Sin caché al salir ni relectura al enfocar; sin reintentos (cada lectura cuenta en `portal-reveal`). */
export function usePortalProfile(): UseQueryResult<MeProfileView> {
  return useQuery({
    queryKey: PROFILE_KEY,
    retry: false,
    queryFn: async ({ signal }) =>
      parseResponse(meProfileSchema, await api.get<unknown>("/me", { signal })),
    gcTime: 0,
    // Cada lectura deja una fila `reveal`: solo se relee al guardar (invalidateQueries) o con «Reintentar».
    staleTime: Infinity,
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
  });
}

/** PATCH /me: el api responde 204 sin releer; la mutación termina cuando GET /me ya volvió con lo guardado. */
export function useUpdateProfile(): UseMutationResult<
  undefined,
  Error,
  ProfilePatch
> {
  const queryClient = useQueryClient();
  return useSensitiveMutation<undefined, Error, ProfilePatch>({
    mutationFn: async (patch) => {
      await api.patch<unknown>("/me", { body: patch });
      return undefined;
    },
    onSuccess: () => queryClient.invalidateQueries({ queryKey: PROFILE_KEY }),
  });
}

export interface ChangeMyPasswordInput {
  currentPassword: string;
  newPassword: string;
}

const accessTokenOutSchema = z.object({
  access_token: z.string().min(1),
  token_type: z.literal("bearer"),
  expires_in: z.number().int().positive(),
});

export const SESSION_CHANGED_MESSAGE =
  "Tu contraseña se cambió, pero tu sesión se cerró mientras tanto. Inicia sesión con la contraseña nueva.";

async function changeMyPassword({
  currentPassword,
  newPassword,
}: ChangeMyPasswordInput): Promise<undefined> {
  // La sesión que pidió el cambio: si al volver es otra (o ninguna), el token nuevo no es de ella.
  const requestedBy = getSession().user?.id;
  const out = parseResponse(
    accessTokenOutSchema,
    await api.post<unknown>("/me/password", {
      body: { current_password: currentPassword, new_password: newPassword },
    }),
  );
  const { user } = getSession();
  if (!user || user.id !== requestedBy)
    throw new ApiError({
      status: 0,
      code: CLIENT_ERROR_CODES.sessionChanged,
      message: SESSION_CHANGED_MESSAGE,
    });
  setSession({
    accessToken: out.access_token,
    user: { ...user, mustChangePassword: false },
  });
  adoptAccessToken(out.access_token, out.expires_in);
  return undefined;
}

/** POST /me/password (alias socio de /auth/me/password): el api revoca las demás sesiones y devuelve un access nuevo. Las contraseñas no quedan en la caché (useSensitiveMutation). */
export function useChangeMyPassword(): UseMutationResult<
  undefined,
  Error,
  ChangeMyPasswordInput
> {
  return useSensitiveMutation<undefined, Error, ChangeMyPasswordInput>({
    mutationFn: changeMyPassword,
  });
}
