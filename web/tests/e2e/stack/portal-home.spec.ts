// S10-F1 (US-187, US-188; S10-D13) contra el stack de Compose: el portal del socio, Inicio y Pagos.
// - El admin crea un socio ficticio con correo y autorización de datos, le vende un plan con un pago y le abre la cuenta de portal.
// - El socio activa su cuenta con el enlace (otro contexto, sin la sesión del admin), entra y cae en /mi: ve su plan.
// - En /mi/pagos ve el pago, descarga el recibo (PDF) y elige el chip «Todos».
// - Un coach que abre /mi es redirigido a su inicio.
// - S10-F3: en /mi/progreso recorre las cuatro pestañas (axe), registra su peso, lo ve «Registrado por ti» y un segundo peso del día se explica.
// - axe en Inicio, Pagos y Progreso, en 390 × 844.
// Si el correo del ensayo está configurado, el api envía el enlace y no lo devuelve (email_sent): la spec se omite (test.skip) y la CI la corre completa.
// Sin E2E_BASE_URL se omite. Idempotente: correo, documento y contraseña únicos por corrida; todo lo creado se borra al terminar.
import { expect, test, type BrowserContext } from "@playwright/test";
import { axeViolations } from "../helpers/axe";
import { abrirCuentaDePortal, activarYEntrar, crearSocioConCorreo, type SocioDePortal } from "../helpers/portal";
import { borrarUsuario, crearCoach, crearPlan, darDeBajaPlan, darDeBajaSocio, loginComo, venderMembresia, type CoachCreado, type PlanCreado } from "../helpers/stack";

const ON_STACK = process.env.E2E_BASE_URL !== undefined;
const PORTAL_VIEWPORT = { width: 390, height: 844 } as const;
const PRECIO = 120_000;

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
      const body = await abrirCuentaDePortal(page, token, socio.id);
      // S10-D97: test.skip lanza dentro del try, el finally limpia y el reporte dice «skipped» (no «passed» sin haber probado nada).
      test.skip(body.email_sent || body.activation_url === null, "El enlace salió por correo: la activación con enlace se prueba con el correo sin configurar (la CI no tiene SMTP).");
      const activationUrl = body.activation_url ?? "";

      // 1. El socio activa su cuenta en otro contexto, con el enlace, y entra.
      const context = await browser.newContext({ viewport: PORTAL_VIEWPORT });
      contextos.push(context);
      const member = await activarYEntrar(context, activationUrl, socio.email);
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

      // 3b. Progreso (S10-F3, US-191): las cuatro pestañas pasan axe; en Medidas registra su peso y lo ve; un segundo peso del mismo día se explica.
      await member.getByRole("navigation", { name: "Menú del portal" }).getByRole("link", { name: "Progreso" }).click();
      await expect.poll(() => new URL(member.url()).pathname).toBe("/mi/progreso");
      await expect(member.getByRole("heading", { level: 1, name: "Mi progreso" })).toBeVisible();
      await expect(member.getByRole("tab", { name: "Récords", selected: true })).toBeVisible();
      await expect(member.getByText("Aún no tienes récords")).toBeVisible();
      expect(await axeViolations(member)).toEqual([]);
      for (const [tab, vacio] of [["RMs", "Aún no tienes RMs"], ["Benchmarks", "Aún no tienes benchmarks"]] as const) {
        await member.getByRole("tab", { name: tab }).click();
        await expect(member.getByText(vacio)).toBeVisible();
        expect(await axeViolations(member)).toEqual([]);
      }
      await member.getByRole("tab", { name: "Medidas" }).click();
      await expect(member).toHaveURL(/tab=metrics/);
      await expect(member.getByText("Aún no tienes medidas")).toBeVisible();
      expect(await axeViolations(member)).toEqual([]);
      await member.getByLabel("Peso (kg)").fill("61,8");
      await member.getByRole("button", { name: "Registrar peso" }).click();
      await expect(member.getByRole("status").filter({ hasText: "Registramos tu peso" })).toBeVisible();
      const medida = member.getByRole("listitem").filter({ hasText: "61,8 kg" });
      await expect(medida).toHaveCount(1);
      await expect(medida.getByText("Registrado por ti")).toBeVisible();
      await expect(member.getByRole("img", { name: /Peso: 1 punto/ })).toBeVisible();
      expect(await axeViolations(member)).toEqual([]);
      await member.getByLabel("Peso (kg)").fill("62,0");
      await member.getByRole("button", { name: "Registrar peso" }).click();
      await expect(member.getByRole("alert").filter({ hasText: "Ya registraste tu peso de ese día" })).toBeVisible();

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
