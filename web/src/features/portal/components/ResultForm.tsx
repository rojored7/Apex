// S10-F2 · US-189 (Portal_WODs.html, «Registrar mi resultado»): el formulario con el que el socio envía su marca del WOD de hoy.
// - Reutiliza el formulario de marca compartido (shared/results): campos por `score_type`, nivel, «No terminé» solo con time cap.
// - POST /me/results; la marca nace «Por validar» (el coach la valida) y la pantalla se relee. Un envío a la vez: el botón queda ocupado.
// - Los errores del servidor se muestran dentro del formulario en palabras de la pantalla.
// DESIGN-GAP: «¿Qué escaló?» no se pregunta: MeWodOut no trae los ids de los movimientos (S10-D29) y el contrato solo admite ids del WOD.
import { useRef, useState } from "react";
import { isScoreKind } from "../../../shared/data/score";
import { ScoreForm } from "../../../shared/results/ScoreForm";
import type { ScoreSubmission } from "../../../shared/results/score";
import { useSubmitResult } from "../api";
import { submitMessage } from "../portalErrors";
import type { MeWodView } from "../schemas";
import styles from "./ResultForm.module.css";

export const RESULT_FORM_LABEL = "Registrar mi resultado";

export function ResultForm({ wod }: { wod: MeWodView }) {
  const submit = useSubmitResult();
  const [error, setError] = useState<string | null>(null);
  const inFlight = useRef(false);

  const send = async (score: ScoreSubmission): Promise<void> => {
    if (inFlight.current) return;
    inFlight.current = true;
    setError(null);
    try {
      await submit.mutateAsync({ wodId: wod.id, score });
    } catch (failure) {
      setError(submitMessage(failure));
    } finally {
      inFlight.current = false;
    }
  };

  return (
    <div className={styles.root}>
      <p className={styles.note}>{`${RESULT_FORM_LABEL} (el coach lo valida)`}</p>
      <ScoreForm
        wod={{ score_type: isScoreKind(wod.score_type) ? wod.score_type : "none", time_cap_s: wod.time_cap_s, movements: [] }}
        label={RESULT_FORM_LABEL}
        initial={null}
        pending={submit.isPending}
        error={error}
        submitLabel="Enviar"
        cappedLabel="No terminé"
        onSubmit={(score) => {
          void send(score);
        }}
      />
    </div>
  );
}
