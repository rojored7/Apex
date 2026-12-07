// S10-F6 · US-185: respuestas de la cuenta de portal validadas con Zod (S10-D28).
// - GET /members/{id}/portal-account: `status` («none», «invited», «active», «locked») y la cuenta, si hay.
// - POST /members/{id}/portal-account: `activation_url` solo viaja si el correo no salió (`email_sent: false`); nunca se registra.
// - POST /users/{id}/resend-link: `url` con la misma regla (`email_sent`).
import { z } from "zod";

export const PORTAL_ACCOUNT_STATES = ["none", "invited", "active", "locked"] as const;
export type PortalAccountState = (typeof PORTAL_ACCOUNT_STATES)[number];

export const portalAccountStatusSchema = z.object({
  status: z.enum(PORTAL_ACCOUNT_STATES),
  user_id: z.string().nullable(),
});
export type PortalAccountStatusView = z.infer<typeof portalAccountStatusSchema>;

export const portalAccountCreatedSchema = z.object({
  user_id: z.string().min(1),
  status: z.literal("invited"),
  email_sent: z.boolean(),
  activation_url: z.string().nullable(),
  expires_at: z.string(),
});

export const resentInviteSchema = z.object({
  url: z.string().nullish(),
  email_sent: z.boolean(),
  expires_at: z.string(),
});

/** Lo que la pantalla guarda tras crear o reenviar: el enlace solo existe si el correo no salió y se suelta al cerrarlo. */
export interface IssuedInvite {
  kind: "created" | "resent";
  emailSent: boolean;
  /** null cuando el correo salió: el api no lo devuelve. */
  activationUrl: string | null;
  expiresAt: string;
}
