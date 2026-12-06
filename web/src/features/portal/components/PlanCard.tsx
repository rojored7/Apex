// S10-F1 · US-187 (Portal_Inicio.html, «Mi plan»): el plan vigente con su estado en texto (StatusTag), cuándo vence y cuántos días
// faltan, la barra de avance, las clases que le quedan, el saldo si está pendiente de pago y, por vencer o vencido, cómo renovar
// con los medios de pago y su pista (el api los manda solo en esos estados). Sin plan vigente: «Sin plan vigente» y qué hacer;
// si hay uno futuro se muestra aparte como «Tu próximo plan».
import { Link } from "react-router";
import { formatCop, formatDate } from "../../../core/i18n/format";
import buttonStyles from "../../../shared/ui/Button.module.css";
import { cx } from "../../../shared/ui/cx";
import { StatusTag } from "../../../shared/ui/StatusTag";
import { classesText, daysLeftText, elapsedPercent, expiryText } from "../planFormat";
import type { MePlanView, MeSummaryView } from "../schemas";
import styles from "./PlanCard.module.css";

export interface PlanCardProps {
  summary: MeSummaryView;
}

const LABEL_ID = "portal-plan-label";
const NEXT_ID = "portal-next-plan-label";

function Renew({ methods }: { methods: MeSummaryView["payment_methods"] }) {
  if (methods.length === 0) return null;
  return (
    <div className={styles.renew}>
      <p className={styles.renewTitle}>Para renovar</p>
      <p className={styles.note}>Paga en el box o por uno de estos medios. Te lo activan al momento.</p>
      <ul className={styles.methods}>
        {methods.map((method) => (
          <li key={method.code} className={styles.method}>
            <span className={styles.methodLabel}>{method.label}</span>
            {method.hint === "" ? null : <span className={styles.note}>{method.hint}</span>}
          </li>
        ))}
      </ul>
    </div>
  );
}

function CurrentPlan({ plan, summary }: { plan: MePlanView; summary: MeSummaryView }) {
  const left = daysLeftText(plan.end_date);
  const showBar = left !== null && summary.status !== "none";
  const percent = elapsedPercent(plan.start_date, plan.end_date);
  return (
    <>
      <h2 className={styles.name}>
        {plan.plan_name} <StatusTag status={summary.status} />
      </h2>
      <p className={styles.text}>
        <span>{expiryText(plan.end_date)}</span>
        {left === null ? null : (
          <>
            <span aria-hidden="true"> · </span>
            <span>{left}</span>
          </>
        )}
      </p>
      {showBar ? (
        <div className={styles.bar} role="progressbar" aria-label="Avance de tu plan" aria-valuemin={0} aria-valuemax={100} aria-valuenow={percent}>
          <div className={styles.fill} style={{ width: `${String(percent)}%` }} />
        </div>
      ) : null}
      {plan.classes_remaining === null ? null : <p className={styles.text}>{classesText(plan.classes_remaining)}</p>}
      {summary.balance_cop === null ? null : <p className={styles.text}>{`Saldo: ${formatCop(summary.balance_cop)}`}</p>}
      <Renew methods={summary.payment_methods} />
    </>
  );
}

export function PlanCard({ summary }: PlanCardProps) {
  const { membership, future_membership: future } = summary;
  return (
    <>
      <section className={cx(styles.card, styles.main)} aria-labelledby={LABEL_ID}>
        <p id={LABEL_ID} className={styles.label}>
          Mi plan
        </p>
        {membership === null ? (
          <>
            <h2 className={styles.name}>Sin plan vigente</h2>
            <p className={styles.text}>Acércate al box para activar tu plan; te lo activan al momento.</p>
          </>
        ) : (
          <CurrentPlan plan={membership} summary={summary} />
        )}
        <Link className={cx(buttonStyles.button, buttonStyles.secondary, buttonStyles.md, styles.link)} to="/mi/pagos">
          Ver mis pagos
        </Link>
      </section>
      {future === null ? null : (
        <section className={styles.card} aria-labelledby={NEXT_ID}>
          <p id={NEXT_ID} className={styles.label}>
            Tu próximo plan
          </p>
          <h2 className={styles.name}>{future.plan_name}</h2>
          <p className={styles.text}>{`Empieza el ${formatDate(future.start_date)}`}</p>
        </section>
      )}
    </>
  );
}
