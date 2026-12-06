// US-067 T6 y US-053 T7: el router real (createMemoryRouter) monta cada zona en su layout,
// una ruta deshabilitada da 404 sin descargar su código y no existe /hoy.
import { QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen, within } from "@testing-library/react";
import { Outlet, RouterProvider } from "react-router";
import { ENABLED_FEATURES, type Feature } from "./config/features";
import { childRoute, type RouteDef } from "./config/routeTable";
import { SessionRoleProvider } from "./core/auth/SessionRole";
import { createAppRouter, type AppRouterOptions } from "./routes";
import { mockApi, testQueryClient } from "./test/server";
import { signInAs, signOutForTests } from "./test/session";
import { reloadPage } from "./pages/reload";

vi.mock("./pages/reload", () => ({ reloadPage: vi.fn() }));

function Page({ text }: { text: string }) {
  return <h1>{text}</h1>;
}

const loadSocios = vi.fn(async () => Promise.resolve({ default: () => <Page text="Lista de socios" /> }));
const loadClases = vi.fn(async () => Promise.resolve({ default: () => <Page text="Sesiones" /> }));
const loadMi = vi.fn(async () => Promise.resolve({ default: () => <Page text="Mi inicio" /> }));
const loadCheckin = vi.fn(async () => Promise.resolve({ default: () => <Page text="Lista de llegada" /> }));
const loadTv = vi.fn(async () => Promise.resolve({ default: () => <Page text="Leaderboard" /> }));
const loadLogin = vi.fn(async () => Promise.resolve({ default: () => <Page text="Iniciar sesión" /> }));
// H1: tras un despliegue el chunk viejo da 404 y el import dinámico rechaza.
const loadStale = vi.fn(async () => Promise.reject(new TypeError("Failed to fetch dynamically imported module: /assets/PlansPage-viejo.js")));
function Broken(): never {
  throw new Error("Fallo al pintar");
}
const loadBroken = vi.fn(async () => Promise.resolve({ default: Broken }));

const TABLE: RouteDef[] = [
  { path: "/login", title: "Iniciar sesión", feature: "auth", access: "public", layout: "access", load: loadLogin },
  { path: "/planes", title: "Planes", feature: "plans", access: "plans.view", layout: "panel", load: loadStale },
  { path: "/sistema/usuarios", title: "Usuarios", feature: "users", access: "users.manage", layout: "panel", load: loadBroken },
  { path: "/socios", title: "Socios", feature: "members", access: "members.view", layout: "panel", load: loadSocios },
  { path: "/clases", title: "Clases", feature: "classes", access: "classes.view", layout: "panel", load: loadClases },
  { path: "/clases/:id/checkin", title: "Check-in", feature: "classes", access: "classes.view", layout: "gym", load: loadCheckin },
  { path: "/mi", title: "Inicio", feature: "portal", access: "me.home.view", layout: "portal", load: loadMi },
  { path: "/tv", title: "TV", feature: "tv", access: "public", layout: "tv", load: loadTv },
];

function renderAt(path: string, options: AppRouterOptions = {}) {
  const router = createAppRouter({ table: TABLE, initialEntries: [path], ...options });
  render(
    // S2-F4a: el panel monta "Mi cuenta", que usa TanStack Query (como App).
    <QueryClientProvider client={testQueryClient()}>
      <SessionRoleProvider>
        <RouterProvider router={router} />
      </SessionRoleProvider>
    </QueryClientProvider>,
  );
  return router;
}

const WITH_FUTURE = new Set<Feature>([...ENABLED_FEATURES, "classes", "portal", "tv"]);

beforeEach(() => {
  vi.clearAllMocks();
  sessionStorage.clear();
});

afterEach(() => {
  signOutForTests();
  vi.unstubAllGlobals();
  delete document.documentElement.dataset.theme;
});

