"""`LocalFileProvider`: KEK y llave de firma en archivos del volumen `keys` (US-023; N-03).

- KEK: 32 bytes crudos en `CRYPTO_LOCAL_KEK_PATH`, modo 600, fuera del repo y de la imagen.
- Envoltura de una DEK: `b"apxw1" || nonce(12) || AES-256-GCM(kek, nonce, dek, aad)` con
  `aad = b"apx-dek-wrap"`. El prefijo autodescribe la envoltura (ADR-002); `algorithm` en
  `crypto_keys` describe la llave envuelta, no la envoltura.
- Firma del bus: una llave POR CLASE (S10-G1). Ed25519 (`audit.signature`) con semilla cruda de 32
  bytes en `CRYPTO_LOCAL_SIGNING_KEY_PATH` y ML-DSA-65 (`backup.signature`) con otra semilla de 32
  bytes en `sign/sign-mldsa65.key`, ruta FIJA bajo la raíz del volumen (`mldsa_key_path`, M-12).
  Solo las cargan el worker y las herramientas (`signing_key_path`); el api construye el proveedor
  con `None` y nunca ve una semilla (S7-D4, M-4): firmar o pedir la pública lanza
  `sign_unavailable`. Sin el archivo ML-DSA, usar esa llave lanza `key_missing`.
- `rotate` de la KEK local no existe en v0.1 (la rotación de DEK es US-030).
- La KEK nunca sale de esta clase: no hay accesor público y ni `repr` ni las excepciones
  llevan bytes. En Windows (NTFS) no hay modo POSIX, así que la comprobación de permisos
  solo corre fuera de `nt`; en los contenedores Linux es obligatoria.
"""

from __future__ import annotations

import base64
import os
import stat
from datetime import UTC, datetime
from pathlib import Path
from typing import Final

from cryptography.exceptions import InvalidSignature, InvalidTag
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.asymmetric.mldsa import MLDSA65PrivateKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.core.config import Settings
from app.core.crypto import sign_keys
from app.core.crypto.errors import CryptoError
from app.core.crypto.provider import KeyInfo, ProviderStatus

WRAP_PREFIX: Final = b"apxw1"
NONCE_LEN: Final = 12
TAG_LEN: Final = 16
KEK_LEN: Final = 32
SEED_LEN: Final = 32
WRAP_AAD: Final = b"apx-dek-wrap"
SIGNING_KEY_REF: Final = "local:sign-ed25519"
MLDSA_KEY_REF: Final = "local:sign-mldsa65"
PROVIDER_NAME: Final = "local"


def parse_wrapped(wrapped: bytes) -> tuple[bytes, bytes]:
    """`(nonce, ciphertext)` de una envoltura `apxw1`; pura, sin primitivas."""
    if not wrapped.startswith(WRAP_PREFIX):
        raise CryptoError("unwrap_failed", "la envoltura no tiene el prefijo apxw1")
    cuerpo = wrapped[len(WRAP_PREFIX) :]
    if len(cuerpo) < NONCE_LEN + TAG_LEN:
        raise CryptoError("unwrap_failed", "la envoltura es demasiado corta")
    return cuerpo[:NONCE_LEN], cuerpo[NONCE_LEN:]


def kek_file_present(settings: Settings) -> bool:
    """Hay un archivo en `CRYPTO_LOCAL_KEK_PATH`; no lo abre ni lee su contenido. Sin ruta
    configurada es `False` (quien decide, `cli_manifest.verify_required`, no lo toma como prueba de
    ausencia); si el sistema de archivos no deja comprobarlo (`OSError`) falla cerrado: `True`."""
    ruta = settings.CRYPTO_LOCAL_KEK_PATH
    if ruta is None:
        return False
    try:
        return ruta.exists()
    except OSError:
        return True


