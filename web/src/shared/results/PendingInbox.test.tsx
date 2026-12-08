// S10-F6 · US-190 (front): la bandeja «Por validar (n)» del WOD y de la tablet de resultados.
// - WodPendingInbox: GET /wods/{id}/results?status=pending (paginada en el servidor). PendingInbox: la lista y sus acciones.
// - Por fila: «Validar» (POST /results/{id}/validate), «Corregir» (PUT /results con `supersedes_id`: crea un resultado validado que
//   reemplaza al pendiente) y «Descartar» (ConfirmModal con motivo de la lista cerrada, POST /results/{id}/reject).
// - En el quiosco solo «Reemplazar»: el quiosco no gana rutas (S10-D32, ROUTES.md).
// - 403 `forbidden` (un coach no valida su propio resultado) y los 409 se explican; el vacío dice «Nada por validar».
import { QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { axe } from "vitest-axe";
import { SessionRoleProvider } from "../../core/auth";
import { apiError } from "../../test/memberDetail";
import { resultRow, resultsPage, type ResultRowFixture } from "../../test/wods";
import { mockApi, testQueryClient, type MockHandler } from "../../test/server";
import { signInAs, signOutForTests } from "../../test/session";
import type { WodResultRowView } from "../data/results";
import { PendingInbox, WodPendingInbox } from "./PendingInbox";

const WOD = { id: "f2f2f2f2-0000-4000-8000-0000000000aa", score_type: "time", time_cap_s: 1200, movements: [] } as const;
const LIST = `GET /wods/${WOD.id}/results`;
const ANA = "c1c1c1c1-0000-4000-8000-000000000011";
const LUIS = "c1c1c1c1-0000-4000-8000-000000000022";

const pendingRow = (id: string, first: string, overrides: Partial<ResultRowFixture> = {}): ResultRowFixture =>
  resultRow(id, first, { status: "pending", source: "portal", seconds: 702, recorded_by_name: `${first} B. (portal)`, ...overrides });
const ROWS = [pendingRow(ANA, "Ana"), pendingRow(LUIS, "Luis", { seconds: 800 })];

function renderWod(handlers: Record<string, MockHandler> = {}, size: "md" | "lg" = "md") {
  const mock = mockApi({ [LIST]: resultsPage(ROWS), ...handlers });
  const view = render(
    <QueryClientProvider client={testQueryClient()}>
      <SessionRoleProvider>
        <WodPendingInbox wod={WOD} size={size} />
      </SessionRoleProvider>
    </QueryClientProvider>,
  );
  return { mock, user: userEvent.setup(), ...view };
}

const rowOf = async (name: string) => within(await screen.findByRole("list", { name: "Resultados por validar" })).getByRole("listitem", { name: new RegExp(name) });

beforeEach(() => {
  signInAs("admin");
});

afterEach(() => {
  cleanup();
  signOutForTests();
  vi.unstubAllGlobals();
});

describe("WodPendingInbox · la lista", () => {
  it("pide solo los pendientes, paginados en el servidor, y titula «Por validar (n)» con texto", async () => {
    const { mock } = renderWod();

    expect(await screen.findByRole("heading", { level: 2, name: "Por validar (2)" })).toBeInTheDocument();
    const url = new URL(mock.callsTo(LIST)[0]?.url ?? "", "http://apex.test");
    expect(url.searchParams.get("status")).toBe("pending");
    expect(url.searchParams.get("limit")).toBe("50");
    expect(url.searchParams.get("offset")).toBe("0");
    expect(url.searchParams.has("include_superseded")).toBe(false);
  });

  it("cada fila dice quién, la marca, el nivel y que la envió el socio desde el portal", async () => {
    renderWod();
    const ana = await rowOf("Ana");

    expect(within(ana).getByText("11:42")).toBeInTheDocument();
    expect(within(ana).getByText("RX")).toBeInTheDocument();
    expect(within(ana).getByText("enviado por el socio")).toBeInTheDocument();
    for (const name of ["Validar", "Corregir", "Descartar"]) expect(within(ana).getByRole("button", { name })).toBeEnabled();
    expect(within(ana).queryByRole("button", { name: "Reemplazar" })).not.toBeInTheDocument();
  });

  it("sin pendientes dice «Nada por validar»", async () => {
    renderWod({ [LIST]: resultsPage([]) });

    expect(await screen.findByRole("heading", { level: 2, name: "Por validar (0)" })).toBeInTheDocument();
    expect(screen.getByText("Nada por validar")).toBeInTheDocument();
  });

  it("carga con un aviso de estado y un fallo ofrece «Reintentar»", async () => {
    const { mock, user } = renderWod({ [LIST]: apiError(500, "internal_error") });

    expect(await screen.findByRole("alert")).toHaveTextContent("No pudimos cargar los resultados");
    await user.click(screen.getByRole("button", { name: "Reintentar" }));

    await waitFor(() => {
      expect(mock.callsTo(LIST).length).toBeGreaterThanOrEqual(2);
    });
  });

  it("con size lg los botones son los de 56 px de la tablet", async () => {
    renderWod({}, "lg");
    const ana = await rowOf("Ana");

    for (const name of ["Validar", "Corregir", "Descartar"]) expect(within(ana).getByRole("button", { name })).toHaveClass("lg");
  });

  it("no tiene violaciones de accesibilidad", async () => {
    const { container } = renderWod();
    await rowOf("Ana");

    expect(await axe(container)).toHaveNoViolations();
  });
});

describe("WodPendingInbox · Validar", () => {
  it("un POST, avisa y relee la lista (la fila validada sale)", async () => {
    let validated = false;
    const { mock, user } = renderWod({
      [LIST]: () => resultsPage(validated ? [ROWS[1] as ResultRowFixture] : ROWS),
      [`POST /results/${ANA}/validate`]: () => {
        validated = true;
        return { status: 200, body: { id: ANA, status: "validated" } };
      },
    });
    await user.click(within(await rowOf("Ana")).getByRole("button", { name: "Validar" }));

    expect(await screen.findByRole("status")).toHaveTextContent("Resultado de Ana Ríos validado.");
    expect(mock.callsTo(`POST /results/${ANA}/validate`)).toHaveLength(1);
    expect(await screen.findByRole("heading", { level: 2, name: "Por validar (1)" })).toBeInTheDocument();
    expect(screen.queryByRole("listitem", { name: /Ana/ })).not.toBeInTheDocument();
  });

  it("doble clic: un solo POST", async () => {
    const { mock, user } = renderWod({ [`POST /results/${ANA}/validate`]: () => new Promise(() => undefined) as never });
    const button = within(await rowOf("Ana")).getByRole("button", { name: "Validar" });

    await user.dblClick(button);

    expect(mock.callsTo(`POST /results/${ANA}/validate`)).toHaveLength(1);
  });

  it("mientras una fila valida, las acciones de las demás quedan deshabilitadas", async () => {
    const { user } = renderWod({ [`POST /results/${ANA}/validate`]: () => new Promise(() => undefined) as never });
    await user.click(within(await rowOf("Ana")).getByRole("button", { name: "Validar" }));

    const luis = await rowOf("Luis");
    for (const name of ["Validar", "Corregir", "Descartar"]) expect(within(luis).getByRole("button", { name })).toBeDisabled();
  });

  it("403 forbidden: explica que no se valida el resultado propio", async () => {
    const { user } = renderWod({ [`POST /results/${ANA}/validate`]: apiError(403, "forbidden") });
    await user.click(within(await rowOf("Ana")).getByRole("button", { name: "Validar" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("No puedes validar ni descartar tu propio resultado. Pídele a otra persona del equipo que lo haga.");
  });

  it("409 result_not_pending: dice que ya no estaba por validar y relee la lista", async () => {
    const { mock, user } = renderWod({ [`POST /results/${ANA}/validate`]: apiError(409, "result_not_pending") });
    await user.click(within(await rowOf("Ana")).getByRole("button", { name: "Validar" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Este resultado ya no está por validar. Actualizamos la lista.");
    await waitFor(() => {
      expect(mock.callsTo(LIST).length).toBeGreaterThanOrEqual(2);
    });
  });

  it("404 y 429 se explican", async () => {
    const { user } = renderWod({ [`POST /results/${ANA}/validate`]: apiError(429, "rate_limited", {}, { "Retry-After": "20" }) });
    await user.click(within(await rowOf("Ana")).getByRole("button", { name: "Validar" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Espera 20 segundos");
  });
});

describe("WodPendingInbox · Descartar", () => {
  it("abre un modal con la lista cerrada de motivos y no deja confirmar sin elegir", async () => {
    const { user } = renderWod();
    await user.click(within(await rowOf("Ana")).getByRole("button", { name: "Descartar" }));

    const dialog = screen.getByRole("dialog", { name: "¿Descartar este envío?" });
    expect(dialog).toHaveAccessibleDescription(/Ana Ríos/);
    const select = within(dialog).getByRole("combobox", { name: /Motivo/ });
    expect(Array.from((select as HTMLSelectElement).options).map((option) => option.value)).toEqual(["", "marca_incorrecta", "no_asistio", "duplicado", "otro"]);
    expect(within(dialog).queryByRole("textbox")).not.toBeInTheDocument();
    expect(within(dialog).getByRole("button", { name: "Descartar envío" })).toBeDisabled();
  });

  it("con el motivo elegido manda el valor de la lista al api y relee", async () => {
    const { mock, user } = renderWod({ [`POST /results/${ANA}/reject`]: { status: 200, body: { id: ANA } } });
    await user.click(within(await rowOf("Ana")).getByRole("button", { name: "Descartar" }));
    const dialog = screen.getByRole("dialog", { name: "¿Descartar este envío?" });

    await user.selectOptions(within(dialog).getByRole("combobox", { name: /Motivo/ }), "marca_incorrecta");
    await user.click(within(dialog).getByRole("button", { name: "Descartar envío" }));

    await waitFor(() => {
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    });
    expect(mock.callsTo(`POST /results/${ANA}/reject`)).toHaveLength(1);
    expect(mock.callsTo(`POST /results/${ANA}/reject`)[0]?.body).toEqual({ reason: "marca_incorrecta" });
    expect(await screen.findByRole("status")).toHaveTextContent("Envío de Ana Ríos descartado.");
    await waitFor(() => {
      expect(mock.callsTo(LIST).length).toBeGreaterThanOrEqual(2);
    });
  });

  it("403 forbidden se queda dentro del modal, explicado", async () => {
    const { user } = renderWod({ [`POST /results/${ANA}/reject`]: apiError(403, "forbidden") });
    await user.click(within(await rowOf("Ana")).getByRole("button", { name: "Descartar" }));
    const dialog = screen.getByRole("dialog");
    await user.selectOptions(within(dialog).getByRole("combobox", { name: /Motivo/ }), "otro");
    await user.click(within(dialog).getByRole("button", { name: "Descartar envío" }));

    expect(await within(dialog).findByRole("alert")).toHaveTextContent("No puedes validar ni descartar tu propio resultado");
  });

  it("409 result_not_rejectable se explica dentro del modal", async () => {
    const { user } = renderWod({ [`POST /results/${ANA}/reject`]: apiError(409, "result_not_rejectable") });
    await user.click(within(await rowOf("Ana")).getByRole("button", { name: "Descartar" }));
    const dialog = screen.getByRole("dialog");
    await user.selectOptions(within(dialog).getByRole("combobox", { name: /Motivo/ }), "duplicado");
    await user.click(within(dialog).getByRole("button", { name: "Descartar envío" }));

    expect(await within(dialog).findByRole("alert")).toHaveTextContent("Este envío ya no se puede descartar. Cierra este aviso y actualiza la lista.");
  });
});

describe("WodPendingInbox · Corregir", () => {
  it("abre la marca del socio prellenada; guardar hace PUT /results con supersedes_id y relee", async () => {
    const { mock, user } = renderWod({ "PUT /results": { status: 201, body: { id: "nuevo", status: "validated" } } });
    await user.click(within(await rowOf("Ana")).getByRole("button", { name: "Corregir" }));

    const form = screen.getByRole("form", { name: "Corregir el resultado de Ana Ríos" });
    const time = within(form).getByLabelText("Tiempo (mm:ss)");
    expect(time).toHaveValue("11:42");
    await user.clear(time);
    await user.type(time, "11:30");
    await user.click(within(form).getByRole("button", { name: "Guardar corrección" }));

    await waitFor(() => {
      expect(screen.queryByRole("form", { name: /Corregir/ })).not.toBeInTheDocument();
    });
    const [put] = mock.callsTo("PUT /results");
    expect(put?.body).toMatchObject({ wod_id: WOD.id, member_id: ROWS[0]?.member_id, level: "rx", seconds: 690, capped: false, supersedes_id: ANA });
    expect(put?.body).not.toHaveProperty("session_id");
    await waitFor(() => {
      expect(mock.callsTo(LIST).length).toBeGreaterThanOrEqual(2);
    });
  });

  it("prellena lo escalado del envío (chips activos) y lo conserva al guardar (V7, TS-M2)", async () => {
    const MOV = "m0m0m0m0-0000-4000-8000-000000000001";
    const wod = { ...WOD, movements: [{ movement_id: MOV, movement_name: "Pull-up" }] };
    const mock = mockApi({ [LIST]: resultsPage([pendingRow(ANA, "Ana", { level: "scaled", scaled_movement_ids: [MOV] })]), "PUT /results": { status: 201, body: { id: "nuevo" } } });
    render(
      <QueryClientProvider client={testQueryClient()}>
        <SessionRoleProvider>
          <WodPendingInbox wod={wod} size="md" />
        </SessionRoleProvider>
      </QueryClientProvider>,
    );
    const user = userEvent.setup();
    await user.click(within(await rowOf("Ana")).getByRole("button", { name: "Corregir" }));
    const form = screen.getByRole("form", { name: "Corregir el resultado de Ana Ríos" });
    expect(within(form).getByRole("radio", { name: "Escalado" })).toBeChecked();
    expect(within(form).getByRole("button", { name: "Pull-up" })).toHaveAttribute("aria-pressed", "true");
    await user.click(within(form).getByRole("button", { name: "Guardar corrección" }));

    await waitFor(() => {
      expect(mock.callsTo("PUT /results")).toHaveLength(1);
    });
    expect(mock.callsTo("PUT /results")[0]?.body).toMatchObject({ level: "scaled", scaled_movement_ids: [MOV], supersedes_id: ANA });
  });

  it("conserva la clase del envío cuando la trae", async () => {
    const SESSION = "5e5e5e5e-0000-4000-8000-000000000001";
    const { mock, user } = renderWod({ [LIST]: resultsPage([pendingRow(ANA, "Ana", { session_id: SESSION })]), "PUT /results": { status: 201, body: { id: "nuevo" } } });
    await user.click(within(await rowOf("Ana")).getByRole("button", { name: "Corregir" }));
    await user.click(screen.getByRole("button", { name: "Guardar corrección" }));

    await waitFor(() => {
      expect(mock.callsTo("PUT /results")).toHaveLength(1);
    });
    expect(mock.callsTo("PUT /results")[0]?.body).toMatchObject({ session_id: SESSION });
  });

  it("409 invalid_supersedes: el resultado cambió, se explica dentro del formulario", async () => {
    const { mock, user } = renderWod({ "PUT /results": apiError(409, "invalid_supersedes") });
    await user.click(within(await rowOf("Ana")).getByRole("button", { name: "Corregir" }));
    await user.click(screen.getByRole("button", { name: "Guardar corrección" }));

    expect(await within(screen.getByRole("form", { name: /Corregir/ })).findByRole("alert")).toHaveTextContent("El resultado cambió mientras lo editabas");
    await waitFor(() => {
      expect(mock.callsTo(LIST).length).toBeGreaterThanOrEqual(2);
    });
  });
});

describe("PendingInbox · quiosco", () => {
  const view = (row: ResultRowFixture): WodResultRowView => ({ ...row });

  it("en el quiosco solo ofrece «Reemplazar»: ni Validar, ni Corregir, ni Descartar", async () => {
    const onReplace = vi.fn();
    const user = userEvent.setup();
    render(
      <QueryClientProvider client={testQueryClient()}>
        <PendingInbox rows={ROWS.map(view)} total={2} wod={WOD} mode="kiosk" size="lg" onReplace={onReplace} />
      </QueryClientProvider>,
    );

    expect(screen.getByRole("heading", { level: 2, name: "Por validar (2)" })).toBeInTheDocument();
    for (const name of ["Validar", "Corregir", "Descartar"]) expect(screen.queryByRole("button", { name })).not.toBeInTheDocument();
    const ana = screen.getByRole("listitem", { name: /Ana/ });
    await user.click(within(ana).getByRole("button", { name: "Reemplazar" }));

    expect(onReplace).toHaveBeenCalledTimes(1);
    expect(onReplace).toHaveBeenCalledWith(expect.objectContaining({ id: ANA, member_id: ROWS[0]?.member_id }));
    expect(within(ana).getByRole("button", { name: "Reemplazar" })).toHaveClass("lg");
  });

  it("vacío dice «Nada por validar»", () => {
    render(
      <QueryClientProvider client={testQueryClient()}>
        <PendingInbox rows={[]} total={0} wod={WOD} mode="kiosk" size="lg" />
      </QueryClientProvider>,
    );

    expect(screen.getByText("Nada por validar")).toBeInTheDocument();
  });
});
