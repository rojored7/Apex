// S10-F5 · US-193 (Portal_Avisos.html, «Por dónde quiero que me avisen»): interruptor de 44 px con etiqueta de texto.
// - `<button role="switch">` con `aria-checked`: Espacio y Enter lo accionan. Toda la fila es el control, así el pulgar acierta.
// - El estado se dice con texto («Activado» / «Desactivado») además de la posición de la perilla y el color.
// - `busy` (guardando) deja el foco en su sitio pero ignora los clics; `disabled` usa `aria-disabled` (sigue enfocable para que su ayuda se anuncie) y bloquea el cambio.
// - La ayuda (`hint`) se anuncia con el interruptor (`aria-describedby`).
import { useId } from "react";
import { cx } from "./cx";
import styles from "./Switch.module.css";

export interface SwitchProps {
  /** Lo que enciende o apaga («Correo»); es el nombre accesible del interruptor. */
  label: string;
  checked: boolean;
  /** Recibe el valor contrario al actual. */
  onChange: (checked: boolean) => void;
  /** Una línea de ayuda bajo la etiqueta. */
  hint?: string | undefined;
  disabled?: boolean | undefined;
  /** Se está guardando el cambio: no acepta otro hasta que termine. */
  busy?: boolean | undefined;
}

export const SWITCH_ON_TEXT = "Activado";
export const SWITCH_OFF_TEXT = "Desactivado";

export function Switch({ label, checked, onChange, hint, disabled = false, busy = false }: SwitchProps) {
  const labelId = useId();
  const hintId = useId();
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-labelledby={labelId}
      aria-describedby={hint === undefined ? undefined : hintId}
      aria-busy={busy ? true : undefined}
      aria-disabled={disabled ? true : undefined}
      className={cx(styles.switch, checked && styles.on)}
      onClick={() => {
        if (!busy && !disabled) onChange(!checked);
      }}
    >
      <span className={styles.text}>
        <span id={labelId} className={styles.label}>
          {label}
        </span>
        {hint === undefined ? null : (
          <span id={hintId} className={styles.hint}>
            {hint}
          </span>
        )}
      </span>
      <span className={styles.state} aria-hidden="true">
        {checked ? SWITCH_ON_TEXT : SWITCH_OFF_TEXT}
      </span>
      <span className={styles.track} aria-hidden="true">
        <span className={styles.thumb} />
      </span>
    </button>
  );
}
