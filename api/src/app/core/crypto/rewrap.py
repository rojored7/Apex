"""Re-envoltura de las DEK a ML-KEM-768 y de vuelta a la clásica (S10-R1, US-199; S10-D54, S10-C9).

`rewrap-keys` cambia SOLO la envoltura de cada DEK (`wrapped_material`, `wrap_algorithm`,
`wrap_key_id`, `provider`): ningún blob `apx1.` de una columna cifrada ni de `audit.audit_log`
cambia, porque la DEK es la misma. El motor es el de `migration.py` (S5-D189): por llave, lectura
sin candado, `open` con la envoltura de la fila, `seal` con la del destino, `open` de lo nuevo y
`compare_digest` ANTES de una transacción corta con `FOR UPDATE` que escribe la cuádrupla y suma
uno al contador. Un fallo deja el job `rewrap_dek` en `failed` con un código (nunca texto del
proveedor) y repetir el comando lo reanuda.

- `plan_rewrap(rows, target, active_kem_id)` (pura): solo filas `encrypt|index` no retiradas.
  Destino `ML-KEM-768`: pendiente la que no es `ML-KEM-768` o cuelga de OTRA `kem` (re-encapsula
  hacia la activa). Destino `classic`: pendiente la `ML-KEM-768`; se envuelve con el custodio de la
  fila y `wrap_key_id` vuelve a nulo. Orden `(data_class, purpose, version, id)`.
- `rewrap_keys(...)`: sin pendientes no abre job. `max_keys` procesa una tanda y deja el job
  `failed` con el código `interrupted`. `dry_run` no escribe ni abre job.
- `database_error(nombre, allow_real=)` (pura) es la guarda de base de S10-D3: solo un nombre que
  termina en `_test`, `_smoke` o `_ensayo` pasa sin la bandera de la guía. Su texto nunca nombra la
  bandera. `current_database(session)` lee el nombre (`SELECT current_database()`).
- El candado de la KEK (`rotation.kek_lock`) y la auditoría las pone `cli_ops/rewrap_keys.py`.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final, Protocol
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.crypto.envelope import (
    CLASSIC_ALGORITHM,
    CLASSIC_WRAP,
    KEM_ALGORITHM,
    ClassicEnvelope,
    Envelope,
)
from app.core.crypto.errors import CryptoError
from app.core.crypto.migration import (
    KemDeLaFila,
    MigrationResult,
    Reenvoltura,
    SessionFactory,
    abrir_job,
    recorrer_llaves,
)
from app.core.crypto.models import DEK_PURPOSES, CryptoJob, CryptoKey
from app.core.crypto.provider import ProviderResolver

REWRAP_KIND: Final = "rewrap_dek"
TARGETS: Final = (KEM_ALGORITHM, CLASSIC_WRAP)
INTERRUPTED: Final = "interrupted"
"""Código con el que `--max-keys` deja el job `failed` al terminar su tanda."""
SAFE_DATABASE_SUFFIXES: Final = ("_test", "_smoke", "_ensayo")
GUIDE: Final = "docs/operacion/re-envoltura.md"


@dataclass(frozen=True, slots=True)
class WrapRowView:
    """Lo que el plan necesita de una fila de `crypto_keys` (sin material)."""

    id: UUID
    purpose: str
    data_class: str
    version: int
    state: str
    provider: str
    wrap_algorithm: str
    wrap_key_id: UUID | None


class _Fila(Protocol):
    """Lo que `_pending` lee: lo cumplen `WrapRowView` (solo lectura) y `CryptoKey`."""

    @property
    def purpose(self) -> str: ...

    @property
    def state(self) -> str: ...

    @property
    def wrap_algorithm(self) -> str: ...

    @property
    def wrap_key_id(self) -> UUID | None: ...


def _check_target(target: str, active_kem_id: UUID | None) -> None:
    if target not in TARGETS:
        raise CryptoError("unsupported", "el destino de la re-envoltura no se admite")
    if target == KEM_ALGORITHM and active_kem_id is None:
        raise CryptoError(
            "kem_missing", "no hay una fila kem activa: init-keys --data-class key.wrap"
        )


def _pending(fila: _Fila, target: str, active_kem_id: UUID | None) -> bool:
    if fila.purpose not in DEK_PURPOSES or fila.state == "retired":
        return False
    if target == KEM_ALGORITHM:
        return fila.wrap_algorithm != KEM_ALGORITHM or fila.wrap_key_id != active_kem_id
    return fila.wrap_algorithm == KEM_ALGORITHM


def plan_rewrap(
    rows: Sequence[WrapRowView], target: str, active_kem_id: UUID | None
) -> tuple[UUID, ...]:
    _check_target(target, active_kem_id)
    elegidas = [f for f in rows if _pending(f, target, active_kem_id)]
    elegidas.sort(key=lambda f: (f.data_class, f.purpose, f.version, f.id))
    return tuple(f.id for f in elegidas)


# Guarda de base (S10-D3) -----------------------------------------------------------------------


def database_error(name: str | None, *, allow_real: bool) -> str | None:
    """`None` si la base es de prueba o se pasó la bandera de la guía; si no, el rechazo (texto
    fijo: nombra la guía y la base, nunca la bandera)."""
    if allow_real or (name is not None and name.endswith(SAFE_DATABASE_SUFFIXES)):
        return None
    return (
        f"la base {name!r} no es de prueba (su nombre no termina en "
        f"{', '.join(SAFE_DATABASE_SUFFIXES)}): este comando no corre aquí; vea {GUIDE}"
    )


async def current_database(session: AsyncSession) -> str | None:
    return await session.scalar(select(func.current_database()))


# Lectura ---------------------------------------------------------------------------------------


async def _rows(session_factory: SessionFactory) -> tuple[list[WrapRowView], UUID | None]:
    """Las filas de `crypto_keys` sin material y la `kem` activa más nueva (o `None`)."""
    consulta = select(
        CryptoKey.id,
        CryptoKey.purpose,
        CryptoKey.data_class,
        CryptoKey.version,
        CryptoKey.state,
        CryptoKey.provider,
        CryptoKey.wrap_algorithm,
        CryptoKey.wrap_key_id,
    )
    kem = (
        select(CryptoKey.id)
        .where(CryptoKey.purpose == "kem", CryptoKey.state == "active")
        .order_by(CryptoKey.version.desc())
        .limit(1)
    )
    async with session_factory() as session:
        filas = [WrapRowView(*fila) for fila in (await session.execute(consulta)).all()]
        return filas, await session.scalar(kem)


async def wrap_counts(session: AsyncSession) -> dict[str, int]:
    """Filas de `crypto_keys` por `wrap_algorithm` (solo lectura; `--status`)."""
    consulta = select(CryptoKey.wrap_algorithm, func.count()).group_by(CryptoKey.wrap_algorithm)
    return {alg: int(n) for alg, n in (await session.execute(consulta)).all()}


async def last_job(session: AsyncSession) -> tuple[str, int, int] | None:
    """`(status, done, total)` del último job `rewrap_dek`, o `None`."""
    consulta = (
        select(CryptoJob.status, CryptoJob.done, CryptoJob.total)
        .where(CryptoJob.kind == REWRAP_KIND)
        .order_by(CryptoJob.created_at.desc())
        .limit(1)
    )
    fila = (await session.execute(consulta)).first()
    return None if fila is None else (fila[0], int(fila[1]), int(fila[2]))


async def status_lines(session: AsyncSession) -> list[str]:
    """`--status` (solo lectura): el conteo por `wrap_algorithm` y el último job; sin material."""
    async with session.begin():
        cuentas, ultimo = await wrap_counts(session), await last_job(session)
    lineas = [f"{alg}={cuentas[alg]}" for alg in sorted(cuentas)]
    return [*lineas, "ultimo_job=" + ("ninguno" if ultimo is None else "{} {}/{}".format(*ultimo))]


# Re-envoltura ----------------------------------------------------------------------------------


def _clasica_de(fila: CryptoKey, resolver: ProviderResolver) -> Envelope:
    """La envoltura clásica del custodio de la fila; el algoritmo debe ser el de ese proveedor."""
    if CLASSIC_ALGORITHM.get(fila.provider) != fila.wrap_algorithm:
        raise CryptoError("unwrap_failed", "el algoritmo de envoltura no coincide con la fila")
    return ClassicEnvelope(resolver(fila.provider))


def _reenvoltura(
    session_factory: SessionFactory,
    resolver: ProviderResolver,
    target: str,
    active_kem_id: UUID | None,
) -> Reenvoltura:
    def origen(fila: CryptoKey) -> Envelope:
        if fila.wrap_algorithm != KEM_ALGORITHM:
            return _clasica_de(fila, resolver)
        if fila.wrap_key_id is None:
            raise CryptoError("unwrap_failed", "la envoltura ML-KEM-768 no cita su fila kem")
        return KemDeLaFila(session_factory, resolver, fila.wrap_key_id)

    def destino(fila: CryptoKey) -> Envelope:
        if target == KEM_ALGORITHM and active_kem_id is not None:
            return KemDeLaFila(session_factory, resolver, active_kem_id, solo_activa=True)
        return ClassicEnvelope(resolver(fila.provider))

    return Reenvoltura(
        origen, destino, lambda fila: _pending(fila, target, active_kem_id), kem_solo_activa=True
    )


async def rewrap_keys(
    session_factory: SessionFactory,
    *,
    target: str,
    resolver: ProviderResolver,
    actor: UUID,
    dry_run: bool = False,
    max_keys: int | None = None,
) -> MigrationResult:
    """Re-envuelve las DEK hacia `target`. Sin pendientes (o con `dry_run`) no abre job. Con
    `max_keys` menor que los pendientes procesa esa tanda y deja el job `failed` con
    `interrupted`. Un fallo se devuelve con su código; otro job de llaves abierto lanza
    `MigrationInProgress`."""
    filas, kem_activa = await _rows(session_factory)
    plan = plan_rewrap(filas, target, kem_activa)
    if dry_run or not plan:
        return MigrationResult(len(plan), 0, 0)
    reenvoltura = _reenvoltura(session_factory, resolver, target, kem_activa)
    job = await abrir_job(session_factory, REWRAP_KIND, len(plan), actor)
    tanda = plan if max_keys is None else plan[:max_keys]
    cortada = len(tanda) < len(plan)
    return await recorrer_llaves(
        session_factory,
        job,
        tanda,
        reenvoltura,
        actor=actor,
        interrumpir_con=INTERRUPTED if cortada else None,
    )


def audit_detail(
    target: str,
    database: str | None,
    real_flag: bool,
    result: MigrationResult | None = None,
) -> dict[str, object]:
    """Detalle de auditoría de una corrida (sin material); sin `result` es un aborto inesperado."""
    detalle: dict[str, object] = {"event": "rewrap_keys", "to": target, "database": database}
    detalle["real_database_flag"] = real_flag
    if result is None:
        return detalle | {"aborted": True}
    detalle |= {"total": result.total, "done": result.done, "skipped": result.skipped}
    if result.error is not None:
        detalle["interrupted" if result.failed_key_id is None else "failed"] = True
    return detalle


ERROR_TEXTS: Final[dict[str, str]] = {"kem_missing": "no hay una fila kem activa"}


def error_text(code: str) -> str:
    """Texto para el operador de un código de `CryptoError` con explicación propia (PY-L3); el
    resto sale con su código tal cual."""
    return ERROR_TEXTS.get(code, code)
