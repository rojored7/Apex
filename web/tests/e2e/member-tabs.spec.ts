// S3-F7 (US-093 y US-101) contra `vite preview`: las pestañas Membresías y Pagos de la ficha en un
// navegador real con el api simulado por page.route. Son rutas hijas de /socios/:id (S3-D65): la ficha
// las pinta en su <Outlet /> sin volver a pedir GET /members/{id}. "Registrar saldo" abre el panel de
// pagos sobre la pestaña (?pago=<membresía>); "Ocultar anulados" viaja como voided=false. axe-core en
// claro y oscuro a 390 y 1440 px, sin desborde y con capturas. La variante contra el stack es
// stack/member-tabs.spec.ts.
// S5-F3 (US-123, US-130): la pestaña Avisos (hija de la feature notifications) con los canales del socio y el
// historial de sus avisos; activar el correo hace PATCH con ese canal.
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page, type Route } from "@playwright/test";
import { mockSession } from "./helpers/session";

const TAGS = ["wcag2a", "wcag2aa", "wcag21aa"];
const ADMIN = { id: "11111111-1111-4111-8111-111111111111", email: "admin@apex.test", role: "admin" } as const;
const MEMBER_ID = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa";
const CURRENT_ID = "66666666-6666-4666-8666-666666666666";
const FUTURE_ID = "66666666-6666-4666-8666-000000000002";
const PAST_ID = "66666666-6666-4666-8666-000000000003";
const PLAN_ID = "55555555-5555-4555-8555-555555555555";

/** Una fecha civil a `days` días de hoy en Bogotá (UTC-5 todo el año). */
function dayFromToday(days: number): string {
  const bogota = new Date(Date.now() - 5 * 3_600_000);
  bogota.setUTCDate(bogota.getUTCDate() + days);
  return bogota.toISOString().slice(0, 10);
}

const membership = (overrides: Record<string, unknown>) => ({
  id: CURRENT_ID,
  member_id: MEMBER_ID,
  member_name: "Laura Gómez",
  plan_id: PLAN_ID,
  plan_name: "Mensual",
  status: "expiring",
  start_date: dayFromToday(-22),
  end_date: dayFromToday(8),
  agreed_price_cop: 120_000,
  paid_cop: 60_000,
  classes_total: null,
  classes_remaining: null,
  cancel_reason: null,
  cancelled_at: null,
  freezes: [{ id: "f0000000-0000-4000-8000-000000000001", frozen_from: dayFromToday(-15), frozen_to: dayFromToday(-11), days: 5, created_at: "2026-10-01T15:00:00Z" }],
  created_at: "2026-10-01T15:00:00Z",
  ...overrides,
});

const MEMBERSHIPS = [
  membership({ id: FUTURE_ID, plan_name: "Trimestral", status: "pending_payment", start_date: dayFromToday(9), end_date: dayFromToday(99), agreed_price_cop: 320_000, paid_cop: 0, freezes: [] }),
  membership({}),
  membership({ id: PAST_ID, status: "expired", start_date: dayFromToday(-60), end_date: dayFromToday(-30), paid_cop: 120_000, freezes: [] }),
];

const payment = (overrides: Record<string, unknown>) => ({
  id: "99999999-9999-4999-8999-999999999999",
  membership_id: CURRENT_ID,
  member_id: MEMBER_ID,
  member_first_name: "Laura",
  member_last_name: "Gómez",
  plan_name: "Mensual",
  membership_start_date: dayFromToday(-22),
  membership_end_date: dayFromToday(8),
  amount_cop: 60_000,
  method: "nequi",
  reference: "M12345678",
  paid_at: "2026-10-20T19:10:00Z",
  registered_by: ADMIN.id,
  registered_by_name: "a•••@apex.test",
  voided: false,
  void_reason: null,
  backdated: false,
  ...overrides,
});

const PAYMENTS = [
  payment({}),
  payment({ id: "99999999-9999-4999-8999-000000000002", method: "breb", reference: "BRB-99812", paid_at: "2026-10-18T14:00:00Z", voided: true, void_reason: "Duplicado" }),
  payment({ id: "99999999-9999-4999-8999-000000000003", membership_id: PAST_ID, amount_cop: 120_000, method: "cash", reference: null, paid_at: "2026-09-01T15:00:00Z", backdated: true }),
];

