// S10-F2 (US-189, US-190; S10-D34) contra el stack de Compose: Mis WODs del portal del socio.
// - El admin crea un socio ficticio con correo, le abre la cuenta de portal y deja listo el WOD de hoy (por tiempo, con límite).
// - El socio activa su cuenta, abre /mi/wods (390 × 844), ve el WOD y el formulario, envía 11:42 y ve «Por validar» sin formulario.
// - El resultado enviado NO aparece en el leaderboard del WOD (solo los validados), pero sí en la lista de resultados del panel como `pending` del portal.
// - El admin lo descarta con un motivo de la lista cerrada: el socio ve «Descartado» con el texto del motivo, puede enviar otro y vuelve a quedar «Por validar».
// - axe en cada estado de la pantalla.
// Un WOD no se puede borrar (RN-14): si hoy no hay WOD, la spec crea uno y lo anota; si hoy hay uno que no es por tiempo con límite, se omite.
// Si el correo del ensayo está configurado el api manda el enlace y no lo devuelve (email_sent): la spec se omite y la CI la corre completa.
// Sin E2E_BASE_URL se omite. Idempotente: el socio es único por corrida y se da de baja al terminar.
import { expect, test, type BrowserContext, type Page } from "@playwright/test";
import { axeViolations } from "../helpers/axe";
import { abrirCuentaDePortal, activarYEntrar, crearSocioConCorreo, type SocioDePortal } from "../helpers/portal";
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

interface FilaResultado {
  id: string;
  member_id: string;
  status: string;
  source: string;
  is_current: boolean;
}

async function resultadosDelWod(page: Page, headers: Record<string, string>, wodId: string): Promise<FilaResultado[]> {
  const respuesta = await page.request.get(`${API}/wods/${wodId}/results?include_superseded=true&limit=200&offset=0`, { headers });
  if (!respuesta.ok()) throw new Error(`GET /wods/${wodId}/results respondió ${String(respuesta.status())}.`);
  return ((await respuesta.json()) as { items: FilaResultado[] }).items;
}

async function enLaTabla(page: Page, headers: Record<string, string>, wodId: string): Promise<string[]> {
  const respuesta = await page.request.get(`${API}/wods/${wodId}/leaderboard?limit=200&offset=0`, { headers });
  if (!respuesta.ok()) throw new Error(`GET /wods/${wodId}/leaderboard respondió ${String(respuesta.status())}.`);
  return ((await respuesta.json()) as { items: { member_id: string }[] }).items.map((fila) => fila.member_id);
}

test.describe("Portal del socio, Mis WODs, contra el stack", () => {
  test.skip(!ON_STACK, "solo contra el stack (E2E_BASE_URL) con C1, C2 y B1; en preview no hay api");

  test("el socio envía su marca, ve «Por validar», no sale en el leaderboard, y tras un descarte envía otra", async ({ page, browser }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    const token = await loginComo(page);
    const headers = { Authorization: `Bearer ${token}`, ...sameOriginHeaders() };
    let socio: SocioDePortal | null = null;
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
      const body = await abrirCuentaDePortal(page, token, socio.id);
      test.skip(body.email_sent || body.activation_url === null, "El enlace salió por correo: la activación con enlace se prueba con el correo sin configurar (la CI no tiene SMTP).");

      // El WOD (que no se borra) se crea solo después de saber que la spec no se va a omitir por el correo.
      const wod = await wodDeHoy(page, headers);
      if (wod.creado) test.info().annotations.push({ type: "wod-de-hoy-creado", description: `Hoy no había WOD: se creó «${wod.title}» (un WOD no se borra).` });
      test.skip(wod.score_type !== "time" || wod.time_cap_s === null, "El WOD de hoy no es por tiempo con límite: la spec arma su marca por tiempo.");
      // 1. El socio entra y abre Mis WODs desde la navegación del portal.
      const context = await browser.newContext({ viewport: PORTAL_VIEWPORT });
      contextos.push(context);
      const member = await activarYEntrar(context, body.activation_url ?? "", socio.email);
      await member.getByRole("navigation", { name: "Menú del portal" }).getByRole("link", { name: "WODs" }).click();
      await expect.poll(() => new URL(member.url()).pathname).toBe("/mi/wods");
      await expect(member.getByRole("heading", { level: 1, name: "WODs" })).toBeVisible();
      const card = member.getByRole("region", { name: "WOD de hoy" });
      await expect(card.getByRole("heading", { level: 2, name: wod.title })).toBeVisible();
      await expect(card.getByRole("button", { name: "No terminé" })).toBeVisible();
      await expect(member.getByText("Aún no tienes resultados")).toBeVisible();
      expect(await axeViolations(member)).toEqual([]);

      // 2. Envía 11:42: queda «Por validar», sin formulario, y aparece en su historial.
      await card.getByLabel("Tiempo (mm:ss)").fill("11:42");
      await card.getByRole("button", { name: "Enviar" }).click();
      await expect(card.getByText("Por validar")).toBeVisible();
      await expect(card.getByText("11:42 · RX")).toBeVisible();
      await expect(card.getByRole("form", { name: "Registrar mi resultado" })).toHaveCount(0);
      await expect(member.getByRole("list", { name: "Mis resultados" }).getByText("Por validar")).toBeVisible();
      expect(await axeViolations(member)).toEqual([]);

      // 3. Para el panel es un `pending` del portal y no está en el leaderboard (solo los validados).
      const enviados = (await resultadosDelWod(page, headers, wod.id)).filter((fila) => fila.member_id === socio?.id);
      expect(enviados).toHaveLength(1);
      expect(enviados[0]).toMatchObject({ status: "pending", source: "portal", is_current: true });
      expect(await enLaTabla(page, headers, wod.id)).not.toContain(socio.id);

      // 4. El admin lo descarta con un motivo de la lista cerrada: el socio lo ve y puede enviar otro.
      const descarte = await page.request.post(`${API}/results/${enviados[0]?.id ?? ""}/reject`, { headers, data: { reason: "marca_incorrecta" } });
      expect(descarte.ok()).toBe(true);
      await member.reload();
      const tarjeta = member.getByRole("region", { name: "WOD de hoy" });
      await expect(tarjeta.getByText("Descartado")).toBeVisible();
      await expect(tarjeta.getByText("La marca no coincide con la que anotó el coach.")).toBeVisible();
      await expect(tarjeta.getByRole("form", { name: "Registrar mi resultado" })).toBeVisible();
      expect(await axeViolations(member)).toEqual([]);
      await tarjeta.getByLabel("Tiempo (mm:ss)").fill("11:30");
      await tarjeta.getByRole("button", { name: "Enviar" }).click();
      await expect(tarjeta.getByText("Por validar")).toBeVisible();
      await expect(tarjeta.getByText("11:30 · RX")).toBeVisible();
      await expect(tarjeta.getByText("Descartado")).toHaveCount(0);
      expect(await enLaTabla(page, headers, wod.id)).not.toContain(socio.id);
      await context.close();
    } finally {
      for (const contexto of contextos) await limpiar(() => contexto.close());
      if (socio) await limpiar(() => darDeBajaSocio(page, (socio as SocioDePortal).id));
    }
    // Fuera del finally (no-unsafe-finally): la limpieza no tapa el fallo del recorrido, pero un fallo de limpieza sí se informa.
    if (fallos[0]) throw fallos[0];
  });
});
