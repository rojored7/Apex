// S10-F5 (cobertura del portal): las frases de la membresía en el inicio.
import { classesText, daysLeft, daysLeftText, elapsedPercent, expiryText } from "./planFormat";

const TODAY = "2026-10-20";

describe("planFormat", () => {
  it("classesText: sin clases dice «No te quedan clases»; con una, singular; con varias, plural", () => {
    expect(classesText(0)).toBe("No te quedan clases");
    expect(classesText(-2)).toBe("No te quedan clases");
    expect(classesText(1)).toBe("Te queda 1 clase");
    expect(classesText(6)).toBe("Te quedan 6 clases");
  });

  it("expiryText: «Vence el» antes del fin y «Venció el» después", () => {
    expect(expiryText("2026-10-28", TODAY)).toBe("Vence el 28 oct 2026");
    expect(expiryText("2026-10-12", TODAY)).toBe("Venció el 12 oct 2026");
  });

  it("daysLeftText: vence hoy, falta 1 día, faltan N días y nada si ya venció", () => {
    expect(daysLeftText("2026-10-20", TODAY)).toBe("vence hoy");
    expect(daysLeftText("2026-10-21", TODAY)).toBe("falta 1 día");
    expect(daysLeftText("2026-10-28", TODAY)).toBe("faltan 8 días");
    expect(daysLeftText("2026-10-12", TODAY)).toBeNull();
    expect(daysLeft("2026-10-12", TODAY)).toBe(-8);
  });

  it("elapsedPercent: la mitad de la vigencia, el inicio y lo ya vencido", () => {
    expect(elapsedPercent("2026-10-11", "2026-10-20", "2026-10-15")).toBe(50);
    expect(elapsedPercent("2026-10-20", "2026-10-29", "2026-10-20")).toBe(10);
    expect(elapsedPercent("2026-09-01", "2026-09-30", TODAY)).toBe(100);
    expect(elapsedPercent("2026-11-01", "2026-11-30", TODAY)).toBe(0);
  });

  it("elapsedPercent: con fechas que no son civiles no inventa avance", () => {
    expect(elapsedPercent("no", "2026-10-28", TODAY)).toBe(0);
    expect(elapsedPercent("2026-10-01", "no", TODAY)).toBe(0);
  });
});
