// S10-F1 · US-187, US-188: datos y montaje de prueba del portal del socio.
// - Las filas imitan MeSummaryOut, MePlanOut, MeWodOut y MePaymentOut del contrato (S10-B1, S10-B2): nunca el motivo de una anulación
//   ni quién registró el pago.
// - El «hoy» de las pruebas es 2026-10-20 (martes) en Bogotá: `freezeToday` fija solo Date, así los temporizadores y las promesas siguen reales.
import { QueryClientProvider, type QueryClient } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactElement } from "react";
import { MemoryRouter, useLocation } from "react-router";
import type { components } from "../core/api/types";
import { RoleProvider } from "../core/auth";
import { mockApi, testQueryClient, type MockHandler, type MockReply, type RecordedCall } from "./server";

export type PortalSummaryFixture = components["schemas"]["MeSummaryOut"];
export type PortalPlanFixture = components["schemas"]["MePlanOut"];
export type PortalWodFixture = components["schemas"]["MeWodOut"];
export type PortalPaymentFixture = components["schemas"]["MePaymentOut"];
export type PortalResultFixture = components["schemas"]["MeResultRow"];
export type PortalBenchmarkFixture = components["schemas"]["MeBenchmarkSeriesOut"];
export type PortalMetricFixture = components["schemas"]["MeMetricOut"];
export type PortalRecordFixture = components["schemas"]["MeRecordOut"];
export type PortalRmFixture = components["schemas"]["MeRmOut"];
export type PortalProfileFixture = components["schemas"]["MeProfileOut"];
export type PortalBenchmarkRowFixture = components["schemas"]["MeBenchmarkRowOut"];

export const SUMMARY_PATH = "/me/summary";
export const WOD_TODAY_PATH = "/me/wod-today";
export const PAYMENTS_PATH = "/me/payments";
export const WOD_ID = "b0b0b0b0-0000-4000-8000-000000000001";
export const BENCHMARK_ID = "c0c0c0c0-0000-4000-8000-000000000001";
export const RESULTS_PATH = "/me/results";
export const RECORDS_PATH = "/me/records";
export const RMS_PATH = "/me/rms";
export const BENCHMARKS_PATH = "/me/benchmarks";
export const METRICS_PATH = "/me/metrics";
export const PROFILE_PATH = "/me";
export const PASSWORD_PATH = "/me/password";
export const benchmarkPath = (benchmarkId: string): string => `/me/benchmarks/${benchmarkId}`;
export const receiptPath = (paymentId: string): string => `${PAYMENTS_PATH}/${paymentId}/receipt.pdf`;

/** Martes 20 de octubre de 2026, 10:00 en Bogotá. */
export const TODAY_ISO = "2026-10-20T15:00:00Z";

export function freezeToday(): void {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date(TODAY_ISO));
}

export const paymentId = (n: number): string => `a0a0a0a0-0000-4000-8000-${String(n).padStart(12, "0")}`;

export function plan(overrides: Partial<PortalPlanFixture> = {}): PortalPlanFixture {
  return {
    plan_name: "Mensual",
    status: "active",
    start_date: "2026-09-29",
    end_date: "2026-10-28",
    classes_remaining: null,
    agreed_price_cop: 120_000,
    paid_cop: 120_000,
    ...overrides,
  };
}

export function summary(overrides: Partial<PortalSummaryFixture> = {}): PortalSummaryFixture {
  return {
    first_name: "Laura",
    status: "active",
    membership: plan(),
    future_membership: null,
    balance_cop: null,
    last_payment: { amount_cop: 120_000, method: "nequi", paid_at: "2026-10-02T15:00:00Z" },
    payment_methods: [],
    wod_today: null,
    my_result: null,
    ...overrides,
  };
}

export const NEQUI_METHODS: PortalSummaryFixture["payment_methods"] = [
  { code: "cash", label: "Efectivo", hint: "En el box, en la recepción" },
  { code: "nequi", label: "Nequi", hint: "Al 300 000 0000" },
  { code: "breb", label: "Bre-B", hint: "Llave @apexbox" },
];

export function wod(overrides: Partial<PortalWodFixture> = {}): PortalWodFixture {
  return {
    id: WOD_ID,
    date: "2026-10-20",
    title: "Helen",
    score_type: "time",
    time_cap_s: null,
    description: "3 rondas por tiempo: run 400 m, 21 KB swing, 12 pull-up",
    benchmark_id: BENCHMARK_ID,
    benchmark_name: "Helen",
    movements: [],
    ...overrides,
  };
}

