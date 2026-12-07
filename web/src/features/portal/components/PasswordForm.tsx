// S10-F4 · US-192 (Portal_Datos.html, «Cambiar contraseña»): POST /me/password (alias socio de /auth/me/password, S10-D27).
// - Actual, nueva (12 a 128, distinta de la actual) y su repetición; el cuerpo lleva solo `current_password` y `new_password`.
// - El 200 trae un access nuevo y el api cerró las demás sesiones: entra a la sesión (useChangeMyPassword), se vacían los campos y se avisa.
// - 422 bajo su campo, 429 con la espera y 5xx o red en palabras de la pantalla; un envío a la vez. Las contraseñas no quedan en la caché de mutaciones.
import { useRef, useState } from "react";
import { useForm } from "react-hook-form";
import { zodResolver } from "../../../shared/lib/zodResolver";
import { Button } from "../../../shared/ui/Button";
import { Field } from "../../../shared/ui/Field";
import { useChangeMyPassword } from "../api";
import { passwordSaveError } from "../portalErrors";
import {
  EMPTY_PASSWORD_FORM,
  PASSWORD_MESSAGES,
  passwordFormSchema,
  type PasswordFormValues,
} from "../profileSchemas";
import styles from "./PasswordForm.module.css";

export const PASSWORD_FORM_LABEL = "Cambiar contraseña";
const resolver = zodResolver(passwordFormSchema);

export function PasswordForm({ onChanged }: { onChanged?: () => void }) {
  const change = useChangeMyPassword();
  const form = useForm<PasswordFormValues>({
    resolver,
    defaultValues: EMPTY_PASSWORD_FORM,
  });
  const {
    register,
    formState: { errors },
  } = form;
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const inFlight = useRef(false);

  const save = async (values: PasswordFormValues): Promise<void> => {
    if (inFlight.current) return;
    inFlight.current = true;
    setError(null);
    setSaved(false);
    try {
      await change.mutateAsync({
        currentPassword: values.currentPassword,
        newPassword: values.newPassword,
      });
      form.reset(EMPTY_PASSWORD_FORM);
      setSaved(true);
      onChanged?.();
    } catch (failure) {
      const problem = passwordSaveError(failure);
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
      aria-label={PASSWORD_FORM_LABEL}
      className={styles.form}
      noValidate
      onChange={() => {
        setSaved(false);
      }}
      onSubmit={(event) => void form.handleSubmit(save)(event)}
    >
      <Field
        label="Contraseña actual"
        type="password"
        autoComplete="current-password"
        required
        error={errors.currentPassword?.message}
        {...register("currentPassword")}
      />
      <Field
        label="Contraseña nueva"
        type="password"
        autoComplete="new-password"
        required
        hint={PASSWORD_MESSAGES.policy}
        error={errors.newPassword?.message}
        {...register("newPassword")}
      />
      <Field
        label="Repite la contraseña nueva"
        type="password"
        autoComplete="new-password"
        required
        error={errors.confirmPassword?.message}
        {...register("confirmPassword")}
      />
      {error === null ? null : (
        <p role="alert" className={styles.error}>
          {error}
        </p>
      )}
      <p role="status" className={saved ? styles.saved : styles.srOnly}>
        {saved
          ? "Cambiaste tu contraseña. Cerramos tus otras sesiones por seguridad."
          : ""}
      </p>
      <Button type="submit" className={styles.submit} loading={change.isPending}>
        Cambiar contraseña
      </Button>
    </form>
  );
}
