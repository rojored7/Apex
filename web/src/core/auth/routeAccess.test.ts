// US-053 T1, L-5 y S2-D23: acceso por ruta con la matriz de US-040, inicio por rol sin
// literales de rol y `next` sin redirecciones abiertas.
import { ENABLED_FEATURES } from "../../config/features";
import { childRoute, fullPathOf, ROUTE_TABLE, type RouteDef } from "../../config/routeTable";
import { REFERENCE_ROUTES } from "../../config/routes.reference";
import { ROLES, can, type Role } from "./permissions";
import type { Feature } from "../../config/features";
import { canAccess, canAccessRoute, findRoute, homeFor, isPageAvailable, safeNext } from "./routeAccess";

const concrete = (path: string): string => path.replace(":id", "42").replace(":token", "abc123");

describe("findRoute", () => {
  it("encuentra la definición por ruta concreta, con parámetros y sin query ni barra final", () => {
    // S3-F1 (E14): en la ruta de la ficha responde su hija índice ("Datos"), con el acceso del padre.
    expect(findRoute("/socios/42")).toMatchObject({ path: "", parent: "/socios/:id", access: "members.view" });
    expect(findRoute("/socios/42/editar")?.path).toBe("/socios/:id/editar");
    expect(findRoute("/socios/nuevo")?.path).toBe("/socios/nuevo");
    expect(findRoute("/clases?dia=hoy")?.path).toBe("/clases");
    expect(findRoute("/clases/asistencia")?.path).toBe("/clases/asistencia");
    expect(findRoute("/planes/")?.path).toBe("/planes");
    expect(findRoute("/no-existe")).toBeNull();
    expect(findRoute("/hoy")).toBeNull();
  });
});

describe("canAccess", () => {
  it("public siempre; session con cualquier rol; una acción según la matriz", () => {
    expect(canAccess(null, "public")).toBe(true);
    expect(canAccess(null, "session")).toBe(false);
    for (const role of ROLES) expect(canAccess(role, "session")).toBe(true);
    expect(canAccess("coach", "plans.view")).toBe(false);
    expect(canAccess("admin", "plans.view")).toBe(true);
  });
});

describe("canAccessRoute", () => {
  // S3-F1 (E14): la hija índice de la ficha se abre en la ruta de su padre.
  const cases = ROLES.flatMap((role) => REFERENCE_ROUTES.map((route) => [role, fullPathOf(route), route.access] as const));

  it.each(cases)("%s en %s sigue la matriz (%s)", (role, path, access) => {
    const expected = access === "public" || access === "session" ? true : can(role, access);
    expect(canAccessRoute(role, concrete(path))).toBe(expected);
  });

  it("el coach no entra a /planes ni a /sistema/*; el admin sí", () => {
    for (const path of ["/planes", "/sistema/usuarios", "/sistema/auditoria", "/sistema/llaves", "/sistema/configuracion"]) {
      expect(canAccessRoute("coach", path)).toBe(false);
      expect(canAccessRoute("admin", path)).toBe(true);
    }
  });

  it("member solo entra a /mi/* y a las públicas", () => {
    expect(canAccessRoute("member", "/mi")).toBe(true);
    expect(canAccessRoute("member", "/mi/pagos")).toBe(true);
    expect(canAccessRoute("member", "/socios")).toBe(false);
    expect(canAccessRoute("member", "/")).toBe(false);
    expect(canAccessRoute("admin", "/mi")).toBe(false);
  });

  it("sin rol solo las públicas; una ruta desconocida nunca", () => {
    expect(canAccessRoute(null, "/login")).toBe(true);
    expect(canAccessRoute(null, "/tv")).toBe(true);
    expect(canAccessRoute(null, "/socios")).toBe(false);
    expect(canAccessRoute(null, "/cambiar-clave")).toBe(false);
    expect(canAccessRoute("admin", "/no-existe")).toBe(false);
  });
});

describe("homeFor", () => {
  it.each<[Role | null, string]>([
    ["admin", "/"],
    ["coach", "/"],
    ["member", "/mi"],
    [null, "/login"],
  ])("%s va a %s", (role, home) => {
    expect(homeFor(role)).toBe(home);
  });
});

