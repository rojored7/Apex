// @vitest-environment node
// S10-W0-4 (S10-D45, L-3, L-4): el service worker del portal solo maneja `push` y
// `notificationclick`: sin `fetch`, sin caché, sin `importScripts` y solo abre rutas propias de /mi.
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { runInNewContext } from "node:vm";
import { describe, expect, it, vi } from "vitest";

const SW_PATH = join(__dirname, "..", "..", "public", "sw.js");
const SOURCE = readFileSync(SW_PATH, "utf8");

type Handler = (event: unknown) => void;
type OpenCall = { url: string };

function load() {
  const handlers = new Map<string, Handler>();
  const shown: { title: string; options: Record<string, unknown> }[] = [];
  const opened: OpenCall[] = [];
  const focused: string[] = [];
  let windows: { url: string; focus: () => Promise<void>; navigate: (url: string) => Promise<void> }[] = [];
  const navigated: string[] = [];
  const self = {
    location: { origin: "https://apex.test" },
    addEventListener: (type: string, fn: Handler) => handlers.set(type, fn),
    registration: {
      showNotification: (title: string, options: Record<string, unknown>) => {
        shown.push({ title, options });
        return Promise.resolve();
      },
    },
    clients: {
      matchAll: () => Promise.resolve(windows),
      openWindow: (url: string) => {
        opened.push({ url });
        return Promise.resolve(null);
      },
    },
    skipWaiting: vi.fn(),
  };
  runInNewContext(SOURCE, { self, URL, Promise, JSON, String });
  return {
    handlers,
    shown,
    opened,
    focused,
    navigated,
    setWindows: (urls: string[]) => {
      windows = urls.map((url) => ({
        url,
        focus: () => (focused.push(url), Promise.resolve()),
        navigate: (to: string) => (navigated.push(to), Promise.resolve()),
      }));
    },
  };
}

function pushEvent(data: unknown) {
  const waits: Promise<unknown>[] = [];
  return {
    event: {
      data: data === undefined ? null : { json: () => data },
      waitUntil: (p: Promise<unknown>) => waits.push(p),
    },
    done: () => Promise.all(waits),
  };
}

function clickEvent(url: unknown) {
  const waits: Promise<unknown>[] = [];
  const closed = vi.fn();
  return {
    event: {
      notification: { data: { url }, close: closed },
      waitUntil: (p: Promise<unknown>) => waits.push(p),
    },
    closed,
    done: () => Promise.all(waits),
  };
}

