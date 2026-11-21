"""`members.rules.effective_channels` con `push` (S10-D3, US-193; S10-D37; S10-P14). Rojo D3.

Función pura: `effective_channels(active, inactive, has_consent, *, has_push_target=False)`.
- `push` rige solo con TRES condiciones a la vez: autorización de datos, fila `push` activa
  (opt-in explícito, como el correo) y al menos una suscripción viva (`has_push_target`);
- el resto de la tabla de `test_channels_rules.py` no cambia (con `has_push_target` falso o sin
  pasarlo, el resultado es el de antes);
- `has_push_target` es solo de palabra clave: no se puede pasar de forma posicional.

Tabla de verdad escrita a mano: la fila de `push` (ninguna, activa, inactiva) por
`has_push_target` por el consentimiento, con `whatsapp_link` por defecto (sin fila) y sin correo.
"""

from __future__ import annotations

import pytest

from app.modules.members import rules

WA = "whatsapp_link"
CORREO = "email"
PUSH = "push"
NINGUNA, ACTIVA, INACTIVA = "ninguna", "activa", "inactiva"

# (fila de push, hay suscripción viva, consentimiento) -> canales efectivos (wa por defecto)
TABLA_DE_VERDAD: list[tuple[str, bool, bool, frozenset[str]]] = [
    (NINGUNA, False, True, frozenset({WA})),
    (NINGUNA, True, True, frozenset({WA})),
    (INACTIVA, False, True, frozenset({WA})),
    (INACTIVA, True, True, frozenset({WA})),
    (ACTIVA, False, True, frozenset({WA})),
    (ACTIVA, True, True, frozenset({WA, PUSH})),
    (NINGUNA, False, False, frozenset()),
    (NINGUNA, True, False, frozenset()),
    (INACTIVA, False, False, frozenset()),
    (INACTIVA, True, False, frozenset()),
    (ACTIVA, False, False, frozenset()),
    (ACTIVA, True, False, frozenset()),
]


def _conjuntos(fila_push: str) -> tuple[frozenset[str], frozenset[str]]:
    return (
        frozenset({PUSH}) if fila_push == ACTIVA else frozenset(),
        frozenset({PUSH}) if fila_push == INACTIVA else frozenset(),
    )


def test_la_tabla_de_verdad_no_esta_vacia() -> None:
    assert len(TABLA_DE_VERDAD) == 12


@pytest.mark.parametrize(
    ("fila_push", "con_suscripcion", "consentimiento", "esperado"),
    TABLA_DE_VERDAD,
    ids=[f"push-{p}__sub-{s}__consent-{c}" for p, s, c, _ in TABLA_DE_VERDAD],
)
def test_push_rige_con_autorizacion_fila_activa_y_suscripcion_viva(
    fila_push: str, con_suscripcion: bool, consentimiento: bool, esperado: frozenset[str]
) -> None:
    activos, inactivos = _conjuntos(fila_push)
    assert (
        rules.effective_channels(
            activos, inactivos, consentimiento, has_push_target=con_suscripcion
        )
        == esperado
    )


def test_sin_pasar_has_push_target_push_no_rige_aunque_este_activo() -> None:
    assert rules.effective_channels(frozenset({PUSH}), frozenset(), True) == frozenset({WA})


def test_has_push_target_es_solo_de_palabra_clave() -> None:
    with pytest.raises(TypeError):
        rules.effective_channels(frozenset({PUSH}), frozenset(), True, True)  # type: ignore[misc]


def test_push_se_combina_con_correo_y_whatsapp_apagado() -> None:
    efectivos = rules.effective_channels(
        frozenset({PUSH, CORREO}), frozenset({WA}), True, has_push_target=True
    )
    assert efectivos == frozenset({PUSH, CORREO})


def test_apagar_whatsapp_no_apaga_push_ni_al_reves() -> None:
    solo_push = rules.effective_channels(
        frozenset({PUSH}), frozenset({WA}), True, has_push_target=True
    )
    solo_wa = rules.effective_channels(frozenset(), frozenset({PUSH}), True, has_push_target=True)
    assert (solo_push, solo_wa) == (frozenset({PUSH}), frozenset({WA}))
