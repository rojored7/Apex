// S10-F3 · US-191 (Portal_Progreso.html, «Benchmarks · Helen»): GET /me/benchmarks por páginas, una fila por benchmark con su mejor marca. La fila es un
// botón que abre la serie (GET /me/benchmarks/{id}): la gráfica de mis intentos y su lista con el nivel; el mejor lleva «Mejor» con texto.
import { useState } from "react";
import { formatDate } from "../../../core/i18n/format";
import { LEVEL_LABELS } from "../../../shared/data/results";
import { isScoreKind } from "../../../shared/data/score";
import { StatusTag } from "../../../shared/ui/StatusTag";
import { TrendChart, type TrendPoint } from "../../../shared/ui/TrendChart";
import { useMyBenchmark, usePortalBenchmarks } from "../api";
import { markText, scoreText } from "../markText";
import { benchmarksError, seriesError } from "../portalErrors";
import type { MeBenchmarkRowView, MeBenchmarkView } from "../schemas";
import { PagedPanel } from "./PagedPanel";
import styles from "./Progress.module.css";

type Attempt = MeBenchmarkView["attempts"][number];

/** El número que se dibuja: segundos, carga o repeticiones; en rondas + repeticiones, las rondas pesan más. `null` si el intento no tiene marca (un DNF por tiempo). */
function chartValue(scoreType: string, attempt: Attempt): number | null {
  if (scoreType === "time") return attempt.seconds;
  if (scoreType === "load") return attempt.load_g;
  if (scoreType === "rounds_reps")
    return attempt.rounds === null
      ? null
      : attempt.rounds * 100_000 + (attempt.reps ?? 0);
  return attempt.reps;
}

function attemptPoints(series: MeBenchmarkView): TrendPoint[] {
  const ordered = [...series.attempts].sort((a, b) =>
    a.wod_date.localeCompare(b.wod_date),
  );
  return ordered.flatMap((attempt, index) => {
    const value = chartValue(series.score_type, attempt);
    return value === null
      ? []
      : [
          {
            id: `${attempt.wod_id}-${String(index)}`,
            label: formatDate(attempt.wod_date),
            value,
            text: scoreText(series.score_type, attempt),
            isBest: attempt.is_best,
          },
        ];
  });
}

function Series({ benchmarkId, name }: { benchmarkId: string; name: string }) {
  const query = useMyBenchmark(benchmarkId);
  const error = query.isError ? seriesError(query.error) : null;
  if (error)
    return (
      <p role="alert" className={styles.note}>
        {error.message}
      </p>
    );
  const series = query.data;
  if (series === undefined)
    return (
      <p role="status" className={styles.note}>
        Cargando tus intentos…
      </p>
    );
  const attempts = [...series.attempts].sort((a, b) =>
    b.wod_date.localeCompare(a.wod_date),
  );
  return (
    <div className={styles.detail}>
      <TrendChart
        title={name}
        points={attemptPoints(series)}
        lowerIsBetter={series.score_type === "time"}
        emptyMessage="Sin marcas para graficar."
      />
      <ul className={styles.list} aria-label={`Mis intentos de ${name}`}>
        {attempts.map((attempt, index) => (
          <li key={`${attempt.wod_id}-${String(index)}`} className={styles.row}>
            <span>{`${formatDate(attempt.wod_date)} · ${LEVEL_LABELS[attempt.level]}`}</span>
            <span className={styles.side}>
              <b>{scoreText(series.score_type, attempt)}</b>
              {attempt.is_best ? <StatusTag mark="best" /> : null}
            </span>
          </li>
        ))}
      </ul>
      {series.truncated ? (
        <p className={styles.note}>Mostramos tus intentos más recientes.</p>
      ) : null}
    </div>
  );
}

function BenchmarkRow({ row }: { row: MeBenchmarkRowView }) {
  const [open, setOpen] = useState(false);
  const known = isScoreKind(row.score_type);
  return (
    <li>
      <button
        type="button"
        className={styles.toggle}
        aria-expanded={open}
        onClick={() => {
          setOpen((value) => !value);
        }}
      >
        <span className={styles.body}>
          <b className={styles.title}>{row.name}</b>
          <span
            className={styles.meta}
          >{`${String(row.attempts)} ${row.attempts === 1 ? "intento" : "intentos"} · último ${formatDate(row.last_on)}`}</span>
        </span>
        <span className={styles.side}>
          <b>{known ? markText(row.score_type, row.best) : "—"}</b>
          <span className={styles.note}>
            {open ? "Ocultar" : "Ver intentos"}
          </span>
        </span>
      </button>
      {open ? <Series benchmarkId={row.benchmark_id} name={row.name} /> : null}
    </li>
  );
}

export function BenchmarksPanel() {
  const query = usePortalBenchmarks();
  return (
    <PagedPanel
      query={query}
      label="Mis benchmarks"
      loadingText="Cargando tus benchmarks…"
      toError={benchmarksError}
      emptyTitle="Aún no tienes benchmarks"
      emptyNote="Cuando tengas un resultado de un benchmark como Helen o Fran, verás aquí cómo mejora tu marca."
      renderRow={(row) => <BenchmarkRow key={row.benchmark_id} row={row} />}
    />
  );
}
