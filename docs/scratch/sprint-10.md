# Sprint 10 · cuaderno (backend y orquestador)

Rama `feat/sprint-10-portal-socio`, HEAD de partida `5b3f1f8`. Head de Alembic de partida: `0044_body_metrics_time_checks`.

## Planificación

- Impacto: `docs/ddd/blueprints/sprint-10-impacto.md`
- Exploraciones: `docs/ddd/blueprints/sprint-10-exploracion-portal.md` y `sprint-10-exploracion-cripto.md`
- Blueprints: `docs/ddd/blueprints/sprint-10-blueprint-portal.md` y `sprint-10-blueprint-cripto.md`
- Diseño de seguridad: `docs/ddd/blueprints/sprint-10-seguridad-diseno.md`
- Plan (manda; las secciones 9 y 10 mandan sobre las 0 a 8): `docs/ddd/blueprints/sprint-10-plan.md`
- Críticas del plan: `docs/ddd/blueprints/sprint-10-critica-1.md` y `sprint-10-critica-2.md`

## W0-1 · documentos y decisiones (2026-11-19)

- Decisiones S10-D23 a S10-D63 (sección 1 del plan) y S10-D64 a S10-D77 (secciones 9 y 10) copiadas en `docs/ddd/DECISIONES.md`, a continuación de S10-D22. Notas «reescrita por»: S10-D65 por S10-D71, S10-D68 por S10-D72 y el punto 14 de S10-D70 por S10-D77. S10-D23 anota que el conteo final es 47 slices.
- `docs/ddd/09_sprint_plan/SPRINT-10.md` reescrito: migraciones `0045` a `0057`, rutas reales (25: 21 `/me/*` y 4 del panel), sin `liboqs`, demo 5 según S10-D56, waves y slices (47, con `A2-0` y `G0`).
- BREAKDOWN de EP-25 y EP-26 corregidos: puerto `MemberPort` en lugar de `auth -> members`, numeración real, `kind` `rewrap_dek` con `0057`, vocabulario de `wrap_algorithm`, sin `liboqs`, tabla de firmas en lugar de `.sig.json`, tic del worker, `weight_g`, sin `SensitiveFieldRevealed`.
- T-DOC (sección «Correcciones del Sprint 10») en US-185 a US-199, con los puntos de S10-P25 y S10-C23 y los seis pedidos: correo cifrado (185), anulado sin recibo (188), descarte de lista cerrada (190), 204 y documento enmascarado (192), VAPID privada fuera del api (194), 1.173 bytes y etiqueta (198).
- `docs/design/ROUTES.md` (portal y bandeja reales), `docs/BRECHAS.md` (17.4 con dueño «posterior a v1.0» y sección 18 con los DESIGN-GAP de S10-D46), `docs/ddd/03_context_map.md` (aristas `members -> auth`, siete de `portal`, `notifications -> athletes`; puerto `MemberPort`; P5 reescrita) y `docs/ddd/05_service_design.md` (contratos del Sprint 10).
- `CLAUDE.md`: stack sin `liboqs-python` (ML-KEM-768 y ML-DSA-65 por `cryptography`), `py-vapid` en la lista MPL-2.0, módulo `portal` sin models y segunda excepción a la regla de datos 8 (`wrap_algorithm`). Los conteos de cubetas y variables NO se tocaron: los fija el código en W0-2.
- No hay Rojo ni Verde (documentos).

### Ambigüedades del plan (anotadas, no resueltas)

- S10-D56 dice que tras restaurar N, `verify-backup` responde 3 para N; el paso V3 dice que al restaurar N+1 responde 0 para N y 3 para N+1. Se documentó la lectura de V3 (la firma de N vive en N+1) en SPRINT-10.md y US-196.
- La alternativa de la sección 8 (login de un socio con el custodio sellado: credenciales inválidas por defecto frente a 503) queda como pregunta al usuario; BREAKDOWN de EP-25 lo anota como riesgo.
- Los nombres de los parámetros de formato del CBOM y de los filtros de la bandeja no los fija el plan: ROUTES.md y SPRINT-10.md los describen sin inventar nombre.
- El plan fija el conteo de «45 slices» en S10-D23 y «47» al cierre de la crítica 2: se dejó la nota en S10-D23.
- Otro agente trabaja en paralelo en `api/tests/crypto` y `api/tests/migrations` (archivos sin seguimiento `test_pq_primitives.py` y `test_deferred_guard_alter.py`); no se tocaron ni se incluyen en este commit.

### Evidencia

- Gate `bash scripts/workflow/slice-gate.sh architecture` (con `TEST_DATABASE_URL` exportada): 924 passed en 171,4 s, exit 0, sello escrito. Ninguna prueba de documentos falló.

## W0-5 · sondas del cripto (2026-11-19)

- Commit `3c79cf8` (agente de QA): `tests/crypto/test_pq_primitives.py` (9 pruebas) y `tests/migrations/test_deferred_guard_alter.py` (5 pruebas). Gate `slice-gate.sh crypto tests/crypto/test_pq_primitives.py tests/migrations/test_deferred_guard_alter.py`: 938 passed en 178 s, sello `crypto`. La primera corrida dio 1 falla, un defecto de la prueba (`contype` llegaba como `bytes`; se arregló con `::text`).
- Tamaños reales, iguales a los del plan:
  - HPKE ML-KEM-768: `enc || ct` de 1.136 bytes y `apxk1` de 1.173 bytes;
  - un `info` distinto da `InvalidTag`;
  - la pública ML-KEM mide 1.184 bytes y su SHA-256 coincide con el anexo A;
  - ML-DSA-65: firma de 3.309 bytes y pública de 1.952.
- Guarda diferida en `apex_test`: `UPDATE` y luego `ALTER TABLE` falla con SQLSTATE 55006 (eventos de trigger pendientes); con `SET CONSTRAINTS crypto.crypto_keys_guard_cierre IMMEDIATE` el `ALTER` pasa.
- Transit: el clasificador bloqueó el `docker run` del agente. El usuario lo autorizó y la corrió el orquestador: `mldsa-65` firma y verifica, y la verificación en proceso es correcta (detalle en S10-D78). El contenedor se borró al terminar.