def check_key_file(path: Path, *, size: int, name: str) -> None:
    """Existe, es archivo regular, modo sin permisos de grupo/otros y tamaño exacto.

    Nunca lee ni imprime el contenido.
    """
    try:
        st = path.stat()
    except FileNotFoundError:
        raise CryptoError("kek_missing", f"{name} no encontrada en {path}") from None
    if not stat.S_ISREG(st.st_mode):
        raise CryptoError("kek_invalid", f"{name} no es un archivo regular: {path}")
    if os.name != "nt" and stat.S_IMODE(st.st_mode) & 0o077:
        raise CryptoError(
            "kek_insecure_permissions",
            f"permisos de la {name} inseguros en {path}: debe ser 600",
        )
    if st.st_size != size:
        raise CryptoError("kek_invalid", f"{name} con tamaño incorrecto en {path}")


def read_seed_file(path: Path, *, size: int, name: str) -> tuple[bytes, datetime]:
    """Lee una semilla de firma por UN descriptor: sin seguir enlaces (`O_NOFOLLOW`), regular, modo
    sin permisos de grupo/otros y tamaño exacto, todo sobre el mismo `fstat` (S10-G1, M-2 de la
    revisión). Los errores nombran la llave, nunca la ruta ni el contenido."""
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    try:
        fd = os.open(path, flags)
    except FileNotFoundError:
        raise CryptoError("kek_missing", f"{name} no encontrada") from None
    except OSError:
        raise CryptoError("kek_invalid", f"{name} no es un archivo regular legible") from None
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise CryptoError("kek_invalid", f"{name} no es un archivo regular")
        if os.name != "nt" and stat.S_IMODE(st.st_mode) & 0o077:
            raise CryptoError(
                "kek_insecure_permissions", f"permisos de la {name} inseguros: debe ser 600"
            )
        if st.st_size != size:
            raise CryptoError("kek_invalid", f"{name} con tamaño incorrecto")
        datos = os.read(fd, size + 1)
    finally:
        os.close(fd)
    if len(datos) != size:
        raise CryptoError("kek_invalid", f"{name} con tamaño incorrecto")
    return datos, datetime.fromtimestamp(st.st_mtime, UTC)


