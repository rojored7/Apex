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

## S10-F3 · Progreso

Rama `sprint-10-front` (worktree). US-191; S10-D31, S10-D46, S10-D98.

### Rojo

Antes de implementar, con stubs que devuelven `null` (`ProgressTabs.tsx`, `WeightForm.tsx`): `ProgressTabs.test.tsx` (pestañas en `?tab=`; Medidas pide `/me/metrics` solo al abrirse; `gcTime` 0; sin relectura al enfocar; «Registrado por ti» y «Registrado por tu coach»; récords, RMs y benchmarks con su serie; carga, vacío, error con Reintentar; axe en las cuatro pestañas) y `WeightForm.test.tsx` (kg con un decimal a gramos; validación; 409 `consent_required` y 409 `metric_exists_for_day` con textos distintos; 422 bajo el campo; 503; 429; doble clic; caché de mutaciones; axe).

Medido (`npx vitest run` de los dos archivos): `Test Files  2 failed (2)`, `Tests  46 failed (46)`.

### Verde

- `features/portal`: `schemas.ts` (récords, RMs, filas de benchmark, medidas, acuse del alta, `weightFormSchema` y `parseWeightForm`), `api.ts` (`usePortalRecords`, `usePortalRms`, `usePortalBenchmarks`, `usePortalMetrics`, `useAddMyMetric`), `portalErrors.ts` (`recordsError`, `rmsError`, `benchmarksError`, `metricsError`, `weightSaveError`), `components/{ProgressTabs,PagedPanel,RecordsPanel,RmsPanel,BenchmarksPanel,MetricsPanel,WeightForm}` y `pages/PortalProgress.tsx`; `/mi/progreso` pasa a tener `load` (`routeTable.ts`).
- Medidas son datos de salud: la consulta vive en la raíz `["portal-health","metrics"]` (fuera de `["portal"]`, así enviar un resultado no vuelve a abrirlas), con `gcTime` 0, sin relectura al enfocar y sin reintentos; la mutación pasa por `useSensitiveMutation`.
- `weightInputToGrams` subió de `features/athletes/schemas.ts` a `shared/data/score.ts` (una feature no importa de otra); `core/api/errorCodes.ts` suma `metric_exists_for_day`.
- Arrastre de S10-D98: se quitó el reexport de `features/results/schemas.ts`; `api.ts`, `AttendeeResults`, `ResultsEntryPage` y `MemberResultsTab` importan de `shared/results/score` directamente.
- DESIGN-GAP anotados: «unidad: kg · cambiar» (no hay preferencia de unidad); la línea de «1RM en el tiempo» (`/me/rms` solo trae el vigente); el diseño dice que las demás medidas las toma el coach, pero el api devuelve también las del coach y se muestran con «Registrado por tu coach».

### Revisión

`typescript-reviewer` y `security-reviewer`: sin CRITICAL ni HIGH. Corregido:
- MEDIUM: `parseWeightForm` lanza si el peso no valida (antes caía a 0 g); las medidas salen de la raíz `["portal"]` y no se reintentan (cada lectura deja una fila `reveal`); la relectura tras el alta ya no se espera dentro de la mutación (`onSuccess`); el aviso «Registramos tu peso» es una región `status` siempre montada y se apaga al editar; `tsconfig.slice.json` es del gate y no se confirma.
- LOW corregidos: `autoComplete="off"` en las notas; `max` de la fecha con `todayBogota()`; `HTTP_FORBIDDEN` en lugar de un 403 literal; texto de privacidad («Solo tú y el personal autorizado del box ven tus medidas»).

LOW dejados con motivo:
- Claves de fila por `fecha-índice` en la lista de medidas: el api no devuelve un id y la lista es de solo lectura (tope 50).
- `levelSchema` y `DATE_PATTERN` repiten constantes de otros archivos; son contratos distintos (fila del api frente a formulario) y pueden cambiar por separado.
- `rounds * 100_000 + reps` del valor de la gráfica de rondas + repeticiones es solo el orden vertical; `MAX_REPS` (100 000) lo respeta.
- La serie de un benchmark que falla no ofrece Reintentar (se cierra y se abre la fila); es un dato de apoyo.
- `aria-controls` del botón de benchmark no se añadió (el detalle está justo debajo y `aria-expanded` lo anuncia).
- Al pasar `prettier` por error sobre `features/portal` se reformatearon `api.ts`, `portalErrors.ts` y `schemas.ts` (el proyecto no lo usa); el diff de esos tres archivos muestra reflujo de líneas ajenas.

