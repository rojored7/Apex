# 03 · Mapa de contextos

Fecha: 21 de octubre de 2026. Entrada: `02_domain_model.md`.

## 1. Bounded contexts

Cada contexto es un módulo de `api/src/app/modules/` con su esquema de PostgreSQL. Los contextos transversales viven en `core/`.

### Contextos de negocio

1. **Members (socios)** — esquema `members`. Aggregate Member, preferencias de canal, suscripciones push. Dueño de los datos personales cifrados. Versión 0.1.
2. **Plans (planes)** — esquema `plans`. Aggregate Plan. Versión 0.1.
3. **Memberships (membresías)** — esquema `memberships`. Aggregate Membership y la operación `sell`. Dueño del estado "al día / por vencer / vencido". Versión 0.1.
4. **Payments (pagos)** — esquema `payments`. Aggregate Payment, inmutable. Versión 0.1.
5. **Classes (clases)** — esquema `classes`. ClassSlot, ClassSession, Attendance. Versión 0.4.
6. **Training (entrenamiento)** — esquemas `wods` y `results`. Movement, Wod, WodResult. Dos módulos en código (`wods`, `results`) que forman un contexto porque comparten lenguaje y cambian juntos. Versión 0.5.
7. **Athletes (atleta)** — esquema `athletes`. BodyMetric, PersonalRecord. Versión 0.6.
8. **Notifications (avisos)** — esquema `notifications`. Rule, Template, Notification, canales. Versión 0.2.

### Contextos de soporte

9. **Auth (identidad y acceso)** — esquema `auth`. User, RefreshToken, OneTimeToken. Versión 0.1.
10. **Settings (configuración)** — esquema `settings`. SettingsSection. Versión 0.1.
11. **Attachments (adjuntos)** — esquema `attachments`. Attachment, StorageProvider. Versión 0.3.
12. **Audit (auditoría)** — esquema `audit`. AuditEntry, AuditSignature. Transversal: escribe por hook de SQLAlchemy; expone consulta y verificación. Versión 0.1.
13. **Crypto (criptografía)** — esquema `crypto`. CryptoKey, CryptoOp, CryptoJob, KeyProvider. Transversal: todos los contextos con datos sensibles lo usan por el bus. Versión 0.1 (local), 0.2 (OpenBao), 0.3 (router admin).

### Contextos de lectura (sin tablas propias)

14. **Dashboard (inicio)** — módulo `dashboard`, sin esquema. Compone consultas de los services de memberships, payments, classes, notifications y wods. Versión 0.1, crece por versión.
15. **Portal (yo)** — módulo `portal`, sin esquema. Expone `/me/*` filtrando por el `member_id` del token y delegando en los services de members, memberships, payments, results, athletes y notifications. Versión 1.0.
16. **TV** — módulo `tv`, sin esquema. Lectura pública con token de dispositivo (de Settings) sobre wods y results. Versión 0.5.

## 2. Relaciones entre contextos

Notación: `A → B` significa que A depende de B. Patrón entre paréntesis.

### Núcleo comercial (v0.1)

