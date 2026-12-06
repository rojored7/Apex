// S10-F1 (US-187, US-188; S10-D13) contra el stack de Compose: el portal del socio, Inicio y Pagos.
// - El admin crea un socio ficticio con correo y autorización de datos, le vende un plan con un pago y le abre la cuenta de portal.
// - El socio activa su cuenta con el enlace (otro contexto, sin la sesión del admin), entra y cae en /mi: ve su plan.
// - En /mi/pagos ve el pago, descarga el recibo (PDF) y elige el chip «Todos».
// - Un coach que abre /mi es redirigido a su inicio.
// - axe en Inicio y Pagos, en 390 × 844.
// Si el correo del ensayo está configurado, el api envía el enlace y no lo devuelve (email_sent): la spec lo anota y termina.
// Sin E2E_BASE_URL se omite. Idempotente: correo, documento y contraseña únicos por corrida; todo lo creado se borra al terminar.
import { expect, test, type BrowserContext, type Page } from "@playwright/test";
import { axeViolations } from "../helpers/axe";
import { borrarUsuario, crearCoach, crearPlan, darDeBajaPlan, darDeBajaSocio, documentoAleatorio, loginComo, sameOriginHeaders, venderMembresia, type CoachCreado, type PlanCreado } from "../helpers/stack";

const ON_STACK = process.env.E2E_BASE_URL !== undefined;
const API = "/api/v1";
const PORTAL_VIEWPORT = { width: 390, height: 844 } as const;
const PRECIO = 120_000;

interface SocioDePortal {
  id: string;
  email: string;
  nombre: string;
}

/** POST /members con correo (el portal lo exige) y autorización de datos. El correo nunca se imprime. */
async function crearSocioConCorreo(page: Page, token: string): Promise<SocioDePortal> {
  const email = `portal-${crypto.randomUUID()}@apex.test`;
  const nombre = `Laura${Date.now().toString(36)}`;
  const created = await page.request.post(`${API}/members`, {
    headers: { Authorization: `Bearer ${token}`, ...sameOriginHeaders() },
    data: { first_name: nombre, last_name: "Portal", document_type: "CC", document: documentoAleatorio(), email, data_consent: true },
  });
  if (!created.ok()) throw new Error(`POST /members respondió ${String(created.status())}.`);
  return { id: ((await created.json()) as { id: string }).id, email, nombre };
}

