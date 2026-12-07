// S2-D23 (US-067, US-053): única tabla de rutas del front. La consumen routes.tsx (árbol de
// React Router), core/auth/routeAccess.ts (guardas, homeFor, safeNext) y, a través de este,
// layouts/nav.ts. src/config/routes.reference.ts es su oráculo escrito a mano desde
// docs/design/ROUTES.md y src/routes.test.ts compara las dos.
// - `access`: "public" (sin sesión), "session" (cualquier rol con sesión) o la acción de la
//   matriz de US-040. El front oculta; cada endpoint vuelve a verificar el rol (RN-15).
// - `load`: la página se descarga solo al visitar la ruta (US-067, criterio 3).
// - Sin `load` (versiones futuras) la ruta no se registra y da 404 sin descargar nada. S3-F1:
//   /socios/:id (ficha) y /socios/:id/editar ya tienen página. L1 de la revisión general del
//   Sprint 2: se quitó `pending` (PendingPage, "Disponible pronto"), código muerto desde S2-F7.
import type { ComponentType } from "react";
import type { Action } from "../core/auth/permissions";
import type { Feature } from "./features";

export type RouteLayout = "access" | "panel" | "portal" | "gym" | "tv";
/** `public`: sin sesión; `session`: cualquier rol con sesión; si no, la acción de la matriz. */
export type RouteAccess = "public" | "session" | Action;

export interface RouteDef {
  /**
   * Ruta completa ("/socios/:id/membresias"). La hija índice (E14) lleva "" y no repite la de su
   * padre: la clave de una ruta es (parent, path), ver routeKey.
   */
  path: string;
  title: string;
  feature?: Feature;
  access: RouteAccess;
  layout: RouteLayout;
  /**
   * S3-F3 (E3, S3-D65): ruta completa del padre. La hija se pinta dentro del `<Outlet />` de la
   * página del padre; hereda `layout` y `feature` y, si no declara uno, el `access` (childRoute).
   */
  parent?: string;
  /** Página diferida; sin `load` la ruta no se registra (404). */
  load?: () => Promise<{ default: ComponentType }>;
}

type Extra = Pick<RouteDef, "load">;

const route = (path: string, title: string, feature: Feature, access: RouteAccess, layout: RouteLayout, extra: Extra = {}): RouteDef =>
  Object.freeze({ path, title, feature, access, layout, ...extra });

export interface ChildExtra {
  /** Sin él, la hija hereda el acceso del padre. */
  access?: RouteAccess;
  /**
   * S3-F7: la feature propia de la hija (la pestaña Membresías de la ficha es de `memberships`). Sin
   * ella hereda la del padre. Con la suya deshabilitada la hija no se registra (routes.tsx).
   */
  feature?: Feature;
  load?: RouteDef["load"];
}

/**
 * S3-F3 (E3, E14): una ruta hija de `parent`. `path` es la ruta completa de la hija, o "" para la
 * hija índice (la que se pinta en la ruta del padre).
 */
export function childRoute(parent: RouteDef, path: string, title: string, extra: ChildExtra = {}): RouteDef {
  const { access = parent.access, feature = parent.feature, load } = extra;
  return Object.freeze({
    path,
    title,
    ...(feature ? { feature } : {}),
    access,
    layout: parent.layout,
    parent: parent.path,
    ...(load ? { load } : {}),
  });
}

/** Lo que identifica una ruta: su path y, si es hija, su padre. */
export interface RouteKeyFields {
  path: string;
  parent?: string | undefined;
}

/** E14: clave única de una ruta en la tabla, (parent, path). */
export function routeKey(def: RouteKeyFields): string {
  return `${def.parent ?? ""} ${def.path}`;
}

/** La ruta completa que abre esta definición: la del padre para la hija índice. */
export function fullPathOf(def: RouteKeyFields): string {
  return def.path === "" && def.parent !== undefined ? def.parent : def.path;
}

/** S3-F1: la ficha del socio, padre de sus pestañas (Datos, Membresías y Pagos; S3-F7). */
const MEMBER_DETAIL = route("/socios/:id", "Ficha del socio", "members", "members.view", "panel", {
  load: () => import("../features/members/pages/MemberDetailPage"),
});

