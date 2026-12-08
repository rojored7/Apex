"""Las migraciones corren con `lock_timeout` de 5 s (V7, DB-M4; S10-D106).

`0045` a `0053` hacían `ALTER` sin límite de espera de candado; `0054` a `0057` ponen su propio
`SET LOCAL lock_timeout`. `env.py` lo fija en la conexión para TODAS (las aplicadas no se editan).
Se prueba con un proceso real de alembic sobre una base vacía y desechable y una revisión de
sonda que lee `current_setting('lock_timeout')` y lo devuelve en el error.
"""

from __future__ import annotations

import asyncio
import shutil
import subprocess
import sys
from pathlib import Path

import asyncpg

from app.core.db import MIGRATION_LOCK_TIMEOUT_S

API_ROOT = Path(__file__).resolve().parents[2]
BASE_SONDA = "apex_locktimeout_test"
REVISION_SONDA = '''"""sonda"""
from alembic import op
import sqlalchemy as sa

revision = "9999_probe"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    valor = op.get_bind().execute(sa.text("SELECT current_setting('lock_timeout')")).scalar_one()
    raise RuntimeError(f"SONDA lock_timeout={valor}")


def downgrade() -> None:
    pass
'''


def _admin_dsn(url: str) -> str:
    return url.replace("postgresql+asyncpg://", "postgresql://", 1).rsplit("/", 1)[0] + "/postgres"


async def _crear_o_borrar(url: str, *, crear: bool) -> None:
    conexion = await asyncpg.connect(_admin_dsn(url))
    try:
        await conexion.execute(f"DROP DATABASE IF EXISTS {BASE_SONDA}")
        if crear:
            await conexion.execute(f"CREATE DATABASE {BASE_SONDA}")
    finally:
        await conexion.close()


def test_el_limite_es_de_5_segundos() -> None:
    assert MIGRATION_LOCK_TIMEOUT_S == 5


def test_env_py_fija_lock_timeout_en_la_conexion_de_la_migracion(
    migrated_database: str, tmp_path: Path
) -> None:
    carpeta = tmp_path / "sonda"
    (carpeta / "versions").mkdir(parents=True)
    shutil.copy(API_ROOT / "migrations" / "env.py", carpeta / "env.py")
    (carpeta / "versions" / "9999_probe.py").write_text(REVISION_SONDA, encoding="utf-8")
    ini = tmp_path / "alembic.ini"
    original = (API_ROOT / "alembic.ini").read_text(encoding="utf-8")
    ini.write_text(
        original.replace(
            "script_location = migrations", f"script_location = {carpeta.as_posix()}"
        ).replace("prepend_sys_path = src", f"prepend_sys_path = {(API_ROOT / 'src').as_posix()}"),
        encoding="utf-8",
    )
    asyncio.run(_crear_o_borrar(migrated_database, crear=True))
    try:
        url = migrated_database.rsplit("/", 1)[0] + f"/{BASE_SONDA}"
        proceso = subprocess.run(  # noqa: S603
            [
                sys.executable,
                "-m",
                "alembic",
                "-c",
                str(ini),
                "-x",
                f"url={url}",
                "upgrade",
                "head",
            ],
            cwd=API_ROOT,
            capture_output=True,
            text=True,
            timeout=90,
        )
    finally:
        asyncio.run(_crear_o_borrar(migrated_database, crear=False))
    assert proceso.returncode != 0
    assert "SONDA lock_timeout=5s" in proceso.stdout + proceso.stderr
