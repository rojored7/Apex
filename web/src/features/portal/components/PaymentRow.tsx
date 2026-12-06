// S10-F1 · US-188 (Portal_Pagos.html): una fila de «Mis pagos». Monto, fecha, medio y plan; «Recibo» baja el PDF del pago propio
// (GET /me/payments/{id}/receipt.pdf por api.blob: ni caché ni almacenamiento, L-8). Un pago anulado lleva la etiqueta «Anulado»,
// sin motivo (el api no lo manda) y sin botón «Recibo» (S10-D13). El error de la descarga se anuncia junto a su fila.
// DESIGN-GAP: el diseño dibuja el rango de la membresía («Mensual 29 sep – 28 oct»); MePaymentOut solo trae el nombre del plan.
import { useState } from "react";
import { formatCop, formatDate } from "../../../core/i18n/format";
import { useBlobDownload } from "../../../shared/data/download";
import { DEFAULT_PAYMENT_METHODS } from "../../../shared/data/paymentMethods";
import { Button } from "../../../shared/ui/Button";
import { StatusTag } from "../../../shared/ui/StatusTag";
import type { MePaymentView } from "../schemas";
import styles from "./PaymentRow.module.css";

export interface PaymentRowProps {
  payment: MePaymentView;
}

export const RECEIPT_LABEL = "Recibo";
export const RECEIPT_BUSY = "Preparando el recibo…";

const methodLabel = (code: string): string => DEFAULT_PAYMENT_METHODS.find((method) => method.code === code)?.label ?? code;

export function PaymentRow({ payment }: PaymentRowProps) {
  const { download, isPending, blocked } = useBlobDownload();
  const [error, setError] = useState<string | null>(null);
  const date = formatDate(payment.paid_at);
  const amount = formatCop(payment.amount_cop);

  const run = (): void => {
    setError(null);
    download({ path: `/me/payments/${encodeURIComponent(payment.id)}/receipt.pdf`, fallbackName: `recibo-${payment.id.slice(0, 8)}.pdf` }).catch((failure: unknown) => {
      setError(failure instanceof Error ? failure.message : "No pudimos descargar el recibo. Intenta de nuevo.");
    });
  };

  return (
    <li className={styles.row}>
      <div className={styles.body}>
        <b className={styles.amount}>{amount}</b>
        <span className={styles.note}>{`${date} · ${methodLabel(payment.method)} · ${payment.plan_name}`}</span>
        {payment.reference === null ? null : <span className={styles.note}>{`Ref. ${payment.reference}`}</span>}
        {error === null ? null : (
          <span role="alert" className={styles.error}>
            {error}
          </span>
        )}
      </div>
      {payment.voided ? (
        <StatusTag payment="voided" />
      ) : (
        <Button variant="primary" className={styles.receipt} aria-label={`Descargar el recibo del pago del ${date} por ${amount}`} loading={isPending} disabled={blocked} onClick={run}>
          {isPending ? RECEIPT_BUSY : RECEIPT_LABEL}
        </Button>
      )}
    </li>
  );
}
