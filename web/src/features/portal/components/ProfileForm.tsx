// S10-F4 · US-192 (Portal_Datos.html, «Mis datos»): el socio corrige SOLO teléfono, correo y contacto de emergencia (PATCH /me, 204).
// - GET /me trae el documento ENMASCARADO y el resto en claro (S10-D35); nombre, documento y fecha de nacimiento se muestran como texto con «Para corregirlos,
//   acércate a recepción».
// - Solo viaja lo que cambió. El contacto de emergencia REEMPLAZA al anterior en el api (S10-D84): cuando viaja, viaja entero (nombre, teléfono y parentesco).
// - Tras el 204 la mutación espera la relectura de GET /me; el aviso «Guardamos tus datos.» vive fuera del formulario para no perderse con el foco.
// - El correo de este formulario es el de los avisos: el correo con el que entra a APEX no cambia.
// DESIGN-GAP (S10-D46): «Cambiar foto» y «Unidad para cargas» de Portal_Datos.html no tienen api para el socio (sin foto propia ni preferencia de unidad).
import { useEffect, useMemo, useRef, useState } from "react";
import { useForm } from "react-hook-form";
import { formatDate, formatMonth } from "../../../core/i18n/format";
import { zodResolver } from "../../../shared/lib/zodResolver";
import { Button } from "../../../shared/ui/Button";
import { Field } from "../../../shared/ui/Field";
import { usePortalProfile, useUpdateProfile } from "../api";
import { profileError, profileSaveError } from "../portalErrors";
import {
  cleanProfileValues,
  hasChanges,
  profileFormSchema,
  profileFormValues,
  toProfilePatch,
  type MeProfileView,
  type ProfileFormValues,
} from "../profileSchemas";
import styles from "./ProfileForm.module.css";

export const PROFILE_FORM_LABEL = "Mis datos";
export const FIXED_DATA_LABEL = "Datos que no se cambian aquí";
const resolver = zodResolver(profileFormSchema);
const NOT_SET = "Sin registrar";

function FixedData({ profile }: { profile: MeProfileView }) {
  // El api ya enmascara con el tipo delante («CC •••• 1021», members.rules._mask_document).
  const documentText = profile.document ?? NOT_SET;
  return (
    <section aria-label={FIXED_DATA_LABEL} className={styles.fixed}>
      <dl className={styles.facts}>
        <dt>Nombre</dt>
        <dd>{`${profile.first_name} ${profile.last_name}`.trim()}</dd>
        <dt>Documento</dt>
        <dd>{documentText}</dd>
        <dt>Fecha de nacimiento</dt>
        <dd>{profile.birth_date === null ? NOT_SET : formatDate(profile.birth_date)}</dd>
        <dt>Miembro desde</dt>
        <dd>{formatMonth(profile.member_since)}</dd>
      </dl>
      <p className={styles.note}>Para corregirlos, acércate a recepción.</p>
    </section>
  );
}

interface BodyProps {
  profile: MeProfileView;
  onSaved: () => void;
  onEdit: () => void;
}

function ProfileFormBody({ profile, onSaved, onEdit }: BodyProps) {
  const update = useUpdateProfile();
  const initial = useMemo(() => profileFormValues(profile), [profile]);
  const baseline = useRef<ProfileFormValues>(initial);
  const form = useForm<ProfileFormValues>({
    resolver,
    defaultValues: initial,
  });
  const {
    register,
    reset,
    formState: { errors, isDirty },
  } = form;
  const [error, setError] = useState<string | null>(null);
  const inFlight = useRef(false);

  // Si GET /me trae otros datos (tras guardar o al reintentar), el formulario parte de ellos.
  useEffect(() => {
    baseline.current = initial;
    // keepDirtyValues: una relectura no pisa lo que el socio está escribiendo.
    reset(initial, { keepDirtyValues: true });
  }, [initial, reset]);

  const save = async (values: ProfileFormValues): Promise<void> => {
    if (inFlight.current) return;
    const patch = toProfilePatch(values, baseline.current);
    if (!hasChanges(patch)) {
      reset(values);
      return;
    }
    inFlight.current = true;
    setError(null);
    try {
      await update.mutateAsync(patch);
      const saved = cleanProfileValues(values);
      baseline.current = saved;
      reset(saved);
      onSaved();
    } catch (failure) {
      const problem = profileSaveError(failure);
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
      aria-label={PROFILE_FORM_LABEL}
      className={styles.form}
      noValidate
      onChange={() => {
        setError(null);
        onEdit();
      }}
      onSubmit={(event) => void form.handleSubmit(save)(event)}
    >
      <h2 className={styles.title}>{PROFILE_FORM_LABEL}</h2>
      <Field
        label="Teléfono (WhatsApp)"
        type="tel"
        inputMode="tel"
        autoComplete="tel"
        error={errors.phone?.message}
        {...register("phone")}
      />
      <Field
        label="Correo"
        type="email"
        autoComplete="email"
        hint="Es el correo de tus avisos. El correo con el que entras a APEX no cambia."
        error={errors.email?.message}
        {...register("email")}
      />
      <fieldset className={styles.group}>
        <legend className={styles.legend}>Contacto de emergencia</legend>
        <Field
          label="Nombre"
          autoComplete="off"
          error={errors.contactName?.message}
          {...register("contactName")}
        />
        <div className={styles.pair}>
          <Field
            label="Teléfono"
            type="tel"
            inputMode="tel"
            autoComplete="off"
            error={errors.contactPhone?.message}
            {...register("contactPhone")}
          />
          <Field
            label="Parentesco"
            autoComplete="off"
            error={errors.contactRelationship?.message}
            {...register("contactRelationship")}
          />
        </div>
      </fieldset>
      {error === null ? null : (
        <p role="alert" className={styles.error}>
          {error}
        </p>
      )}
      <Button
        type="submit"
        className={styles.submit}
        disabled={!isDirty}
        loading={update.isPending}
      >
        Guardar
      </Button>
    </form>
  );
}

export function ProfileForm() {
  const query = usePortalProfile();
  const [saved, setSaved] = useState(false);

  if (!query.data && query.isPending)
    return (
      <div role="status" className={styles.status}>
        <span>Cargando tus datos…</span>
        <div className={styles.skeleton} aria-hidden="true" />
      </div>
    );
  if (!query.data)
    return (
      <div className={styles.failed}>
        <p role="alert" className={styles.alertText}>
          {profileError(query.error)?.message}
        </p>
        <Button
          variant="secondary"
          onClick={() => {
            void query.refetch();
          }}
        >
          Reintentar
        </Button>
      </div>
    );
  return (
    <>
      <ProfileFormBody
        profile={query.data}
        onSaved={() => {
          setSaved(true);
        }}
        onEdit={() => {
          setSaved(false);
        }}
      />
      <p role="status" className={saved ? styles.saved : styles.srOnly}>
        {saved ? "Guardamos tus datos." : ""}
      </p>
      <FixedData profile={query.data} />
    </>
  );
}
