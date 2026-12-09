// S10-F4 (US-192; S10-D35) contra el stack de Compose: «Yo» del portal del socio.
// - El admin crea un socio ficticio con correo y autorización de datos y le abre la cuenta de portal; el socio la activa con el enlace y entra.
// - En /mi/datos ve el documento enmascarado y «Para corregirlos, acércate a recepción», cambia su teléfono, ve «Guardamos tus datos.» y, al recargar,
//   el teléfono nuevo sigue ahí. La autorización de datos se ve, sin interruptor.
// - Cambia su contraseña (la actual, la nueva y su repetición), cierra sesión y entra con la contraseña nueva. Tras el cambio, recargar no saca al socio (S10-D121).
// - axe en 390 × 844 en la pantalla de datos, con «Cambiar contraseña» abierto.
// Si el correo del ensayo está configurado, el api envía el enlace y no lo devuelve (email_sent): la spec se omite (test.skip) y la CI la corre completa.
// Sin E2E_BASE_URL se omite. Idempotente: correo, documento, teléfono y contraseñas únicos por corrida; el socio se da de baja al terminar.
import { expect, test, type BrowserContext } from "@playwright/test";
import { axeViolations } from "../helpers/axe";
import { abrirCuentaDePortal, activarYEntrarConClave, crearSocioConCorreo, type SocioDePortal } from "../helpers/portal";
import { darDeBajaSocio, loginComo } from "../helpers/stack";

const ON_STACK = process.env.E2E_BASE_URL !== undefined;
const PORTAL_VIEWPORT = { width: 390, height: 844 } as const;

test.describe("Portal del socio, mis datos y contraseña, contra el stack", () => {
  test.skip(!ON_STACK, "solo contra el stack (E2E_BASE_URL) con D1, A4 y F1; en preview no hay api");

  test("el socio cambia su teléfono y su contraseña, y entra con la nueva", async ({ page, browser }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    const token = await loginComo(page);
    let socio: SocioDePortal | null = null;
    const contextos: BrowserContext[] = [];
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
      const body = await abrirCuentaDePortal(page, token, socio.id);
      test.skip(body.email_sent || body.activation_url === null, "El enlace salió por correo: la activación con enlace se prueba con el correo sin configurar (la CI no tiene SMTP).");
      const context = await browser.newContext({ viewport: PORTAL_VIEWPORT });
      contextos.push(context);
      const { page: member, password } = await activarYEntrarConClave(context, body.activation_url ?? "", socio.email);

      // 1. «Yo»: datos fijos con el documento enmascarado, la autorización solo para ver y el correo de acceso que no cambia.
      await member.getByRole("navigation", { name: "Menú del portal" }).getByRole("link", { name: "Yo" }).click();
      await expect.poll(() => new URL(member.url()).pathname).toBe("/mi/datos");
      await expect(member.getByRole("heading", { level: 1, name: "Yo" })).toBeVisible();
      await expect(member.getByRole("form", { name: "Mis datos" })).toBeVisible();
      const fijos = member.getByRole("region", { name: "Datos que no se cambian aquí" });
      await expect(fijos.getByText(/^CC /)).toBeVisible();
      await expect(fijos.getByText("Para corregirlos, acércate a recepción.")).toBeVisible();
      await expect(member.getByText(/^Autorizada el /)).toBeVisible();
      await expect(member.getByRole("switch")).toHaveCount(0);
      await expect(member.getByText(/El correo con el que entras a APEX no cambia/)).toBeVisible();
      expect(await axeViolations(member)).toEqual([]);

      // 2. Cambia su teléfono: el aviso sale y, al recargar, el teléfono nuevo sigue ahí.
      const telefono = `31${String(Date.now()).slice(-8)}`;
      await member.getByLabel(/^Teléfono \(WhatsApp\)/).fill(telefono);
      await member.getByRole("button", { name: "Guardar" }).click();
      await expect(member.getByRole("status").filter({ hasText: "Guardamos tus datos." })).toBeVisible();
      await member.reload();
      await expect(member.getByLabel(/^Teléfono \(WhatsApp\)/)).toHaveValue(telefono);

      // 3. Cambia su contraseña con el formulario abierto (axe incluido).
      const nueva = `Nueva-${crypto.randomUUID()}-e2e!`;
      await member.locator("summary", { hasText: "Cambiar contraseña" }).click();
      const form = member.getByRole("form", { name: "Cambiar contraseña" });
      await form.getByLabel(/^Contraseña actual/).fill(password);
      await form.getByLabel(/^Contraseña nueva/).fill(nueva);
      await form.getByLabel(/^Repite la contraseña nueva/).fill(nueva);
      expect(await axeViolations(member)).toEqual([]);
      await form.getByRole("button", { name: "Cambiar contraseña" }).click();
      await expect(member.getByRole("status").filter({ hasText: "Cambiaste tu contraseña" })).toBeVisible();

      // 3 bis (S10-D121): la sesión propia sigue viva. Recargar obliga a un refresh con la cookie
      // nueva; antes del arreglo el alias la revocaba y el socio caía en /login.
      const datos = new URL(member.url()).pathname;
      await member.reload();
      await expect(member.getByLabel(/^Teléfono \(WhatsApp\)/)).toHaveValue(telefono);
      expect(new URL(member.url()).pathname).toBe(datos);

      // 4. Cierra sesión y entra con la contraseña nueva.
      await member.getByRole("button", { name: /Cerrar sesión/ }).click();
      await expect.poll(() => new URL(member.url()).pathname).toBe("/login");
      await member.getByRole("textbox", { name: "Correo" }).fill(socio.email);
      await member.getByLabel("Contraseña").fill(nueva);
      await member.getByRole("button", { name: "Entrar" }).click();
      await expect.poll(() => new URL(member.url()).pathname).toBe("/mi");
      await context.close();
    } finally {
      for (const contexto of contextos) await limpiar(() => contexto.close());
      if (socio) await limpiar(() => darDeBajaSocio(page, (socio as SocioDePortal).id));
    }
    if (fallos[0]) throw fallos[0];
  });
});
