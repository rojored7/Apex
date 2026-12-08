// S10-F6 · US-190 (front): la bandeja «Por validar (n)» (WOD_Detalle.html, pestaña «Por validar»; Resultados_Registro).
// - PendingInbox pinta la lista y sus acciones; WodPendingInbox la alimenta con GET /wods/{id}/results?status=pending (paginada en el servidor).
// - Por fila: «Validar» (POST /results/{id}/validate), «Corregir» (el formulario de marca; PUT /results con `supersedes_id` deja un
//   resultado validado que reemplaza al pendiente) y «Descartar» (ConfirmModal con un motivo de la lista cerrada, sin texto libre).
// - En el quiosco solo «Reemplazar» (`mode="kiosk"`): el quiosco no gana rutas; quien llama carga el formulario de ese atleta.
// - El título lleva el número con texto, no solo con color; `size="lg"` son los botones de 56 px de la tablet.
// - 403 `forbidden` (un coach no valida su propio resultado) y los 409 se explican en palabras de la pantalla.
import { useRef, useState, type ReactNode } from "react";
import { resultsLoadError, correctMessage, PENDING_MESSAGES, rejectMessage, validateMessage } from "../data/resultErrors";
import {
  LEVEL_LABELS,
  PENDING_PAGE_SIZE,
  REJECT_REASONS,
  useCorrectResult,
  usePendingResults,
  useRejectResult,
  useValidateResult,
  type ResultLevel,
} from "../data/results";
import { formatScore } from "../data/score";
import { toFormError } from "../lib/apiMessages";
import { Button } from "../ui/Button";
import { ConfirmModal } from "../ui/ConfirmModal";
import { Modal } from "../ui/Modal";
import { Pagination } from "../ui/Pagination";
import { ScoreForm } from "./ScoreForm";
import type { ScoreFormWod, ScoreSubmission } from "./score";
import styles from "./PendingInbox.module.css";

export const NOTHING_PENDING = "Nada por validar";
export const SENT_BY_MEMBER = "enviado por el socio";

/** Lo que la bandeja necesita de un resultado pendiente (una fila de `WodResultRow` o de la tablet). */
export interface PendingRow {
  id: string;
  member_id: string;
  first_name: string;
  last_name: string;
  level: ResultLevel;
  seconds: number | null;
  rounds: number | null;
  reps: number | null;
  load_g: number | null;
  capped: boolean;
  source: "desk" | "kiosk" | "portal";
  session_id: string | null;
  /** Lo que el socio marcó como escalado: «Corregir» lo prellena (V7, TS-M2). */
  scaled_movement_ids: readonly string[];
}

/** El WOD de los envíos: su id y lo que el formulario de marca lee. */
export type PendingWod = ScoreFormWod & { id: string };

export interface PendingInboxProps {
  /** `undefined` mientras carga. */
  rows: readonly PendingRow[] | undefined;
  total: number;
  wod: PendingWod;
  mode: "panel" | "kiosk";
  size?: "md" | "lg";
  /** El error de lectura ya en palabras de la pantalla. */
  loadError?: string | null;
  onRetry?: () => void;
  /** Quiosco: cargar el formulario de este atleta para reemplazar su envío. */
  onReplace?: (row: PendingRow) => void;
  /** Paginación u otro pie de la lista. */
  footer?: ReactNode;
}

const rowName = (row: Pick<PendingRow, "first_name" | "last_name">): string => `${row.first_name} ${row.last_name}`.trim();

function RowActions({ row, size, mode, busy, locked, onValidate, onCorrect, onDiscard, onReplace }: {
  row: PendingRow;
  size: "md" | "lg";
  mode: "panel" | "kiosk";
  busy: boolean;
  /** Hay otra acción en curso: ninguna fila acepta clics hasta que termine. */
  locked: boolean;
  onValidate: () => void;
  onCorrect: () => void;
  onDiscard: () => void;
  onReplace: () => void;
}) {
  if (mode === "kiosk") {
    return (
      <div className={styles.actions}>
        <Button size={size} variant="secondary" onClick={onReplace}>
          Reemplazar
        </Button>
      </div>
    );
  }
  return (
    <div className={styles.actions} data-row={row.id}>
      <Button size={size} loading={busy} disabled={locked} onClick={onValidate}>
        Validar
      </Button>
      <Button size={size} variant="secondary" disabled={locked} onClick={onCorrect}>
        Corregir
      </Button>
      <Button size={size} variant="ghost" disabled={locked} onClick={onDiscard}>
        Descartar
      </Button>
    </div>
  );
}

