"""Tablas del bus: `crypto_keys`, `crypto_ops` y `crypto_jobs` (US-024 T5; esquema `crypto`).

- `crypto_keys`: inventario de llaves con material solo envuelto (`wrapped_material` es la
  salida de `KeyProvider.wrap`); una sola llave `active` por (`purpose`, `data_class`);
  las transiciones de `state` las vigila el trigger `crypto.guard_keys_update`
  (`active → decrypt_only`, `decrypt_only → retired`, `active → retired`); nunca se borra.
- `crypto_ops`: bitácora append-only (quién, verbo, data_class, llave, registro, resultado,
  `batch_id` y `count` por lote, `purpose` del descifrado). Sin columnas para valores.
- `crypto_jobs`: progreso de rotaciones, recifrados, migraciones de proveedor y
  re-envolturas; un solo job en curso por clase.

Estas tablas no son `__audited__`: su bitácora propia es `crypto_ops`
(`tests/architecture/test_audited_tables.py` las excluye). Ningún módulo de negocio las
importa; solo el bus, el keyring y `core/crypto/service.py`.
"""

from __future__ import annotations

from datetime import datetime
from typing import Final, Literal
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    FetchedValue,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, CommonColumnsMixin

KeyPurpose = Literal["encrypt", "index", "sign", "kem"]
KeyState = Literal["active", "decrypt_only", "retired"]
Algorithm = Literal["A256GCM", "HMAC-SHA256", "Ed25519", "ML-DSA-65", "ML-KEM-768"]
Provider = Literal["local", "openbao"]
WrapAlgorithm = Literal["A256GCMKW", "transit-aes256-gcm96", "ML-KEM-768", "reference"]
OpVerb = Literal[
    "encrypt", "decrypt", "index", "sign", "verify", "wrap", "unwrap", "rotate", "export"
]
OpResult = Literal["ok", "error"]
OpPurpose = Literal["mask", "reveal", "notify", "auth_link", "export", "restore"]
JobKind = Literal["rotate", "reencrypt", "migrate_provider", "rewrap", "rewrap_dek"]
JobStatus = Literal["pending", "running", "done", "failed"]

