// S8-F3 · S8-D27 (front): datos de resultados que comparten `wods` y `results` (una feature nunca importa de otra).
// - useLeaderboard: GET /wods/{id}/leaderboard?level&sex&limit&offset (la posición la calcula el servidor, empates 1-2-2-4).
// - useWodResults: GET /wods/{id}/results?include_superseded (todos los resultados, con quién y cuándo).
// - useWodSessions: GET /class-sessions?wod_id (las sesiones que usan el WOD).
// - useVoidResult: POST /results/{id}/void (solo admin, S8-D46 b); el motivo no queda en la caché de mutaciones.
// - S10-F6 (US-190): usePendingResults (GET /wods/{id}/results?status=pending), useValidateResult, useRejectResult (motivo de una lista
//   cerrada) y useCorrectResult (PUT /results con supersedes_id: un resultado validado que reemplaza al pendiente).
import { keepPreviousData, useQuery, useQueryClient, type QueryClient, type UseMutationResult, type UseQueryResult } from "@tanstack/react-query";
import { z } from "zod";
import { api } from "../../core/api/client";
import { pageSchema, type Page } from "../../core/api/page";
import { listParams } from "../../core/api/query";
import { parseResponse } from "../../core/api/response";
import { useSensitiveMutation } from "../../core/api/useSensitiveMutation";
import type { ScoreSubmission } from "../results/score";
import { isApiError } from "../../core/api/errors";
import { HTTP_CONFLICT, HTTP_NOT_FOUND } from "../../core/api/status";
import { invalidateAthleteViews } from "./athletes";

export const RESULT_LEVELS = ["rx", "rx_plus", "scaled"] as const;
export type ResultLevel = (typeof RESULT_LEVELS)[number];
export type ResultSex = "f" | "m";

export const LEVEL_LABELS: Readonly<Record<ResultLevel, string>> = { rx: "RX", rx_plus: "RX+", scaled: "Escalado" };

const marks = {
  seconds: z.number().int().nullable(),
  rounds: z.number().int().nullable(),
  reps: z.number().int().nullable(),
  load_g: z.number().int().nullable(),
  capped: z.boolean(),
};

export const leaderboardRowSchema = z.object({
  position: z.number().int(),
  result_id: z.string().min(1),
  member_id: z.string().min(1),
  first_name: z.string(),
  last_initial: z.string(),
  level: z.enum(RESULT_LEVELS),
  ...marks,
});
export type LeaderboardRowView = z.infer<typeof leaderboardRowSchema>;

export const wodResultRowSchema = z.object({
  id: z.string().min(1),
  member_id: z.string().min(1),
  first_name: z.string(),
  last_name: z.string(),
  level: z.enum(RESULT_LEVELS),
  ...marks,
  is_current: z.boolean(),
  status: z.enum(["validated", "pending", "voided"]),
  source: z.enum(["desk", "kiosk", "portal"]),
  recorded_by: z.string(),
  recorded_by_name: z.string().nullable(),
  created_at: z.string(),
  session_id: z.string().nullable(),
  supersedes_id: z.string().nullable(),
  scaled_movement_ids: z.array(z.string()),
});
export type WodResultRowView = z.infer<typeof wodResultRowSchema>;

export const wodSessionSchema = z.object({
  id: z.string().min(1),
  session_date: z.string(),
  starts_at: z.string(),
  coach_name: z.string().nullable(),
  name: z.string().nullable(),
  status: z.enum(["scheduled", "cancelled", "done"]),
  attendance_count: z.number().int().nonnegative(),
  capacity: z.number().int(),
});
export type WodSessionView = z.infer<typeof wodSessionSchema>;

export const LEADERBOARD_QUERY_KEY = ["wod-leaderboard"] as const;
export const WOD_RESULTS_QUERY_KEY = ["wod-results"] as const;

/** Todo lo que muestra un resultado: ranking, lista, WODs, ficha del socio, tablet de la clase y el WOD de hoy de Inicio (M-5). */
const RESULT_VIEW_KEYS = [["wod-leaderboard"], ["wod-results"], ["wods"], ["wod"], ["member-results"], ["session-results"], ["dashboard"]] as const;

