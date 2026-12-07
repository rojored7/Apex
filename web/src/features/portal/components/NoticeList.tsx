// S10-F5 · US-193 (Portal_Avisos.html, «Recibidos»): los avisos que el box le envió al socio (solo `sent`), del más reciente al más antiguo.
// GET /me/notifications por páginas con «Cargar más». Cada aviso dice su texto y, debajo, cuándo y por qué canal («hoy, 7:00 a. m. · push»).
// Carga con esqueleto y estado anunciado, vacío con texto, error con Reintentar.
import { useState } from "react";
import { HTTP_FORBIDDEN } from "../../../core/api/status";
import { formatDate, formatRelativeTime } from "../../../core/i18n/format";
import { Button } from "../../../shared/ui/Button";
import { LoadMore } from "../../../shared/ui/LoadMore";
import { usePortalNotices } from "../noticesApi";
import { moreNoticesError, noticesError } from "../noticeErrors";
import { CHANNEL_SHORT_LABELS, type MeNoticeView } from "../noticeSchemas";
import styles from "./Notices.module.css";

const TITLE_ID = "portal-notices-title";
const SKELETON_ROWS = 3;

function noticeWhen(notice: MeNoticeView, nowMs: number): string {
  return notice.sent_at === null ? formatDate(notice.target_date) : formatRelativeTime(notice.sent_at, nowMs);
}

function NoticeBody() {
  const query = usePortalNotices();
  // El reloj se lee una vez al montar: el render queda puro y las filas no cambian de texto solas.
  const [nowMs] = useState(() => Date.now());
  const pages = query.data?.pages;
  if (pages === undefined) {
    const error = query.isError ? noticesError(query.error) : null;
    if (error)
      return (
        <div role="alert" className={styles.failure}>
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
    return (
      <div aria-busy="true" className={styles.section}>
        <p role="status" className={styles.srOnly}>
          Cargando tus avisos…
        </p>
        {Array.from({ length: SKELETON_ROWS }, (_, i) => (
          <div key={i} className={styles.skeletonRow} aria-hidden="true" />
        ))}
      </div>
    );
  }
  const rows = pages.flatMap((page) => page.items);
  const moreError = query.isFetchNextPageError ? moreNoticesError(query.error)?.message : null;
  return (
    <>
      {rows.length === 0 ? (
        <div className={styles.empty}>
          <h3 className={styles.emptyTitle}>Aún no tienes avisos</h3>
          <p className={styles.note}>Cuando el box te envíe un aviso, lo verás aquí.</p>
        </div>
      ) : (
        <ul className={styles.list} aria-labelledby={TITLE_ID}>
          {rows.map((notice) => (
            <li key={notice.id} className={styles.notice}>
              <span>{notice.body}</span>
              <span className={styles.note}>{`${noticeWhen(notice, nowMs)} · ${CHANNEL_SHORT_LABELS[notice.channel]}`}</span>
            </li>
          ))}
        </ul>
      )}
      <LoadMore
        hasMore={query.hasNextPage}
        loading={query.isFetchingNextPage}
        error={moreError}
        onLoadMore={() => {
          void query.fetchNextPage();
        }}
      />
    </>
  );
}

export function NoticeList() {
  return (
    <section aria-labelledby={TITLE_ID} className={styles.section}>
      <h2 id={TITLE_ID} className={styles.title}>
        Recibidos
      </h2>
      <NoticeBody />
    </section>
  );
}