describe("router de la app", () => {
  it("/socios carga su página dentro de PanelLayout", async () => {
    signInAs("coach");
    renderAt("/socios");

    const main = await screen.findByRole("main");
    expect(await within(main).findByRole("heading", { name: "Lista de socios" })).toBeInTheDocument();
    expect(screen.getByRole("navigation", { name: "Menú principal" })).toBeInTheDocument();
    expect(screen.getByRole("banner")).toHaveTextContent("coach@apex.test · Coach");
    expect(loadSocios).toHaveBeenCalledTimes(1);
  });

  it("/mi con portal deshabilitada da No encontrada y su import no se ejecuta (S10-F1: portal ya está habilitada por omisión)", async () => {
    signInAs("admin");
    renderAt("/mi", { enabled: new Set<Feature>([...ENABLED_FEATURES].filter((f) => f !== "portal")) });

    expect(await screen.findByRole("heading", { level: 1, name: "No encontrada" })).toBeInTheDocument();
    expect(loadMi).not.toHaveBeenCalled();
  });

  it("/hoy da No encontrada", async () => {
    signInAs("admin");
    renderAt("/hoy");

    expect(await screen.findByRole("heading", { level: 1, name: "No encontrada" })).toBeInTheDocument();
  });

  it("H1: un chunk que ya no existe muestra Algo salió mal con Recargar y recarga sola una vez", async () => {
    signInAs("admin");
    renderAt("/planes");

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("No pudimos abrir esta pantalla");
    expect(screen.getByRole("heading", { level: 1, name: "Algo salió mal" })).toBeInTheDocument();
    const reload = screen.getByRole("button", { name: "Recargar" });
    // El aviso queda dentro del panel: el menú y la barra siguen (errorElement de la zona).
    expect(screen.getByRole("navigation", { name: "Menú principal" })).toBeInTheDocument();
    expect(screen.getAllByRole("main")).toHaveLength(1);
    expect(vi.mocked(reloadPage)).toHaveBeenCalledTimes(1);

    cleanup();
    renderAt("/planes");
    await screen.findByRole("alert");
    expect(vi.mocked(reloadPage)).toHaveBeenCalledTimes(1);

    screen.getByRole("button", { name: "Recargar" }).click();
    expect(vi.mocked(reloadPage)).toHaveBeenCalledTimes(2);
    expect(reload).not.toBeInTheDocument();
  });

  it("H1: un error al pintar muestra el mismo aviso sin recargar solo", async () => {
    // React y React Router informan el error capturado en console.error: aquí es lo esperado.
    const consoleError = vi.spyOn(console, "error").mockImplementation(() => undefined);
    signInAs("admin");
    renderAt("/sistema/usuarios");

    expect(await screen.findByRole("alert")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Recargar" })).toBeInTheDocument();
    expect(screen.queryByText("Fallo al pintar")).not.toBeInTheDocument();
    expect(vi.mocked(reloadPage)).not.toHaveBeenCalled();
    consoleError.mockRestore();
  });

  it("la tablet del box monta GymLayout con el título de la ruta", async () => {
    signInAs("coach");
    // S7-D41: el check-in solo se muestra con la marca del servidor.
    mockApi({ "POST /auth/kiosk": { status: 200, body: { access_token: "access-quiosco", token_type: "bearer", expires_in: 900, kiosk_path: "/clases/7/checkin" } } });
    renderAt("/clases/7/checkin", { enabled: WITH_FUTURE });

    expect(await screen.findByRole("heading", { name: "Lista de llegada" })).toBeInTheDocument();
    expect(within(screen.getByRole("banner")).getByRole("heading", { level: 1, name: "Check-in" })).toBeInTheDocument();
    expect(document.documentElement.dataset.theme).toBe("dark");
  });

  it("el portal monta PortalLayout para el socio", async () => {
    signInAs("member");
    renderAt("/mi", { enabled: WITH_FUTURE });

    expect(await screen.findByRole("heading", { name: "Mi inicio" })).toBeInTheDocument();
    expect(screen.getByRole("navigation", { name: "Menú del portal" })).toBeInTheDocument();
  });

  it("/tv es pública y monta TvLayout", async () => {
    signOutForTests();
    renderAt("/tv", { enabled: WITH_FUTURE });

    expect(await screen.findByRole("heading", { name: "Leaderboard" })).toBeInTheDocument();
    expect(screen.getByTestId("tv-stage")).toBeInTheDocument();
  });
});

describe("rutas hijas en el router (S3-F3, E3)", () => {
  function Ficha() {
    return (
      <>
        <h1>Ficha de Laura</h1>
        <Outlet />
      </>
    );
  }
  const FICHA: RouteDef = {
    path: "/socios/:id",
    title: "Ficha del socio",
    feature: "members",
    access: "members.view",
    layout: "panel",
    load: async () => Promise.resolve({ default: Ficha }),
  };
  const NESTED: RouteDef[] = [
    FICHA,
    childRoute(FICHA, "", "Datos", { load: async () => Promise.resolve({ default: () => <h2>Datos del socio</h2> }) }),
    childRoute(FICHA, "/socios/:id/membresias", "Membresías", { load: async () => Promise.resolve({ default: () => <h2>Membresías del socio</h2> }) }),
    childRoute(FICHA, "/socios/:id/pagos", "Pagos", { access: "plans.view", load: async () => Promise.resolve({ default: () => <h2>Pagos del socio</h2> }) }),
  ];

  it("la ruta del padre pinta su página con la hija índice en el Outlet", async () => {
    signInAs("coach");
    renderAt("/socios/42", { table: NESTED });

    expect(await screen.findByRole("heading", { level: 2, name: "Datos del socio" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 1, name: "Ficha de Laura" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Membresías del socio" })).not.toBeInTheDocument();
  });

  it("una hija nombrada se pinta dentro del padre, sin la índice", async () => {
    signInAs("coach");
    renderAt("/socios/42/membresias", { table: NESTED });

    expect(await screen.findByRole("heading", { level: 2, name: "Membresías del socio" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 1, name: "Ficha de Laura" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Datos del socio" })).not.toBeInTheDocument();
    expect(screen.getByRole("navigation", { name: "Menú principal" })).toBeInTheDocument();
  });

  it("el acceso de la hija manda: el coach en una hija solo para admin ve Sin permiso", async () => {
    signInAs("coach");
    renderAt("/socios/42/pagos", { table: NESTED });

    expect(await screen.findByRole("heading", { level: 1, name: "Sin permiso" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Pagos del socio" })).not.toBeInTheDocument();
  });
});
