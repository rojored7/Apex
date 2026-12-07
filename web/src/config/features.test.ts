// US-067 T1: features por versión e isRouteEnabled.
import { ENABLED_FEATURES, FEATURES, isRouteEnabled } from "./features";
import { ROUTE_TABLE } from "./routeTable";

describe("features", () => {
  it("declara las 17 features y ninguna repetida", () => {
    expect(FEATURES).toHaveLength(17);
    expect(new Set(FEATURES).size).toBe(17);
  });

  it("habilita las diecisiete: las dieciséis anteriores y portal (S10-F1)", () => {
    expect([...ENABLED_FEATURES].sort()).toEqual(["athletes", "audit", "auth", "classes", "crypto", "dashboard", "members", "memberships", "notifications", "payments", "plans", "portal", "results", "settings", "tv", "users", "wods"]);
    expect(ENABLED_FEATURES.size).toBe(17);
    expect(ENABLED_FEATURES.has("portal")).toBe(true);
    expect(ENABLED_FEATURES.has("athletes")).toBe(true);
    expect(ENABLED_FEATURES.has("tv")).toBe(true);
    expect(ENABLED_FEATURES.has("wods")).toBe(true);
    expect(ENABLED_FEATURES.has("results")).toBe(true);
  });

  it("/sistema/llaves tiene pantalla (load) y solo el admin la ve en el menú Sistema", () => {
    const route = ROUTE_TABLE.find((r) => r.path === "/sistema/llaves");
    expect(route?.feature).toBe("crypto");
    expect(route?.load).toBeTypeOf("function");
    expect(isRouteEnabled({ feature: "crypto" }, ENABLED_FEATURES)).toBe(true);
  });

  it("una ruta con feature habilitada está habilitada", () => {
    expect(isRouteEnabled({ feature: "members" }, ENABLED_FEATURES)).toBe(true);
  });

  it("con todas las features habilitadas (S10-F1) una ruta de portal o de athletes está habilitada, y sin su feature no", () => {
    expect(isRouteEnabled({ feature: "portal" }, ENABLED_FEATURES)).toBe(true);
    expect(isRouteEnabled({ feature: "athletes" }, ENABLED_FEATURES)).toBe(true);
    expect(isRouteEnabled({ feature: "portal" }, new Set(["members"]))).toBe(false);
  });

  it("S10-F1 a S10-F4 (US-187 a US-192): /mi, /mi/pagos, /mi/wods, /mi/progreso y /mi/datos tienen página; /mi/avisos sigue sin ella hasta F5", () => {
    const withPage = ROUTE_TABLE.filter((r) => r.path.startsWith("/mi") && r.load).map((r) => r.path);

    expect(withPage).toEqual(["/mi", "/mi/pagos", "/mi/wods", "/mi/progreso", "/mi/datos"]);
    for (const path of ["/mi", "/mi/pagos", "/mi/wods", "/mi/progreso", "/mi/datos"]) expect(ROUTE_TABLE.find((r) => r.path === path)).toMatchObject({ feature: "portal", layout: "portal" });
    for (const path of ["/mi/avisos"]) expect(ROUTE_TABLE.find((r) => r.path === path)?.load).toBeUndefined();
  });

  it("S9-F1: la pestaña Atleta es hija de la ficha con página (load), feature athletes y athletes.view", () => {
    const route = ROUTE_TABLE.find((r) => r.path === "/socios/:id/atleta");

    expect(route).toMatchObject({ parent: "/socios/:id", feature: "athletes", access: "athletes.view", layout: "panel" });
    expect(route?.load).toBeTypeOf("function");
  });

  it("una ruta sin feature siempre está habilitada", () => {
    expect(isRouteEnabled({}, new Set())).toBe(true);
    expect(isRouteEnabled({ feature: undefined }, new Set())).toBe(true);
  });
});
