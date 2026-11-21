"""Reglas puras de socios (S2-B7, US-069; S2-B8, US-070; M-4, L-3, RN-13, N-02).

Archivo privado del módulo (S3-B9a, D7, S3-D73): solo lo importa `members`; los demás módulos
y las pruebas llegan por la fachada `members/service.py`, que re-exporta esto con `__all__`.
Se movió tal cual desde `service.py`, sin cambiar la lógica.

- `validate_member_input(data, today)`: nombres no vacíos, `sex` en `f`/`m`/`x` o nulo,
  `1900-01-01 <= birth_date <= today` (`today` es `today_bogota()`), documento o correo
  que no se normalicen a vacío y teléfono con al menos `PHONE_MIN_DIGITS` dígitos tras
  normalizar (L-3: `"+57"` se normaliza a `"57"`). Lanza
  `MemberValidationError` con `field` y sin repetir el valor.
- `compute_warnings(data)`: `["data_consent_missing"]` sin autorización, `[]` con ella.
- `mask(field, value, *, document_type=None)`: enmascarado en memoria del valor de entrada
  (`CC •••• 0304`, `••• ••• 4567`, `l•••@•••.co`, `••/••/1991`, `"Registrado"`); `None` da
  `None`. Nunca opera sobre el blob.
- `classify_query(q) -> QueryPlan`: `q` en NFC, sin caracteres de control y
  recortado; `name_pattern` = `%<q>%` con la barra invertida, `%` y `_` escapados
  (`LIKE_ESCAPE`, de `core.search`); `by_document` = el documento
  normalizado (`generic`) cuando no queda vacío, tiene al menos un dígito y solo letras y
  dígitos; `by_phone` = el teléfono normalizado con al menos `PHONE_MIN_DIGITS` dígitos;
  `by_email` = el correo normalizado si `q` tiene `@`. Captura `CryptoError("empty_value")`.
  `q` vacío o en blanco da el plan vacío (todo `None`).
- `chip_to_filter(chip) -> MemberChipFilter` (S3-B9b, US-071): los siete chips de la lista
  (`MEMBER_CHIPS`); "Dados de baja" es `status="deleted"` y los otros seis, el
  `membership_status` del mismo nombre. Un chip desconocido da `ValueError`.
- S3-B10 (US-075; D21, M-3, S3-D46): `diff_fields(before, patch)` (los campos presentes cuyo
  valor cambia; documento, teléfono y correo normalizados), `ensure_can_change(set_fields,
  role)` con `ADMIN_ONLY_FIELDS` (por presencia) y `validate_member_patch(patch, today)` (las
  reglas del alta sobre los campos presentes).
"""

from __future__ import annotations

import builtins
import re
from collections.abc import Mapping
from collections.abc import Set as AbstractSet
from dataclasses import dataclass
from datetime import date, timedelta
from typing import TYPE_CHECKING, Any, Final, Literal

from sqlalchemy import ColumnElement

from app.core.crypto.errors import CryptoError
from app.core.crypto.normalize import IndexKind, normalize_for_index
from app.core.search import LIKE_ESCAPE, clean_query, contains_pattern
from app.modules.members.exceptions import MemberFieldForbidden, MemberValidationError
from app.modules.members.models import PUSH_ENDPOINT_FORM, PUSH_KEY_FORM, SEXES, Member
from app.modules.members.schemas import (
    DATA_CONSENT_MISSING,
    MemberCreate,
    MemberPatch,
    MembershipFilterStatus,
    MemberStatusFilter,
)

if TYPE_CHECKING:  # solo el tipo (PM5 de Fase 4): las reglas no cargan `core.security`
    from app.core.security import Role

