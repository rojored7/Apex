"""Login de una cuenta `member` por índice ciego (S10-A2, S10-D26, S10-D73, S10-D76). Rojo A2.

El personal sigue entrando por `email` en claro. Un socio entra por `email_idx`; con el
keyring sin cargar el personal entra y el correo de un socio responde como credenciales
inválidas, sin el correo en el log. Un login correcto deja UNA fila `index` de `auth.login_email`
atribuida al usuario técnico; un correo inexistente, ninguna. Las cubetas de cuenta del socio
usan `idx:<hex>|<red>` e `idx:<hex>`, nunca el correo tecleado.
"""

from __future__ import annotations

import logging
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import ratelimit
from app.core.clock import FrozenClock
from app.core.context import SYSTEM_USER_ID
from app.core.crypto.keyring import Keyring, configure_keyring
from app.core.errors import TooManyRequestsError
from app.core.security import decode_access_token
from app.modules.auth import service
from app.modules.auth.exceptions import InvalidCredentials
from app.modules.auth.sessions import ACCOUNT_IPV4_PREFIX
from tests.auth._sesion import IP_A, politica
from tests.conftest import CLAVE_PRUEBA
from tests.factories.users import make_user
from tests.members._apoyo import operaciones

CORREO = "Socio.Login@Correo.co"
NORMAL = "socio.login@correo.co"
ERRADA = "Otra-Clave-Distinta-77"


@pytest.fixture
def listo(bus_listo: Keyring, seguridad: Any) -> Keyring:
    return bus_listo


async def _login(session: AsyncSession, email: str, password: str = CLAVE_PRUEBA, **kw: Any):
    resultado = await service.login(
        session, email, password, ip=IP_A, user_agent="pytest", policy=politica(**kw)
    )
    await session.commit()
    return resultado


async def _falla(session: AsyncSession, email: str, password: str = ERRADA, **kw: Any) -> None:
    with pytest.raises(InvalidCredentials):
        await _login(session, email, password, **kw)
    await session.rollback()


async def _indices(session: AsyncSession) -> list[dict[str, Any]]:
    return await operaciones(session, verb="index", data_class="auth.login_email")


async def test_un_socio_entra_por_indice_y_el_resumen_no_lleva_correo(
    session: AsyncSession, listo: Keyring, reloj: FrozenClock
) -> None:
    socio = await make_user(session, role="member", email=CORREO, password=CLAVE_PRUEBA)
    resultado = await _login(session, f"  {CORREO.upper()} ")
    assert resultado.user.id == socio.id and resultado.user.role == "member"
    assert resultado.user.email is None
    claims = decode_access_token(resultado.access_token, reloj)
    assert claims.member_id == socio.member_id


async def test_el_personal_sigue_entrando_por_email_en_claro(
    session: AsyncSession, listo: Keyring
) -> None:
    coach = await make_user(session, role="coach", password=CLAVE_PRUEBA)
    resultado = await _login(session, coach.email)
    assert resultado.user.email == coach.email


async def test_un_login_correcto_de_socio_deja_exactamente_una_fila_index_del_tecnico(
    session: AsyncSession, listo: Keyring
) -> None:
    await make_user(session, role="member", email=CORREO, password=CLAVE_PRUEBA)
    antes = len(await _indices(session))
    await _login(session, CORREO)
    nuevas = (await _indices(session))[antes:]
    assert len(nuevas) == 1 and nuevas[0]["count"] == 1
    assert nuevas[0]["user_id"] == SYSTEM_USER_ID


async def test_un_correo_inexistente_no_deja_filas_index(
    session: AsyncSession, listo: Keyring
) -> None:
    antes = len(await _indices(session))
    await _falla(session, "nadie@correo.co")
    assert len(await _indices(session)) == antes


async def test_la_clave_equivocada_de_un_socio_es_credenciales_invalidas(
    session: AsyncSession, listo: Keyring
) -> None:
    await make_user(session, role="member", email=CORREO, password=CLAVE_PRUEBA)
    await _falla(session, CORREO)


async def test_con_el_keyring_sin_cargar_el_personal_entra_y_el_socio_no(
    session: AsyncSession, listo: Keyring, caplog: pytest.LogCaptureFixture
) -> None:
    await make_user(session, role="member", email=CORREO, password=CLAVE_PRUEBA)
    coach = await make_user(session, role="coach", password=CLAVE_PRUEBA)
    coach_id, coach_email = coach.id, coach.email
    configure_keyring(None)
    with caplog.at_level(logging.DEBUG):
        await _falla(session, CORREO, CLAVE_PRUEBA)
        resultado = await _login(session, coach_email)
    assert resultado.user.id == coach_id
    assert NORMAL not in caplog.text and CORREO not in caplog.text


async def test_un_socio_corre_argon2_una_vez_aunque_no_exista(
    session: AsyncSession, listo: Keyring, espia_argon2: Any
) -> None:
    await _falla(session, "nadie@correo.co")
    assert (espia_argon2.reales, espia_argon2.ficticias) == (0, 1)


async def _marcas() -> list[tuple[str, str]]:
    claves: list[tuple[str, str]] = []
    for tipo in ("account", "account-global"):
        almacen = ratelimit.store_for(tipo)  # type: ignore[arg-type]
        claves.extend(almacen._marcas)
    return claves


async def test_las_cubetas_de_cuenta_de_un_socio_usan_el_indice_y_no_el_correo(
    session: AsyncSession, listo: Keyring
) -> None:
    socio = await make_user(session, role="member", email=CORREO, password=CLAVE_PRUEBA)
    await _falla(session, CORREO)
    red = ratelimit.ip_bucket_key(IP_A, ipv4_prefix=ACCOUNT_IPV4_PREFIX)
    idx = socio.email_idx
    claves = {(b, k) for b, k in await _marcas() if b.startswith("login-account")}
    assert (service.ACCOUNT_BUCKET, f"idx:{idx}|{red}") in claves
    assert (service.ACCOUNT_GLOBAL_BUCKET, f"idx:{idx}") in claves
    assert all("@" not in k for _, k in claves)


async def test_el_tope_por_cuenta_del_socio_cuenta_igual_con_otra_escritura_del_correo(
    session: AsyncSession, listo: Keyring
) -> None:
    await make_user(session, role="member", email=CORREO, password=CLAVE_PRUEBA)
    for escrito in (CORREO, NORMAL, f" {CORREO.upper()}"):
        await _falla(session, escrito, account_limit=3)
    with pytest.raises(TooManyRequestsError):
        await _login(session, NORMAL, ERRADA, account_limit=3)
