// S6-F2 · US-146 (S6-D57, S6-B3) y S10-F8 · US-197 (S10-D60): «Exportar CBOM» con dos opciones (CBOM de APEX en JSON y
// CycloneDX 1.6). GET /crypto/cbom?format=... por api.blob con solo el tipo que corresponde a la opción, nombre del api
// saneado y entrega con downloadBlob (a[download] con ObjectURL revocado); sin caché ni almacenamiento. 429, 403 y 503
// con mensaje; el botón se bloquea mientras baja.
import { cleanup, screen, waitFor } from "@testing-library/react";
import { axe } from "vitest-axe";
import { afterEach, beforeEach } from "vitest";
import { mockApi, renderWithProviders, type MockReply } from "../../../test/server";
import { apiError } from "../../../test/keys";
import { ExportCbomButton } from "./ExportCbomButton";
import userEvent from "@testing-library/user-event";

const CBOM: MockReply = {
  status: 200,
  file: { content: '{"format":"cbom"}', contentType: "application/json", filename: "../apex-cbom-2026-10-20.json" },
};

const JSON_ITEM = "CBOM de APEX (JSON)";
const CDX_ITEM = "CycloneDX 1.6 (JSON)";
const CDX: MockReply = {
  status: 200,
  file: { content: '{"bomFormat":"CycloneDX","specVersion":"1.6"}', contentType: "application/vnd.cyclonedx+json", filename: "apex-cbom-2026-10-20.cdx.json" },
};

let clicked: { download: string; href: string }[];
let revoked: string[];

beforeEach(() => {
  clicked = [];
  revoked = [];
  vi.stubGlobal(
    "URL",
    Object.assign(URL, {
      createObjectURL: vi.fn(() => "blob:apex/cbom"),
      revokeObjectURL: vi.fn((url: string) => {
        revoked.push(url);
      }),
    }),
  );
  vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (this: HTMLAnchorElement) {
    clicked.push({ download: this.download, href: this.href });
  });
});

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

function renderButton(reply: MockReply = CBOM) {
  const mock = mockApi({ "GET /crypto/cbom": reply });
  return { mock, user: userEvent.setup(), ...renderWithProviders(<ExportCbomButton />) };
}

