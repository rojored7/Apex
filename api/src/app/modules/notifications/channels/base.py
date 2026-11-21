"""Puerto `NotificationChannel` (S5-D28). `ChannelPayload` lleva lo mínimo para un envío; su
`repr` no muestra el destinatario ni el cuerpo.

S10-D6 (S10-D38): el web push usa el mismo payload: `to` es el `endpoint` de la suscripción,
`keys` sus llaves (`PushKeys`, fuera del `repr`), `subject` el título y `url` la ruta de destino
(solo de la lista fija de `channels/webpush.py`). Un destino por envío: el puerto no cambia."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol


@dataclass(frozen=True, slots=True)
class PushKeys:
    """Llaves de una suscripción push (RFC 8291). Secretos: sin `repr`."""

    p256dh: str = field(repr=False)
    auth: str = field(repr=False)


@dataclass(frozen=True, slots=True)
class ChannelPayload:
    to: str = field(repr=False)
    subject: str
    body: str = field(repr=False)
    reply_to: str | None = field(default=None, repr=False)
    from_name: str | None = None
    keys: PushKeys | None = field(default=None, repr=False)
    url: str | None = None


@dataclass(frozen=True, slots=True)
class ChannelResult:
    """`error_code` es del conjunto cerrado de S5-D24 (`timeout`, `auth`, `refused`,
    `invalid_recipient`, `unknown`) o `None` si salió bien. `final` (S10-D6): el fallo no se
    arregla reintentando (todas las suscripciones push murieron); el motor agota los intentos."""

    ok: bool
    error_code: str | None = None
    final: bool = False


class NotificationChannel(Protocol):
    name: str

    @property
    def configured(self) -> bool:
        """Hay con qué enviar (credenciales); `send_pending` omite el lote si no (S5-B8)."""
        ...

    async def send(self, payload: ChannelPayload) -> ChannelResult: ...


@dataclass(frozen=True, slots=True)
class Rejected:
    """Lo que un `Delivery.prepare` devuelve cuando el aviso NUNCA se podrá enviar (p. ej. un
    asunto con salto de línea): el motor lo cierra `failed`/`unknown` con los intentos gastados
    (S10-D38). Un `str` es, en cambio, un motivo de omisión (`skipped`)."""