class LocalFileProvider:
    """`KeyProvider` de v0.1. Carga la KEK y la semilla de firma en memoria al construirse."""

    def __init__(
        self,
        kek_path: Path,
        signing_key_path: Path | None,
        *,
        lazy_kek: bool = False,
        mldsa_key_path: Path | None = None,
    ) -> None:
        """Con `lazy_kek` la KEK se exige al primer `wrap`/`unwrap`, no al construir: es el modo de
        una fila `sign` `local` con `CRYPTO_PROVIDER=openbao`, donde `retire-local-kek` pudo
        borrarla (S5-D50). El proveedor de arranque `local` no lo usa: su KEK se comprueba al
        construir. Con `signing_key_path=None` (el api) no se abre ninguna semilla (S7-D4). La
        semilla ML-DSA se abre solo con firma y si el archivo existe (S10-G1)."""
        self._kek_path = kek_path
        self._aead_cache: AESGCM | None = None if lazy_kek else self._load_kek()
        self._signing_enabled = signing_key_path is not None
        self._signing: Ed25519PrivateKey | None = None
        self._signing_created_at: datetime | None = None
        self._mldsa: MLDSA65PrivateKey | None = None
        self._mldsa_created_at: datetime | None = None
        if signing_key_path is not None:
            semilla, self._signing_created_at = read_seed_file(
                signing_key_path, size=SEED_LEN, name="llave de firma"
            )
            self._signing = Ed25519PrivateKey.from_private_bytes(semilla)
            if mldsa_key_path is not None and os.path.lexists(mldsa_key_path):
                semilla_ml, self._mldsa_created_at = read_seed_file(
                    mldsa_key_path, size=SEED_LEN, name="llave de firma ML-DSA-65"
                )
                self._mldsa = MLDSA65PrivateKey.from_seed_bytes(semilla_ml)

    def _seed(self) -> Ed25519PrivateKey:
        """La llave de firma cargada; sin ella (proveedor del api) `sign_unavailable`."""
        if self._signing is None:
            raise CryptoError("sign_unavailable", "este proceso no carga la llave de firma")
        return self._signing

    def _mldsa_key(self) -> MLDSA65PrivateKey:
        """La llave ML-DSA-65: `sign_unavailable` sin firma en el proceso, `key_missing` sin
        archivo (S10-G1)."""
        if not self._signing_enabled:
            raise CryptoError("sign_unavailable", "este proceso no carga la llave de firma")
        if self._mldsa is None:
            raise CryptoError("key_missing", "la llave de firma ML-DSA-65 no existe en el volumen")
        return self._mldsa

    name = PROVIDER_NAME

    def _load_kek(self) -> AESGCM:
        check_key_file(self._kek_path, size=KEK_LEN, name="KEK")
        return AESGCM(self._kek_path.read_bytes())

    @property
    def _aead(self) -> AESGCM:
        if self._aead_cache is None:
            self._aead_cache = self._load_kek()
        return self._aead_cache

    def __repr__(self) -> str:
        return "LocalFileProvider()"

    async def status(self) -> ProviderStatus:
        return "ok"

    async def rewrap(self, wrapped: bytes) -> bytes:
        raise CryptoError("unsupported", "el proveedor local no re-envuelve: no hay versiones")

    async def wrap(self, dek: bytes | bytearray) -> bytes:
        """Un `bytearray` reduce, no elimina, la exposición: AESGCM y los cuerpos crean copias."""
        nonce = os.urandom(NONCE_LEN)
        return WRAP_PREFIX + nonce + self._aead.encrypt(nonce, dek, WRAP_AAD)

    async def unwrap(self, wrapped: bytes) -> bytes:
        nonce, cifrado = parse_wrapped(wrapped)
        try:
            return self._aead.decrypt(nonce, cifrado, WRAP_AAD)
        except InvalidTag:
            raise CryptoError("unwrap_failed", "la envoltura no se abre con esta KEK") from None

    def _require_signing_ref(self, key_ref: str) -> None:
        if key_ref not in (SIGNING_KEY_REF, MLDSA_KEY_REF):
            raise CryptoError("key_missing", "el proveedor local no tiene esa llave de firma")

    async def sign(self, key_ref: str, data: bytes) -> bytes:
        self._require_signing_ref(key_ref)
        if key_ref == MLDSA_KEY_REF:
            return self._mldsa_key().sign(data)
        return self._seed().sign(data)

    async def verify(self, key_ref: str, data: bytes, signature: bytes) -> bool:
        self._require_signing_ref(key_ref)
        try:
            if key_ref == MLDSA_KEY_REF:
                self._mldsa_key().public_key().verify(signature, data)
            else:
                self._seed().public_key().verify(signature, data)
        except (InvalidSignature, ValueError):
            return False
        return True

    async def rotate(self, key_ref: str) -> KeyInfo:
        raise CryptoError("unsupported", "el proveedor local no rota llaves en v0.1")

    async def key_info(self, key_ref: str) -> KeyInfo:
        self._require_signing_ref(key_ref)
        publica = await self.sign_public_key(key_ref)
        mldsa = key_ref == MLDSA_KEY_REF
        creada = self._mldsa_created_at if mldsa else self._signing_created_at
        assert creada is not None  # noqa: S101  (se fija junto a la semilla)
        return KeyInfo(
            key_ref=key_ref,
            algorithm=sign_keys.ALG_MLDSA65 if mldsa else sign_keys.ALG_ED25519,
            provider=PROVIDER_NAME,
            version=1,
            created_at=creada,
            public_key=publica,
        )

    def sign_key_ref(self, data_class: str) -> str:
        return sign_keys.spec_for(data_class).local_ref

    async def sign_public_key(self, key_ref: str) -> str:
        self._require_signing_ref(key_ref)
        if key_ref == MLDSA_KEY_REF:
            cruda = self._mldsa_key().public_key().public_bytes_raw()
        else:
            cruda = (
                self._seed()
                .public_key()
                .public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
            )
        return base64.b64encode(cruda).decode("ascii")