- Memberships → Plans (**Conformist**): Memberships lee el plan por `plans.service.get(plan_id)` y copia precio y reglas de duración. Plans no sabe de Memberships, salvo la consulta `memberships.service.count_active_by_plan(plan_id)` que Plans invoca antes de permitir una baja (RN-08). Esa consulta es la única llamada en sentido contrario y está documentada.
- Memberships → Members (**Customer/Supplier**): Memberships valida que el socio exista y no esté dado de baja. Members pide a Memberships `membership_status_for(member_ids)` para la lista y los chips. Ambas llamadas pasan por `service.py`.
- Payments → Memberships (**Customer/Supplier** con **eventos**): Payments valida que la membresía exista y no esté cancelada; después emite `PaymentRegistered` y `PaymentVoided`. Memberships se suscribe y decide activación. Payments nunca cambia el estado de una membresía directamente.
- Memberships `sell` → Payments (**llamada de service en la misma transacción**): `sell` crea la membresía y llama a `payments.service.register(...)` si viene `first_payment`. Es la única dependencia de Memberships hacia Payments y existe para cumplir S5 sin romper la inmutabilidad del pago.
- Aristas de nivel de módulo que fija el Sprint 3 (`docs/ddd/blueprints/sprint-03-plan.md`, D2; `ALLOWED_EDGES` de `tests/architecture/test_service_import_graph.py` crece slice a slice): `memberships -> members`, `memberships -> plans`, `memberships -> settings` (S3-B1); lectura `payments -> members` (referencia del socio), `payments -> auth` (nombres de quien registra y anula) y `payments -> settings` (medios de pago y política retroactiva) (S3-B3); `memberships -> payments` (`sell` con primer pago y `sums_not_voided` para `paid_cop`) (S3-B4). El grafo de aristas de nivel de módulo es acíclico; `payments` nunca importa `memberships` en el nivel de módulo: valida por el puerto `MembershipGate` que `memberships` registra (D1).
- Imports perezosos del Sprint 3 (lectura de presentación, dentro de la función y con el comentario `# lazy: G-03 (<par>)`), limitados a la lista blanca `LAZY_IMPORT_WHITELIST = {("payments", "memberships"), ("members", "memberships"), ("plans", "memberships")}` (primer elemento: quien importa).

### Entrenamiento (v0.4 a v0.6)

- Classes → Members (**Conformist**): lee nombre y estado de membresía para el check-in (vía el puerto `MembershipPort.checkin_view`, que registra memberships: S7-D6).
- Memberships ← Classes (**eventos**): `MemberCheckedIn` y `AttendanceRemoved` descuentan o devuelven clases.
- Aristas de nivel de módulo que fija el Sprint 7 (S7-D6; se suman a `ALLOWED_EDGES` en el slice que crea cada una): `classes -> members` (`ensure_exists`, `get_ref`, `names_for`), `classes -> auth` (`user_names_for`, `is_active_staff`), `classes -> settings` (`classes(session)`), `memberships -> classes` (suscripción a `MemberCheckedIn` y `AttendanceRemoved`, tipos exportados por `classes/service.py`) y `dashboard -> classes` (`week_attendance`, `today_sessions`). El sentido `classes -> memberships` no es una arista: `classes` lee la membresía por un puerto que registra memberships (`MembershipPort`, `checkin_view` y `lock`; `set_membership_port`, como `payments.set_membership_gate`). `LAZY_IMPORT_WHITELIST` suma `(members, classes)` (US-163: `attended_member_ids` y `last_attendance_for`, con `# lazy: G-03`).
- Training → Classes (**Conformist**): un resultado puede referir una sesión; un WOD se asigna a sesiones del día.
- Training → Members (**Conformist**): nombre y sexo para el leaderboard. Training nunca lee campos cifrados.
- Aristas de nivel de módulo que fija el Sprint 8 (S8-D4; se suman a `ALLOWED_EDGES` en el slice que crea cada una): `classes -> wods` (A4: `ensure_wod`, `day_wod_ids`, `wod_date`), `results -> wods`, `results -> members` y `results -> classes` (B1), `results -> auth` (B4, «Registró»), `dashboard -> wods` (B5), `tv -> settings`, `tv -> wods` y `tv -> results` (C2). `wods` no importa a nadie. Sentido minoritario `wods -> results` (bloquear `score_type` y contar resultados): puerto `ResultsProbe` registrado por `results`. `members` no importa `results`. La TV lee a profundidad 2 (`tv -> results -> members`), por lote y sin escribir (G-04); solo ve socios sin baja y con autorización de datos vigente (S8-D34).
- Athletes ← Training (**eventos**): `WodResultValidated`, `WodResultSuperseded` (nuevo en v0.6) y `WodResultVoided` derivan e invalidan récords; ningún evento lleva la marca, `athletes` la lee con `results.service.get_mark`. Athletes lee el catálogo de movimientos y benchmarks por `wods.service`.
- Aristas de nivel de módulo que fija el Sprint 9 (S9-D20; igualdad exacta en `ALLOWED_EDGES`, cada una entra en el slice que escribe su primer import): `athletes -> members` y `athletes -> auth` (A1: `ensure_exists`, `consent_missing_for`, `user_names_for`), `athletes -> wods` (B1) y `athletes -> results` (B3). Nadie importa `athletes`; `results` solo emite y `LAZY_IMPORT_WHITELIST` no cambia. Sentido minoritario `wods -> athletes` (¿hay récords de este movimiento o benchmark?, bloquea `unit` y `score_type`): puerto `RecordsProbe` que registra `athletes` al importarse, como `ResultsProbe` (S9-D9). Lecturas a profundidad 1, por lote (G-04).
- Aristas y puertos que fija el Sprint 10 (S10-D25, S10-D29, S10-D42; igualdad exacta en `ALLOWED_EDGES`, cada una entra en el slice que escribe su primer import): `members -> auth` (puerto `MemberPort`, A1), `portal -> members`, `portal -> memberships`, `portal -> payments`, `portal -> wods`, `portal -> results`, `portal -> athletes`, `portal -> notifications` (B1 y siguientes) y `notifications -> athletes` (D8: handler de `PersonalRecordSet` y `PersonalRecordInvalidated`). Nadie importa `portal`; `MODULOS_DE_LECTURA` suma `portal`. Puertos: `MemberPort` (nuevo, lo registra `members`) y `ResultsProbe` (ampliado con `pending_counts`). `LAZY_IMPORT_WHITELIST` no cambia. S10-D77 (punto 11) acepta como excepción a G-04 la lectura `members.history -> audit -> auth -> puerto -> members` (profundidad 3, por el puerto, por lote y sin escribir).