__all__ = [
    "ADMIN_ONLY_FIELDS",
    "BIRTH_DATE_MIN",
    "CONSENT_MISSING_CONDITION",
    "DOCUMENT_MIN_MASKED",
    "DOTS",
    "EMAIL_DATA_CLASS",
    "EMERGENCY_CONTACT_MASK",
    "LIKE_ESCAPE",
    "MASK_TAIL",
    "MAX_LIVE_PUSH_SUBSCRIPTIONS",
    "MEMBER_CHIPS",
    "OWN_EDITABLE_FIELDS",
    "PHONE_DATA_CLASS",
    "PHONE_MIN_DIGITS",
    "PLAN_VACIO",
    "PUSH_AUTH_LENGTH",
    "PUSH_ENDPOINT_HOSTS",
    "PUSH_ENDPOINT_HOST_SUFFIXES",
    "PUSH_ENDPOINT_MAX_LENGTH",
    "PUSH_P256DH_LENGTH",
    "PUSH_USER_AGENT_MAX",
    "MaskField",
    "MaskValue",
    "MemberChip",
    "MemberChipFilter",
    "QueryPlan",
    "chip_to_filter",
    "classify_query",
    "compute_warnings",
    "consent_required",
    "diff_fields",
    "effective_channels",
    "ensure_can_change",
    "ensure_consent_given",
    "mask",
    "valid_push_endpoint",
    "valid_push_key",
    "validate_member_input",
    "validate_member_patch",
]

MaskField = Literal["document", "phone", "email", "birth_date", "emergency_contact"]
MaskValue = str | date | Mapping[str, Any] | None

BIRTH_DATE_MIN: Final = date(1900, 1, 1)  # LOW L6: un año mal tecleado (`0991`) no pasa
PHONE_MIN_DIGITS: Final = 7  # L-3: "+57" queda en "57"; un fijo local tiene 7 dígitos
MASK_TAIL: Final = 4
DOCUMENT_MIN_MASKED: Final = 6  # al menos 2 caracteres ocultos además de la cola
DOTS: Final = "•••"
EMERGENCY_CONTACT_MASK: Final = "Registrado"
PHONE_DATA_CLASS: Final = "member.phone"
EMAIL_DATA_CLASS: Final = "member.email"

_MENSAJES: Final[Mapping[str, str]] = {
    "first_name": "El nombre es obligatorio.",
    "last_name": "El apellido es obligatorio.",
    "sex": "El sexo debe ser f, m o x.",
    "birth_date": "La fecha de nacimiento debe estar entre 1900 y hoy.",
    "document": "El documento no tiene caracteres válidos.",
    "phone": "El teléfono no tiene suficientes dígitos.",
    "email": "El correo no es válido.",
    "data_consent_at": "Hay que registrar la autorización de tratamiento de datos.",
}


# Alta: validación, avisos y máscaras ------------------------------------------------


def _invalido(campo: str) -> MemberValidationError:
    """422 con `field`; el mensaje nunca repite el valor recibido."""
    return MemberValidationError(message=_MENSAJES[campo], field=campo)


def _normalizado(valor: str, kind: IndexKind) -> str:
    """Forma del índice ciego, o `""` si el valor se normaliza a vacío (L-3)."""
    try:
        return normalize_for_index(valor, kind)
    except CryptoError:
        return ""


def validate_member_input(data: MemberCreate, today: date) -> None:
    """Reglas del alta que el schema no expresa (L-3; LOW L6 de la revisión Python: fecha de
    nacimiento entre `BIRTH_DATE_MIN` y `today`). Lanza `MemberValidationError` con `field` y
    sin repetir el valor."""
    for campo in ("first_name", "last_name"):
        if not str(getattr(data, campo) or "").strip():
            raise _invalido(campo)
    if data.sex is not None and data.sex not in SEXES:
        raise _invalido("sex")
    if data.birth_date is not None and not BIRTH_DATE_MIN <= data.birth_date <= today:
        raise _invalido("birth_date")
    if not _normalizado(data.document, "generic"):
        raise _invalido("document")
    if data.phone is not None and len(_normalizado(data.phone, "phone")) < PHONE_MIN_DIGITS:
        raise _invalido("phone")
    if data.email is not None and not _normalizado(data.email, "email"):
        raise _invalido("email")