### Gates y pruebas

- `slice-gate.sh web/app`: 14 archivos, 121 pruebas; `web/results`: 2 archivos, 26 pruebas (no sellantes).
- Sello `slice-gate.sh web/portal` (ProgressTabs + WeightForm): 2 archivos, 46 pruebas.
- Suite completa: 289 archivos, 5224 pruebas verdes; `lint`, `tsc --noEmit` y `build` limpios. Se actualizaron `features.test.ts`, `routeAccess.test.ts`, `routes.test.ts` y `nav.test.ts` (`/mi/progreso` ya tiene página).

### E2E y axe

- Imagen `apex-web:local` desde el worktree y `web` recreado desde el árbol principal; P-E2E enmendado (bandera, copia del `.env` en el scratchpad, `sed` de CI con las claves que faltan añadidas, rutas absolutas, `E2E_BASE_URL=http://localhost:8180`, `trap` que restaura, recrea `api web` sin el overlay y borra la bandera). La primera corrida falló por falta de `E2E_ADMIN_*` (no es del código); la segunda los tomó de la carpeta de claves.
- `portal-home.spec.ts` (con el recorrido de Progreso: las cuatro pestañas con axe, registrar el peso, verlo «Registrado por ti» y el 409 del segundo peso del día) y `portal-results.spec.ts`: 2 de 2 pasan, axe a 390 × 844 sin violaciones.
- `.env`: las líneas `USER_*`/`LOGIN_*` coinciden (`cmp`) con las de antes; no queda bandera ni copia; `api`, `web` y `worker` sanos. Solo hubo un consentimiento: el socio de la spec se crea con `data_consent: true` (como los helpers).

## S10-F4 · Mis datos y contraseña

Rama `sprint-10-front` (worktree). US-192; S10-D35, S10-D46, S10-D84, S10-D97 a D99.

### Rojo

Con stubs que devuelven `null` (`ProfileForm`, `PasswordForm`, `ConsentRow`, `InstallGuide`, `PortalData`): `ProfileForm.test.tsx` (tres campos editables: Teléfono, Correo y el grupo «Contacto de emergencia»; fijos como texto con «Para corregirlos, acércate a recepción.»; documento enmascarado; tras el 204 invalida y vuelve a pedir `GET /me`; aviso de que el correo de acceso no cambia; el contacto viaja siempre entero), `PasswordForm.test.tsx` (429 explicado, 422 por campo), `ConsentRow.test.tsx` (solo lectura), `InstallGuide.test.tsx` y `PortalData.test.tsx`.

Medido (`npx vitest run` de los cinco archivos): `Test Files  5 failed (5)`, `Tests  45 failed | 1 passed (46)`. El único que pasa es «sin interruptor ni botón» de `ConsentRow`, que con un stub vacío es cierto de forma trivial.

### Verde

- `profileSchemas.ts` (contrato de `GET /me`, formulario, `toProfilePatch` que manda solo lo que cambió y el contacto de emergencia entero, esquema de contraseña con la política de `core/auth/passwordPolicy`), hooks `usePortalProfile` (raíz `["portal-health","profile"]`, `gcTime` 0, `staleTime` infinito, sin relectura al enfocar ni al reconectar, sin reintentos: cada lectura deja una fila `reveal`), `useUpdateProfile` (espera la relectura) y `useChangeMyPassword` (`POST /me/password`, access nuevo a la sesión como en `features/auth`, que no se importa), errores en palabras de la pantalla.
- Los «tres campos editables» son tres grupos: teléfono, correo y contacto de emergencia (nombre, teléfono y parentesco, porque el api exige enviarlo entero).
- Autorización de datos: fila de solo lectura (decisión del usuario). Manifiesto web: ya existía (`public/manifest.webmanifest`, alcance `/mi`); `InstallGuide` explica la instalación.
- Ruta `/mi/datos` con página; actualizadas `routes.test.ts` y `features.test.ts`.
- DESIGN-GAP (ya en `BRECHAS.md` 18.6): «Cambiar foto» y «Unidad para cargas». Sin cambios del api.

### Revisión

