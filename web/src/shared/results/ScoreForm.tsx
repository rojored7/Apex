// S8-F4 · US-169 y US-170 (tablet) y S10-F2 · US-189 (portal): el formulario de marca (Resultados_Registro.html, panel derecho; Portal_WODs.html).
// - Campos por `score_type`: tiempo mm:ss (con «No terminó» y repeticiones si hay time cap), rondas + reps, reps o carga en kg.
// - Nivel con Segmented de 56 px; «¿Qué escaló?» (chips del WOD) solo con Escalado y solo si el WOD trae movimientos con id. React Hook Form + Zod.
// - Prellena la marca existente (corregir); al enviar valida y entrega la marca ya en la forma del contrato.
// - La tablet pone el nombre del atleta como título, «Guardar y siguiente ›» y «Omitir»; el portal no pone título, pide «Enviar» y no omite.
// DESIGN-GAP: «Nota (opcional)» y «anterior en <WOD>» no existen en el contrato (EP-24).
import { useMemo } from "react";
import { useForm, useWatch } from "react-hook-form";
import { zodResolver } from "../lib/zodResolver";
import { Button } from "../ui/Button";
import { Field } from "../ui/Field";
import { Segmented } from "../ui/Segmented";
import { isScoringType, LEVEL_FULL, RESULT_LEVELS, scoreFormFrom, scoreFormSchema, toScoreValues, type ResultLevel, type ScoreFormValues, type ScoreFormWod, type ScoreSource, type ScoreSubmission, type ScoringType } from "./score";
import { ScaledChips } from "./ScaledChips";
import styles from "./ScoreForm.module.css";

export interface ScoreFormProps {
  wod: ScoreFormWod;
  /** Título del formulario (el atleta en la tablet); sin él no se dibuja encabezado. */
  heading?: string | undefined;
  /** Nombre accesible del formulario. */
  label: string;
  /** La marca ya registrada (corregir); null para un resultado nuevo. */
  initial: ScoreSource | null;
  pending: boolean;
  /** Error del servidor al guardar, ya en palabras de la pantalla. */
  error: string | null;
  onSubmit: (values: ScoreSubmission) => void;
  /** Sin esto no hay botón «Omitir» (el portal no tiene siguiente). */
  onSkip?: (() => void) | undefined;
  submitLabel?: string;
  /** El texto de «No terminó» según quién habla (el portal lo dice en primera persona). */
  cappedLabel?: string;
}

const LEVEL_OPTIONS = RESULT_LEVELS.map((level) => ({ value: level, label: LEVEL_FULL[level] }));

/** Un WOD sin tipo de marca conocido (`none` u otro) no tiene formulario. */
export function ScoreForm(props: ScoreFormProps) {
  const scoreType = props.wod.score_type;
  return isScoringType(scoreType) ? <ScoreFormBody {...props} scoreType={scoreType} /> : null;
}

function ScoreFormBody({ wod, scoreType, heading, label, initial, pending, error, onSubmit, onSkip, submitLabel = "Guardar y siguiente ›", cappedLabel = "No terminó" }: ScoreFormProps & { scoreType: ScoringType }) {
  const resolver = useMemo(() => zodResolver<ScoreFormValues>(scoreFormSchema(scoreType, wod.time_cap_s, cappedLabel)), [scoreType, wod.time_cap_s, cappedLabel]);
  const form = useForm<ScoreFormValues>({ resolver, defaultValues: scoreFormFrom(initial), mode: "onSubmit" });
  const { register, control, setValue, handleSubmit, formState } = form;
  const level = useWatch({ control, name: "level" });
  const capped = useWatch({ control, name: "capped" });
  const scaled = useWatch({ control, name: "scaled" });
  const errors = formState.errors;
  const canCap = scoreType === "time" && wod.time_cap_s !== null;
  const showTime = scoreType === "time" && !capped;
  const showReps = scoreType === "rounds_reps" || scoreType === "reps" || (scoreType === "time" && capped);

  return (
    <form
      className={styles.form}
      noValidate
      aria-label={label}
      onSubmit={(event) => {
        void handleSubmit((values) => {
          onSubmit(toScoreValues(values, scoreType));
        })(event);
      }}
    >
      {heading === undefined ? null : <h2 className={styles.name}>{heading}</h2>}
      {error ? (
        <p role="alert" className={styles.error}>
          {error}
        </p>
      ) : null}
      <div className={styles.marks}>
        {showTime ? <Field label="Tiempo (mm:ss)" size="lg" inputMode="numeric" autoComplete="off" placeholder="11:42" error={errors.time?.message} {...register("time")} /> : null}
        {scoreType === "rounds_reps" ? <Field label="Rondas" size="lg" inputMode="numeric" autoComplete="off" error={errors.rounds?.message} {...register("rounds")} /> : null}
        {showReps ? <Field label={capped ? "Repeticiones completadas" : "Repeticiones"} size="lg" inputMode="numeric" autoComplete="off" error={errors.reps?.message} {...register("reps")} /> : null}
        {scoreType === "load" ? <Field label="Carga (kg)" size="lg" inputMode="decimal" autoComplete="off" placeholder="102,5" error={errors.load?.message} {...register("load")} /> : null}
        {canCap ? (
          <Button
            type="button"
            size="lg"
            variant={capped ? "primary" : "secondary"}
            aria-pressed={capped}
            onClick={() => {
              setValue("capped", !capped, { shouldDirty: true });
            }}
          >
            {cappedLabel}
          </Button>
        ) : null}
      </div>
      <Segmented
        label="Nivel"
        size="large"
        options={LEVEL_OPTIONS}
        value={level}
        onChange={(next) => {
          setValue("level", next as ResultLevel, { shouldDirty: true });
          if (next !== "scaled") setValue("scaled", []);
        }}
      />
      {level === "scaled" ? (
        <ScaledChips
          movements={wod.movements}
          value={scaled}
          onChange={(ids) => {
            setValue("scaled", ids, { shouldDirty: true });
          }}
        />
      ) : null}
      <div className={styles.actions}>
        {onSkip === undefined ? null : (
          <Button type="button" size="lg" variant="secondary" onClick={onSkip} disabled={pending}>
            Omitir
          </Button>
        )}
        <Button type="submit" size="lg" disabled={pending} loading={pending}>
          {submitLabel}
        </Button>
      </div>
    </form>
  );
}
