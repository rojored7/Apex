"""Migración de proveedor de llaves y motor común de re-envoltura (S5-B2; S5-D18, D55a, D183).

Contrato (`tests/crypto/test_migrate_provider.py`, `test_rotate_kek.py`):
- `plan_provider_migration(rows, from_)`: ids de las filas `encrypt|index` con `provider == from_`,
  en cualquier `state` (también `retired`, S5-D18), ordenadas por `(data_class, purpose, version)`.
  Las filas `sign` NO entran (S5-D183): guardan una referencia (`local:sign-ed25519` o el nombre de
  la llave Transit), no material envuelto con la KEK (S5-D9); su cambio de proveedor es de EP-17.
- `migrate_provider` abre un `CryptoJob(kind="migrate_provider", data_class=None)` o reanuda el
  `failed` del mismo tipo y, por llave y en su propia transacción: `FOR UPDATE`, `unwrap` con el
  origen, `wrap` con el destino (el MISMO `bytearray` de la DEK), `unwrap` del nuevo,
  `hmac.compare_digest` y solo entonces `UPDATE wrapped_material, provider`; `crypto_ops` `unwrap`
  y `wrap` con `batch_id == job.id`; la DEK queda en ceros en `finally`, también si `wrap` falla.
- Un fallo del proveedor NO se propaga: el job queda `failed` con un código (`^[a-z_]+$`, nunca
  texto del servidor) y el resultado trae `failed_key_id`. Otro job abierto (`pending`/`running`,
  de cualquier clase) lanza `MigrationInProgress` sin tocar nada. `dry_run` no escribe ni llama.
- S5-D189: la red no corre bajo candado de fila: se lee la fila sin candado, se hace
  `unwrap`/`wrap`/`unwrap` y una transacción corta con `FOR UPDATE` escribe solo si la fila sigue
  igual (si cambió se salta y se reevalúa en la corrida siguiente). Un job `running` del mismo tipo
  se reanuda como el `failed`; una base ocupada deja el job `failed` con el código `busy`; toda
  otra excepción (también las que no son `Exception`) lo deja `failed` y se relanza.
- S5-D190: un job `rotate|reencrypt` abierto de cualquier clase impide migrar y re-envolver (y
  `service.start_rotation` rechaza si hay uno de estos), porque ambos cambian el mismo material.
- `verify_provider` cuenta las filas `encrypt|index` fuera de `expected` (solo lectura): comprueba
  la UBICACIÓN, no que cada envoltura abra.
- La auditoría (`audit.audit_log`) la escribe el `cli_ops`, no este módulo.
"""

from __future__ import annotations

import hmac
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Final
from uuid import UUID

from sqlalchemy import Select, and_, func, or_, select, update
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import aliased

from app.core.clock import current_clock
from app.core.context import actor_scope, batch_scope
from app.core.crypto import oplog
from app.core.crypto.envelope import (
    CLASSIC_ALGORITHM,
    KEM_ALGORITHM,
    ClassicEnvelope,
    Envelope,
    KemEnvelope,
    Sealed,
    Unwrapper,
)
from app.core.crypto.errors import CryptoError
from app.core.crypto.models import WRAPPED_PURPOSES, CryptoJob, CryptoKey
from app.core.crypto.openbao_wire import parse_version
from app.core.crypto.provider import ProviderResolver
from app.core.db import DatabaseBusy, translate_busy

SessionFactory = async_sessionmaker[AsyncSession]

OPEN_STATES: Final = ("pending", "running")
RESUMABLE_STATES: Final = ("pending", "running", "failed")
ROTATION_KINDS: Final = ("rotate", "reencrypt")
"""Jobs de rotación de llaves de datos: no conviven con una migración ni con un rewrap (S5-D190)."""
MAX_ERROR: Final = 100
_KEM_CARGABLE: Final = ("active", "decrypt_only")


class MigrationInProgress(Exception):
    """Hay otro job de `crypto_jobs` abierto: no se inicia una migración (S5-D18)."""


@dataclass(frozen=True, slots=True)
class KeyRowView:
    """Lo que el plan necesita de una fila de `crypto_keys` (sin material)."""

    id: UUID
    purpose: str
    data_class: str
    version: int
    state: str
    provider: str
    wrap_algorithm: str = ""


