// S10-F5 (US-193, US-194): datos de «Mis avisos». Todo sale de `/me/*`: el socio lo pone el servidor desde la sesión (S10-D29).
// - usePortalChannels: GET /me/channels. useSetChannel: PATCH /me/channels de a UN canal; la pantalla pinta lo que devuelve el api.
// - usePortalNotices: GET /me/notifications por páginas («Recibidos», solo los enviados).
// - fetchPushPublicKey: GET /me/push-public-key (la llave VAPID pública, no es secreta).
// - useRegisterPush y useUnregisterPush: POST y DELETE /me/push-subscription. El `endpoint` y las llaves salen del navegador, viajan en el cuerpo y
//   no se guardan en ninguna caché (useSensitiveMutation); ninguna respuesta los repite.
// Raíz propia de consultas: enviar un resultado (que relee `["portal"]`) no tiene por qué volver a pedir los avisos.
import { useInfiniteQuery, useQuery, useQueryClient, type InfiniteData, type UseInfiniteQueryResult, type UseMutationResult, type UseQueryResult } from "@tanstack/react-query";
import { api } from "../../core/api/client";
import { pageSchema, type Page } from "../../core/api/page";
import { listParams } from "../../core/api/query";
import { parseResponse } from "../../core/api/response";
import { useSensitiveMutation } from "../../core/api/useSensitiveMutation";
import {
  meChannelsSchema,
  meNoticeSchema,
  NOTICES_PAGE_SIZE,
  pushPublicKeySchema,
  pushSubscriptionCreatedSchema,
  type ChannelName,
  type MeChannelsView,
  type MeNoticeView,
} from "./noticeSchemas";
import { isSubscriptionGone } from "./noticeErrors";
import type { SubscriptionBody } from "../../shared/push/push";

export const NOTICES_KEY = ["portal-notices"] as const;
const CHANNELS_KEY = [...NOTICES_KEY, "channels"] as const;

export function usePortalChannels(): UseQueryResult<MeChannelsView> {
  return useQuery({
    queryKey: CHANNELS_KEY,
    queryFn: async ({ signal }) => parseResponse(meChannelsSchema, await api.get<unknown>("/me/channels", { signal })),
  });
}

export interface SetChannelVariables {
  channel: ChannelName;
  active: boolean;
}

/** PATCH /me/channels: activa o apaga UN canal. Al terminar bien, la pantalla toma la respuesta del api tal cual. */
export function useSetChannel(): UseMutationResult<MeChannelsView, Error, SetChannelVariables> {
  const queryClient = useQueryClient();
  return useSensitiveMutation<MeChannelsView, Error, SetChannelVariables>({
    mutationFn: async (body) => parseResponse(meChannelsSchema, await api.patch<unknown>("/me/channels", { body })),
    onSuccess: (channels) => {
      queryClient.setQueryData(CHANNELS_KEY, channels);
    },
  });
}

export function usePortalNotices(): UseInfiniteQueryResult<InfiniteData<Page<MeNoticeView>, number>> {
  return useInfiniteQuery({
    queryKey: [...NOTICES_KEY, "list"],
    initialPageParam: 0,
    queryFn: async ({ pageParam, signal }) =>
      parseResponse(
        pageSchema(meNoticeSchema),
        await api.get<unknown>("/me/notifications", { query: listParams({ limit: NOTICES_PAGE_SIZE, offset: pageParam }), signal }),
      ),
    getNextPageParam: (last, all) => {
      const loaded = all.reduce((sum, page) => sum + page.items.length, 0);
      return loaded < last.total && last.items.length > 0 ? loaded : undefined;
    },
  });
}

/** La llave pública VAPID del box; 503 `push_unavailable` si el push no está configurado. */
export async function fetchPushPublicKey(): Promise<string> {
  const out = parseResponse(pushPublicKeySchema, await api.get<unknown>("/me/push-public-key"));
  return out.public_key;
}

/** Tras un alta o una baja cambia si hay una suscripción viva: los interruptores de canales se vuelven a leer. */
function useInvalidateChannels(): () => Promise<void> {
  const queryClient = useQueryClient();
  return () => queryClient.invalidateQueries({ queryKey: CHANNELS_KEY });
}

/** POST /me/push-subscription: el alta de la suscripción de este navegador. */
export function useRegisterPush(): UseMutationResult<{ created: boolean }, Error, SubscriptionBody> {
  const invalidate = useInvalidateChannels();
  return useSensitiveMutation<{ created: boolean }, Error, SubscriptionBody>({
    mutationFn: async (body) => parseResponse(pushSubscriptionCreatedSchema, await api.post<unknown>("/me/push-subscription", { body })),
    onSuccess: invalidate,
  });
}

/** DELETE /me/push-subscription: la baja (lógica) de la suscripción de este navegador. */
export function useUnregisterPush(): UseMutationResult<undefined, Error, { endpoint: string }> {
  const invalidate = useInvalidateChannels();
  return useSensitiveMutation<undefined, Error, { endpoint: string }>({
    mutationFn: async (body) => {
      try {
        await api.delete<unknown>("/me/push-subscription", { body });
      } catch (failure) {
        // «Ya no estaba» en el api es lo mismo que haberla dado de baja: el resultado es el buscado.
        if (!isSubscriptionGone(failure)) throw failure;
      }
      return undefined;
    },
    onSuccess: invalidate,
  });
}
