// S10-D5 (US-195 CA1, US-194 CA4): el disparador de récord y el canal push en las reglas.
import { describe, expect, it } from "vitest";
import {
  CHANNEL_LABELS,
  RULE_CHANNELS,
  RULE_TRIGGERS,
  TEMPLATE_VARIABLES,
  ruleFormSchema,
  ruleRowSchema,
  ruleWhenText,
  toOffsetDays,
} from "./adminSchemas";
import { NOTIFICATION_CHANNELS, NOTIFICATION_ROW_CHANNELS } from "./schemas";

const ROW = {
  id: "r1",
  name: "Récord nuevo",
  trigger: "personal_record_set",
  offset_days: 0,
  channel: "push",
  template_id: "t1",
  is_active: true,
  created_at: "2026-11-21T10:00:00Z",
  updated_at: "2026-11-21T10:00:00Z",
};

describe("reglas con récord y push", () => {
  it("el disparador y el canal nuevos son válidos en una fila del api", () => {
    expect(ruleRowSchema.safeParse(ROW).success).toBe(true);
  });

  it("las preferencias del socio siguen sin push, los avisos lo admiten y cada canal de una regla tiene su etiqueta", () => {
    expect(NOTIFICATION_CHANNELS).not.toContain("push");
    expect(NOTIFICATION_ROW_CHANNELS).toContain("push");
    expect(RULE_CHANNELS).toContain("push");
    for (const channel of RULE_CHANNELS) expect(CHANNEL_LABELS[channel]).toBeTruthy();
    expect(RULE_TRIGGERS).toContain("personal_record_set");
  });

  it("las variables de una plantilla incluyen las del récord", () => {
    expect(TEMPLATE_VARIABLES).toEqual(["nombre", "plan", "vence", "dias", "movimiento", "marca"]);
  });

  it("el texto de cuándo dice que sale al registrar el récord", () => {
    expect(ruleWhenText({ trigger: "personal_record_set", offset_days: 0 })).toBe("al registrar el récord");
  });

  it("el desfase de una regla de récord es 0 y nunca -0", () => {
    expect(Object.is(toOffsetDays("personal_record_set", "0"), 0)).toBe(true);
  });

  const form = { name: "Récord", trigger: "personal_record_set", days: "0", channel: "push", template_id: "t1", is_active: true };

  it("acepta récord con push y 0 días", () => {
    expect(ruleFormSchema.safeParse(form).success).toBe(true);
  });

  it.each([
    [{ channel: "email" }, "channel"],
    [{ channel: "whatsapp_link" }, "channel"],
    [{ days: "3" }, "days"],
  ])("rechaza récord con %j en %s", (change, path) => {
    const result = ruleFormSchema.safeParse({ ...form, ...change });
    expect(result.success).toBe(false);
    expect(result.error?.issues.map((issue) => issue.path.join("."))).toEqual([path]);
  });
});