export const ROUTE_TABLE: readonly RouteDef[] = Object.freeze([
  // Acceso (sin sesión): login (S2-F3), recuperación y restablecimiento (S2-F4a).
  route("/login", "Iniciar sesión", "auth", "public", "access", { load: () => import("../features/auth/pages/LoginPage") }),
  route("/recuperar", "Olvidé mi contraseña", "auth", "public", "access", { load: () => import("../features/auth/pages/ForgotPage") }),
  route("/restablecer/:token", "Nueva contraseña", "auth", "public", "access", { load: () => import("../features/auth/pages/ResetPage") }),
  route("/tv", "Pantalla del gimnasio", "tv", "public", "tv", { load: () => import("../features/tv/pages/TvPage") }),
  // DESIGN-GAP (S2-D18, S2-F4a): cambio de contraseña obligatorio con la tarjeta de ResetPage; no está
  // en las pantallas de docs/design/screens/.
  route("/cambiar-clave", "Cambiar contraseña", "auth", "session", "access", { load: () => import("../features/auth/pages/ChangePasswordPage") }),

  // Panel. Inicio mínima hasta GET /dashboard (S2-D25).
  route("/", "Inicio", "dashboard", "dashboard.view", "panel", { load: () => import("../features/dashboard/pages/InicioPage") }),
  // S2-F6: lista (US-070) y alta (US-069).
  route("/socios", "Socios", "members", "members.view", "panel", { load: () => import("../features/members/pages/MembersListPage") }),
  route("/socios/nuevo", "Nuevo socio", "members", "members.create", "panel", { load: () => import("../features/members/pages/MemberFormPage") }),
  // S3-F1 (US-073 a US-076, S2-D34): la ficha pinta sus pestañas en su <Outlet />; "Datos" es la
  // hija índice (E14: no repite el path). S3-F7 (S3-D65): Membresías y Pagos son hijas con su feature
  // y su acceso; la página vive en su feature y solo la tabla cruza.
  MEMBER_DETAIL,
  childRoute(MEMBER_DETAIL, "", "Datos", { load: () => import("../features/members/components/MemberDataTab") }),
  childRoute(MEMBER_DETAIL, "/socios/:id/membresias", "Membresías del socio", {
    feature: "memberships",
    access: "memberships.view",
    load: () => import("../features/memberships/components/MemberMembershipsTab"),
  }),
  childRoute(MEMBER_DETAIL, "/socios/:id/pagos", "Pagos del socio", {
    feature: "payments",
    access: "payments.view",
    load: () => import("../features/payments/components/MemberPaymentsTab"),
  }),
  // S4A-F2 (US-106, S4A-D30): Historial es hija de la feature members (el coach la ve) con
  // members.history.view; siempre la última pestaña (DESIGN.md, Tabs).
  childRoute(MEMBER_DETAIL, "/socios/:id/historial", "Historial", {
    access: "members.history.view",
    load: () => import("../features/members/components/MemberHistoryTab"),
  }),
  // S5-F3 (US-123, US-130, S3-D65): Avisos es hija de la ficha y de la feature notifications: canales del
  // socio e historial de sus avisos. La ficha la ve deshabilitada si la feature o el rol no la abren.
  childRoute(MEMBER_DETAIL, "/socios/:id/avisos", "Avisos del socio", {
    feature: "notifications",
    access: "notifications.view",
    load: () => import("../features/notifications/tabs/NotificationsTab"),
  }),
  // S6-F3 (US-150, S3-D65): Adjuntos es hija de la ficha y de la feature members (no hay feature aparte);
  // la tabla y la descarga viven en features/attachments y solo la ruta cruza.
  childRoute(MEMBER_DETAIL, "/socios/:id/adjuntos", "Adjuntos del socio", {
    access: "members.view",
    load: () => import("../features/attachments/pages/AttachmentsTab"),
  }),
  // S7-F5 (US-162, S3-D65): Asistencia es hija de la ficha y de la feature classes (admin y coach).
  childRoute(MEMBER_DETAIL, "/socios/:id/asistencia", "Asistencia del socio", {
    feature: "classes",
    access: "classes.view",
    load: () => import("../features/classes/tabs/MemberAttendanceTab"),
  }),
  // S8-F5 (US-173, S3-D65): Resultados es hija de la ficha y de la feature results (admin y coach).
  childRoute(MEMBER_DETAIL, "/socios/:id/resultados", "Resultados del socio", {
    feature: "results",
    access: "results.record",
    load: () => import("../features/results/tabs/MemberResultsTab"),
  }),
  // S9-F1 (US-184, S3-D65): Atleta es hija de la ficha y de la feature athletes (admin y coach).
  childRoute(MEMBER_DETAIL, "/socios/:id/atleta", "Perfil del atleta", {
    feature: "athletes",
    access: "athletes.view",
    load: () => import("../features/athletes/tabs/AthleteTab"),
  }),
  route("/socios/:id/editar", "Editar socio", "members", "members.update", "panel", { load: () => import("../features/members/pages/MemberFormPage") }),
  // S2-D26: /planes es solo admin en el front. S2-F7: lista (US-079) y alta (US-078).
  route("/planes", "Planes", "plans", "plans.view", "panel", { load: () => import("../features/plans/pages/PlansPage") }),
  // S3-F5: lista con filtros, resumen, congelar y anular (US-089 a US-092).
  route("/membresias", "Membresías", "memberships", "memberships.view", "panel", { load: () => import("../features/memberships/pages/MembershipsPage") }),
  // S3-F3: vender, primer pago y renovar (US-084, US-085, US-088).
  route("/membresias/vender", "Vender membresía", "memberships", "memberships.sell", "panel", { load: () => import("../features/memberships/pages/SellPage") }),
  route("/pagos", "Pagos", "payments", "payments.view", "panel", { load: () => import("../features/payments/pages/PaymentsPage") }),
  // S7-F3 (US-157): sesiones de la semana, admin y coach.
  route("/clases", "Clases", "classes", "classes.view", "panel", { load: () => import("../features/classes/pages/SessionsPage") }),
  // S7-F2 (US-155, US-158): horario semanal, solo admin.
  route("/clases/horario", "Horario", "classes", "classes.schedule", "panel", { load: () => import("../features/classes/pages/SchedulePage") }),
  // S7-F5 (US-162): asistencia por socio y resumen por semana, admin y coach.
  route("/clases/asistencia", "Asistencia", "classes", "classes.view", "panel", { load: () => import("../features/classes/pages/AttendancePage") }),
  // S7-F4 (US-159, US-161): check-in en modo tablet (S7-D24, S7-D41); faltaba la página, lo detectó el E2E de V5.
  route("/clases/:id/checkin", "Check-in", "classes", "classes.view", "gym", { load: () => import("../features/classes/pages/CheckInPage") }),
  route("/clases/:id/resultados", "Registro de resultados", "results", "results.record", "gym", { load: () => import("../features/results/pages/ResultsEntryPage") }),
  // S8-F1 (US-165, US-166): catálogo de movimientos y, en ?tab=benchmarks, de benchmarks.
  route("/movimientos", "Movimientos", "wods", "movements.view", "panel", { load: () => import("../features/wods/pages/MovementsPage") }),
  route("/wods", "WODs", "wods", "wods.view", "panel", { load: () => import("../features/wods/pages/WodListPage") }),
  route("/wods/nuevo", "Nuevo WOD", "wods", "wods.view", "panel", { load: () => import("../features/wods/pages/WodFormPage") }),
  route("/wods/:id", "WOD", "wods", "wods.view", "panel", { load: () => import("../features/wods/pages/WodDetailPage") }),
  route("/wods/:id/editar", "Editar WOD", "wods", "wods.view", "panel", { load: () => import("../features/wods/pages/WodFormPage") }),
  // S5-F1: por avisar hoy, abrir WhatsApp y omitir con motivo (US-127 a US-129).
  route("/avisos/hoy", "Por avisar hoy", "notifications", "notifications.view", "panel", { load: () => import("../features/notifications/pages/TodayPage") }),
  // S5-F2: reglas y plantillas (US-120, US-121; el coach las lee) e historial de envíos (US-130).
  route("/avisos/reglas", "Reglas y plantillas", "notifications", "notifications.view", "panel", { load: () => import("../features/notifications/pages/RulesPage") }),
  route("/avisos/historial", "Historial de envíos", "notifications", "notifications.view", "panel", { load: () => import("../features/notifications/pages/HistoryPage") }),
  // S2-F4a: lista y alta; la gestión (editar, bloquear, sesiones, reenviar) llega en S2-F4b.
  route("/sistema/usuarios", "Usuarios y roles", "users", "users.manage", "panel", { load: () => import("../features/system/pages/UsersPage") }),
  // S4A-F1: consulta, detalle sin descifrar y verificación de la cadena (US-102 a US-104, S4A-D31).
  route("/sistema/auditoria", "Auditoría", "audit", "audit.view", "panel", { load: () => import("../features/system/pages/AuditPage") }),
  // S6-F2: inventario, bitácora, trabajos, rotación y CBOM (US-143 a US-146).
  route("/sistema/llaves", "Llaves de cifrado", "crypto", "crypto.manage", "panel", { load: () => import("../features/system/pages/KeysPage") }),
  // S2-F5: Gimnasio, Privacidad y Membresías (S2-D15).
  route("/sistema/configuracion", "Configuración", "settings", "settings.manage", "panel", { load: () => import("../features/system/pages/ConfigPage") }),

  // Portal del socio (v1.0). S10-F1 a S10-F4 (US-187 a US-192): Inicio, Pagos, WODs, Progreso y Datos tienen página; Avisos llega con F5.
  route("/mi", "Inicio", "portal", "me.home.view", "portal", { load: () => import("../features/portal/pages/PortalHome") }),
  route("/mi/pagos", "Mis pagos", "portal", "me.payments.view", "portal", { load: () => import("../features/portal/pages/PortalPayments") }),
  route("/mi/wods", "Mis WODs", "portal", "me.wods.view", "portal", { load: () => import("../features/portal/pages/PortalWods") }),
  route("/mi/progreso", "Mi progreso", "portal", "me.progress.view", "portal", { load: () => import("../features/portal/pages/PortalProgress") }),
  route("/mi/datos", "Mis datos", "portal", "me.profile.update", "portal", { load: () => import("../features/portal/pages/PortalData") }),
  route("/mi/avisos", "Mis avisos", "portal", "me.notifications.manage", "portal", { load: () => import("../features/portal/pages/PortalNotices") }),
]);
