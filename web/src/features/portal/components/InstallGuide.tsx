// S10-F4 · US-192 (Portal_Datos.html, «Instalar la app en el celular»): cómo poner el portal en la pantalla de inicio. Con el manifiesto web mínimo
// (`/manifest.webmanifest`, alcance `/mi`) el navegador ofrece instalarlo; no hay modo sin conexión ni caché (S10-D45): instalar solo añade el icono.
import { useId } from "react";
import styles from "./InstallGuide.module.css";

export const INSTALL_GUIDE_LABEL = "Cómo instalar la app";

export function InstallGuide() {
  const androidId = useId();
  const iphoneId = useId();
  return (
    <section aria-label={INSTALL_GUIDE_LABEL} className={styles.guide}>
      <p className={styles.note}>
        No es obligatorio: puedes usar APEX desde el navegador. Instalarlo solo
        deja un icono en tu pantalla de inicio. Necesitas conexión para usarlo.
      </p>
      <div role="group" aria-labelledby={androidId} className={styles.group}>
        <h3 id={androidId} className={styles.title}>
          En Android (Chrome)
        </h3>
        <ol className={styles.steps}>
          <li>Abre APEX en Chrome e inicia sesión.</li>
          <li>Toca el menú de los tres puntos, arriba a la derecha.</li>
          <li>Elige «Instalar app» o «Añadir a pantalla de inicio».</li>
        </ol>
      </div>
      <div role="group" aria-labelledby={iphoneId} className={styles.group}>
        <h3 id={iphoneId} className={styles.title}>
          En iPhone (Safari)
        </h3>
        <ol className={styles.steps}>
          <li>Abre APEX en Safari e inicia sesión.</li>
          <li>Toca el botón Compartir, el cuadrado con una flecha hacia arriba.</li>
          <li>Elige «Añadir a pantalla de inicio» y confirma.</li>
        </ol>
      </div>
    </section>
  );
}