`typescript-reviewer`: 0 CRITICAL, 0 HIGH, 3 MEDIUM; `security-reviewer`: 0 CRITICAL, 0 HIGH, 1 MEDIUM. Corregido:
- MEDIUM (seguridad): `passwordSaveError` repetía el texto del api para `new_password`; ahora usa un texto propio.
- MEDIUM: una relectura podía pisar lo que el socio escribía: `staleTime` infinito, sin relectura al reconectar y `reset(..., { keepDirtyValues: true })`.
- MEDIUM: la línea base tras guardar usa los valores recortados (`cleanProfileValues`).
- MEDIUM: la relectura tras guardar cuesta una fila `reveal`; se conserva a propósito (S10-D35: «el front invalida y vuelve a pedir») y queda comentado en `api.ts`.
- LOW corregidos: el aviso de error se borra al editar; los 422 de `emergency_contact.*` van a su subcampo; el mensaje de sesión cambiada sale de la constante local.

LOW dejados con motivo:
- `ConsentRow` importa el CSS de `PortalData`: son filas de la misma pantalla y no hay otro consumidor.
- `setLeaving` tras `logout()` con el componente ya desmontado: React 19 lo ignora sin aviso.
- La cancelación de lecturas en vuelo al cerrar sesión (`core/auth/session.ts`) queda fuera de este slice (toca `core`).
- El `status` de éxito de «Cambiar contraseña» no se anuncia si el socio cierra el `<details>`: efecto menor.
- Alto de 220 px del esqueleto y punto de corte de 380 px sin token equivalente (como en F1).

### Pruebas, E2E y `.env`

- P-E2E enmendado (S10-D97): `portal-data.spec.ts` (cambia el teléfono, recarga y lo ve; cambia la contraseña, cierra sesión y entra con la nueva), `portal-home.spec.ts` y `portal-results.spec.ts`: 3 de 3 pasan; axe a 390 × 844 sin violaciones (datos, y con «Cambiar contraseña» abierto). `helpers/portal.ts` suma `activarYEntrarConClave`.
- `.env`: las 11 líneas `USER_*`/`LOGIN_*` coinciden (`cmp`) con las de antes; sin bandera ni copia; `api`, `web` y `worker` sanos.

## Cierre de la Wave 5a (F1 a F4, 2026-12-07)

- **P-GATES** (worktree limpio `.claude/worktrees/gates` en `d4a338b`; S10-D101): `npm ci`; web lint, `tsc --noEmit`, Vitest con cobertura (294 archivos, 5.270 pruebas, cobertura de líneas 97,46 %) y build en verde. El api, `infra/` y `scripts/` son idénticos a `4491adb` (`git diff --quiet`), que pasó P-GATES completo en la Wave 3e; los scripts de X1 y X2 cerraron en la Wave 3f.
- **Cobertura:** 97,46 % contra 97,7 % de la Wave 3e. Lo nuevo sin cubrir se concentra en `features/portal/portalErrors.ts` (28 de 140 sentencias) y `components/BenchmarksPanel.tsx` (8 de 31). Las pruebas se suman antes de F5.
- **Preview en 8180** (guion `scratchpad/w5a-preview.cjs`; un socio ficticio nuevo «Vista Previa» por corrida, creado con el admin de desarrollo; 390 × 844). Inicio, Pagos, WODs, Progreso y Mis datos, en claro y oscuro: ninguna desborda en horizontal, 0 errores de consola, y la barra inferior no tapa el final de ninguna pantalla. El oscuro se probó emulando un teléfono oscuro, porque el portal sigue al teléfono y no lee `apex.theme`.
- **Hallazgos de la preview, corregidos:**
  - `a4ef022`: el documento salía «CC CC •••• 1021». El api ya entrega el tipo dentro del valor enmascarado; el fixture del front usaba otro formato. El fixture pasa al formato real. Rojo medido: 1 falla. Sello `web/portal` verde.
  - `cb7c158`: en un teléfono oscuro el chip seleccionado quedaba negro sobre el fondo oscuro y el principal perdía contraste al pasar el puntero. `Chips` y `Button` solo miraban `data-theme="dark"` y el portal lo quita. Suman la regla `prefers-color-scheme` de `tokens.css`. Rojo medido: 2 fallas. Gate `web/shared` verde. Suite completa: 5.272 pruebas.
- **P-REBUILD 3:** `apex-web:local` desde el worktree en `cb7c158`; web recreado, `healthy`.
- **Limpieza:** `drop_caches`; sin procesos de prueba ni candados; en Docker solo `apex-*` más los ajenos de siempre.

## F5 · Avisos y push (US-193, US-194)

