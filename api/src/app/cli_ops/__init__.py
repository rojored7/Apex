"""Comandos de la capa de aplicación del CLI, un archivo por familia (S4B-D28).

Solo `cli.py` importa este paquete (S4B-D76); cada archivo importa a lo sumo `app.cli_base`
(y, para B1, su paquete de aplicación: `seed` o `imports`). `register_ops(app)` registra en el
`Typer` los comandos que nacen aquí: `import-members` desde B1 y, desde B3a, `export-kek`,
`verify-kek-backup` y `restore-kek`; desde B3b, `rotate-key` y `retire-key`.
"""

from __future__ import annotations

import typer

from app.cli_ops import (
    attachments_check,
    backup_signature,
    backup_verify,
    cbom,
    derive_records,
    generate_sessions,
    import_members,
    kek,
    migrate_provider,
    notify,
    push_interval,
    retire_key,
    retire_local_kek,
    rewrap_keys,
    rotate_kek,
    rotate_key,
    seed_benchmarks,
    seed_notifications,
    sign_audit,
    vapid_keys,
)


def register_ops(app: typer.Typer) -> None:
    """Registra los comandos de `cli_ops/` en `app`."""
    import_members.register(app)
    kek.register(app)
    rotate_key.register(app)
    retire_key.register(app)
    migrate_provider.register(app)  # S5-B2
    rotate_kek.register(app)  # S5-B2 (con --trim)
    retire_local_kek.register(app)  # S5-B2
    seed_notifications.register(app)  # S5-B6
    notify.register(app)  # S5-B7 (provisional: --generate-only)
    sign_audit.register(app)  # S6-A2
    attachments_check.register(app)  # S6-C1
    generate_sessions.register(app)  # S7-B1 (S7-D10)
    seed_benchmarks.register(app)  # S8-A2 (US-166, S8-D6)
    derive_records.register(app)  # S9-B6 (S9-D21)
    vapid_keys.register(app)  # S10-D6 (US-194, M-7)
    push_interval.register(app)  # S10-D7 (US-194, S10-D4)
    cbom.register(app)  # S10-Q1 (US-197, S10-D57)
    backup_signature.register(app)  # S10-G3 (US-196, S10-D56)
    backup_verify.register(app)  # S10-G3
    rewrap_keys.register(app)  # S10-R1 (US-199, S10-D54)
