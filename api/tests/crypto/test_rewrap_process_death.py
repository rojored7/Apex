"""Ensayo de `rewrap-keys` con muerte REAL del proceso (S10-R2; S10-D54). Solo `apex_test`.

Un subproceso (`_rewrap_child.py`, no un hilo) re-envuelve hacia ML-KEM-768 y muere con
`os._exit(1)` tras N llaves; el job `rewrap_dek` queda `running`. Procesos NUEVOS cargan el
keyring con envolturas mezcladas (el del api y el del worker con las clases de `notify`), descifran
un campo de un socio y una medida, y otro proceso repite la re-envoltura: reanuda y termina.
Caso extra: el corte entre la respuesta del destino y el `COMMIT` deja fila y contador como estaban.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import select

from app.core.crypto import bus
from app.core.crypto.models import CryptoKey
from app.core.crypto.rewrap import REWRAP_KIND, database_error
from tests.crypto._kem import crear_kem
from tests.crypto._migracion import Sembrada, jobs_de, llaves_envueltas
from tests.crypto._rotacion import Fabrica

API_DIR = Path(__file__).resolve().parents[2]
KEM = "ML-KEM-768"
TRAS = 4
MUERTE = 77  # código propio del hijo: no se confunde con un fallo normal (1)


def _correr(modo: str, pedido: dict[str, Any], url: str, carpeta: Path) -> tuple[int, str]:
    """Lanza el hijo como proceso del sistema; devuelve (código de salida, salida estándar)."""
    ruta = carpeta / f"pedido-{uuid4().hex}.json"
    ruta.write_text(json.dumps(pedido), encoding="utf-8")
    entorno = {**os.environ, "REWRAP_CHILD_DATABASE_URL": url}
    proceso = subprocess.run(  # noqa: S603 - argumentos fijos, sin shell
        [sys.executable, "-m", "tests.crypto._rewrap_child", modo, str(ruta)],
        cwd=API_DIR,
        env=entorno,
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )
    return proceso.returncode, proceso.stdout + proceso.stderr[-1500:]


async def _sembrar_lecturas(sembrada: Sembrada, claves: Path) -> dict[str, Any]:
    """Pedido base: el blob de un socio (`member.document`), una medida (`athlete.metric`) y los
    de `notify` (`member.phone`, `member.email`), cifrados por el bus de ESTE proceso."""
    e = sembrada.entorno
    async with e.fabrica() as sesion:
        await crear_kem(sesion, e.local)
        await sesion.commit()
    socio = sembrada.ids[0]
    blobs = {
        "socio": (sembrada.blobs[socio], str(socio), "doc-00000"),
        **{
            nombre: _blob(clase, claro)
            for nombre, clase, claro in (
                ("medida", "athlete.metric", "72500"),
                ("telefono", "member.phone", "3001234567"),
                ("correo", "member.email", "socio@ejemplo.test"),
            )
        },
    }
    return {"kek": str(claves / "custody" / "kek.bin"), "blobs": blobs}


def _blob(clase: str, claro: str) -> tuple[str, str, str]:
    registro = uuid4()
    return bus.encrypt(clase, claro.encode(), bus.aad_for(registro)), str(registro), claro


def _lecturas(base: dict[str, Any], clases: str) -> dict[str, Any]:
    """Pedido de `leer`: el api lee socio y medida; el worker solo `notify` y NO ve el resto."""
    b = base["blobs"]
    if clases == "api":
        lecturas = {n: list(b[n]) for n in ("socio", "medida")}
        return {**base, "clases": clases, "lecturas": lecturas}
    lecturas = {n: list(b[n]) for n in ("telefono", "correo")}
    fuera = {n: list(b[n][:2]) for n in ("socio", "medida")}
    return {**base, "clases": clases, "lecturas": lecturas, "fuera": fuera}


async def _estado(fabrica: Fabrica) -> dict[UUID, tuple[Any, ...]]:
    async with fabrica() as sesion:
        filas = (await sesion.scalars(select(CryptoKey))).all()
        return {
            f.id: (
                f.provider,
                bytes(f.wrapped_material),
                f.wrap_algorithm,
                f.wrap_key_id,
                f.updated_at,
            )
            for f in filas
        }


def _con_kem(estado: dict[UUID, tuple[Any, ...]], ids: set[UUID]) -> int:
    return sum(1 for i in ids if estado[i][2] == KEM)


async def _ids_dek(fabrica: Fabrica) -> set[UUID]:
    return {f.id for f in await llaves_envueltas(fabrica)}


def _procesos_nuevos_leen(base: dict[str, Any], url: str, carpeta: Path, dek: int) -> None:
    codigo, salida = _correr("leer", _lecturas(base, "api"), url, carpeta)
    assert codigo == 0, salida
    assert "socio=ok" in salida and "medida=ok" in salida
    assert int(next(x for x in salida.split() if x.startswith("llaves=")).split("=")[1]) >= dek
    codigo, salida = _correr("leer", _lecturas(base, "worker"), url, carpeta)
    assert codigo == 0, salida
    assert "telefono=ok" in salida and "correo=ok" in salida
    assert "socio_fuera=ok" in salida and "medida_fuera=ok" in salida


async def _reanuda_y_termina(
    sembrada: Sembrada, base: dict[str, Any], url: str, carpeta: Path, job_id: UUID, dek: set[UUID]
) -> None:
    codigo, salida = _correr("reenvolver", base, url, carpeta)
    assert codigo == 0, salida
    assert f"hecho={len(dek)}/{len(dek)}" in salida
    estado = await _estado(sembrada.entorno.fabrica)
    assert _con_kem(estado, dek) == len(dek)
    (job,) = await jobs_de(sembrada.entorno.fabrica, REWRAP_KIND)
    assert (job.id, job.status, job.done, job.error) == (job_id, "done", len(dek), None)
    _procesos_nuevos_leen(base, url, carpeta, len(dek))


async def test_muerte_tras_n_llaves_deja_running_se_lee_mezclado_y_otro_proceso_reanuda(
    sembrada: Sembrada, migrated_database: str, claves_prueba: Path, tmp_path: Path
) -> None:
    base = await _sembrar_lecturas(sembrada, claves_prueba)
    fabrica, dek = sembrada.entorno.fabrica, await _ids_dek(sembrada.entorno.fabrica)
    muerte = {"tras": TRAS, "momento": "antes"}

    codigo, salida = _correr("reenvolver", {**base, "muerte": muerte}, migrated_database, tmp_path)

    assert codigo == MUERTE and "MUERE antes_de_sellar" in salida and "base=apex_test" in salida
    (job,) = await jobs_de(fabrica, REWRAP_KIND)
    assert (job.status, job.done, job.total, job.error) == ("running", TRAS, len(dek), None)
    assert _con_kem(await _estado(fabrica), dek) == TRAS  # envolturas mezcladas
    _procesos_nuevos_leen(base, migrated_database, tmp_path, len(dek))
    await _reanuda_y_termina(sembrada, base, migrated_database, tmp_path, job.id, dek)


async def test_el_corte_entre_la_respuesta_del_destino_y_el_commit_deja_fila_y_contador(
    sembrada: Sembrada, migrated_database: str, claves_prueba: Path, tmp_path: Path
) -> None:
    base = await _sembrar_lecturas(sembrada, claves_prueba)
    fabrica, dek = sembrada.entorno.fabrica, await _ids_dek(sembrada.entorno.fabrica)
    muerte = {"tras": 2, "momento": "despues_de_sellar"}
    antes = await _estado(fabrica)

    codigo, salida = _correr("reenvolver", {**base, "muerte": muerte}, migrated_database, tmp_path)

    assert codigo == MUERTE and "MUERE despues_de_sellar" in salida
    (job,) = await jobs_de(fabrica, REWRAP_KIND)
    assert (job.status, job.done) == ("running", 2)  # el contador no cuenta la llave cortada
    despues = await _estado(fabrica)
    assert _con_kem(despues, dek) == 2  # la llave sellada pero sin commit sigue clásica
    intactas = [i for i in antes if despues[i] == antes[i]]
    assert len(intactas) == len(antes) - 2  # solo las 2 confirmadas cambiaron: la cortada, no
    _procesos_nuevos_leen(base, migrated_database, tmp_path, len(dek))
    await _reanuda_y_termina(sembrada, base, migrated_database, tmp_path, job.id, dek)


def test_la_guarda_de_base_sigue_actuando_y_apex_test_la_pasa() -> None:
    assert database_error("apex_test", allow_real=False) is None
    rechazo = database_error("apex", allow_real=False)
    assert rechazo is not None and "i-know" not in rechazo
    assert database_error("apex_prod", allow_real=False) is not None


def test_la_guarda_actua_dentro_del_hijo_antes_de_cargar_llaves(
    migrated_database: str, tmp_path: Path
) -> None:
    """El hijo ve un nombre de base que no es de prueba: sale con 2, sin `base=` ni trabajo."""
    pedido = {"kek": str(tmp_path / "no-existe.bin"), "nombre_simulado": "apex"}

    codigo, salida = _correr("reenvolver", pedido, migrated_database, tmp_path)

    assert codigo == 2 and "no es de prueba" in salida
    assert "base=" not in salida and "hecho=" not in salida and "MUERE" not in salida
