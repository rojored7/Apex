"""Una sola medida PROPIA por `measured_on` (S10-B4, S10-D31; M-9). Rojo B4.

`add_metric(..., own=True)` comprueba bajo `lock_member` que el propio usuario no tenga ya una
medida vigente de ese día: la segunda da 409 `metric_exists_for_day`. La medida del coach no cuenta
(en ningún sentido), el coach no tiene ese tope y una anulada no cuenta.
"""

from __future__ import annotations

from datetime import timedelta
from uuid import UUID

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import actor_scope
from app.modules.athletes import service
from app.modules.athletes.exceptions import ConsentRequired, MetricExistsForDay
from app.modules.athletes.schemas import MetricOut
from tests.athletes._apoyo import FECHA, anular, entrada
from tests.conftest import CrearUsuario
from tests.factories.athletes import make_metric
from tests.notifications._apoyo_avisos import socio

pytestmark = pytest.mark.usefixtures("reloj", "bus_listo")


async def _propia(
    session: AsyncSession, member_id: UUID, quien: UUID, **cambios: object
) -> MetricOut:
    session.expunge_all()
    with actor_scope(quien):
        try:
            salida = await service.add_metric(
                session,
                member_id,
                entrada(height_cm=None, body_fat_pct=None, **cambios),
                by=quien,
                own=True,
            )
            await session.commit()
        except BaseException:
            await session.rollback()
            raise
    return salida


async def test_la_segunda_medida_propia_del_mismo_dia_da_409(
    session: AsyncSession, usuario_real: CrearUsuario
) -> None:
    duena = await usuario_real("member")
    miembro = await socio(session, consentido=True)
    await _propia(session, miembro.id, duena.id)

    with pytest.raises(MetricExistsForDay) as exc:
        await _propia(session, miembro.id, duena.id, weight_g=61_000)

    assert exc.value.status == 409 and exc.value.code == "metric_exists_for_day"


async def test_otro_dia_si_se_acepta(session: AsyncSession, usuario_real: CrearUsuario) -> None:
    duena = await usuario_real("member")
    miembro = await socio(session, consentido=True)
    await _propia(session, miembro.id, duena.id)
    await _propia(
        session, miembro.id, duena.id, measured_on=(FECHA - timedelta(days=1)).isoformat()
    )


async def test_la_medida_del_coach_del_mismo_dia_no_cuenta(
    session: AsyncSession, usuario_real: CrearUsuario
) -> None:
    coach = await usuario_real("coach")
    duena = await usuario_real("member")
    miembro = await socio(session, consentido=True)
    await make_metric(session, miembro.id, measured_on=FECHA, actor=coach.id)

    await _propia(session, miembro.id, duena.id)  # no lanza

    # y el coach, sin `own`, puede sumar otra el mismo día (sin tope)
    session.expunge_all()
    with actor_scope(coach.id):
        await service.add_metric(session, miembro.id, entrada(), by=coach.id)
        await session.commit()


async def test_una_propia_anulada_no_cuenta(
    session: AsyncSession, usuario_real: CrearUsuario
) -> None:
    admin = await usuario_real("admin")
    duena = await usuario_real("member")
    miembro = await socio(session, consentido=True)
    primera = await _propia(session, miembro.id, duena.id)
    await anular(session, admin.id, miembro.id, primera.id)

    await _propia(session, miembro.id, duena.id, weight_g=61_000)  # no lanza


async def test_sin_autorizacion_de_datos_gana_consent_required(
    session: AsyncSession, usuario_real: CrearUsuario
) -> None:
    duena = await usuario_real("member")
    miembro = await socio(session, consentido=False)
    with pytest.raises(ConsentRequired):
        await _propia(session, miembro.id, duena.id)
