// S10-F1 · US-187 (Portal_Inicio.html): Inicio del socio. GET /me/summary → «Hola, {nombre}», «Mi plan» (PlanCard) y «WOD de hoy»
// con mi resultado (WodCard). Estados: carga (esqueleto anunciado), error con Reintentar y el 403 de una cuenta que no es de socio.
// DESIGN-GAP (S10-D46): el contador de avisos de la cabecera, «nuevo PR», «Clases asistidas», «Racha» y «Próxima clase» no tienen
// dato en el api (no hay reservas ni lectura de asistencia para el socio) y no se dibujan.
import { Button } from "../../../shared/ui/Button";
import { usePortalSummary } from "../api";
import { PlanCard } from "../components/PlanCard";
import { WodCard } from "../components/WodCard";
import { homeError } from "../portalErrors";
import styles from "./PortalPage.module.css";

export default function PortalHome() {
  const query = usePortalSummary();
  const summary = query.data;
  const error = homeError(query.error);

  if (summary === undefined) {
    if (error) {
      return (
        <div className={styles.page}>
          <div className={styles.error} role="alert">
            <p className={styles.text}>{error.message}</p>
            {error.status === 403 ? null : (
              <Button
                variant="secondary"
                onClick={() => {
                  void query.refetch();
                }}
              >
                Reintentar
              </Button>
            )}
          </div>
        </div>
      );
    }
    return (
      <div className={styles.page} aria-busy="true">
        <p role="status" className={styles.srOnly}>
          Cargando tu inicio…
        </p>
        <div className={styles.skeletonTitle} aria-hidden="true" />
        <div className={styles.skeletonCard} aria-hidden="true" />
        <div className={styles.skeletonCard} aria-hidden="true" />
      </div>
    );
  }

  return (
    <div className={styles.page}>
      <h1 className={styles.title}>{`Hola, ${summary.first_name}`}</h1>
      <PlanCard summary={summary} />
      <WodCard wod={summary.wod_today} mark={summary.my_result} />
    </div>
  );
}
