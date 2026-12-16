"""One-time, explicit bootstrap for the first QR-Sklad administrator.

Requires QR_SKLAD_BOOTSTRAP_CONFIRM=CREATE_FIRST_ADMIN and no existing admin.
Never creates a default account or prints/stores the plaintext password.
"""
from __future__ import annotations

import os
import sys

import psycopg

from .api import _password_hash


def main() -> None:
    dsn = os.environ.get("QR_SKLAD_DSN")
    login = os.environ.get("QR_SKLAD_BOOTSTRAP_LOGIN")
    display_name = os.environ.get("QR_SKLAD_BOOTSTRAP_DISPLAY_NAME")
    password = os.environ.get("QR_SKLAD_BOOTSTRAP_PASSWORD")
    if os.environ.get("QR_SKLAD_BOOTSTRAP_CONFIRM") != "CREATE_FIRST_ADMIN":
        sys.exit("Refusing bootstrap: set QR_SKLAD_BOOTSTRAP_CONFIRM=CREATE_FIRST_ADMIN explicitly.")
    if not all((dsn, login, display_name, password)):
        sys.exit("QR_SKLAD_DSN, QR_SKLAD_BOOTSTRAP_LOGIN, DISPLAY_NAME and PASSWORD are required.")
    if len(login) > 128 or not login.strip() or len(display_name) > 200 or not display_name.strip():
        sys.exit("Invalid login/display name.")
    password_hash = _password_hash(password)
    with psycopg.connect(dsn) as conn:
        conn.execute("SELECT pg_advisory_xact_lock(hashtext('qr_sklad:first_admin_bootstrap'))")
        admin = conn.execute(
            """SELECT 1 FROM qr_sklad.user_roles ur
               JOIN qr_sklad.roles r ON r.id=ur.role_id
               WHERE r.role_key='admin' LIMIT 1""").fetchone()
        if admin:
            sys.exit("An administrator already exists; bootstrap is permanently disabled.")
        user_id = conn.execute(
            """INSERT INTO qr_sklad.app_users(login,display_name,password_hash,is_active)
               VALUES(%s,%s,%s,true) RETURNING id""",
            (login.strip(), display_name.strip(), password_hash)).fetchone()[0]
        conn.execute(
            """INSERT INTO qr_sklad.user_roles(user_id,role_id,granted_by)
               SELECT %s,id,%s FROM qr_sklad.roles WHERE role_key='admin'""",
            (user_id, user_id))
        conn.execute(
            """INSERT INTO qr_sklad.security_audit(actor_user_id,action,details)
               VALUES(%s,'admin.bootstrap_completed',jsonb_build_object('login',%s))""",
            (user_id, login.strip()))
    print(f"Initial administrator created: {user_id}")
    print("Unset QR_SKLAD_BOOTSTRAP_PASSWORD and QR_SKLAD_BOOTSTRAP_CONFIRM now.")


if __name__ == "__main__":
    main()