- Pantalla `/mi/avisos` (`PortalNotices`): PushToggle (este celular), ChannelSwitches (push, correo, WhatsApp del box) y NoticeList («Recibidos», 25 por página, «Cargar más»). Switch compartido en `shared/ui` (44 px, texto Activado/Desactivado).
- `lib/push.ts` no hace nada hasta el gesto. Orden: primero el permiso (conserva el gesto en Safari), luego registro de `/sw.js` con alcance `/mi`, llave pública, suscripción y alta. El estado inicial lee `getRegistration("/mi")`, que no registra nada.
- «Activas» exige la suscripción del navegador Y la fila `push` en `GET /me/channels` (otra cuenta en el mismo celular no cuenta). El 404 de la baja cuenta como éxito dentro de la mutación. Al volver a la pestaña se reevalúa el permiso.
- La autorización de datos no se otorga desde el portal: sin ella todo queda apagado y se dice que se pide en recepción.
- DESIGN-GAP: el diseño de Portal_Avisos no define Telegram para el socio; no se ofrece (CLAUDE.md: solo equipo).
- Iconos PWA cuadrados 192 y 512: `apex-mark.png` al 60 % del lado sobre `--black` (#0E0E0E) con Chromium de Playwright (`canvas`), determinista. `sw.js`: ICON = icono 192; BADGE sigue siendo la marca sola.
- Revisiones: typescript-reviewer (5 MEDIUM corregidos, LOW listados en el informe) y security-reviewer (sin MEDIUM o mayores).
- Rojo medido y números de la suite: en el informe final de F5.

## S10-F6 panel, acceso al portal y bandeja por validar

- Job 0 (82960b9): Switch con aria-disabled, badge 96x96 del push, ayuda L-6 en notas de medidas.
- Job 1: `PortalAccess` en la pestaña Datos (solo admin, socio vivo; cuatro estados; el enlace solo si `email_sent: false`, solo en estado local, se suelta con «Listo»). `PendingInbox` y `WodPendingInbox` en `web/src/shared/results/` (no en features/results: una feature no importa de otra). Pestaña «Por validar (n)» en WOD_Detalle; en la tablet la bandeja sale del payload de asistencia (quiosco: solo «Reemplazar»). `ConfirmModal` suma `reasonOptions`. `LinkField` se movió a `shared/ui`. Chip «n por validar» en la lista de WODs. `pending_count` es obligatorio en los esquemas de WOD.
- Revisiones: typescript-reviewer y security-reviewer; corregidos 2 HIGH, 1 MEDIUM de seguridad (motivo validado en ejecución) y varios MEDIUM; aceptados con razón: `scaled_movement_ids` no viene en la fila (se re-elige al corregir), contador de la tablet cuenta la clase, LOW de uuid/url en esquemas.
- E2E: `web/tests/e2e/stack/results-validate.spec.ts`, corrido con portal-results y member-detail (3 ok).

## S10-F7 panel, avisos y configuración (US-194, US-195)

- Auditoría previa (ya cumplido, con su prueba): canal `push` y disparador `personal_record_set` en el esquema de reglas (`adminSchemas.test.ts`); `membership_id` nulo y `record_id` en el esquema del aviso (`schemas.ts`, `NOTIFICATIONS.record`); etiqueta `rewrap_dek` (F8). Faltaba: bloqueo del canal y los días en `RuleForm`, variables por evento en `TemplateEditor`, `push` en el historial (filtro, detalle, etiqueta de la bandeja), el interruptor Push de Canales con el intervalo en solo lectura y las frases de auditoría del socio.
- `RuleForm`: elegir «Récord personal nuevo» fija push y 0 días y los bloquea con explicación; solo se bloquea lo que ya vale lo fijado (una fila heredada con otro valor se corrige). Al volver a un evento de membresía los valores quedan y se pueden cambiar.
- `TemplateEditor`: `VARIABLES_BY_TRIGGER` (copia de rules.py) y dos líneas por evento; una plantilla no tiene evento propio, lo da la regla (S10-D41).
- Historial y «Por avisar hoy»: filtro Canal con push, «notificación enviada», etiqueta «Push por enviar» y la nota cuenta los push aparte. DESIGN-GAP menor: el chip «Correo por enviar» de la bandeja incluye los push (todo lo que no es WhatsApp).
- `ChannelsSettingsForm`: grupo «Push» con el `Switch` compartido; intervalo en solo lectura («se cambia por consola», `push-interval --set`). El api conserva `send_interval_s` al guardar (`_keep_push_interval`).
- Auditoría: `auth.users` pasa a «Cuenta de acceso (equipo o socio)»; entidades y campos nuevos; frases del historial del socio para push, canales, avisos y resultados validados o descartados; el `reveal` por lote nombra todos los campos. La lista de tablas del filtro ya coincidía con `AUDITABLE_TABLES`.
- Revisiones: typescript-reviewer 0 CRITICAL, 0 HIGH, 2 MEDIUM (campos bloqueados sin salida con filas heredadas: corregido con prueba; valores tras volver de evento: prueba explícita); security-reviewer 0 CRITICAL, 0 HIGH, 1 MEDIUM (confirmar que el api ignora `send_interval_s`: confirmado en `settings/service.py::_keep_push_interval`, hay prueba del api). LOW: `tagText` exhaustivo (corregido); aceptados: etiquetas genéricas (`active`, `channel`, `source`) valen para todas las tablas sin colisión; el formato largo del `Field` con spread por `exactOptionalPropertyTypes`; falta prueba de deriva de `RECORD_RULE_FIXED` contra el api.

## S10-F8 sistema, CBOM, llaves y trabajos (US-197, S10-D60)

- Auditoría previa (ya cumplido, con su prueba): etiqueta `rewrap_dek` «Re-envoltura de llaves» (`CryptoJobs.test.tsx`, tabla de tipos); esquema con `kem` y `wrap_algorithm` (`schemas.ts`); propósito `kem` «Envoltura ML-KEM» (`cryptoLabels.ts`). Faltaba: las dos opciones del CBOM, la columna «Envoltura» y un hallazgo propio: el filtro Propósito ofrecía `kem` y el api (`router.py`) solo filtra encrypt, index y sign (habría dado 422).
- `ExportCbomButton`: botón con menú (`aria-haspopup`, flechas, Home, End, Escape, clic fuera) con «CBOM de APEX (JSON)» (`?format=json`, `application/json`) y «CycloneDX 1.6 (JSON)» (`?format=cyclonedx`, `application/vnd.cyclonedx+json`); cada opción acepta solo su tipo, exacto. Nombre de respaldo `.json` o `.cdx.json`. DESIGN-GAP: Llaves.html dibuja un solo botón; el menú no está dibujado.
- `KeysInventory`: columna «Envoltura» (Clásica · archivo local, Clásica · Transit, ML-KEM-768 (poscuántica), Por referencia); la fila `kem` se lista sin «Rotar».
- E2E `system-cbom.spec.ts`; `keys.spec.ts` y `keys-rotate.spec.ts` pasan por el menú.

## Cierre de la Wave 5b

- P-GATES (S10-D101; worktree limpio `.claude/worktrees/gates` en `8eda22c`, borrado al terminar): `npm ci`; lint, `tsc --noEmit`, Vitest con cobertura (307 archivos, 5.642 pruebas, líneas 97,8 %) y build en verde. El api e `infra/` son idénticos a `4491adb`, y api, `infra/` y `scripts/` son idénticos a la rama base `afb0785`.
- P-REBUILD 4: `apex-api:local` con `docker buildx build --network host --allow network.host` (el `compose build api` pide ese permiso y no construye); api y worker recreados, `/health` en `ok`. P-REBUILD 3: `apex-web:local` desde el worktree y `web` recreado.
- Capturas 390 x 844, claro y oscuro, de las seis pantallas del portal (`/mi`, `/mi/pagos`, `/mi/wods`, `/mi/progreso`, `/mi/datos`, `/mi/avisos`) y de la bandeja «Por validar» de WOD_Detalle en 1024: sin desborde horizontal y sin errores de consola. El «Bloqueadas por el navegador» de `/mi/avisos` es de Chromium sin ventana (permiso «denied»).
- La captura de la bandeja mostró «WOD de hoy» y «WODs» activos a la vez: corregido con TDD en `6aa6648` (S10-D105).
- E2E de avisos contra el stack corregido en `2c334dd` (S10-D104).

## V7 · correcciones del front
TS-M1, SEC-M2, TS-L4 (PushToggle, session.ts, shared/push), TS-L1/L2 (sw.js), TS-L5 (CBOM), SEC-L5 (api.blob), CR-L2/TS-L6 (ScoreSubmission). TS-M2 pendiente del api (`scaled_movement_ids`).
