// S10-F2 · US-189 (Portal_WODs.html): «WODs» del socio. El WOD de hoy (GET /me/wod-today) con el formulario para enviar mi marca
// (POST /me/results, queda «Por validar») y mi historial (GET /me/results, «Cargar más»). Un resultado propio de hoy decide si se ve el
// formulario: con uno «Por validar» o «Validado» no (daría 409); tras un «Descartado» se puede enviar otro (S10-D34).
// Estados: carga con esqueleto anunciado, error con Reintentar (el 403 de una cuenta que no es de socio no lo ofrece), vacío del historial.
// DESIGN-GAP (S10-D46): «Buscar» y los filtros por fecha o movimiento no existen en el api (solo `benchmark`); el leaderboard del día y
// «PR» en la fila tampoco llegan al socio; «Pedir corrección» no tiene ruta.
import { Button } from "../../../shared/ui/Button";
import { LoadMore } from "../../../shared/ui/LoadMore";
import { usePortalResults, usePortalWodToday } from "../api";
import { ResultRow } from "../components/ResultRow";
import { TodayWod } from "../components/TodayWod";
import { moreResultsError, resultsError, todayError } from "../portalErrors";
import type { MeResultView } from "../schemas";
import styles from "./PortalPage.module.css";

const HISTORY_ID = "portal-wods-history";
const SKELETON_ROWS = 3;
const FORBIDDEN = 403;

function Retry({ onRetry }: { onRetry: () => void }) {
  return (
    <Button variant="secondary" onClick={onRetry}>
      Reintentar
    </Button>
  );
}

export default function PortalWods() {
  const wodQuery = usePortalWodToday();
  const resultsQuery = usePortalResults();
  const pages = resultsQuery.data?.pages;
  const results: MeResultView[] = pages?.flatMap((page) => page.items) ?? [];
  const wodError = wodQuery.data === undefined ? todayError(wodQuery.error) : null;
  const listError = pages === undefined ? resultsError(resultsQuery.error) : null;
  const moreError = resultsQuery.isFetchNextPageError ? moreResultsError(resultsQuery.error)?.message : null;
  const wod = wodQuery.data;
  const mine = wod === undefined || wod === null ? null : (results.find((row) => row.wod_id === wod.id) ?? null);
  const forbidden = wodError?.status === FORBIDDEN || listError?.status === FORBIDDEN;

  if (forbidden) {
    return (
      <div className={styles.page}>
        <h1 className={styles.title}>WODs</h1>
        <p role="alert" className={styles.error}>
          {(wodError ?? listError)?.message}
        </p>
      </div>
    );
  }

  const loading = wodQuery.data === undefined && !wodError;

  return (
    <div className={styles.page}>
      <h1 className={styles.title}>WODs</h1>
      {loading ? (
        <div aria-busy="true" className={styles.page}>
          <p role="status" className={styles.srOnly}>
            Cargando tus WODs…
          </p>
          <div className={styles.skeletonCard} aria-hidden="true" />
        </div>
      ) : wodError ? (
        <div className={styles.error} role="alert">
          <p className={styles.text}>{wodError.message}</p>
          <Retry
            onRetry={() => {
              void wodQuery.refetch();
            }}
          />
        </div>
      ) : wod === null || wod === undefined ? (
        <section className={styles.box} aria-label="WOD de hoy">
          <p className={styles.text}>Hoy no hay WOD publicado.</p>
        </section>
      ) : pages === undefined && !listError ? (
        <div className={styles.skeletonCard} aria-hidden="true" />
      ) : listError ? (
        <section className={styles.box} aria-label="WOD de hoy">
          <h2 className={styles.emptyTitle}>{wod.title}</h2>
          <p className={styles.text}>El formulario aparece cuando carguen tus resultados: así evitamos enviar dos veces la misma marca.</p>
        </section>
      ) : (
        <TodayWod wod={wod} mine={mine} />
      )}

      <section className={styles.page} aria-labelledby={HISTORY_ID}>
        <h2 id={HISTORY_ID} className={styles.emptyTitle}>
          Mi historial
        </h2>
        {pages === undefined ? (
          listError ? (
            <div className={styles.error} role="alert">
              <p className={styles.text}>{listError.message}</p>
              <Retry
                onRetry={() => {
                  void resultsQuery.refetch();
                }}
              />
            </div>
          ) : (
            <div aria-busy="true" className={styles.page}>
              {Array.from({ length: SKELETON_ROWS }, (_, i) => (
                <div key={i} className={styles.skeletonRow} aria-hidden="true" />
              ))}
            </div>
          )
        ) : results.length === 0 ? (
          <div className={styles.empty}>
            <h3 className={styles.emptyTitle}>Aún no tienes resultados</h3>
            <p className={styles.note}>Cuando envíes tu marca del WOD de hoy, o el coach la registre, aparecerá aquí.</p>
          </div>
        ) : (
          <ul className={styles.list} aria-label="Mis resultados">
            {results.map((row) => (
              <ResultRow key={row.id} result={row} />
            ))}
          </ul>
        )}
        <LoadMore
          hasMore={resultsQuery.hasNextPage}
          loading={resultsQuery.isFetchingNextPage}
          error={moreError}
          onLoadMore={() => {
            void resultsQuery.fetchNextPage();
          }}
        />
      </section>
    </div>
  );
}
