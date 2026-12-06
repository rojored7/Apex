// S10-F1 (US-188; S10-D13): «Cargar más» del portal, una lista que crece de a una página (el diseño no pagina con números).
// - Sin más páginas no pinta nada; con más, un botón de 44 px «Cargar más» que pide la siguiente.
// - Cargando: ocupado, deshabilitado y anunciado; un clic más no pide otra página.
// - Con error: el mensaje se anuncia y el botón pasa a «Reintentar».
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { axe } from "vitest-axe";
import { LoadMore, type LoadMoreProps } from "./LoadMore";

function setup(props: Partial<LoadMoreProps> = {}) {
  const onLoadMore = vi.fn();
  const view = render(<LoadMore hasMore loading={false} onLoadMore={onLoadMore} {...props} />);
  return { onLoadMore, ...view };
}

describe("LoadMore", () => {
  it("sin más páginas no pinta nada", () => {
    const { container } = setup({ hasMore: false });

    expect(container).toBeEmptyDOMElement();
  });

  it("con más páginas pinta «Cargar más» y al hacer clic pide la siguiente, una sola vez", async () => {
    const { onLoadMore } = setup();

    await userEvent.click(screen.getByRole("button", { name: "Cargar más" }));

    expect(onLoadMore).toHaveBeenCalledTimes(1);
  });

  it("cargando: el botón queda ocupado y deshabilitado, se anuncia «Cargando…» y no pide otra página", async () => {
    const { onLoadMore } = setup({ loading: true });

    const button = screen.getByRole("button", { name: /Cargando/ });
    expect(button).toBeDisabled();
    expect(button).toHaveAttribute("aria-busy", "true");
    expect(screen.getByRole("status")).toHaveTextContent("Cargando más…");
    await userEvent.click(button);
    expect(onLoadMore).not.toHaveBeenCalled();
  });

  it("con error anuncia el mensaje y el botón pasa a «Reintentar», que vuelve a pedir", async () => {
    const { onLoadMore } = setup({ error: "No pudimos cargar más pagos. Intenta de nuevo." });

    expect(screen.getByRole("alert")).toHaveTextContent("No pudimos cargar más pagos. Intenta de nuevo.");
    expect(screen.queryByRole("button", { name: "Cargar más" })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Reintentar" }));

    expect(onLoadMore).toHaveBeenCalledTimes(1);
  });

  it("acepta otra etiqueta (por ejemplo «Ver más avisos»)", () => {
    setup({ label: "Ver más avisos" });

    expect(screen.getByRole("button", { name: "Ver más avisos" })).toBeInTheDocument();
  });

  it("no tiene violaciones de axe, con y sin error", async () => {
    const { container, rerender, onLoadMore } = setup();
    expect(await axe(container)).toHaveNoViolations();

    rerender(<LoadMore hasMore loading={false} onLoadMore={onLoadMore} error="No pudimos cargar más." />);
    expect(await axe(container)).toHaveNoViolations();
  });
});
