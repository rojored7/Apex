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

## S10-F2 · WODs y envío

Rama `sprint-10-front` (worktree). US-189; S10-D34, S10-D46, S10-D97.

### Rojo

Se escribieron antes de implementar: `PortalWods.test.tsx` (campos por `score_type`; «No terminé» solo con tope; «Por validar», «Validado» y «Descartado» con el texto del motivo; tras un descarte se envía otro; historial con «Cargar más»; 403 sin «Reintentar»; axe), `ResultForm.test.tsx` (cuerpo del envío por tipo de marca, `capped`, nivel, errores 409/422/404/403/429/500, doble envío, axe), `shared/data/portal.test.ts` (`invalidatePortalViews`) y la spec `web/tests/e2e/stack/portal-results.spec.ts`. Antes se movieron `ScoreForm` y `ScaledChips` a `shared/results/` (las 49 pruebas de `features/results` y `shared/results` siguieron verdes tras el movimiento).

Fallo literal medido (`npx vitest run` de los tres archivos):
- `Failed to resolve import "./portal" from "src/shared/data/portal.test.ts"`.
- `Failed to resolve import "./ResultForm" from "src/features/portal/components/ResultForm.test.tsx"`.
- `Failed to resolve import "./PortalWods" from "src/features/portal/pages/PortalWods.test.tsx"`.
- `Test Files  3 failed (3)`, `Tests  no tests`.
- Tras habilitar la página, `features.test.ts` y `routes.test.ts` fallaron (2 pruebas: la ruta `/mi/wods` pasa a tener `load`); se actualizaron.

### Verde

- `shared/results/`: `score.ts` (el modelo del formulario de marca que estaba en `features/results/schemas.ts`: niveles, mensajes, `scoreFormSchema`, `toScoreValues`, `scoreFormFrom`), `ScoreForm` generalizado (`heading` y `label` en lugar de `memberName`; `onSkip` opcional; `submitLabel`; `cappedLabel`, el mensaje de «sobre el límite» nombra el botón que se ve) y `ScaledChips`. `features/results/schemas.ts` reexporta los nombres movidos; `ResultsEntryPage` pasa `heading` y `label`.
- `shared/data/portal.ts`: `PORTAL_QUERY_KEY` e `invalidatePortalViews` (la raíz `["portal"]`); `features/portal/api.ts` usa esa raíz.
- `features/portal`: `schemas.ts` (WOD de hoy completo, `MeResultRow`, serie de benchmark), `api.ts` (`usePortalResults` por páginas, `useMyBenchmark`, `useSubmitResult`), `portalErrors.ts` (`submitMessage`, `REJECT_REASON_TEXT`, errores de lectura), `markText.ts` (compartido con `WodCard`), `components/{ResultForm,ResultState,ResultRow,TodayWod}`, `pages/PortalWods`. `routeTable.ts` da `load` a `/mi/wods`.
- El resultado de hoy se busca en la primera página de `/me/results` por `wod_id`; si la lista no carga NO se ofrece el formulario (el api respondería 409).
- DESIGN-GAP anotados en comentarios: «¿Qué escaló?» no se pregunta (`MeWodOut` no trae ids de movimiento, S10-D29); «Buscar», filtros por fecha y movimiento, «PR», «Benchmark» en la fila, leaderboard del día y «Pedir corrección» no tienen dato o ruta en el api.
- E2E: `helpers/portal.ts` (`crearSocioConCorreo`, `abrirCuentaDePortal`, `activarYEntrar`) lo usan `portal-home` y `portal-results`. La salida temprana por `email_sent` de `portal-home.spec.ts` y `users-activation.spec.ts` pasa a `test.skip(<condición>, "<motivo>")` (S10-D97): el `finally` limpia igual y el reporte dice «skipped».

### Revisión

`typescript-reviewer` y `security-reviewer`: sin CRITICAL. Corregido:
- HIGH (doble envío tras un éxito): `useSubmitResult` espera la relectura (`await invalidatePortalViews`, que ahora devuelve la promesa) antes de liberar el botón; un segundo clic ya no manda otro POST ni muestra un 409 tras un envío bueno.
- MEDIUM: `ScoreForm` devuelve `null` si el `score_type` no es de marca (sin el `as` ciego); la spec E2E crea el WOD de hoy (que no se borra) solo después de saber que no se omite por el correo; los helpers E2E de portal llaman a `exigirStackLocal` por su cuenta.
- LOW: `aria-busy` junto con `aria-hidden` en el esqueleto; el enlace de activación conserva `search` y `hash`.

LOW dejados con motivo:
- Mi resultado de hoy se busca en la primera página de `/me/results`: el api ordena por `wod_date` descendente (`results/reads.py`), así que el de hoy cae en la primera salvo con más de 25 resultados de WODs con fecha futura (no existe en el uso real). Si falla la lista no se ofrece el formulario.
- `RESULTS_PAGE_SIZE` repite el valor de `PAYMENTS_PAGE_SIZE` (25): son topes de listas distintas que pueden cambiar por separado.
- `features/results/schemas.ts` reexporta los nombres movidos: retirar el reexport y migrar los imports es limpieza posterior, sin riesgo.
- Con la lista de resultados caída, el «Reintentar» está en «Mi historial» y no junto al aviso de la tarjeta del WOD.
- `submitMessage` decide el 409 por estado, no por código: hoy solo existe `result_exists`.

### Gates y pruebas

- `slice-gate.sh web/shared`: 74 archivos, 893 pruebas verdes. `web/results`: 2 archivos, 26 pruebas.
- Sello `slice-gate.sh web/portal` (PortalWods + ResultForm): 2 archivos, 39 pruebas.
- `lint`, `tsc --noEmit` y `build`: limpios. En la corrida completa fallaron dos pruebas que fijaban «/mi/wods sin página» (`nav.test.ts`, `routeAccess.test.ts`); se actualizaron.

### E2E y axe

- Imagen `apex-web:local` desde el worktree y `web` recreado desde el árbol principal; P-E2E enmendado (`sed` de CI con las claves que faltan añadidas, rutas absolutas, `E2E_BASE_URL=http://localhost:8180`).
- `portal-results.spec.ts` y `portal-home.spec.ts`: 2 de 2 pasan, con axe en Mis WODs a 390 × 844 (vacío, «Por validar» y «Descartado») y en Inicio y Pagos, sin violaciones.
- `.env`: las 11 líneas `USER_*`/`LOGIN_*` coinciden con las de antes de la corrida; no queda bandera y `api`, `web` y `worker` están sanos.
- No se corrieron `seed-benchmarks` ni `derive-records` de P-E2E: las specs de portal no usan benchmarks ni récords.
