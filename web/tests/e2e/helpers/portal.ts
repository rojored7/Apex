// S10-F2 (US-187 a US-189): utilidades de los E2E del portal del socio contra el stack. Las comparten `portal-home` y `portal-results`.
// - crearSocioConCorreo: POST /members con correo (el portal lo exige) y autorización de datos. El correo nunca se imprime.
// - activarYEntrar: el socio activa su cuenta con el enlace (otro contexto, sin la sesión del admin) y entra al portal.
import { expect, type BrowserContext, type Page } from "@playwright/test";
import { documentoAleatorio, exigirStackLocal, sameOriginHeaders } from "./stack";

const API = "/api/v1";

export interface SocioDePortal {
  id: string;
  email: string;
  nombre: string;
}

export async function crearSocioConCorreo(page: Page, token: string): Promise<SocioDePortal> {
  exigirStackLocal(process.env.E2E_BASE_URL);
  const email = `portal-${crypto.randomUUID()}@apex.test`;
  const nombre = `Laura${Date.now().toString(36)}`;
  const created = await page.request.post(`${API}/members`, {
    headers: { Authorization: `Bearer ${token}`, ...sameOriginHeaders() },
    data: { first_name: nombre, last_name: "Portal", document_type: "CC", document: documentoAleatorio(), email, data_consent: true },
  });
  if (!created.ok()) throw new Error(`POST /members respondió ${String(created.status())}.`);
  return { id: ((await created.json()) as { id: string }).id, email, nombre };
}

export interface CuentaDePortal {
  email_sent: boolean;
  activation_url: string | null;
}

/** POST /members/{id}/portal-account: con el correo del ensayo configurado el api manda el enlace por correo y no lo devuelve. */
export async function abrirCuentaDePortal(page: Page, token: string, socioId: string): Promise<CuentaDePortal> {
  exigirStackLocal(process.env.E2E_BASE_URL);
  const account = await page.request.post(`${API}/members/${socioId}/portal-account`, { headers: { Authorization: `Bearer ${token}`, ...sameOriginHeaders() } });
  expect(account.status()).toBe(201);
  return (await account.json()) as CuentaDePortal;
}

/** El socio abre el enlace, fija su contraseña y entra: devuelve su página, ya en `/mi`. La contraseña no sale de aquí. */
export async function activarYEntrar(context: BrowserContext, activationUrl: string, email: string): Promise<Page> {
  return (await activarYEntrarConClave(context, activationUrl, email)).page;
}

/** Igual que `activarYEntrar`, pero devuelve también la contraseña generada: para las specs que la cambian o vuelven a entrar. Nunca se imprime. */
export async function activarYEntrarConClave(context: BrowserContext, activationUrl: string, email: string): Promise<{ page: Page; password: string }> {
  exigirStackLocal(process.env.E2E_BASE_URL);
  const member = await context.newPage();
  const password = `Socio-${crypto.randomUUID()}-e2e!`;
  const link = new URL(activationUrl, "http://apex.invalid");
  await member.goto(link.pathname + link.search + link.hash);
  await expect(member.getByRole("heading", { level: 1, name: "Nueva contraseña" })).toBeVisible();
  await member.getByLabel(/^Contraseña nueva/).fill(password);
  await member.getByLabel(/^Repite la contraseña nueva/).fill(password);
  await member.getByRole("button", { name: "Guardar contraseña" }).click();
  await expect(member.getByRole("heading", { level: 1, name: "Iniciar sesión" })).toBeVisible();
  await member.getByRole("textbox", { name: "Correo" }).fill(email);
  await member.getByLabel("Contraseña").fill(password);
  await member.getByRole("button", { name: "Entrar" }).click();
  await expect.poll(() => new URL(member.url()).pathname).toBe("/mi");
  return { page: member, password };
}