def compute_warnings(data: MemberCreate) -> builtins.list[str]:
    """Avisos del alta: `data_consent_missing` sin autorización (M-4)."""
    return [] if data.data_consent else [DATA_CONSENT_MISSING]


def _mask_document(value: str, document_type: str | None) -> str:
    """Los 4 últimos del normalizado; un documento de menos de `DOCUMENT_MIN_MASKED` caracteres
    va sin cola para no mostrarlo entero (revisión S2-B7, LOW-2)."""
    normalizado = _normalizado(value, "generic").upper()
    prefijo = f"{document_type or 'CC'} •{DOTS}"
    if len(normalizado) < DOCUMENT_MIN_MASKED:
        return prefijo
    return f"{prefijo} {normalizado[-MASK_TAIL:]}"


def _mask_phone(value: str) -> str:
    digitos = "".join(c for c in value if c in "0123456789")
    return f"{DOTS} {DOTS} {digitos[-MASK_TAIL:]}"


def _mask_email(value: str) -> str:
    local, _, dominio = value.strip().lower().rpartition("@")
    inicial = local[:1] or "•"
    etiqueta = dominio.rsplit(".", 1)[-1] if "." in dominio else DOTS
    return f"{inicial}{DOTS}@{DOTS}.{etiqueta}"


def mask(field: MaskField, value: MaskValue, *, document_type: str | None = None) -> str | None:
    """Enmascarado en memoria del valor de entrada; nunca opera sobre el blob."""
    if value is None:
        return None
    if field == "emergency_contact":
        return EMERGENCY_CONTACT_MASK
    if field == "birth_date":
        anio = value.year if isinstance(value, date) else date.fromisoformat(str(value)).year
        return f"••/••/{anio:04d}"
    if not isinstance(value, str):
        raise TypeError(f"{field} se enmascara desde texto")
    if field == "document":
        return _mask_document(value, document_type)
    if field == "phone":
        return _mask_phone(value)
    return _mask_email(value)


# Buscar (S2-B8) ----------------------------------------------------------------------


@dataclass(frozen=True)
class QueryPlan:
    """Qué busca un término: patrón de nombre y valores normalizados para cada índice ciego."""

    q: str | None
    name_pattern: str | None
    by_document: str | None
    by_phone: str | None
    by_email: str | None


PLAN_VACIO: Final = QueryPlan(
    q=None, name_pattern=None, by_document=None, by_phone=None, by_email=None
)


def _es_documento(normalizado: str) -> bool:
    """CC, CE, TI y PA: solo letras y dígitos ASCII y al menos un dígito (S2-B8, decisión 1)."""
    return normalizado.isascii() and normalizado.isalnum() and any(c.isdigit() for c in normalizado)


def classify_query(q: str | None) -> QueryPlan:
    """El plan de búsqueda de `q` (`core.search.clean_query`: NFC, sin `Cc`, recortado; defensa
    en profundidad, `SearchQuery` ya rechaza los controles con 422)."""
    termino = clean_query(q)
    if not termino:
        return PLAN_VACIO
    documento = _normalizado(termino, "generic")
    telefono = _normalizado(termino, "phone")
    correo = _normalizado(termino, "email") if "@" in termino else ""
    return QueryPlan(
        q=termino,
        name_pattern=contains_pattern(termino),
        by_document=documento if _es_documento(documento) else None,
        by_phone=telefono if len(telefono) >= PHONE_MIN_DIGITS else None,
        by_email=correo or None,
    )


# Chips de la lista (S3-B9b, US-071; D22, N-20) ---------------------------------------


