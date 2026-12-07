// S10-F4 · US-192 (Portal_Datos.html, «Mi autorización de datos (ver)»): en v1.0 la autorización de datos la gestiona el administrador; el socio solo la VE.
// La fila no tiene interruptor ni botón: dice cuándo se otorgó, o que no hay una y que se pide en recepción. Comparte la lectura de GET /me con «Mis datos».
import { formatDate } from "../../../core/i18n/format";
import { usePortalProfile } from "../api";
import styles from "../pages/PortalData.module.css";

export const CONSENT_LABEL = "Mi autorización de datos";

function consentText(
  loading: boolean,
  consentAt: string | null | undefined,
): string {
  if (loading) return "Consultando…";
  if (consentAt === undefined) return "No pudimos consultarla ahora.";
  if (consentAt === null)
    return "Sin autorización registrada. Pídela en recepción.";
  return `Autorizada el ${formatDate(consentAt)}`;
}

export function ConsentRow() {
  const query = usePortalProfile();
  const text = consentText(
    query.isPending && !query.data,
    query.data ? query.data.data_consent_at : undefined,
  );
  return (
    <div className={styles.row}>
      <span className={styles.rowMain}>
        <span className={styles.rowTitle}>{CONSENT_LABEL}</span>
        <span className={styles.rowNote}>{text}</span>
      </span>
    </div>
  );
}