const DETAIL = {
  id: MEMBER_ID,
  first_name: "Laura",
  last_name: "Gómez",
  sex: "f",
  status: "active",
  document_type: "CC",
  document: "CC •••• 4417",
  phone: "••• ••• 4567",
  email: "l•••@•••.co",
  birth_date: "••/••/1991",
  emergency_contact: "Registrado",
  data_consent_at: "2026-03-12T15:00:00Z",
  data_consent_version: "2026-03",
  deleted_at: null,
  membership_status: "expiring",
  plan_name: "Mensual",
  membership_end_date: dayFromToday(8),
  created_at: "2026-03-12T15:00:00Z",
  updated_at: "2026-10-20T15:00:00Z",
  warnings: [],
};

const RULE_ID = "cccccccc-1111-4111-8111-cccccccccccc";
const RULE = { id: RULE_ID, name: "Por vencer", trigger: "membership_expiring", offset_days: -3, channel: "email", template_id: "aaaaaaaa-1111-4111-8111-aaaaaaaaaaaa", is_active: true, created_at: "2026-10-01T15:00:00Z", updated_at: "2026-10-01T15:00:00Z" };
const notification = (n: number, overrides: Record<string, unknown>) => ({
  id: `0000000${String(n)}-1111-4111-8111-111111111111`,
  rule_id: RULE_ID,
  member_id: MEMBER_ID,
  member_name: "Laura Gómez",
  membership_id: CURRENT_ID,
  record_id: null, // S10-D6 (0052): obligatorio desde v1.0
  target_date: "2026-10-20",
  channel: "email",
  status: "sent",
  rendered_subject: "Tu plan vence pronto",
  rendered_body: "Hola Laura, tu plan Mensual vence pronto.",
  attempts: 1,
  last_error: null,
  sent_at: "2026-10-20T12:00:00Z",
  sent_by: null,
  skip_reason: null,
  can_whatsapp: true, // S9-X1: obligatorio desde v0.6 (S9-D22)
  created_at: "2026-10-20T12:00:00Z",
  updated_at: "2026-10-20T12:00:00Z",
  ...overrides,
});
const NOTIFICATIONS = [notification(1, {}), notification(2, { channel: "whatsapp_link", status: "skipped", sent_at: null, skip_reason: "pidió no contactar" })];

const json = (route: Route, status: number, body?: unknown) =>
  route.fulfill({ status, contentType: "application/json", body: body === undefined ? "" : JSON.stringify(body) });

interface FakeApi {
  detailCalls: number;
  paymentQueries: URLSearchParams[];
  channelPatches: unknown[];
}

const page25 = (items: unknown[]) => ({ items, total: items.length, limit: 25, offset: 0 });

async function fakeApi(page: Page): Promise<FakeApi> {
  const state: FakeApi = { detailCalls: 0, paymentQueries: [], channelPatches: [] };
  await mockSession(page, ADMIN);
  await page.route("**/api/v1/payments/methods", (route) =>
    json(route, 200, {
      items: [
        { code: "cash", label: "Efectivo", hint: "" },
        { code: "nequi", label: "Nequi", hint: "" },
        { code: "breb", label: "Bre-B", hint: "" },
      ],
    }),
  );
  await page.route(`**/api/v1/members/${MEMBER_ID}`, (route) => {
    state.detailCalls += 1;
    return json(route, 200, DETAIL);
  });
  // S4A-F2: la caja "Historial reciente" de Datos pide GET /members/{id}/audit; aquí, vacía.
  await page.route(new RegExp(`/api/v1/members/${MEMBER_ID}/audit(\\?.*)?$`), (route) => json(route, 200, page25([])));
  await page.route(new RegExp(`/api/v1/members/${MEMBER_ID}/memberships(\\?.*)?$`), (route) => json(route, 200, page25(MEMBERSHIPS)));
  await page.route(new RegExp(`/api/v1/members/${MEMBER_ID}/payments(\\?.*)?$`), (route) => {
    const query = new URL(route.request().url()).searchParams;
    state.paymentQueries.push(query);
    return json(route, 200, page25(query.get("voided") === "false" ? PAYMENTS.filter((p) => !p.voided) : PAYMENTS));
  });
  // S5-F3: canales del socio (opt-in del correo) y su historial de avisos.
  let emailOn = false;
  await page.route(new RegExp(`/api/v1/members/${MEMBER_ID}/channels$`), (route) => {
    if (route.request().method() === "PATCH") {
      state.channelPatches.push(route.request().postDataJSON());
      emailOn = true;
    }
    return json(route, 200, {
      member_id: MEMBER_ID,
      channels: emailOn ? [{ channel: "email", active: true }] : [],
      effective: emailOn ? ["email", "whatsapp_link"] : ["whatsapp_link"],
      has_consent: true,
      has_push: false, // S10-D3: obligatorio desde v1.0
    });
  });
  await page.route(new RegExp(`/api/v1/members/${MEMBER_ID}/notifications(\\?.*)?$`), (route) => json(route, 200, page25(NOTIFICATIONS)));
  await page.route(/\/api\/v1\/notification-rules(\?.*)?$/, (route) => json(route, 200, page25([RULE])));
  // El panel de pagos (?pago=<membresía>) lee la membresía y las abiertas del socio.
  await page.route(`**/api/v1/memberships/${CURRENT_ID}`, (route) => json(route, 200, membership({})));
  await page.route(/\/api\/v1\/memberships(\?.*)?$/, (route) => json(route, 200, page25([])));
  return state;
}

