"""Prueba de arranque de clases de dato (S9-W0-3; S9-D35, hallazgo 7): toda clase del registro que
cifra (`encrypt=True`) tiene una fila `encrypt` activa tras `ensure_keys`, y la segunda llamada no
crea otra. Con una clase falsa por `override_registry` la prueba cubre también las que lleguen
después (`athlete.metric`, A1): si alguien registra una clase y `ensure_keys` no la crea, falla aquí
y no en producción.
"""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import SYSTEM_USER_ID, actor_scope
from app.core.crypto.bootstrap import ensure_keys
from app.core.crypto.local_provider import LocalFileProvider
from app.core.crypto.models import CryptoKey
from app.core.crypto.registry import REGISTRY, DataClassSpec, override_registry

FALSA = DataClassSpec("prueba.clase_futura", True, None, False, "str", ())


async def _activas(session: AsyncSession, purpose: str, data_class: str) -> int:
    total = await session.scalar(
        select(func.count())
        .select_from(CryptoKey)
        .where(
            CryptoKey.purpose == purpose,
            CryptoKey.data_class == data_class,
            CryptoKey.state == "active",
        )
    )
    return int(total or 0)


async def test_toda_clase_que_cifra_tiene_su_fila_encrypt_activa_tras_ensure_keys(
    sin_llaves: AsyncSession, proveedor_local: LocalFileProvider
) -> None:
    registro = {**REGISTRY, FALSA.name: FALSA}
    with override_registry(registro), actor_scope(SYSTEM_USER_ID):
        await ensure_keys(sin_llaves, proveedor_local, lambda _n: proveedor_local)

        cifran = sorted(n for n, s in registro.items() if s.encrypt)
        assert FALSA.name in cifran
        for clase in cifran:
            assert await _activas(sin_llaves, "encrypt", clase) == 1, clase


async def test_la_segunda_llamada_no_crea_otra_fila_de_la_clase_falsa(
    sin_llaves: AsyncSession, proveedor_local: LocalFileProvider
) -> None:
    registro = {**REGISTRY, FALSA.name: FALSA}
    with override_registry(registro), actor_scope(SYSTEM_USER_ID):
        await ensure_keys(sin_llaves, proveedor_local, lambda _n: proveedor_local)
        antes = await sin_llaves.scalar(select(func.count()).select_from(CryptoKey))
        await ensure_keys(sin_llaves, proveedor_local, lambda _n: proveedor_local)
        despues = await sin_llaves.scalar(select(func.count()).select_from(CryptoKey))

        assert antes == despues
        assert await _activas(sin_llaves, "encrypt", FALSA.name) == 1


async def test_las_clases_sin_cifrado_no_reciben_fila_encrypt(
    sin_llaves: AsyncSession, proveedor_local: LocalFileProvider
) -> None:
    with actor_scope(SYSTEM_USER_ID):
        await ensure_keys(sin_llaves, proveedor_local, lambda _n: proveedor_local)

    for nombre, spec in REGISTRY.items():
        if not spec.encrypt:
            assert await _activas(sin_llaves, "encrypt", nombre) == 0, nombre


REAL = "athlete.metric"


async def test_la_clase_real_athlete_metric_esta_registrada_y_tiene_su_llave_tras_ensure_keys(
    sin_llaves: AsyncSession, proveedor_local: LocalFileProvider
) -> None:
    """S9-A1 (S9-D5): el api crea la DEK de `athlete.metric` al arrancar; no hay paso `init-keys`.
    Con la clase REAL (sin `override_registry`): registrada, con una sola fila `encrypt` activa y
    ninguna de índice ni de firma (sin índice ciego ni firma, S9-D4)."""
    assert REAL in REGISTRY
    spec = REGISTRY[REAL]
    assert (spec.encrypt, spec.index_kind, spec.sign) == (True, None, False)
    with actor_scope(SYSTEM_USER_ID):
        await ensure_keys(sin_llaves, proveedor_local, lambda _n: proveedor_local)

    assert await _activas(sin_llaves, "encrypt", REAL) == 1
    assert await _activas(sin_llaves, "index", REAL) == 0
    assert await _activas(sin_llaves, "sign", REAL) == 0


async def test_la_segunda_llamada_no_crea_otra_llave_de_athlete_metric(
    sin_llaves: AsyncSession, proveedor_local: LocalFileProvider
) -> None:
    with actor_scope(SYSTEM_USER_ID):
        await ensure_keys(sin_llaves, proveedor_local, lambda _n: proveedor_local)
        antes = await sin_llaves.scalar(select(func.count()).select_from(CryptoKey))
        await ensure_keys(sin_llaves, proveedor_local, lambda _n: proveedor_local)
        despues = await sin_llaves.scalar(select(func.count()).select_from(CryptoKey))

    assert antes == despues
    assert await _activas(sin_llaves, "encrypt", REAL) == 1


LOGIN = "auth.login_email"


async def test_la_clase_auth_login_email_nace_al_arrancar_con_su_llave_encrypt_y_su_indice(
    sin_llaves: AsyncSession, proveedor_local: LocalFileProvider
) -> None:
    """S10-A2 (S10-D26, S10-D70.10): el api crea la DEK y la llave de índice de
    `auth.login_email` al arrancar (sin paso `init-keys`); cifra, indexa (correo) y no firma."""
    assert LOGIN in REGISTRY
    spec = REGISTRY[LOGIN]
    assert (spec.encrypt, spec.index_kind, spec.sign, spec.value_type) == (
        True,
        "email",
        False,
        "str",
    )
    assert spec.columns == ("auth.users.email_cipher",)
    with actor_scope(SYSTEM_USER_ID):
        await ensure_keys(sin_llaves, proveedor_local, lambda _n: proveedor_local)
        await ensure_keys(sin_llaves, proveedor_local, lambda _n: proveedor_local)  # idempotente

    assert await _activas(sin_llaves, "encrypt", LOGIN) == 1
    assert await _activas(sin_llaves, "index", LOGIN) == 1
    assert await _activas(sin_llaves, "sign", LOGIN) == 0
