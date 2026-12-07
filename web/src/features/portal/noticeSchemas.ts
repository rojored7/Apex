// S10-F5 (US-193, US-194): contrato de los avisos del socio. MeChannelsOut, MeNotificationOut, MePushPublicKeyOut y
// MePushSubscriptionOut (S10-D3, S10-D37) se validan con Zod antes de usarse. Ninguna respuesta repite el `endpoint` ni las llaves
// de la suscripción push, y los avisos llegan sin estado, motivo, error, regla ni membresía.
import { z } from "zod";

const CIVIL_DATE = /^\d{4}-\d{2}-\d{2}$/;

/** Los canales que el socio ve. `push` solo aparece en GET con una suscripción viva. */
export const CHANNEL_NAMES = ["push", "email", "whatsapp_link"] as const;
export type ChannelName = (typeof CHANNEL_NAMES)[number];

export const meChannelSchema = z.object({
  channel: z.enum(CHANNEL_NAMES),
  active: z.boolean(),
  effective: z.boolean(),
});
export type MeChannelView = z.infer<typeof meChannelSchema>;

export const meChannelsSchema = z.object({
  channels: z.array(meChannelSchema),
  has_consent: z.boolean(),
});
export type MeChannelsView = z.infer<typeof meChannelsSchema>;

export const meNoticeSchema = z.object({
  id: z.string().min(1),
  target_date: z.string().regex(CIVIL_DATE),
  channel: z.enum(CHANNEL_NAMES),
  sent_at: z.string().nullable(),
  body: z.string(),
});
export type MeNoticeView = z.infer<typeof meNoticeSchema>;

export const pushPublicKeySchema = z.object({ public_key: z.string().min(1) });

export const pushSubscriptionCreatedSchema = z.object({ created: z.boolean() });

export const NOTICES_PAGE_SIZE = 25;

/** Cómo se rotula cada canal en la pantalla (interruptores y lista de recibidos). */
export const CHANNEL_LABELS: Readonly<Record<ChannelName, string>> = {
  push: "Notificación en el celular (push)",
  email: "Correo",
  whatsapp_link: "WhatsApp del box (lo envía el coach)",
};

/** Cómo se rotula el canal en el pie de un aviso recibido («hoy, 7:00 a. m. · push»). */
export const CHANNEL_SHORT_LABELS: Readonly<Record<ChannelName, string>> = {
  push: "push",
  email: "correo",
  whatsapp_link: "WhatsApp",
};