/** Guardar o anular un resultado relee todas las vistas que lo muestran (también las del atleta, S9-F1). */
export function invalidateResultViews(queryClient: QueryClient): void {
  for (const queryKey of RESULT_VIEW_KEYS) void queryClient.invalidateQueries({ queryKey });
  // S9-F1: un resultado derivado deja un RM o un récord nuevo; la pestaña Atleta lo relee.
  invalidateAthleteViews(queryClient);
}
export const WOD_SESSIONS_QUERY_KEY = ["wod-sessions"] as const;

export interface LeaderboardParams {
  limit: number;
  offset: number;
  level?: ResultLevel;
  sex?: ResultSex;
}

export interface WodResultsParams {
  limit: number;
  offset: number;
  includeSuperseded: boolean;
}

const wodPath = (id: string): string => `/wods/${encodeURIComponent(id)}`;

export function useLeaderboard(wodId: string, params: LeaderboardParams): UseQueryResult<Page<LeaderboardRowView>> {
  return useQuery({
    queryKey: [...LEADERBOARD_QUERY_KEY, wodId, params],
    queryFn: async ({ signal }) =>
      parseResponse(pageSchema(leaderboardRowSchema), await api.get<unknown>(`${wodPath(wodId)}/leaderboard`, { query: listParams({ ...params }), signal })),
    placeholderData: keepPreviousData,
    enabled: wodId !== "",
  });
}

export function useWodResults(wodId: string, params: WodResultsParams): UseQueryResult<Page<WodResultRowView>> {
  const { includeSuperseded, ...paging } = params;
  return useQuery({
    queryKey: [...WOD_RESULTS_QUERY_KEY, wodId, params],
    queryFn: async ({ signal }) =>
      parseResponse(
        pageSchema(wodResultRowSchema),
        await api.get<unknown>(`${wodPath(wodId)}/results`, { query: listParams({ ...paging, ...(includeSuperseded ? { include_superseded: true } : {}) }), signal }),
      ),
    placeholderData: keepPreviousData,
    enabled: wodId !== "",
  });
}

export interface WodSessionsParams {
  limit: number;
  offset: number;
  /** Ventana de fechas civiles (AAAA-MM-DD, Bogotá): el api exige `from` y `to` juntos (máx. 62 días); sin ellas, las del día del WOD. */
  from?: string;
  to?: string;
}

export function useWodSessions(wodId: string, params: WodSessionsParams): UseQueryResult<Page<WodSessionView>> {
  return useQuery({
    queryKey: [...WOD_SESSIONS_QUERY_KEY, wodId, params],
    queryFn: async ({ signal }) =>
      parseResponse(pageSchema(wodSessionSchema), await api.get<unknown>("/class-sessions", { query: listParams({ ...params, wod_id: wodId }), signal })),
    placeholderData: keepPreviousData,
    enabled: wodId !== "",
  });
}

export interface VoidResultVariables {
  id: string;
  reason: string;
}

const voidedSchema = z.object({ id: z.string().min(1) });

/** POST /results/{id}/void: la marca queda en la auditoría; el leaderboard y la lista se releen. */
export function useVoidResult(): UseMutationResult<null, Error, VoidResultVariables> {
  const queryClient = useQueryClient();
  return useSensitiveMutation<null, Error, VoidResultVariables>({
    mutationFn: async ({ id, reason }) => {
      parseResponse(voidedSchema, await api.post<unknown>(`/results/${encodeURIComponent(id)}/void`, { body: { reason } }));
      return null;
    },
    onSuccess: () => {
      invalidateResultViews(queryClient);
    },
  });
}

// ---------------------------------------------------------------------------------------
// S10-F6 · US-190: la bandeja «Por validar».
// ---------------------------------------------------------------------------------------
export const PENDING_PAGE_SIZE = 50;

/** Un 409 o un 404 es que el envío ya cambió (otra persona lo validó, lo descartó o lo reemplazó): la lista se relee. */
function refreshIfStale(queryClient: QueryClient, error: unknown): void {
  if (isApiError(error) && (error.status === HTTP_CONFLICT || error.status === HTTP_NOT_FOUND)) invalidateResultViews(queryClient);
}

