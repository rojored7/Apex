// S10-F4 · US-192 (Portal_Datos.html): contrato y formularios de «Mis datos» y «Cambiar contraseña» del socio.
// - meProfileSchema: GET /me (MeProfileOut, S10-D35). El documento llega ENMASCARADO; teléfono, correo, contacto de emergencia y fecha de nacimiento, en claro.
// - profileFormSchema: SOLO teléfono, correo y contacto de emergencia se editan (el api responde 422 a cualquier otra clave, M-2).
// - toProfilePatch: arma el cuerpo de PATCH /me con lo que cambió. El contacto de emergencia se REEMPLAZA entero en el api (S10-D84): cuando viaja,
//   viaja siempre con nombre, teléfono y parentesco; si se omitiera el parentesco, el api lo borraría.
// - passwordFormSchema: la política de longitud sale de core/auth/passwordPolicy (la misma que compara con openapi.json); features/portal no importa de features/auth.
import { z } from "zod";
import { PASSWORD_LIMITS } from "../../core/auth/passwordPolicy";

const CIVIL_DATE = /^\d{4}-\d{2}-\d{2}$/;

export const meProfileSchema = z.object({
  first_name: z.string(),
  last_name: z.string(),
  sex: z.string().nullable(),
  document_type: z.string(),
  document: z.string().nullable(),
  birth_date: z.string().regex(CIVIL_DATE).nullable(),
  phone: z.string().nullable(),
  email: z.string().nullable(),
  emergency_contact: z
    .object({
      name: z.string(),
      phone: z.string(),
      relationship: z.string().nullable().optional(),
    })
    .nullable(),
  member_since: z.string().min(1),
  data_consent_at: z.string().nullable(),
});
export type MeProfileView = z.infer<typeof meProfileSchema>;

export const PROFILE_LIMITS = Object.freeze({
  phone: 30,
  email: 254,
  contactName: 100,
  contactRelationship: 50,
});
const MIN_PHONE_DIGITS = 7;
const PHONE_CHARS = /^\+?[\d\s()-]+$/;

export const PROFILE_MESSAGES = {
  phone: `Escribe un teléfono válido: solo números, de ${String(MIN_PHONE_DIGITS)} a ${String(PROFILE_LIMITS.phone)} caracteres.`,
  email: "Escribe un correo válido, por ejemplo ana@correo.com.",
  emailLong: `El correo admite hasta ${String(PROFILE_LIMITS.email)} caracteres.`,
  contactName: "Escribe el nombre de tu contacto de emergencia.",
  contactNameLong: `El nombre admite hasta ${String(PROFILE_LIMITS.contactName)} caracteres.`,
  contactPhone: "Escribe el teléfono de tu contacto de emergencia.",
  contactRelationshipLong: `El parentesco admite hasta ${String(PROFILE_LIMITS.contactRelationship)} caracteres.`,
} as const;

const validPhone = (text: string): boolean =>
  text.length <= PROFILE_LIMITS.phone &&
  PHONE_CHARS.test(text) &&
  text.replace(/\D/g, "").length >= MIN_PHONE_DIGITS;

const optionalPhone = z
  .string()
  .trim()
  .refine((text) => text === "" || validPhone(text), PROFILE_MESSAGES.phone);

const contactStarted = (v: {
  contactName: string;
  contactPhone: string;
  contactRelationship: string;
}): boolean =>
  v.contactName !== "" || v.contactPhone !== "" || v.contactRelationship !== "";

export const profileFormSchema = z
  .object({
    phone: optionalPhone,
    email: z
      .string()
      .trim()
      .max(PROFILE_LIMITS.email, PROFILE_MESSAGES.emailLong)
      .refine(
        (text) => text === "" || z.regexes.email.test(text),
        PROFILE_MESSAGES.email,
      ),
    contactName: z
      .string()
      .trim()
      .max(PROFILE_LIMITS.contactName, PROFILE_MESSAGES.contactNameLong),
    contactPhone: optionalPhone,
    contactRelationship: z
      .string()
      .trim()
      .max(
        PROFILE_LIMITS.contactRelationship,
        PROFILE_MESSAGES.contactRelationshipLong,
      ),
  })
  .refine((v) => !contactStarted(v) || v.contactName !== "", {
    path: ["contactName"],
    error: PROFILE_MESSAGES.contactName,
  })
  .refine((v) => !contactStarted(v) || v.contactPhone !== "", {
    path: ["contactPhone"],
    error: PROFILE_MESSAGES.contactPhone,
  });
