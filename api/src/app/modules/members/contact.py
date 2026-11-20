"""Contacto para avisos (S4A-B6, US-077; S4A-D21, S4A-D50): archivo privado de `members`.

Solo lo importa `members`; los demás llegan por la fachada `members/service.py`. En el Sprint 4A
nadie fuera de `members` lo llama (`tests/architecture/test_contact_callers.py`,
`CONTACT_CALLERS` vacío); el Sprint 5 agrega solo `notifications.service`.

- `Contact(first_name, phone, email)`: valor congelado; `repr` y `str` nunca muestran el
  teléfono ni el correo (`field(repr=False)`). El llamador no lo persiste en claro ni lo
  serializa (`pickle`, `copy` y `json.dumps` fallan; `asdict`/`astuple` no se usan).
- `validate_purpose(purpose)`: solo `notify` y `auth_link`; cualquier otro valor (también
  `mask`, `reveal`, `export`, vacío o `None`) lanza `InvalidPurpose`.
- `contact_for_notification(session, member_id, purpose, *, fields=None)`: ver su docstring.
  Desde el Sprint 5 acepta `fields` (S5-D32) y `notify` exige `data_consent_at` (S5-D34, D209).
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass, field
from typing import Any, Final, Literal, NoReturn
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import load_only

from app.core import audit
from app.core.crypto.errors import CryptoError
from app.core.pagination import any_uuids
from app.modules.auth.service import MemberLogin
from app.modules.members.detail import MEMBERS_TABLE, _decrypt_fields
from app.modules.members.exceptions import (
    InvalidField,
    InvalidPurpose,
    MemberContactUnreadable,
    MemberNotContactable,
)
from app.modules.members.models import Member
from app.modules.members.rules import CONSENT_MISSING_CONDITION

ContactPurpose = Literal["notify", "auth_link"]
CONTACT_PURPOSES: Final[frozenset[str]] = frozenset({"notify", "auth_link"})
CONTACT_FIELDS: Final = ("phone", "email")
ROW_DECRYPT_CODES: Final = frozenset(
    {"blob_invalid", "decrypt_failed", "key_missing", "key_retired", "unknown_data_class"}
)
"""Códigos del bus que dicen que ESA fila no se abre (S5-D230); los demás son sistémicos."""
CONTACT_NOT_SERIALIZABLE: Final = "Contact no se serializa: vive solo en memoria."


@dataclass(frozen=True, slots=True)
class Contact:
    """Nombre en claro (va en el leaderboard) y el teléfono y el correo descifrados (o `None`).

    Vive solo en memoria mientras se arma el aviso: no se serializa. `pickle`, `copy` y
    `deepcopy` lanzan `TypeError` (`__reduce__`), `json.dumps` sin ayuda también, y `vars` no
    aplica (`slots`). `dataclasses.asdict` y `astuple` no se pueden cerrar sin romper la dataclass:
    el llamador no los usa (revisión de B6, `security-reviewer` LOW).
    """

    first_name: str
    phone: str | None = field(repr=False)
    email: str | None = field(repr=False)

    def __str__(self) -> str:
        return repr(self)

    def __reduce__(self) -> NoReturn:
        raise TypeError(CONTACT_NOT_SERIALIZABLE)


def validate_purpose(purpose: object) -> ContactPurpose:
    """El propósito si es `notify` o `auth_link`; si no, `InvalidPurpose` (no lee nada)."""
    if purpose == "notify":
        return "notify"
    if purpose == "auth_link":
        return "auth_link"
    raise InvalidPurpose()


async def contact_for_notification(
    session: AsyncSession, member_id: UUID, purpose: str, *, fields: Collection[str] | None = None
) -> Contact:
    """Teléfono y correo en claro del socio para un aviso, con rastro (S4A-D21).

    `fields` (S5-D32): `None` = `("phone", "email")`; solo se descifra y audita lo pedido; un campo
    que no sea `phone` ni `email` lanza `InvalidField` antes de leer la base. Con `notify`, un
    socio sin `data_consent_at` es `MemberNotContactable` (S5-D34, D209).

    Orden: (1) `validate_purpose(purpose)` y `fields` antes de leer la base; (2) el socio, o
    `MemberNotContactable` si no existe, tiene `deleted_at` o (solo `notify`) no autorizó, sin
    descifrar; (3) teléfono y
    correo por `detail._decrypt_fields` con el propósito (una fila `decrypt` por campo no nulo en
    `crypto_ops`, con el `record_id` del socio y el `batch_id` del `batch_scope` del llamador; sin
    `bus.batch`, que perdería el `record_id`); (4) por cada campo no nulo, una fila `reveal` en la
    auditoría con `after = {"field", "purpose"}`, `record_id` y `subject_member_id` del socio y
    el actor de `get_actor()`. Un campo vacío da `None`, no se descifra ni se audita.

    Regla de composición (S4A-D50): no pide `lock_member` ni `with_for_update` (no escribe filas de
    `members`), pero su primera fila de auditoría toma el candado de la cadena. Una unidad por
    socio: se llama en una transacción propia, o después de `lock_member` del MISMO socio y antes
    de cualquier escritura posterior que pida candados; nunca dentro de un bucle sobre varios
    socios en la misma transacción. Quien la llama CONFIRMA la transacción antes de enviar el
    aviso: un rollback borra las filas `reveal` pero no las `decrypt` (que `oplog` escribe en otra
    conexión), y un aviso enviado tras un rollback quedaría sin rastro en la auditoría.
    """
    proposito = validate_purpose(purpose)
    pedidos = _validate_fields(fields)
    socio = await _load_member_for_contact(session, member_id)
    if socio is None or socio.deleted_at is not None:
        raise MemberNotContactable()
    if proposito == "notify" and socio.data_consent_at is None:
        raise MemberNotContactable()  # S5-D34/D209: un aviso exige la autorización de datos
    claros = _decrypt_or_unreadable(socio, pedidos, proposito)
    for campo in pedidos:
        if campo in claros:
            await audit.record(
                session,
                action="reveal",
                table_name=MEMBERS_TABLE,
                record_id=socio.id,
                before=None,
                after={"field": campo, "purpose": proposito},
                subject_member_id=socio.id,
            )
    return Contact(
        first_name=socio.first_name,
        phone=_texto(claros.get("phone")),
        email=_texto(claros.get("email")),
    )


def _decrypt_or_unreadable(
    socio: Member, pedidos: tuple[str, ...], proposito: str
) -> dict[str, Any]:
    """`_decrypt_fields`, con el fallo de ESA fila como `MemberContactUnreadable` (S5-D230); lo
    sistémico (`crypto_unavailable`, `kek_*`...) sube tal cual."""
    try:
        return dict(_decrypt_fields(socio, pedidos, proposito))
    except CryptoError as error:
        if error.code in ROW_DECRYPT_CODES:
            raise MemberContactUnreadable() from None
        raise


def _validate_fields(fields: Collection[str] | None) -> tuple[str, ...]:
    """Los campos pedidos en el orden de `CONTACT_FIELDS` (`None` = ambos); uno desconocido da
    `InvalidField` antes de leer la base (S5-D32). El mensaje no repite el valor."""
    if fields is None:
        return CONTACT_FIELDS
    pedidos = frozenset(fields)
    if not pedidos <= frozenset(CONTACT_FIELDS):
        raise InvalidField()
    return tuple(c for c in CONTACT_FIELDS if c in pedidos)


async def _load_member_for_contact(session: AsyncSession, member_id: UUID) -> Member | None:
    """El socio con solo las columnas del aviso (S5-D32/D204): el rol del worker tiene `SELECT`
    por columna en `members.members`; la entidad completa trae `document` y fallaría con 42501."""
    return await session.scalar(
        select(Member)
        .options(
            load_only(
                Member.first_name,
                Member.phone,
                Member.email,
                Member.deleted_at,
                Member.data_consent_at,
            )
        )
        .where(Member.id == member_id)
    )


def _texto(claro: object) -> str | None:
    """El claro de un campo de texto como `str`; un campo vacío da `None`."""
    return None if claro is None else str(claro)


async def whatsapp_ready(session: AsyncSession, ids: Collection[UUID]) -> dict[UUID, bool]:
    """S9-X1 (S9-D22): de `ids`, quién puede recibir un enlace de WhatsApp (vivo, con autorización
    de datos y con teléfono), en UNA consulta y sin descifrar: ni `reveal` ni `crypto_ops`.
    Un id inexistente es falso; con `ids` vacío no consulta. No registra ids. El llamador pasa una
    página (máximo 200 ids, `ID_BATCH`), no una lista sin tope."""
    pedidos = set(ids)
    if not pedidos:
        return {}
    consulta = select(Member.id).where(
        Member.id == any_uuids(pedidos),
        Member.deleted_at.is_(None),
        ~CONSENT_MISSING_CONDITION,
        Member.phone.is_not(None),
    )
    listos = set((await session.scalars(consulta)).all())
    return {i: i in listos for i in pedidos}


async def account_login_email(session: AsyncSession, member_id: UUID) -> MemberLogin:
    """Correo de acceso del socio para `auth` (S10-A1, S10-D25): puerto `MemberPort.login_email`.

    Llama a `contact_for_notification(session, member_id, "auth_link", fields={"email"})`: una
    fila `decrypt` de `member.email` y una `reveal` con propósito `auth_link`; nunca el teléfono.
    Un socio inexistente o dado de baja (`MemberNotContactable`) es `exists = False`, sin descifrar.
    Sin correo guardado, `exists = True` y `email = None`. Cualquier otro error sube tal cual.
    """
    try:
        contacto = await contact_for_notification(session, member_id, "auth_link", fields={"email"})
    except MemberNotContactable:
        return MemberLogin(exists=False, email=None)
    return MemberLogin(exists=True, email=contacto.email)
