# Sprint 10 · front (cuaderno)

## S10-F1 · Habilitar el portal, Inicio y Pagos

Rama `sprint-10-front` (worktree). US-187, US-188; S10-D13.

### Rojo

Se escribieron antes de implementar: `PortalHome.test.tsx`, `PortalPayments.test.tsx` (chips de año; pago anulado con la etiqueta «Anulado», sin motivo y sin botón «Recibo»), `LoadMore.test.tsx`, y los cambios de `features.test.ts`, `routes.test.ts`, `routeAccess.test.ts`, `nav.test.ts` más la spec `web/tests/e2e/stack/portal-home.spec.ts`.

Fallo literal medido:
- `LoadMore.test.tsx`, `PortalHome.test.tsx`, `PortalPayments.test.tsx`: "Failed to resolve import ./LoadMore / ./PortalHome / ./PortalPayments" (3 archivos).
- `routes.test.ts`: se esperaban 40 rutas con página y hay 38.
- `features.test.ts`: 3 fallos (lista y tamaño de `ENABLED_FEATURES`, portal habilitado, `/mi` con `load`).
- `nav.test.ts`: 2 fallos. `routeAccess.test.ts`: `isPageAvailable("member", "/mi")` esperaba true y daba false.
- `tests/unit/e2e-stack-guard.test.ts`: 1 fallo (la regla del `finally` con `borrarUsuario`), corregido en la spec.

### Verde

- `config/features.ts` suma `portal` a `ENABLED_FEATURES`; `config/routeTable.ts` da `load` solo a `/mi` y `/mi/pagos` (las otras cuatro rutas `/mi/*` siguen sin página: F2 a F5).
- `shared/ui/LoadMore` (+ `index.ts`, `dev/Catalog.tsx`, `docs/design/DESIGN.md`).
- `features/portal/`: `schemas.ts` (Zod), `api.ts` (`usePortalSummary`, `usePortalWodToday`, `usePortalPayments` con `useInfiniteQuery`), `portalErrors.ts`, `planFormat.ts`, `components/{PlanCard,WodCard,PaymentRow}`, `pages/{PortalHome,PortalPayments}`.
- Hallazgo de la E2E: `POST /auth/login` de una cuenta `member` devuelve `user.email = null` (S10-D26) y el esquema del front exigía texto, así que el socio no podía entrar. `features/auth/api.ts` acepta `email` nulo y deja el correo vacío hasta `GET /auth/me`; prueba nueva en `features/auth/api.test.ts`.
- DESIGN-GAP anotados en comentarios: contador de avisos, «nuevo PR», «Clases asistidas», «Racha» y «Próxima clase» (sin dato en el api); el diseño oculta los pagos anulados pero US-188 los muestra como «Anulado»; `MePaymentOut` no trae el rango de la membresía.

### Revisión

`typescript-reviewer` y `security-reviewer`: sin CRITICAL ni HIGH. Corregidos los MEDIUM y los LOW útiles:
- botón «Recibo» pasa a `shared/ui/Button` (se borra el estilo duplicado);
- el 403 «sin perfil de socio» ya no ofrece «Reintentar»;
- se quita el parámetro `enabled` muerto de `usePortalWodToday`;
- fechas del plan validadas con `^\d{4}-\d{2}-\d{2}$`; `elapsedPercent` se calcula una vez;
- mensaje genérico si la descarga del recibo falla con algo que no es `Error`;
- región de estado «Cargando tu membresía…» en el esqueleto;
- comentario aclarado: `todos` solo existe en la URL del front, al api no se le manda `year`;
- la spec E2E cierra sus contextos en el `finally`; pruebas nuevas de `?year=1999` y de que el 403 no tiene «Reintentar».

Anotados sin cambio: estilos de tamaño literales en CSS de la feature (no hay token de tamaño equivalente para 18, 20 y 22 px; los colores sí son todos de `tokens.css`); `keepPreviousData` al cambiar de año (parpadeo del esqueleto, no es error); medios de pago personalizados se muestran con su código si no están en `DEFAULT_PAYMENT_METHODS`; el `return` por `email_sent` de la spec E2E queda anotado en el reporte de Playwright.

### Gates y pruebas

- `slice-gate.sh web/shared src/shared/ui/LoadMore.test.tsx`: verde, 6 pruebas.
- `slice-gate.sh web/app`: verde, 14 archivos y 121 pruebas.
- `slice-gate.sh web/portal` (PortalHome + PortalPayments): verde, 2 archivos y 38 pruebas.
- Suite completa `npx vitest run --maxWorkers=2`: 284 archivos y 5137 pruebas verdes (con la corrección de login).
- `npm run lint`, `npx tsc --noEmit` y `npm run build`: limpios.

### E2E y axe

- Imagen `apex-web:local` reconstruida desde el worktree (P-REBUILD 3) y `web` recreado desde el árbol principal.
- `portal-home.spec.ts` contra el stack (`E2E_BASE_URL=http://localhost:8180`, el origen que acepta el api): 1 de 1 pasa, incluido axe en `/mi` y `/mi/pagos` a 390 × 844 sin violaciones.
- Lecciones del entorno: el `.env` de desarrollo no trae las claves `LOGIN_*` ni la mayoría de `USER_*` que sube el `sed` de CI; hubo que añadirlas durante la corrida y devolver el `.env` a su estado, y el origen debe ser `localhost`, no `127.0.0.1`. Un `trap` con rutas relativas tras un `cd` restauró el `.env` en el sitio equivocado en las dos primeras corridas: las once claves `USER_*` presentes (exportación, adjuntos, llaves, CBOM, avisos) se devolvieron a los valores documentados en CLAUDE.md.