@dataclass(frozen=True, slots=True)
class MigrationResult:
    total: int
    done: int
    skipped: int
    failed_key_id: UUID | None = None
    job_id: UUID | None = field(default=None, compare=False)
    """Id del job (la auditoría del CLI lo usa como `record_id`); fuera de la igualdad."""
    error: str | None = field(default=None, compare=False)
    """Código del fallo (`^[a-z_]+$`, p. ej. `busy`); nunca texto del proveedor."""


@dataclass(frozen=True, slots=True)
class JobHandle:
    id: UUID
    total: int
    done: int


@dataclass(frozen=True)
class Reenvoltura:
    """Qué hacer con cada fila: abrirla con `origen(fila)` y cerrarla con `destino(fila)`.

    `aplicable` se evalúa bajo `FOR UPDATE`: si otro proceso ya la dejó lista, se salta.
    `version_esperada` (re-envoltura de OpenBao) exige que la envoltura nueva sea de esa versión.
    """

    origen: Callable[[CryptoKey], Envelope]
    destino: Callable[[CryptoKey], Envelope]
    aplicable: Callable[[CryptoKey], bool]
    version_esperada: int | None = None
    kem_solo_activa: bool = False
    """La `kem` que sella debe seguir `active` bajo candado (`rewrap-keys`, revisión de S10-R1)."""


def _rango(fila: KeyRowView) -> int:
    """Primero la `kem` (S10-C10: sin su semilla en el destino las DEK `apxk1` no se mueven),
    luego las DEK clásicas y al final las `apxk1`, que se re-encapsulan con la misma `kem`."""
    if fila.purpose == "kem":
        return 0
    return 2 if fila.wrap_algorithm == KEM_ALGORITHM else 1


def plan_provider_migration(rows: Sequence[KeyRowView], from_: str) -> tuple[UUID, ...]:
    elegidas = [f for f in rows if f.provider == from_ and f.purpose in WRAPPED_PURPOSES]
    elegidas.sort(key=lambda f: (_rango(f), f.data_class, f.purpose, f.version))
    return tuple(f.id for f in elegidas)


async def listar_filas(session_factory: SessionFactory) -> list[KeyRowView]:
    consulta = select(
        CryptoKey.id,
        CryptoKey.purpose,
        CryptoKey.data_class,
        CryptoKey.version,
        CryptoKey.state,
        CryptoKey.provider,
        CryptoKey.wrap_algorithm,
    )
    async with session_factory() as session:
        return [KeyRowView(*fila) for fila in (await session.execute(consulta)).all()]


# Jobs ------------------------------------------------------------------------------------------


async def abrir_job(
    session_factory: SessionFactory, kind: str, pendientes: int, actor: UUID
) -> JobHandle:
    """Reanuda el job `failed` del mismo tipo o abre uno nuevo; otro abierto lo impide."""
    try:
        with actor_scope(actor):
            async with session_factory() as session, session.begin():
                return await _abrir(session, kind, pendientes, actor)
    except IntegrityError:
        raise MigrationInProgress("hay otro job de llaves en curso") from None


