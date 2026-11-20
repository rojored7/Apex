"""Puerto `MemberPort`: lo que `auth` necesita del socio sin importar `members` (S10-A1, S10-D25).

`auth -> members` cerraría el ciclo `auth -> members -> audit -> auth` (S10-D12): `members`
registra el puerto al importarse `members/service.py` (regla 2 bis de `CLAUDE.md`, igual que
`ResultsProbe`, `RecordsProbe` y el puerto del quiosco) y `auth` lo consulta por `member_port()`.
Sin puerto, falla cerrado con `MemberPortNotRegistered` (un `RuntimeError`: sale como 500 sin
datos, nunca como «el socio no existe»).

- `login_email`: el correo del socio descifrado por `members` (con su rastro `reveal`).
- `is_alive`: el socio existe y no está dado de baja.
- `names`: «Nombre Apellido» por lote, sin descifrar (S10-D74).

Archivo privado de `auth` (`PRIVATE_HELPERS`): los demás módulos ven estos nombres por
`auth.service`.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass, field
from typing import NoReturn, Protocol
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

MEMBER_LOGIN_NOT_SERIALIZABLE = "MemberLogin no se serializa: vive solo en memoria."


class MemberPortNotRegistered(RuntimeError):
    """Nadie registró el puerto `MemberPort`: las consultas fallan cerradas."""


@dataclass(frozen=True, slots=True, eq=False)
class MemberLogin:
    """`exists` es falso si el socio no existe o está dado de baja. El correo (o `None`) vive solo
    en memoria: `repr` y `str` no lo muestran y `pickle`/`copy` lanzan `TypeError`."""

    exists: bool
    email: str | None = field(repr=False)

    def __str__(self) -> str:
        return repr(self)

    def __reduce__(self) -> NoReturn:
        raise TypeError(MEMBER_LOGIN_NOT_SERIALIZABLE)


class MemberPort(Protocol):
    async def login_email(self, session: AsyncSession, member_id: UUID) -> MemberLogin: ...

    async def is_alive(self, session: AsyncSession, member_id: UUID) -> bool: ...

    async def names(
        self, session: AsyncSession, member_ids: Collection[UUID]
    ) -> dict[UUID, str]: ...


_port: MemberPort | None = None


def set_member_port(port: MemberPort | None) -> None:
    """Registra (o quita, con `None`) el puerto. Lo llama `members/service.py` al importarse."""
    global _port
    _port = port


def current_member_port() -> MemberPort | None:
    """El puerto registrado, o `None` (las pruebas de registro)."""
    return _port


def member_port() -> MemberPort:
    """El puerto registrado; sin él, `MemberPortNotRegistered`."""
    if _port is None:
        raise MemberPortNotRegistered
    return _port


async def account_member_is_alive(session: AsyncSession, role: str, member_id: UUID | None) -> bool:
    """M-1 (S10-A4, S10-D27): ¿puede autenticarse esta cuenta en cuanto a su socio? Admin y coach
    no dependen de ninguno (verdadero, sin consultar el puerto); una cuenta `member` exige que su
    socio exista y no esté dado de baja. Sin puerto registrado falla cerrado
    (`MemberPortNotRegistered`)."""
    if role != "member":
        return True
    if member_id is None:
        return False
    return await member_port().is_alive(session, member_id)
