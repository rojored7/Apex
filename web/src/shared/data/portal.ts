// S10-F2 (S10-D46): datos que comparten las pantallas del portal del socio (una feature nunca importa de otra).
// - PORTAL_QUERY_KEY: la raíz de todas las consultas de `/me/*` (resumen, WOD de hoy, resultados, pagos).
// - invalidatePortalViews: tras enviar un resultado se relee todo lo que lo muestra (Inicio y Mis WODs).
import type { QueryClient } from "@tanstack/react-query";

export const PORTAL_QUERY_KEY = ["portal"] as const;

/** Devuelve la promesa de la relectura: quien necesite esperar (el envío) la espera; los demás la descartan con `void`. */
export function invalidatePortalViews(queryClient: QueryClient): Promise<void> {
  return queryClient.invalidateQueries({ queryKey: PORTAL_QUERY_KEY });
}
