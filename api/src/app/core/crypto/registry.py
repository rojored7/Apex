"""Registro de clases de dato (US-025 T1; N-04). Constante en código, no tabla.

`data_class` decide la llave; quien llama al bus nunca elige llave ni algoritmo. Cada
entrada declara si se cifra, el tipo de normalización del índice ciego (N-02), si se firma,
el tipo del valor y las columnas `esquema.tabla.columna` que la usan (texto, sin importar
modelos de ningún módulo: lo verifican US-030 y US-031).
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Literal

from app.core.crypto.errors import CryptoError

IndexKind = Literal["generic", "phone", "email"]
ValueType = Literal["str", "date", "json"]


@dataclass(frozen=True)
class DataClassSpec:
    name: str
    encrypt: bool
    index_kind: IndexKind | None
    sign: bool
    value_type: ValueType
    columns: tuple[str, ...]
    kem: bool = False
    """Clase de la fila `kem` (ML-KEM-768, S10-D50): sin cifrado, índice ni firma."""


_V01: tuple[DataClassSpec, ...] = (
    DataClassSpec("member.document", True, "generic", False, "str", ("members.members.document",)),
    DataClassSpec("member.phone", True, "phone", False, "str", ("members.members.phone",)),
    DataClassSpec("member.email", True, "email", False, "str", ("members.members.email",)),
    DataClassSpec("member.birth_date", True, None, False, "date", ("members.members.birth_date",)),
    DataClassSpec(
        "member.emergency_contact",
        True,
        None,
        False,
        "json",
        ("members.members.emergency_contact",),
    ),
    # S4B-D85: clase sin llave; solo da nombre a las filas de `crypto_ops` del respaldo de la KEK.
    DataClassSpec("kek.backup", False, None, False, "str", ()),
    # S6-D40: clase de firma de la cadena de auditoría; la fila `sign` la crea `init-keys` (D72).
    DataClassSpec("audit.signature", False, None, True, "str", ()),
    # S10-G1 (S10-D55): firma de los manifiestos de respaldo, ML-DSA-65 por omisión; su fila `sign`
    # la crea `init-keys --data-class backup.signature` (sin cifrado, índice ni columnas).
    DataClassSpec("backup.signature", False, None, True, "str", ()),
    # S10-K2 (S10-D50): clase de la fila `kem`; la crea `init-keys --data-class key.wrap`.
    DataClassSpec("key.wrap", False, None, False, "str", (), kem=True),
    # S6-D25: cifrado de los adjuntos sensibles; el blob textual se guarda en el objeto del
    # almacenamiento (no hay columna), por eso `columns=()`; sin índice ciego y sin firma.
    DataClassSpec("attachment.sensitive", True, None, False, "str", ()),
    # S9-D4, S9-D5: medidas corporales (`athletes.body_metrics`); claro de ancho fijo con marca de
    # campo (S9-D32); sin índice ciego ni firma. La DEK la crea `ensure_keys` al arrancar el api.
    # S10-A2 (S10-D26): correo de acceso de las cuentas `member` (`auth.users.email_cipher`), con
    # índice ciego de correo (`email_idx`) para el login; sin firma. Como `athlete.metric`, sus
    # llaves las crea `ensure_keys` al arrancar el api (sin paso `init-keys`).
    DataClassSpec("auth.login_email", True, "email", False, "str", ("auth.users.email_cipher",)),
    DataClassSpec(
        "athlete.metric",
        True,
        None,
        False,
        "str",
        (
            "athletes.body_metrics.weight_g",
            "athletes.body_metrics.height_cm",
            "athletes.body_metrics.body_fat_pct",
            "athletes.body_metrics.notes",
        ),
    ),
)

REGISTRY: Mapping[str, DataClassSpec] = {spec.name: spec for spec in _V01}

_active: Mapping[str, DataClassSpec] = REGISTRY


def get_spec(name: str) -> DataClassSpec:
    try:
        return _active[name]
    except KeyError:
        raise CryptoError("unknown_data_class", f"data_class desconocida: {name}") from None


def encrypting_specs() -> list[DataClassSpec]:
    return [s for s in _active.values() if s.encrypt]


def indexing_specs() -> list[DataClassSpec]:
    return [s for s in _active.values() if s.index_kind is not None]


def signing_specs() -> list[DataClassSpec]:
    return [s for s in _active.values() if s.sign]


@contextmanager
def override_registry(specs: Mapping[str, DataClassSpec]) -> Iterator[None]:
    """Solo para pruebas: sustituye el registro dentro del bloque."""
    global _active
    anterior = _active
    _active = dict(specs)
    try:
        yield
    finally:
        _active = anterior