KEY_PURPOSES: tuple[str, ...] = ("encrypt", "index", "sign", "kem")
KEY_STATES: tuple[str, ...] = ("active", "decrypt_only", "retired")
ALGORITHMS: tuple[str, ...] = ("A256GCM", "HMAC-SHA256", "Ed25519", "ML-DSA-65", "ML-KEM-768")
PROVIDERS: tuple[str, ...] = ("local", "openbao")
WRAP_ALGORITHMS: tuple[str, ...] = ("A256GCMKW", "transit-aes256-gcm96", "ML-KEM-768", "reference")
"""Cómo se envolvió `wrapped_material` (S10-D49): `A256GCMKW` es la `apxw1` del proveedor local,
`transit-aes256-gcm96` la `vault:v<n>:` de OpenBao, `ML-KEM-768` la `apxk1` (K2) y `reference` la
referencia de las filas `sign`. Los lectores deciden el formato por esta columna, nunca por
`provider`."""
DEK_PURPOSES: tuple[str, ...] = ("encrypt", "index")
"""Propósitos cuya fila guarda una DEK envuelta por la KEK. Única fuente: nadie más escribe la tupla
(`tests/architecture/test_wrapped_purposes_single_source.py`)."""
WRAPPED_PURPOSES: tuple[str, ...] = (*DEK_PURPOSES, "kem")
"""Propósitos con material envuelto que depende de la KEK; incluye la `kem` desde K2. Todo filtro de
custodia (`retire-local-kek`, `local_kek_present`, `load_wrapped`, el plan de migración) la usa."""
KEM_PUBLIC_B64_LEN: Final = 1580
"""Largo en base64 de la pública ML-KEM-768 de 1.184 bytes (`ck_crypto_keys_kem_public`)."""
KEM_WRAPPED_LEN: Final = 1173
"""`apxk1` (5) + `enc` (1.088) + `ct` (48) + etiqueta (32); formato congelado en K0 (ADR-009)."""
WRAP_SHAPE_SQL: Final = (
    "(wrap_algorithm = 'A256GCMKW' AND purpose IN ('encrypt', 'index', 'kem') "
    "AND wrap_key_id IS NULL AND substring(wrapped_material FROM 1 FOR 5) = 'apxw1'::bytea) OR "
    "(wrap_algorithm = 'transit-aes256-gcm96' AND purpose IN ('encrypt', 'index', 'kem') "
    "AND wrap_key_id IS NULL AND substring(wrapped_material FROM 1 FOR 7) = 'vault:v'::bytea) OR "
    "(wrap_algorithm = 'ML-KEM-768' AND purpose IN ('encrypt', 'index') "
    "AND wrap_key_id IS NOT NULL AND length(wrapped_material) = 1173 "
    "AND substring(wrapped_material FROM 1 FOR 5) = 'apxk1'::bytea) OR "
    "(wrap_algorithm = 'reference' AND purpose = 'sign' AND wrap_key_id IS NULL)"
)
"""Forma del material por algoritmo (`ck_crypto_keys_wrap_shape`, S10-D49, L-10): una `kem` se
envuelve con la KEK (clásica), nunca con ML-KEM, y `wrap_key_id` solo existe con `ML-KEM-768`."""
OP_VERBS: tuple[str, ...] = (
    "encrypt",
    "decrypt",
    "index",
    "sign",
    "verify",
    "wrap",
    "unwrap",
    "rotate",
    "export",
)
OP_RESULTS: tuple[str, ...] = ("ok", "error")
OP_PURPOSES: tuple[str, ...] = (
    "mask",
    "reveal",
    "notify",
    "auth_link",
    "self",  # S10-A2: el socio lee su propio correo de acceso (`GET /auth/me`)
    "export",
    "restore",
)
JOB_KINDS: tuple[str, ...] = ("rotate", "reencrypt", "migrate_provider", "rewrap", "rewrap_dek")
JOB_STATUSES: tuple[str, ...] = ("pending", "running", "done", "failed")
DATA_CLASS_PATTERN = r"^[a-z_]+\.[a-z_]+$"


def _in(values: tuple[str, ...]) -> str:
    return ", ".join(f"'{v}'" for v in values)


class CryptoKey(CommonColumnsMixin, Base):
    __tablename__ = "crypto_keys"
    __table_args__ = (
        CheckConstraint(f"purpose IN ({_in(KEY_PURPOSES)})", name="purpose"),
        CheckConstraint(f"data_class ~ '{DATA_CLASS_PATTERN}'", name="data_class"),
        CheckConstraint(f"algorithm IN ({_in(ALGORITHMS)})", name="algorithm"),
        CheckConstraint(
            "(purpose = 'encrypt' AND algorithm = 'A256GCM') OR "
            "(purpose = 'index' AND algorithm = 'HMAC-SHA256') OR "
            "(purpose = 'sign' AND algorithm IN ('Ed25519', 'ML-DSA-65')) OR "
            "(purpose = 'kem' AND algorithm = 'ML-KEM-768')",
            name="purpose_algorithm",
        ),
        CheckConstraint(f"provider IN ({_in(PROVIDERS)})", name="provider"),
        CheckConstraint(f"wrap_algorithm IN ({_in(WRAP_ALGORITHMS)})", name="wrap_algorithm"),
        CheckConstraint(
            "(purpose IN ('sign', 'kem')) = (public_key IS NOT NULL)", name="sign_iff_public_key"
        ),
        CheckConstraint(WRAP_SHAPE_SQL, name="wrap_shape"),
        CheckConstraint(
            "purpose <> 'kem' OR length(public_key) = 1580",
            name="kem_public",
        ),
        CheckConstraint("version > 0", name="version"),
        CheckConstraint(f"state IN ({_in(KEY_STATES)})", name="state"),
        UniqueConstraint("purpose", "data_class", "version", name="uq_crypto_keys_version"),
        Index(
            "uq_crypto_keys_active",
            "purpose",
            "data_class",
            unique=True,
            postgresql_where=text("state = 'active'"),
        ),
        {"schema": "crypto"},
    )

    purpose: Mapped[str] = mapped_column(Text, nullable=False)
    data_class: Mapped[str] = mapped_column(Text, nullable=False)
    algorithm: Mapped[str] = mapped_column(Text, nullable=False)
    provider: Mapped[str] = mapped_column(Text, nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    state: Mapped[KeyState] = mapped_column(Text, nullable=False)
    wrapped_material: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    wrap_algorithm: Mapped[str] = mapped_column(Text, nullable=False, server_default=FetchedValue())
    """Cómo se envolvió el material (`0054`, `0055`): el trigger `crypto_keys_fill_wrap` la llena si
    el `INSERT` no la trae, y el `ORM` la omite si no se asigna (S10-D49)."""
    wrap_key_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("crypto.crypto_keys.id"), nullable=True
    )
    """La fila `kem` que protege la DEK si `wrap_algorithm = 'ML-KEM-768'` (`0056`); nula si no."""
    rotated_at: Mapped[datetime | None] = mapped_column(nullable=True)
    rotated_by: Mapped[UUID | None] = mapped_column(nullable=True)
    public_key: Mapped[str | None] = mapped_column(Text, nullable=True)
    """Base64 de los 32 bytes de la clave pública Ed25519; obligatoria si `purpose = 'sign'`
    (`0021`, S6-D81) y de la `kem` (1.184 bytes, `0056`). No es secreta; inmutable por grants."""

    def __repr__(self) -> str:  # sin wrapped_material
        return (
            f"CryptoKey(purpose={self.purpose!r}, data_class={self.data_class!r}, "
            f"version={self.version}, state={self.state!r})"
        )