test.describe("Portal del socio, Inicio y Pagos, contra el stack", () => {
  test.skip(!ON_STACK, "solo contra el stack (E2E_BASE_URL) con B1, B2 y A1; en preview no hay api");

  test("el socio activa su cuenta, cae en /mi, ve su plan, descarga un recibo y el coach es redirigido", async ({ page, browser }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    const token = await loginComo(page);
    let socio: SocioDePortal | null = null;
    let plan: PlanCreado | null = null;
    let coach: CoachCreado | null = null;
    const contextos: BrowserContext[] = [];
    // La limpieza no tapa el fallo original: junta los errores y relanza el primero al final.
    const fallos: Error[] = [];
    const limpiar = async (accion: () => Promise<void>): Promise<void> => {
      try {
        await accion();
      } catch (error) {
        fallos.push(error instanceof Error ? error : new Error(String(error)));
      }
    };
    try {
      socio = await crearSocioConCorreo(page, token);
      plan = await crearPlan(page, PRECIO);
      await venderMembresia(page, socio.id, plan.id, { amount_cop: PRECIO, method: "nequi", reference: `E2E-${Date.now().toString(36)}` });
      const account = await page.request.post(`${API}/members/${socio.id}/portal-account`, { headers: { Authorization: `Bearer ${token}`, ...sameOriginHeaders() } });
      expect(account.status()).toBe(201);
      const body = (await account.json()) as { email_sent: boolean; activation_url: string | null };
      if (body.email_sent || body.activation_url === null) {
        test.info().annotations.push({ type: "enlace-por-correo", description: "El enlace salió por correo: la activación con enlace se prueba con el correo sin configurar." });
        return;
      }

      // 1. El socio activa su cuenta en otro contexto, con el enlace, y entra.
      const context = await browser.newContext({ viewport: PORTAL_VIEWPORT });
      contextos.push(context);
      const member = await context.newPage();
      const password = `Socio-${crypto.randomUUID()}-e2e!`;
      await member.goto(new URL(body.activation_url, "http://apex.invalid").pathname);
      await expect(member.getByRole("heading", { level: 1, name: "Nueva contraseña" })).toBeVisible();
      await member.getByLabel(/^Contraseña nueva/).fill(password);
      await member.getByLabel(/^Repite la contraseña nueva/).fill(password);
      await member.getByRole("button", { name: "Guardar contraseña" }).click();
      await expect(member.getByRole("heading", { level: 1, name: "Iniciar sesión" })).toBeVisible();
      await member.getByRole("textbox", { name: "Correo" }).fill(socio.email);
      await member.getByLabel("Contraseña").fill(password);
      await member.getByRole("button", { name: "Entrar" }).click();

      // 2. Cae en /mi y ve su plan y la navegación inferior del portal.
      await expect.poll(() => new URL(member.url()).pathname).toBe("/mi");
      await expect(member.getByRole("heading", { level: 1, name: `Hola, ${socio.nombre}` })).toBeVisible();
      const card = member.getByRole("region", { name: "Mi plan" });
      await expect(card.getByText(plan.nombre)).toBeVisible();
      await expect(card.getByText("Al día")).toBeVisible();
      await expect(card.getByText(/^faltan \d+ días$/)).toBeVisible();
      await expect(member.getByRole("navigation", { name: "Menú del portal" })).toBeVisible();
      expect(await axeViolations(member)).toEqual([]);

      // 3. Pagos: el pago aparece, el recibo se descarga (PDF) y «Todos» sigue mostrándolo.
      await member.getByRole("link", { name: "Ver mis pagos" }).click();
      await expect.poll(() => new URL(member.url()).pathname).toBe("/mi/pagos");
      await expect(member.getByRole("heading", { level: 1, name: "Mis pagos" })).toBeVisible();
      const row = member.getByRole("listitem").filter({ hasText: "$ 120.000" });
      await expect(row).toHaveCount(1);
      await expect(row.getByText(/· Nequi ·/)).toBeVisible();
      expect(await axeViolations(member)).toEqual([]);
      const download = member.waitForEvent("download");
      await row.getByRole("button", { name: /Descargar el recibo del pago/ }).click();
      expect((await download).suggestedFilename()).toMatch(/\.pdf$/);
      await member.getByRole("button", { name: "Todos" }).click();
      await expect(member).toHaveURL(/year=todos/);
      await expect(member.getByRole("listitem").filter({ hasText: "$ 120.000" })).toHaveCount(1);

      // 4. El socio no entra al panel: su zona es el portal.
      await member.goto("/socios");
      await expect.poll(() => new URL(member.url()).pathname).toBe("/mi");
      await context.close();

      // 5. Un coach que abre /mi es redirigido a su inicio (el portal es solo del socio).
      coach = await crearCoach(page);
      const coachContext = await browser.newContext({ viewport: { width: 1440, height: 900 } });
      contextos.push(coachContext);
      const staff = await coachContext.newPage();
      await staff.goto("/login");
      await staff.getByRole("textbox", { name: "Correo" }).fill(coach.email);
      await staff.getByLabel("Contraseña").fill(coach.password);
      await staff.getByRole("button", { name: "Entrar" }).click();
      await expect.poll(() => new URL(staff.url()).pathname).toBe("/");
      await staff.goto("/mi");
      await expect.poll(() => new URL(staff.url()).pathname).toBe("/");
      await expect(staff.getByRole("navigation", { name: "Menú del portal" })).toHaveCount(0);
      await coachContext.close();
    } finally {
      for (const contexto of contextos) await limpiar(() => contexto.close());
      if (coach) await limpiar(() => borrarUsuario(page, (coach as CoachCreado).id));
      if (socio) await limpiar(() => darDeBajaSocio(page, (socio as SocioDePortal).id));
      if (plan) await limpiar(() => darDeBajaPlan(page, (plan as PlanCreado).id, { tolerante: (aviso) => test.info().annotations.push({ type: "plan-sin-baja", description: aviso }) }));
    }
    // Fuera del finally (no-unsafe-finally): la limpieza no tapa el fallo del recorrido, pero un fallo de limpieza sí se informa.
    if (fallos[0]) throw fallos[0];
  });
});
