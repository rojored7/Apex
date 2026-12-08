// S8-F4 · US-169 y US-170 (front): /clases/:id/resultados (Resultados_Registro.html), tablet del box en GymLayout y modo quiosco
// (S8-D15). Admin y coach (`results.record`).
// - Izquierda: «Asistieron» con la marca de cada uno o «sin registrar» y «+ Alguien que no hizo check-in». Derecha: el formulario
//   del elegido (por `score_type`), «Guardar y siguiente» y «Omitir». El contador «7 / 11 registrados» va en la barra.
// - Un resultado ya registrado se muestra lleno y guardar lo corrige: `PUT /results` con `supersedes_id` y el MISMO `session_id`
//   (S8-B1d M-3). No hay «mover a otra sesión»: un resultado en el socio o la clase equivocados lo anula un admin desde el WOD.
// - S8-D24: nunca llama /reveal ni /members/{id}. 403 `kiosk_mode` (corregir uno de escritorio), 409 y 422 se explican en la pantalla.
// - Estados: cargando, error con Reintentar, sin WOD, WOD sin marca, sesión cancelada, sin asistentes, guardando.
import { useRef, useState } from "react";
import { useParams } from "react-router";
import { useSession } from "../../../core/auth";
import { isTabletSession } from "../../../layouts/tabletMode";
import { PendingInbox, type PendingRow } from "../../../shared/results/PendingInbox";
import { formatLongDate, formatTime24 } from "../../../core/i18n/format";
import { useGymHeader } from "../../../shared/hooks/gymContext";
import { Button } from "../../../shared/ui/Button";
import { useSaveResult, useSessionAttendance } from "../api";
import { AddWalkIn } from "../components/AddWalkIn";
import { AttendeeResults, OTHER_SESSION_LABEL, isElsewhere } from "../components/AttendeeResults";
import { ScoreForm } from "../../../shared/results/ScoreForm";
import { attendeesLoadError, saveMessage } from "../resultErrors";
import type { ScoreSubmission, ScoringType } from "../../../shared/results/score";
import { attendeeName, type AttendeeResultView } from "../schemas";
import styles from "./ResultsEntryPage.module.css";

export const NO_WOD_MESSAGE = "Esta clase no tiene WOD asignado. Pídele a un administrador que lo asigne desde Clases y vuelve aquí.";
export const NO_SCORE_MESSAGE = "El WOD de esta clase no registra resultados: es un WOD sin marca.";
export const EMPTY_MESSAGE = "Nadie ha llegado todavía. Registra la llegada en el check-in o agrega a alguien aquí abajo.";
export const REPLACE_NOTE = "Este resultado lo envió el socio y está por validar. Guardar lo reemplaza por el tuyo, ya validado.";
export const CANCELLED_MESSAGE = "Esta sesión fue cancelada. Ya no se pueden registrar resultados.";
const SCORE_LABELS: Readonly<Record<ScoringType, string>> = { time: "Por tiempo", rounds_reps: "Rondas + repeticiones", reps: "Repeticiones", load: "Carga" };
const SECONDS_PER_MINUTE = 60;

/** El próximo asistente sin marca después de `currentId` (con vuelta al principio); null si no hay otro. */
export function nextPending(items: readonly AttendeeResultView[], currentId: string): string | null {
  const start = items.findIndex((item) => item.member_id === currentId);
  const ordered = [...items.slice(start + 1), ...items.slice(0, Math.max(start, 0))];
  return ordered.find((item) => !item.has_result && item.member_id !== currentId)?.member_id ?? null;
}

/** Los envíos del portal sin validar de la clase: el resultado vigente de cada asistente cuando está pendiente. */
export function pendingRowsOf(items: readonly AttendeeResultView[]): PendingRow[] {
  return items.flatMap((item) =>
    item.result?.status === "pending"
      ? [{ id: item.result.id, member_id: item.member_id, first_name: item.first_name, last_name: item.last_name, level: item.result.level, seconds: item.result.seconds, rounds: item.result.rounds, reps: item.result.reps, load_g: item.result.load_g, capped: item.result.capped, source: item.result.source, session_id: item.result.session_id, scaled_movement_ids: item.result.scaled_movement_ids }]
      : [],
  );
}

