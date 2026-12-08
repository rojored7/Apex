// S10-F5 · US-194 (Portal_Avisos.html, «Notificaciones en este celular»): activar y desactivar el push web de ESTE navegador.
// - Cuatro estados, siempre con texto e icono: «Activas», «No activadas», «Bloqueadas por el navegador» y «No compatibles» (sin PushManager,
//   o iPhone sin instalar la app: muestra la guía de instalación).
// - Nada se registra ni se pide hasta el gesto: /sw.js y el permiso salen del clic en «Activar notificaciones» (`shared/push/push.ts`).
// - Activar: permiso, registro, llave pública, suscripción y alta en el api; si el alta falla se deshace la suscripción del navegador.
//   Desactivar: baja en el api y, solo si salió bien (o el api ya no la tenía), en el navegador.
// - Ni el endpoint ni las llaves se muestran, se guardan ni se escriben en la consola.
import { Ban, BellOff, BellRing, type LucideIcon } from "lucide-react";
import { useEffect, useId, useRef, useState } from "react";
import { Button } from "../../../shared/ui/Button";
import { cx } from "../../../shared/ui/cx";
import {
  detectPushCapability,
  disableBrowserPush,
  enableBrowserPush,
  getBrowserSubscription,
  notificationPermission,
  PushRefusedError,
  toSubscriptionBody,
} from "../../../shared/push/push";
import { fetchPushPublicKey, usePortalChannels, useRegisterPush, useUnregisterPush } from "../noticesApi";
import { isSubscriptionGone, PUSH_ERROR_MESSAGES, pushDisableError, pushEnableError } from "../noticeErrors";
import { InstallGuide } from "./InstallGuide";
import styles from "./Notices.module.css";

type View = "checking" | "off" | "on" | "blocked" | "no-push" | "ios-not-installed";
type Busy = "activating" | "deactivating" | null;

interface StateInfo {
  label: string;
  Icon: LucideIcon;
  text: string;
  tone?: "tagOn" | "tagBlocked";
}

const STATES: Readonly<Record<Exclude<View, "checking">, StateInfo>> = {
  off: {
    label: "No activadas",
    Icon: BellOff,
    text: "Actívalas para recibir el aviso de vencimiento y el WOD del día sin costo.",
  },
  on: {
    label: "Activas",
    Icon: BellRing,
    text: "Este celular recibe tus avisos. Puedes desactivarlas cuando quieras.",
    tone: "tagOn",
  },
  blocked: {
    label: "Bloqueadas por el navegador",
    Icon: Ban,
    text: "Bloqueaste las notificaciones de APEX en este navegador. Para activarlas, cambia el permiso de notificaciones de APEX en los ajustes del navegador y vuelve aquí.",
    tone: "tagBlocked",
  },
  "no-push": {
    label: "No compatibles",
    Icon: Ban,
    text: "Este navegador no admite notificaciones. Tus avisos te siguen llegando por los otros canales.",
  },
  "ios-not-installed": {
    label: "No compatibles",
    Icon: Ban,
    text: "En iPhone, primero agrega APEX a la pantalla de inicio y ábrela desde ahí; así podrás activar las notificaciones.",
  },
};

/** Lo que se sabe sin preguntarle nada al navegador: no compatible o bloqueado; si no, hay que mirar la suscripción. */
function firstView(): View {
  const capability = detectPushCapability();
  if (capability.kind === "unsupported") return capability.reason;
  return notificationPermission() === "denied" ? "blocked" : "checking";
}