describe("public/sw.js", () => {
  it("maneja push y notificationclick, y nada más", () => {
    const { handlers } = load();
    expect([...handlers.keys()].sort()).toEqual(["notificationclick", "push"]);
  });

  it("no registra fetch, no usa importScripts ni toca caches ni /api/", () => {
    expect(SOURCE).not.toMatch(/["']fetch["']/);
    expect(SOURCE).not.toMatch(/importScripts/);
    expect(SOURCE).not.toMatch(/\bcaches\b/);
    expect(SOURCE).not.toMatch(/\/api\//);
    expect(SOURCE).not.toMatch(/\bimport\s*[({]|^\s*import\s/m);
  });

  it("push muestra título y cuerpo del payload con el icono de /brand/", async () => {
    const { handlers, shown } = load();
    const { event, done } = pushEvent({ title: "Aviso de APEX", body: "Tienes un aviso nuevo", url: "/mi/avisos" });
    handlers.get("push")?.(event);
    await done();
    expect(shown).toHaveLength(1);
    expect(shown[0]?.title).toBe("Aviso de APEX");
    expect(shown[0]?.options["body"]).toBe("Tienes un aviso nuevo");
    expect(String(shown[0]?.options["icon"])).toMatch(/^\/brand\//);
    expect(shown[0]?.options["badge"]).toBe("/brand/apex-badge-96.png");
    expect(shown[0]?.options["data"]).toEqual({ url: "/mi/avisos" });
  });

  it("push sin payload o con payload inválido muestra un aviso genérico", async () => {
    const { handlers, shown } = load();
    for (const payload of [undefined, "no es objeto", { title: 7, body: {} }]) {
      const { event, done } = pushEvent(payload);
      handlers.get("push")?.(event);
      await done();
    }
    expect(shown).toHaveLength(3);
    for (const s of shown) {
      expect(s.title).toBe("APEX");
      expect(s.options["data"]).toEqual({ url: "/mi" });
    }
  });

  it("push descarta una url de otro origen del payload y usa /mi", async () => {
    const { handlers, shown } = load();
    const { event, done } = pushEvent({ title: "t", body: "b", url: "https://evil.test/x" });
    handlers.get("push")?.(event);
    await done();
    expect(shown[0]?.options["data"]).toEqual({ url: "/mi" });
  });

  it.each(["/mi", "/mi/avisos", "/mi/progreso", "/mi/pagos?x=1"])("notificationclick abre la ruta propia %s", async (url) => {
    const { handlers, opened } = load();
    const { event, done, closed } = clickEvent(url);
    handlers.get("notificationclick")?.(event);
    await done();
    expect(closed).toHaveBeenCalled();
    expect(opened).toEqual([{ url }]);
  });

  it.each([
    "//x",
    "//evil.test/mi",
    "https://x",
    "http://apex.test/mi",
    "javascript:alert(1)",
    "JaVaScRiPt:alert(1)",
    "/\\evil.test",
    "/otra",
    "/miradas",
    "/mi/../admin",
    "mi/avisos",
    "",
    " /mi",
    "/mi\n/x",
    42,
    null,
  ])("notificationclick rechaza %j y abre /mi", async (url) => {
    const { handlers, opened } = load();
    const { event, done } = clickEvent(url);
    handlers.get("notificationclick")?.(event);
    await done();
    expect(opened).toEqual([{ url: "/mi" }]);
  });

  it("notificationclick enfoca una ventana ya abierta de esa ruta en vez de abrir otra", async () => {
    const { handlers, opened, focused, setWindows } = load();
    setWindows(["https://apex.test/mi/avisos"]);
    const { event, done } = clickEvent("/mi/avisos");
    handlers.get("notificationclick")?.(event);
    await done();
    expect(opened).toEqual([]);
    expect(focused).toEqual(["https://apex.test/mi/avisos"]);
  });

  it("TS-L2: cada aviso lleva tag y renotify para que uno nuevo reemplace al anterior", async () => {
    const { handlers, shown } = load();
    const { event, done } = pushEvent({ title: "t", body: "b" });
    handlers.get("push")?.(event);
    await done();
    expect(shown[0]?.options["tag"]).toBe("apex-aviso");
    expect(shown[0]?.options["renotify"]).toBe(true);
  });

  it("TS-L1: con una ventana del portal en otra ruta la navega y la enfoca en vez de abrir otra", async () => {
    const { handlers, opened, focused, navigated, setWindows } = load();
    setWindows(["https://apex.test/mi/progreso"]);
    const { event, done } = clickEvent("/mi/avisos");
    handlers.get("notificationclick")?.(event);
    await done();
    expect(opened).toEqual([]);
    expect(navigated).toEqual(["/mi/avisos"]);
    expect(focused).toEqual(["https://apex.test/mi/progreso"]);
  });

  it("TS-L1: si hay una ventana en la ruta exacta se enfoca esa aunque haya otra del portal antes", async () => {
    const { handlers, opened, focused, navigated, setWindows } = load();
    setWindows(["https://apex.test/mi/progreso", "https://apex.test/mi/avisos"]);
    const { event, done } = clickEvent("/mi/avisos");
    handlers.get("notificationclick")?.(event);
    await done();
    expect([opened, navigated, focused]).toEqual([[], [], ["https://apex.test/mi/avisos"]]);
  });

  it("TS-L1: una ventana de otro origen o fuera de /mi no se reutiliza", async () => {
    const { handlers, opened, setWindows } = load();
    setWindows(["https://evil.test/mi/avisos", "https://apex.test/miradas", "https://apex.test/socios"]);
    const { event, done } = clickEvent("/mi/avisos");
    handlers.get("notificationclick")?.(event);
    await done();
    expect(opened).toEqual([{ url: "/mi/avisos" }]);
  });
});
