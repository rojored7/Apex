// S10-F1 (US-187): lo que el inicio dice de una membresía, en palabras y sin depender de la zona del equipo.
// - daysLeft: días de hoy (Bogotá) al fin de la membresía; negativo si ya venció.
// - expiryText: «Vence el 28 oct 2026» o «Venció el 12 oct 2026».
// - daysLeftText: «faltan 8 días», «falta 1 día» o «vence hoy»; null si ya venció.
// - classesText: «Te quedan 6 clases», «Te queda 1 clase».
// - elapsedPercent: cuánto de la vigencia ya pasó (inclusive), 0 a 100, para la barra de avance.
import { civilDaysBetween, formatDate, todayBogota } from "../../core/i18n/format";

export function daysLeft(endDate: string, today: string = todayBogota()): number | null {
  return civilDaysBetween(today, endDate);
}

export function expiryText(endDate: string, today: string = todayBogota()): string {
  const left = daysLeft(endDate, today);
  return `${left !== null && left < 0 ? "Venció" : "Vence"} el ${formatDate(endDate)}`;
}

export function daysLeftText(endDate: string, today: string = todayBogota()): string | null {
  const left = daysLeft(endDate, today);
  if (left === null || left < 0) return null;
  if (left === 0) return "vence hoy";
  return left === 1 ? "falta 1 día" : `faltan ${String(left)} días`;
}

export function classesText(remaining: number): string {
  if (remaining <= 0) return "No te quedan clases";
  return remaining === 1 ? "Te queda 1 clase" : `Te quedan ${String(remaining)} clases`;
}

const PERCENT = 100;

export function elapsedPercent(startDate: string, endDate: string, today: string = todayBogota()): number {
  const total = civilDaysBetween(startDate, endDate);
  const left = civilDaysBetween(today, endDate);
  if (total === null || left === null) return 0;
  const days = total + 1;
  const elapsed = Math.min(Math.max(days - left, 0), days);
  return Math.round((elapsed / days) * PERCENT);
}