### Avisos (v0.2)

- Notifications ← Memberships (**eventos**): `MembershipExpiring`, `MembershipExpired`, `MembershipActivated`.
- Notifications → Members (**Customer/Supplier**): pide canales activos, suscripciones push y el teléfono o correo descifrado para enviar (vía `members.service.contact_for_notification(member_id)`, que audita el descifrado con propósito `notify`).
- Notifications → Settings (**Conformist**): credenciales y canales habilitados.
- Notifications → Athletes (**eventos**, Sprint 10, S10-D42): `PersonalRecordSet` (con `restored`) y `PersonalRecordInvalidated` crean o cierran el aviso de récord; handler blando en `notifications/records.py`, arista `(notifications, athletes)`.

### Soporte

- Auth ← Members (**puerto `MemberPort`**, S10-D25): un usuario `member` apunta a un socio. La arista `auth -> members` es imposible (`members -> audit -> auth` ya existe y cerraría un ciclo); `auth/member_port.py` define el puerto (`login_email`, `is_alive`, `names`) y `members/service.py` lo registra al importarse. La única arista nueva es `(members, auth)`. Crear la cuenta de portal es una acción explícita del admin atendida por `auth` (`POST /members/{id}/portal-account`); `auth` obtiene el correo por el puerto con el propósito `auth_link` y lo guarda cifrado con índice ciego. La baja de un socio revoca sus sesiones con `auth.service.revoke_sessions_for_member`.
- TV → Training, Settings (**Conformist**).
- Dashboard → todos los de negocio (**Conformist**, solo lectura por services).
- Portal → Members, Memberships, Payments, Wods, Results, Athletes, Notifications (**Conformist**, solo filtrado por `member_id`; siete aristas de `portal`, S10-D29). `portal` no tiene `models.py`, proyecta cada salida campo a campo y no reexporta ningún esquema del panel. `GET /wods/today` no se abre al socio.
- Attachments ← Members (**Customer/Supplier**): Members pide subir foto y consentimiento con `owner_table = members`.
- Audit ← todos (**Published Language** por hook): cualquier tabla con `__audited__ = True` escribe auditoría sin llamar a nada. Audit no depende de nadie.
- Crypto ← Members, Athletes, Attachments, Auth (`auth.login_email`), Audit (firmas), Backup (firmas del bus, S10-D56) (**Shared Kernel** restringido): el bus es la única puerta (`encrypt`, `decrypt`, `blind_index`, `sign`, `verify`). Crypto no depende de ningún contexto de negocio.
- Settings ← Payments (medios), Classes (horas, cupo por defecto), Notifications (canales), TV (token), Members (versión de política de privacidad) (**Conformist**).

## 3. Diagrama