/** Un resultado propio (MeResultRow): por defecto «Helen» de hoy, 11:42 RX, por validar. */
export function meResult(n: number, overrides: Partial<PortalResultFixture> = {}): PortalResultFixture {
  return {
    id: `d0d0d0d0-0000-4000-8000-${String(n).padStart(12, "0")}`,
    wod_id: WOD_ID,
    wod_title: "Helen",
    wod_date: "2026-10-20",
    score_type: "time",
    level: "rx",
    seconds: 702,
    rounds: null,
    reps: null,
    load_g: null,
    capped: false,
    status: "pending",
    reject_reason: null,
    ...overrides,
  };
}

/** La serie de un benchmark propio (GET /me/benchmarks/{id}): un intento, el mejor. */
export function benchmarkSeries(overrides: Partial<PortalBenchmarkFixture> = {}): PortalBenchmarkFixture {
  return {
    benchmark_id: BENCHMARK_ID,
    name: "Helen",
    score_type: "time",
    truncated: false,
    attempts: [{ level: "rx", seconds: 730, rounds: null, reps: null, load_g: null, capped: false, wod_id: "b0b0b0b0-0000-4000-8000-000000000009", wod_date: "2026-03-12", is_best: true, level_changed: false }],
    ...overrides,
  };
}

/** Una medida propia en claro (MeMetricOut): por defecto 61,8 kg del 12 oct, registrada por el socio. */
export function meMetric(overrides: Partial<PortalMetricFixture> = {}): PortalMetricFixture {
  return { measured_on: "2026-10-12", weight_g: 61_800, height_cm: null, body_fat_pct: null, notes: null, recorded_by_me: true, ...overrides };
}

/** Mis datos (MeProfileOut): documento ENMASCARADO, el resto en claro; con autorización de datos del 12 mar 2026. */
export function meProfile(overrides: Partial<PortalProfileFixture> = {}): PortalProfileFixture {
  return {
    first_name: "Laura",
    last_name: "Gómez",
    sex: "F",
    document_type: "CC",
    document: "CC •••• 4321", // formato real de members.rules._mask_document: el tipo ya viene dentro
    birth_date: "1994-05-17",
    phone: "3105550221",
    email: "laura@correo.com",
    emergency_contact: { name: "Marta Gómez", phone: "3115550008", relationship: "madre" },
    member_since: "2026-03-04T15:00:00Z",
    data_consent_at: "2026-03-12T15:00:00Z",
    ...overrides,
  };
}

/** Un récord propio (MeRecordOut): por defecto Back Squat 1RM de 85 kg, vigente. */
export function meRecord(n: number, overrides: Partial<PortalRecordFixture> = {}): PortalRecordFixture {
  return {
    id: `e0e0e0e0-0000-4000-8000-${String(n).padStart(12, "0")}`,
    kind: "rm",
    movement_id: "f0f0f0f0-0000-4000-8000-000000000001",
    movement_name: "Back Squat",
    benchmark_id: null,
    benchmark_name: null,
    score_type: null,
    value_g: 85_000,
    level: null,
    seconds: null,
    rounds: null,
    reps: null,
    load_g: null,
    capped: false,
    achieved_on: "2026-10-19",
    source: "manual",
    wod_id: null,
    is_current: true,
    ...overrides,
  };
}

/** El RM vigente de un movimiento (MeRmOut). */
export function meRm(n: number, overrides: Partial<PortalRmFixture> = {}): PortalRmFixture {
  return {
    movement_id: `f0f0f0f0-0000-4000-8000-${String(n).padStart(12, "0")}`,
    movement_name: "Back Squat",
    record_id: `e0e0e0e0-0000-4000-8000-${String(n).padStart(12, "0")}`,
    value_g: 85_000,
    source: "manual",
    achieved_on: "2026-10-19",
    ...overrides,
  };
}

/** Una fila de «Benchmarks» (MeBenchmarkRowOut): Helen, mejor 11:42 RX. */
export function meBenchmarkRow(overrides: Partial<PortalBenchmarkRowFixture> = {}): PortalBenchmarkRowFixture {
  return {
    benchmark_id: BENCHMARK_ID,
    name: "Helen",
    score_type: "time",
    attempts: 2,
    best: { level: "rx", seconds: 702, rounds: null, reps: null, load_g: null, capped: false },
    last_on: "2026-10-20",
    ...overrides,
  };
}

