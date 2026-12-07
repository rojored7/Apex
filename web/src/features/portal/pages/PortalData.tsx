// S10-F4 · US-192 (Portal_Datos.html, «Yo»): mis datos, mis avisos, cambiar contraseña, mi autorización de datos (solo lectura), instalar la app y cerrar sesión.
// GET /me lo comparte el formulario y la fila de autorización (una sola lectura). «Cambiar contraseña» e «Instalar la app» se abren dentro de la pantalla.
// DESIGN-GAP (S10-D46): la foto («Cambiar foto») y la unidad para cargas de Portal_Datos.html no tienen api para el socio; ver ProfileForm.
import { ChevronRight } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";
import { logout } from "../../../core/auth";
import { ConsentRow } from "../components/ConsentRow";
import { InstallGuide } from "../components/InstallGuide";
import { PasswordForm } from "../components/PasswordForm";
import { ProfileForm } from "../components/ProfileForm";
import styles from "./PortalData.module.css";
import page from "./PortalPage.module.css";

function Disclosure({
  title,
  children,
}: {
  title: string;
  children: React.ReactNode;
}) {
  return (
    <details>
      <summary className={styles.summary}>
        <span>{title}</span>
        <ChevronRight size={18} aria-hidden="true" className={styles.chevron} />
      </summary>
      {children}
    </details>
  );
}

export default function PortalData() {
  const [leaving, setLeaving] = useState(false);
  return (
    <div className={page.page}>
      <h1 className={page.title}>Yo</h1>
      <ProfileForm />
      <ul className={styles.list}>
        <li className={styles.item}>
          <Link to="/mi/avisos" className={styles.rowLink}>
            <span>Mis avisos y notificaciones</span>
            <ChevronRight size={18} aria-hidden="true" className={styles.chevron} />
          </Link>
        </li>
        <li className={styles.item}>
          <Disclosure title="Cambiar contraseña">
            <PasswordForm />
          </Disclosure>
        </li>
        <li className={styles.item}>
          <ConsentRow />
        </li>
        <li className={styles.item}>
          <Disclosure title="Instalar la app en el celular">
            <InstallGuide />
          </Disclosure>
        </li>
        <li className={styles.item}>
          <button
            type="button"
            className={styles.rowButton}
            disabled={leaving}
            onClick={() => {
              setLeaving(true);
              void logout().finally(() => {
                setLeaving(false);
              });
            }}
          >
            <span>{leaving ? "Cerrando sesión…" : "Cerrar sesión"}</span>
            <ChevronRight size={18} aria-hidden="true" className={styles.chevron} />
          </button>
        </li>
      </ul>
    </div>
  );
}