describe("safeNext", () => {
  it("acepta una ruta interna permitida, con query y hash", () => {
    expect(safeNext("/socios", "coach")).toBe("/socios");
    expect(safeNext("/socios?status=deleted&limit=50", "admin")).toBe("/socios?status=deleted&limit=50");
    expect(safeNext("/socios/42#historial", "coach")).toBe("/socios/42#historial");
  });

  it.each([
    "//evil.com",
    "//evil.com/socios",
    "/\\evil.com",
    "\\\\evil.com",
    "/\t/evil.com",
    "/socios\n",
    "/\u0000socios",
    "https://x",
    "https://evil.com/socios",
    "javascript:alert(1)",
    "socios",
    "",
    "/%2F%2Fevil.com",
  ])("rechaza %j", (next) => {
    expect(safeNext(next, "admin")).toBeNull();
  });

  it("rechaza una ruta de otro rol y una pública", () => {
    expect(safeNext("/planes", "coach")).toBeNull();
    expect(safeNext("/sistema/usuarios", "coach")).toBeNull();
    expect(safeNext("/mi", "admin")).toBeNull();
    expect(safeNext("/socios", "member")).toBeNull();
    expect(safeNext("/login", "admin")).toBeNull();
    expect(safeNext("/tv", "admin")).toBeNull();
  });

  it("sin valor o sin rol devuelve null", () => {
    expect(safeNext(null, "admin")).toBeNull();
    expect(safeNext(undefined, "admin")).toBeNull();
    expect(safeNext("/socios", null)).toBeNull();
    expect(safeNext(`/${"a".repeat(3000)}`, "admin")).toBeNull();
  });
});

describe("findRoute con rutas hijas (S3-F3, E3 y E14)", () => {
  const FICHA: RouteDef = { path: "/socios/:id", title: "Ficha del socio", feature: "members", access: "members.view", layout: "panel" };
  const EDITAR: RouteDef = { path: "/socios/:id/editar", title: "Editar socio", feature: "members", access: "members.update", layout: "panel" };
  const DATOS = childRoute(FICHA, "", "Datos");
  const MEMBRESIAS = childRoute(FICHA, "/socios/:id/membresias", "Membresías del socio", { access: "memberships.view" });
  const PAGOS = childRoute(FICHA, "/socios/:id/pagos", "Pagos del socio");
  // El padre va primero a propósito: la hija (más específica) gana aunque esté después.
  const TABLE: readonly RouteDef[] = [FICHA, EDITAR, DATOS, MEMBRESIAS, PAGOS];

  it("resuelve la hija nombrada y la hija índice antes que el padre", () => {
    expect(findRoute("/socios/42/membresias", TABLE)).toBe(MEMBRESIAS);
    expect(findRoute("/socios/42", TABLE)).toBe(DATOS);
    expect(findRoute("/socios/42?tab=1", TABLE)).toBe(DATOS);
  });

  it("la hija que no declara acceso hereda el del padre; la que lo declara usa el suyo", () => {
    expect(findRoute("/socios/42/pagos", TABLE)?.access).toBe("members.view");
    expect(findRoute("/socios/42/membresias", TABLE)?.access).toBe("memberships.view");
  });

  it("una ruta estática hermana sigue ganando a una dinámica y una ruta desconocida da null", () => {
    expect(findRoute("/socios/42/editar", TABLE)).toBe(EDITAR);
    expect(findRoute("/socios/42/otra", TABLE)).toBeNull();
  });

  it("sin tabla usa ROUTE_TABLE", () => {
    expect(findRoute("/membresias/vender")?.path).toBe("/membresias/vender");
  });
});

describe("revisión S3-F3 (HIGH 1): una estática raíz gana a la hija índice dinámica", () => {
  const FICHA: RouteDef = { path: "/socios/:id", title: "Ficha del socio", feature: "members", access: "members.view", layout: "panel" };
  const NUEVO: RouteDef = { path: "/socios/nuevo", title: "Nuevo socio", feature: "members", access: "members.create", layout: "panel" };
  const DATOS = childRoute(FICHA, "", "Datos");

  it("/socios/nuevo resuelve la raíz estática aunque exista la hija índice de /socios/:id", () => {
    expect(findRoute("/socios/nuevo", [FICHA, DATOS, NUEVO])).toBe(NUEVO);
    expect(findRoute("/socios/42", [FICHA, DATOS, NUEVO])).toBe(DATOS);
  });
});

