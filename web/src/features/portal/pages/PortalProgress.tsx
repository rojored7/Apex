// S10-F3 · US-191 (Portal_Progreso.html): «Mi progreso» del socio, con pestañas en `?tab=` (Récords, RMs, Benchmarks y Medidas) y el formulario para
// registrar su peso. Todo sale de `/me/*`: el socio lo pone el servidor desde la sesión.
// DESIGN-GAP (S10-D46): «unidad: kg · cambiar» no existe (sin preferencia de unidad); la línea de «1RM en el tiempo» no tiene serie en el api (ver RmsPanel).
import { ProgressTabs } from "../components/ProgressTabs";
import styles from "./PortalPage.module.css";

export default function PortalProgress() {
  return (
    <div className={styles.page}>
      <h1 className={styles.title}>Mi progreso</h1>
      <ProgressTabs />
    </div>
  );
}