export interface PendingResultsParams {
  limit: number;
  offset: number;
}

/** Los envíos del portal sin validar de un WOD (solo los vigentes pendientes; la lista pagina en el servidor). */
export function usePendingResults(wodId: string, params: PendingResultsParams): UseQueryResult<Page<WodResultRowView>> {
  return useQuery({
    queryKey: [...WOD_RESULTS_QUERY_KEY, wodId, "pending", params],
    queryFn: async ({ signal }) => parseResponse(pageSchema(wodResultRowSchema), await api.get<unknown>(`${wodPath(wodId)}/results`, { query: listParams({ ...params, status: "pending" }), signal })),
    placeholderData: keepPreviousData,
    enabled: wodId !== "",
  });
}

/** POST /results/{id}/validate: el resultado entra al leaderboard; las vistas se releen. */
export function useValidateResult(): UseMutationResult<null, Error, string> {
  const queryClient = useQueryClient();
  return useSensitiveMutation<null, Error, string>({
    mutationFn: async (id) => {
      parseResponse(voidedSchema, await api.post<unknown>(`/results/${encodeURIComponent(id)}/validate`));
      return null;
    },
    onSuccess: () => {
      invalidateResultViews(queryClient);
    },
    onError: (error) => {
      refreshIfStale(queryClient, error);
    },
  });
}

/** Los motivos de descarte son una lista cerrada, sin texto libre (S10-D34); el socio ve el texto que le toca. */
export const REJECT_REASONS = [
  { value: "marca_incorrecta", label: "Marca incorrecta" },
  { value: "no_asistio", label: "No asistió a la clase" },
  { value: "duplicado", label: "Duplicado" },
  { value: "otro", label: "Otro" },
] as const;
export type RejectReason = (typeof REJECT_REASONS)[number]["value"];

export interface RejectResultVariables {
  id: string;
  reason: RejectReason;
}

/** POST /results/{id}/reject {reason}. */
export function useRejectResult(): UseMutationResult<null, Error, RejectResultVariables> {
  const queryClient = useQueryClient();
  return useSensitiveMutation<null, Error, RejectResultVariables>({
    mutationFn: async ({ id, reason }) => {
      parseResponse(voidedSchema, await api.post<unknown>(`/results/${encodeURIComponent(id)}/reject`, { body: { reason } }));
      return null;
    },
    onSuccess: () => {
      invalidateResultViews(queryClient);
    },
    onError: (error) => {
      refreshIfStale(queryClient, error);
    },
  });
}

export interface CorrectResultVariables {
  wodId: string;
  memberId: string;
  /** La clase del envío, si la trae (un envío del portal no tiene). */
  sessionId: string | null;
  score: ScoreSubmission;
  /** El envío pendiente que se reemplaza. */
  supersedesId: string;
}

/** PUT /results con supersedes_id: la corrección queda validada y el pendiente deja de ser vigente. */
export function useCorrectResult(): UseMutationResult<null, Error, CorrectResultVariables> {
  const queryClient = useQueryClient();
  return useSensitiveMutation<null, Error, CorrectResultVariables>({
    mutationFn: async ({ wodId, memberId, sessionId, score, supersedesId }) => {
      parseResponse(
        voidedSchema,
        await api.put<unknown>("/results", {
          body: {
            wod_id: wodId,
            member_id: memberId,
            ...(sessionId === null ? {} : { session_id: sessionId }),
            level: score.level,
            capped: score.capped,
            scaled_movement_ids: score.scaled_movement_ids,
            ...(score.seconds === null ? {} : { seconds: score.seconds }),
            ...(score.rounds === null ? {} : { rounds: score.rounds }),
            ...(score.reps === null ? {} : { reps: score.reps }),
            ...(score.load_g === null ? {} : { load_g: score.load_g }),
            supersedes_id: supersedesId,
          },
        }),
      );
      return null;
    },
    onSuccess: () => {
      invalidateResultViews(queryClient);
    },
    onError: (error) => {
      refreshIfStale(queryClient, error);
    },
  });
}
