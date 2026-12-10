// Crear un movimiento al vuelo desde el formulario de un WOD: abre el mismo panel de /movimientos (MovementPanel)
// y avisa con el movimiento guardado; el padre decide qué hacer con él (MovementPicker lo agrega al WOD).
import { useState } from "react";
import { Button } from "../../../shared/ui/Button";
import type { MovementView } from "../api";
import { MovementPanel } from "./MovementPanel";

export interface CreateMovementButtonProps {
  /** El movimiento ya quedó guardado en el catálogo. */
  onCreated: (movement: MovementView) => void;
  disabled?: boolean;
}

export function CreateMovementButton({ onCreated, disabled = false }: CreateMovementButtonProps) {
  const [open, setOpen] = useState(false);
  return (
    <>
      {/* DESIGN-GAP: docs/design/screens/WOD_Form.html no tiene "Crear movimiento nuevo"; reutiliza el panel de /movimientos. */}
      <Button
        type="button"
        variant="secondary"
        disabled={disabled}
        onClick={() => {
          setOpen(true);
        }}
      >
        Crear movimiento nuevo
      </Button>
      <MovementPanel
        key="new"
        open={open}
        movement={null}
        onClose={() => {
          setOpen(false);
        }}
        onSaved={(saved) => {
          onCreated(saved);
        }}
      />
    </>
  );
}
