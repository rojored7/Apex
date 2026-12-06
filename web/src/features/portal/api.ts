// S10-F1 (US-187, US-188): datos del portal del socio. Todo sale de `/me/*`: el id del socio lo pone el servidor desde la
// sesión (S10-D29), nunca el cliente; por eso ninguna ruta ni clave lleva un `member_id`.
// - usePortalSummary: GET /me/summary (plan, saldo, WOD de hoy y mi resultado).
// - usePortalWodToday: GET /me/wod-today para la descripción (WodCard solo lo monta si hay WOD hoy).
// - usePortalPayments: GET /me/payments por páginas (`useInfiniteQuery`, offset = páginas ya cargadas × tamaño) con `year` opcional (el valor `todos` es solo de la URL del front; al api no se le manda `year`).
// El recibo (GET /me/payments/{id}/receipt.pdf) lo baja PaymentRow con `useBlobDownload`: el PDF no pasa por la caché.
import { useInfiniteQuery, useQuery, type InfiniteData, type UseInfiniteQueryResult, type UseQueryResult } from "@tanstack/react-query";
import { api } from "../../core/api/client";
import { pageSchema, type Page } from "../../core/api/page";
import { listParams } from "../../core/api/query";
import { parseResponse } from "../../core/api/response";
import { mePaymentSchema, meSummarySchema, meWodSchema, PAYMENTS_PAGE_SIZE, type MePaymentView, type MeSummaryView, type MeWodView } from "./schemas";

export const PORTAL_KEY = ["portal"] as const;

export function usePortalSummary(): UseQueryResult<MeSummaryView> {
  return useQuery({
    queryKey: [...PORTAL_KEY, "summary"],
    queryFn: async ({ signal }) => parseResponse(meSummarySchema, await api.get<unknown>("/me/summary", { signal })),
  });
}

export function usePortalWodToday(): UseQueryResult<MeWodView | null> {
  return useQuery({
    queryKey: [...PORTAL_KEY, "wod-today"],
    queryFn: async ({ signal }) => parseResponse(meWodSchema.nullable(), await api.get<unknown>("/me/wod-today", { signal })),
  });
}

/** `year` es el año civil de Bogotá; `null` pide todos (sin el parámetro). */
export function usePortalPayments(year: number | null): UseInfiniteQueryResult<InfiniteData<Page<MePaymentView>, number>> {
  return useInfiniteQuery({
    queryKey: [...PORTAL_KEY, "payments", year],
    initialPageParam: 0,
    queryFn: async ({ pageParam, signal }) =>
      parseResponse(pageSchema(mePaymentSchema), await api.get<unknown>("/me/payments", { query: listParams({ limit: PAYMENTS_PAGE_SIZE, offset: pageParam, ...(year === null ? {} : { year }) }), signal })),
    getNextPageParam: (last, all) => {
      const loaded = all.reduce((sum, page) => sum + page.items.length, 0);
      return loaded < last.total && last.items.length > 0 ? loaded : undefined;
    },
  });
}