/** Un pago propio (MePaymentOut): el 2 oct 2026 por Nequi, $ 120.000, plan Mensual. */
export function payment(n: number, overrides: Partial<PortalPaymentFixture> = {}): PortalPaymentFixture {
  return {
    id: paymentId(n),
    paid_at: "2026-10-02T15:00:00Z",
    amount_cop: 120_000,
    method: "nequi",
    reference: null,
    voided: false,
    plan_name: "Mensual",
    ...overrides,
  };
}

/** La página de una lista según el limit y el offset pedidos: corta `rows` como lo haría el api. */
export function sliceReply(call: RecordedCall, rows: readonly unknown[]): MockReply {
  const url = new URL(call.url, "http://apex.test");
  const limit = Number(url.searchParams.get("limit"));
  const offset = Number(url.searchParams.get("offset"));
  return { status: 200, body: { items: rows.slice(offset, offset + limit), total: rows.length, limit, offset } };
}

export const apiError = (status: number, code: string, headers?: Record<string, string>): MockReply => ({
  status,
  body: { error: { code, message: "Mensaje del api." } },
  ...(headers ? { headers } : {}),
});

function Where() {
  const location = useLocation();
  // <span> y no <output>: <output> tiene el rol «status» y chocaba con el «Cargando…» de la pantalla.
  return <span data-testid="where">{`${location.pathname}${location.search}`}</span>;
}

export type PortalHandlers = Record<string, MockHandler>;

export interface RenderPortalOptions {
  handlers?: PortalHandlers;
  queryClient?: QueryClient;
  route?: string;
}

/** Monta una pantalla del portal con rol socio, caché de prueba, router y la API simulada; `where` muestra la URL. */
export function renderPortal(ui: ReactElement, options: RenderPortalOptions = {}) {
  const { handlers = {}, queryClient = testQueryClient(), route = "/mi" } = options;
  const mock = mockApi(handlers);
  const view = render(
    <QueryClientProvider client={queryClient}>
      <RoleProvider value="member">
        <MemoryRouter initialEntries={[route]}>
          {ui}
          <Where />
        </MemoryRouter>
      </RoleProvider>
    </QueryClientProvider>,
  );
  return { mock, queryClient, user: userEvent.setup(), ...view };
}

// S10-F5 (US-193, US-194): avisos recibidos, canales y suscripción push.
export type PortalChannelsFixture = components["schemas"]["MeChannelsOut"];
export type PortalNoticeFixture = components["schemas"]["MeNotificationOut"];
export const CHANNELS_PATH = "/me/channels";
export const NOTICES_PATH = "/me/notifications";
export const PUSH_KEY_PATH = "/me/push-public-key";
export const PUSH_SUBSCRIPTION_PATH = "/me/push-subscription";
/** Una llave VAPID pública ficticia (base64url de 65 bytes, como las reales). */
export const FAKE_VAPID_KEY = "BEl62iUYgUivxIkv69yViEuiBIa-Ib9-SkvMeAtA3LFgDzkrxZJjSgSnfckjBJuBkr3qBUYIHBQFLXYp5Nksh8U";

/** Los canales del socio: WhatsApp activo y rigiendo, correo apagado y, sin suscripción viva, sin la fila de push. */
export function meChannels(overrides: Partial<PortalChannelsFixture> = {}): PortalChannelsFixture {
  return {
    channels: [
      { channel: "email", active: false, effective: false },
      { channel: "whatsapp_link", active: true, effective: true },
    ],
    has_consent: true,
    ...overrides,
  };
}

/** Un aviso recibido por push el 20 oct 2026, 07:00 en Bogotá. */
export function meNotice(n: number, overrides: Partial<PortalNoticeFixture> = {}): PortalNoticeFixture {
  return {
    id: `d0d0d0d0-0000-4000-8000-${String(n).padStart(12, "0")}`,
    target_date: "2026-10-28",
    channel: "push",
    sent_at: "2026-10-20T12:00:00Z",
    body: `Tu plan Mensual vence el 28 de octubre. (${String(n)})`,
    ...overrides,
  };
}