export function PushToggle() {
  const titleId = useId();
  const register = useRegisterPush();
  const unregister = useUnregisterPush();
  const [view, setView] = useState<View>(firstView);
  const [busy, setBusy] = useState<Busy>(null);
  const [error, setError] = useState<string | null>(null);
  const channels = usePortalChannels();
  const subscription = useRef<PushSubscription | null>(null);
  const running = useRef(false);

  useEffect(() => {
    if (view !== "checking") return undefined;
    let alive = true;
    getBrowserSubscription()
      .then((found) => {
        if (!alive) return;
        subscription.current = found;
        setView(found !== null && notificationPermission() === "granted" ? "on" : "off");
      })
      .catch(() => {
        if (alive) setView("off");
      });
    return () => {
      alive = false;
    };
  }, [view]);

  // «Bloqueadas» y «Activas» pueden cambiar en los ajustes del navegador: al volver a la pestaña se vuelve a mirar.
  useEffect(() => {
    let alive = true;
    // TS-L4: la revisión es silenciosa. No pasa por «Comprobando…» (la región viva lo anunciaría): la vista cambia solo si el resultado difiere,
    // y si el navegador no deja leer la suscripción se conserva la actual.
    const recheck = (): void => {
      if (document.visibilityState !== "visible" || running.current) return;
      if (detectPushCapability().kind === "unsupported") return;
      getBrowserSubscription()
        .then((found) => {
          if (!alive || running.current) return;
          subscription.current = found;
          const next: View = notificationPermission() === "denied" ? "blocked" : found !== null && notificationPermission() === "granted" ? "on" : "off";
          setView((current) => (current === "blocked" || current === "on" || current === "off" ? next : current));
        })
        .catch(() => undefined);
    };
    document.addEventListener("visibilitychange", recheck);
    return () => {
      alive = false;
      document.removeEventListener("visibilitychange", recheck);
    };
  }, []);

  const activate = async (): Promise<void> => {
    if (running.current) return;
    running.current = true;
    setBusy("activating");
    setError(null);
    let created: PushSubscription | null = null;
    // TS-M1: `subscribe` devuelve la suscripción que el navegador ya tenía (celular compartido); esa no es de esta llamada.
    let hadBefore = false;
    try {
      // Si no se puede leer, se asume que había una: es lo que no se debe cancelar.
      hadBefore = (subscription.current ?? (await getBrowserSubscription().catch(() => "unreadable"))) !== null;
      created = await enableBrowserPush(fetchPushPublicKey);
      await register.mutateAsync(toSubscriptionBody(created));
      subscription.current = created;
      setView("on");
    } catch (failure) {
      // El alta falló: no se deja una suscripción en el navegador que el api no conoce.
      if (created !== null && !hadBefore) await disableBrowserPush(created).catch(() => undefined);
      if (failure instanceof PushRefusedError && failure.refusal === "denied") setView("blocked");
      else setError(failure instanceof PushRefusedError ? PUSH_ERROR_MESSAGES.dismissed : pushEnableError(failure));
    } finally {
      running.current = false;
      setBusy(null);
    }
  };

  const deactivate = async (): Promise<void> => {
    if (running.current) return;
    running.current = true;
    setBusy("deactivating");
    setError(null);
    try {
      const current = subscription.current ?? (await getBrowserSubscription());
      if (current !== null) {
        await unregister.mutateAsync({ endpoint: current.endpoint }).catch((failure: unknown) => {
          if (!isSubscriptionGone(failure)) throw failure;
        });
        await disableBrowserPush(current);
      }
      subscription.current = null;
      setView("off");
    } catch (failure) {
      setError(pushDisableError(failure));
    } finally {
      running.current = false;
      setBusy(null);
    }
  };

  // Una suscripción del navegador que el api no tiene (otra cuenta en este celular, o ya dada de baja) no cuenta como activa:
  // se ofrece «Activar», y el alta es idempotente por endpoint. Sin respuesta de canales (error o cargando) se cree al navegador.
  const apiLacksPush = channels.data !== undefined && !channels.data.channels.some((row) => row.channel === "push");
  const shown: View = view === "on" && apiLacksPush && busy === null ? "off" : view;

  return (
    <section aria-labelledby={titleId} className={cx(styles.box, styles.boxStrong)}>
      <h2 id={titleId} className={styles.title}>
        Notificaciones en este celular
      </h2>
      <div aria-live="polite">
      {shown === "checking" ? (
        <p role="status" className={styles.note}>
          Comprobando las notificaciones de este celular…
        </p>
      ) : (
        <StateBody view={shown} />
      )}
      </div>
      {error === null ? null : (
        <p role="alert" className={styles.error}>
          {error}
        </p>
      )}
      {shown === "off" || shown === "on" ? (
        <Button
          variant={shown === "on" ? "secondary" : "primary"}
          className={styles.action}
          loading={busy !== null}
          onClick={() => {
            void (shown === "on" ? deactivate() : activate());
          }}
        >
          {buttonText(shown, busy)}
        </Button>
      ) : null}
      {shown === "no-push" || shown === "ios-not-installed" ? <InstallGuide /> : null}
    </section>
  );
}

function buttonText(view: "on" | "off", busy: Busy): string {
  if (view === "on") return busy === "deactivating" ? "Desactivando…" : "Desactivar notificaciones";
  return busy === "activating" ? "Activando…" : "Activar notificaciones";
}

function StateBody({ view }: { view: Exclude<View, "checking"> }) {
  const { label, Icon, text, tone } = STATES[view];
  return (
    <>
      <p className={styles.stateLine}>
        <span>Estado:</span>
        <span data-testid="push-state" className={cx(styles.tag, tone && styles[tone])}>
          <Icon size={16} aria-hidden="true" />
          {label}
        </span>
      </p>
      <p className={styles.note}>{text}</p>
    </>
  );
}
