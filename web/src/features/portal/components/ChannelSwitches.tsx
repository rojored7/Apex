// S10-F5 · US-193 (Portal_Avisos.html, «Por dónde quiero que me avisen»): tres interruptores (push, correo y WhatsApp del box) sobre
// GET y PATCH /me/channels. El api cambia de a UN canal y devuelve el estado completo: eso es lo que se pinta, sin adivinar.
// - Push solo se enciende con una suscripción viva: sin la fila `push` queda apagado y dice dónde activarlo.
// - Sin autorización de datos ningún canal rige: se explica y se pide en recepción. El portal NUNCA ofrece otorgarla (S10-D37).
import { useState } from "react";
import { HTTP_FORBIDDEN } from "../../../core/api/status";
import { Button } from "../../../shared/ui/Button";
import { Switch } from "../../../shared/ui/Switch";
import { usePortalChannels, useSetChannel } from "../noticesApi";
import { channelSaveError, channelsError } from "../noticeErrors";
import { CHANNEL_LABELS, type ChannelName, type MeChannelsView } from "../noticeSchemas";
import styles from "./Notices.module.css";

const LEGEND_ID = "portal-channels-legend";
const ORDER: readonly ChannelName[] = ["push", "email", "whatsapp_link"];

export const PUSH_CHANNEL_HINT = "Se activa en «Notificaciones en este celular», arriba.";
export const NO_CONSENT_NOTE = "Todavía no tenemos tu autorización de datos, así que no podemos enviarte avisos. Pídela en recepción.";
export const CHANNELS_FOOTER = "Los avisos de vencimiento siempre llegan por algún canal; lo que eliges es cuál.";

function ChannelRows({ data }: { data: MeChannelsView }) {
  const save = useSetChannel();
  const [pending, setPending] = useState<ChannelName | null>(null);
  const [error, setError] = useState<string | null>(null);

  const change = async (channel: ChannelName, active: boolean): Promise<void> => {
    if (pending !== null) return;
    setPending(channel);
    setError(null);
    try {
      await save.mutateAsync({ channel, active });
    } catch (failure) {
      setError(channelSaveError(failure));
    } finally {
      setPending(null);
    }
  };

  return (
    <fieldset className={styles.fieldset} aria-labelledby={LEGEND_ID}>
      <legend id={LEGEND_ID} className={styles.legend}>
        Por dónde quiero que me avisen
      </legend>
      {data.has_consent ? null : (
        <p role="note" className={styles.note}>
          {NO_CONSENT_NOTE}
        </p>
      )}
      {ORDER.map((channel) => {
        const row = data.channels.find((item) => item.channel === channel);
        const noSubscription = channel === "push" && row === undefined;
        return (
          <Switch
            key={channel}
            label={CHANNEL_LABELS[channel]}
            checked={row?.active ?? false}
            busy={pending === channel}
            disabled={!data.has_consent || noSubscription}
            hint={noSubscription ? PUSH_CHANNEL_HINT : undefined}
            onChange={(active) => {
              void change(channel, active);
            }}
          />
        );
      })}
      <p className={styles.note}>{CHANNELS_FOOTER}</p>
      {error === null ? null : (
        <p role="alert" className={styles.error}>
          {error}
        </p>
      )}
    </fieldset>
  );
}

export function ChannelSwitches() {
  const query = usePortalChannels();
  if (query.data !== undefined) return <ChannelRows data={query.data} />;
  const error = query.isError ? channelsError(query.error) : null;
  if (error)
    return (
      <div role="alert" className={styles.failure}>
        <p className={styles.text}>{error.message}</p>
        {error.status === HTTP_FORBIDDEN ? null : (
          <Button
            variant="secondary"
            onClick={() => {
              void query.refetch();
            }}
          >
            Reintentar
          </Button>
        )}
      </div>
    );
  return (
    <div aria-busy="true">
      <p role="status" className={styles.srOnly}>
        Cargando tus canales…
      </p>
      <div className={styles.skeleton} aria-hidden="true" />
    </div>
  );
}