MemberChip = Literal[
    "active", "expiring", "expired", "frozen", "pending_payment", "none", "deleted"
]
MEMBER_CHIPS: Final[tuple[MemberChip, ...]] = (
    "active",
    "expiring",
    "expired",
    "frozen",
    "pending_payment",
    "none",
    "deleted",
)
"""Los siete chips de la lista: "Al día", "Por vencer", "Vencidos", "Congelados", "Pendiente
de pago", "Sin membresía" y "Dados de baja" (admin y coach, N-20)."""


_CHIPS_DE_MEMBRESIA: Final[Mapping[str, MembershipFilterStatus]] = {
    "active": "active",
    "expiring": "expiring",
    "expired": "expired",
    "frozen": "frozen",
    "pending_payment": "pending_payment",
    "none": "none",
}


@dataclass(frozen=True)
class MemberChipFilter:
    """Los filtros de `MemberListQuery` que un chip fija; el resto queda como esté."""

    status: MemberStatusFilter | None
    membership_status: MembershipFilterStatus | None


def chip_to_filter(chip: str) -> MemberChipFilter:
    """El filtro de un chip: "Dados de baja" (`deleted`) es `status="deleted"`; los otros seis
    fijan el `membership_status` del mismo nombre. Un chip desconocido da `ValueError` (sin
    normalizar mayúsculas ni espacios: el front envía el valor exacto)."""
    if chip == "deleted":
        return MemberChipFilter(status="deleted", membership_status=None)
    estado = _CHIPS_DE_MEMBRESIA.get(chip)
    if estado is None:
        raise ValueError("chip de socios desconocido")
    return MemberChipFilter(status=None, membership_status=estado)


# Filtro de última asistencia (S7-R2, US-163; S7-D15) -----------------------------------------

LAST_ATTENDANCE_DAYS: Final[Mapping[str, int]] = {"7d": 7, "14d": 14, "30d": 30, "60d": 60}


def attendance_cutoff(value: str, today: date) -> date | None:
    """Primer día civil de Bogotá que cuenta como asistencia "reciente" para `value` (`Nd`):
    `today - N`. Un socio entra al filtro si no asistió desde ese día (su última asistencia es
    anterior) o nunca asistió. `never` devuelve `None` (cualquier asistencia cuenta). `ValueError`
    si `value` no es uno de `7d`, `14d`, `30d`, `60d` o `never`."""
    if value == "never":
        return None
    dias = LAST_ATTENDANCE_DAYS.get(value)
    if dias is None:
        raise ValueError("last_attendance desconocido")
    return today - timedelta(days=dias)


# Editar (S3-B10, US-075; D21, M-3, S3-D46) ---------------------------------------------


ADMIN_ROLE: Final[Role] = "admin"
MEMBER_ROLE: Final[Role] = "member"
ADMIN_ONLY_FIELDS: Final[frozenset[str]] = frozenset({"document", "document_type"})
"""Campos de identidad que solo cambia un admin; se deciden por PRESENCIA en el cuerpo (M-3)."""
OWN_EDITABLE_FIELDS: Final[frozenset[str]] = frozenset({"phone", "email", "emergency_contact"})
"""Lo que el socio cambia de sí mismo (S10-D1, US-192, Q24; M-2): teléfono, correo y contacto de
emergencia. Nunca `data_consent`, documento, nombres, `sex` ni `birth_date`."""


_NORMALIZADOS: Final[Mapping[str, IndexKind]] = {
    "document": "generic",
    "phone": "phone",
    "email": "email",
}
"""Campos que se comparan por su forma normalizada (N-02): un cambio solo de formato no cuenta."""


def _valor_del_patch(patch: MemberPatch, campo: str) -> object:
    """El valor del patch en la forma de `before` (el contacto como mapeo sin nulos)."""
    if campo == "emergency_contact" and patch.emergency_contact is not None:
        return patch.emergency_contact.model_dump(exclude_none=True)
    return getattr(patch, campo)


