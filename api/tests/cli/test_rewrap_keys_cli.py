"""Rojo R1 · `rewrap-keys --to <ML-KEM-768|classic> --as <correo>` (S10-R1, US-199; S10-D3, D54).

Solo sobre `apex_test` (S10-D3). Orden de las comprobaciones, todas ANTES de abrir el job y de
tocar una llave: (1) guarda de base (el nombre debe terminar en `_test`, `_smoke` o `_ensayo`, si
no, exige una bandera que ningún agente ni guion pasa; corre antes de cargar llaves y con
cualquier `ENV`), (2) `--as` de un admin activo, (3) fila `kem` activa si el destino es
`ML-KEM-768`, (4) pruebas de custodia, (5) la palabra `REENVOLVER`, (6) el candado de la KEK.
Salidas: 0 terminó o no había nada; 1 falló una llave, se interrumpió con `--max-keys` o la base
estaba ocupada (se repite el comando); 2 rechazo. Nunca imprime material ni texto del proveedor.
"""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import select

from app import cli_keyring
from app import cli_manifest as manifest_mod
from app.core.audit import AuditEntry
from app.core.config import Settings
from app.core.crypto import migration as migration_mod
from app.core.crypto import provider as provider_mod
from app.core.crypto import rewrap as rewrap_mod
from app.core.crypto.models import CryptoKey
from tests.cli._apoyo_custodia import (
    BASE_OCUPADA,
    OTRA_OPERACION,
    SIN_AS_EN_PRODUCCION,
    SIN_MANIFIESTO,
    SIN_VERIFY,
    VERIFY_MALOS,
    base_ocupada,
    candado_kek_tomado,
    con_verify,
    ejecutar,
    manifiesto_bueno,
)
from tests.crypto._kem import crear_kem
from tests.crypto._migracion import (
    Entorno,
    instantanea,
    jobs_de,
    llaves_envueltas,
    migrar_a_mano,
    todos_los_jobs,
)

__all__ = ["candado_kek_tomado"]
pytestmark = pytest.mark.usefixtures("reloj", "limpiar_demo")

KEM = "ML-KEM-768"
MALA_CONFIRMACION = "la confirmación debe ser exactamente REENVOLVER"
SIN_FIRMA_DEL_BUS = "el manifiesto no tiene la firma vigente del bus"
SIN_KEM = "no hay una fila kem activa"
BANDERA = "--i-know-real-database"


async def _con_kem(e: Entorno) -> UUID:
    async with e.fabrica() as sesion:
        fila, _semilla = await crear_kem(sesion, e.local)
        await sesion.commit()
        return fila.id


@pytest.fixture(autouse=True)
def firma_del_bus_valida(monkeypatch: pytest.MonkeyPatch) -> None:
    """La firma del bus del manifiesto (`check_manifest`) vale; cada prueba la cambia si quiere."""

    async def valida(*_args: Any, **_kwargs: Any) -> str:
        return "valid"

    monkeypatch.setattr(manifest_mod, "check_manifest", valida)


def _reenvolver(
    settings: Settings, mp: pytest.MonkeyPatch, admin: Any, manifiesto: Path, *extra: str, **kw: Any
) -> Any:
    args = ["--to", KEM, "--as", admin.email, "--manifest", str(manifiesto)]
    kw.setdefault("entrada", "REENVOLVER\n")
    return ejecutar(settings, mp, "rewrap-keys", *args, *extra, **kw)


async def _algoritmos(e: Entorno) -> list[str]:
    return [f.wrap_algorithm for f in await llaves_envueltas(e.fabrica)]


# Camino feliz ----------------------------------------------------------------------------------


