"""Lecturas de usuarios para otros módulos (S10-D74, S10-A2-0). Privado del módulo; se usa a
través de `auth.service`.

Partido de `users.py` sin cambiar comportamiento ni firmas:

- `names_for` (correo por id, US-110) e `ids_by_email` (exacta, el `--as` del CLI).
- S4A-B4 (S4A-D16, D19, D54): `user_names_for` (solo `display_name`), `user_refs_for` (con correo,
  solo para `audit`) y `search_user_ids` (correo parcial, sin mayúsculas ni tildes).
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Final
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import SYSTEM_USER_ID
from app.core.pagination import chunked
from app.core.search import LIKE_ESCAPE, clean_query, contains_pattern, sql_fold, strip_accents
from app.modules.auth.models import User
from app.modules.auth.rules import normalize_login_email
from app.modules.auth.schemas import UserRef


async def names_for(session: AsyncSession, user_ids: Sequence[UUID]) -> dict[UUID, str]:
    """Correo por id (los usuarios no tienen nombre; US-110)."""
    if not user_ids:
        return {}
    filas = await session.execute(select(User.id, User.email).where(User.id.in_(list(user_ids))))
    return {fila.id: fila.email for fila in filas}


async def ids_by_email(session: AsyncSession, emails: Sequence[str]) -> dict[str, UUID]:
    """Id de cada correo (normalizado) con una cuenta no borrada."""
    normalizados = [normalize_login_email(e) for e in emails]
    if not normalizados:
        return {}
    filas = await session.execute(
        select(User.email, User.id).where(User.email.in_(normalizados), User.deleted_at.is_(None))
    )
    return {fila.email: fila.id for fila in filas}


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


def _display_name(user_id: UUID, email: str) -> str:
    """Parte local del correo; `Sistema` para el técnico (S4A-D19)."""
    if user_id == SYSTEM_USER_ID:
        return SYSTEM_DISPLAY_NAME
    return email.split("@", 1)[0]


async def user_refs_for(session: AsyncSession, user_ids: Sequence[UUID]) -> dict[UUID, UserRef]:
    """S4A-D19/D54: `UserRef(id, email, display_name)` por id, por lotes; incluye borrados. Solo
    la importa `audit` (el admin ve el correo)."""
    buscados = list(dict.fromkeys(user_ids))
    refs: dict[UUID, UserRef] = {}
    for lote in chunked(buscados):
        filas = await session.execute(select(User.id, User.email).where(User.id.in_(lote)))
        for fila in filas:
            refs[fila.id] = UserRef(
                id=fila.id, email=fila.email, display_name=_display_name(fila.id, fila.email)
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
    campo = func.split_part(User.email, "@", 1) if local_part_only else User.email
    patron = contains_pattern(termino)  # valor ligado, nunca texto SQL (core/search, H3)
    consulta = (
        select(User.id)
        .where(sql_fold(campo).ilike(patron, escape=LIKE_ESCAPE))
        .order_by(User.id)
        .limit(limit)
    )
    return set((await session.scalars(consulta)).all())