async def _abrir(session: AsyncSession, kind: str, pendientes: int, actor: UUID) -> JobHandle:
    conflicto = await session.scalar(
        select(CryptoJob.id)
        .where(
            or_(
                and_(CryptoJob.status.in_(OPEN_STATES), CryptoJob.kind != kind),
                and_(CryptoJob.kind.in_(ROTATION_KINDS), CryptoJob.status.in_(RESUMABLE_STATES)),
            )
        )
        .limit(1)
    )
    if conflicto is not None:
        raise MigrationInProgress("hay otro job de llaves en curso")
    previo = (
        await session.execute(
            select(CryptoJob)
            .where(CryptoJob.kind == kind, CryptoJob.status.in_(RESUMABLE_STATES))
            .order_by(CryptoJob.created_at.desc())
            .limit(1)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar()
    if previo is None:
        job = CryptoJob(
            kind=kind,
            data_class=None,
            status="running",
            total=pendientes,
            done=0,
            started_at=current_clock().now_utc(),
            created_by=actor,
        )
        session.add(job)
    else:
        job = previo
        job.status, job.error, job.finished_at = "running", None, None
        job.total = max(job.total, job.done + pendientes)
    await session.flush()
    return JobHandle(job.id, job.total, job.done)


async def cerrar_job(session_factory: SessionFactory, job_id: UUID, *, error: str | None) -> None:
    """`done` (con `done = total`) o `failed` con un código; en su propia transacción."""
    consulta = (
        select(CryptoJob)
        .where(CryptoJob.id == job_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    async with session_factory() as session, session.begin():
        job = (await session.execute(consulta)).scalar_one()
        job.finished_at = current_clock().now_utc()
        if error is None:
            job.status, job.done, job.error = "done", job.total, None
        else:
            job.status, job.error = "failed", error[:MAX_ERROR]


# Una llave -------------------------------------------------------------------------------------


def _poner_en_ceros(buffer: bytearray) -> None:
    buffer[:] = bytes(len(buffer))


async def _envolver_verificado(fila: CryptoKey, r: Reenvoltura) -> Sealed:
    """Abre con el origen, envuelve con el destino y comprueba la envoltura nueva.

    La DEK viaja como el mismo `bytearray` y queda en ceros aunque algo falle. Los `bytes` que
    devuelve un proveedor no se pueden borrar: es el límite de la interfaz.
    """
    dek, comprobada = bytearray(), bytearray()
    try:
        dek.extend(await r.origen(fila).open(bytes(fila.wrapped_material), key_id=fila.id))
        destino = r.destino(fila)
        nuevo = await destino.seal(dek, key_id=fila.id)
        if r.version_esperada is not None and parse_version(nuevo.material) != r.version_esperada:
            raise CryptoError("unwrap_failed", "la envoltura nueva no es de la última versión")
        comprobada.extend(await destino.open(nuevo.material, key_id=fila.id))
        if not hmac.compare_digest(dek, comprobada):
            raise CryptoError("unwrap_failed", "la DEK verificada no coincide con la original")
        return nuevo
    finally:
        _poner_en_ceros(dek)
        _poner_en_ceros(comprobada)


async def _una_llave(
    session_factory: SessionFactory, key_id: UUID, job_id: UUID, actor: UUID, r: Reenvoltura
) -> bool:
    """Re-envuelve una llave sin sostener ningún candado mientras se habla con el proveedor
    (S5-D189): lectura sin candado, `unwrap`/`wrap`/`unwrap`, y una transacción corta con
    `FOR UPDATE` que solo escribe si la fila sigue igual. `True` si la escribió; `False` si ya
    estaba lista o cambió entretanto (se reevalúa en la corrida siguiente)."""
    with actor_scope(actor), batch_scope(job_id):
        async with session_factory() as lectura:
            fila = (await lectura.execute(_consulta(key_id))).scalar_one()
        nuevo = await _envolver_verificado(fila, r) if r.aplicable(fila) else None
        viejo = _cuadrupla(fila)
        async with session_factory() as session, session.begin():
            actual = (await session.execute(_consulta(key_id).with_for_update())).scalar_one()
            escribir = nuevo is not None and _cuadrupla(actual) == viejo
            if escribir and nuevo is not None and nuevo.wrap_algorithm == KEM_ALGORITHM:
                escribir = await _kem_sigue_igual(session, nuevo, r.kem_solo_activa)
            if escribir and nuevo is not None:
                for verbo in ("unwrap", "wrap"):
                    oplog.record(
                        verbo,
                        data_class=actual.data_class,
                        key_id=actual.id,
                        key_version=actual.version,
                    )
                actual.wrapped_material, actual.provider = nuevo.material, nuevo.provider
                actual.wrap_algorithm, actual.wrap_key_id = nuevo.wrap_algorithm, nuevo.wrap_key_id
            await session.execute(
                update(CryptoJob).where(CryptoJob.id == job_id).values(done=CryptoJob.done + 1)
            )
    return escribir


async def _kem_sigue_igual(session: AsyncSession, nuevo: Sealed, solo_activa: bool = False) -> bool:
    """Bajo `FOR SHARE` de la `kem`: sigue cargable y en el proveedor con el que se selló (si no,
    la etiqueta `provider` de la DEK quedaría incoherente; la corrida siguiente la repara)."""
    consulta = select(CryptoKey).where(CryptoKey.id == nuevo.wrap_key_id)
    kem = (
        await session.execute(consulta.with_for_update(read=True, key_share=True))
    ).scalar_one_or_none()
    return (
        kem is not None
        and kem.provider == nuevo.provider
        and kem.state in (("active",) if solo_activa else _KEM_CARGABLE)
    )


def _cuadrupla(fila: CryptoKey) -> tuple[str, bytes, str, UUID | None]:
    """Lo que cambia al re-envolver; si difiere entre la lectura y el `FOR UPDATE`, se salta."""
    return fila.provider, bytes(fila.wrapped_material), fila.wrap_algorithm, fila.wrap_key_id


def _consulta(key_id: UUID) -> Select[CryptoKey]:
    return select(CryptoKey).where(CryptoKey.id == key_id).execution_options(populate_existing=True)


async def recorrer_llaves(
    session_factory: SessionFactory,
    job: JobHandle,
    ids: Sequence[UUID],
    r: Reenvoltura,
    *,
    actor: UUID,
    interrumpir_con: str | None = None,
) -> MigrationResult:
    """Re-envuelve `ids` en orden. Un `CryptoError` o una base ocupada (`lock_timeout`,
    `statement_timeout`, interbloqueo) dejan el job `failed` con un código y se devuelven, no se
    propagan; cualquier otra excepción, también las que no son `Exception`, lo deja `failed` y se
    relanza (S5-D189). Con `interrumpir_con`, `ids` es solo una tanda: al terminarla el job queda
    `failed` con ese código (no `done`) y se reanuda repitiendo el comando (`--max-keys`, S10-D54);
    el resultado trae el código en `error` y ningún `failed_key_id`."""
    hechas, saltadas = job.done, 0
    for key_id in ids:
        try:
            aplicada = await _una_llave(session_factory, key_id, job.id, actor, r)
        except BaseException as error:
            codigo = _codigo(error)
            await cerrar_job(session_factory, job.id, error=codigo or "unexpected")
            if codigo is None:
                raise
            return MigrationResult(job.total, hechas, saltadas, key_id, job.id, codigo)
        hechas, saltadas = hechas + 1, saltadas + (0 if aplicada else 1)
    if interrumpir_con is not None:
        await cerrar_job(session_factory, job.id, error=interrumpir_con)
        return MigrationResult(job.total, hechas, saltadas, None, job.id, interrumpir_con)
    await cerrar_job(session_factory, job.id, error=None)
    return MigrationResult(job.total, job.total, saltadas, None, job.id)


def _codigo(error: BaseException) -> str | None:
    """Código de un fallo recuperable (se informa y se reanuda) o `None` si debe propagarse."""
    if isinstance(error, CryptoError):
        return error.code
    if isinstance(error, DatabaseBusy) or (
        isinstance(error, DBAPIError) and translate_busy(error) is not None
    ):
        return "busy"
    return None


# Migración y verificación ----------------------------------------------------------------------


class KemDeLaFila:
    """La envoltura `apxk1` de una DEK: lee la fila `kem` a la que apunta cada vez (la semilla se
    abre por operación y se pone en ceros, M-11). Así una DEK abre con la `kem` en el proveedor en
    que esté AHORA, sin mirar su propia etiqueta `provider` (reanudación con envolturas mixtas).
    Con `solo_activa`, la fila debe estar `active` (el destino de una re-envoltura: S10-D54)."""

    def __init__(
        self,
        session_factory: SessionFactory,
        resolver: ProviderResolver,
        kem_id: UUID,
        *,
        solo_activa: bool = False,
    ) -> None:
        self._factory, self._resolver, self._kem_id = session_factory, resolver, kem_id
        self._estados = ("active",) if solo_activa else _KEM_CARGABLE

    async def _envoltura(self) -> KemEnvelope:
        async with self._factory() as session:
            fila = await session.get(CryptoKey, self._kem_id)
        if fila is None or fila.purpose != "kem" or fila.state not in self._estados:
            raise CryptoError("unwrap_failed", "la fila kem no existe")
        abridor = Unwrapper(self._resolver)
        return KemEnvelope(fila.id, fila.provider, lambda: abridor.open_kem_seed(fila))

    async def seal(self, dek: bytes | bytearray, *, key_id: UUID) -> Sealed:
        return await (await self._envoltura()).seal(dek, key_id=key_id)

    async def open(self, material: bytes, *, key_id: UUID) -> bytes:
        return await (await self._envoltura()).open(material, key_id=key_id)


def _reenvoltura_de_proveedor(
    session_factory: SessionFactory, resolver: ProviderResolver, from_: str, to: str
) -> Reenvoltura:
    """Clásicas y `kem` (su semilla) pasan por `unwrap` + `wrap`; las `apxk1` se vuelven a
    encapsular con la misma `kem`, que para entonces ya está en el destino."""

    def por_fila(fila: CryptoKey, proveedor: str) -> Envelope:
        if fila.wrap_algorithm != KEM_ALGORITHM:
            return ClassicEnvelope(resolver(proveedor))
        if fila.wrap_key_id is None:
            raise CryptoError("unwrap_failed", "la envoltura ML-KEM-768 no cita su fila kem")
        return KemDeLaFila(session_factory, resolver, fila.wrap_key_id)

    soportadas = (*CLASSIC_ALGORITHM.values(), KEM_ALGORITHM)
    return Reenvoltura(
        lambda fila: por_fila(fila, from_),
        lambda fila: por_fila(fila, to),
        lambda fila: fila.provider == from_ and fila.wrap_algorithm in soportadas,
    )


async def migrate_provider(
    session_factory: SessionFactory,
    *,
    from_: str,
    to: str,
    resolver: ProviderResolver,
    actor: UUID,
    dry_run: bool = False,
) -> MigrationResult:
    plan = plan_provider_migration(await listar_filas(session_factory), from_)
    if dry_run or not plan:
        return MigrationResult(len(plan), 0, 0)
    reenvoltura = _reenvoltura_de_proveedor(session_factory, resolver, from_, to)
    job = await abrir_job(session_factory, "migrate_provider", len(plan), actor)
    return await recorrer_llaves(session_factory, job, plan, reenvoltura, actor=actor)


async def verify_provider(session_factory: SessionFactory, *, expected: str) -> int:
    """Filas `encrypt|index` que no están en `expected`; solo lectura (S5-D73, D183).

    Comprueba la UBICACIÓN (un `COUNT`), no que cada envoltura abra: eso lo hace la migración
    antes de cada `UPDATE` (S5-D186).
    """
    consulta = (
        select(func.count())
        .select_from(CryptoKey)
        .where(CryptoKey.purpose.in_(WRAPPED_PURPOSES), CryptoKey.provider != expected)
    )
    # Una `apxk1` no está en `expected` si su `kem` no lo está, diga lo que diga su etiqueta.
    kem = aliased(CryptoKey)
    con_kem_fuera = (
        select(func.count())
        .select_from(CryptoKey)
        .join(kem, kem.id == CryptoKey.wrap_key_id)
        .where(
            CryptoKey.wrap_algorithm == KEM_ALGORITHM,
            CryptoKey.provider == expected,
            kem.provider != expected,
        )
    )
    async with session_factory() as session:
        fuera = int(await session.scalar(consulta) or 0)
        return fuera + int(await session.scalar(con_kem_fuera) or 0)


def data_class_error(data_class: str) -> str:
    """Rechazo de `migrate-provider --data-class` (S6-A2, E10): la migración mueve todas las DEK
    `encrypt|index` y no admite elegir clase; una clase de firma guarda una referencia que las
    firmas existentes citan por `key_id` (el cambio de proveedor es `rotate-key --provider`)."""
    from app.core.crypto.registry import REGISTRY

    spec = REGISTRY.get(data_class)
    if spec is not None and spec.sign:
        return (
            "signatures_reference_key: la llave de firma no migra de proveedor; use "
            "rotate-key audit.signature --provider"
        )
    return "--data-class no se admite: migrate-provider mueve todas las llaves de cifrado"