```
                 ┌──────────────┐      ┌──────────────┐
                 │   Settings   │      │    Audit     │◄── hook de toda tabla auditada
                 └──────┬───────┘      └──────────────┘
                        │ conformist
   ┌────────┐   C/S   ┌─┴──────────┐  eventos  ┌───────────┐
   │ Plans  │◄────────┤ Memberships│◄──────────┤ Payments  │
   └────────┘         │   (sell)   ├──────────►│           │
                      └─┬───┬──────┘ llamada   └───────────┘
            status_for  │   │ eventos (expiring, expired, activated)
   ┌────────┐           │   ▼
   │Members │◄──────────┘ ┌──────────────┐  contacto   ┌─────────┐
   │(cifrado)│◄───────────┤Notifications │────────────►│ Members │
   └───┬────┘             └──────────────┘             └─────────┘
       │ conformist (nombre, sexo)           ▲ eventos
   ┌───┴────┐  eventos   ┌──────────┐   ┌────┴─────┐  eventos  ┌──────────┐
   │Classes ├───────────►│Memberships│   │ Training │──────────►│ Athletes │
   └────────┘ checkin    └──────────┘   │wods+res. │           └──────────┘
                                        └────┬─────┘
                                             │ lectura con token de dispositivo
                                        ┌────┴─────┐
                                        │    TV    │
                                        └──────────┘
   Lectura compuesta: Dashboard (admin/coach) y Portal (/me) → services de todos.
   Shared kernel restringido: core/crypto (bus) y core/security (JWT, argon2, roles).
```

## 4. Orden de construcción derivado del mapa

Las flechas de dependencia fijan el orden; coincide con las versiones del plan:

1. `core` (db, security, events, audit, crypto bus) y `auth`, `settings`.
2. `members`, `plans`.
3. `memberships`, `payments` (juntos, por `sell` y los eventos).
4. `dashboard` (v0.1 mínimo), `audit` router.
5. `notifications` (v0.2) y proveedor OpenBao.
6. `attachments`, router de `crypto`, firma de auditoría (v0.3).
7. `classes` (v0.4).
8. `wods`, `results`, `tv` (v0.5).
9. `athletes` (v0.6).
10. `portal` (v1.0).

## 5. Lo que queda explícitamente prohibido entre contextos

- Importar `models` de otro módulo o hacer `JOIN` entre esquemas fuera del `service.py` dueño.
- Encadenar tres services en un router: cuando una acción interesa a varios contextos se emite un evento.
  - Precisión aprobada en el gate (G-04): una **lectura** sí puede recorrer aristas que ya existen en este mapa hasta profundidad 2, con consultas por lote, sin escribir ni emitir eventos y llamando a un solo service desde el router. Ejemplo: `members.service.list` pide `memberships.service.status_for(member_ids)`, que devuelve `{status, plan_id, plan_name, end_date}` resolviendo los nombres con `plans.service.names_for`. La prohibición de tres services sigue intacta para escrituras.
  - Dependencias mutuas entre services (G-03): el sentido minoritario usa un puerto registrado al arrancar si solo valida, o un import perezoso si es lectura de presentación, solo para los pares de la lista blanca (v0.1: memberships ↔ payments, members ↔ memberships, plans ↔ memberships; v0.4: members ↔ classes). Lo vigila `tests/architecture/test_service_import_graph.py`.
- Que cualquier contexto distinto de Members, Athletes, Attachments y Audit llame al bus de cifrado para campos que no son suyos.
- Que Payments cambie el estado de una membresía, o que Memberships edite un pago.

## 6. Preguntas acumuladas para el gate

- **P5 (resuelta en el gate del 21 de octubre de 2026 y reescrita por S10-D22 y S10-D26):** el correo de login de una cuenta `member` NO va en claro: se guarda cifrado con índice ciego (clase de dato `auth.login_email`, columnas `email_cipher` y `email_idx`, `auth.users.email` nulo). Las cuentas del personal conservan `email` en claro. Alternativa descartada: login por documento.
- **P6:** ¿Un coach puede ser también socio (entrena en el box)? Supuesto: sí; un usuario `coach` puede tener `member_id` opcional, y el portal se le muestra con el rol de coach ampliado en v1.1 (fuera de alcance ahora).
