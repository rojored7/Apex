// S2-F5: esquemas de los formularios de configuración con los rangos del api (N-18) y el
// paso de un 422 con `field = "value.<campo>"` al campo del formulario.
import { ApiError } from "../../core/api/errors";
import { applyApiFieldError, channelsSettingsSchema, cryptoKeySchema, gymSettingsSchema, membershipsSettingsSchema, paymentMethodsSettingsSchema, privacySettingsSchema } from "./schemas";

const GYM = { name: "APEX", nit: "", address: "", city: "", phone: "", whatsapp: "", email: "" };
const PRIVACY = { policy_version: "2026-10", policy_text: "Autorizo el tratamiento.", retention_years: "5", consent_required_from: "" };
const MEMBERSHIPS = { expiring_days: "7", max_freeze_days_per_membership: "30", max_freezes_per_membership: "2", max_retroactive_days: "7" };

interface ParseLike {
  success: boolean;
  error?: { issues: { path: PropertyKey[]; message: string }[] };
}

function firstMessage(result: ParseLike, field: string): string | undefined {
  return result.error?.issues.find((issue) => issue.path[0] === field)?.message;
}

const NIT_MESSAGE = "El NIT no es válido. Usa solo dígitos y, si tiene, un guion con el dígito de verificación: 901234567-8.";

describe("gymSettingsSchema", () => {
  it("acepta el nombre solo y recorta espacios", () => {
    const result = gymSettingsSchema.safeParse({ ...GYM, name: "  APEX CrossFit  " });

    expect(result.success && result.data.name).toBe("APEX CrossFit");
  });

  it.each([
    ["name", "", "Escribe el nombre del gimnasio."],
    ["name", "   ", "Escribe el nombre del gimnasio."],
    ["name", "x".repeat(81), "El nombre admite hasta 80 caracteres."],
    ["nit", "90123A", NIT_MESSAGE],
    ["nit", "901234567-89", NIT_MESSAGE],
    ["nit", "12345678901234-5", "El NIT admite hasta 15 caracteres."],
    ["address", "x".repeat(121), "La dirección admite hasta 120 caracteres."],
    ["city", "x".repeat(61), "La ciudad admite hasta 60 caracteres."],
    ["phone", "3".repeat(21), "El teléfono admite hasta 20 caracteres."],
    ["whatsapp", "3".repeat(21), "El WhatsApp admite hasta 20 caracteres."],
    ["email", "box@", "El correo no es válido. Escríbelo completo, por ejemplo box@ejemplo.com."],
  ])("rechaza %s = %j con un mensaje claro", (field, value, message) => {
    const result = gymSettingsSchema.safeParse({ ...GYM, [field]: value });

    expect(result.success).toBe(false);
    expect(firstMessage(result, field)).toBe(message);
  });

  it.each(["901234567-8", "901234567", "123456789012345"])("acepta el NIT %s", (nit) => {
    expect(gymSettingsSchema.safeParse({ ...GYM, nit }).success).toBe(true);
  });

  it("acepta los campos opcionales vacíos y un correo válido", () => {
    expect(gymSettingsSchema.safeParse({ ...GYM, email: "Box@Ejemplo.com" }).success).toBe(true);
    expect(gymSettingsSchema.safeParse(GYM).success).toBe(true);
  });
});

describe("privacySettingsSchema", () => {
  it("acepta una política completa", () => {
    expect(privacySettingsSchema.safeParse({ ...PRIVACY, consent_required_from: "2026-11-01" }).success).toBe(true);
  });

  it.each([
    ["policy_version", "", "Escribe la versión de la política, por ejemplo 2026-10."],
    ["policy_version", "v".repeat(21), "La versión admite hasta 20 caracteres."],
    ["policy_text", "  ", "Escribe o pega el texto de la política."],
    ["policy_text", "x".repeat(20_001), "El texto supera los 20.000 caracteres. Acórtalo antes de guardar."],
    ["retention_years", "0", "Escribe un número entre 1 y 20."],
    ["retention_years", "21", "Escribe un número entre 1 y 20."],
    ["retention_years", "5.5", "Escribe un número entero, sin decimales ni signos."],
    ["retention_years", "", "Escribe un número."],
    ["consent_required_from", "2026-02-30", "Escribe una fecha válida o deja el campo vacío."],
    ["consent_required_from", "el lunes", "Escribe una fecha válida o deja el campo vacío."],
  ])("rechaza %s = %j", (field, value, message) => {
    const result = privacySettingsSchema.safeParse({ ...PRIVACY, [field]: value });

    expect(result.success).toBe(false);
    expect(firstMessage(result, field)).toBe(message);
  });
});