describe("ExportCbomButton", () => {
  it("baja el CBOM con el nombre del api saneado y revoca el ObjectURL", async () => {
    const { mock, user } = renderButton();

    await user.click(screen.getByRole("button", { name: "Exportar CBOM" }));
    await user.click(screen.getByRole("menuitem", { name: JSON_ITEM }));

    await waitFor(() => {
      expect(clicked).toHaveLength(1);
    });
    expect(clicked[0]?.download).toBe("apex-cbom-2026-10-20.json");
    expect(mock.callsTo("GET /crypto/cbom")).toHaveLength(1);
    await waitFor(() => {
      expect(revoked).toEqual(["blob:apex/cbom"]);
    });
  });

  it("sin nombre del api usa apex-cbom-AAAA-MM-DD.json de respaldo", async () => {
    const { user } = renderButton({ status: 200, file: { content: "{}", contentType: "application/json" } });

    await user.click(screen.getByRole("button", { name: "Exportar CBOM" }));
    await user.click(screen.getByRole("menuitem", { name: JSON_ITEM }));

    await waitFor(() => {
      expect(clicked).toHaveLength(1);
    });
    expect(clicked[0]?.download).toMatch(/^apex-cbom-\d{4}-\d{2}-\d{2}\.json$/);
  });

  it("el botón queda deshabilitado mientras baja el archivo", async () => {
    let release: () => void = () => undefined;
    const gate = new Promise<void>((resolve) => {
      release = resolve;
    });
    mockApi({
      "GET /crypto/cbom": async () => {
        await gate;
        return CBOM;
      },
    });
    const user = userEvent.setup();
    renderWithProviders(<ExportCbomButton />);

    await user.click(screen.getByRole("button", { name: "Exportar CBOM" }));
    await user.click(screen.getByRole("menuitem", { name: JSON_ITEM }));
    await waitFor(() => {
      expect(screen.getByRole("button", { name: /Exportar CBOM|Exportando/ })).toBeDisabled();
    });
    release();
    await waitFor(() => {
      expect(clicked).toHaveLength(1);
    });
  });

  it("un 429 dice que espere y no entrega nada", async () => {
    const { user } = renderButton(apiError(429, "rate_limited", "x", {}, { "Retry-After": "30" }));

    await user.click(screen.getByRole("button", { name: "Exportar CBOM" }));
    await user.click(screen.getByRole("menuitem", { name: JSON_ITEM }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Espera 30 segundos");
    expect(clicked).toHaveLength(0);
  });

  it("un 403 explica que solo el administrador exporta", async () => {
    const { user } = renderButton(apiError(403, "forbidden", "x"));

    await user.click(screen.getByRole("button", { name: "Exportar CBOM" }));
    await user.click(screen.getByRole("menuitem", { name: JSON_ITEM }));

    expect(await screen.findByRole("alert")).toHaveTextContent("No tienes permiso");
  });

  it("un 503 crypto_unavailable muestra el texto del api", async () => {
    const { user } = renderButton(apiError(503, "crypto_unavailable", "El custodio de llaves no responde. Intenta en unos minutos."));

    await user.click(screen.getByRole("button", { name: "Exportar CBOM" }));
    await user.click(screen.getByRole("menuitem", { name: JSON_ITEM }));

    expect(await screen.findByRole("alert")).toHaveTextContent("El custodio de llaves no responde. Intenta en unos minutos.");
  });

  it("un error vuelve a permitir reintentar", async () => {
    const { user } = renderButton(apiError(500, "internal_error", "x"));

    await user.click(screen.getByRole("button", { name: "Exportar CBOM" }));
    await user.click(screen.getByRole("menuitem", { name: JSON_ITEM }));

    expect(await screen.findByRole("alert")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Exportar CBOM" })).toBeEnabled();
  });

  it("el botón abre un menú con las dos opciones y Escape lo cierra devolviendo el foco", async () => {
    const { user } = renderButton();
    const button = screen.getByRole("button", { name: "Exportar CBOM" });

    expect(button).toHaveAttribute("aria-haspopup", "menu");
    expect(button).toHaveAttribute("aria-expanded", "false");
    await user.click(button);

    expect(button).toHaveAttribute("aria-expanded", "true");
    expect(screen.getAllByRole("menuitem").map((item) => item.textContent)).toEqual([JSON_ITEM, CDX_ITEM]);
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("menu")).not.toBeInTheDocument();
    expect(button).toHaveFocus();
  });

  it("las flechas, Inicio y Fin recorren las opciones con vuelta en los extremos; al abrir el foco queda en la primera", async () => {
    const { user } = renderButton();
    await user.click(screen.getByRole("button", { name: "Exportar CBOM" }));
    const [first, second] = screen.getAllByRole("menuitem");

    expect(first).toHaveFocus();
    await user.keyboard("{ArrowDown}");
    expect(second).toHaveFocus();
    await user.keyboard("{ArrowDown}");
    expect(first).toHaveFocus();
    await user.keyboard("{ArrowUp}");
    expect(second).toHaveFocus();
    await user.keyboard("{Home}");
    expect(first).toHaveFocus();
    await user.keyboard("{End}");
    expect(second).toHaveFocus();
  });

  it.each([
    ["ArrowDown", 0],
    ["ArrowUp", 1],
  ])("TS-L5: %s en el botón abre el menú y enfoca la primera o la última opción", async (key, index) => {
    const { user } = renderButton();
    const button = screen.getByRole("button", { name: "Exportar CBOM" });
    button.focus();

    await user.keyboard(`{${key}}`);

    expect(screen.getByRole("menu")).toBeInTheDocument();
    expect(button).toHaveAttribute("aria-expanded", "true");
    expect(screen.getAllByRole("menuitem")[index]).toHaveFocus();
  });

  it("Tab y el clic fuera cierran el menú", async () => {
    const { user } = renderButton();
    await user.click(screen.getByRole("button", { name: "Exportar CBOM" }));
    await user.tab();
    expect(screen.queryByRole("menu")).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Exportar CBOM" }));
    expect(screen.getByRole("menu")).toBeInTheDocument();
    await user.click(document.body);
    expect(screen.queryByRole("menu")).not.toBeInTheDocument();
  });

  it("elegir una opción cierra el menú y, al terminar la descarga, el foco vuelve al botón", async () => {
    const { user } = renderButton();
    await user.click(screen.getByRole("button", { name: "Exportar CBOM" }));
    await user.click(screen.getByRole("menuitem", { name: JSON_ITEM }));

    await waitFor(() => {
      expect(clicked).toHaveLength(1);
    });
    expect(screen.queryByRole("menu")).not.toBeInTheDocument();
    await waitFor(() => {
      expect(screen.getByRole("button", { name: "Exportar CBOM" })).toHaveFocus();
    });
  });

  it("JSON pide format=json y CycloneDX pide format=cyclonedx", async () => {
    const mock = mockApi({ "GET /crypto/cbom": (call) => (new URL(call.url, "http://apex.test").searchParams.get("format") === "cyclonedx" ? CDX : CBOM) });
    const user = userEvent.setup();
    renderWithProviders(<ExportCbomButton />);

    await user.click(screen.getByRole("button", { name: "Exportar CBOM" }));
    await user.click(screen.getByRole("menuitem", { name: JSON_ITEM }));
    await waitFor(() => {
      expect(clicked).toHaveLength(1);
    });
    await user.click(screen.getByRole("button", { name: "Exportar CBOM" }));
    await user.click(screen.getByRole("menuitem", { name: CDX_ITEM }));
    await waitFor(() => {
      expect(clicked).toHaveLength(2);
    });

    const formats = mock.callsTo("GET /crypto/cbom").map((call) => new URL(call.url, "http://apex.test").searchParams.get("format"));
    expect(formats).toEqual(["json", "cyclonedx"]);
    expect(clicked[1]?.download).toBe("apex-cbom-2026-10-20.cdx.json");
  });

  it("CycloneDX sin nombre del api usa apex-cbom-AAAA-MM-DD.cdx.json", async () => {
    const { user } = renderButton({ status: 200, file: { content: "{}", contentType: "application/vnd.cyclonedx+json" } });

    await user.click(screen.getByRole("button", { name: "Exportar CBOM" }));
    await user.click(screen.getByRole("menuitem", { name: CDX_ITEM }));

    await waitFor(() => {
      expect(clicked).toHaveLength(1);
    });
    expect(clicked[0]?.download).toMatch(/^apex-cbom-\d{4}-\d{2}-\d{2}\.cdx\.json$/);
  });

  it("solo acepta el tipo de la opción elegida: un HTML o el tipo de la otra opción no se descarga", async () => {
    const html = renderButton({ status: 200, file: { content: "<html></html>", contentType: "text/html" } });
    await html.user.click(screen.getByRole("button", { name: "Exportar CBOM" }));
    await html.user.click(screen.getByRole("menuitem", { name: CDX_ITEM }));
    expect(await screen.findByRole("alert")).toBeInTheDocument();
    expect(clicked).toHaveLength(0);
    cleanup();

    const crossed = renderButton({ status: 200, file: { content: "{}", contentType: "application/json" } });
    await crossed.user.click(screen.getByRole("button", { name: "Exportar CBOM" }));
    await crossed.user.click(screen.getByRole("menuitem", { name: CDX_ITEM }));
    expect(await screen.findByRole("alert")).toBeInTheDocument();
    expect(clicked).toHaveLength(0);
  });

  it("no tiene violaciones de accesibilidad con el menú abierto", async () => {
    const { user, container } = renderButton();
    await user.click(screen.getByRole("button", { name: "Exportar CBOM" }));

    expect(await axe(container)).toHaveNoViolations();
  });
});
