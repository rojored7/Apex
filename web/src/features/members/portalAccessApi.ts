// S10-F6 · US-185 (front): datos de «Acceso al portal» de la ficha (solo admin).
// - usePortalAccount(memberId): GET /members/{id}/portal-account, clave ["members", "portal-account", id].
// - useCreatePortalAccount(memberId): POST /members/{id}/portal-account. useResendPortalInvite(): POST /users/{id}/resend-link.
// - Las dos mutaciones pasan por useSensitiveMutation (gcTime 0 y reset al terminar): el enlace de activación, que solo existe en esa
//   respuesta, no queda en la caché de mutaciones; lo recibe quien llama y lo guarda en el estado de la pantalla hasta cerrarlo.
// - Un 409 o un 404 es que el estado cambió: se relee.
import { useQuery, useQueryClient, type UseMutationResult, type UseQueryResult } from "@tanstack/react-query";
import { api } from "../../core/api/client";
import { isApiError } from "../../core/api/errors";
import { parseResponse } from "../../core/api/response";
import { HTTP_CONFLICT, HTTP_NOT_FOUND } from "../../core/api/status";
import { useSensitiveMutation } from "../../core/api/useSensitiveMutation";
import { isUuid } from "../../shared/lib/ids";
import { portalAccountCreatedSchema, portalAccountStatusSchema, resentInviteSchema, type IssuedInvite, type PortalAccountStatusView } from "./portalAccessSchemas";

export const portalAccountKey = (memberId: string): readonly ["members", "portal-account", string] => ["members", "portal-account", memberId];
const accountPath = (memberId: string): string => `/members/${encodeURIComponent(memberId)}/portal-account`;

export function usePortalAccount(memberId: string): UseQueryResult<PortalAccountStatusView> {
  return useQuery({
    queryKey: portalAccountKey(memberId),
    queryFn: async ({ signal }) => parseResponse(portalAccountStatusSchema, await api.get<unknown>(accountPath(memberId), { signal })),
    enabled: isUuid(memberId),
    refetchOnWindowFocus: false,
  });
}

/** Al terminar bien, o con un 409 o 404 (el estado cambió), se relee el estado de la cuenta. */
function useRefreshOptions(memberId: string): { onSuccess: () => void; onError: (error: unknown) => void } {
  const queryClient = useQueryClient();
  const refresh = (): void => {
    void queryClient.invalidateQueries({ queryKey: portalAccountKey(memberId) });
  };
  return {
    onSuccess: refresh,
    onError: (error) => {
      if (isApiError(error) && (error.status === HTTP_CONFLICT || error.status === HTTP_NOT_FOUND)) refresh();
    },
  };
}

export function useCreatePortalAccount(memberId: string): UseMutationResult<IssuedInvite, Error, undefined> {
  const options = useRefreshOptions(memberId);
  return useSensitiveMutation<IssuedInvite, Error, undefined>({
    ...options,
    mutationFn: async () => {
      const out = parseResponse(portalAccountCreatedSchema, await api.post<unknown>(accountPath(memberId)));
      return { kind: "created", emailSent: out.email_sent, activationUrl: out.email_sent ? null : out.activation_url, expiresAt: out.expires_at };
    },
  });
}

export function useResendPortalInvite(memberId: string): UseMutationResult<IssuedInvite, Error, string> {
  const options = useRefreshOptions(memberId);
  return useSensitiveMutation<IssuedInvite, Error, string>({
    ...options,
    mutationFn: async (userId) => {
      const out = parseResponse(resentInviteSchema, await api.post<unknown>(`/users/${encodeURIComponent(userId)}/resend-link`));
      return { kind: "resent", emailSent: out.email_sent, activationUrl: out.email_sent ? null : (out.url ?? null), expiresAt: out.expires_at };
    },
  });
}
