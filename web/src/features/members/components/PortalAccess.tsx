// S10-F6 · US-185 (front): «Acceso al portal» de la pestaña Datos de la ficha, solo admin (`members.portalAccess`).
// - Cuatro estados desde GET /members/{id}/portal-account: «Sin acceso» (crear), «Invitación enviada» (reenviar), «Activo» y «Bloqueado»
//   (se desbloquea en Sistema › Usuarios; aquí no hay acción). El estado se dice con texto, no solo con color.
// - Crear (POST /members/{id}/portal-account) y reenviar (POST /users/{id}/resend-link): si el correo salió, se dice y no hay enlace.
//   Solo si el api respondió `email_sent: false` se ofrece el enlace de activación con «Copiar»: existe únicamente en esa respuesta,
//   se muestra una vez, vive solo en el estado de este componente (no en la caché, el almacenamiento ni los registros) y se suelta
//   con «Listo» o al desmontar (S10-D28, L-1).
// - Un clic a la vez (bandera en useRef además del estado de la mutación).
import { useRef, useState } from "react";
import { formatDateTime } from "../../../core/i18n/format";
import { Button } from "../../../shared/ui/Button";
import { LinkField } from "../../../shared/ui/LinkField";
import { useCreatePortalAccount, usePortalAccount, useResendPortalInvite } from "../portalAccessApi";
import { createMessage, portalAccountLoadError, resendMessage } from "../portalAccessErrors";
import type { IssuedInvite, PortalAccountState } from "../portalAccessSchemas";
import styles from "./PortalAccess.module.css";

export const PORTAL_STATE_LABELS: Readonly<Record<PortalAccountState, string>> = {
  none: "Sin acceso",
  invited: "Invitación enviada",
  active: "Activo",
  locked: "Bloqueado",
};

const STATE_HELP: Readonly<Record<PortalAccountState, string>> = {
  none: "Se envía un enlace de activación al correo del socio. Con él elige su contraseña y entra a su portal.",
  invited: "El socio todavía no activa su cuenta. Si no le llegó el correo, reenvíale la invitación: el enlace anterior deja de servir.",
  active: "El socio ya puede entrar a su portal con su correo y su contraseña.",
  locked: "La cuenta está bloqueada. Un administrador la desbloquea en Sistema › Usuarios.",
};

export const LINK_HANDOFF = "Entrégalo por un medio seguro. Al pulsar «Listo» ya no se puede volver a ver; para tener otro, reenvía la invitación.";
export const MAIL_NOT_SENT = "El correo no salió: entrega este enlace por un medio seguro.";

function IssuedNotice({ issued, onDone }: { issued: IssuedInvite; onDone: () => void }) {
  const expires = formatDateTime(issued.expiresAt);
  if (issued.emailSent) {
    return (
      <p role="status" className={styles.notice}>
        {`${issued.kind === "created" ? "Invitación enviada" : "Invitación reenviada"} por correo. Vence el ${expires}`}
      </p>
    );
  }
  if (issued.activationUrl === null) {
    return (
      <p role="alert" className={styles.error}>
        El correo no salió y no se generó un enlace para entregar. Reenvía la invitación.
      </p>
    );
  }
  return (
    <div className={styles.issued}>
      <p role="status" className={styles.notice}>
        {MAIL_NOT_SENT}
      </p>
      <LinkField label="Enlace de activación" name="portal_activation_url" url={issued.activationUrl} handoff={LINK_HANDOFF} />
      <p className={styles.help}>{`Vence el ${expires}`}</p>
      <div className={styles.actions}>
        <Button variant="secondary" onClick={onDone}>
          Listo
        </Button>
      </div>
    </div>
  );
}

export interface PortalAccessProps {
  memberId: string;
  /** Clase de la caja que la contiene (la pestaña Datos le da su marco). */
  className?: string | undefined;
}

export function PortalAccess({ memberId, className }: PortalAccessProps) {
  const query = usePortalAccount(memberId);
  const create = useCreatePortalAccount(memberId);
  const resend = useResendPortalInvite(memberId);
  const inFlight = useRef(false);
  const [issued, setIssued] = useState<IssuedInvite | null>(null);
  const [error, setError] = useState<string | null>(null);
  const account = query.data;
  const busy = create.isPending || resend.isPending;

  const run = async (action: () => Promise<IssuedInvite>, message: (error: unknown) => string): Promise<void> => {
    if (inFlight.current) return;
    inFlight.current = true;
    setError(null);
    setIssued(null);
    try {
      setIssued(await action());
    } catch (failure) {
      setError(message(failure));
    } finally {
      inFlight.current = false;
    }
  };

  return (
    <section className={className ?? styles.box} aria-labelledby="portal-access-title">
      <h2 id="portal-access-title" className={styles.title}>
        Acceso al portal
      </h2>
      {query.isError && account === undefined ? (
        <>
          <p role="alert" className={styles.error}>
            {portalAccountLoadError(query.error)?.message}
          </p>
          <div className={styles.actions}>
            <Button
              variant="secondary"
              loading={query.isFetching}
              onClick={() => {
                void query.refetch();
              }}
            >
              Reintentar
            </Button>
          </div>
        </>
      ) : account === undefined ? (
        <p role="status" className={styles.help}>
          Consultando el acceso al portal…
        </p>
      ) : (
        <>
          <div className={styles.head}>
            <span className={styles.state} data-state={account.status}>
              {PORTAL_STATE_LABELS[account.status]}
            </span>
          </div>
          <p className={styles.help}>{STATE_HELP[account.status]}</p>
          {error ? (
            <p role="alert" className={styles.error}>
              {error}
            </p>
          ) : null}
          {issued ? (
            <IssuedNotice
              issued={issued}
              onDone={() => {
                setIssued(null);
              }}
            />
          ) : null}
          <div className={styles.actions}>
            {account.status === "none" ? (
              <Button
                loading={create.isPending}
                disabled={busy}
                onClick={() => {
                  void run(() => create.mutateAsync(undefined), createMessage);
                }}
              >
                Crear acceso al portal
              </Button>
            ) : null}
            {account.status === "invited" && account.user_id !== null ? (
              <Button
                variant="secondary"
                loading={resend.isPending}
                disabled={busy}
                onClick={() => {
                  void run(() => resend.mutateAsync(account.user_id ?? ""), resendMessage);
                }}
              >
                Reenviar invitación
              </Button>
            ) : null}
          </div>
        </>
      )}
    </section>
  );
}