class CryptoOp(CommonColumnsMixin, Base):
    __tablename__ = "crypto_ops"
    __table_args__ = (
        CheckConstraint(f"verb IN ({_in(OP_VERBS)})", name="verb"),
        CheckConstraint(f"result IN ({_in(OP_RESULTS)})", name="result"),
        CheckConstraint("count >= 1", name="count"),
        Index("ix_crypto_ops_at", text("at DESC")),
        Index("ix_crypto_ops_data_class_at", "data_class", text("at DESC")),
        Index("ix_crypto_ops_key_id", "key_id"),
        Index("ix_crypto_ops_batch_id", "batch_id", postgresql_where=text("batch_id IS NOT NULL")),
        Index(
            "ix_crypto_ops_record_id",
            "record_id",
            postgresql_where=text("record_id IS NOT NULL"),
        ),
        {"schema": "crypto"},
    )

    at: Mapped[datetime] = mapped_column(server_default=func.now(), nullable=False)
    user_id: Mapped[UUID] = mapped_column(nullable=False)
    verb: Mapped[str] = mapped_column(Text, nullable=False)
    data_class: Mapped[str | None] = mapped_column(Text, nullable=True)
    key_id: Mapped[UUID | None] = mapped_column(nullable=True)
    key_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    record_id: Mapped[UUID | None] = mapped_column(nullable=True)
    purpose: Mapped[str | None] = mapped_column(Text, nullable=True)
    result: Mapped[str] = mapped_column(Text, nullable=False)
    batch_id: Mapped[UUID | None] = mapped_column(nullable=True)
    count: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")


class CryptoJob(CommonColumnsMixin, Base):
    __tablename__ = "crypto_jobs"
    __table_args__ = (
        CheckConstraint(f"kind IN ({_in(JOB_KINDS)})", name="kind"),
        CheckConstraint(f"status IN ({_in(JOB_STATUSES)})", name="status"),
        CheckConstraint("total >= 0", name="total"),
        CheckConstraint("done >= 0 AND done <= total", name="done"),
        Index(
            "uq_crypto_jobs_in_progress",
            text("coalesce(data_class, '*')"),
            unique=True,
            postgresql_where=text("status IN ('pending', 'running')"),
        ),
        {"schema": "crypto"},
    )

    kind: Mapped[str] = mapped_column(Text, nullable=False)
    data_class: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    total: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    done: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    started_at: Mapped[datetime | None] = mapped_column(nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