async function axeViolations(page: Page): Promise<string[]> {
  await page.evaluate(async () => {
    await Promise.all(document.getAnimations().map((animation) => animation.finished.catch(() => undefined)));
  });
  const result = await new AxeBuilder({ page }).withTags(TAGS).analyze();
  return result.violations.map((v) => `${v.id}: ${v.help} -> ${v.nodes.map((n) => n.target.join(" ")).join(", ")}`);
}

async function setTheme(page: Page, theme: "light" | "dark"): Promise<void> {
  await page.emulateMedia({ colorScheme: theme });
  await page.addInitScript((value) => {
    try {
      localStorage.setItem("apex.theme", value);
    } catch {
      // Sin almacenamiento la página queda en claro; la comprobación de data-theme lo detectaría.
    }
  }, theme);
}

test("la pestaña Membresías se abre desde la ficha sin volver a pedirla y Registrar saldo abre el panel con la membresía", async ({ page }) => {
  const api = await fakeApi(page);
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto(`/socios/${MEMBER_ID}`);

  await page.getByRole("tab", { name: "Membresías" }).click();
  await expect(page).toHaveURL(new RegExp(`/socios/${MEMBER_ID}/membresias$`));
  const current = page.getByRole("region", { name: "Membresía vigente" });
  await expect(current).toContainText("Quedan 8 días");
  await expect(page.getByRole("region", { name: "Próxima membresía" })).toContainText("Pendiente de pago");
  expect(api.detailCalls).toBe(1);

  await current.getByRole("link", { name: "Registrar saldo de la membresía Mensual" }).click();
  await expect(page).toHaveURL(new RegExp(`\\?pago=${CURRENT_ID}$`));
  await expect(page.getByRole("dialog", { name: "Registrar pago" })).toBeVisible();
});

test("la pestaña Pagos oculta los anulados con voided=false y lo deja en la URL", async ({ page }) => {
  const api = await fakeApi(page);
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto(`/socios/${MEMBER_ID}/pagos`);

  const table = page.getByRole("region", { name: "Pagos del socio" });
  await expect(table.getByText("Motivo: Duplicado")).toBeVisible();
  // La casilla sigue a la URL: la navegación del router de datos es asíncrona, por eso click y no check.
  await page.getByRole("checkbox", { name: "Ocultar anulados" }).click();
  await expect(page.getByRole("checkbox", { name: "Ocultar anulados" })).toBeChecked();

  await expect(page).toHaveURL(/voided=false/);
  await expect.poll(() => api.paymentQueries.at(-1)?.get("voided") ?? "").toBe("false");
  await expect(table.getByText("Motivo: Duplicado")).toHaveCount(0);
  await expect(page.getByRole("link", { name: "Registrar pago" })).toHaveAttribute("href", `/socios/${MEMBER_ID}/pagos?voided=false&pago=nuevo&socio=${MEMBER_ID}`);
});

