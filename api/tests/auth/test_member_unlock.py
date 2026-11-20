"""`unlock` de una cuenta `member` (S10-A2, S10-D76). Rojo A2.

Las cubetas de cuenta de un socio se llaman `idx:<hex>|<red>` e `idx:<hex>`; `unlock` olvida las
dos con `usuario.email_idx` y SIN cripto (el keyring puede estar sin cargar). No toca las de otro.
"""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.core import ratelimit
from app.core.clock import FrozenClock
from app.core.crypto.keyring import Keyring, configure_keyring
from app.core.errors import TooManyRequestsError
from app.modules.auth import service
from app.modules.auth.service import ACCOUNT_BUCKET, ACCOUNT_GLOBAL_BUCKET
from tests.auth._ciclo import como
from tests.auth._sesion import IP_A, IP_B
from tests.conftest import CrearUsuario


async def _agotado(bucket: str, clave: str, *, kind: ratelimit.KeyKind = "account") -> bool:
    try:
        await ratelimit.enforce(bucket, clave, limit=1, window_s=3600, kind=kind, count=False)
    except TooManyRequestsError:
        return True
    return False


async def test_unlock_de_un_socio_olvida_las_cubetas_por_indice_sin_cripto(
    session: AsyncSession, usuario_real: CrearUsuario, reloj: FrozenClock, bus_listo: Keyring
) -> None:
    admin = await usuario_real("admin")
    socio = await usuario_real("member", bloqueado=True)
    idx = socio.user.email_idx  # type: ignore[attr-defined]
    propias = [
        (ACCOUNT_BUCKET, f"idx:{idx}|{ratelimit.ip_bucket_key(IP_A)}", "account"),
        (ACCOUNT_BUCKET, f"idx:{idx}|{ratelimit.ip_bucket_key(IP_B)}", "account"),
        (ACCOUNT_GLOBAL_BUCKET, f"idx:{idx}", "account-global"),
    ]
    ajenas = [
        (ACCOUNT_BUCKET, f"idx:{'0' * 64}|{ratelimit.ip_bucket_key(IP_A)}", "account"),
        (ACCOUNT_GLOBAL_BUCKET, f"idx:{'0' * 64}", "account-global"),
    ]
    for bucket, clave, kind in [*propias, *ajenas]:
        await ratelimit.record(bucket, clave, window_s=900, kind=kind)  # type: ignore[arg-type]
    configure_keyring(None)  # unlock no usa el bus
    with como(admin):
        await service.unlock(session, socio.id, by=admin.id)
        await session.commit()
    for bucket, clave, kind in propias:
        assert not await _agotado(bucket, clave, kind=kind), clave  # type: ignore[arg-type]
    for bucket, clave, kind in ajenas:
        assert await _agotado(bucket, clave, kind=kind), clave  # type: ignore[arg-type]