export function PendingInbox({ rows, total, wod, mode, size = "md", loadError = null, onRetry, onReplace, footer }: PendingInboxProps) {
  const validate = useValidateResult();
  const reject = useRejectResult();
  const correct = useCorrectResult();
  const inFlight = useRef(false);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [toReject, setToReject] = useState<PendingRow | null>(null);
  const [toCorrect, setToCorrect] = useState<PendingRow | null>(null);
  const [correctError, setCorrectError] = useState<string | null>(null);

  const doValidate = async (row: PendingRow): Promise<void> => {
    if (inFlight.current) return;
    inFlight.current = true;
    setBusyId(row.id);
    setNotice(null);
    setActionError(null);
    try {
      await validate.mutateAsync(row.id);
      setNotice(`Resultado de ${rowName(row)} validado.`);
    } catch (error) {
      setActionError(validateMessage(error));
    } finally {
      inFlight.current = false;
      setBusyId(null);
    }
  };

  const doCorrect = async (row: PendingRow, score: ScoreSubmission): Promise<void> => {
    if (inFlight.current) return;
    inFlight.current = true;
    setCorrectError(null);
    try {
      await correct.mutateAsync({ wodId: wod.id, memberId: row.member_id, sessionId: row.session_id, score, supersedesId: row.id });
      setToCorrect(null);
      setActionError(null);
      setNotice(`Resultado de ${rowName(row)} corregido y validado.`);
    } catch (error) {
      setCorrectError(correctMessage(error));
    } finally {
      inFlight.current = false;
    }
  };

  return (
    <section className={styles.inbox} aria-label="Por validar">
      <h2 className={styles.title}>{rows === undefined ? "Por validar" : `Por validar (${String(total)})`}</h2>
      {notice ? (
        <p role="status" className={styles.notice}>
          {notice}
        </p>
      ) : null}
      {actionError ? (
        <p role="alert" className={styles.error}>
          {actionError}
        </p>
      ) : null}
      {loadError ? (
        <div className={styles.state}>
          <p role="alert" className={styles.error}>
            {loadError}
          </p>
          {onRetry ? (
            <Button variant="secondary" size={size} onClick={onRetry}>
              Reintentar
            </Button>
          ) : null}
        </div>
      ) : rows === undefined ? (
        <p role="status" className={styles.state}>
          Cargando los resultados por validar…
        </p>
      ) : rows.length === 0 ? (
        <p className={styles.empty}>{NOTHING_PENDING}</p>
      ) : (
        <ul className={styles.list} aria-label="Resultados por validar">
          {rows.map((row) => (
            <li key={row.id} className={styles.row} aria-label={rowName(row)}>
              <div className={styles.who}>
                <span className={styles.name}>{rowName(row)}</span>
                {row.source === "portal" ? <span className={styles.tag}>{SENT_BY_MEMBER}</span> : null}
              </div>
              <div className={styles.mark}>
                <b>{formatScore(wod.score_type, row)}</b>
                <span>{LEVEL_LABELS[row.level]}</span>
              </div>
              <RowActions
                row={row}
                size={size}
                mode={mode}
                busy={busyId === row.id}
                locked={busyId !== null || correct.isPending}
                onValidate={() => {
                  void doValidate(row);
                }}
                onCorrect={() => {
                  setCorrectError(null);
                  setToCorrect(row);
                }}
                onDiscard={() => {
                  setActionError(null);
                  setToReject(row);
                }}
                onReplace={() => {
                  onReplace?.(row);
                }}
              />
            </li>
          ))}
        </ul>
      )}
      {footer}
      <ConfirmModal
        open={toReject !== null}
        title="¿Descartar este envío?"
        consequence={toReject ? `Se descarta la marca de ${rowName(toReject)}: no entra al leaderboard y el socio la verá como descartada con el motivo que elijas.` : ""}
        confirmLabel="Descartar envío"
        tone="danger"
        reasonRequired
        minReasonLength={1}
        reasonOptions={REJECT_REASONS}
        onConfirm={async (reason) => {
          if (toReject === null) return;
          try {
            const chosen = REJECT_REASONS.find((option) => option.value === reason);
            if (chosen === undefined) throw new Error(PENDING_MESSAGES.reason);
            await reject.mutateAsync({ id: toReject.id, reason: chosen.value });
            setNotice(`Envío de ${rowName(toReject)} descartado.`);
          } catch (error) {
            throw toFormError(error, (e) => rejectMessage(e), PENDING_MESSAGES.failed);
          }
        }}
        onClose={() => {
          setToReject(null);
        }}
      />
      <Modal
        open={toCorrect !== null}
        title="Corregir resultado"
        busy={correct.isPending}
        onClose={() => {
          setToCorrect(null);
        }}
        actions={
          <Button
            variant="secondary"
            disabled={correct.isPending}
            onClick={() => {
              setToCorrect(null);
            }}
          >
            Cancelar
          </Button>
        }
      >
        {toCorrect ? (
          <ScoreForm
            key={toCorrect.id}
            wod={wod}
            label={`Corregir el resultado de ${rowName(toCorrect)}`}
            heading={rowName(toCorrect)}
            initial={toCorrect}
            pending={correct.isPending}
            error={correctError}
            submitLabel="Guardar corrección"
            onSubmit={(score) => {
              void doCorrect(toCorrect, score);
            }}
          />
        ) : null}
      </Modal>
    </section>
  );
}

export interface WodPendingInboxProps {
  wod: PendingWod;
  size?: "md" | "lg";
}

/** La bandeja de un WOD: pide los pendientes al servidor, de 50 en 50. */
export function WodPendingInbox({ wod, size = "md" }: WodPendingInboxProps) {
  const [offset, setOffset] = useState(0);
  const [limit, setLimit] = useState(PENDING_PAGE_SIZE);
  const query = usePendingResults(wod.id, { limit, offset });
  const page = query.data;
  const loadError = query.isError && page === undefined ? (resultsLoadError(query.error)?.message ?? PENDING_MESSAGES.failed) : null;
  return (
    <PendingInbox
      rows={page?.items}
      total={page?.total ?? 0}
      wod={wod}
      mode="panel"
      size={size}
      loadError={loadError}
      onRetry={() => {
        void query.refetch();
      }}
      footer={
        page && page.total > limit ? (
          <Pagination
            total={page.total}
            limit={limit}
            offset={offset}
            label="Paginación de los pendientes"
            onPageChange={(next) => {
              setOffset((next - 1) * limit);
            }}
            onLimitChange={(next) => {
              setLimit(next);
              setOffset(0);
            }}
          />
        ) : null
      }
    />
  );
}
