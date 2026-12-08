"""Firma del manifiesto de respaldo por el bus (US-196; S10-D5, S10-D17, S10-D56; ADR-008).

Archivo hermano de `core/audit_sign.py`. La firma por el bus CONVIVE con minisign: el `run.sh` del
servicio `backup` sigue firmando `latest.json` con minisign y `backup_check` lo verifica; esta
firma (`backup.signature`, ML-DSA-65 o Ed25519) cubre el digest de los bytes EXACTOS de ese
manifiesto, que a su vez lleva el `sha256` de cada archivo del juego. Se guarda en la base
(`crypto.backup_signatures`, `0053`): el worker monta `backups` en solo lectura y no escribe allí
(S10-D5).

- `BackupSignature`: fila de `crypto.backup_signatures` (append-only por triggers). Sin
  `__audited__`: la firma deja `crypto_ops(verb=sign)`.
- `signature_payload`: `b"apex-backup-sig-v1\n<name>\n<sha256>"` en ASCII (ADR-008).
- `sign_manifest`: bajo `pg_advisory_xact_lock(4_270_007)`; idempotente por digest; una fila previa
  inválida del mismo digest da la alerta `backup_bus_signature_invalid` y, si la llave activa es
  otra, una firma nueva (S10-D56). No confirma.
- `check_manifest`: verifica con la clave pública de la FILA de `crypto_keys`, en proceso, sin
  proveedor ni keyring (funciona con el custodio sellado) y deja `crypto_ops(verb=verify)`.

Las alertas y los logs llevan solo el nombre del job y el resultado, nunca firmas ni digests.
No importa `app.modules` ni `core.jobs`.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Final, Literal, cast
from uuid import UUID

from sqlalchemy import CHAR, ForeignKey, SmallInteger, Text, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from app.core.alerts import alert
from app.core.audit import CanonicalError
from app.core.context import SYSTEM_USER_ID
from app.core.crypto import oplog
from app.core.crypto.bus import digest as bus_digest
from app.core.crypto.bus import sign as bus_sign
from app.core.crypto.bus import verified_manifest_bytes
from app.core.crypto.errors import CryptoError
from app.core.crypto.keyring import current_keyring
from app.core.crypto.models import CryptoKey
from app.core.crypto.signature import parse_signature, verify_signature
from app.core.db import Base, CommonColumnsMixin

BACKUP_SIGN_LOCK_KEY: Final[int] = 4_270_007
"""Candado asesor de transacción de la firma de respaldos; distinto de 4_270_001 a 4_270_006."""
SIGN_LOCK_STATEMENT: Final = text("SELECT pg_advisory_xact_lock(:key)")
SIGNATURE_CLASS: Final = "backup.signature"
PAYLOAD_PREFIX: Final = "apex-backup-sig-v"
PAYLOAD_VERSION: Final = 1
INVALID_ALERT: Final = "backup_bus_signature_invalid"
ALERT_JOB: Final = "backup_sign"
_NAME_RE: Final = re.compile(r"(apex|pre-deploy|pre-restore)-[0-9]{8}-[0-9]{6}")
_HASH_RE: Final = re.compile(r"[0-9a-f]{64}")

CheckResult = Literal["valid", "missing", "invalid"]


class BackupSignature(CommonColumnsMixin, Base):
    """Fila de `crypto.backup_signatures` (`0053`; append-only; S10-D56)."""

    __tablename__ = "backup_signatures"
    __table_args__ = {"schema": "crypto"}  # noqa: RUF012

    manifest_name: Mapped[str] = mapped_column(Text, nullable=False)
    manifest_sha256: Mapped[str] = mapped_column(CHAR(64), nullable=False)
    manifest_created_at: Mapped[datetime] = mapped_column(nullable=False)
    signature: Mapped[str] = mapped_column(Text, nullable=False)
    key_id: Mapped[UUID] = mapped_column(
        ForeignKey("crypto.crypto_keys.id", ondelete="RESTRICT"), nullable=False
    )
    algorithm: Mapped[str] = mapped_column(Text, nullable=False)
    payload_version: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=1)
    signed_at: Mapped[datetime] = mapped_column(nullable=False)


@dataclass(frozen=True)
class BackupSignOutcome:
    """`signed` (fila nueva) o `nothing_new` (ya había una firma válida, o no se puede firmar de
    nuevo con la misma llave)."""

    kind: Literal["signed", "nothing_new"]
    signature_id: UUID | None


def _payload_v1(name: str, sha256: str) -> bytes:
    """Constructor del payload `payload_version = 1` (ADR-008). Rechaza con `CanonicalError`."""
    if not isinstance(name, str) or _NAME_RE.fullmatch(name) is None:
        raise CanonicalError("name debe ser apex|pre-deploy|pre-restore-AAAAMMDD-HHMMSS")
    if not isinstance(sha256, str) or _HASH_RE.fullmatch(sha256) is None:
        raise CanonicalError("sha256 debe ser 64 hexadecimales en minúscula")
    return f"{PAYLOAD_PREFIX}1\n{name}\n{sha256}".encode("ascii")


PAYLOAD_BUILDERS: Final[dict[int, Callable[[str, str], bytes]]] = {1: _payload_v1}
"""Constructores del payload por `payload_version`: quien firma o verifica elige el de la fila."""


def signature_payload(name: str, sha256: str, *, version: int = PAYLOAD_VERSION) -> bytes:
    """Los bytes que se firman (ADR-008). Rechaza con `CanonicalError` toda entrada inválida."""
    constructor = PAYLOAD_BUILDERS.get(version)
    if constructor is None:
        raise CanonicalError(f"versión de payload desconocida: {version!r}")
    return constructor(name, sha256)


def read_verified_manifest(carpeta: Path, pubkey: str) -> bytes | None:
    """Los bytes de `<carpeta>/latest.json` si su firma minisign verifica con `pubkey`; `None` si
    no. Una sola apertura (`bus.verified_manifest_bytes`): el job no importa el bus."""
    return verified_manifest_bytes(carpeta / "latest.json", pubkey)


async def signing_key_active(session: AsyncSession) -> bool:
    """Hay una fila `sign` activa de `backup.signature` (solo lectura, sin keyring). Distingue una
    firma ausente por falta de llave (instalación sin `init-keys`) de una ausente con llave."""
    cuantas = await session.scalar(
        select(func.count())
        .select_from(CryptoKey)
        .where(
            CryptoKey.purpose == "sign",
            CryptoKey.data_class == SIGNATURE_CLASS,
            CryptoKey.state == "active",
        )
    )
    return int(cuantas or 0) > 0


async def _filas_del_digest(session: AsyncSession, digest: str) -> Sequence[BackupSignature]:
    resultado = await session.scalars(
        select(BackupSignature)
        .where(BackupSignature.manifest_sha256 == digest)
        .order_by(BackupSignature.signed_at, BackupSignature.id)
    )
    return resultado.all()


async def _llaves(session: AsyncSession, filas: Sequence[BackupSignature]) -> dict[UUID, CryptoKey]:
    ids = {f.key_id for f in filas}
    if not ids:
        return {}
    llaves = await session.scalars(select(CryptoKey).where(CryptoKey.id.in_(ids)))
    return {k.id: k for k in llaves.all()}


def _fila_verifica(fila: BackupSignature, llave: CryptoKey | None) -> bool:
    """La firma de la fila verifica el payload de SU nombre y digest con la pública de su llave.
    Cualquier incoherencia (llave ajena, algoritmo cruzado, blob mal formado) es `False`."""
    if llave is None or llave.purpose != "sign" or llave.data_class != SIGNATURE_CLASS:
        return False
    if llave.public_key is None:
        return False
    try:
        partes = parse_signature(fila.signature)
        payload = signature_payload(
            fila.manifest_name, fila.manifest_sha256.strip(), version=fila.payload_version
        )
    except (CryptoError, CanonicalError):
        return False
    if partes.key_id != fila.key_id or partes.alg != fila.algorithm:
        return False
    return verify_signature(fila.algorithm, llave.public_key, payload, partes.sig)


async def sign_manifest(
    session: AsyncSession,
    *,
    name: str,
    created_at: datetime,
    manifest_bytes: bytes,
    by: UUID = SYSTEM_USER_ID,
) -> BackupSignOutcome:
    """Firma el digest de `manifest_bytes` (los bytes que minisign verificó) si no hay ya una firma
    válida suya. Toma el candado de transacción ANTES de leer; no confirma (quien llama hace
    `commit`, que lo libera)."""
    sha256 = bus_digest(manifest_bytes)
    payload = signature_payload(name, sha256)
    await session.execute(SIGN_LOCK_STATEMENT, {"key": BACKUP_SIGN_LOCK_KEY})
    previas = await _filas_del_digest(session, sha256)
    if previas:
        llaves = await _llaves(session, previas)
        if any(_fila_verifica(f, llaves.get(f.key_id)) for f in previas):
            return BackupSignOutcome("nothing_new", None)
        alert(INVALID_ALERT, job=ALERT_JOB, result="invalid")
    activa = current_keyring().active_for("sign", SIGNATURE_CLASS)
    if activa.key_id in {f.key_id for f in previas}:
        return BackupSignOutcome("nothing_new", None)  # el único (digest, llave) impide otra fila
    firma = await bus_sign(SIGNATURE_CLASS, payload)
    partes = parse_signature(firma)
    # `clock_timestamp()` tras el candado y la firma, como `audit_sign`: `now()` es el inicio de la
    # transacción y una sesión que esperó el candado firmaría con una hora anterior.
    ahora = await session.scalar(select(func.clock_timestamp()))
    fila = BackupSignature(
        manifest_name=name,
        manifest_sha256=sha256,
        manifest_created_at=created_at,
        signature=firma,
        key_id=partes.key_id,
        algorithm=partes.alg,
        payload_version=PAYLOAD_VERSION,
        signed_at=cast("datetime", ahora),
        created_by=by,
    )
    session.add(fila)
    await session.flush()
    return BackupSignOutcome("signed", fila.id)


async def check_manifest(
    session: AsyncSession, manifest_bytes: bytes, *, name: str | None = None
) -> CheckResult:
    """`valid` si alguna firma del digest verifica, `invalid` si hay filas y ninguna verifica,
    `missing` si no hay ninguna. Solo lectura más la fila `verify` de `crypto_ops`; no necesita
    keyring ni proveedor (la pública sale de `crypto_keys`)."""
    filas = await _filas_del_digest(session, bus_digest(manifest_bytes))
    if name is not None:  # S10-G2, revisión: la fila debe ser de ESTE juego, no solo de este digest
        filas = [f for f in filas if f.manifest_name == name]
    if not filas:
        return "missing"
    llaves = await _llaves(session, filas)
    validas = [f for f in filas if _fila_verifica(f, llaves.get(f.key_id))]
    vista = validas[0] if validas else filas[-1]
    llave = llaves.get(vista.key_id)
    oplog.record(
        "verify",
        data_class=SIGNATURE_CLASS,
        key_id=vista.key_id,
        key_version=None if llave is None else llave.version,
        result="ok" if validas else "error",
    )
    return "valid" if validas else "invalid"


@dataclass(frozen=True, slots=True)
class SigningKeyInfo:
    """La fila de llave que avaló una firma (SEC-L3): solo metadatos, nunca material."""

    key_id: UUID
    created_at: datetime
    created_by: UUID


async def verifying_key(
    session: AsyncSession, manifest_bytes: bytes, *, name: str | None = None
) -> SigningKeyInfo | None:
    """La llave `backup.signature` cuya firma verifica el manifiesto (la primera, como
    `check_manifest`), o `None`. Solo lectura. Deja ver al operador QUÉ llave avaló la firma:
    `check_manifest` acepta la fila de cualquier llave `sign` de la clase."""
    filas = await _filas_del_digest(session, bus_digest(manifest_bytes))
    if name is not None:
        filas = [f for f in filas if f.manifest_name == name]
    llaves = await _llaves(session, filas)
    for fila in filas:
        llave = llaves.get(fila.key_id)
        if llave is not None and _fila_verifica(fila, llave):
            return SigningKeyInfo(llave.id, llave.created_at, llave.created_by)
    return None