def _mismo_valor(campo: str, antes: object, despues: object) -> bool:
    if antes is None or despues is None:
        return antes is despues
    kind = _NORMALIZADOS.get(campo)
    if kind is not None:
        nuevo = _normalizado(str(despues), kind)
        return bool(nuevo) and nuevo == _normalizado(str(antes), kind)
    return antes == despues


def diff_fields(before: Mapping[str, object], patch: MemberPatch) -> frozenset[str]:
    """Los campos de `patch.model_fields_set` cuyo valor difiere del actual (`before`, valores en
    claro; una clave ausente vale `None`). Documento, teléfono y correo se comparan normalizados
    (un cambio solo de formato no cuenta); `null` sobre un opcional con valor cuenta como cambio.
    `data_consent` no se compara aquí (lo decide `update` con `data_consent_at`)."""
    return frozenset(
        campo
        for campo in patch.model_fields_set - {"data_consent"}
        if not _mismo_valor(campo, before.get(campo), _valor_del_patch(patch, campo))
    )


def ensure_can_change(set_fields: AbstractSet[str], role: Role) -> None:
    """`MemberFieldForbidden` (403 `forbidden_field`) si quien no es admin envía `document` o
    `document_type`, con cualquier valor (presencia, M-3). Con los dos, nombra `document`. Para el
    rol `member` (S10-D1, M-2) rechaza TODO lo que no esté en `OWN_EDITABLE_FIELDS`."""
    if role == ADMIN_ROLE:
        return
    if role == MEMBER_ROLE:
        sobran = sorted(set_fields - OWN_EDITABLE_FIELDS)
        if sobran:
            raise MemberFieldForbidden(sobran[0])
        return
    for campo in sorted(ADMIN_ONLY_FIELDS):
        if campo in set_fields:
            raise MemberFieldForbidden(campo)


def validate_member_patch(patch: MemberPatch, today: date) -> None:
    """Las reglas del alta (`validate_member_input`) sobre los campos presentes del patch que el
    schema no expresa: fecha de nacimiento entre `BIRTH_DATE_MIN` y `today`, documento y correo
    que no se normalizan a vacío y teléfono con al menos `PHONE_MIN_DIGITS` dígitos."""
    if patch.birth_date is not None and not BIRTH_DATE_MIN <= patch.birth_date <= today:
        raise _invalido("birth_date")
    if patch.document is not None and not _normalizado(patch.document, "generic"):
        raise _invalido("document")
    if patch.phone is not None and len(_normalizado(patch.phone, "phone")) < PHONE_MIN_DIGITS:
        raise _invalido("phone")
    if patch.email is not None and not _normalizado(patch.email, "email"):
        raise _invalido("email")


def effective_channels(
    active: frozenset[str],
    inactive: frozenset[str],
    has_consent: bool,
    *,
    has_push_target: bool = False,
) -> frozenset[str]:
    """Canales por los que se avisa al socio (S5-D31, N-33, S4B-D77).

    Sin autorización de datos (`has_consent` falso) no se avisa por ningún canal. Con ella,
    `whatsapp_link` rige salvo una fila explícita inactiva; `email` exige una fila activa
    (opt-in). `push` (S10-D3) exige además una suscripción viva (`has_push_target`): sin ella la
    preferencia queda guardada pero no rige. `active` e `inactive` son los canales con fila
    explícita.
    """
    if not has_consent:
        return frozenset()
    canales: set[str] = set()
    if "whatsapp_link" not in inactive:
        canales.add("whatsapp_link")
    if "email" in active:
        canales.add("email")
    if "push" in active and has_push_target:
        canales.add("push")
    return frozenset(canales)


# S6-C3 (US-149; S6-D46) ---------------------------------------------------------------------

CONSENT_MISSING_CONDITION: Final[ColumnElement[bool]] = Member.data_consent_at.is_(None)
"""La condición «sin autorización» que comparten el conteo, el filtro `consent=missing` y el KPI."""