export type ProfileFormValues = z.infer<typeof profileFormSchema>;

/** Los valores iniciales del formulario a partir de lo que dice el api. */
export function profileFormValues(profile: MeProfileView): ProfileFormValues {
  const contact = profile.emergency_contact;
  return {
    phone: profile.phone ?? "",
    email: profile.email ?? "",
    contactName: contact?.name ?? "",
    contactPhone: contact?.phone ?? "",
    contactRelationship: contact?.relationship ?? "",
  };
}

export interface ProfilePatch {
  phone?: string | null;
  email?: string | null;
  emergency_contact?: {
    name: string;
    phone: string;
    relationship: string | null;
  } | null;
}

export const cleanProfileValues = (values: ProfileFormValues): ProfileFormValues => ({
  phone: values.phone.trim(),
  email: values.email.trim(),
  contactName: values.contactName.trim(),
  contactPhone: values.contactPhone.trim(),
  contactRelationship: values.contactRelationship.trim(),
});

/** El cuerpo de PATCH /me: solo lo que cambió respecto a `initial`; un campo vacío viaja como `null` (borrar). Vacío si nada cambió. */
export function toProfilePatch(
  current: ProfileFormValues,
  initial: ProfileFormValues,
): ProfilePatch {
  const now = cleanProfileValues(current);
  const before = cleanProfileValues(initial);
  const patch: ProfilePatch = {};
  if (now.phone !== before.phone) patch.phone = now.phone || null;
  if (now.email !== before.email) patch.email = now.email || null;
  const contactChanged =
    now.contactName !== before.contactName ||
    now.contactPhone !== before.contactPhone ||
    now.contactRelationship !== before.contactRelationship;
  if (contactChanged) {
    const empty =
      now.contactName === "" &&
      now.contactPhone === "" &&
      now.contactRelationship === "";
    patch.emergency_contact = empty
      ? null
      : {
          name: now.contactName,
          phone: now.contactPhone,
          relationship: now.contactRelationship || null,
        };
  }
  return patch;
}

export const hasChanges = (patch: ProfilePatch): boolean =>
  Object.keys(patch).length > 0;

// «Cambiar contraseña»: de 12 a 128 caracteres (N-10); el api además rechaza las comunes y la igual a la actual.
export const PASSWORD_MESSAGES = {
  currentRequired: "Escribe tu contraseña actual.",
  currentTooLong: `La contraseña actual admite hasta ${String(PASSWORD_LIMITS.max)} caracteres.`,
  newRequired: "Escribe la contraseña nueva.",
  newTooShort: `La contraseña nueva debe tener al menos ${String(PASSWORD_LIMITS.min)} caracteres.`,
  newTooLong: `La contraseña nueva admite hasta ${String(PASSWORD_LIMITS.max)} caracteres.`,
  confirmRequired: "Repite la contraseña nueva.",
  mismatch: "Las contraseñas no coinciden. Escribe la misma en los dos campos.",
  sameAsCurrent: "La contraseña nueva debe ser distinta de la actual.",
  policy: `Entre ${String(PASSWORD_LIMITS.min)} y ${String(PASSWORD_LIMITS.max)} caracteres. Evita las contraseñas comunes.`,
} as const;

export const passwordFormSchema = z
  .object({
    currentPassword: z
      .string()
      .min(1, PASSWORD_MESSAGES.currentRequired)
      .max(PASSWORD_LIMITS.max, PASSWORD_MESSAGES.currentTooLong),
    newPassword: z
      .string()
      .min(1, PASSWORD_MESSAGES.newRequired)
      .min(PASSWORD_LIMITS.min, PASSWORD_MESSAGES.newTooShort)
      .max(PASSWORD_LIMITS.max, PASSWORD_MESSAGES.newTooLong),
    confirmPassword: z.string().min(1, PASSWORD_MESSAGES.confirmRequired),
  })
  .refine(
    (v) => v.confirmPassword === "" || v.newPassword === v.confirmPassword,
    { path: ["confirmPassword"], error: PASSWORD_MESSAGES.mismatch },
  )
  .refine(
    (v) => v.currentPassword === "" || v.newPassword !== v.currentPassword,
    { path: ["newPassword"], error: PASSWORD_MESSAGES.sameAsCurrent },
  );
export type PasswordFormValues = z.infer<typeof passwordFormSchema>;
export const EMPTY_PASSWORD_FORM: PasswordFormValues = {
  currentPassword: "",
  newPassword: "",
  confirmPassword: "",
};