// S3-F7 (S3-D65): la ficha deshabilita una pestaña cuya ruta hija no abre una página para el rol.
describe("isPageAvailable", () => {
  const page = async () => Promise.resolve({ default: () => null });
  const FICHA: RouteDef = { path: "/socios/:id", title: "Ficha", feature: "members", access: "members.view", layout: "panel", load: page };
  const MEMBRESIAS = childRoute(FICHA, "/socios/:id/membresias", "Membresías", { feature: "memberships", access: "memberships.view", load: page });
  const PAGOS = childRoute(FICHA, "/socios/:id/pagos", "Pagos", { feature: "payments", access: "payments.view", load: page });
  const SIN_PAGINA = childRoute(FICHA, "/socios/:id/historial", "Historial", { access: "audit.view" });
  const TABLE: readonly RouteDef[] = [FICHA, MEMBRESIAS, PAGOS, SIN_PAGINA];
  const ALL = new Set<Feature>(["members", "memberships", "payments"]);

  it("con la ruta registrada y el acceso del rol, sí", () => {
    expect(isPageAvailable("admin", "/socios/42/membresias", TABLE, ALL)).toBe(true);
    expect(isPageAvailable("coach", "/socios/42/pagos", TABLE, ALL)).toBe(true);
    expect(isPageAvailable("admin", "/socios/42", TABLE, ALL)).toBe(true);
  });

  it("sin página, con la feature de la hija o la del padre deshabilitada, o con un rol sin acceso, no", () => {
    expect(isPageAvailable("admin", "/socios/42/historial", TABLE, ALL)).toBe(false);
    expect(isPageAvailable("admin", "/socios/42/pagos", TABLE, new Set<Feature>(["members", "memberships"]))).toBe(false);
    expect(isPageAvailable("admin", "/socios/42/membresias", TABLE, new Set<Feature>(["memberships", "payments"]))).toBe(false);
    expect(isPageAvailable("member", "/socios/42/pagos", TABLE, ALL)).toBe(false);
    expect(isPageAvailable(null, "/socios/42/pagos", TABLE, ALL)).toBe(false);
    expect(isPageAvailable("admin", "/no-existe", TABLE, ALL)).toBe(false);
  });

  it("una hija cuyo padre no tiene página no está disponible", () => {
    const sinPadre: RouteDef = { path: "/socios/:id", title: "Ficha", feature: "members", access: "members.view", layout: "panel" };
    const hija = childRoute(sinPadre, "/socios/:id/pagos", "Pagos", { feature: "payments", access: "payments.view", load: page });

    expect(isPageAvailable("admin", "/socios/42/pagos", [sinPadre, hija], ALL)).toBe(false);
  });

  it("con la tabla real: Membresías y Pagos de la ficha están disponibles para admin y coach", () => {
    for (const role of ["admin", "coach"] as const) {
      expect(isPageAvailable(role, "/socios/42/membresias")).toBe(true);
      expect(isPageAvailable(role, "/socios/42/pagos")).toBe(true);
    }
  });

  // S9-F1 (US-184): Atleta es una hija de la ficha de la feature athletes (athletes.view: admin y coach), con página.
  it("con la tabla real: Atleta de la ficha está disponible para admin y coach y no para el socio ni sin sesión", () => {
    expect(isPageAvailable("admin", "/socios/42/atleta")).toBe(true);
    expect(isPageAvailable("coach", "/socios/42/atleta")).toBe(true);
    expect(isPageAvailable("member", "/socios/42/atleta")).toBe(false);
    expect(isPageAvailable(null, "/socios/42/atleta")).toBe(false);
  });

  it("S9-F1: sin la feature athletes la pestaña Atleta no abre página", () => {
    const sinAtletas = new Set<Feature>([...ENABLED_FEATURES].filter((f) => f !== "athletes"));

    expect(isPageAvailable("admin", "/socios/42/atleta", ROUTE_TABLE, sinAtletas)).toBe(false);
  });
});

// S10-F1 (US-186, US-187, US-188): el portal se habilita; solo el socio abre /mi y /mi/pagos y solo ellas tienen página.
describe("portal del socio (S10-F1)", () => {
  it("el socio abre las páginas de Inicio y Pagos; el admin, el coach y sin sesión no", () => {
    for (const path of ["/mi", "/mi/pagos"]) {
      expect(isPageAvailable("member", path), path).toBe(true);
      for (const role of ["admin", "coach", null] as const) {
        expect(isPageAvailable(role, path), `${String(role)} ${path}`).toBe(false);
        expect(canAccessRoute(role, path), `${String(role)} ${path}`).toBe(false);
      }
    }
  });

  it("la ruta de F5 sigue sin página aunque el socio pueda entrar a su zona; /mi/datos (F4) ya la tiene", () => {
    expect(canAccessRoute("member", "/mi/avisos")).toBe(true);
    expect(isPageAvailable("member", "/mi/avisos")).toBe(false);
    expect(canAccessRoute("member", "/mi/datos")).toBe(true);
    expect(isPageAvailable("member", "/mi/datos")).toBe(true);
  });

  it("sin la feature portal ninguna ruta del portal abre página", () => {
    const sinPortal = new Set<Feature>([...ENABLED_FEATURES].filter((f) => f !== "portal"));

    expect(isPageAvailable("member", "/mi", ROUTE_TABLE, sinPortal)).toBe(false);
    expect(isPageAvailable("member", "/mi/pagos", ROUTE_TABLE, sinPortal)).toBe(false);
  });

  it("homeFor del socio es /mi y safeNext acepta /mi/pagos con ?year= para el socio y nunca para el personal", () => {
    expect(homeFor("member")).toBe("/mi");
    expect(safeNext("/mi/pagos?year=2025", "member")).toBe("/mi/pagos?year=2025");
    expect(safeNext("/mi/pagos", "coach")).toBeNull();
  });
});