async def test_re_envuelve_hacia_ml_kem_y_audita_sin_material(
    settings_custodia: Settings,
    custodia: Entorno,
    admin_custodia: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _con_kem(custodia)
    await con_verify(custodia, admin_custodia)
    total = len(await llaves_envueltas(custodia.fabrica))

    resultado = _reenvolver(
        settings_custodia, monkeypatch, admin_custodia, manifiesto_bueno(tmp_path)
    )

    assert resultado.exit_code == 0, resultado.output
    assert f"rewrap-keys: total={total}" in resultado.output
    assert f"rewrap-keys: hecho={total}/{total}" in resultado.output
    assert "rewrap-keys: re-envoltura completa" in resultado.output
    assert "apxk1" not in resultado.output and "apxw1" not in resultado.output
    assert set(await _algoritmos(custodia)) == {KEM}
    (job,) = await jobs_de(custodia.fabrica, "rewrap_dek")
    assert (job.status, job.total, job.done) == ("done", total, total)
    async with custodia.fabrica() as sesion:
        entradas = [
            f
            for f in await sesion.scalars(
                select(AuditEntry).where(
                    AuditEntry.action == "update", AuditEntry.table_name == "crypto.crypto_keys"
                )
            )
            if (f.after or {}).get("event") == "rewrap_keys"
        ]
    (entrada,) = entradas
    assert entrada.after == {
        "event": "rewrap_keys",
        "to": KEM,
        "database": "apex_test",
        "real_database_flag": False,
        "total": total,
        "done": total,
        "skipped": 0,
    }
    assert entrada.record_id == job.id and entrada.user_id == admin_custodia.id


async def test_la_confirmacion_puede_ir_en_la_opcion_confirm(
    settings_custodia: Settings,
    custodia: Entorno,
    admin_custodia: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _con_kem(custodia)
    await con_verify(custodia, admin_custodia)

    resultado = _reenvolver(
        settings_custodia,
        monkeypatch,
        admin_custodia,
        manifiesto_bueno(tmp_path),
        "--confirm",
        "REENVOLVER",
        entrada=None,
    )

    assert resultado.exit_code == 0, resultado.output
    assert set(await _algoritmos(custodia)) == {KEM}


async def test_la_vuelta_a_classic_deja_la_envoltura_de_siempre(
    settings_custodia: Settings,
    custodia: Entorno,
    admin_custodia: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _con_kem(custodia)
    await con_verify(custodia, admin_custodia)
    manifiesto = manifiesto_bueno(tmp_path)
    ida = _reenvolver(settings_custodia, monkeypatch, admin_custodia, manifiesto)
    assert ida.exit_code == 0, ida.output

    vuelta = ejecutar(
        settings_custodia,
        monkeypatch,
        "rewrap-keys",
        "--to",
        "classic",
        "--as",
        admin_custodia.email,
        "--manifest",
        str(manifiesto),
        entrada="REENVOLVER\n",
    )

    assert vuelta.exit_code == 0, vuelta.output
    assert set(await _algoritmos(custodia)) == {"A256GCMKW"}
    assert all(f.wrap_key_id is None for f in await llaves_envueltas(custodia.fabrica))


async def test_sin_pendientes_sale_0_sin_pedir_custodia_ni_abrir_job(
    settings_custodia: Settings,
    custodia: Entorno,
    admin_custodia: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _con_kem(custodia)
    await con_verify(custodia, admin_custodia)
    primera = _reenvolver(
        settings_custodia, monkeypatch, admin_custodia, manifiesto_bueno(tmp_path)
    )
    assert primera.exit_code == 0, primera.output
    jobs = await todos_los_jobs(custodia.fabrica)

    # Sin manifiesto bueno ni confirmación: no hay nada que escribir, nada que probar.
    segunda = _reenvolver(
        settings_custodia, monkeypatch, admin_custodia, tmp_path / "no" / "latest.json", entrada=""
    )

    assert segunda.exit_code == 0, segunda.output
    assert "nada que re-envolver" in segunda.output
    assert await todos_los_jobs(custodia.fabrica) == jobs


# Guarda de base (S10-D3) -----------------------------------------------------------------------


@pytest.fixture
def cargas_de_llaves(monkeypatch: pytest.MonkeyPatch) -> dict[str, int]:
    """Cuenta las cargas de llaves y de proveedores que el comando haga (deben ser cero)."""
    cuenta = {"keyring": 0, "resolver": 0}
    original_resolver = provider_mod.make_resolver

    async def keyring(*_args: Any, **_kwargs: Any) -> None:
        cuenta["keyring"] += 1

    def resolver(*args: Any, **kwargs: Any) -> Any:
        cuenta["resolver"] += 1
        return original_resolver(*args, **kwargs)

    monkeypatch.setattr(cli_keyring, "load_keyring", keyring)
    monkeypatch.setattr(provider_mod, "make_resolver", resolver)
    return cuenta


def _base_llamada(nombre: str, monkeypatch: pytest.MonkeyPatch) -> None:
    async def falsa(_session: Any) -> str:
        return nombre

    monkeypatch.setattr(rewrap_mod, "current_database", falsa)


@pytest.mark.parametrize("nombre", ["apex", "apex_prod", "apex_demo", "apex_dev"])
async def test_una_base_que_no_es_de_prueba_sale_2_antes_de_cargar_llaves(
    settings_custodia: Settings,
    custodia: Entorno,
    admin_custodia: Any,
    cargas_de_llaves: dict[str, int],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    nombre: str,
) -> None:
    await _con_kem(custodia)
    await con_verify(custodia, admin_custodia)
    _base_llamada(nombre, monkeypatch)
    antes, jobs = await instantanea(custodia.fabrica), await todos_los_jobs(custodia.fabrica)

    resultado = _reenvolver(
        settings_custodia, monkeypatch, admin_custodia, manifiesto_bueno(tmp_path)
    )

    assert resultado.exit_code == 2, resultado.output
    assert "re-envoltura.md" in resultado.output and BANDERA not in resultado.output
    assert cargas_de_llaves == {"keyring": 0, "resolver": 0}
    assert await instantanea(custodia.fabrica) == antes
    assert await todos_los_jobs(custodia.fabrica) == jobs


async def test_la_guarda_corre_con_env_production_y_antes_de_exigir_as(
    settings_produccion: Settings,
    custodia: Entorno,
    cargas_de_llaves: dict[str, int],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _base_llamada("apex", monkeypatch)

    resultado = ejecutar(
        settings_produccion.model_copy(update={"BACKUP_DIR": tmp_path}),
        monkeypatch,
        "rewrap-keys",
        "--to",
        KEM,
        "--as",
        "alguien@apex.test",
        env="production",
    )

    assert resultado.exit_code == 2, resultado.output
    assert "re-envoltura.md" in resultado.output
    assert cargas_de_llaves == {"keyring": 0, "resolver": 0}


async def test_con_la_bandera_la_guarda_pasa_y_siguen_las_demas_comprobaciones(
    settings_custodia: Settings,
    custodia: Entorno,
    cargas_de_llaves: dict[str, int],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _base_llamada("apex", monkeypatch)

    resultado = ejecutar(settings_custodia, monkeypatch, "rewrap-keys", "--to", KEM, BANDERA)

    assert resultado.exit_code == 2, resultado.output
    assert "--as es obligatorio" in resultado.output
    assert "re-envoltura.md" not in resultado.output


# Actor, destino, kem y confirmación ------------------------------------------------------------


async def test_sin_as_sale_2(
    settings_custodia: Settings, custodia: Entorno, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _con_kem(custodia)

    resultado = ejecutar(settings_custodia, monkeypatch, "rewrap-keys", "--to", KEM)

    assert resultado.exit_code == 2 and "--as es obligatorio" in resultado.output
    assert await todos_los_jobs(custodia.fabrica) == 0


async def test_con_un_coach_sale_2(
    settings_custodia: Settings,
    custodia: Entorno,
    limpiar_demo: Any,
    argon2_rapido: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tests.conftest import CLAVE_PRUEBA
    from tests.factories.users import make_user

    await _con_kem(custodia)
    async with limpiar_demo() as sesion:
        coach = await make_user(sesion, role="coach", password=CLAVE_PRUEBA)

    resultado = ejecutar(
        settings_custodia, monkeypatch, "rewrap-keys", "--to", KEM, "--as", coach.email
    )

    assert resultado.exit_code == 2
    assert "no existe un admin activo" in resultado.output
    assert await todos_los_jobs(custodia.fabrica) == 0


async def test_en_produccion_sin_as_sale_2(
    settings_produccion: Settings,
    custodia: Entorno,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    resultado = ejecutar(
        settings_produccion.model_copy(update={"BACKUP_DIR": tmp_path}),
        monkeypatch,
        "rewrap-keys",
        "--to",
        KEM,
        env="production",
    )

    assert resultado.exit_code == 2, resultado.output
    assert SIN_AS_EN_PRODUCCION in resultado.output


@pytest.mark.parametrize("destino", ["ML-DSA-65", "kem", ""])
async def test_un_destino_desconocido_sale_2(
    settings_custodia: Settings,
    custodia: Entorno,
    admin_custodia: Any,
    monkeypatch: pytest.MonkeyPatch,
    destino: str,
) -> None:
    resultado = ejecutar(
        settings_custodia, monkeypatch, "rewrap-keys", "--to", destino, "--as", admin_custodia.email
    )

    assert resultado.exit_code == 2, resultado.output
    assert "--to debe ser ML-KEM-768 o classic" in resultado.output


async def test_sin_to_sale_2_por_uso(
    settings_custodia: Settings,
    custodia: Entorno,
    admin_custodia: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    resultado = ejecutar(
        settings_custodia, monkeypatch, "rewrap-keys", "--as", admin_custodia.email
    )

    assert resultado.exit_code == 2, resultado.output


async def test_sin_fila_kem_sale_2_y_no_toca_nada(
    settings_custodia: Settings,
    custodia: Entorno,
    admin_custodia: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await con_verify(custodia, admin_custodia)
    antes = await instantanea(custodia.fabrica)

    resultado = _reenvolver(
        settings_custodia, monkeypatch, admin_custodia, manifiesto_bueno(tmp_path)
    )

    assert resultado.exit_code == 2, resultado.output
    assert SIN_KEM in resultado.output
    assert await instantanea(custodia.fabrica) == antes
    assert await todos_los_jobs(custodia.fabrica) == 0


@pytest.mark.parametrize("entrada", ["", "reenvolver\n", "NO\n", "REENVOLVER YA\n"])
async def test_una_confirmacion_mala_sale_2_y_no_toca_nada(
    settings_custodia: Settings,
    custodia: Entorno,
    admin_custodia: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    entrada: str,
) -> None:
    await _con_kem(custodia)
    await con_verify(custodia, admin_custodia)
    antes = await instantanea(custodia.fabrica)

    resultado = _reenvolver(
        settings_custodia, monkeypatch, admin_custodia, manifiesto_bueno(tmp_path), entrada=entrada
    )

    assert resultado.exit_code == 2, resultado.output
    assert MALA_CONFIRMACION in resultado.output
    assert await instantanea(custodia.fabrica) == antes
    assert await todos_los_jobs(custodia.fabrica) == 0


async def test_una_opcion_confirm_mala_sale_2(
    settings_custodia: Settings,
    custodia: Entorno,
    admin_custodia: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _con_kem(custodia)
    await con_verify(custodia, admin_custodia)

    resultado = _reenvolver(
        settings_custodia,
        monkeypatch,
        admin_custodia,
        manifiesto_bueno(tmp_path),
        "--confirm",
        "si",
        entrada=None,
    )

    assert resultado.exit_code == 2 and MALA_CONFIRMACION in resultado.output
    assert await todos_los_jobs(custodia.fabrica) == 0


# Custodia (US-199 CA8) -------------------------------------------------------------------------


@pytest.mark.parametrize("caso", list(VERIFY_MALOS.values()), ids=list(VERIFY_MALOS))
async def test_sin_un_verify_kek_backup_reciente_sale_2(
    settings_custodia: Settings,
    custodia: Entorno,
    admin_custodia: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caso: dict[str, Any] | None,
) -> None:
    await _con_kem(custodia)
    if caso is not None:
        await con_verify(custodia, admin_custodia, **caso)
    antes = await instantanea(custodia.fabrica)

    resultado = _reenvolver(
        settings_custodia, monkeypatch, admin_custodia, manifiesto_bueno(tmp_path)
    )

    assert resultado.exit_code == 2, resultado.output
    assert SIN_VERIFY in resultado.output
    assert await instantanea(custodia.fabrica) == antes
    assert await todos_los_jobs(custodia.fabrica) == 0


MANIFIESTOS_QUE_FALLAN: dict[str, dict[str, Any]] = {
    "con firma mala": {"tamper": "signature"},
    "con verify distinto de ok": {"verify": "failed"},
    "de hace 25 horas": {"antiguedad": timedelta(hours=25)},
}


@pytest.mark.parametrize(
    "caso", list(MANIFIESTOS_QUE_FALLAN.values()), ids=list(MANIFIESTOS_QUE_FALLAN)
)
async def test_un_manifiesto_sin_minisign_valida_o_vencido_sale_2(
    settings_custodia: Settings,
    custodia: Entorno,
    admin_custodia: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caso: dict[str, Any],
) -> None:
    await _con_kem(custodia)
    await con_verify(custodia, admin_custodia)
    antes = await instantanea(custodia.fabrica)

    resultado = _reenvolver(
        settings_custodia, monkeypatch, admin_custodia, manifiesto_bueno(tmp_path, **caso)
    )

    assert resultado.exit_code == 2, resultado.output
    assert SIN_MANIFIESTO in resultado.output
    assert await instantanea(custodia.fabrica) == antes
    assert await todos_los_jobs(custodia.fabrica) == 0


@pytest.mark.parametrize("estado", ["missing", "invalid"])
async def test_sin_la_firma_del_bus_del_manifiesto_sale_2(
    settings_custodia: Settings,
    custodia: Entorno,
    admin_custodia: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    estado: str,
) -> None:
    await _con_kem(custodia)
    await con_verify(custodia, admin_custodia)

    async def sin_firma(*_args: Any, **_kwargs: Any) -> str:
        return estado

    monkeypatch.setattr(manifest_mod, "check_manifest", sin_firma)
    antes = await instantanea(custodia.fabrica)

    resultado = _reenvolver(
        settings_custodia, monkeypatch, admin_custodia, manifiesto_bueno(tmp_path)
    )

    assert resultado.exit_code == 2, resultado.output
    assert SIN_FIRMA_DEL_BUS in resultado.output
    assert await instantanea(custodia.fabrica) == antes
    assert await todos_los_jobs(custodia.fabrica) == 0


async def test_con_proveedor_local_no_exige_la_instantanea_de_openbao(
    settings_custodia: Settings,
    custodia: Entorno,
    admin_custodia: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _con_kem(custodia)
    await con_verify(custodia, admin_custodia)

    resultado = _reenvolver(
        settings_custodia,
        monkeypatch,
        admin_custodia,
        manifiesto_bueno(tmp_path, snapshot=False),
    )

    assert resultado.exit_code == 0, resultado.output


async def test_con_filas_en_openbao_si_exige_la_instantanea(
    settings_custodia: Settings,
    custodia: Entorno,
    admin_custodia: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await migrar_a_mano(custodia)
    await _con_kem(custodia)
    await con_verify(custodia, admin_custodia)
    antes = await instantanea(custodia.fabrica)

    resultado = _reenvolver(
        settings_custodia,
        monkeypatch,
        admin_custodia,
        manifiesto_bueno(tmp_path, snapshot=False),
    )

    assert resultado.exit_code == 2, resultado.output
    assert SIN_MANIFIESTO in resultado.output
    assert await instantanea(custodia.fabrica) == antes


# Reanudar, tandas, fallos y concurrencia -------------------------------------------------------


async def test_max_keys_sale_1_interrumpido_y_repetir_reanuda_el_mismo_job(
    settings_custodia: Settings,
    custodia: Entorno,
    admin_custodia: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _con_kem(custodia)
    await con_verify(custodia, admin_custodia)
    manifiesto = manifiesto_bueno(tmp_path)
    total = len(await llaves_envueltas(custodia.fabrica))

    tanda = _reenvolver(
        settings_custodia, monkeypatch, admin_custodia, manifiesto, "--max-keys", "3"
    )

    assert tanda.exit_code == 1, tanda.output
    assert "interrumpido" in tanda.output and "repita el comando" in tanda.output
    assert "rewrap-keys: hecho=3/" in tanda.output
    (job,) = await jobs_de(custodia.fabrica, "rewrap_dek")
    assert (job.status, job.done, job.error) == ("failed", 3, "interrupted")
    assert (await _algoritmos(custodia)).count(KEM) == 3

    resto = _reenvolver(settings_custodia, monkeypatch, admin_custodia, manifiesto)

    assert resto.exit_code == 0, resto.output
    assert f"rewrap-keys: hecho={total}/{total}" in resto.output
    (mismo,) = await jobs_de(custodia.fabrica, "rewrap_dek")
    assert (mismo.id, mismo.status) == (job.id, "done")


@pytest.mark.parametrize("valor", ["0", "-1"])
async def test_max_keys_debe_ser_positivo(
    settings_custodia: Settings,
    custodia: Entorno,
    admin_custodia: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    valor: str,
) -> None:
    await _con_kem(custodia)

    resultado = _reenvolver(
        settings_custodia,
        monkeypatch,
        admin_custodia,
        manifiesto_bueno(tmp_path),
        "--max-keys",
        valor,
    )

    assert resultado.exit_code == 2, resultado.output
    assert await todos_los_jobs(custodia.fabrica) == 0


async def test_un_fallo_a_mitad_sale_1_sin_texto_del_proveedor_y_reanuda(
    settings_custodia: Settings,
    custodia: Entorno,
    admin_custodia: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.core.crypto.errors import CryptoError

    await _con_kem(custodia)
    await con_verify(custodia, admin_custodia)
    manifiesto = manifiesto_bueno(tmp_path)
    original = migration_mod._una_llave
    llamadas = {"n": 0}

    async def con_fallo(*args: Any, **kwargs: Any) -> bool:
        llamadas["n"] += 1
        if llamadas["n"] == 3:
            raise CryptoError("unavailable", "boom-secreto-del-proveedor")
        return await original(*args, **kwargs)

    monkeypatch.setattr(migration_mod, "_una_llave", con_fallo)

    primera = _reenvolver(settings_custodia, monkeypatch, admin_custodia, manifiesto)

    assert primera.exit_code == 1, primera.output
    assert "repita el comando" in primera.output and "boom-secreto" not in primera.output
    (job,) = await jobs_de(custodia.fabrica, "rewrap_dek")
    assert (job.status, job.done) == ("failed", 2)

    monkeypatch.setattr(migration_mod, "_una_llave", original)
    segunda = _reenvolver(settings_custodia, monkeypatch, admin_custodia, manifiesto)

    assert segunda.exit_code == 0, segunda.output
    assert set(await _algoritmos(custodia)) == {KEM}


async def test_una_base_ocupada_sale_1(
    settings_custodia: Settings,
    custodia: Entorno,
    admin_custodia: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _con_kem(custodia)
    await con_verify(custodia, admin_custodia)
    monkeypatch.setattr(migration_mod, "_una_llave", base_ocupada)

    resultado = _reenvolver(
        settings_custodia, monkeypatch, admin_custodia, manifiesto_bueno(tmp_path)
    )

    assert resultado.exit_code == 1, resultado.output
    assert BASE_OCUPADA in resultado.output


async def test_con_rotate_kek_a_la_vez_sale_2_y_no_toca_nada(
    settings_custodia: Settings,
    custodia: Entorno,
    admin_custodia: Any,
    candado_kek_tomado: None,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`rotate-kek` y `rewrap-keys` toman el mismo candado `apex:rotate:kek`."""
    await _con_kem(custodia)
    await con_verify(custodia, admin_custodia)
    antes = await instantanea(custodia.fabrica)

    resultado = _reenvolver(
        settings_custodia, monkeypatch, admin_custodia, manifiesto_bueno(tmp_path)
    )

    assert resultado.exit_code == 2, resultado.output
    assert OTRA_OPERACION in resultado.output
    assert await instantanea(custodia.fabrica) == antes
    assert await jobs_de(custodia.fabrica, "rewrap_dek") == []


async def test_con_un_job_rewrap_de_rotate_kek_abierto_sale_2(
    settings_custodia: Settings,
    custodia: Entorno,
    admin_custodia: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.core.context import SYSTEM_USER_ID
    from app.core.crypto.models import CryptoJob

    await _con_kem(custodia)
    await con_verify(custodia, admin_custodia)
    async with custodia.fabrica() as sesion, sesion.begin():
        sesion.add(
            CryptoJob(kind="rewrap", status="running", total=5, done=1, created_by=SYSTEM_USER_ID)
        )

    resultado = _reenvolver(
        settings_custodia, monkeypatch, admin_custodia, manifiesto_bueno(tmp_path)
    )

    assert resultado.exit_code == 2, resultado.output
    assert OTRA_OPERACION in resultado.output


# --dry-run y --status --------------------------------------------------------------------------


async def test_dry_run_imprime_el_plan_y_no_escribe_ni_exige_custodia(
    settings_custodia: Settings,
    custodia: Entorno,
    admin_custodia: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _con_kem(custodia)
    total = len(await llaves_envueltas(custodia.fabrica))
    antes = await instantanea(custodia.fabrica)

    resultado = _reenvolver(
        settings_custodia,
        monkeypatch,
        admin_custodia,
        tmp_path / "no" / "latest.json",
        "--dry-run",
        entrada="",
    )

    assert resultado.exit_code == 0, resultado.output
    assert f"rewrap-keys: total={total}" in resultado.output
    assert "dry-run: no se escribió nada" in resultado.output
    assert await instantanea(custodia.fabrica) == antes
    assert await todos_los_jobs(custodia.fabrica) == 0


async def test_status_cuenta_por_algoritmo_y_muestra_el_ultimo_job_sin_escribir(
    settings_custodia: Settings,
    custodia: Entorno,
    admin_custodia: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _con_kem(custodia)
    await con_verify(custodia, admin_custodia)
    total = len(await llaves_envueltas(custodia.fabrica))

    vacio = ejecutar(
        settings_custodia,
        monkeypatch,
        "rewrap-keys",
        "--to",
        KEM,
        "--as",
        admin_custodia.email,
        "--status",
    )
    assert vacio.exit_code == 0, vacio.output
    assert f"rewrap-keys: A256GCMKW={total + 1}" in vacio.output  # + la semilla de la kem
    assert "rewrap-keys: ultimo_job=ninguno" in vacio.output
    assert await todos_los_jobs(custodia.fabrica) == 0

    hecho = _reenvolver(settings_custodia, monkeypatch, admin_custodia, manifiesto_bueno(tmp_path))
    assert hecho.exit_code == 0, hecho.output
    lleno = ejecutar(
        settings_custodia,
        monkeypatch,
        "rewrap-keys",
        "--to",
        KEM,
        "--as",
        admin_custodia.email,
        "--status",
    )

    assert lleno.exit_code == 0, lleno.output
    assert f"rewrap-keys: {KEM}={total}" in lleno.output
    assert f"rewrap-keys: ultimo_job=done {total}/{total}" in lleno.output
    assert "apxk1" not in lleno.output


async def test_la_kem_activa_no_es_una_dek_y_sigue_intacta(
    settings_custodia: Settings,
    custodia: Entorno,
    admin_custodia: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    kem_id = await _con_kem(custodia)
    await con_verify(custodia, admin_custodia)
    async with custodia.fabrica() as sesion:
        antes = await sesion.get(CryptoKey, kem_id)
        assert antes is not None
        material = bytes(antes.wrapped_material)

    resultado = _reenvolver(
        settings_custodia, monkeypatch, admin_custodia, manifiesto_bueno(tmp_path)
    )

    assert resultado.exit_code == 0, resultado.output
    async with custodia.fabrica() as sesion:
        despues = await sesion.get(CryptoKey, kem_id)
        assert despues is not None
        assert bytes(despues.wrapped_material) == material and despues.wrap_algorithm == "A256GCMKW"


async def test_con_la_comprobacion_real_un_manifiesto_sin_fila_de_firma_se_rechaza(
    settings_custodia: Settings,
    custodia: Entorno,
    admin_custodia: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Sin parchar `check_manifest`: no hay fila en `crypto.backup_signatures` para ese digest."""
    from app.core import backup_sign

    monkeypatch.setattr(manifest_mod, "check_manifest", backup_sign.check_manifest)
    await _con_kem(custodia)
    await con_verify(custodia, admin_custodia)
    antes = await instantanea(custodia.fabrica)

    resultado = _reenvolver(
        settings_custodia, monkeypatch, admin_custodia, manifiesto_bueno(tmp_path)
    )

    assert resultado.exit_code == 2, resultado.output
    assert SIN_FIRMA_DEL_BUS in resultado.output
    assert await instantanea(custodia.fabrica) == antes


async def test_la_firma_del_bus_se_comprueba_con_el_admin_como_actor(
    settings_custodia: Settings,
    custodia: Entorno,
    admin_custodia: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """S10-D113: `check_manifest` verifica con el bus y deja una fila `verify` en `crypto_ops`, que
    exige actor al confirmar. Sin el actor en el contexto, el commit fallaba con
    `MissingActorError`, salida 1 y ningún job (V3, prod-smoke)."""
    from app.core.context import current_actor

    await _con_kem(custodia)
    await con_verify(custodia, admin_custodia)
    actores: list[UUID | None] = []

    async def valida_con_actor(*_args: Any, **_kwargs: Any) -> str:
        actores.append(current_actor.get())
        return "valid"

    monkeypatch.setattr(manifest_mod, "check_manifest", valida_con_actor)

    resultado = _reenvolver(
        settings_custodia, monkeypatch, admin_custodia, manifiesto_bueno(tmp_path)
    )

    assert resultado.exit_code == 0, resultado.output
    assert actores == [admin_custodia.id]


@pytest.mark.parametrize(
    ("codigo", "texto"),
    [
        ("kem_missing", "no hay una fila kem activa"),
        ("kem_missing_y_mas", "kem_missing_y_mas"),  # PY-L3: no es un reemplazo de subcadena
        ("xkem_missing", "xkem_missing"),
        ("unwrap_failed", "unwrap_failed"),
    ],
)
def test_el_texto_del_error_sale_de_un_mapa_explicito_de_codigos(codigo: str, texto: str) -> None:
    from app.core.crypto.rewrap import error_text

    assert error_text(codigo) == texto
