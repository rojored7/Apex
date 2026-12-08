// S6-F2 · US-146 (S6-D57, S6-B3) y S10-F8 · US-197 (S10-D60): «Exportar CBOM» de /sistema/llaves, solo admin (la ruta ya lo exige).
// - Un botón con menú de dos opciones: «CBOM de APEX (JSON)» (`apex-cbom/1`, `?format=json`) y «CycloneDX 1.6 (JSON)»
//   (`?format=cyclonedx`). Cada una acepta SOLO su tipo exacto (application/json o application/vnd.cyclonedx+json,
//   api.blob con `allow`): lo que no sea eso no se descarga (S6-D120). El nombre del api se sanea; sin él se usa apex-cbom-AAAA-MM-DD.json o .cdx.json.
// - La descarga ocurre dentro de una mutación (useBlobDownload): el archivo no pasa por la caché de TanStack Query ni
//   por ningún almacenamiento y el ObjectURL se revoca al terminar.
// - El CBOM no trae material ni referencias de llaves `sign` (L-5); aun así no se guarda ni se muestra aquí.
// - Menú accesible: botón con aria-haspopup y aria-expanded, ArrowDown/ArrowUp en el botón lo abren (primera/última opción), flechas y Home/End entre opciones; Escape lo cierra y devuelve
//   el foco al botón, Tab y el clic fuera lo cierran, y al terminar la descarga el foco vuelve al botón.
// - Errores junto al botón (role="alert"): 403, 429 con la espera, 503 busy (bloquea el botón) y crypto_unavailable.
// DESIGN-GAP: Llaves.html dibuja «Exportar CBOM» como un solo botón; el menú con dos formatos no está dibujado
// (BRECHAS 14.16). Usa los mismos tokens que el resto de los menús y botones del panel.
import { useEffect, useId, useRef, useState } from "react";
import { todayBogota } from "../../../core/i18n/format";
import { useBlobDownload } from "../../../shared/data/download";
import { Button } from "../../../shared/ui/Button";
import styles from "./ExportCbomButton.module.css";

export const CBOM_LABEL = "Exportar CBOM";
const GENERIC_FAILURE = "No pudimos preparar el CBOM. Intenta de nuevo en un momento.";

export interface CbomFormat {
  /** El valor de `format` del api. */
  id: "json" | "cyclonedx";
  label: string;
  /** El único tipo que esta opción acepta. */
  types: readonly string[];
  /** Extensión del nombre de respaldo. */
  extension: string;
}

export const CBOM_FORMATS: readonly CbomFormat[] = [
  { id: "json", label: "CBOM de APEX (JSON)", types: ["application/json"], extension: "json" },
  { id: "cyclonedx", label: "CycloneDX 1.6 (JSON)", types: ["application/vnd.cyclonedx+json"], extension: "cdx.json" },
];

/** El nombre de respaldo `apex-cbom-AAAA-MM-DD.<extensión>` con la fecha de hoy en Bogotá. */
export function cbomFallbackName(today: string, extension = "json"): string {
  return `apex-cbom-${today}.${extension}`;
}

export function ExportCbomButton() {
  const { download, isPending, blocked } = useBlobDownload();
  const [error, setError] = useState<string | null>(null);
  const [open, setOpen] = useState(false);
  const menuId = useId();
  const root = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLDivElement>(null);
  const items = useRef<(HTMLButtonElement | null)[]>([]);
  // Con el clic o ArrowDown el foco va a la primera opción; con ArrowUp, a la última (patrón ARIA del botón de menú).
  const focusLast = useRef(false);

  const close = (restoreFocus: boolean): void => {
    setOpen(false);
    if (restoreFocus) trigger.current?.querySelector("button")?.focus();
  };

  useEffect(() => {
    if (!open) return;
    items.current[focusLast.current ? CBOM_FORMATS.length - 1 : 0]?.focus();
    const onPointer = (event: PointerEvent): void => {
      if (root.current && event.target instanceof Node && !root.current.contains(event.target)) setOpen(false);
    };
    document.addEventListener("pointerdown", onPointer);
    return () => {
      document.removeEventListener("pointerdown", onPointer);
    };
  }, [open]);

  const run = async (format: CbomFormat): Promise<void> => {
    setError(null);
    setOpen(false);
    try {
      await download({
        path: "/crypto/cbom",
        query: { format: format.id },
        fallbackName: cbomFallbackName(todayBogota(), format.extension),
        allow: format.types,
      });
    } catch (failure) {
      setError(failure instanceof Error && failure.message.trim() !== "" ? failure.message : GENERIC_FAILURE);
    }
  };

  // El botón se deshabilita mientras baja (pierde el foco): al terminar, el foco vuelve a él.
  const wasPending = useRef(false);
  useEffect(() => {
    if (wasPending.current && !isPending) trigger.current?.querySelector("button")?.focus();
    wasPending.current = isPending;
  }, [isPending]);

  const onMenuKey = (event: React.KeyboardEvent<HTMLDivElement>): void => {
    if (event.key === "Escape") {
      event.preventDefault();
      close(true);
      return;
    }
    if (event.key === "Tab") {
      setOpen(false);
      return;
    }
    const current = items.current.findIndex((item) => item === document.activeElement); // -1 si el foco no está en una opción
    const last = CBOM_FORMATS.length - 1;
    const target = event.key === "ArrowDown" ? (current >= last ? 0 : current + 1) : event.key === "ArrowUp" ? (current <= 0 ? last : current - 1) : event.key === "Home" ? 0 : event.key === "End" ? last : null;
    if (target === null) return;
    event.preventDefault();
    items.current[target]?.focus();
  };

  return (
    <div className={styles.root} ref={root}>
      <div className={styles.menuRoot} ref={trigger}>
        <Button
          variant="secondary"
          loading={isPending}
          disabled={blocked}
          aria-haspopup="menu"
          aria-expanded={open}
          aria-controls={open ? menuId : undefined}
          onClick={() => {
            focusLast.current = false;
            setOpen((value) => !value);
          }}
          onKeyDown={(event) => {
            if (event.key !== "ArrowDown" && event.key !== "ArrowUp") return;
            event.preventDefault();
            focusLast.current = event.key === "ArrowUp";
            if (open) items.current[focusLast.current ? CBOM_FORMATS.length - 1 : 0]?.focus();
            else setOpen(true);
          }}
        >
          {CBOM_LABEL}
        </Button>
        {open ? (
          <div id={menuId} role="menu" aria-label="Formato del CBOM" className={styles.menu} onKeyDown={onMenuKey}>
            {CBOM_FORMATS.map((format, index) => (
              <button
                key={format.id}
                type="button"
                role="menuitem"
                tabIndex={-1}
                className={styles.item}
                ref={(node) => {
                  items.current[index] = node;
                }}
                onClick={() => {
                  void run(format);
                }}
              >
                {format.label}
              </button>
            ))}
          </div>
        ) : null}
      </div>
      {error ? (
        <p role="alert" className={styles.error}>
          {error}
        </p>
      ) : null}
    </div>
  );
}
