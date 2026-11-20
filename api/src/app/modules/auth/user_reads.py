"""Lecturas de usuarios para otros módulos (S10-D74, S10-A2-0). Privado del módulo; se usa a
través de `auth.service`.

Partido de `users.py` sin cambiar comportamiento ni firmas:

- `names_for` (correo por id, US-110; el nombre del socio para una cuenta `member`) e `ids_by_email`
  (exacta, solo personal en claro y sin cripto: el `--as` del CLI y `resolve_actor`).
- S10-A2 (S10-D64, S10-D72): una cuenta `member` no tiene correo en claro; su nombre sale por
  `MemberPort.names` (por lote, sin descifrar; «Socio» si no hay puerto o el socio no existe) y
  `account_id_by_login_email` la busca por índice ciego.
- S4A-B4 (S4A-D16, D19, D54): `user_names_for` (solo `display_name`), `user_refs_for` (con correo,
  solo para `audit`) y `search_user_ids` (correo parcial, sin mayúsculas ni tildes).
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Final
from uuid import UUID

from sqlalchemy import Text, cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import SYSTEM_USER_ID
from app.core.pagination import chunked
from app.core.search import LIKE_ESCAPE, clean_query, contains_pattern, sql_fold, strip_accents
from app.modules.auth import login_email
from app.modules.auth.member_port import MemberPortNotRegistered, member_port
from app.modules.auth.models import User
from app.modules.auth.rules import normalize_login_email
from app.modules.auth.schemas import UserRef

MEMBER_FALLBACK_NAME: Final = "Socio"
"""Nombre de una cuenta `member` sin puerto registrado o con el socio inexistente (S10-D64)."""


async def _member_names(
    session: AsyncSession, filas: Sequence[tuple[UUID, str, UUID | None]]
) -> dict[UUID, str]:
    """Nombre del socio de cada cuenta `member` de `filas` `(id, rol, member_id)`, por lote y sin
    descifrar; vacío si no hay cuentas `member` o el puerto no está registrado."""
    socios = {m for _, rol, m in filas if rol == "member" and m is not None}
    if not socios:
        return {}
    try:
        puerto = member_port()
    except MemberPortNotRegistered:
        return {}
    por_socio = await puerto.names(session, socios)
    return {
        user_id: por_socio.get(m, MEMBER_FALLBACK_NAME)
        for user_id, rol, m in filas
        if rol == "member" and m is not None
    }


async def names_for(session: AsyncSession, user_ids: Sequence[UUID]) -> dict[UUID, str]:
    """Correo por id (los usuarios no tienen nombre; US-110); para una cuenta `member`, el nombre
    del socio (S10-D64): nunca se descifra su correo."""
    if not user_ids:
        return {}
    filas = (
        await session.execute(
            select(User.id, User.email, User.role, User.member_id).where(
                User.id.in_(list(user_ids))
            )
        )
    ).all()
    socios = await _member_names(session, [(f.id, f.role, f.member_id) for f in filas])
    return {
        f.id: socios.get(f.id, MEMBER_FALLBACK_NAME) if f.role == "member" else str(f.email)
        for f in filas
    }


async def ids_by_email(session: AsyncSession, emails: Sequence[str]) -> dict[str, UUID]:
    """Id de cada correo (normalizado) con una cuenta no borrada."""
    normalizados = [normalize_login_email(e) for e in emails]
    if not normalizados:
        return {}
    filas = await session.execute(
        select(User.email, User.id).where(User.email.in_(normalizados), User.deleted_at.is_(None))
    )
    return {fila.email: fila.id for fila in filas if fila.email is not None}


async def account_id_by_login_email(session: AsyncSession, correo: str) -> UUID | None:
    """S10-D72: id de la cuenta viva con ese correo de acceso: primero el personal (en claro, sin
    cripto) y, si no aparece, una cuenta `member` por índice ciego (`find_member_user`, bajo el
    usuario técnico, S10-D73; con el custodio sellado el error del bus se propaga). Solo la llama
    `_admin_actor_and_target` de `cli_ops/accounts.py`; `ids_by_email` y `resolve_actor` no
    cambian."""
    personal = (await ids_by_email(session, [correo])).get(normalize_login_email(correo))
    if personal is not None:
        return personal
    socio = await login_email.find_member_user(session, correo, strict=True)
    return None if socio is None else socio.id


SYSTEM_DISPLAY_NAME: Final = "Sistema"
"""`display_name` del usuario técnico (S4A-D19)."""
USER_SEARCH_LIMIT: Final = 200
"""Tope por defecto de `search_user_ids` (S4A-D16)."""


async def user_names_for(session: AsyncSession, user_ids: Sequence[UUID]) -> dict[UUID, str]:
    """S4A-D19/D54: `display_name` por id (parte local del correo; `Sistema` para el técnico),
    por lotes de `ID_BATCH`; incluye borrados; un id inexistente no aparece. Sin correo: es la que
    importan `members` y `dashboard`."""
    refs = await user_refs_for(session, user_ids)
    return {user_id: ref.display_name for user_id, ref in refs.items()}


def _display_name(user_id: UUID, email: str | None, socio: str | None = None) -> str:
    """Parte local del correo; `Sistema` para el técnico (S4A-D19); el nombre del socio para una
    cuenta `member`, que no tiene correo en claro (S10-D64)."""
    if user_id == SYSTEM_USER_ID:
        return SYSTEM_DISPLAY_NAME
    if email is None:
        return socio or MEMBER_FALLBACK_NAME
    return email.split("@", 1)[0]


async def user_refs_for(session: AsyncSession, user_ids: Sequence[UUID]) -> dict[UUID, UserRef]:
    """S4A-D19/D54: `UserRef(id, email, display_name)` por id, por lotes; incluye borrados. Solo
    la importa `audit` (el admin ve el correo)."""
    buscados = list(dict.fromkeys(user_ids))
    refs: dict[UUID, UserRef] = {}
    for lote in chunked(buscados):
        filas = (
            await session.execute(
                select(User.id, User.email, User.role, User.member_id).where(User.id.in_(lote))
            )
        ).all()
        socios = await _member_names(session, [(f.id, f.role, f.member_id) for f in filas])
        for fila in filas:
            refs[fila.id] = UserRef(
                id=fila.id,
                email=fila.email,
                display_name=_display_name(fila.id, fila.email, socios.get(fila.id)),
            )
    return refs


async def search_user_ids(
    session: AsyncSession,
    term: str,
    *,
    local_part_only: bool = False,
    limit: int = USER_SEARCH_LIMIT,
) -> set[UUID]:
    """S4A-D16: ids de los usuarios (incluidos borrados y el técnico) cuyo correo contiene `term`
    (`core.search.clean_query`; sin mayúsculas ni tildes con `sql_fold`; `%`, `_` y `\\` escapados
    con `contains_pattern`, valor ligado). Con `local_part_only` solo mira lo que va antes de la
    `@`. Como máximo `limit` ids; un término vacío da un conjunto vacío."""
    termino = strip_accents(clean_query(term))
    if not termino:
        return set()
    # Las cuentas `member` no tienen correo en claro (NULL): no coinciden nunca (S10-D77.11).
    correo = cast(User.email, Text)
    campo = func.split_part(correo, "@", 1) if local_part_only else correo
    patron = contains_pattern(termino)  # valor ligado, nunca texto SQL (core/search, H3)
    consulta = (
        select(User.id)
        .where(sql_fold(campo).ilike(patron, escape=LIKE_ESCAPE))
        .order_by(User.id)
        .limit(limit)
    )
    return set((await session.scalars(consulta)).all())
