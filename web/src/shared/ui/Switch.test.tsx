// S10-F5 (US-193): interruptor de 44 px con etiqueta de texto (Portal_Avisos.html, «Por dónde quiero que me avisen»).
// - Es un `role="switch"` con `aria-checked`; el estado se dice también con texto («Activado», «Desactivado»), no solo con color.
// - Se acciona con clic, Espacio y Enter; deshabilitado u ocupado no cambia nada.
// - La pista de ayuda se anuncia (`aria-describedby`); el control mide al menos 44 px y respeta prefers-reduced-motion.
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { axe } from "vitest-axe";
import { Switch, type SwitchProps } from "./Switch";

function setup(props: Partial<SwitchProps> = {}) {
  const onChange = vi.fn();
  const user = userEvent.setup();
  const view = render(<Switch label="Correo" checked={false} onChange={onChange} {...props} />);
  return { onChange, user, ...view };
}

const control = () => screen.getByRole("switch", { name: "Correo" });

describe("Switch", () => {
  it("es un interruptor con el nombre de su etiqueta y su estado en aria-checked", () => {
    setup({ checked: true });

    expect(control()).toHaveAttribute("aria-checked", "true");
  });

  it("dice su estado también con texto: «Activado» y «Desactivado»", () => {
    const { rerender } = setup({ checked: true });
    expect(control()).toHaveTextContent("Activado");

    rerender(<Switch label="Correo" checked={false} onChange={() => undefined} />);

    expect(control()).toHaveAttribute("aria-checked", "false");
    expect(control()).toHaveTextContent("Desactivado");
  });

  it("un clic pide el valor contrario, una sola vez", async () => {
    const { onChange, user } = setup({ checked: false });

    await user.click(control());

    expect(onChange).toHaveBeenCalledTimes(1);
    expect(onChange).toHaveBeenCalledWith(true);
  });

  it("estando activado, un clic pide apagarlo", async () => {
    const { onChange, user } = setup({ checked: true });

    await user.click(control());

    expect(onChange).toHaveBeenCalledWith(false);
  });

  it("se acciona con el teclado: Tab llega, Espacio y Enter lo cambian", async () => {
    const { onChange, user } = setup();

    await user.tab();
    expect(control()).toHaveFocus();
    await user.keyboard(" ");
    await user.keyboard("{Enter}");

    expect(onChange).toHaveBeenCalledTimes(2);
    expect(onChange).toHaveBeenNthCalledWith(1, true);
  });

  it("deshabilitado no se acciona (clic, Espacio ni Enter) pero sigue enfocable y lo dice con aria-disabled", async () => {
    const { onChange, user } = setup({ disabled: true });

    await user.tab();
    expect(control()).toHaveFocus();
    await user.click(control());
    await user.keyboard(" ");
    await user.keyboard("{Enter}");

    expect(control()).toHaveAttribute("aria-disabled", "true");
    expect(control()).not.toHaveAttribute("disabled");
    expect(onChange).not.toHaveBeenCalled();
  });

  it("deshabilitado con ayuda: el foco anuncia la ayuda (aria-describedby)", async () => {
    const { user } = setup({ disabled: true, hint: "Activa primero las notificaciones." });

    await user.tab();

    expect(control()).toHaveFocus();
    expect(control()).toHaveAccessibleDescription("Activa primero las notificaciones.");
  });

  it("habilitado no lleva aria-disabled", () => {
    setup();

    expect(control()).not.toHaveAttribute("aria-disabled");
  });

  it("ocupado (guardando) queda anunciado y un clic más no cambia nada", async () => {
    const { onChange, user } = setup({ busy: true });

    await user.click(control());

    expect(control()).toHaveAttribute("aria-busy", "true");
    expect(onChange).not.toHaveBeenCalled();
  });

  it("la ayuda se anuncia con el interruptor", () => {
    setup({ hint: "Los avisos de vencimiento siempre llegan por algún canal." });

    expect(control()).toHaveAccessibleDescription("Los avisos de vencimiento siempre llegan por algún canal.");
  });

  it("sin ayuda no declara una descripción", () => {
    setup();

    expect(control()).not.toHaveAttribute("aria-describedby");
  });

  it("mide al menos 44 px (--control), muestra el foco con :focus-visible y apaga el movimiento con prefers-reduced-motion", () => {
    const css = readFileSync(join(dirname(fileURLToPath(import.meta.url)), "Switch.module.css"), "utf8");

    expect(css).toMatch(/\.switch\s*\{[^}]*min-height:\s*var\(--control\)/);
    expect(css).toMatch(/:focus-visible/);
    expect(css).toMatch(/@media \(prefers-reduced-motion: reduce\)/);
  });

  it("no tiene violaciones de accesibilidad, activado ni apagado", async () => {
    const { container, rerender } = setup({ checked: true, hint: "Ayuda" });
    expect(await axe(container)).toHaveNoViolations();

    rerender(<Switch label="Correo" checked={false} onChange={() => undefined} disabled />);

    expect(await axe(container)).toHaveNoViolations();
  });
});
