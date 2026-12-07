// S10-F3 · US-191 (Portal_Progreso.html, «Medidas»): GET /me/metrics (mis medidas EN CLARO, tope 50; una fila `reveal` de auditoría por lectura) y el formulario
// «Registrar mi peso». Es un dato de salud: la consulta no queda en la caché al salir (gcTime 0) y no se relee al enfocar la ventana.
// - Gráfica de peso (TrendChart) y lista con la fecha, el peso, lo que tomó el coach (estatura, % de grasa, notas) y quién lo registró, siempre con texto.
// - Carga con esqueleto anunciado; error con «Reintentar» (el 409 de autorización y el 503 del custodio explican qué pasó); vacío con texto.
// DESIGN-GAP: el diseño dice «las demás las toma el coach»: el api devuelve también las del coach (y sus notas) y aquí se muestran con «Registrado por tu coach».
import { cx } from "../../../shared/ui/cx";
import { HTTP_FORBIDDEN } from "../../../core/api/status";
import { formatDate } from "../../../core/i18n/format";
import { formatWeightKg } from "../../../shared/data/score";
import { Button } from "../../../shared/ui/Button";
import { TrendChart, type TrendPoint } from "../../../shared/ui/TrendChart";
import { usePortalMetrics } from "../api";
import { metricsError } from "../portalErrors";
import { METRICS_LIMIT, type MeMetricView } from "../schemas";
import styles from "./Progress.module.css";
import { WeightForm } from "./WeightForm";

const SKELETON_ROWS = 3;

function weightPoints(metrics: readonly MeMetricView[]): TrendPoint[] {
  return metrics
    .filter(
      (metric): metric is MeMetricView & { weight_g: number } =>
        metric.weight_g !== null,
    )
    .sort((a, b) => a.measured_on.localeCompare(b.measured_on))
    .map((metric, index) => ({
      id: `${metric.measured_on}-${String(index)}`,
      label: formatDate(metric.measured_on),
      value: metric.weight_g,
      text: formatWeightKg(metric.weight_g),
    }));
}

function MetricRow({ metric }: { metric: MeMetricView }) {
  return (
    <li className={styles.row}>
      <div className={styles.body}>
        <b className={styles.title}>
          {metric.weight_g === null
            ? "Sin peso"
            : formatWeightKg(metric.weight_g)}
        </b>
        <span className={styles.meta}>
          <span>{formatDate(metric.measured_on)}</span>
          {metric.height_cm === null ? null : (
            <span>{`Estatura ${String(metric.height_cm)} cm`}</span>
          )}
          {metric.body_fat_pct === null ? null : (
            <span>{`Grasa ${String(metric.body_fat_pct)} %`}</span>
          )}
        </span>
        {metric.notes === null || metric.notes === "" ? null : (
          <p className={styles.notes}>{metric.notes}</p>
        )}
      </div>
      <span
        className={cx(
          styles.tag,
          styles.kind,
          metric.recorded_by_me && styles.mine,
        )}
      >
        {metric.recorded_by_me
          ? "Registrado por ti"
          : "Registrado por tu coach"}
      </span>
    </li>
  );
}

function History() {
  const query = usePortalMetrics();
  const page = query.data;
  if (page === undefined) {
    const error = query.isError ? metricsError(query.error) : null;
    if (error) {
      return (
        <div className={styles.error} role="alert">
          <p className={styles.text}>{error.message}</p>
          {error.status === HTTP_FORBIDDEN ? null : (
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
      );
    }
    return (
      <div aria-busy="true" className={styles.panel}>
        <p role="status" className={styles.srOnly}>
          Cargando tus medidas…
        </p>
        {Array.from({ length: SKELETON_ROWS }, (_, i) => (
          <div key={i} className={styles.skeleton} aria-hidden="true" />
        ))}
      </div>
    );
  }
  if (page.items.length === 0) {
    return (
      <div className={styles.empty}>
        <h2 className={styles.heading}>Aún no tienes medidas</h2>
        <p className={styles.note}>
          Registra tu peso aquí abajo y verás cómo evoluciona. Las medidas que
          tome tu coach también aparecerán.
        </p>
      </div>
    );
  }
  return (
    <>
      <div className={styles.box}>
        <h2 className={styles.heading}>Peso</h2>
        <TrendChart
          title="Peso"
          points={weightPoints(page.items)}
          emptyMessage="Aún no hay un peso para graficar."
        />
      </div>
      <ul className={styles.list} aria-label="Mis medidas">
        {page.items.map((metric, index) => (
          <MetricRow
            key={`${metric.measured_on}-${String(index)}`}
            metric={metric}
          />
        ))}
      </ul>
      {page.total > page.items.length ? (
        <p
          className={styles.note}
        >{`Mostramos tus ${String(METRICS_LIMIT)} medidas más recientes.`}</p>
      ) : null}
    </>
  );
}

export function MetricsPanel() {
  return (
    <div className={styles.panel}>
      <History />
      <section className={styles.box} aria-labelledby="portal-weight-title">
        <h2 id="portal-weight-title" className={styles.heading}>
          Registra tu peso
        </h2>
        <p className={styles.note}>
          Se guarda cifrado. Solo tú y el personal autorizado del box ven tus
          medidas.
        </p>
        <WeightForm />
      </section>
    </div>
  );
}
