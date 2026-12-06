// S10-F1 (US-188; S10-D13) · Portal_Pagos.html: «Cargar más», la lista del socio que crece de a una página en lugar de paginar con números.
// - Sin más páginas no pinta nada. Con más, un botón de 44 px que pide la siguiente (`onLoadMore`).
// - Cargando: botón ocupado y deshabilitado, con «Cargando más…» anunciado en una región `status`.
// - Con `error`: el mensaje se anuncia (`alert`) y el botón pasa a «Reintentar»; lo ya cargado no se toca.
import { Button } from "./Button";
import styles from "./LoadMore.module.css";

export interface LoadMoreProps {
  /** ¿Quedan páginas por pedir? */
  hasMore: boolean;
  /** Se está pidiendo la siguiente. */
  loading: boolean;
  onLoadMore: () => void;
  /** Etiqueta del botón; «Cargar más» por omisión. */
  label?: string;
  /** El mensaje de por qué falló la última petición (en palabras de la pantalla). */
  error?: string | null | undefined;
}

export const LOAD_MORE_LABEL = "Cargar más";
export const LOAD_MORE_BUSY = "Cargando más…";

export function LoadMore({ hasMore, loading, onLoadMore, label = LOAD_MORE_LABEL, error }: LoadMoreProps) {
  if (!hasMore) return null;
  const failed = typeof error === "string" && error !== "" && !loading;
  return (
    <div className={styles.root}>
      {failed ? (
        <p role="alert" className={styles.error}>
          {error}
        </p>
      ) : null}
      <Button variant="secondary" className={styles.button} loading={loading} onClick={onLoadMore}>
        {loading ? LOAD_MORE_BUSY : failed ? "Reintentar" : label}
      </Button>
      <span role="status" className={styles.srOnly}>
        {loading ? LOAD_MORE_BUSY : ""}
      </span>
    </div>
  );
}