def consent_required(today: date, consent_required_from: date | None) -> bool:
    """Si el alta exige `data_consent=true`: la fecha de corte ya llegó (hoy o antes)."""
    return consent_required_from is not None and consent_required_from <= today


def ensure_consent_given(
    data: MemberCreate, today: date, consent_required_from: date | None
) -> None:
    """Con el corte vigente el alta exige `data_consent=true`: si no, `MemberValidationError` con
    `field = "data_consent_at"` (422, S6-D46); sin corte o con corte futuro no exige nada."""
    if not data.data_consent and consent_required(today, consent_required_from):
        raise _invalido("data_consent_at")


# S10-D2 (US-194; S10-D36, M-6) ---------------------------------------------------------------

PUSH_ENDPOINT_HOSTS: Final[frozenset[str]] = frozenset(
    {"fcm.googleapis.com", "updates.push.services.mozilla.com"}
)
"""Anfitriones push permitidos por igualdad."""
PUSH_ENDPOINT_HOST_SUFFIXES: Final[tuple[str, ...]] = (".push.apple.com", ".notify.windows.com")
"""Anfitriones permitidos por sufijo CON punto (`evilpush.apple.com` no entra)."""
PUSH_ENDPOINT_MAX_LENGTH: Final = 2048
PUSH_ENDPOINT_FORM_PATTERN: Final = PUSH_ENDPOINT_FORM  # la del CHECK de `0049`
PUSH_KEY_FORM_PATTERN: Final = PUSH_KEY_FORM
PUSH_P256DH_LENGTH: Final = (80, 100)
PUSH_AUTH_LENGTH: Final = (16, 48)
MAX_LIVE_PUSH_SUBSCRIPTIONS: Final = 10
PUSH_USER_AGENT_MAX: Final = 200


_PUSH_ENDPOINT_FORM: Final = re.compile(PUSH_ENDPOINT_FORM_PATTERN)
_PUSH_KEY_FORM: Final = re.compile(PUSH_KEY_FORM_PATTERN)
_PUSH_PATH_TRICKS: Final = re.compile(r"%(?:2e|2f|5c)", re.IGNORECASE)


def valid_push_endpoint(value: str) -> bool:
    """`endpoint` push (M-6): se valida la cadena EXACTA que se guarda y se envía.

    ASCII, la expresión completa (`fullmatch`: `$` de `re` acepta un salto de línea final), sin
    punto final ni puerto en el anfitrión (la expresión no admite `:` allí), y anfitrión por
    igualdad o por sufijo con punto con una etiqueta no vacía delante.
    """
    if not value.isascii() or len(value) > PUSH_ENDPOINT_MAX_LENGTH:
        return False
    if _PUSH_ENDPOINT_FORM.fullmatch(value) is None:
        return False
    host, _, ruta = value.removeprefix("https://").partition("/")
    solo_ruta = ruta.split("?", 1)[0]  # la consulta lleva fichas con `%2f` legítimos (WNS)
    if _PUSH_PATH_TRICKS.search(solo_ruta) or any(s in {".", ".."} for s in solo_ruta.split("/")):
        return False  # sin segmentos `.` ni `..` ni `%2e`, `%2f` o `%5c` codificados
    if host.startswith(".") or host.endswith(".") or ".." in host:
        return False
    if host in PUSH_ENDPOINT_HOSTS:
        return True
    return any(
        host.endswith(sufijo) and len(host) > len(sufijo) for sufijo in PUSH_ENDPOINT_HOST_SUFFIXES
    )


def valid_push_key(value: str, *, lo: int, hi: int) -> bool:
    """Llave base64url sin relleno de `lo` a `hi` caracteres (ASCII; sin `=`, `+` ni `/`)."""
    return lo <= len(value) <= hi and _PUSH_KEY_FORM.fullmatch(value) is not None
