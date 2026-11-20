"""Cuentas de socio en el CLI sin tocar `resolve_actor` (S10-A2, S10-D72, S10-D73). Rojo A2.

`unlock-user <correo> --as <admin>` busca primero al personal por `email` en claro (sin cripto);
si no aparece carga el keyring bajo demanda (`persist=False`, sin firma) y busca por índice con
`auth.service.account_id_by_login_email`. Con el custodio sellado: un admin sale con 0 y un socio
con 2 y un texto fijo (sin el correo). La fila `index` queda atribuida al usuario técnico.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.cli import app
from app.cli_ops.keys import KeyPaths
from app.core.config import Settings
from app.core.context import SYSTEM_USER_ID, actor_scope
from app.core.crypto import oplog
from app.core.crypto.bootstrap import ensure_keys
from app.core.crypto.keyring import configure_keyring
from app.core.crypto.local_provider import LocalFileProvider
from app.core.crypto.provider import configure_provider
from app.modules.auth.models import User
from tests.cli._apoyo import correr
from tests.conftest import CLAVE_PRUEBA
from tests.factories.users import make_user

pytestmark = pytest.mark.usefixtures("reloj")

JEFE = "jefe-cuentas-socio@test.apex"
CORREO = "socio.bloqueado@correo.co"
BLOQUEO = datetime(2026, 10, 1, tzinfo=UTC)


async def _socio(
    fabrica: async_sessionmaker[AsyncSession], rutas: KeyPaths, **cambios: Any
) -> User:
    proveedor = LocalFileProvider(rutas.kek, rutas.signing_key)
    async with fabrica() as sesion:
        with actor_scope(SYSTEM_USER_ID):
            await ensure_keys(sesion, proveedor, lambda _n: proveedor)
        usuario = await make_user(
            sesion, role="member", email=CORREO, password=CLAVE_PRUEBA, locked_at=BLOQUEO, **cambios
        )
    oplog.reset_buffer()
    configure_keyring(None)
    configure_provider(None)
    return usuario


async def _locked(fabrica: async_sessionmaker[AsyncSession], user_id: UUID) -> object:
    async with fabrica() as sesion:
        return await sesion.scalar(select(User.locked_at).where(User.id == user_id))


async def _indices(fabrica: async_sessionmaker[AsyncSession]) -> list[Any]:
    async with fabrica() as sesion:
        filas = await sesion.execute(
            text(
                "SELECT user_id, count FROM crypto.crypto_ops "
                "WHERE verb = 'index' AND data_class = 'auth.login_email'"
            )
        )
        return list(filas.all())


@pytest.fixture
async def jefe(llaves_en_base: async_sessionmaker[AsyncSession], argon2_rapido: None) -> User:
    async with llaves_en_base() as sesion:
        return await make_user(sesion, role="admin", email=JEFE, password=CLAVE_PRUEBA)


async def test_unlock_user_de_un_socio_lo_busca_por_indice_y_lo_desbloquea(
    settings_kek: Settings,
    kek_de_prueba: KeyPaths,
    llaves_en_base: async_sessionmaker[AsyncSession],
    jefe: User,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    socio = await _socio(llaves_en_base, kek_de_prueba)
    antes = len(await _indices(llaves_en_base))
    r = correr(
        app,
        ["unlock-user", CORREO.upper(), "--as", JEFE],
        "dev",
        base=settings_kek,
        monkeypatch=monkeypatch,
    )
    assert r.exit_code == 0, r.output
    assert await _locked(llaves_en_base, socio.id) is None
    nuevas = (await _indices(llaves_en_base))[antes:]
    assert [(f.user_id, f.count) for f in nuevas] == [(SYSTEM_USER_ID, 1)]
    assert CORREO not in r.output


async def test_unlock_user_de_un_admin_no_carga_las_llaves(
    settings_kek: Settings,
    llaves_en_base: async_sessionmaker[AsyncSession],
    jefe: User,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async with llaves_en_base() as sesion:
        coach = await make_user(
            sesion, role="coach", email="bloqueado-cuentas@test.apex", locked_at=BLOQUEO
        )
    sellado = settings_kek.model_copy(
        update={"CRYPTO_LOCAL_KEK_PATH": settings_kek.BACKUP_DIR / "no-existe"}
    )
    r = correr(
        app,
        ["unlock-user", "bloqueado-cuentas@test.apex", "--as", JEFE],
        "dev",
        base=sellado,
        monkeypatch=monkeypatch,
    )
    assert r.exit_code == 0, r.output
    assert await _locked(llaves_en_base, coach.id) is None


async def test_con_el_custodio_sellado_un_socio_sale_con_2_y_un_texto_fijo(
    settings_kek: Settings,
    kek_de_prueba: KeyPaths,
    llaves_en_base: async_sessionmaker[AsyncSession],
    jefe: User,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    socio = await _socio(llaves_en_base, kek_de_prueba)
    sellado = settings_kek.model_copy(
        update={"CRYPTO_LOCAL_KEK_PATH": settings_kek.BACKUP_DIR / "no-existe"}
    )
    r = correr(
        app,
        ["unlock-user", CORREO, "--as", JEFE],
        "dev",
        base=sellado,
        monkeypatch=monkeypatch,
    )
    assert r.exit_code == 2, r.output
    assert CORREO not in r.output and "no-existe" not in r.output
    assert await _locked(llaves_en_base, socio.id) is not None


async def test_un_correo_de_socio_inexistente_sale_con_2_y_el_mensaje_comun(
    settings_kek: Settings,
    llaves_en_base: async_sessionmaker[AsyncSession],
    jefe: User,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    r = correr(
        app,
        ["unlock-user", "nadie@correo.co", "--as", JEFE],
        "dev",
        base=settings_kek,
        monkeypatch=monkeypatch,
    )
    assert r.exit_code == 2
    assert "no hay una cuenta bloqueada con ese correo" in r.output
