// S10-F3 · US-191: el marco común de una lista de «Mi progreso» con «Cargar más» (Récords, RMs y Benchmarks).
// - Cargando: esqueleto con la forma de las filas y un estado anunciado. Error: texto en palabras de la pantalla y «Reintentar»
//   (el 403 de una cuenta que no es de socio no lo ofrece). Vacío: título y nota. Con datos: la lista y «Cargar más».
import type {
  InfiniteData,
  UseInfiniteQueryResult,
} from "@tanstack/react-query";
import type { ReactNode } from "react";
import type { Page } from "../../../core/api/page";
import { HTTP_FORBIDDEN } from "../../../core/api/status";
import type { ApiError } from "../../../core/api/errors";
import { Button } from "../../../shared/ui/Button";
import { LoadMore } from "../../../shared/ui/LoadMore";
import { moreProgressError } from "../portalErrors";
import styles from "./Progress.module.css";

const SKELETON_ROWS = 3;

export interface PagedPanelProps<T> {
  query: UseInfiniteQueryResult<InfiniteData<Page<T>, number>>;
  /** Nombre accesible de la lista («Mis récords»). */
  label: string;
  loadingText: string;
  /** El error de la primera página en palabras de la pantalla. */
  toError: (error: unknown) => ApiError | null;
  emptyTitle: string;
  emptyNote: string;
  renderRow: (row: T) => ReactNode;
  /** Un arreglo de filas ya listo (por ejemplo para mostrar algo entre la lista y «Cargar más»). */
  footer?: ReactNode;
}

export function PagedPanel<T>({
  query,
  label,
  loadingText,
  toError,
  emptyTitle,
  emptyNote,
  renderRow,
  footer,
}: PagedPanelProps<T>) {
  const pages = query.data?.pages;
  if (pages === undefined) {
    const error = query.isError ? toError(query.error) : null;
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
          {loadingText}
        </p>
        {Array.from({ length: SKELETON_ROWS }, (_, i) => (
          <div key={i} className={styles.skeleton} aria-hidden="true" />
        ))}
      </div>
    );
  }
  const rows = pages.flatMap((page) => page.items);
  const moreError = query.isFetchNextPageError
    ? moreProgressError(query.error)?.message
    : null;
  return (
    <div className={styles.panel}>
      {rows.length === 0 ? (
        <div className={styles.empty}>
          <h2 className={styles.heading}>{emptyTitle}</h2>
          <p className={styles.note}>{emptyNote}</p>
        </div>
      ) : (
        <ul className={styles.list} aria-label={label}>
          {rows.map(renderRow)}
        </ul>
      )}
      {footer}
      <LoadMore
        hasMore={query.hasNextPage}
        loading={query.isFetchingNextPage}
        error={moreError}
        onLoadMore={() => {
          void query.fetchNextPage();
        }}
      />
    </div>
  );
}
