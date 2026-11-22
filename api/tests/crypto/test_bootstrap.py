"""`ensure_keys`: una DEK y una llave de índice por clase, idempotente (US-025 T11, US-026 T4)."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.context import SYSTEM_USER_ID, actor_scope
from app.core.crypto.bootstrap import ensure_keys
from app.core.crypto.errors import CryptoError
from app.core.crypto.keyring import Keyring, configure_keyring
from app.core.crypto.local_provider import LocalFileProvider
from app.core.crypto.models import CryptoKey
from app.core.crypto.registry import REGISTRY
from tests.crypto._kem import crear_kem
from tests.crypto.conftest import limpiar_llaves_con_commit

CIFRADO = sorted(n for n, s in REGISTRY.items() if s.encrypt)
INDICE = sorted(n for n, s in REGISTRY.items() if s.index_kind)


async def _llaves(session: AsyncSession) -> list[CryptoKey]:
    return list(
        (
            await session.scalars(
                select(CryptoKey).order_by(CryptoKey.purpose, CryptoKey.data_class)
            )
        ).all()
    )


async def test_base_vacia_crea_una_llave_por_clase(
    sin_llaves: AsyncSession, proveedor_local: LocalFileProvider
) -> None:
    with actor_scope(SYSTEM_USER_ID):
        keyring = await ensure_keys(sin_llaves, proveedor_local, lambda _n: proveedor_local)
    llaves = await _llaves(sin_llaves)
    assert [(k.purpose, k.data_class) for k in llaves] == [
        *[("encrypt", c) for c in CIFRADO],
        *[("index", c) for c in INDICE],
    ]
    for llave in llaves:
        assert llave.state == "active" and llave.version == 1 and llave.provider == "local"
        assert llave.created_by == SYSTEM_USER_ID
        assert llave.algorithm == ("A256GCM" if llave.purpose == "encrypt" else "HMAC-SHA256")
        abierta = keyring.get(llave.id)
        assert abierta is not None and len(abierta.material) == 32
        assert bytes(abierta.material) != llave.wrapped_material
        assert bytes(abierta.material) not in llave.wrapped_material
        assert llave.wrapped_material.startswith(b"apxw1")
    assert "apxw1" not in repr(keyring) and repr(keyring).count("material") == 0


async def test_segundo_arranque_no_crea_mas(
    sin_llaves: AsyncSession, proveedor_local: LocalFileProvider
) -> None:
    with actor_scope(SYSTEM_USER_ID):
        primero = await ensure_keys(sin_llaves, proveedor_local, lambda _n: proveedor_local)
        segundo = await ensure_keys(sin_llaves, proveedor_local, lambda _n: proveedor_local)
    total = await sin_llaves.scalar(select(func.count()).select_from(CryptoKey))
    assert total == len(CIFRADO) + len(INDICE)
    assert {k.key_id for k in primero.keys()} == {k.key_id for k in segundo.keys()}


async def test_una_llave_creada_por_otra_sesion_se_carga_con_refresh(
    sin_llaves: AsyncSession, proveedor_local: LocalFileProvider
) -> None:
    with actor_scope(SYSTEM_USER_ID):
        keyring = await ensure_keys(sin_llaves, proveedor_local, lambda _n: proveedor_local)
    nueva = CryptoKey(
        purpose="encrypt",
        data_class="member.document",
        algorithm="A256GCM",
        provider="local",
        version=2,
        state="decrypt_only",
        wrapped_material=await proveedor_local.wrap(b"\x01" * 32),
        created_by=SYSTEM_USER_ID,
    )
    sin_llaves.add(nueva)
    await sin_llaves.flush()
    assert keyring.get(nueva.id) is None
    assert await keyring.refresh_if_stale(sin_llaves, proveedor_local) is True
    cargada = keyring.get(nueva.id)
    assert cargada is not None and bytes(cargada.material) == b"\x01" * 32
    assert await keyring.refresh_if_stale(sin_llaves, proveedor_local) is False


@pytest.fixture
async def motor_sin_llaves(engine: AsyncEngine) -> AsyncIterator[AsyncEngine]:
    await limpiar_llaves_con_commit(engine)
    configure_keyring(None)
    try:
        yield engine
    finally:
        await limpiar_llaves_con_commit(engine)
        configure_keyring(None)


async def test_dos_arranques_concurrentes_dejan_una_sola_llave_por_clase(
    motor_sin_llaves: AsyncEngine, proveedor_local: LocalFileProvider
) -> None:
    fabrica = async_sessionmaker(motor_sin_llaves, expire_on_commit=False)

    async def arrancar() -> Keyring:
        async with fabrica() as session, session.begin():
            with actor_scope(SYSTEM_USER_ID):
                return await ensure_keys(session, proveedor_local, lambda _n: proveedor_local)

    a, b = await asyncio.gather(arrancar(), arrancar())
    async with fabrica() as session:
        llaves = await _llaves(session)
    assert len(llaves) == len(CIFRADO) + len(INDICE)
    assert len({(k.purpose, k.data_class) for k in llaves}) == len(llaves)
    assert {k.key_id for k in a.keys()} == {k.key_id for k in b.keys()} == {k.id for k in llaves}


async def test_kek_backup_no_crea_ninguna_llave(
    sin_llaves: AsyncSession, proveedor_local: LocalFileProvider
) -> None:
    """S4B-D85: la clase `kek.backup` no tiene llave; `_create_missing` no la ve."""
    with actor_scope(SYSTEM_USER_ID):
        await ensure_keys(sin_llaves, proveedor_local, lambda _n: proveedor_local)

    llaves = await _llaves(sin_llaves)

    assert "kek.backup" not in {k.data_class for k in llaves}
    assert len(llaves) == len(CIFRADO) + len(INDICE)


async def test_ensure_keys_nunca_crea_filas_sign(
    sin_llaves: AsyncSession, proveedor_local: LocalFileProvider
) -> None:
    """S6-D72: `audit.signature` está en el registro (`sign=True`) y aun así el arranque del api
    no crea su fila: solo `init-keys --data-class audit.signature` (y `rotate-key --provider`)."""
    from app.core.crypto.registry import signing_specs

    assert "audit.signature" in {s.name for s in signing_specs()}
    with actor_scope(SYSTEM_USER_ID):
        await ensure_keys(sin_llaves, proveedor_local, lambda _n: proveedor_local)
        await ensure_keys(sin_llaves, proveedor_local, lambda _n: proveedor_local)

    llaves = await _llaves(sin_llaves)

    assert [k for k in llaves if k.purpose == "sign"] == []
    assert len(llaves) == len(CIFRADO) + len(INDICE)


async def test_una_base_con_solo_filas_sign_no_bloquea_la_creacion(
    sin_llaves: AsyncSession, proveedor_local: LocalFileProvider
) -> None:
    """L5 (S5-D200) cuenta solo las DEK de cifrado: una fila `sign` (referencia al proveedor,
    S6-A1) no es una DEK que abrir y no debe hacer creer que la KEK es ajena."""
    sin_llaves.add(
        CryptoKey(
            created_by=SYSTEM_USER_ID,
            purpose="sign",
            data_class="prueba.solo_firma",
            algorithm="Ed25519",
            provider="local",
            version=1,
            state="retired",
            wrapped_material=b"local:sign-ed25519",
            public_key="AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=",
        )
    )
    await sin_llaves.flush()
    with actor_scope(SYSTEM_USER_ID):
        keyring = await ensure_keys(sin_llaves, proveedor_local, lambda _n: proveedor_local)
    assert sorted(k.data_class for k in keyring.keys() if k.purpose == "encrypt") == CIFRADO


async def test_una_base_con_solo_la_fila_kem_igual_crea_las_dek_de_cifrado(
    sin_llaves: AsyncSession, proveedor_local: LocalFileProvider
) -> None:
    """S10-K2: `init-keys --data-class key.wrap` puede correr antes del primer arranque del api. La
    `kem` guarda una semilla, no una DEK de cifrado: no cuenta como «hay llaves envueltas»."""
    from tests.crypto._kem import crear_kem

    fila_kem, _ = await crear_kem(sin_llaves, proveedor_local)

    with actor_scope(SYSTEM_USER_ID):
        keyring = await ensure_keys(sin_llaves, proveedor_local, lambda _n: proveedor_local)

    assert keyring.active_for("encrypt", "member.document").purpose == "encrypt"
    assert [r.id for r in keyring.kem_refs()] == [fila_kem.id]


# S10-K3 (US-198; S10-D51): CRYPTO_WRAP_ALG decide la envoltura de las DEK NUEVAS ----------------

KEM_ALG = "ML-KEM-768"


async def _contar(session: AsyncSession) -> int:
    return int(await session.scalar(select(func.count()).select_from(CryptoKey)) or 0)


async def test_con_ml_kem_y_sin_kem_falla_cerrado_con_kem_missing_y_cero_insert(
    sin_llaves: AsyncSession, proveedor_local: LocalFileProvider
) -> None:
    with actor_scope(SYSTEM_USER_ID), pytest.raises(CryptoError) as error:
        await ensure_keys(sin_llaves, proveedor_local, lambda _n: proveedor_local, wrap_alg=KEM_ALG)

    assert error.value.code == "kem_missing"
    assert "key.wrap" in str(error.value)  # nombra el comando que la crea
    assert await _contar(sin_llaves) == 0


async def test_con_ml_kem_y_solo_una_kem_decrypt_only_tambien_falla_cerrado(
    sin_llaves: AsyncSession, proveedor_local: LocalFileProvider
) -> None:
    await crear_kem(sin_llaves, proveedor_local, state="decrypt_only")

    with actor_scope(SYSTEM_USER_ID), pytest.raises(CryptoError) as error:
        await ensure_keys(sin_llaves, proveedor_local, lambda _n: proveedor_local, wrap_alg=KEM_ALG)

    assert error.value.code == "kem_missing"
    assert await _contar(sin_llaves) == 1  # solo la kem plantada


async def test_con_ml_kem_y_kem_activa_las_dek_nuevas_nacen_apxk1_y_se_cargan(
    sin_llaves: AsyncSession, proveedor_local: LocalFileProvider
) -> None:
    fila_kem, _semilla = await crear_kem(sin_llaves, proveedor_local)

    with actor_scope(SYSTEM_USER_ID):
        keyring = await ensure_keys(
            sin_llaves, proveedor_local, lambda _n: proveedor_local, wrap_alg=KEM_ALG
        )

    deks = [k for k in await _llaves(sin_llaves) if k.purpose in ("encrypt", "index")]
    assert len(deks) == len(CIFRADO) + len(INDICE)
    for llave in deks:
        assert llave.wrap_algorithm == KEM_ALG and llave.wrap_key_id == fila_kem.id
        assert llave.provider == "local"  # el de su kem (S10-D52)
        assert bytes(llave.wrapped_material).startswith(b"apxk1")
        abierta = keyring.get(llave.id)
        assert abierta is not None and len(abierta.material) == 32


async def test_la_variable_por_omision_es_clasica_aunque_exista_una_kem(
    sin_llaves: AsyncSession, proveedor_local: LocalFileProvider
) -> None:
    await crear_kem(sin_llaves, proveedor_local)

    with actor_scope(SYSTEM_USER_ID):
        await ensure_keys(sin_llaves, proveedor_local, lambda _n: proveedor_local)

    deks = [k for k in await _llaves(sin_llaves) if k.purpose in ("encrypt", "index")]
    assert {(k.wrap_algorithm, k.wrap_key_id) for k in deks} == {("A256GCMKW", None)}


async def test_con_ml_kem_y_todas_las_dek_ya_creadas_no_exige_la_kem_ni_toca_nada(
    sin_llaves: AsyncSession, proveedor_local: LocalFileProvider
) -> None:
    """La variable solo afecta a DEK NUEVAS: sin nada que crear no hay envoltura que elegir."""
    with actor_scope(SYSTEM_USER_ID):
        await ensure_keys(sin_llaves, proveedor_local, lambda _n: proveedor_local)
        antes = await _contar(sin_llaves)
        keyring = await ensure_keys(
            sin_llaves, proveedor_local, lambda _n: proveedor_local, wrap_alg=KEM_ALG
        )

    assert await _contar(sin_llaves) == antes
    assert len(keyring.keys()) == antes


async def test_un_valor_de_envoltura_desconocido_no_crea_nada(
    sin_llaves: AsyncSession, proveedor_local: LocalFileProvider
) -> None:
    with actor_scope(SYSTEM_USER_ID), pytest.raises(CryptoError) as error:
        await ensure_keys(sin_llaves, proveedor_local, lambda _n: proveedor_local, wrap_alg="otra")

    assert error.value.code == "unsupported"
    assert await _contar(sin_llaves) == 0