export default function ResultsEntryPage() {
  const { id = "" } = useParams();
  const query = useSessionAttendance(id);
  const { user } = useSession();
  const save = useSaveResult();
  const inFlight = useRef(false);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [saveError, setSaveError] = useState<string | null>(null);
  const data = query.data;
  const items = data?.items ?? [];
  const wod = data?.wod ?? null;
  const registered = items.filter((item) => item.has_result).length;

  useGymHeader(
    data && wod
      ? {
          title: `Resultados · ${wod.title} · ${formatTime24(data.session.starts_at)}`,
          subtitle: `${formatLongDate(data.session.session_date)}${wod.score_type === "none" ? "" : ` · ${SCORE_LABELS[wod.score_type]}`}${wod.time_cap_s === null ? "" : ` · límite ${String(Math.round(wod.time_cap_s / SECONDS_PER_MINUTE))} min`}`,
          counter: { value: registered, of: items.length, label: "registrados" },
        }
      : null,
  );

  if (query.isPending) {
    return (
      <div role="status" aria-label="Cargando la clase" className={styles.state}>
        Cargando la clase…
      </div>
    );
  }
  if (query.isError || !data) {
    return (
      <div className={styles.state}>
        <p role="alert" className={styles.error}>
          {attendeesLoadError(query.error)?.message}
        </p>
        <Button
          size="lg"
          variant="secondary"
          onClick={() => {
            void query.refetch();
          }}
        >
          Reintentar
        </Button>
      </div>
    );
  }
  if (data.session.status === "cancelled") return <p className={styles.notice}>{CANCELLED_MESSAGE}</p>;
  if (wod === null) return <p className={styles.notice}>{NO_WOD_MESSAGE}</p>;
  if (wod.score_type === "none") return <p className={styles.notice}>{NO_SCORE_MESSAGE}</p>;

  const scoreType: ScoringType = wod.score_type;
  const effectiveId = selectedId ?? items.find((item) => !item.has_result)?.member_id ?? items[0]?.member_id ?? null;
  const selected = items.find((item) => item.member_id === effectiveId) ?? null;
  const present = new Set(items.map((item) => item.member_id));
  const pendingRows = pendingRowsOf(items);
  const replacing = selected?.result?.status === "pending";

  const choose = (memberId: string): void => {
    setSaveError(null);
    setSelectedId(memberId);
  };

  const submit = async (score: ScoreSubmission): Promise<void> => {
    if (selected === null || inFlight.current) return;
    inFlight.current = true;
    setSaveError(null);
    try {
      await save.mutateAsync({ wodId: wod.id, memberId: selected.member_id, sessionId: id, score, supersedesId: selected.result?.id });
      const next = nextPending(items, selected.member_id);
      if (next !== null) setSelectedId(next);
    } catch (error) {
      setSaveError(saveMessage(error));
    } finally {
      inFlight.current = false;
    }
  };

  return (
    <div className={styles.page}>
      <div className={styles.columns}>
        <section className={styles.left} aria-label="Asistentes">
          {items.length === 0 ? <p className={styles.notice}>{EMPTY_MESSAGE}</p> : <AttendeeResults attendees={items} scoreType={scoreType} selectedId={effectiveId} sessionId={id} onSelect={choose} />}
          <AddWalkIn sessionId={id} presentIds={present} onReady={choose} />
        </section>
        <section className={styles.right} aria-label="Registrar resultado">
          {selected !== null && selected.result !== null && isElsewhere(selected.result.session_id, id) ? (
            <p role="status" className={styles.notice}>
              {OTHER_SESSION_LABEL}: {attendeeName(selected)} ya tiene su marca de este WOD en otra clase. Se corrige desde esa clase.
            </p>
          ) : selected !== null ? (
            <ScoreForm
              key={`${selected.member_id}:${selected.result?.id ?? "nuevo"}`}
              wod={wod}
              heading={attendeeName(selected)}
              label={`Resultado de ${attendeeName(selected)}`}
              initial={selected.result}
              submitLabel={replacing ? "Reemplazar y siguiente ›" : "Guardar y siguiente ›"}
              pending={save.isPending}
              error={saveError}
              onSubmit={(score) => {
                void submit(score);
              }}
              onSkip={() => {
                const next = nextPending(items, selected.member_id);
                if (next !== null) choose(next);
              }}
            />
          ) : selectedId !== null ? (
            <p role="status" className={styles.notice}>
              Actualizando la lista…
            </p>
          ) : (
            <p className={styles.notice}>Elige a un atleta de la lista para registrar su marca.</p>
          )}
          {replacing ? <p className={styles.note}>{REPLACE_NOTE}</p> : null}
          <p className={styles.note}>Un resultado por atleta por WOD. Si ya existe, se muestra lleno y guardar lo corrige dejando el valor anterior en la auditoría.</p>
        </section>
      </div>
      {pendingRows.length > 0 ? (
        <PendingInbox
          rows={pendingRows}
          total={pendingRows.length}
          wod={wod}
          mode={isTabletSession(user) ? "kiosk" : "panel"}
          size="lg"
          onReplace={(row) => {
            choose(row.member_id);
          }}
        />
      ) : null}
    </div>
  );
}