for (const theme of ["light", "dark"] as const) {
  for (const width of [390, 1440]) {
    test(`las pestañas Membresías y Pagos en ${theme} a ${String(width)} px pasan axe, no desbordan y tienen captura`, async ({ page }) => {
      await fakeApi(page);
      await setTheme(page, theme);
      await page.setViewportSize({ width, height: 900 });

      await page.goto(`/socios/${MEMBER_ID}/membresias`);
      await expect(page.getByRole("region", { name: "Membresía vigente" })).toBeVisible();
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
      expect(await axeViolations(page)).toEqual([]);
      const overflow = async () => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
      expect(await overflow()).toBeLessThanOrEqual(0);
      await page.screenshot({ path: `test-results/captures/ficha-membresias-${theme}-${String(width)}.png`, fullPage: true });

      await page.getByRole("tab", { name: "Pagos" }).click();
      await expect(page.getByText("Retroactivo").first()).toBeVisible();
      expect(await axeViolations(page)).toEqual([]);
      expect(await overflow()).toBeLessThanOrEqual(0);
      await page.screenshot({ path: `test-results/captures/ficha-pagos-${theme}-${String(width)}.png`, fullPage: true });
    });
  }
}

// S4B-F1 (S4B-D51; deuda de S4A-F2): a 1440 px, con Historial activa, las nueve pestañas de la ficha
// quedan visibles dentro de la barra (antes "Membresías" salía recortada por el desplazamiento
// horizontal). Se mide con el boundingBox de cada pestaña contra el de la barra, en claro y oscuro.
for (const theme of ["light", "dark"] as const) {
  test(`con Historial activa a 1440 px las nueve pestañas quedan dentro de la barra en ${theme}`, async ({ page }) => {
    await fakeApi(page);
    await setTheme(page, theme);
    await page.setViewportSize({ width: 1440, height: 900 });

    await page.goto(`/socios/${MEMBER_ID}/historial`);

    const bar = page.getByRole("tablist", { name: "Secciones del socio" });
    await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
    await expect(page.getByRole("tab", { name: "Historial" })).toHaveAttribute("aria-selected", "true");
    const tabs = bar.getByRole("tab");
    await expect(tabs).toHaveCount(9);
    const barBox = await bar.boundingBox();
    expect(barBox).not.toBeNull();
    for (const tab of await tabs.all()) {
      const name = (await tab.textContent()) ?? "";
      const box = await tab.boundingBox();
      expect(box, `la pestaña ${name} tiene caja`).not.toBeNull();
      expect(box?.x ?? -1, `${name}: borde izquierdo dentro de la barra`).toBeGreaterThanOrEqual((barBox?.x ?? 0) - 0.5);
      expect((box?.x ?? 0) + (box?.width ?? 0), `${name}: borde derecho dentro de la barra`).toBeLessThanOrEqual((barBox?.x ?? 0) + (barBox?.width ?? 0) + 0.5);
    }
    expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);
    await page.screenshot({ path: `test-results/captures/ficha-tabs-historial-${theme}-1440.png`, fullPage: true });
  });
}

// S5-F3: la pestaña Avisos de la ficha.
test("la pestaña Avisos muestra los canales y el historial del socio y activar el correo hace PATCH con ese canal", async ({ page }) => {
  const api = await fakeApi(page);
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto(`/socios/${MEMBER_ID}`);

  const tab = page.getByRole("tab", { name: "Avisos" });
  await expect(tab).not.toHaveAttribute("aria-disabled", "true");
  await tab.click();
  await expect(page).toHaveURL(new RegExp(`/socios/${MEMBER_ID}/avisos$`));
  await expect(page.getByRole("heading", { level: 2, name: "Canales de aviso" })).toBeVisible();
  await expect(page.getByRole("checkbox", { name: "Correo" })).not.toBeChecked();
  await expect(page.getByRole("checkbox", { name: "WhatsApp manual" })).toBeChecked();
  await expect(page.getByText("motivo: pidió no contactar")).toBeVisible();

  await page.getByRole("checkbox", { name: "Correo" }).click();
  await expect(page.getByText("Preferencia guardada.")).toBeVisible();
  expect(api.channelPatches).toEqual([{ items: [{ channel: "email", active: true }] }]);
  expect(api.detailCalls).toBe(1);
});

for (const theme of ["light", "dark"] as const) {
  for (const width of [390, 1440]) {
    test(`la pestaña Avisos en ${theme} a ${String(width)} px pasa axe, no desborda y tiene captura`, async ({ page }) => {
      await fakeApi(page);
      await setTheme(page, theme);
      await page.setViewportSize({ width, height: 900 });

      await page.goto(`/socios/${MEMBER_ID}/avisos`);
      await expect(page.getByText("motivo: pidió no contactar")).toBeVisible();
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
      expect(await axeViolations(page)).toEqual([]);
      expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);
      await page.screenshot({ path: `test-results/captures/ficha-avisos-${theme}-${String(width)}.png`, fullPage: true });
    });
  }
}

