// S10-F2 (S10-D46): invalidatePortalViews relee todo lo que muestra el portal (resumen, WOD de hoy, resultados, pagos) y nada más.
import { QueryClient } from "@tanstack/react-query";
import { invalidatePortalViews, PORTAL_QUERY_KEY } from "./portal";

describe("invalidatePortalViews", () => {
  it("marca como vencidas las consultas del portal y deja las demás", () => {
    const client = new QueryClient();
    client.setQueryData([...PORTAL_QUERY_KEY, "summary"], { first_name: "Laura" });
    client.setQueryData([...PORTAL_QUERY_KEY, "results"], []);
    client.setQueryData(["wods"], []);

    void invalidatePortalViews(client);

    expect(client.getQueryState([...PORTAL_QUERY_KEY, "summary"])?.isInvalidated).toBe(true);
    expect(client.getQueryState([...PORTAL_QUERY_KEY, "results"])?.isInvalidated).toBe(true);
    expect(client.getQueryState(["wods"])?.isInvalidated).toBe(false);
  });
});
