"""Fachada del service de auth (revisión Python H1: el antiguo `service.py` de 1257 líneas se
partió en archivos privados del módulo).

Otros módulos (`audit`, el CLI) y las rutas solo importan este archivo (regla de módulos 2):
reexporta lo público de
- `events.py`: `UserCreated`, `LoginAttempted`, `SessionsRevoked`, `UserLocked`,
  `PasswordChanged` (los escucha `audit.service`);
- `sessions.py`: `login`, `refresh`, `logout`, `load_active_principal`, `configure_sleeper`,
  `LoginResult`, `RefreshResult` y los buckets del límite por cuenta;
- `users.py`: seed, "Mi cuenta" y ciclo de vida del usuario; `user_reads.py`: lecturas para otros
  módulos (S4A-B4: `user_names_for`, `user_refs_for`, `search_user_ids`; S10-D74);
- `links.py`: `reset`, `forgot`, `issue_link` y `resend_link`;
- `rules.py`: `normalize_login_email`, `is_active_admin` y `user_status`.

Al importarse registra `load_active_principal` como el `PrincipalLoader` de `core.security`
(US-034): es el único punto de registro y `main.load_module_services` lo importa al arrancar.
"""

from __future__ import annotations

from app.core.security import register_principal_loader
from app.modules.auth.events import (
    KioskEntered,
    KioskExited,
    KioskExitFailed,
    LoginAttempted,
    PasswordChanged,
    SessionsRevoked,
    UserCreated,
    UserLocked,
)
from app.modules.auth.kiosk import (
    enter_kiosk,
    exit_kiosk,
    kiosk_path_of,
    set_kiosk_session_info,
)
from app.modules.auth.links import (
    FORGOT_ACCOUNT_BUCKET,
    FORGOT_ACCOUNT_LIMIT,
    FORGOT_ACCOUNT_WINDOW_S,
    forgot,
    forgot_deliver,
    issue_link,
    resend_link,
    reset,
)
from app.modules.auth.member_port import (
    MemberLogin,
    MemberPort,
    MemberPortNotRegistered,
    current_member_port,
    member_port,
    set_member_port,
)
from app.modules.auth.portal_accounts import create_portal_account, portal_account_status
from app.modules.auth.rules import is_active_admin, normalize_login_email, user_status
from app.modules.auth.sessions import (
    ACCOUNT_BUCKET,
    ACCOUNT_GLOBAL_BUCKET,
    LoginResult,
    RefreshResult,
    configure_sleeper,
    load_active_principal,
    login,
    logout,
    refresh,
    revoke_sessions_for_member,
)
from app.modules.auth.user_reads import (
    account_id_by_login_email,
    ids_by_email,
    names_for,
    search_user_ids,
    user_names_for,
    user_refs_for,
)
from app.modules.auth.users import (
    CHANGE_PASSWORD_USER_LIMIT,
    SeedResult,
    active_admin_id_by_email,
    active_user_id_by_email,
    change_password,
    change_password_new_session,
    create_user,
    delete_user,
    get_user,
    is_active_staff,
    list_users,
    lock,
    me,
    revoke_sessions,
    seed_admin,
    unlock,
    update_user,
    validate_password_policy,
    validate_user_role,
)

register_principal_loader(load_active_principal)

__all__ = [
    "ACCOUNT_BUCKET",
    "ACCOUNT_GLOBAL_BUCKET",
    "CHANGE_PASSWORD_USER_LIMIT",
    "FORGOT_ACCOUNT_BUCKET",
    "FORGOT_ACCOUNT_LIMIT",
    "FORGOT_ACCOUNT_WINDOW_S",
    "KioskEntered",
    "KioskExitFailed",
    "KioskExited",
    "LoginAttempted",
    "LoginResult",
    "MemberLogin",
    "MemberPort",
    "MemberPortNotRegistered",
    "PasswordChanged",
    "RefreshResult",
    "SeedResult",
    "SessionsRevoked",
    "UserCreated",
    "UserLocked",
    "account_id_by_login_email",
    "active_admin_id_by_email",
    "active_user_id_by_email",
    "change_password",
    "change_password_new_session",
    "configure_sleeper",
    "create_portal_account",
    "create_user",
    "current_member_port",
    "delete_user",
    "enter_kiosk",
    "exit_kiosk",
    "forgot",
    "forgot_deliver",
    "get_user",
    "ids_by_email",
    "is_active_admin",
    "is_active_staff",
    "issue_link",
    "kiosk_path_of",
    "list_users",
    "load_active_principal",
    "lock",
    "login",
    "logout",
    "me",
    "member_port",
    "names_for",
    "normalize_login_email",
    "portal_account_status",
    "refresh",
    "resend_link",
    "reset",
    "revoke_sessions",
    "revoke_sessions_for_member",
    "search_user_ids",
    "seed_admin",
    "set_kiosk_session_info",
    "set_member_port",
    "unlock",
    "update_user",
    "user_names_for",
    "user_refs_for",
    "user_status",
    "validate_password_policy",
    "validate_user_role",
]