describe("membershipsSettingsSchema", () => {
  it("acepta los valores por defecto", () => {
    expect(membershipsSettingsSchema.safeParse(MEMBERSHIPS).success).toBe(true);
  });

  it.each([
    ["expiring_days", "0", "Escribe un número entre 1 y 30."],
    ["expiring_days", "31", "Escribe un número entre 1 y 30."],
    ["expiring_days", "7.5", "Escribe un número entero, sin decimales ni signos."],
    ["expiring_days", "-1", "Escribe un número entero, sin decimales ni signos."],
    ["max_freeze_days_per_membership", "181", "Escribe un número entre 0 y 180."],
    ["max_freezes_per_membership", "13", "Escribe un número entre 0 y 12."],
    ["max_retroactive_days", "31", "Escribe un número entre 0 y 30."],
    ["max_retroactive_days", "", "Escribe un número."],
  ])("rechaza %s = %j", (field, value, message) => {
    const result = membershipsSettingsSchema.safeParse({ ...MEMBERSHIPS, [field]: value });

    expect(result.success).toBe(false);
    expect(firstMessage(result, field)).toBe(message);
  });

  it.each([
    ["expiring_days", "1"],
    ["expiring_days", "30"],
    ["max_freeze_days_per_membership", "0"],
    ["max_freezes_per_membership", "12"],
    ["max_retroactive_days", "0"],
  ])("acepta el borde %s = %s", (field, value) => {
    expect(membershipsSettingsSchema.safeParse({ ...MEMBERSHIPS, [field]: value }).success).toBe(true);
  });
});

describe("applyApiFieldError", () => {
  function fakeForm(values: Record<string, string>) {
    const setError = vi.fn();
    return { setError, getValues: () => values };
  }

  const invalid = (field?: string, status = 422) =>
    new ApiError({ status, code: "invalid_settings", message: `El campo ${field ?? "x"} no es válido.`, field });

  it("quita el prefijo value. y marca el campo con el mensaje del api", () => {
    const form = fakeForm({ email: "x" });

    expect(applyApiFieldError(form as never, invalid("value.email"))).toBe(true);
    expect(form.setError).toHaveBeenCalledWith("email", { type: "server", message: "El campo value.email no es válido." }, { shouldFocus: true });
  });

  it("usa el mensaje propio del campo cuando se le da", () => {
    const form = fakeForm({ name: "" });

    applyApiFieldError(form as never, invalid("value.name"), { name: "Revisa el nombre." });

    expect(form.setError).toHaveBeenCalledWith("name", { type: "server", message: "Revisa el nombre." }, { shouldFocus: true });
  });

  it("acepta un field sin prefijo", () => {
    const form = fakeForm({ nit: "" });

    expect(applyApiFieldError(form as never, invalid("nit"))).toBe(true);
  });

  it.each([
    ["un campo que el formulario no tiene", invalid("value.otro")],
    ["un 422 sin field", invalid(undefined)],
    ["un error que no es 422", invalid("value.name", 409)],
    ["algo que no es ApiError", new Error("x")],
  ])("no marca nada con %s", (_, error) => {
    const form = fakeForm({ name: "" });

    expect(applyApiFieldError(form as never, error)).toBe(false);
    expect(form.setError).not.toHaveBeenCalled();
  });
});

describe("applyApiFieldError con campos anidados (S3-F4, `value.<code>.label`)", () => {
  function nestedForm(values: Record<string, unknown>) {
    const setError = vi.fn();
    return { setError, getValues: () => values };
  }

  const invalid = (field: string) => new ApiError({ status: 422, code: "validation_error", message: "La etiqueta ya está en uso.", field });

  it("marca el campo anidado si existe en el formulario", () => {
    const form = nestedForm({ nequi: { label: "Nequi", hint: "" } });

    expect(applyApiFieldError(form as never, invalid("value.nequi.label"), { "nequi.label": "Cámbialo." })).toBe(true);
    expect(form.setError).toHaveBeenCalledWith("nequi.label", { type: "server", message: "Cámbialo." }, { shouldFocus: true });
  });

  it.each(["value.card.label", "value.nequi.icon", "value.nequi.label.extra"])("no marca %s, que el formulario no tiene", (field) => {
    const form = nestedForm({ nequi: { label: "Nequi", hint: "" } });

    expect(applyApiFieldError(form as never, invalid(field))).toBe(false);
    expect(form.setError).not.toHaveBeenCalled();
  });
});

