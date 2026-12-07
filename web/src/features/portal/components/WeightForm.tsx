// S10-F3 · US-191 (Portal_Progreso.html, «Registrar mi peso»): el socio anota su peso (POST /me/metrics, solo `measured_on`, `weight_g` y `notes`).
// - React Hook Form + Zod: fecha civil de Bogotá (hoy por defecto, no futura), «Peso (kg)» con UN decimal de 20 a 400 (viaja en gramos) y notas opcionales.
// - Un envío a la vez (el ref corta un doble clic). Errores del servidor en palabras de la pantalla: sin autorización de datos (409), segunda medida del día
//   (409), 422 bajo su campo, custodio de llaves sellado (503) y 429 con la espera.
// - La mutación pasa por useSensitiveMutation (gcTime 0 y reset()): el peso no queda en la caché. Al guardar se vacía el peso y se avisa con un estado.
import { useRef, useState } from "react";
import { useForm } from "react-hook-form";
import { todayBogota } from "../../../core/i18n/format";
import { zodResolver } from "../../../shared/lib/zodResolver";
import { Button } from "../../../shared/ui/Button";
import { Field } from "../../../shared/ui/Field";
import { useAddMyMetric } from "../api";
import { weightSaveError } from "../portalErrors";
import {
  EMPTY_WEIGHT_FORM,
  parseWeightForm,
  weightFormSchema,
  type WeightFormValues,
} from "../schemas";
import styles from "./WeightForm.module.css";

export const WEIGHT_FORM_LABEL = "Registrar mi peso";
const resolver = zodResolver(weightFormSchema);

export function WeightForm({ onSaved }: { onSaved?: () => void }) {
  const add = useAddMyMetric();
  const form = useForm<WeightFormValues>({
    resolver,
    defaultValues: EMPTY_WEIGHT_FORM(),
  });
  const {
    register,
    formState: { errors },
  } = form;
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const inFlight = useRef(false);

  const save = async (values: WeightFormValues): Promise<void> => {
    if (inFlight.current) return;
    inFlight.current = true;
    setError(null);
    setSaved(false);
    try {
      await add.mutateAsync(parseWeightForm(values));
      form.reset(EMPTY_WEIGHT_FORM());
      setSaved(true);
      onSaved?.();
    } catch (failure) {
      const problem = weightSaveError(failure);
      if (problem.field)
        form.setError(
          problem.field,
          { type: "server", message: problem.message },
          { shouldFocus: true },
        );
      else setError(problem.message);
    } finally {
      inFlight.current = false;
    }
  };

  return (
    <form
      aria-label={WEIGHT_FORM_LABEL}
      className={styles.form}
      noValidate
      onChange={() => {
        setSaved(false);
      }}
      onSubmit={(event) => void form.handleSubmit(save)(event)}
    >
      <div className={styles.pair}>
        <Field
          label="Fecha"
          type="date"
          max={todayBogota()}
          error={errors.measured_on?.message}
          {...register("measured_on")}
        />
        <Field
          label="Peso (kg)"
          hint="Por ejemplo: 61,8"
          inputMode="decimal"
          autoComplete="off"
          error={errors.weight_kg?.message}
          {...register("weight_kg")}
        />
      </div>
      <Field
        label="Notas (opcional)"
        name="notes"
        hint="Hasta 500 caracteres."
        error={errors.notes?.message}
      >
        {(control) => (
          <textarea
            {...control}
            rows={2}
            autoComplete="off"
            {...register("notes")}
          />
        )}
      </Field>
      {error === null ? null : (
        <p role="alert" className={styles.error}>
          {error}
        </p>
      )}
      <p role="status" className={saved ? styles.saved : styles.srOnly}>
        {saved ? "Registramos tu peso." : ""}
      </p>
      <Button type="submit" className={styles.submit} loading={add.isPending}>
        Registrar peso
      </Button>
    </form>
  );
}
