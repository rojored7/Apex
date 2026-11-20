"""Diff y marcador de blobs del detalle de auditoría (S4A-B4, US-103; S4A-D17, S4A-D18, S4A-D52).

Privado de `audit` (`PRIVATE_HELPERS["audit"]`); funciones puras, sin base ni bus de cifrado (el
módulo no importa `core.crypto`: parte el texto según el formato de `CLAUDE.md`, y una prueba fija
la paridad del prefijo y del separador con `core/crypto`).

- `blob_marker(value)`: para un texto `apx1.<key_id>.<alg>.<nonce>.<ct>` (cinco partes separadas
  por `BLOB_SEPARATOR`, `key_id` UUID, `alg` no vacío) devuelve `{"encrypted": True, "key_id":
  "<uuid en minúsculas>", "alg": "<alg>"}`; cualquier otra cosa (texto sin el prefijo, blob mal
  formado, no texto) da `None`.
- `redact_blobs(mapping)`: copia del diccionario con cada blob sustituido por su marcador, también
  dentro de diccionarios y listas anidados; `None` da `None`. Nunca muta la entrada. Toda clave
  `*_idx` con valor sale como `***` (`REDACTED`), también en `changes`, aunque la fila antigua
  traiga el HMAC (S4A-V10 L-3); `ip` y el resto siguen tal cual para el admin. Un texto que
  contiene `apx1.` en cualquier posición y no es un blob bien formado desde el inicio tampoco sale
  tal cual: va como `MALFORMED_BLOB_MARKER` (`key_id` y `alg` nulos) y su `FieldChange.encrypted`
  es verdadero (S4A-D105, revisión de B4). Más allá de `MAX_DEPTH` (32) niveles el valor sale
  como `TRUNCATED_MARKER` (`{"truncated": true}`), nunca un `RecursionError`.
- `diff(before, after, action)`: lista de `FieldChange` ordenada por nombre de campo. `insert`
  (o `before` nulo): todo `added`; `delete` (o `after` nulo): todo `removed`; `update`: solo los
  campos distintos (`changed`; `added`/`removed` si el campo falta de un lado), un `update` sin
  cambios da `[]`; en las lecturas (`reveal`, `login`, `verify`, `download`, `export`) se ignora
  `before` y todo `after` es `added`. `encrypted` es verdadero si el valor de antes o de después
  es un blob; los valores salen ya con el marcador.
- `history_fields(entry)` y `history_purpose(entry)` (S4A-B5, US-106; S4A-D20, S4A-D50): los
  nombres de campo (nunca valores) y el propósito de un `reveal` automático para el historial
  del socio que ve el coach.
- `reduce_entry(entry) -> AuditEntryView` (S4A-B8, US-110; S4A-D28): la vista reducida del
  tablero; `before` y `after` solo con las llaves de `REDUCED_FIELDS` (`None` sigue `None`).
  Ningún blob `apx1.`, ni `reference`, ni `void_reason`, ni otra columna sale de aquí. Pura.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from types import MappingProxyType
from typing import Any, Final, cast
from uuid import UUID

from app.core.audit import REDACTED, TECHNICAL_COLUMNS, AuditAction, AuditEntry
from app.modules.audit.schemas import AuditEntryView, ChangeKind, FieldChange, HistoryPurpose

__all__ = [
    "BLOB_PARTS",
    "BLOB_PREFIX",
    "BLOB_SEPARATOR",
    "ENCRYPTED_MARK",
    "HIDDEN_HISTORY_FIELDS",
    "HIDDEN_HISTORY_FIELDS_BY_TABLE",
    "MALFORMED_BLOB_MARKER",
    "MAX_DEPTH",
    "READ_ACTIONS",
    "REDUCED_FIELDS",
    "TRUNCATED_MARKER",
    "FieldChange",
    "blob_marker",
    "diff",
    "history_fields",
    "history_purpose",
    "mask_health_changes",
    "mask_health_fields",
    "redact_blobs",
    "reduce_entry",
]

BLOB_SEPARATOR: Final = "."
BLOB_PREFIX: Final = "apx1" + BLOB_SEPARATOR
BLOB_PARTS: Final = 5
READ_ACTIONS: Final[frozenset[str]] = frozenset({"reveal", "login", "verify", "download", "export"})
MALFORMED_BLOB_MARKER: Final[Mapping[str, Any]] = MappingProxyType(
    {"encrypted": True, "key_id": None, "alg": None}
)
"""Marcador de un texto que contiene `apx1.` (en cualquier posición) y no es un blob bien formado
desde el inicio (S4A-D105; revisión de B4, L): por seguridad tampoco sale tal cual."""
MAX_DEPTH: Final = 32
"""Profundidad máxima que recorren `redact_blobs` y `diff` (revisión de B4, L): más abajo, el
valor se sustituye por `TRUNCATED_MARKER` en vez de agotar la pila (500)."""
TRUNCATED_MARKER: Final[Mapping[str, Any]] = MappingProxyType({"truncated": True})
INDEX_SUFFIX: Final = "_idx"
"""Sufijo de las columnas de índice ciego: nunca salen en el historial y en el detalle su valor va
como `REDACTED` (`***`), aunque una fila antigua traiga el HMAC (S4A-V10 L-3)."""
FIELD_DEPTH: Final = 2
"""Nivel de un campo de `before`/`after` (el diccionario de la fila es el nivel 1)."""
_TOKEN: Final = re.compile(r"[A-Za-z0-9_-]+")
"""`alg`, nonce y cifrado de un blob bien formado: no vacíos y en base64url (`fullmatch`, así un
salto de línea final no pasa)."""


def blob_marker(value: object) -> dict[str, Any] | None:
    """El marcador `{"encrypted", "key_id", "alg"}` de un blob `apx1.`; si no lo es, `None`."""
    if not isinstance(value, str) or not value.startswith(BLOB_PREFIX):
        return None
    partes = value.split(BLOB_SEPARATOR)
    if len(partes) != BLOB_PARTS:
        return None
    _, key_id, alg, nonce, cifrado = partes
    if not all(_TOKEN.fullmatch(parte) for parte in (alg, nonce, cifrado)):
        return None  # vacío o con espacios, saltos u otros caracteres fuera de base64url
    try:
        llave = UUID(key_id)
    except ValueError:
        return None
    return {"encrypted": True, "key_id": str(llave), "alg": alg}


def _is_blob_like(value: object) -> bool:
    """Todo texto que contiene `apx1.` en cualquier posición (con espacios o saltos delante,
    incrustado o mal formado; S4A-D105 y revisión de B4)."""
    return isinstance(value, str) and BLOB_PREFIX in value


def _redact_value(value: Any, depth: int) -> Any:
    """El valor con cada blob sustituido; recursivo en diccionarios y listas hasta `MAX_DEPTH`,
    sin mutar."""
    if depth > MAX_DEPTH:
        return dict(TRUNCATED_MARKER)
    if _is_blob_like(value):
        return blob_marker(value) or dict(MALFORMED_BLOB_MARKER)
    if isinstance(value, Mapping):
        return {clave: _redact_item(clave, interno, depth + 1) for clave, interno in value.items()}
    if isinstance(value, list | tuple):
        return [_redact_value(interno, depth + 1) for interno in value]
    return value


def _redact_item(key: object, value: Any, depth: int) -> Any:
    """El valor de la clave `key`: `REDACTED` si es un índice ciego (`*_idx`) con valor (un `None`
    sigue `None`: no hay nada que tapar); si no, `_redact_value`."""
    if isinstance(key, str) and key.endswith(INDEX_SUFFIX) and value is not None:
        return REDACTED
    return _redact_value(value, depth)


def redact_blobs(mapping: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """Copia de `mapping` con cada blob (también anidado) sustituido por su marcador y cada
    `*_idx` con valor como `***`."""
    if mapping is None:
        return None
    return {clave: _redact_item(clave, valor, FIELD_DEPTH) for clave, valor in mapping.items()}


def _change(field: str, before: Mapping[str, Any], after: Mapping[str, Any]) -> FieldChange | None:
    """El cambio de un campo (comparado en crudo: dos blobs distintos de la misma llave son un
    cambio aunque sus marcadores coincidan); `None` si el valor no cambió."""
    antes, despues = before.get(field), after.get(field)
    if field not in before:
        kind: ChangeKind = "added"
    elif field not in after:
        kind = "removed"
    elif antes == despues:
        return None
    else:
        kind = "changed"
    return FieldChange(
        field=field,
        kind=kind,
        before=_redact_item(field, antes, FIELD_DEPTH),
        after=_redact_item(field, despues, FIELD_DEPTH),
        encrypted=_contains_blob(antes, FIELD_DEPTH) or _contains_blob(despues, FIELD_DEPTH),
    )


def _contains_blob(value: Any, depth: int) -> bool:
    """Si hay un blob hasta `MAX_DEPTH`; lo de más abajo sale truncado, sin datos."""
    if depth > MAX_DEPTH:
        return False
    if _is_blob_like(value):
        return True
    if isinstance(value, Mapping):
        return any(_contains_blob(interno, depth + 1) for interno in value.values())
    if isinstance(value, list | tuple):
        return any(_contains_blob(interno, depth + 1) for interno in value)
    return False


def diff(
    before: Mapping[str, Any] | None, after: Mapping[str, Any] | None, action: str
) -> list[FieldChange]:
    """Cambios campo a campo, ordenados por nombre (ver el docstring del módulo)."""
    antes: Mapping[str, Any] = {} if before is None or action in READ_ACTIONS else before
    despues: Mapping[str, Any] = {} if after is None else after
    cambios = (_change(campo, antes, despues) for campo in sorted({*antes, *despues}))
    return [cambio for cambio in cambios if cambio is not None]


# Historial del socio (S4A-B5, US-106; S4A-D20, S4A-D50) ------------------------------------

HIDDEN_HISTORY_FIELDS: Final[frozenset[str]] = frozenset({"reference", "void_reason"})
"""Nombres que el historial del socio nunca muestra (S4A-D20: de `payments.payments` no salen
`reference` ni `void_reason`, ni su nombre)."""
HIDDEN_HISTORY_FIELDS_BY_TABLE: Final[Mapping[str, frozenset[str]]] = MappingProxyType(
    {"athletes.body_metrics": frozenset({"weight_g", "height_cm", "body_fat_pct", "notes"})}
)
"""Nombres ocultos SOLO de esa tabla (S9-D19, L-C de la revisión de A1): los cuatro campos de salud
de las medidas; `notes` de otra tabla sí se muestra."""


def history_fields(entry: AuditEntry) -> list[str]:
    """Nombres de campo de una entrada para el historial del socio, sin valores (S4A-D20).

    `insert` y `delete` -> `[]`; `update` -> las columnas que cambiaron, ordenadas, sin `*_idx`,
    sin las técnicas (`core.audit.TECHNICAL_COLUMNS`) y sin `HIDDEN_HISTORY_FIELDS`; `reveal` ->
    `[after["field"]]` o, en el `reveal` por lote de las medidas propias (S10-B4), los nombres de
    `after["fields"]` (nunca `count`, `ip` ni `purpose`); cualquier otra acción -> `[]`. Pura."""
    if entry.action == "update":
        antes, despues = entry.before or {}, entry.after or {}
        cambiadas = {c for c in {*antes, *despues} if antes.get(c) != despues.get(c)}
        ocultos = HIDDEN_HISTORY_FIELDS_BY_TABLE.get(entry.table_name, frozenset())
        return sorted(c for c in cambiadas if _shown_in_history(c) and c not in ocultos)
    if entry.action == "reveal":
        despues = entry.after or {}
        campos = despues.get("fields")  # S10-B4: el `reveal` por lote lleva la lista y `count`
        if isinstance(campos, list):
            return [c for c in campos if isinstance(c, str) and c]
        campo = despues.get("field")
        return [campo] if isinstance(campo, str) and campo else []
    return []


def _shown_in_history(key: str) -> bool:
    """Falso para `*_idx`, las columnas técnicas y `HIDDEN_HISTORY_FIELDS` (S4A-D20)."""
    return not (
        key.endswith(INDEX_SUFFIX) or key in TECHNICAL_COLUMNS or key in HIDDEN_HISTORY_FIELDS
    )


def history_purpose(entry: AuditEntry) -> HistoryPurpose | None:
    """El propósito de un `reveal` automático (`after["purpose"]`, `notify` o `auth_link`;
    S4A-D50, M-6.3); `None` en el `reveal` interactivo, en otra acción o con un valor fuera del
    conjunto cerrado. Pura."""
    if entry.action != "reveal":
        return None
    proposito = (entry.after or {}).get("purpose")
    if proposito == "notify":
        return "notify"
    if proposito == "auth_link":
        return "auth_link"
    return None


# Vista reducida del tablero (S4A-B8, US-110; S4A-D28) -------------------------------------

REDUCED_FIELDS: Final[frozenset[str]] = frozenset(
    {"member_id", "plan_id", "membership_id", "amount_cop", "voided", "deleted_at", "status"}
)
"""Lista blanca de llaves de `before`/`after` que llegan al tablero (S4A-D28)."""


def reduce_entry(entry: AuditEntry) -> AuditEntryView:
    """La fila como `AuditEntryView` con `before`/`after` filtrados por `REDUCED_FIELDS`."""
    return AuditEntryView(
        seq=entry.seq,
        at=entry.at,
        user_id=entry.user_id,
        action=cast("AuditAction", entry.action),
        table_name=entry.table_name,
        record_id=entry.record_id,
        subject_member_id=entry.subject_member_id,
        before=_reduced(entry.before),
        after=_reduced(entry.after),
    )


def _reduced(values: Mapping[str, Any] | None) -> Mapping[str, Any] | None:
    """Copia nueva de solo lectura con las llaves de `REDUCED_FIELDS`; `None` sigue `None`."""
    if values is None:
        return None
    return MappingProxyType({k: v for k, v in values.items() if k in REDUCED_FIELDS})


# Detalle de una entrada: campos de salud (S9-A2, L-8) ---------------------------------------

ENCRYPTED_MARK: Final = "cifrado"
"""Lo que el detalle muestra en lugar del valor de un campo de salud (sin llave, algoritmo ni
largo del blob)."""


def mask_health_fields(table_name: str, mapping: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """Copia de `mapping` con los campos de `HIDDEN_HISTORY_FIELDS_BY_TABLE[table_name]` que
    tengan valor sustituidos por `ENCRYPTED_MARK`, tenga o no forma de blob (se decide por tabla y
    campo). Un `None` sigue `None`; las demás tablas pasan sin cambio."""
    if mapping is None:
        return None
    ocultos = HIDDEN_HISTORY_FIELDS_BY_TABLE.get(table_name, frozenset())
    return {
        clave: ENCRYPTED_MARK if clave in ocultos and valor is not None else valor
        for clave, valor in mapping.items()
    }


def mask_health_changes(table_name: str, cambios: list[FieldChange]) -> list[FieldChange]:
    """Los `changes` con los campos de salud de la tabla marcados `ENCRYPTED_MARK` a cada lado
    (con valor) y `encrypted = True`."""
    ocultos = HIDDEN_HISTORY_FIELDS_BY_TABLE.get(table_name, frozenset())
    if not ocultos:
        return cambios
    return [
        c.model_copy(
            update={
                "before": ENCRYPTED_MARK if c.before is not None else None,
                "after": ENCRYPTED_MARK if c.after is not None else None,
                "encrypted": True,
            }
        )
        if c.field in ocultos
        else c
        for c in cambios
    ]
