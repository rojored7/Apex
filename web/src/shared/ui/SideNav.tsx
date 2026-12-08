// US-061 T5: menú lateral del panel.
// - Grupos con título en --text-section-title (Inicio va sin título).
// - El ítem activo lleva aria-current="page" y un indicador que no depende solo
//   del color: barra lateral y peso 700, además del fondo invertido. Una sola entrada es la página actual
//   (S10-D105): una entrada con consulta («WOD de hoy», `/wods?dia=hoy`) solo vale con su ruta exacta y su
//   consulta, y entonces la entrada de la misma ruta sin consulta («WODs») deja de estar activa.
// - Modo "inline" (escritorio y tablet) o "drawer" (celular): diálogo modal con el foco
//   atrapado; Escape, el botón de cerrar, el clic en el velo o elegir una entrada lo cierran,
//   y useFocusTrap devuelve el foco al botón que lo abrió.
// DESIGN-GAP: el diseño no dibuja el cajón en celular ni el modo plegado a iconos de tablet
// (768 a 1023 px); se siguen las pautas del desglose de US-061 (T3 y T5).
import { X } from "lucide-react";
import { Link, useLocation } from "react-router";
import type { NavGroup } from "../../layouts/nav";
import { useFocusTrap } from "../hooks/useFocusTrap";
import { cx } from "./cx";
import styles from "./SideNav.module.css";

export interface SideNavProps {
  groups: readonly NavGroup[];
  mode?: "inline" | "drawer";
  /** Solo en modo cajón. */
  open?: boolean;
  onClose?: () => void;
  id?: string;
}

const NAV_LABEL = "Menú principal";

interface CurrentLocation {
  pathname: string;
  search: string;
}

function splitTarget(to: string): { path: string; query: URLSearchParams } {
  const [path = "", query = ""] = to.split("?", 2);
  return { path, query: new URLSearchParams(query) };
}

function matchesWithQuery(to: string, location: CurrentLocation): boolean {
  const { path, query } = splitTarget(to);
  if (location.pathname !== path) return false;
  const current = new URLSearchParams(location.search);
  return [...query.entries()].every(([key, value]) => current.get(key) === value);
}

function matchesPath(path: string, pathname: string): boolean {
  if (path === "/") return pathname === "/";
  return pathname === path || pathname.startsWith(`${path}/`);
}

/** La entrada que es la página actual, o null: la de consulta exacta gana a la de su ruta sola. */
function activeNavTarget(groups: readonly NavGroup[], location: CurrentLocation): string | null {
  const targets = groups.flatMap((group) => group.items.map((entry) => entry.to));
  const withQuery = targets.find((to) => to.includes("?") && matchesWithQuery(to, location));
  if (withQuery !== undefined) return withQuery;
  return targets.find((to) => !to.includes("?") && matchesPath(to, location.pathname)) ?? null;
}

function NavList({ groups, onNavigate }: { groups: readonly NavGroup[]; onNavigate?: (() => void) | undefined }) {
  const location = useLocation();
  const active = activeNavTarget(groups, location);
  return (
    <ul className={styles.groups}>
      {groups.map((group) => (
        <li key={group.id} className={styles.group}>
          {group.title !== null && (
            <p className={styles.groupTitle} id={`nav-grupo-${group.id}`}>
              {group.title}
            </p>
          )}
          <ul className={styles.items} aria-labelledby={group.title !== null ? `nav-grupo-${group.id}` : undefined}>
            {group.items.map((entry) => {
              const Icon = entry.icon;
              const isActive = entry.to === active;
              return (
                <li key={entry.to}>
                  <Link
                    to={entry.to}
                    title={entry.label}
                    aria-current={isActive ? "page" : undefined}
                    className={cx(styles.link, isActive && styles.active)}
                    onClick={onNavigate}
                  >
                    <Icon className={styles.icon} size={20} aria-hidden="true" />
                    <span className={styles.label}>{entry.label}</span>
                  </Link>
                </li>
              );
            })}
          </ul>
        </li>
      ))}
    </ul>
  );
}

export function SideNav({ groups, mode = "inline", open = false, onClose, id }: SideNavProps) {
  const isDrawer = mode === "drawer";
  const trapRef = useFocusTrap<HTMLDivElement>(isDrawer && open, { onEscape: onClose });

  if (!isDrawer) {
    return (
      <nav id={id} aria-label={NAV_LABEL} className={cx(styles.nav, styles.inline)}>
        <NavList groups={groups} />
      </nav>
    );
  }
  if (!open) return null;
  return (
    <div className={styles.overlay}>
      <div className={styles.backdrop} data-testid="sidenav-backdrop" aria-hidden="true" onClick={onClose} />
      <div ref={trapRef} id={id} role="dialog" aria-modal="true" aria-label={NAV_LABEL} tabIndex={-1} className={styles.drawer}>
        <button type="button" className={styles.close} aria-label="Cerrar menú" onClick={onClose}>
          <X size={20} aria-hidden="true" />
        </button>
        <nav aria-label={NAV_LABEL} className={styles.nav}>
          <NavList groups={groups} onNavigate={onClose} />
        </nav>
      </div>
    </div>
  );
}
