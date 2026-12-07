// S10-F8 (US-197, S10-D60) contra el stack de Compose: «Exportar CBOM» en sus dos formatos desde /sistema/llaves.
// - El admin abre la pantalla de llaves, ve la columna «Envoltura» y baja el CBOM de APEX (JSON) y CycloneDX 1.6.
// - Los nombres de archivo son apex-cbom-AAAA-MM-DD.json y apex-cbom-AAAA-MM-DD.cdx.json; el contenido se lee como JSON,
//   el CycloneDX trae bomFormat «CycloneDX» y specVersion «1.6», y ninguno trae material de llave (ni clave envuelta, ni privada).
// - axe en la pantalla de llaves a 1024 px, con el menú abierto. Solo lectura: no deja datos. Sin E2E_BASE_URL se omite.
import { expect, test, type Download, type Page } from "@playwright/test";
import { readFile } from "node:fs/promises";
import { axeViolations } from "../helpers/axe";
import { loginComo } from "../helpers/stack";

const ON_STACK = process.env.E2E_BASE_URL !== undefined;
// Nombres de campo que un CBOM nunca debe traer (se recorre el JSON entero) y cadenas que parecen material.
const FORBIDDEN_KEYS = /^(wrapped_?(key|material)|private_?key|secret_?key|seed|dek|kek|key_?material|key_?ref(erence)?)$/i;
const MATERIAL_VALUE = /^(vault:|apxw1.|apxk1.)|^[A-Za-z0-9+/_-]{120,}={0,2}$/;

/** Los problemas de material de llave encontrados en un JSON (ruta del campo; nunca el valor). */
function materialEn(value: unknown, path = "$"): string[] {
  if (typeof value === "string") return MATERIAL_VALUE.test(value) ? [`${path}: valor con forma de material`] : [];
  if (Array.isArray(value)) return value.flatMap((item, index) => materialEn(item, `${path}[${String(index)}]`));
  if (typeof value === "object" && value !== null) {
    return Object.entries(value).flatMap(([key, item]) => [...(FORBIDDEN_KEYS.test(key) ? [`${path}.${key}: campo prohibido`] : []), ...materialEn(item, `${path}.${key}`)]);
  }
  return [];
}

async function leer(download: Download): Promise<string> {
  const path = await download.path();
  return readFile(path, "utf8");
}

async function exportar(page: Page, opcion: string): Promise<Download> {
  const descarga = page.waitForEvent("download");
  await page.getByRole("button", { name: "Exportar CBOM" }).click();
  await page.getByRole("menuitem", { name: opcion }).click();
  return descarga;
}

test.describe("CBOM en dos formatos, contra el stack", () => {
  test.skip(!ON_STACK, "solo contra el stack (E2E_BASE_URL); en preview no hay api");

  test("el admin baja el CBOM de APEX y el CycloneDX sin material de llave", async ({ page }) => {
    await page.setViewportSize({ width: 1024, height: 800 });
    await loginComo(page);
    await page.goto("/sistema/llaves");

    const inventario = page.getByRole("table", { name: "Inventario de llaves" });
    await expect(inventario.getByRole("columnheader", { name: "Envoltura" })).toBeVisible();
    expect(await page.content()).not.toContain("vault:");

    await page.getByRole("button", { name: "Exportar CBOM" }).click();
    await expect(page.getByRole("menuitem")).toHaveCount(2);
    expect(await axeViolations(page)).toEqual([]);
    await page.keyboard.press("Escape");
    await expect(page.getByRole("menu")).toBeHidden();

    const apex = await exportar(page, "CBOM de APEX (JSON)");
    expect(apex.suggestedFilename()).toMatch(/^apex-cbom-\d{4}-\d{2}-\d{2}\.json$/);
    const apexText = await leer(apex);
    expect(materialEn(JSON.parse(apexText) as unknown)).toEqual([]);

    const cdx = await exportar(page, "CycloneDX 1.6 (JSON)");
    expect(cdx.suggestedFilename()).toMatch(/^apex-cbom-\d{4}-\d{2}-\d{2}\.cdx\.json$/);
    const cdxText = await leer(cdx);
    const bom = JSON.parse(cdxText) as { bomFormat?: string; specVersion?: string };
    expect(materialEn(bom)).toEqual([]);
    expect(bom.bomFormat).toBe("CycloneDX");
    expect(bom.specVersion).toBe("1.6");

    await expect(page.getByRole("alert")).toHaveCount(0);
  });
});
