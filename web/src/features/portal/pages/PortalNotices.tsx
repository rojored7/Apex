// S10-F5 · US-193, US-194 (Portal_Avisos.html): «Mis avisos». Tres partes: las notificaciones de este celular (`PushToggle`), por dónde quiero
// que me avisen (`ChannelSwitches`) y lo que ya me enviaron (`NoticeList`). La autorización de datos solo se VE en «Yo»: aquí nunca se otorga.
// DESIGN-GAP (S10-D46): el diseño ofrece Telegram como cuarto canal del socio; el api del portal solo da push, correo y WhatsApp del box
// (Telegram es un canal interno del equipo, no del socio), así que no hay interruptor de Telegram.
import { ChevronLeft } from "lucide-react";
import { Link } from "react-router";
import { ChannelSwitches } from "../components/ChannelSwitches";
import { NoticeList } from "../components/NoticeList";
import { PushToggle } from "../components/PushToggle";
import styles from "./PortalNotices.module.css";
import page from "./PortalPage.module.css";

export default function PortalNotices() {
  return (
    <div className={page.page}>
      <div className={styles.header}>
        <Link to="/mi/datos" className={styles.back} aria-label="Volver a Yo">
          <ChevronLeft size={22} aria-hidden="true" />
        </Link>
        <h1 className={page.title}>Mis avisos</h1>
      </div>
      <PushToggle />
      <ChannelSwitches />
      <NoticeList />
    </div>
  );
}