describe("paymentMethodsSettingsSchema (S3-F4, D24, S3-D55)", () => {
  const VALUES = { cash: { label: "Efectivo", hint: "" }, nequi: { label: "Nequi", hint: "Número de transacción" }, breb: { label: "Bre-B", hint: "" } };

  it("acepta las tres etiquetas y las recorta", () => {
    expect(paymentMethodsSettingsSchema.parse({ ...VALUES, cash: { label: "  Caja  ", hint: " " } })).toEqual({ ...VALUES, cash: { label: "Caja", hint: "" } });
  });

  it.each([
    ["vacía", { ...VALUES, cash: { label: "  ", hint: "" } }, "cash.label", "Escribe el nombre del medio de pago."],
    ["de 31", { ...VALUES, breb: { label: "B".repeat(31), hint: "" } }, "breb.label", "El nombre admite hasta 30 caracteres."],
    ["con ayuda de 121", { ...VALUES, nequi: { label: "Nequi", hint: "h".repeat(121) } }, "nequi.hint", "La ayuda admite hasta 120 caracteres."],
    ["repetida sin distinguir mayúsculas", { ...VALUES, breb: { label: "NEQUI ", hint: "" } }, "breb.label", "Ya hay otro medio con este nombre. Usa uno distinto."],
  ])("una etiqueta %s marca su campo", (_case, values, path, message) => {
    const result = paymentMethodsSettingsSchema.safeParse(values);

    expect(result.success).toBe(false);
    expect(result.error?.issues.map((issue) => [issue.path.join("."), issue.message])).toEqual([[path, message]]);
  });
});

describe("channelsSettingsSchema · objetos anidados estrictos (V10, LOW 5)", () => {
  const valid = {
    email: { enabled: true, sender_name: "APEX", reply_to: "" },
    whatsapp: { enabled: true, country_code: "57" },
    telegram: { enabled: false },
    push: { enabled: false, send_interval_s: 300 },
  };

  it("acepta la forma del contrato", () => {
    expect(channelsSettingsSchema.safeParse(valid).success).toBe(true);
  });

  it.each(["email", "whatsapp", "telegram", "push"] as const)("rechaza una clave de más en %s", (channel) => {
    expect(channelsSettingsSchema.safeParse({ ...valid, [channel]: { ...valid[channel], extra: 1 } }).success).toBe(false);
  });
});

describe("cryptoKeySchema · wrap_algorithm (S10-K1, S10-D49)", () => {
  const KEY = {
    id: "11111111-1111-4111-8111-111111111111",
    purpose: "encrypt",
    data_class: "member.document",
    algorithm: "A256GCM",
    version: 1,
    state: "active",
    provider: "local",
    wrap_algorithm: "A256GCMKW",
    created_at: "2026-03-02T15:00:00Z",
    rotated_at: null,
    age_days: 3,
    records_count: 1,
  };

  it.each(["A256GCMKW", "transit-aes256-gcm96", "ML-KEM-768", "reference"])("acepta %s", (wrap_algorithm) => {
    expect(cryptoKeySchema.safeParse({ ...KEY, wrap_algorithm }).success).toBe(true);
  });

  it("rechaza un valor fuera del vocabulario y una llave sin el campo", () => {
    expect(cryptoKeySchema.safeParse({ ...KEY, wrap_algorithm: "otra" }).success).toBe(false);
    const sin: Partial<typeof KEY> = { ...KEY };
    delete sin.wrap_algorithm;
    expect(cryptoKeySchema.safeParse(sin).success).toBe(false);
  });
});

describe("cryptoKeySchema · propósito kem (S10-K2, S10-D50)", () => {
  const KEM = {
    id: "22222222-2222-4222-8222-222222222222",
    purpose: "kem",
    data_class: "key.wrap",
    algorithm: "ML-KEM-768",
    version: 1,
    state: "active",
    provider: "local",
    wrap_algorithm: "A256GCMKW",
    created_at: "2026-03-02T15:00:00Z",
    rotated_at: null,
    age_days: 1,
    records_count: 0,
  };

  it("acepta la fila kem del inventario y rotula el propósito", async () => {
    expect(cryptoKeySchema.safeParse(KEM).success).toBe(true);
    const { PURPOSE_LABELS, canRotate } = await import("./cryptoLabels");
    expect(PURPOSE_LABELS.kem).toBe("Envoltura ML-KEM");
    expect(canRotate(KEM as Parameters<typeof canRotate>[0])).toBe(false);
  });

  it("rechaza un propósito desconocido y un campo de más (público, material)", () => {
    expect(cryptoKeySchema.safeParse({ ...KEM, purpose: "otra" }).success).toBe(false);
    expect(cryptoKeySchema.safeParse({ ...KEM, public_key: "AAAA" }).success).toBe(false);
  });
});