// S6-F3 (US-148, US-150): la foto en el encabezado de la ficha y la pestaña Adjuntos, con el api simulado.
const PHOTO_ID = "bbbb0001-0000-4000-8000-000000000001";
const CONSENT_ID = "bbbb0002-0000-4000-8000-000000000002";
const PNG_1X1 = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==", "base64");
const attachment = (overrides: Record<string, unknown>) => ({
  id: PHOTO_ID,
  owner_table: "members.members",
  owner_id: MEMBER_ID,
  kind: "photo",
  mime: "image/png",
  size_bytes: 225_280,
  sensitive: false,
  uploaded_by: ADMIN.id,
  created_at: "2026-03-12T15:00:00Z",
  ...overrides,
});
const ATTACHMENTS = [attachment({ id: CONSENT_ID, kind: "consent", mime: "application/pdf", size_bytes: 1_572_864, sensitive: true, created_at: "2026-03-12T16:00:00Z" }), attachment({})];

async function attachmentsApi(page: Page): Promise<{ downloads: string[] }> {
  const state = { downloads: [] as string[] };
  await fakeApi(page);
  await page.route(`**/api/v1/members/${MEMBER_ID}`, (route) => json(route, 200, { ...DETAIL, photo_attachment_id: PHOTO_ID }));
  await page.route(new RegExp(`/api/v1/members/${MEMBER_ID}/attachments(\\?.*)?$`), (route) => json(route, 200, page25(ATTACHMENTS)));
  await page.route(`**/api/v1/attachments/${PHOTO_ID}`, (route) =>
    route.fulfill({ status: 200, contentType: "image/png", headers: { "Content-Disposition": "attachment; filename=adjunto-bbbb0001.png" }, body: PNG_1X1 }),
  );
  await page.route(`**/api/v1/attachments/${CONSENT_ID}`, (route) => {
    state.downloads.push(CONSENT_ID);
    return route.fulfill({ status: 200, contentType: "application/pdf", headers: { "Content-Disposition": "attachment; filename=adjunto-bbbb0002.pdf" }, body: "%PDF-1.4" });
  });
  return state;
}

test("la ficha muestra la foto del socio y la pestaña Adjuntos descarga la autorización con a[download], sin abrir una pestaña", async ({ page }) => {
  const api = await attachmentsApi(page);
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto(`/socios/${MEMBER_ID}`);

  await expect(page.getByRole("img", { name: "Foto del socio" })).toBeVisible();
  await page.getByRole("tab", { name: "Adjuntos" }).click();
  await expect(page).toHaveURL(new RegExp(`/socios/${MEMBER_ID}/adjuntos$`));
  const table = page.getByRole("table", { name: "Adjuntos del socio" });
  await expect(table.getByText("Autorización de datos")).toBeVisible();
  await expect(table.getByText("1,5 MB")).toBeVisible();
  await expect(table.getByText("220 KB")).toBeVisible();

  const popup = page.waitForEvent("popup", { timeout: 1500 }).then(
    () => true,
    () => false,
  );
  const download = page.waitForEvent("download");
  await table.getByRole("button", { name: /^Descargar Autorización de datos/ }).click();
  expect((await download).suggestedFilename()).toBe("adjunto-bbbb0002.pdf");
  expect(await popup).toBe(false);
  expect(api.downloads).toEqual([CONSENT_ID]);
});

for (const theme of ["light", "dark"] as const) {
  test(`la pestaña Adjuntos en ${theme} a 390 y 1440 px pasa axe, no desborda y tiene captura`, async ({ page }) => {
    await attachmentsApi(page);
    await setTheme(page, theme);
    for (const width of [390, 1440]) {
      await page.setViewportSize({ width, height: 900 });
      await page.goto(`/socios/${MEMBER_ID}/adjuntos`);
      await expect(page.getByText("Autorización de datos")).toBeVisible();
      await expect(page.getByRole("img", { name: "Foto del socio" })).toBeVisible();
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
      expect(await axeViolations(page)).toEqual([]);
      expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);
      await page.screenshot({ path: `test-results/captures/ficha-adjuntos-${theme}-${String(width)}.png`, fullPage: true });
    }
  });
}
