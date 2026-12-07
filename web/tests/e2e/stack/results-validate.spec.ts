// S10-F6 (US-185, US-190) contra el stack de Compose: acceso al portal desde la ficha y bandeja «Por validar» del WOD.
// - El admin crea un socio ficticio con correo, abre su ficha, ve «Sin acceso» y pulsa «Crear acceso al portal»: pasa a «Invitación enviada».
// - Si el correo no salió, la ficha muestra el enlace UNA vez; el socio lo usa para activar su cuenta, envía su marca desde /mi/wods.
// - El admin abre WOD_Detalle, pestaña «Por validar (n)», ve el envío «enviado por el socio» y pulsa «Validar»: sale de la bandeja y entra al leaderboard.
// - axe en la ficha y en la bandeja. Sin E2E_BASE_URL se omite. Si el correo del ensayo está configurado el api no devuelve el enlace: se omite.
// Un WOD no se borra (RN-14): si hoy no hay WOD se crea y se anota. Idempotente: el socio es único por corrida y se da de baja al terminar.
import { expect, test, type BrowserContext, type Page } from "@playwright/test";
import { axeViolations } from "../helpers/axe";
import { activarYEntrar, crearSocioConCorreo, type SocioDePortal } from "../helpers/portal";
import { darDeBajaSocio, fechaBogota, loginComo, sameOriginHeaders, semanaIso } from "../helpers/stack";

const ON_STACK = process.env.E2E_BASE_URL !== undefined;
const API = "/api/v1";
const PORTAL_VIEWPORT = { width: 390, height: 844 } as const;
const TIME_CAP_S = 1200;
const LIST_LIMIT = 100;

interface WodDeHoy {
  id: string;
  title: string;
  score_type: string;
  time_cap_s: number | null;
  creado: boolean;
}

/** El WOD de hoy (Bogotá): el que ya existe o uno nuevo por tiempo con límite. Un WOD no se borra: la spec anota que lo creó. */
async function wodDeHoy(page: Page, headers: Record<string, string>): Promise<WodDeHoy> {
  const hoy = fechaBogota(0);
  const semana = await page.request.get(`${API}/wods?week=${semanaIso(hoy)}&limit=${String(LIST_LIMIT)}&offset=0`, { headers });
  if (!semana.ok()) throw new Error(`GET /wods respondió ${String(semana.status())}.`);
  const filas = ((await semana.json()) as { items: { id: string; date: string; title: string; score_type: string; time_cap_s: number | null }[] }).items;
  const existente = filas.find((fila) => fila.date === hoy);
  if (existente) return { id: existente.id, title: existente.title, score_type: existente.score_type, time_cap_s: existente.time_cap_s, creado: false };

  const movimientos = (await (await page.request.get(`${API}/movements?limit=1&offset=0&active=true`, { headers })).json()) as { items: { id: string }[] };
  const movimientoId = movimientos.items[0]?.id;
  if (!movimientoId) throw new Error("No hay movimientos activos para armar el WOD de la prueba.");
  const title = `Portal E2E ${Date.now().toString(36)}`;
  const creado = await page.request.post(`${API}/wods`, {
    headers,
    data: { date: hoy, title, description: "21 repeticiones por tiempo", score_type: "time", time_cap_s: TIME_CAP_S, movements: [{ movement_id: movimientoId, position: 1, reps: "21", is_primary: true, notes: "" }] },
  });
  if (!creado.ok()) throw new Error(`POST /wods respondió ${String(creado.status())}.`);
  return { id: ((await creado.json()) as { id: string }).id, title, score_type: "time", time_cap_s: TIME_CAP_S, creado: true };
}

async function enLaTabla(page: Page, headers: Record<string, string>, wodId: string): Promise<string[]> {
  const respuesta = await page.request.get(`${API}/wods/${wodId}/leaderboard?limit=200&offset=0`, { headers });
  if (!respuesta.ok()) throw new Error(`GET /wods/${wodId}/leaderboard respondió ${String(respuesta.status())}.`);
  return ((await respuesta.json()) as { items: { member_id: string }[] }).items.map((fila) => fila.member_id);
}

test.describe("Validar resultados y acceso al portal, contra el stack", () => {
  test.skip(!ON_STACK, "solo contra el stack (E2E_BASE_URL); en preview no hay api");

  test("el admin abre el acceso desde la ficha, el socio envía su marca y el admin la valida", async ({ page, browser }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    const token = await loginComo(page);
    const headers = { Authorization: `Bearer ${token}`, ...sameOriginHeaders() };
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
      await page.goto(`/socios/${socio.id}`);
      const acceso = page.getByRole("region", { name: "Acceso al portal" });
      await expect(acceso.getByText("Sin acceso")).toBeVisible();
      expect(await axeViolations(page)).toEqual([]);
      await acceso.getByRole("button", { name: "Crear acceso al portal" }).click();
      await expect(acceso.getByText("Invitación enviada").first()).toBeVisible();
      const enlace = acceso.getByLabel("Enlace de activación");
      test.skip((await enlace.count()) === 0, "El enlace salió por correo: la activación con enlace se prueba con el correo sin configurar (la CI no tiene SMTP).");
      const activationUrl = await enlace.inputValue();
      await acceso.getByRole("button", { name: "Listo" }).click();
      await expect(acceso.getByLabel("Enlace de activación")).toHaveCount(0);
      await expect(acceso.getByRole("button", { name: "Reenviar invitación" })).toBeVisible();

      const wod = await wodDeHoy(page, headers);
      if (wod.creado) test.info().annotations.push({ type: "wod-de-hoy-creado", description: `Hoy no había WOD: se creó «${wod.title}» (un WOD no se borra).` });
      test.skip(wod.score_type !== "time" || wod.time_cap_s === null, "El WOD de hoy no es por tiempo con límite: la spec arma su marca por tiempo.");

      const context = await browser.newContext({ viewport: PORTAL_VIEWPORT });
      contextos.push(context);
      const member = await activarYEntrar(context, activationUrl, socio.email);
      await member.goto("/mi/wods");
      const card = member.getByRole("region", { name: "WOD de hoy" });
      await card.getByLabel("Tiempo (mm:ss)").fill("12:05");
      await card.getByRole("button", { name: "Enviar" }).click();
      await expect(card.getByText("Por validar")).toBeVisible();

      await page.goto(`/wods/${wod.id}`);
      await page.getByRole("tab", { name: /^Por validar/ }).click();
      const bandeja = page.getByRole("region", { name: "Por validar" });
      const fila = bandeja.getByRole("listitem", { name: new RegExp(socio.nombre) });
      await expect(fila.getByText("enviado por el socio")).toBeVisible();
      expect(await axeViolations(page)).toEqual([]);
      await fila.getByRole("button", { name: "Validar" }).click();
      await expect(bandeja.getByText(/validado/)).toBeVisible();
      await expect.poll(async () => (await enLaTabla(page, headers, wod.id)).includes((socio as SocioDePortal).id)).toBe(true);
      await context.close();
    } finally {
      for (const contexto of contextos) await limpiar(() => contexto.close());
      if (socio) await limpiar(() => darDeBajaSocio(page, (socio as SocioDePortal).id));
    }
    if (fallos[0]) throw fallos[0];
  });
});
