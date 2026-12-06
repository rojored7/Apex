// S10-F1 · US-188 (Portal_Pagos.html): «Mis pagos». «Membresía actual» (plan, rango, pagado y saldo) sale de GET /me/summary; la lista
// de GET /me/payments con chips de año (`?year=`: el actual por defecto, el anterior y «Todos» = `?year=todos`), «Cargar más» y
// «Recibo» por fila. El pago anulado se muestra con «Anulado», sin motivo ni recibo (S10-D13).
// Estados: carga con esqueleto, vacío «Aún no tienes pagos», error con Reintentar (la lista y el cuadro fallan por separado).
// DESIGN-GAP: el diseño dice «Los pagos anulados no se muestran al socio»; US-188 CA5 y RN-02 mandan mostrarlos con «Anulado».
import { useSearchParams } from "react-router";
import { formatCop, formatDateRange, todayBogota } from "../../../core/i18n/format";
import { Button } from "../../../shared/ui/Button";
import { Chips, type ChipOption } from "../../../shared/ui/Chips";
import { LoadMore } from "../../../shared/ui/LoadMore";
import { usePortalPayments, usePortalSummary } from "../api";
import { PaymentRow } from "../components/PaymentRow";
import { membershipBoxError, morePaymentsError, paymentsError } from "../portalErrors";
import styles from "./PortalPage.module.css";

const ALL = "todos";
const MIN_YEAR = 2000;
const MAX_YEAR = 2100;
const SKELETON_ROWS = 3;
const BOX_ID = "portal-membership-label";

/** El año del chip activo: `null` es «Todos»; sin `?year=` o con uno inválido, el año actual (Bogotá). */
function selectedYear(raw: string | null, current: number): number | null {
  if (raw === ALL) return null;
  const year = raw !== null && /^\d{4}$/.test(raw) ? Number(raw) : Number.NaN;
  return year >= MIN_YEAR && year <= MAX_YEAR ? year : current;
}

function yearOptions(current: number, selected: number | null): ChipOption[] {
  const years = [current, current - 1];
  if (selected !== null && !years.includes(selected)) years.push(selected);
  return [...years.map((year) => ({ value: String(year), label: String(year) })), { value: ALL, label: "Todos" }];
}

function MembershipBox() {
  const query = usePortalSummary();
  const summary = query.data;
  const error = membershipBoxError(query.error);
  const plan = summary?.membership ?? null;
  return (
    <section className={styles.box} aria-labelledby={BOX_ID} aria-busy={summary === undefined && !error ? true : undefined}>
      <p id={BOX_ID} className={styles.note}>
        Membresía actual
      </p>
      {summary === undefined ? (
        error ? (
          <>
            <p className={styles.text}>{error.message}</p>
            <Button
              variant="secondary"
              onClick={() => {
                void query.refetch();
              }}
            >
              Reintentar
            </Button>
          </>
        ) : (
          <>
            <p role="status" className={styles.srOnly}>
              Cargando tu membresía…
            </p>
            <div className={styles.skeletonRow} aria-hidden="true" />
          </>
        )
      ) : plan === null ? (
        <p className={styles.text}>No tienes una membresía vigente.</p>
      ) : (
        <>
          <p className={styles.boxLine}>
            <b>{plan.plan_name}</b>
            <span>{formatDateRange(plan.start_date, plan.end_date)}</span>
            <span>{formatCop(plan.agreed_price_cop)}</span>
          </p>
          <p className={styles.boxLine}>
            <span>{`Pagado: ${formatCop(plan.paid_cop ?? 0)}`}</span>
            <span>{`Saldo: ${formatCop(summary.balance_cop ?? 0)}`}</span>
          </p>
        </>
      )}
    </section>
  );
}

export default function PortalPayments() {
  const [params, setParams] = useSearchParams();
  const current = Number(todayBogota().slice(0, 4));
  const year = selectedYear(params.get("year"), current);
  const query = usePortalPayments(year);
  const pages = query.data?.pages;
  const payments = pages?.flatMap((page) => page.items) ?? [];
  const firstError = pages === undefined ? paymentsError(query.error) : null;
  const moreError = query.isFetchNextPageError ? morePaymentsError(query.error)?.message : null;
  const value = year === null ? ALL : String(year);

  const choose = (next: string[]): void => {
    const [picked] = next;
    // Volver a tocar el chip activo no lo apaga: el filtro siempre tiene un valor.
    if (picked === undefined) return;
    const nextParams = new URLSearchParams(params);
    if (picked === String(current)) nextParams.delete("year");
    else nextParams.set("year", picked);
    setParams(nextParams);
  };

  return (
    <div className={styles.page}>
      <h1 className={styles.title}>Mis pagos</h1>
      <MembershipBox />
      <Chips label="Año" mode="single" options={yearOptions(current, year)} value={[value]} onChange={choose} />
      {pages === undefined ? (
        firstError ? (
          <div className={styles.error} role="alert">
            <p className={styles.text}>{firstError.message}</p>
            <Button
              variant="secondary"
              onClick={() => {
                void query.refetch();
              }}
            >
              Reintentar
            </Button>
          </div>
        ) : (
          <div aria-busy="true" className={styles.page}>
            <p role="status" className={styles.note}>
              Cargando tus pagos…
            </p>
            {Array.from({ length: SKELETON_ROWS }, (_, i) => (
              <div key={i} className={styles.skeletonRow} aria-hidden="true" />
            ))}
          </div>
        )
      ) : payments.length === 0 ? (
        <div className={styles.empty}>
          <h2 className={styles.emptyTitle}>Aún no tienes pagos</h2>
          <p className={styles.note}>{year === null ? "Cuando pagues una membresía, aparecerá aquí." : `No hay pagos registrados en ${String(year)}. Prueba con otro año o con «Todos».`}</p>
        </div>
      ) : (
        <ul className={styles.list} aria-label="Pagos">
          {payments.map((payment) => (
            <PaymentRow key={payment.id} payment={payment} />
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
      <p className={styles.note}>Solo lectura. «Recibo» abre un PDF generado por el servidor. Los pagos anulados aparecen con la etiqueta «Anulado»; si tienes dudas, habla con el box.</p>
    </div>
  );
}
