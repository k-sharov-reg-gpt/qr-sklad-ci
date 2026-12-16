"""Small dependency-light WSGI HTTP API for QR-Sklad.

Run behind a TLS-terminating reverse proxy. Authentication context is resolved
from a hashed opaque bearer token; clients cannot choose actor, role or scope.
"""
from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import os
import secrets
import time
import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from http import HTTPStatus
from typing import Any, Callable, Iterable
from urllib.parse import parse_qs

import psycopg

from .commands import (
    CommandValidationError, cancel_draft_transfer, close_custody, count_inventory_line, create_custody,
    create_draft_transfer, dispatch_transfer, extend_custody, fulfil_reservation, issue_to_workshop,
    post_inventory_session, mark_custody_overdue, receive_stock, receive_transfer, release_reservation,
    reserve_stock, reserve_stock_operation, review_inventory_session, return_custody_line, return_from_workshop,
    reverse_transfer_line, start_inventory_session, receive_stock_operation,
)
from .runtime import IdempotencyInProgress, execute_idempotent
from .reconciliation import run_reconciliation, run_location_reconciliation
from .planning import calculate_project_demand
from qr_sklad_integrations.moysklad import WebhookVerificationError, verify_moysklad_gateway_webhook

MAX_BODY_BYTES = 1_048_576
SESSION_HOURS = 12
LOGIN_WINDOW_SECONDS = 900
LOGIN_MAX_FAILURES = 8
_DUMMY_SALT = b"qr-sklad-dummy-salt"


def _password_hash(password: str, *, salt: bytes | None = None) -> str:
    if not isinstance(password, str) or len(password) < 12 or len(password) > 1024:
        raise ValueError("password must contain 12..1024 characters")
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1, dklen=32)
    return "scrypt$16384$8$1$" + salt.hex() + "$" + digest.hex()


def _verify_password(password: str, encoded: str | None) -> bool:
    if not isinstance(password, str):
        password = ""
    try:
        algorithm, n, r, p, salt_hex, digest_hex = (encoded or "").split("$")
        if algorithm != "scrypt" or (int(n), int(r), int(p)) != (16384, 8, 1):
            raise ValueError("unsupported password hash")
        salt, expected = bytes.fromhex(salt_hex), bytes.fromhex(digest_hex)
    except (ValueError, TypeError):
        # Spend a comparable amount of CPU for unknown users / legacy null hashes.
        actual = hashlib.scrypt(password.encode("utf-8"), salt=_DUMMY_SALT,
                                n=2**14, r=8, p=1, dklen=32)
        hmac.compare_digest(actual, bytes(32))
        return False
    actual = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1, dklen=len(expected))
    return hmac.compare_digest(actual, expected)


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("ascii")).hexdigest()


def _source_ip(environ: dict[str, Any]) -> str | None:
    raw = environ.get("REMOTE_ADDR")
    try:
        return str(ipaddress.ip_address(raw)) if raw else None
    except ValueError:
        return None


def _json_default(value: Any) -> Any:
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, (uuid.UUID, datetime, date)):
        return value.isoformat() if isinstance(value, (datetime, date)) else str(value)
    raise TypeError(type(value).__name__)


class APIError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


class QRSkaldAPI:
    def __init__(self, connect: Callable[..., Any]):
        self.connect = connect

    def _audit_security(self, conn: Any, action: str, *, user_id: uuid.UUID | None,
                        login_hash: str | None, source_ip: str | None, details: dict[str, Any]) -> None:
        conn.execute(
            """INSERT INTO qr_sklad.security_audit(actor_user_id,action,login_key_hash,source_ip,details)
               VALUES (%s,%s,%s,%s::inet,%s::jsonb)""",
            (user_id, action, login_hash, source_ip, json.dumps(details)),
        )

    def _login(self, body: dict[str, Any], ip: str | None, user_agent: str | None) -> dict[str, Any]:
        login = body.get("login")
        password = body.get("password")
        if not isinstance(login, str) or not login.strip() or len(login) > 256 or not isinstance(password, str):
            raise APIError(400, "invalid_credentials", "login and password are required")
        normalized = login.strip().casefold()
        login_hash = hashlib.sha256(normalized.encode("utf-8")).hexdigest()
        failure: APIError | None = None
        response: dict[str, Any] | None = None
        with self.connect() as conn:
            conn.execute(
                """INSERT INTO qr_sklad.login_throttles(login_key_hash,window_started_at,failed_attempts)
                   VALUES(%s,now(),0) ON CONFLICT(login_key_hash) DO NOTHING""", (login_hash,))
            throttle = conn.execute(
                "SELECT window_started_at,failed_attempts,locked_until FROM qr_sklad.login_throttles WHERE login_key_hash=%s FOR UPDATE",
                (login_hash,)).fetchone()
            now = datetime.now(timezone.utc)
            if throttle[2] is not None and throttle[2] > now:
                self._audit_security(conn, "auth.login_throttled", user_id=None, login_hash=login_hash,
                                     source_ip=ip, details={})
                failure = APIError(429, "login_throttled", "too many failed login attempts")
            else:
                window_start, failures = throttle[0], throttle[1]
                if (now - window_start).total_seconds() > LOGIN_WINDOW_SECONDS:
                    failures = 0
                    conn.execute(
                        "UPDATE qr_sklad.login_throttles SET window_started_at=now(),failed_attempts=0,locked_until=NULL WHERE login_key_hash=%s",
                        (login_hash,))
                user = conn.execute(
                    "SELECT id,password_hash,is_active FROM qr_sklad.app_users WHERE lower(login)=lower(%s) FOR SHARE",
                    (login.strip(),)).fetchone()
                valid = _verify_password(password, user[1] if user else None)
                if not user or not user[2] or not valid:
                    failures += 1
                    locked_until = now + timedelta(seconds=LOGIN_WINDOW_SECONDS) if failures >= LOGIN_MAX_FAILURES else None
                    conn.execute(
                        """UPDATE qr_sklad.login_throttles SET failed_attempts=%s,
                           locked_until=%s,updated_at=now() WHERE login_key_hash=%s""",
                        (failures, locked_until, login_hash))
                    self._audit_security(conn, "auth.login_failed", user_id=None, login_hash=login_hash,
                                         source_ip=ip, details={"locked": locked_until is not None})
                    failure = APIError(401, "invalid_credentials", "invalid login or password")
                else:
                    user_id = user[0]
                    token = secrets.token_urlsafe(32)
                    conn.execute(
                        """INSERT INTO qr_sklad.auth_sessions(user_id,token_hash,expires_at,source_ip,user_agent)
                           VALUES(%s,%s,now()+make_interval(hours => %s),%s::inet,%s)""",
                        (user_id, _token_hash(token), SESSION_HOURS, ip, (user_agent or "")[:512]))
                    conn.execute(
                        "UPDATE qr_sklad.login_throttles SET failed_attempts=0,locked_until=NULL,updated_at=now() WHERE login_key_hash=%s",
                        (login_hash,))
                    self._audit_security(conn, "auth.login_succeeded", user_id=user_id, login_hash=login_hash,
                                         source_ip=ip, details={})
                    response = {"access_token": token, "token_type": "Bearer",
                                "expires_in": SESSION_HOURS * 3600, "user_id": str(user_id)}
        # Raise only after commit: failed-attempt counters and audit rows must persist.
        if failure is not None:
            raise failure
        assert response is not None
        return response

    def _auth(self, environ: dict[str, Any], ip: str | None) -> dict[str, Any]:
        header = environ.get("HTTP_AUTHORIZATION", "")
        if not isinstance(header, str) or not header.startswith("Bearer "):
            raise APIError(401, "unauthorized", "bearer token required")
        token = header[7:].strip()
        if len(token) < 32 or len(token) > 256:
            raise APIError(401, "unauthorized", "invalid bearer token")
        with self.connect() as conn:
            row = conn.execute(
                """SELECT s.id,u.id,u.login,u.display_name
                   FROM qr_sklad.auth_sessions s JOIN qr_sklad.app_users u ON u.id=s.user_id
                   WHERE s.token_hash=%s AND s.revoked_at IS NULL AND s.expires_at>now() AND u.is_active
                   FOR UPDATE OF s""", (_token_hash(token),)).fetchone()
            if not row:
                raise APIError(401, "unauthorized", "session is invalid or expired")
            conn.execute("UPDATE qr_sklad.auth_sessions SET last_seen_at=now() WHERE id=%s", (row[0],))
            permissions = conn.execute(
                """WITH grants AS (
                     SELECT p.permission_key FROM qr_sklad.user_roles ur
                     JOIN qr_sklad.role_permissions rp ON rp.role_id=ur.role_id
                     JOIN qr_sklad.permissions p ON p.id=rp.permission_id WHERE ur.user_id=%s
                     UNION
                     SELECT pp.permission_key FROM qr_sklad.user_position_assignments up
                     JOIN qr_sklad.job_positions jp ON jp.position_key=up.position_key AND jp.is_active
                     JOIN qr_sklad.position_permissions pp ON pp.position_key=up.position_key
                     WHERE up.user_id=%s AND up.ended_at IS NULL
                     UNION
                     SELECT fgp.permission_key FROM qr_sklad.user_functional_groups ufg
                     JOIN qr_sklad.functional_groups fg ON fg.group_key=ufg.group_key AND fg.is_active
                     JOIN qr_sklad.functional_group_permissions fgp ON fgp.group_key=ufg.group_key
                     WHERE ufg.user_id=%s AND ufg.revoked_at IS NULL
                     UNION
                     SELECT uo.permission_key FROM qr_sklad.user_permission_overrides uo
                     WHERE uo.user_id=%s AND uo.revoked_at IS NULL AND uo.effect='grant'
                   ), denied AS (
                     SELECT permission_key FROM qr_sklad.user_permission_overrides
                     WHERE user_id=%s AND revoked_at IS NULL AND effect='deny'
                   )
                   SELECT permission_key FROM grants
                   WHERE permission_key NOT IN (SELECT permission_key FROM denied)
                   ORDER BY permission_key""",
                (row[1], row[1], row[1], row[1], row[1])).fetchall()
            roles = conn.execute(
                """SELECT r.role_key FROM qr_sklad.user_roles ur JOIN qr_sklad.roles r ON r.id=ur.role_id
                   WHERE ur.user_id=%s ORDER BY r.role_key""", (row[1],)).fetchall()
            return {"session_id": row[0], "user_id": row[1], "login": row[2],
                    "display_name": row[3], "permissions": {x[0] for x in permissions},
                    "roles": [x[0] for x in roles]}

    def _create_user(self, auth: dict[str, Any], body: dict[str, Any], ip: str | None) -> dict[str, Any]:
        login, display_name, password = body.get("login"), body.get("display_name"), body.get("password")
        roles = body.get("roles", [])
        if not isinstance(login, str) or not login.strip() or len(login) > 128:
            raise APIError(422, "invalid_login", "login must contain 1..128 characters")
        if not isinstance(display_name, str) or not display_name.strip() or len(display_name) > 200:
            raise APIError(422, "invalid_display_name", "display_name must contain 1..200 characters")
        if not isinstance(roles, list) or not roles or not all(isinstance(x, str) for x in roles):
            raise APIError(422, "invalid_roles", "roles must be a non-empty array of role keys")
        password_hash = _password_hash(password)
        with self.connect() as conn:
            user_id = conn.execute(
                """INSERT INTO qr_sklad.app_users(login,display_name,password_hash,is_active)
                   VALUES(%s,%s,%s,true) RETURNING id""",
                (login.strip(), display_name.strip(), password_hash)).fetchone()[0]
            found = conn.execute("SELECT role_key,id FROM qr_sklad.roles WHERE role_key=ANY(%s)", (roles,)).fetchall()
            if len(found) != len(set(roles)):
                raise APIError(422, "unknown_role", "one or more role keys do not exist")
            for role_key, role_id in found:
                conn.execute("INSERT INTO qr_sklad.user_roles(user_id,role_id,granted_by) VALUES(%s,%s,%s)",
                             (user_id, role_id, auth["user_id"]))
            self._audit_security(conn, "admin.user_created", user_id=auth["user_id"],
                                 login_hash=hashlib.sha256(login.strip().casefold().encode()).hexdigest(),
                                 source_ip=ip, details={"target_user_id": str(user_id), "roles": sorted(set(roles))})
        return {"user_id": str(user_id), "login": login.strip(), "roles": sorted(set(roles))}

    def _deactivate_user(self, auth: dict[str, Any], target_id: uuid.UUID, ip: str | None) -> dict[str, Any]:
        if target_id == auth["user_id"]:
            raise APIError(409, "self_deactivation", "cannot deactivate the current administrator session")
        with self.connect() as conn:
            conn.execute("SELECT pg_advisory_xact_lock(hashtext('qr_sklad:admin_role_change'))")
            target = conn.execute(
                "SELECT id,is_active FROM qr_sklad.app_users WHERE id=%s FOR UPDATE",
                (target_id,)).fetchone()
            if not target:
                raise APIError(404, "user_not_found", "user not found")
            is_admin = conn.execute(
                """SELECT 1 FROM qr_sklad.user_roles ur JOIN qr_sklad.roles r ON r.id=ur.role_id
                   WHERE ur.user_id=%s AND r.role_key='admin'""", (target_id,)).fetchone()
            if is_admin:
                count = conn.execute(
                    """SELECT count(*) FROM qr_sklad.user_roles ur JOIN qr_sklad.roles r ON r.id=ur.role_id
                       JOIN qr_sklad.app_users u ON u.id=ur.user_id
                       WHERE r.role_key='admin' AND u.is_active""").fetchone()[0]
                if count <= 1:
                    raise APIError(409, "last_admin", "cannot deactivate the last active administrator")
            conn.execute("UPDATE qr_sklad.app_users SET is_active=false WHERE id=%s", (target_id,))
            revoked = conn.execute("SELECT qr_sklad.revoke_user_sessions(%s,%s)",
                                   (target_id, auth["user_id"])).fetchone()[0]
            self._audit_security(conn, "admin.user_deactivated", user_id=auth["user_id"],
                                 login_hash=None, source_ip=ip,
                                 details={"target_user_id":str(target_id),"revoked_sessions":revoked})
        return {"user_id":str(target_id),"active":False,"revoked_sessions":revoked}

    def _set_user_roles(self, auth: dict[str, Any], target_id: uuid.UUID,
                        body: dict[str, Any], ip: str | None) -> dict[str, Any]:
        roles = body.get("roles")
        if not isinstance(roles, list) or not roles or not all(isinstance(x, str) for x in roles):
            raise APIError(422, "invalid_roles", "roles must be a non-empty array of role keys")
        roles = sorted(set(roles))
        with self.connect() as conn:
            conn.execute("SELECT pg_advisory_xact_lock(hashtext('qr_sklad:admin_role_change'))")
            target = conn.execute("SELECT id FROM qr_sklad.app_users WHERE id=%s FOR UPDATE", (target_id,)).fetchone()
            if not target:
                raise APIError(404, "user_not_found", "user not found")
            found = conn.execute("SELECT role_key,id FROM qr_sklad.roles WHERE role_key=ANY(%s)", (roles,)).fetchall()
            if len(found) != len(roles):
                raise APIError(422, "unknown_role", "one or more role keys do not exist")
            old_admin = conn.execute(
                """SELECT 1 FROM qr_sklad.user_roles ur JOIN qr_sklad.roles r ON r.id=ur.role_id
                   WHERE ur.user_id=%s AND r.role_key='admin'""", (target_id,)).fetchone()
            new_admin = "admin" in roles
            if old_admin and not new_admin:
                admin_count = conn.execute(
                    """SELECT count(*) FROM qr_sklad.user_roles ur
                       JOIN qr_sklad.roles r ON r.id=ur.role_id
                       JOIN qr_sklad.app_users u ON u.id=ur.user_id
                       WHERE r.role_key='admin' AND u.is_active""").fetchone()[0]
                if admin_count <= 1:
                    raise APIError(409, "last_admin", "cannot remove the last administrator")
            old_rows = conn.execute(
                """SELECT r.role_key, r.id FROM qr_sklad.user_roles ur
                   JOIN qr_sklad.roles r ON r.id=ur.role_id
                   WHERE ur.user_id=%s ORDER BY r.role_key FOR UPDATE OF ur""", (target_id,)).fetchall()
            old_map = {key: role_id for key, role_id in old_rows}
            new_map = {key: role_id for key, role_id in found}
            removed = sorted(set(old_map) - set(new_map))
            added = sorted(set(new_map) - set(old_map))
            for role_key in removed:
                conn.execute("DELETE FROM qr_sklad.user_roles WHERE user_id=%s AND role_id=%s",
                             (target_id, old_map[role_key]))
                conn.execute("""INSERT INTO qr_sklad.user_role_events
                    (user_id,role_id,action,actor_user_id) VALUES(%s,%s,'revoked',%s)""",
                    (target_id, old_map[role_key], auth["user_id"]))
            for role_key in added:
                conn.execute("INSERT INTO qr_sklad.user_roles(user_id,role_id,granted_by) VALUES(%s,%s,%s)",
                             (target_id, new_map[role_key], auth["user_id"]))
                conn.execute("""INSERT INTO qr_sklad.user_role_events
                    (user_id,role_id,action,actor_user_id) VALUES(%s,%s,'granted',%s)""",
                    (target_id, new_map[role_key], auth["user_id"]))
            self._audit_security(conn, "admin.user_roles_changed", user_id=auth["user_id"],
                                 login_hash=None, source_ip=ip,
                                 details={"target_user_id": str(target_id), "old_roles": sorted(old_map),
                                          "new_roles": roles, "added_roles": added, "removed_roles": removed})
        return {"user_id": str(target_id), "roles": roles,
                "added_roles": added, "removed_roles": removed}

    def _change_user_role(self, auth: dict[str, Any], target_id: uuid.UUID,
                          role_key: str, action: str, ip: str | None) -> dict[str, Any]:
        import re
        if not isinstance(role_key, str) or not re.fullmatch(r"[a-z][a-z0-9_]{1,63}", role_key):
            raise APIError(422, "invalid_role", "role key is invalid")
        if action not in {"grant", "revoke"}:
            raise ValueError("unsupported role action")
        with self.connect() as conn:
            conn.execute("SELECT pg_advisory_xact_lock(hashtext('qr_sklad:admin_role_change'))")
            if not conn.execute("SELECT 1 FROM qr_sklad.app_users WHERE id=%s FOR UPDATE", (target_id,)).fetchone():
                raise APIError(404, "user_not_found", "user not found")
            role = conn.execute("SELECT id FROM qr_sklad.roles WHERE role_key=%s", (role_key,)).fetchone()
            if not role:
                raise APIError(422, "unknown_role", "role does not exist")
            role_id = role[0]
            current = conn.execute(
                """SELECT 1 FROM qr_sklad.user_roles WHERE user_id=%s AND role_id=%s FOR UPDATE""",
                (target_id, role_id)).fetchone()
            if action == "grant" and current:
                return {"user_id":str(target_id), "role":role_key, "changed":False, "action":"already_granted"}
            if action == "revoke" and not current:
                return {"user_id":str(target_id), "role":role_key, "changed":False, "action":"already_absent"}
            if action == "revoke" and role_key == "admin":
                count = conn.execute(
                    """SELECT count(*) FROM qr_sklad.user_roles ur
                       JOIN qr_sklad.roles r ON r.id=ur.role_id
                       JOIN qr_sklad.app_users u ON u.id=ur.user_id
                       WHERE r.role_key='admin' AND u.is_active""").fetchone()[0]
                if count <= 1:
                    raise APIError(409, "last_admin", "cannot remove the last administrator")
                conn.execute("DELETE FROM qr_sklad.user_roles WHERE user_id=%s AND role_id=%s",
                             (target_id, role_id))
                event_action = "revoked"
            elif action == "revoke":
                conn.execute("DELETE FROM qr_sklad.user_roles WHERE user_id=%s AND role_id=%s",
                             (target_id, role_id))
                event_action = "revoked"
            else:
                conn.execute("INSERT INTO qr_sklad.user_roles(user_id,role_id,granted_by) VALUES(%s,%s,%s)",
                             (target_id, role_id, auth["user_id"]))
                event_action = "granted"
            conn.execute("""INSERT INTO qr_sklad.user_role_events
                (user_id,role_id,action,actor_user_id) VALUES(%s,%s,%s,%s)""",
                (target_id, role_id, event_action, auth["user_id"]))
            self._audit_security(conn, "admin.user_role_granted" if action=="grant" else "admin.user_role_revoked",
                user_id=auth["user_id"], login_hash=None, source_ip=ip,
                details={"target_user_id":str(target_id),"role":role_key,"action":event_action})
        return {"user_id":str(target_id), "role":role_key, "changed":True, "action":event_action}

    def _set_user_access(self, auth: dict[str, Any], target_id: uuid.UUID,
                         body: dict[str, Any], ip: str | None) -> dict[str, Any]:
        import re
        position_key = body.get("position_key")
        groups = body.get("functional_group_keys", [])
        overrides = body.get("permission_overrides", [])
        key_pattern = re.compile(r"^[a-z][a-z0-9_]{1,63}$")
        if position_key is not None and (not isinstance(position_key, str) or not key_pattern.fullmatch(position_key)):
            raise APIError(422, "invalid_position", "position_key must be null or a lowercase key")
        if not isinstance(groups, list) or len(groups) > 50 or not all(
                isinstance(x, str) and key_pattern.fullmatch(x) for x in groups):
            raise APIError(422, "invalid_functional_groups", "functional_group_keys must contain valid keys")
        if not isinstance(overrides, list) or len(overrides) > 200:
            raise APIError(422, "invalid_permission_overrides", "permission_overrides must be an array of at most 200 entries")
        normalized = {}
        for item in overrides:
            if not isinstance(item, dict) or not isinstance(item.get("permission_key"), str) or item.get("effect") not in {"grant", "deny"}:
                raise APIError(422, "invalid_permission_overrides", "each override needs permission_key and grant/deny effect")
            key = item["permission_key"]
            if len(key) > 128 or not re.fullmatch(r"^[a-z][a-z0-9_.]{1,127}$", key):
                raise APIError(422, "invalid_permission_overrides", "invalid permission key")
            if key in normalized:
                raise APIError(422, "duplicate_permission_override", "a permission may have only one active override")
            normalized[key] = item["effect"]
        with self.connect() as conn:
            conn.execute("SELECT pg_advisory_xact_lock(hashtext('qr_sklad:admin_role_change'))")
            if not conn.execute("SELECT 1 FROM qr_sklad.app_users WHERE id=%s FOR UPDATE", (target_id,)).fetchone():
                raise APIError(404, "user_not_found", "user not found")
            known = conn.execute("SELECT permission_key FROM qr_sklad.permissions WHERE permission_key=ANY(%s)",
                                 (list(normalized),)).fetchall() if normalized else []
            if len(known) != len(normalized):
                raise APIError(422, "unknown_permission", "one or more permission keys do not exist")
            conn.execute("UPDATE qr_sklad.user_position_assignments SET ended_at=now() WHERE user_id=%s AND ended_at IS NULL",
                         (target_id,))
            if position_key is not None:
                conn.execute("INSERT INTO qr_sklad.job_positions(position_key,display_name) VALUES(%s,%s) ON CONFLICT DO NOTHING",
                             (position_key, position_key.replace("_", " ").title()))
                conn.execute("INSERT INTO qr_sklad.user_position_assignments(user_id,position_key,assigned_by) VALUES(%s,%s,%s)",
                             (target_id, position_key, auth["user_id"]))
            conn.execute("UPDATE qr_sklad.user_functional_groups SET revoked_at=now() WHERE user_id=%s AND revoked_at IS NULL",
                         (target_id,))
            for group_key in sorted(set(groups)):
                conn.execute("INSERT INTO qr_sklad.functional_groups(group_key,display_name) VALUES(%s,%s) ON CONFLICT DO NOTHING",
                             (group_key, group_key.replace("_", " ").title()))
                conn.execute("INSERT INTO qr_sklad.user_functional_groups(user_id,group_key,granted_by) VALUES(%s,%s,%s)",
                             (target_id, group_key, auth["user_id"]))
            conn.execute("UPDATE qr_sklad.user_permission_overrides SET revoked_at=now() WHERE user_id=%s AND revoked_at IS NULL",
                         (target_id,))
            for permission_key, effect in sorted(normalized.items()):
                conn.execute("""INSERT INTO qr_sklad.user_permission_overrides
                    (user_id,permission_key,effect,granted_by) VALUES(%s,%s,%s,%s)""",
                    (target_id, permission_key, effect, auth["user_id"]))
            self._audit_security(conn, "admin.user_access_changed", user_id=auth["user_id"],
                login_hash=None, source_ip=ip, details={"target_user_id":str(target_id),
                "position_key":position_key,"functional_group_keys":sorted(set(groups)),
                "permission_overrides":normalized})
        return {"user_id":str(target_id),"position_key":position_key,
                "functional_group_keys":sorted(set(groups)),
                "permission_overrides":[{"permission_key":k,"effect":v} for k,v in sorted(normalized.items())]}

    def _run_sql_idempotent(self, *, scope: str, idempotency_key: str,
                            command_type: str, payload: dict[str, Any],
                            statement: str, params: tuple[Any, ...],
                            response_key: str | None = None):
        def operation(conn):
            row = conn.execute(statement, params).fetchone()
            response = ({response_key: str(row[0])} if response_key else {"status": "accepted"})
            return response, None
        return execute_idempotent(self.connect, scope=scope, idempotency_key=idempotency_key,
                                  command_type=command_type, payload=payload, operation=operation)

    def _get_access_policies(self) -> dict[str, Any]:
        with self.connect() as conn:
            positions = conn.execute(
                """SELECT jp.position_key,jp.display_name,jp.is_active,
                          COALESCE(array_agg(pp.permission_key ORDER BY pp.permission_key)
                            FILTER (WHERE pp.permission_key IS NOT NULL), ARRAY[]::text[])
                   FROM qr_sklad.job_positions jp
                   LEFT JOIN qr_sklad.position_permissions pp ON pp.position_key=jp.position_key
                   GROUP BY jp.position_key,jp.display_name,jp.is_active
                   ORDER BY jp.position_key"""
            ).fetchall()
            groups = conn.execute(
                """SELECT fg.group_key,fg.display_name,fg.is_active,
                          COALESCE(array_agg(fgp.permission_key ORDER BY fgp.permission_key)
                            FILTER (WHERE fgp.permission_key IS NOT NULL), ARRAY[]::text[])
                   FROM qr_sklad.functional_groups fg
                   LEFT JOIN qr_sklad.functional_group_permissions fgp ON fgp.group_key=fg.group_key
                   GROUP BY fg.group_key,fg.display_name,fg.is_active
                   ORDER BY fg.group_key"""
            ).fetchall()
        return {
            "positions":[{"position_key":r[0],"display_name":r[1],"is_active":r[2],"permission_keys":r[3]} for r in positions],
            "functional_groups":[{"group_key":r[0],"display_name":r[1],"is_active":r[2],"permission_keys":r[3]} for r in groups],
        }

    def _set_access_policies(self, auth: dict[str, Any], body: dict[str, Any],
                             ip: str | None) -> dict[str, Any]:
        import re
        positions, groups = body.get("positions", []), body.get("functional_groups", [])
        if not isinstance(positions, list) or len(positions) > 100:
            raise APIError(422, "invalid_positions", "positions must be an array of at most 100 entries")
        if not isinstance(groups, list) or len(groups) > 100:
            raise APIError(422, "invalid_functional_groups", "functional_groups must be an array of at most 100 entries")
        key_re, permission_re = re.compile(r"^[a-z][a-z0-9_]{1,63}$"), re.compile(r"^[a-z][a-z0-9_.]{1,127}$")
        normalized = {"positions": [], "functional_groups": []}
        all_permissions = set()
        for collection, key_name, result_name in ((positions,"position_key","positions"),(groups,"group_key","functional_groups")):
            seen = set()
            for item in collection:
                if not isinstance(item, dict):
                    raise APIError(422, "invalid_access_policy", "policy entries must be objects")
                key = item.get(key_name)
                label = item.get("display_name", key.replace("_"," ").title() if isinstance(key,str) else "")
                permissions = item.get("permission_keys", [])
                if not isinstance(key,str) or not key_re.fullmatch(key) or key in seen:
                    raise APIError(422, "invalid_access_policy", f"invalid or duplicate {key_name}")
                if not isinstance(label,str) or not label.strip() or len(label)>200:
                    raise APIError(422, "invalid_access_policy", "display_name must contain 1..200 characters")
                if not isinstance(permissions,list) or len(permissions)>200 or not all(
                    isinstance(p,str) and permission_re.fullmatch(p) for p in permissions):
                    raise APIError(422, "invalid_access_policy", "permission_keys must contain valid permission keys")
                if len(set(permissions)) != len(permissions):
                    raise APIError(422, "invalid_access_policy", "permission_keys must not contain duplicates")
                seen.add(key); all_permissions.update(permissions)
                normalized[result_name].append({"key":key,"display_name":label.strip(),"permission_keys":sorted(permissions)})
        with self.connect() as conn:
            known = conn.execute("SELECT permission_key FROM qr_sklad.permissions WHERE permission_key=ANY(%s)",
                                 (sorted(all_permissions),)).fetchall() if all_permissions else []
            if len(known) != len(all_permissions):
                raise APIError(422, "unknown_permission", "one or more permission keys do not exist")
            for item in normalized["positions"]:
                conn.execute("""INSERT INTO qr_sklad.job_positions(position_key,display_name,is_active)
                    VALUES(%s,%s,true) ON CONFLICT(position_key) DO UPDATE
                    SET display_name=EXCLUDED.display_name,is_active=true""",(item["key"],item["display_name"]))
                conn.execute("DELETE FROM qr_sklad.position_permissions WHERE position_key=%s",(item["key"],))
                for permission in item["permission_keys"]:
                    conn.execute("INSERT INTO qr_sklad.position_permissions(position_key,permission_key) VALUES(%s,%s)",
                                 (item["key"],permission))
            for item in normalized["functional_groups"]:
                conn.execute("""INSERT INTO qr_sklad.functional_groups(group_key,display_name,is_active)
                    VALUES(%s,%s,true) ON CONFLICT(group_key) DO UPDATE
                    SET display_name=EXCLUDED.display_name,is_active=true""",(item["key"],item["display_name"]))
                conn.execute("DELETE FROM qr_sklad.functional_group_permissions WHERE group_key=%s",(item["key"],))
                for permission in item["permission_keys"]:
                    conn.execute("INSERT INTO qr_sklad.functional_group_permissions(group_key,permission_key) VALUES(%s,%s)",
                                 (item["key"],permission))
            self._audit_security(conn,"admin.access_policies_changed",user_id=auth["user_id"],
                                 login_hash=None,source_ip=ip,details=normalized)
        return normalized

    def _revoke(self, auth: dict[str, Any], ip: str | None) -> None:
        with self.connect() as conn:
            conn.execute("UPDATE qr_sklad.auth_sessions SET revoked_at=now() WHERE id=%s AND revoked_at IS NULL",
                         (auth["session_id"],))
            self._audit_security(conn, "auth.logout", user_id=auth["user_id"], login_hash=None,
                                 source_ip=ip, details={})

    def __call__(self, environ: dict[str, Any], start_response: Callable[..., Any]) -> Iterable[bytes]:
        request_id = environ.get("HTTP_X_REQUEST_ID")
        try:
            request_id = str(uuid.UUID(request_id)) if request_id else str(uuid.uuid4())
        except (ValueError, TypeError, AttributeError):
            request_id = str(uuid.uuid4())
        ip = _source_ip(environ)
        method, path = environ.get("REQUEST_METHOD", "GET").upper(), environ.get("PATH_INFO", "/")
        try:
            if ((path.startswith("/v1/") or path == "/metrics") and environ.get("wsgi.url_scheme") != "https"
                    and os.environ.get("QR_SKLAD_ALLOW_INSECURE_HTTP") != "1"):
                raise APIError(400, "https_required", "HTTPS is required for API routes")
            if method == "GET" and path == "/health/live":
                return self._respond(start_response, 200, {"status": "live"}, request_id)
            if method == "GET" and path == "/health/ready":
                with self.connect() as conn:
                    conn.execute("SELECT 1")
                return self._respond(start_response, 200, {"status": "ready"}, request_id)
            if method == "GET" and path == "/metrics":
                metrics_token = os.environ.get("QR_SKLAD_METRICS_TOKEN", "")
                supplied = environ.get("HTTP_AUTHORIZATION", "")
                if (not metrics_token or not supplied.startswith("Bearer ")
                        or not hmac.compare_digest(supplied[7:], metrics_token)):
                    raise APIError(404, "not_found", "route not found")
                with self.connect() as conn:
                    inbox = conn.execute("SELECT status,count(*) FROM qr_sklad.integration_inbox GROUP BY status").fetchall()
                    outbox = conn.execute("SELECT status,count(*) FROM qr_sklad.integration_outbox GROUP BY status").fetchall()
                    overdue = conn.execute("SELECT count(*) FROM qr_sklad.custody_records WHERE status='overdue'").fetchone()[0]
                    expired = conn.execute(
                        """SELECT
                          (SELECT count(*) FROM qr_sklad.integration_inbox WHERE status='processing' AND lease_until<=now()) +
                          (SELECT count(*) FROM qr_sklad.integration_outbox WHERE status='processing' AND lease_until<=now())"""
                    ).fetchone()[0]
                lines = ["# HELP qr_sklad_custody_overdue Current overdue custody records",
                         "# TYPE qr_sklad_custody_overdue gauge",
                         f"qr_sklad_custody_overdue {overdue}",
                         "# HELP qr_sklad_worker_expired_leases Expired worker leases",
                         "# TYPE qr_sklad_worker_expired_leases gauge",
                         f"qr_sklad_worker_expired_leases {expired}"]
                for status, count in inbox:
                    lines.append(f'qr_sklad_inbox_messages{{status="{status}"}} {count}')
                for status, count in outbox:
                    lines.append(f'qr_sklad_outbox_messages{{status="{status}"}} {count}')
                payload = ("\n".join(lines) + "\n").encode("utf-8")
                start_response("200 OK", [("Content-Type","text/plain; version=0.0.4; charset=utf-8"),
                    ("Content-Length",str(len(payload))),("Cache-Control","no-store"),
                    ("X-Request-ID",request_id)])
                return [payload]
            if method == "POST" and path == "/v1/integrations/moysklad/webhook":
                raw = self._read_raw_body(environ)
                try:
                    payload = verify_moysklad_gateway_webhook(
                        raw_body=raw,
                        timestamp=environ.get("HTTP_X_MOY_SKLAD_TIMESTAMP", ""),
                        request_id=environ.get("HTTP_X_MOY_SKLAD_REQUEST_ID", ""),
                        signature=environ.get("HTTP_X_MOY_SKLAD_SIGNATURE", ""),
                        secret=os.environ.get("QR_SKLAD_MOYSKLAD_WEBHOOK_SECRET", ""),
                    )
                except WebhookVerificationError as exc:
                    raise APIError(401, "invalid_webhook", str(exc)) from exc
                provider_request_id = environ.get("HTTP_X_MOY_SKLAD_REQUEST_ID")
                event_type = payload.get("event_type") or payload.get("event") or payload.get("type")
                if not isinstance(event_type, str) or not event_type.strip():
                    raise APIError(422, "invalid_webhook", "event_type is required")
                with self.connect() as conn:
                    inserted = conn.execute(
                        """INSERT INTO qr_sklad.integration_inbox(provider,request_id,event_type,payload)
                           VALUES('moysklad',%s,%s,%s::jsonb)
                           ON CONFLICT(provider,request_id) DO NOTHING RETURNING id""",
                        (provider_request_id, event_type[:200], json.dumps(payload)),
                    ).fetchone()
                    self._audit_security(conn, "integration.webhook_received", user_id=None,
                                         login_hash=None, source_ip=ip,
                                         details={"provider":"moysklad","duplicate":inserted is None})
                return self._respond(start_response, 202,
                    {"accepted":True,"duplicate":inserted is None}, request_id)
            body = self._read_body(environ) if method in {"POST", "PUT", "PATCH"} else {}
            if method == "POST" and path == "/v1/auth/login":
                result = self._login(body, ip, environ.get("HTTP_USER_AGENT"))
                return self._respond(start_response, 200, result, request_id)
            auth = self._auth(environ, ip)
            if method == "POST" and path == "/v1/auth/logout":
                self._revoke(auth, ip)
                return self._respond(start_response, 200, {"logged_out": True}, request_id)
            if method == "GET" and path == "/v1/auth/me":
                return self._respond(start_response, 200, {
                    "user_id": str(auth["user_id"]), "login": auth["login"],
                    "display_name": auth["display_name"], "roles": auth["roles"],
                    "permissions": sorted(auth["permissions"])}, request_id)



            if method == "GET" and path.startswith("/v1/projects/") and path.endswith("/boxes"):
                self._require_any(auth, {"project.read", "project.box.manage"})
                project_id=uuid.UUID(path.split("/")[3])
                with self.connect() as conn:
                    rows=conn.execute(
                        """SELECT b.id,b.location_id,l.address,b.status,b.assigned_by,b.assigned_at,
                                  b.assignment_notes,b.released_by,b.released_at,b.release_notes
                           FROM qr_sklad.project_stock_boxes b
                           JOIN qr_sklad.locations l ON l.id=b.location_id
                           WHERE b.project_id=%s ORDER BY b.assigned_at DESC,b.id""",
                        (project_id,)).fetchall()
                return self._respond(start_response,200,{"items":[
                    {"id":str(r[0]),"location_id":str(r[1]),"location":r[2],"status":r[3],
                     "assigned_by":str(r[4]),"assigned_at":r[5],"assignment_notes":r[6],
                     "released_by":str(r[7]) if r[7] else None,"released_at":r[8],"release_notes":r[9]}
                    for r in rows]},request_id)
            if method == "GET" and path == "/v1/projects":
                self._require(auth, "project.read")
                query = parse_qs(environ.get("QUERY_STRING", ""))
                try:
                    limit = int(query.get("limit", ["50"])[0])
                    after_id = uuid.UUID(query["after"][0]) if query.get("after", [None])[0] else None
                except (TypeError, ValueError, KeyError) as exc:
                    raise APIError(400, "invalid_project_cursor", "invalid limit or project cursor") from exc
                if not 1 <= limit <= 100:
                    raise APIError(400, "invalid_limit", "limit must be between 1 and 100")
                with self.connect() as conn:
                    rows = conn.execute(
                        """SELECT p.id,p.project_code,p.name,p.description,p.status,p.created_at,p.updated_at,
                                  (SELECT count(*) FROM qr_sklad.project_plan_versions v WHERE v.project_id=p.id),
                                  (SELECT count(*) FROM qr_sklad.bom_versions b WHERE b.project_id=p.id)
                           FROM qr_sklad.projects p
                           WHERE (%s::uuid IS NULL OR p.id>%s::uuid)
                           ORDER BY p.id LIMIT %s""", (after_id, after_id, limit + 1)).fetchall()
                has_more = len(rows) > limit
                rows = rows[:limit]
                items = [{"id":str(r[0]),"project_code":r[1],"name":r[2],"description":r[3],
                          "status":r[4],"created_at":r[5],"updated_at":r[6],
                          "plan_version_count":r[7],"bom_version_count":r[8]} for r in rows]
                return self._respond(start_response, 200, {
                    "items":items,"next_cursor":items[-1]["id"] if has_more and items else None}, request_id)

            if method == "GET" and path.startswith("/v1/projects/") and path.endswith("/demand"):
                self._require(auth, "project.read")
                project_id = uuid.UUID(path.split("/")[3])
                report = calculate_project_demand(self.connect, project_id)
                if report is None:
                    raise APIError(404, "project_not_found", "project not found")
                return self._respond(start_response, 200, report, request_id)
            if method == "GET" and path.startswith("/v1/projects/") and len(path.split("/")) == 4:
                self._require(auth, "project.read")
                project_id = uuid.UUID(path.split("/")[3])
                with self.connect() as conn:
                    project = conn.execute(
                        """SELECT id,project_code,name,description,status,created_by,created_at,updated_at
                           FROM qr_sklad.projects WHERE id=%s""", (project_id,)).fetchone()
                    if project is None:
                        raise APIError(404, "project_not_found", "project not found")
                    plans = conn.execute(
                        """SELECT id,version_no,status,title,summary,source_version_id,created_by,created_at,
                                  submitted_at,technical_reviewed_by,technical_reviewed_at,
                                  technical_review_notes,approved_by,approved_at
                           FROM qr_sklad.project_plan_versions WHERE project_id=%s ORDER BY version_no DESC""",
                        (project_id,)).fetchall()
                    boms = conn.execute(
                        """SELECT id,version_no,status,title,plan_version_id,source_version_id,created_by,
                                  created_at,submitted_at,technical_reviewed_by,technical_reviewed_at,
                                  technical_review_notes,approved_by,approved_at
                           FROM qr_sklad.bom_versions WHERE project_id=%s ORDER BY version_no DESC""",
                        (project_id,)).fetchall()
                def version_dict(row, keys):
                    return {k:(str(v) if isinstance(v, uuid.UUID) else v) for k,v in zip(keys,row)}
                return self._respond(start_response, 200, {
                    "project":version_dict(project,("id","project_code","name","description","status","created_by","created_at","updated_at")),
                    "plan_versions":[version_dict(r,("id","version_no","status","title","summary","source_version_id","created_by","created_at","submitted_at","technical_reviewed_by","technical_reviewed_at","technical_review_notes","approved_by","approved_at")) for r in plans],
                    "bom_versions":[version_dict(r,("id","version_no","status","title","plan_version_id","source_version_id","created_by","created_at","submitted_at","technical_reviewed_by","technical_reviewed_at","technical_review_notes","approved_by","approved_at")) for r in boms]
                }, request_id)
            if method == "GET" and path.startswith("/v1/project-plan-versions/") and len(path.split("/")) == 4:
                self._require(auth, "project.read")
                plan_id = uuid.UUID(path.split("/")[3])
                with self.connect() as conn:
                    plan = conn.execute(
                        """SELECT v.id,v.project_id,p.project_code,v.version_no,v.status,v.title,v.summary,
                                  v.source_version_id,v.created_by,v.created_at,v.submitted_at,
                                  v.technical_reviewed_by,v.technical_reviewed_at,v.technical_review_notes,
                                  v.approved_by,v.approved_at
                           FROM qr_sklad.project_plan_versions v JOIN qr_sklad.projects p ON p.id=v.project_id
                           WHERE v.id=%s""", (plan_id,)).fetchone()
                    if plan is None:
                        raise APIError(404, "plan_version_not_found", "project plan version not found")
                    items = conn.execute(
                        """SELECT id,line_no,stage_key,title,description,sequence_no,planned_start,planned_finish,created_at
                           FROM qr_sklad.project_plan_items WHERE plan_version_id=%s ORDER BY sequence_no,line_no""",
                        (plan_id,)).fetchall()
                keys=("id","project_id","project_code","version_no","status","title","summary","source_version_id",
                      "created_by","created_at","submitted_at","technical_reviewed_by","technical_reviewed_at",
                      "technical_review_notes","approved_by","approved_at")
                return self._respond(start_response, 200, {
                    "plan_version":{k:(str(v) if isinstance(v,uuid.UUID) else v) for k,v in zip(keys,plan)},
                    "items":[{"id":str(r[0]),"line_no":r[1],"stage_key":r[2],"title":r[3],"description":r[4],
                              "sequence_no":r[5],"planned_start":r[6],"planned_finish":r[7],"created_at":r[8]} for r in items]
                }, request_id)
            if method == "GET" and path.startswith("/v1/bom-versions/") and len(path.split("/")) == 4:
                self._require(auth, "project.read")
                bom_id = uuid.UUID(path.split("/")[3])
                with self.connect() as conn:
                    bom = conn.execute(
                        """SELECT b.id,b.project_id,p.project_code,b.plan_version_id,b.version_no,b.status,
                                  b.title,b.source_version_id,b.created_by,b.created_at,b.submitted_at,
                                  b.technical_reviewed_by,b.technical_reviewed_at,b.technical_review_notes,
                                  b.approved_by,b.approved_at
                           FROM qr_sklad.bom_versions b JOIN qr_sklad.projects p ON p.id=b.project_id
                           WHERE b.id=%s""", (bom_id,)).fetchone()
                    if bom is None:
                        raise APIError(404, "bom_version_not_found", "BOM version not found")
                    lines = conn.execute(
                        """SELECT bl.id,bl.line_no,bl.product_id,pr.internal_code,pr.name,pr.base_unit,
                                  bl.stage_key,bl.required_quantity,bl.notes,bl.created_at
                           FROM qr_sklad.bom_lines bl JOIN qr_sklad.products pr ON pr.id=bl.product_id
                           WHERE bl.bom_version_id=%s ORDER BY bl.line_no""", (bom_id,)).fetchall()
                keys=("id","project_id","project_code","plan_version_id","version_no","status","title",
                      "source_version_id","created_by","created_at","submitted_at","technical_reviewed_by",
                      "technical_reviewed_at","technical_review_notes","approved_by","approved_at")
                return self._respond(start_response, 200, {
                    "bom_version":{k:(str(v) if isinstance(v,uuid.UUID) else v) for k,v in zip(keys,bom)},
                    "lines":[{"id":str(r[0]),"line_no":r[1],"product_id":str(r[2]),"internal_code":r[3],
                              "product":r[4],"base_unit":r[5],"stage_key":r[6],"required_quantity":format(r[7],"f"),
                              "notes":r[8],"created_at":r[9]} for r in lines]
                }, request_id)

            if method == "GET" and path == "/v1/project-replenishment-obligations":
                self._require_any(auth, {"project.read", "project.reserve.borrow", "project.reserve.replenish"})
                query=parse_qs(environ.get("QUERY_STRING",""))
                project_value=query.get("project_id",[None])[0]
                try: project_id=uuid.UUID(project_value) if project_value else None
                except ValueError: raise APIError(400,"invalid_project_id","project_id must be a UUID")
                with self.connect() as conn:
                    rows=conn.execute(
                        """SELECT o.id,o.lender_project_id,lp.project_code,lp.name,
                                  o.borrower_project_id,bp.project_code,bp.name,
                                  o.product_id,p.internal_code,p.name,o.quantity,o.fulfilled_quantity,
                                  o.due_date,o.status,o.created_at,o.notes,
                                  (current_date>o.due_date AND o.status<>'fulfilled') AS is_overdue
                           FROM qr_sklad.project_replenishment_obligations o
                           JOIN qr_sklad.projects lp ON lp.id=o.lender_project_id
                           JOIN qr_sklad.projects bp ON bp.id=o.borrower_project_id
                           JOIN qr_sklad.products p ON p.id=o.product_id
                           WHERE (%s::uuid IS NULL OR o.lender_project_id=%s OR o.borrower_project_id=%s)
                           ORDER BY o.due_date,o.created_at LIMIT 200""",
                        (project_id,project_id,project_id)).fetchall()
                return self._respond(start_response,200,{"items":[
                    {"id":str(r[0]),"lender_project_id":str(r[1]),"lender_project_code":r[2],
                     "lender_project":r[3],"borrower_project_id":str(r[4]),"borrower_project_code":r[5],
                     "borrower_project":r[6],"product_id":str(r[7]),"internal_code":r[8],"product":r[9],
                     "quantity":format(r[10],"f"),"fulfilled_quantity":format(r[11],"f"),
                     "outstanding_quantity":format(r[10]-r[11],"f"),"due_date":r[12],
                     "status":r[13],"is_overdue":r[16],"created_at":r[14],"notes":r[15]}
                    for r in rows]},request_id)
            if method == "GET" and path == "/v1/business-calendar":
                self._require(auth,"calendar.manage")
                with self.connect() as conn:
                    rows=conn.execute(
                        "SELECT calendar_date,is_working_day,reason,updated_by,updated_at FROM qr_sklad.business_calendar ORDER BY calendar_date DESC LIMIT 200"
                    ).fetchall()
                return self._respond(start_response,200,{"items":[
                    {"date":r[0],"is_working_day":r[1],"reason":r[2],"updated_by":str(r[3]),"updated_at":r[4]}
                    for r in rows]},request_id)
            if method == "GET" and path == "/v1/suppliers":
                self._require_any(auth, {"supplier.manage","procurement.order"})
                query = parse_qs(environ.get("QUERY_STRING", ""))
                limit = int(query.get("limit", ["100"])[0])
                if not 1 <= limit <= 200:
                    raise APIError(400, "invalid_limit", "limit must be between 1 and 200")
                with self.connect() as conn:
                    rows = conn.execute(
                        """SELECT id,supplier_code,name,notes,is_active,created_at,updated_at
                           FROM qr_sklad.suppliers ORDER BY name,id LIMIT %s""", (limit,)).fetchall()
                return self._respond(start_response, 200, {"items":[
                    {"id":str(r[0]),"supplier_code":r[1],"name":r[2],"notes":r[3],
                     "is_active":r[4],"created_at":r[5],"updated_at":r[6]} for r in rows]}, request_id)

            if method == "GET" and path.startswith("/v1/purchase-requests/") and len(path.split("/")) == 4:
                self._require_any(auth,{"procurement.request","procurement.approve","procurement.order"})
                try: request_id=uuid.UUID(path.split("/")[3])
                except ValueError: raise APIError(400,"invalid_purchase_request_id","request_id must be a UUID")
                with self.connect() as conn:
                    request=conn.execute(
                        """SELECT id,request_code,title,project_id,status,notes,created_by,created_at,
                                  submitted_at,reviewed_by,reviewed_at,review_notes
                           FROM qr_sklad.purchase_requests WHERE id=%s""",(request_id,)).fetchone()
                    if request is None: raise APIError(404,"purchase_request_not_found","purchase request not found")
                    lines=conn.execute(
                        """SELECT l.id,l.line_no,l.product_id,p.internal_code,p.name,l.requested_quantity,l.notes
                           FROM qr_sklad.purchase_request_lines l JOIN qr_sklad.products p ON p.id=l.product_id
                           WHERE l.request_id=%s ORDER BY l.line_no""",(request_id,)).fetchall()
                return self._respond(start_response,200,{
                    "purchase_request":{"id":str(request[0]),"request_code":request[1],"title":request[2],
                        "project_id":str(request[3]) if request[3] else None,"status":request[4],"notes":request[5],
                        "created_by":str(request[6]),"created_at":request[7],"submitted_at":request[8],
                        "reviewed_by":str(request[9]) if request[9] else None,"reviewed_at":request[10],
                        "review_notes":request[11]},
                    "lines":[{"id":str(r[0]),"line_no":r[1],"product_id":str(r[2]),
                        "internal_code":r[3],"product":r[4],"requested_quantity":format(r[5],"f"),"notes":r[6]}
                        for r in lines]},request_id)
            if method == "GET" and path == "/v1/purchase-requests":
                self._require_any(auth, {"procurement.request","procurement.approve","procurement.order"})
                query = parse_qs(environ.get("QUERY_STRING", ""))
                limit = int(query.get("limit", ["100"])[0])
                if not 1 <= limit <= 200:
                    raise APIError(400, "invalid_limit", "limit must be between 1 and 200")
                with self.connect() as conn:
                    rows = conn.execute(
                        """SELECT r.id,r.request_code,r.title,r.project_id,r.status,r.notes,
                                  r.created_by,r.created_at,r.submitted_at,r.reviewed_by,r.reviewed_at,r.review_notes,
                                  count(l.id)
                           FROM qr_sklad.purchase_requests r
                           LEFT JOIN qr_sklad.purchase_request_lines l ON l.request_id=r.id
                           GROUP BY r.id ORDER BY r.created_at DESC,r.id LIMIT %s""", (limit,)).fetchall()
                return self._respond(start_response, 200, {"items":[
                    {"id":str(r[0]),"request_code":r[1],"title":r[2],"project_id":str(r[3]) if r[3] else None,
                     "status":r[4],"notes":r[5],"created_by":str(r[6]),"created_at":r[7],
                     "submitted_at":r[8],"reviewed_by":str(r[9]) if r[9] else None,
                     "reviewed_at":r[10],"review_notes":r[11],"line_count":r[12]} for r in rows]}, request_id)

            if method == "GET" and path.startswith("/v1/purchase-orders/") and len(path.split("/")) == 4:
                # Claim handlers use /v1/purchase-claims; do not expose full PO/receipt history here.
                self._require_any(auth,{"procurement.order","procurement.receive"})
                try: order_id=uuid.UUID(path.split("/")[3])
                except ValueError: raise APIError(400,"invalid_purchase_order_id","order_id must be a UUID")
                with self.connect() as conn:
                    order=conn.execute(
                        """SELECT o.id,o.order_code,o.status,o.request_id,r.request_code,
                                  o.supplier_id,s.supplier_code,s.name,o.created_by,o.created_at,
                                  o.approved_by,o.approved_at
                           FROM qr_sklad.purchase_orders o
                           JOIN qr_sklad.purchase_requests r ON r.id=o.request_id
                           JOIN qr_sklad.suppliers s ON s.id=o.supplier_id
                           WHERE o.id=%s""",(order_id,)).fetchone()
                    if order is None: raise APIError(404,"purchase_order_not_found","purchase order not found")
                    lines=conn.execute(
                        """SELECT l.id,l.line_no,l.request_line_id,l.product_id,p.internal_code,p.name,
                                  l.ordered_quantity,l.received_quantity,l.notes
                           FROM qr_sklad.purchase_order_lines l JOIN qr_sklad.products p ON p.id=l.product_id
                           WHERE l.order_id=%s ORDER BY l.line_no""",(order_id,)).fetchall()
                    receipts=conn.execute(
                        """SELECT pr.id,pr.receipt_code,pr.source_reference,pr.received_at,pr.created_by,pr.created_at,
                                  rl.id,rl.order_line_id,rl.quantity_received,rl.quantity_accepted,
                                  rl.stock_event_id,rl.discrepancy_reason
                           FROM qr_sklad.purchase_receipts pr
                           LEFT JOIN qr_sklad.purchase_receipt_lines rl ON rl.receipt_id=pr.id
                           WHERE pr.order_id=%s ORDER BY pr.received_at,pr.id,rl.id""",(order_id,)).fetchall()
                receipt_map={}
                for r in receipts:
                    receipt=receipt_map.setdefault(str(r[0]),{"id":str(r[0]),"receipt_code":r[1],
                        "source_reference":r[2],"received_at":r[3],"created_by":str(r[4]),
                        "created_at":r[5],"lines":[]})
                    if r[6] is not None:
                        receipt["lines"].append({"id":str(r[6]),"order_line_id":str(r[7]),
                            "quantity_received":format(r[8],"f"),"quantity_accepted":format(r[9],"f"),
                            "stock_event_id":str(r[10]) if r[10] else None,"discrepancy_reason":r[11]})
                return self._respond(start_response,200,{
                    "purchase_order":{"id":str(order[0]),"order_code":order[1],"status":order[2],
                        "request_id":str(order[3]),"request_code":order[4],"supplier_id":str(order[5]),
                        "supplier_code":order[6],"supplier":order[7],"created_by":str(order[8]),
                        "created_at":order[9],"approved_by":str(order[10]) if order[10] else None,
                        "approved_at":order[11]},
                    "lines":[{"id":str(r[0]),"line_no":r[1],"request_line_id":str(r[2]),
                        "product_id":str(r[3]),"internal_code":r[4],"product":r[5],
                        "ordered_quantity":format(r[6],"f"),"received_quantity":format(r[7],"f"),
                        "outstanding_quantity":format(r[6]-r[7],"f"),"notes":r[8]} for r in lines],
                    "receipts":list(receipt_map.values())},request_id)
            if method == "GET" and path == "/v1/purchase-orders":
                # Claim handlers use the dedicated claims collection, not the full PO listing.
                self._require_any(auth, {"procurement.order","procurement.receive"})
                query = parse_qs(environ.get("QUERY_STRING", ""))
                limit = int(query.get("limit", ["100"])[0])
                if not 1 <= limit <= 200:
                    raise APIError(400, "invalid_limit", "limit must be between 1 and 200")
                with self.connect() as conn:
                    rows = conn.execute(
                        """SELECT o.id,o.order_code,o.status,o.request_id,r.request_code,
                                  o.supplier_id,s.supplier_code,s.name,o.created_by,o.created_at,
                                  o.approved_by,o.approved_at,
                                  count(l.id),coalesce(sum(l.ordered_quantity),0),coalesce(sum(l.received_quantity),0)
                           FROM qr_sklad.purchase_orders o
                           JOIN qr_sklad.purchase_requests r ON r.id=o.request_id
                           JOIN qr_sklad.suppliers s ON s.id=o.supplier_id
                           LEFT JOIN qr_sklad.purchase_order_lines l ON l.order_id=o.id
                           GROUP BY o.id,r.request_code,s.supplier_code,s.name
                           ORDER BY o.created_at DESC,o.id LIMIT %s""", (limit,)).fetchall()
                return self._respond(start_response, 200, {"items":[
                    {"id":str(r[0]),"order_code":r[1],"status":r[2],"request_id":str(r[3]),
                     "request_code":r[4],"supplier_id":str(r[5]),"supplier_code":r[6],"supplier":r[7],
                     "created_by":str(r[8]),"created_at":r[9],"approved_by":str(r[10]) if r[10] else None,
                     "approved_at":r[11],"line_count":r[12],"ordered_quantity":format(r[13],"f"),
                     "received_quantity":format(r[14],"f")} for r in rows]}, request_id)
            if method == "GET" and path == "/v1/purchase-claims":
                self._require(auth, "procurement.claim")
                with self.connect() as conn:
                    rows = conn.execute(
                        """SELECT c.id,c.status,c.reason,c.resolution_notes,c.created_at,c.resolved_at,
                                  rl.receipt_id,rl.order_line_id,rl.quantity_received,rl.quantity_accepted,
                                  po.order_code,s.name
                           FROM qr_sklad.purchase_claims c
                           JOIN qr_sklad.purchase_receipt_lines rl ON rl.id=c.receipt_line_id
                           JOIN qr_sklad.purchase_receipts pr ON pr.id=rl.receipt_id
                           JOIN qr_sklad.purchase_orders po ON po.id=pr.order_id
                           JOIN qr_sklad.suppliers s ON s.id=po.supplier_id
                           ORDER BY c.created_at DESC LIMIT 200""").fetchall()
                return self._respond(start_response, 200, {"items":[
                    {"id":str(r[0]),"status":r[1],"reason":r[2],"resolution_notes":r[3],
                     "created_at":r[4],"resolved_at":r[5],"receipt_id":str(r[6]),
                     "order_line_id":str(r[7]),"quantity_received":format(r[8],"f"),
                     "quantity_accepted":format(r[9],"f"),"order_code":r[10],"supplier":r[11]}
                    for r in rows]}, request_id)


            if method == "GET" and path == "/v1/emergency-paper-forms/lookup":
                self._require(auth, "emergency.paper.register")
                query = parse_qs(environ.get("QUERY_STRING", ""), keep_blank_values=True)
                values = query.get("form_number", [])
                if len(values) != 1 or not values[0].isdigit():
                    raise APIError(400, "invalid_form_number", "exactly one positive form_number is required")
                form_number = int(values[0])
                if not 1 <= form_number <= 9223372036854775807:
                    raise APIError(400, "invalid_form_number", "form_number must be a positive bigint")
                with self.connect() as conn:
                    form = conn.execute(
                        "SELECT id,form_number,status FROM qr_sklad.emergency_paper_forms WHERE form_number=%s",
                        (form_number,),
                    ).fetchone()
                if form is None:
                    raise APIError(404, "paper_form_not_found", "paper form not found")
                return self._respond(start_response, 200, {
                    "form": {"id": str(form[0]), "form_number": form[1], "status": form[2]}
                }, request_id)

            if method == "GET" and path == "/v1/emergency-paper-forms":
                self._require(auth, "emergency.paper.issue")
                with self.connect() as conn:
                    rows = conn.execute(
                        """SELECT f.id,f.form_number,f.status,f.issued_to,f.issued_by,f.issue_reason,
                                  f.issued_at,f.used_at,f.voided_by,f.voided_at,f.void_reason,
                                  e.id,e.stock_event_id,e.operation_type,e.occurred_at,e.registered_at,
                                  e.recipient_user_id,e.project_id,e.purpose,e.basis,e.recipient_confirmed_at,
                                  e.source_reference,count(l.id)
                           FROM qr_sklad.emergency_paper_forms f
                           LEFT JOIN qr_sklad.emergency_paper_entries e ON e.form_id=f.id
                           LEFT JOIN qr_sklad.emergency_paper_entry_lines l ON l.entry_id=e.id
                           GROUP BY f.id,e.id ORDER BY f.form_number DESC LIMIT 200""").fetchall()
                return self._respond(start_response, 200, {"items":[
                    {"id":str(r[0]),"form_number":r[1],"status":r[2],"issued_to":str(r[3]),
                     "issued_by":str(r[4]),"issue_reason":r[5],"issued_at":r[6],"used_at":r[7],
                     "voided_by":str(r[8]) if r[8] else None,"voided_at":r[9],"void_reason":r[10],
                     "entry_id":str(r[11]) if r[11] else None,"stock_event_id":str(r[12]) if r[12] else None,
                     "operation_type":r[13],"occurred_at":r[14],"registered_at":r[15],
                     "recipient_user_id":str(r[16]) if r[16] else None,
                     "project_id":str(r[17]) if r[17] else None,"purpose":r[18],"basis":r[19],
                     "recipient_confirmed_at":r[20],"source_reference":r[21],"line_count":r[22]}
                    for r in rows]}, request_id)
            if method == "GET" and path == "/v1/custody":
                self._require(auth, "custody.manage")
                query = parse_qs(environ.get("QUERY_STRING", ""))
                try:
                    limit = int(query.get("limit", ["50"])[0])
                    after_id = uuid.UUID(query["after"][0]) if query.get("after") else None
                except (TypeError, ValueError, KeyError) as exc:
                    raise APIError(400, "invalid_custody_cursor", "invalid custody limit or cursor") from exc
                if not 1 <= limit <= 100:
                    raise APIError(400, "invalid_limit", "limit must be between 1 and 100")
                status = query.get("status", [None])[0]
                if status is not None and status not in {"active", "partially_returned", "returned", "overdue", "closed", "lost"}:
                    raise APIError(400, "invalid_custody_status", "unsupported custody status")
                with self.connect() as conn:
                    rows = conn.execute(
                        """SELECT c.id,c.status,c.recipient_type,c.recipient_ref,c.purpose_type,c.purpose_ref,
                                  c.created_by,c.handed_over_at,c.expected_return_at,c.closed_at,
                                  count(cl.id),coalesce(sum(cl.quantity_handed_over),0),
                                  coalesce(sum(cl.quantity_returned),0),coalesce(sum(cl.quantity_damaged),0),
                                  coalesce(sum(cl.quantity_lost),0)
                           FROM qr_sklad.custody_records c
                           LEFT JOIN qr_sklad.custody_lines cl ON cl.custody_id=c.id
                           WHERE (%s::text IS NULL OR c.status=%s)
                             AND (%s::uuid IS NULL OR c.id<%s::uuid)
                           GROUP BY c.id ORDER BY c.id DESC LIMIT %s""",
                        (status, status, after_id, after_id, limit + 1),
                    ).fetchall()
                has_more = len(rows) > limit
                rows = rows[:limit]
                items = [{
                    "id":str(r[0]),"status":r[1],"recipient_type":r[2],"recipient_ref":r[3],
                    "purpose_type":r[4],"purpose_ref":r[5],"created_by":str(r[6]) if r[6] else None,
                    "handed_over_at":r[7],"expected_return_at":r[8],"closed_at":r[9],
                    "line_count":r[10],"quantity_handed_over":format(r[11],"f"),
                    "quantity_returned":format(r[12],"f"),"quantity_damaged":format(r[13],"f"),
                    "quantity_lost":format(r[14],"f"),
                    "outstanding_quantity":format(r[11]-r[12]-r[13]-r[14],"f"),
                } for r in rows]
                return self._respond(start_response, 200, {
                    "items":items,"next_cursor":items[-1]["id"] if has_more and items else None
                }, request_id)

            if method == "GET" and path.startswith("/v1/custody/") and len(path.split("/")) == 4:
                self._require(auth, "custody.manage")
                try:
                    custody_id = uuid.UUID(path.split("/")[3])
                except ValueError as exc:
                    raise APIError(400, "invalid_custody_id", "custody_id must be a UUID") from exc
                query = parse_qs(environ.get("QUERY_STRING", ""))
                try:
                    limit = int(query.get("limit", ["100"])[0])
                    after_line_no = int(query["after_line_no"][0]) if query.get("after_line_no") else None
                except (TypeError, ValueError, KeyError) as exc:
                    raise APIError(400, "invalid_custody_cursor", "invalid custody line limit or cursor") from exc
                if not 1 <= limit <= 200 or (after_line_no is not None and after_line_no < 0):
                    raise APIError(400, "invalid_custody_cursor", "limit must be 1..200 and after_line_no non-negative")
                with self.connect() as conn:
                    custody = conn.execute(
                        """SELECT id,status,recipient_type,recipient_ref,purpose_type,purpose_ref,
                                  created_by,handed_over_at,expected_return_at,closed_at
                           FROM qr_sklad.custody_records WHERE id=%s""",
                        (custody_id,),
                    ).fetchone()
                    if custody is None:
                        raise APIError(404, "custody_not_found", "custody record not found")
                    lines = conn.execute(
                        """SELECT cl.id,cl.line_no,cl.product_id,p.internal_code,p.name,
                                  cl.source_balance_id,b.location_id,l.address,
                                  cl.quantity_handed_over,cl.quantity_returned,cl.quantity_damaged,cl.quantity_lost
                           FROM qr_sklad.custody_lines cl
                           JOIN qr_sklad.stock_balances b ON b.id=cl.source_balance_id
                           JOIN qr_sklad.locations l ON l.id=b.location_id
                           JOIN qr_sklad.products p ON p.id=cl.product_id
                           WHERE cl.custody_id=%s AND (%s::integer IS NULL OR cl.line_no>%s)
                           ORDER BY cl.line_no,cl.id LIMIT %s""",
                        (custody_id, after_line_no, after_line_no, limit + 1),
                    ).fetchall()
                has_more = len(lines) > limit
                lines = lines[:limit]
                next_after_line_no = lines[-1][1] if has_more and lines else None
                return self._respond(start_response, 200, {
                    "custody":{
                        "id":str(custody[0]),"status":custody[1],"recipient_type":custody[2],
                        "recipient_ref":custody[3],"purpose_type":custody[4],"purpose_ref":custody[5],
                        "created_by":str(custody[6]) if custody[6] else None,
                        "handed_over_at":custody[7],"expected_return_at":custody[8],"closed_at":custody[9],
                    },
                    "lines":[{
                        "id":str(r[0]),"line_no":r[1],"product_id":str(r[2]),
                        "internal_code":r[3],"product":r[4],"source_balance_id":str(r[5]),
                        "source_location_id":str(r[6]),"source_location":r[7],
                        "quantity_handed_over":format(r[8],"f"),"quantity_returned":format(r[9],"f"),
                        "quantity_damaged":format(r[10],"f"),"quantity_lost":format(r[11],"f"),
                        "outstanding_quantity":format(r[8]-r[9]-r[10]-r[11],"f"),
                    } for r in lines],
                    "next_after_line_no":next_after_line_no,
                }, request_id)

            if method == "GET" and path == "/v1/transfers":
                self._require_any(auth, {"stock.read", "transfer.manage"})
                query = parse_qs(environ.get("QUERY_STRING", ""))
                try:
                    limit = int(query.get("limit", ["50"])[0])
                    after_id = uuid.UUID(query["after"][0]) if query.get("after") else None
                except (TypeError, ValueError, KeyError) as exc:
                    raise APIError(400, "invalid_transfer_cursor", "invalid transfer limit or cursor") from exc
                if not 1 <= limit <= 100:
                    raise APIError(400, "invalid_limit", "limit must be between 1 and 100")
                status = query.get("status", [None])[0]
                if status is not None and status not in {"draft", "dispatched", "partially_received", "received", "cancelled"}:
                    raise APIError(400, "invalid_transfer_status", "unsupported transfer status")
                with self.connect() as conn:
                    rows = conn.execute(
                        """SELECT t.id,t.status,t.source_location_id,src.address,
                                  t.destination_location_id,dst.address,t.created_by,
                                  ev.recorded_at,t.dispatched_at,t.completed_at,
                                  count(tl.id),coalesce(sum(tl.planned_quantity),0),
                                  coalesce(sum(tl.quantity_dispatched),0),
                                  coalesce(sum(tl.quantity_received),0),
                                  coalesce(sum(tl.quantity_reversed),0)
                           FROM qr_sklad.transfers t
                           JOIN qr_sklad.locations src ON src.id=t.source_location_id
                           JOIN qr_sklad.locations dst ON dst.id=t.destination_location_id
                           JOIN qr_sklad.stock_events ev ON ev.id=t.created_event_id
                           LEFT JOIN qr_sklad.transfer_lines tl ON tl.transfer_id=t.id
                           WHERE (%s::text IS NULL OR t.status=%s)
                             AND (%s::uuid IS NULL OR t.id<%s::uuid)
                           GROUP BY t.id,src.address,dst.address,ev.recorded_at
                           ORDER BY t.id DESC LIMIT %s""",
                        (status, status, after_id, after_id, limit + 1),
                    ).fetchall()
                has_more = len(rows) > limit
                rows = rows[:limit]
                items = [{
                    "id":str(r[0]),"status":r[1],"source_location_id":str(r[2]),
                    "source_location":r[3],"destination_location_id":str(r[4]),
                    "destination_location":r[5],"created_by":str(r[6]) if r[6] else None,
                    "created_at":r[7],"dispatched_at":r[8],"completed_at":r[9],
                    "line_count":r[10],"planned_quantity":format(r[11],"f"),
                    "dispatched_quantity":format(r[12],"f"),"received_quantity":format(r[13],"f"),
                    "remaining_in_transit":format(r[12]-r[13],"f"),
                    "quantity_reversed":format(r[14],"f"),
                    "available_to_reverse":format(r[13]-r[14],"f"),
                } for r in rows]
                return self._respond(start_response, 200, {
                    "items":items,"next_cursor":items[-1]["id"] if has_more and items else None
                }, request_id)

            if method == "GET" and path.startswith("/v1/transfers/") and len(path.split("/")) == 4:
                self._require_any(auth, {"stock.read", "transfer.manage"})
                try:
                    transfer_id = uuid.UUID(path.split("/")[3])
                except ValueError as exc:
                    raise APIError(400, "invalid_transfer_id", "transfer_id must be a UUID") from exc
                query = parse_qs(environ.get("QUERY_STRING", ""))
                try:
                    limit = int(query.get("limit", ["100"])[0])
                    after_line_no = int(query["after_line_no"][0]) if query.get("after_line_no") else None
                except (TypeError, ValueError, KeyError) as exc:
                    raise APIError(400, "invalid_transfer_cursor", "invalid transfer line limit or cursor") from exc
                if not 1 <= limit <= 200 or (after_line_no is not None and after_line_no < 0):
                    raise APIError(400, "invalid_transfer_cursor", "limit must be 1..200 and after_line_no non-negative")
                with self.connect() as conn:
                    transfer = conn.execute(
                        """SELECT t.id,t.status,t.source_location_id,src.address,
                                  t.destination_location_id,dst.address,t.transit_location_id,tr.address,
                                  t.created_by,ev.recorded_at,t.dispatched_at,t.completed_at
                           FROM qr_sklad.transfers t
                           JOIN qr_sklad.locations src ON src.id=t.source_location_id
                           JOIN qr_sklad.locations dst ON dst.id=t.destination_location_id
                           JOIN qr_sklad.locations tr ON tr.id=t.transit_location_id
                           JOIN qr_sklad.stock_events ev ON ev.id=t.created_event_id
                           WHERE t.id=%s""",
                        (transfer_id,),
                    ).fetchone()
                    if transfer is None:
                        raise APIError(404, "transfer_not_found", "transfer not found")
                    lines = conn.execute(
                        """SELECT tl.id,tl.line_no,tl.product_id,p.internal_code,p.name,
                                  tl.planned_quantity,tl.quantity_dispatched,tl.quantity_received,tl.quantity_reversed
                           FROM qr_sklad.transfer_lines tl
                           JOIN qr_sklad.products p ON p.id=tl.product_id
                           WHERE tl.transfer_id=%s AND (%s::integer IS NULL OR tl.line_no>%s)
                           ORDER BY tl.line_no,tl.id LIMIT %s""",
                        (transfer_id, after_line_no, after_line_no, limit + 1),
                    ).fetchall()
                has_more = len(lines) > limit
                lines = lines[:limit]
                next_after_line_no = lines[-1][1] if has_more and lines else None
                return self._respond(start_response, 200, {
                    "transfer":{
                        "id":str(transfer[0]),"status":transfer[1],
                        "source_location_id":str(transfer[2]),"source_location":transfer[3],
                        "destination_location_id":str(transfer[4]),"destination_location":transfer[5],
                        "transit_location_id":str(transfer[6]),"transit_location":transfer[7],
                        "created_by":str(transfer[8]) if transfer[8] else None,"created_at":transfer[9],
                        "dispatched_at":transfer[10],"completed_at":transfer[11],
                    },
                    "lines":[{
                        "id":str(r[0]),"line_no":r[1],"product_id":str(r[2]),
                        "internal_code":r[3],"product":r[4],
                        "planned_quantity":format(r[5],"f"),
                        "dispatched_quantity":format(r[6],"f"),
                        "received_quantity":format(r[7],"f"),
                        "remaining_in_transit":format(r[6]-r[7],"f"),
                        "quantity_reversed":format(r[8],"f"),
                        "available_to_reverse":format(r[7]-r[8],"f"),
                    } for r in lines],
                    "next_after_line_no":next_after_line_no,
                }, request_id)

            if method == "GET" and path == "/v1/reservations":
                self._require_any(auth, {"stock.read", "stock.reserve"})
                query = parse_qs(environ.get("QUERY_STRING", ""))
                try:
                    limit = int(query.get("limit", ["50"])[0])
                    after_id = uuid.UUID(query["after"][0]) if query.get("after") else None
                except (TypeError, ValueError, KeyError) as exc:
                    raise APIError(400, "invalid_reservation_cursor", "invalid reservation limit or cursor") from exc
                if not 1 <= limit <= 100:
                    raise APIError(400, "invalid_limit", "limit must be between 1 and 100")
                status = query.get("status", [None])[0]
                if status is not None and status not in {"active", "partially_fulfilled", "fulfilled", "released", "cancelled"}:
                    raise APIError(400, "invalid_reservation_status", "unsupported reservation status")
                with self.connect() as conn:
                    rows = conn.execute(
                        """SELECT r.id,r.status,r.purpose_type,r.purpose_ref,r.created_by,r.created_at,r.closed_at,
                                  count(rl.id),coalesce(sum(rl.quantity),0),coalesce(sum(rl.remaining_quantity),0)
                           FROM qr_sklad.reservations r
                           LEFT JOIN qr_sklad.reservation_lines rl ON rl.reservation_id=r.id
                           WHERE (%s::text IS NULL OR r.status=%s)
                             AND (%s::uuid IS NULL OR r.id<%s::uuid)
                           GROUP BY r.id ORDER BY r.id DESC LIMIT %s""",
                        (status, status, after_id, after_id, limit + 1),
                    ).fetchall()
                has_more = len(rows) > limit
                rows = rows[:limit]
                items = [{
                    "id":str(r[0]),"status":r[1],"purpose_type":r[2],"purpose_ref":r[3],
                    "created_by":str(r[4]) if r[4] else None,"created_at":r[5],"closed_at":r[6],
                    "line_count":r[7],"quantity":format(r[8],"f"),
                    "remaining_quantity":format(r[9],"f"),
                } for r in rows]
                return self._respond(start_response, 200, {
                    "items":items,"next_cursor":items[-1]["id"] if has_more and items else None
                }, request_id)

            if method == "GET" and path.startswith("/v1/reservations/") and len(path.split("/")) == 4:
                self._require_any(auth, {"stock.read", "stock.reserve"})
                try:
                    reservation_id = uuid.UUID(path.split("/")[3])
                except ValueError as exc:
                    raise APIError(400, "invalid_reservation_id", "reservation_id must be a UUID") from exc
                query = parse_qs(environ.get("QUERY_STRING", ""))
                try:
                    limit = int(query.get("limit", ["100"])[0])
                    after_line_no = int(query["after_line_no"][0]) if query.get("after_line_no") else None
                except (TypeError, ValueError, KeyError) as exc:
                    raise APIError(400, "invalid_reservation_cursor", "invalid reservation line limit or cursor") from exc
                if not 1 <= limit <= 200 or (after_line_no is not None and after_line_no < 0):
                    raise APIError(400, "invalid_reservation_cursor", "limit must be 1..200 and after_line_no non-negative")
                with self.connect() as conn:
                    reservation = conn.execute(
                        """SELECT id,status,purpose_type,purpose_ref,created_by,created_at,closed_at
                           FROM qr_sklad.reservations WHERE id=%s""",
                        (reservation_id,),
                    ).fetchone()
                    if reservation is None:
                        raise APIError(404, "reservation_not_found", "reservation not found")
                    lines = conn.execute(
                        """SELECT rl.id,rl.line_no,rl.stock_balance_id,rl.product_id,p.internal_code,p.name,
                                  b.location_id,l.address,b.lot_id,b.quality_status,b.section_code,
                                  rl.quantity,rl.remaining_quantity
                           FROM qr_sklad.reservation_lines rl
                           JOIN qr_sklad.stock_balances b ON b.id=rl.stock_balance_id
                           JOIN qr_sklad.products p ON p.id=rl.product_id
                           JOIN qr_sklad.locations l ON l.id=b.location_id
                           WHERE rl.reservation_id=%s AND (%s::integer IS NULL OR rl.line_no>%s)
                           ORDER BY rl.line_no,rl.id LIMIT %s""",
                        (reservation_id, after_line_no, after_line_no, limit + 1),
                    ).fetchall()
                has_more = len(lines) > limit
                lines = lines[:limit]
                next_after_line_no = lines[-1][1] if has_more and lines else None
                return self._respond(start_response, 200, {
                    "reservation":{
                        "id":str(reservation[0]),"status":reservation[1],"purpose_type":reservation[2],
                        "purpose_ref":reservation[3],"created_by":str(reservation[4]) if reservation[4] else None,
                        "created_at":reservation[5],"closed_at":reservation[6],
                    },
                    "lines":[{
                        "id":str(r[0]),"line_no":r[1],"stock_balance_id":str(r[2]),
                        "product_id":str(r[3]),"internal_code":r[4],"product":r[5],
                        "location_id":str(r[6]),"location":r[7],"lot_id":str(r[8]) if r[8] else None,
                        "quality_status":r[9],"section_code":r[10],
                        "quantity":format(r[11],"f"),"remaining_quantity":format(r[12],"f"),
                    } for r in lines],
                    "next_after_line_no":next_after_line_no,
                }, request_id)

            if method == "GET" and path == "/v1/stock-holds":
                self._require_any(auth, {"stock.hold.manage", "stock.hold.inspect", "stock.hold.dispose"})
                with self.connect() as conn:
                    rows = conn.execute(
                        """SELECT h.id,h.stock_balance_id,h.quantity,h.status,h.source_type,h.source_ref,h.reason,
                                  h.created_by,h.created_at,h.inspected_by,h.inspected_at,h.inspection_notes,
                                  b.product_id,p.internal_code,p.name,b.location_id,l.address
                           FROM qr_sklad.stock_holds h
                           JOIN qr_sklad.stock_balances b ON b.id=h.stock_balance_id
                           JOIN qr_sklad.products p ON p.id=b.product_id
                           JOIN qr_sklad.locations l ON l.id=b.location_id
                           ORDER BY h.created_at DESC,h.id LIMIT 200""").fetchall()
                return self._respond(start_response, 200, {"items":[
                    {"id":str(r[0]),"stock_balance_id":str(r[1]),"quantity":format(r[2],"f"),
                     "status":r[3],"source_type":r[4],"source_ref":r[5],"reason":r[6],
                     "created_by":str(r[7]),"created_at":r[8],"inspected_by":str(r[9]) if r[9] else None,
                     "inspected_at":r[10],"inspection_notes":r[11],"product_id":str(r[12]),
                     "internal_code":r[13],"product":r[14],"location_id":str(r[15]),"location":r[16]}
                    for r in rows]}, request_id)
            if method == "GET" and path.startswith("/v1/inventory/risk-profiles/") and path.endswith("/rules"):
                self._require(auth, "inventory.risk.manage")
                profile_id = uuid.UUID(path.split("/")[4])
                query = parse_qs(environ.get("QUERY_STRING", ""))
                try:
                    version = int(query.get("version", ["0"])[0])
                except (TypeError, ValueError):
                    raise APIError(400, "invalid_version", "version must be a positive integer")
                if version < 1:
                    raise APIError(400, "invalid_version", "version must be a positive integer")
                with self.connect() as conn:
                    rows = conn.execute(
                        """SELECT id,rule_key,scope_type,product_id,location_id,percentage_threshold,
                                  zero_system_absolute_threshold,severity,variance_direction,priority,
                                  require_review,requires_evidence,created_by,created_at
                           FROM qr_sklad.inventory_risk_rules
                           WHERE profile_id=%s AND profile_version=%s
                           ORDER BY priority DESC,rule_key""",
                        (profile_id,version)).fetchall()
                return self._respond(start_response, 200, {"items":[
                    {"id":str(r[0]),"rule_key":r[1],"scope_type":r[2],
                     "product_id":str(r[3]) if r[3] else None,"location_id":str(r[4]) if r[4] else None,
                     "percentage_threshold":str(r[5]) if r[5] is not None else None,
                     "zero_system_absolute_threshold":str(r[6]) if r[6] is not None else None,
                     "severity":r[7],"variance_direction":r[8],"priority":r[9],
                     "require_review":r[10],"requires_evidence":r[11],
                     "created_by":str(r[12]),"created_at":r[13]} for r in rows]}, request_id)
            if method == "GET" and path == "/v1/inventory/risk-profiles":
                self._require_any(auth, {"inventory.risk.manage", "inventory.count", "inventory.review"})
                with self.connect() as conn:
                    rows = conn.execute(
                        """SELECT p.id,p.profile_key,p.display_name,p.description,p.is_active,p.active_version,
                                  v.percentage_threshold,v.zero_system_absolute_threshold,v.require_independent_review,
                                  v.require_evidence,v.created_at
                           FROM qr_sklad.inventory_risk_profiles p
                           LEFT JOIN qr_sklad.inventory_risk_profile_versions v
                             ON v.profile_id=p.id AND v.version=p.active_version
                           ORDER BY p.profile_key"""
                    ).fetchall()
                return self._respond(start_response, 200, {"items":[
                    {"id":str(r[0]),"profile_key":r[1],"display_name":r[2],"description":r[3],
                     "is_active":r[4],"active_version":r[5],
                     "percentage_threshold":str(r[6]) if r[6] is not None else None,
                     "zero_system_absolute_threshold":str(r[7]) if r[7] is not None else None,
                     "require_independent_review":r[8],"require_evidence":r[9],"version_created_at":r[10]}
                    for r in rows]}, request_id)
            if method == "GET" and path == "/v1/inventory":
                self._require_any(auth, {"inventory.count", "inventory.review", "inventory.post"})
                query = parse_qs(environ.get("QUERY_STRING", ""))
                try:
                    limit = int(query.get("limit", ["50"])[0])
                except (TypeError, ValueError) as exc:
                    raise APIError(400, "invalid_limit", "limit must be between 1 and 100") from exc
                if not 1 <= limit <= 100:
                    raise APIError(400, "invalid_limit", "limit must be between 1 and 100")
                status = query.get("status", [None])[0]
                if status is not None and status not in {"draft", "in_progress", "counted", "reviewed", "posted", "cancelled"}:
                    raise APIError(400, "invalid_inventory_status", "unsupported inventory session status")
                with self.connect() as conn:
                    rows = conn.execute(
                        """SELECT s.id,s.status,s.started_by,s.reviewed_by,s.started_at,s.completed_at,
                                  s.created_at,s.notes,count(il.id),
                                  count(*) FILTER (WHERE il.id IS NOT NULL AND il.counted_quantity IS NULL),
                                  count(*) FILTER (WHERE il.id IS NOT NULL AND il.counted_quantity IS NOT NULL
                                                   AND il.discrepancy<>0)
                           FROM qr_sklad.inventory_sessions s
                           LEFT JOIN qr_sklad.inventory_lines il ON il.session_id=s.id
                           WHERE (%s::text IS NULL OR s.status=%s)
                           GROUP BY s.id ORDER BY s.created_at DESC,s.id LIMIT %s""",
                        (status, status, limit),
                    ).fetchall()
                return self._respond(start_response, 200, {"items": [
                    {"id":str(r[0]),"status":r[1],"started_by":str(r[2]) if r[2] else None,
                     "reviewed_by":str(r[3]) if r[3] else None,"started_at":r[4],
                     "completed_at":r[5],"created_at":r[6],"notes":r[7],
                     "line_count":r[8],"uncounted_line_count":r[9],"discrepancy_line_count":r[10]}
                    for r in rows]}, request_id)

            if method == "GET" and path.startswith("/v1/inventory/") and path.endswith("/decisions"):
                self._require_any(auth, {"inventory.count", "inventory.review", "inventory.post"})
                session_id = uuid.UUID(path.split("/")[3])
                with self.connect() as conn:
                    rows = conn.execute(
                        """SELECT d.id,d.decision,d.actor_user_id,d.notes,d.line_id,d.count_revision,
                                  d.evidence,d.created_at
                           FROM qr_sklad.inventory_review_decisions d
                           WHERE d.session_id=%s ORDER BY d.created_at,d.id""",
                        (session_id,)).fetchall()
                return self._respond(start_response, 200, {"items":[
                    {"id":str(r[0]),"decision":r[1],"actor_user_id":str(r[2]),"notes":r[3],
                     "line_id":str(r[4]) if r[4] else None,"count_revision":r[5],
                     "evidence":r[6],"created_at":r[7]} for r in rows]}, request_id)
            if method == "GET" and path.startswith("/v1/inventory/") and path.endswith("/history"):
                self._require_any(auth, {"inventory.count", "inventory.review", "inventory.post"})
                session_id = uuid.UUID(path.split("/")[3])
                with self.connect() as conn:
                    rows = conn.execute(
                        """SELECT h.id,h.line_id,h.revision,h.previous_quantity,h.counted_quantity,
                                  h.actor_user_id,h.reason,h.recorded_at
                           FROM qr_sklad.inventory_line_count_history h
                           WHERE h.session_id=%s ORDER BY h.line_id,h.revision""",
                        (session_id,)).fetchall()
                return self._respond(start_response, 200, {"items":[
                    {"id":r[0],"line_id":str(r[1]),"revision":r[2],
                     "previous_quantity":format(r[3],"f") if r[3] is not None else None,
                     "counted_quantity":format(r[4],"f"),"actor_user_id":str(r[5]),
                     "reason":r[6],"recorded_at":r[7]} for r in rows]}, request_id)
            if method == "GET" and path.startswith("/v1/inventory/") and len(path.split("/")) == 4:
                self._require_any(auth, {"inventory.count", "inventory.review", "inventory.post"})
                try:
                    session_id = uuid.UUID(path.split("/")[3])
                except ValueError as exc:
                    raise APIError(400, "invalid_inventory_session_id", "session_id must be a UUID") from exc
                query = parse_qs(environ.get("QUERY_STRING", ""))
                try:
                    limit = int(query.get("limit", ["100"])[0])
                    after_line_no = int(query["after_line_no"][0]) if query.get("after_line_no") else None
                except (TypeError, ValueError, KeyError) as exc:
                    raise APIError(400, "invalid_inventory_cursor", "invalid inventory line limit or cursor") from exc
                if not 1 <= limit <= 200 or (after_line_no is not None and after_line_no < 0):
                    raise APIError(400, "invalid_inventory_cursor", "limit must be 1..200 and after_line_no non-negative")
                with self.connect() as conn:
                    session = conn.execute(
                        """SELECT id,status,started_by,reviewed_by,started_at,completed_at,created_at,notes,
                                  risk_profile_id,risk_profile_version,risk_policy_snapshot,
                                  cancelled_by,cancelled_at,cancellation_reason
                           FROM qr_sklad.inventory_sessions WHERE id=%s""",
                        (session_id,),
                    ).fetchone()
                    if session is None:
                        raise APIError(404, "inventory_session_not_found", "inventory session not found")
                    lines = conn.execute(
                        """SELECT il.id,il.line_no,il.stock_balance_id,b.product_id,p.internal_code,p.name,
                                  b.location_id,l.address,il.system_quantity,il.counted_quantity,
                                  il.discrepancy,il.counted_by,il.counted_at,il.count_revision,
                                  il.risk_percentage,il.requires_independent_review,il.risk_rule_id,il.risk_severity,il.requires_evidence
                           FROM qr_sklad.inventory_lines il
                           JOIN qr_sklad.stock_balances b ON b.id=il.stock_balance_id
                           JOIN qr_sklad.products p ON p.id=b.product_id
                           JOIN qr_sklad.locations l ON l.id=b.location_id
                           WHERE il.session_id=%s AND (%s::integer IS NULL OR il.line_no>%s)
                           ORDER BY il.line_no,il.id LIMIT %s""",
                        (session_id, after_line_no, after_line_no, limit + 1),
                    ).fetchall()
                has_more = len(lines) > limit
                lines = lines[:limit]
                next_after_line_no = lines[-1][1] if has_more and lines else None
                return self._respond(start_response, 200, {
                    "session": {"id":str(session[0]),"status":session[1],
                        "started_by":str(session[2]) if session[2] else None,
                        "reviewed_by":str(session[3]) if session[3] else None,
                        "started_at":session[4],"completed_at":session[5],
                        "created_at":session[6],"notes":session[7],
                        "risk_profile_id":str(session[8]) if session[8] else None,
                        "risk_profile_version":session[9],"risk_policy_snapshot":session[10],
                        "cancelled_by":str(session[11]) if session[11] else None,
                        "cancelled_at":session[12],"cancellation_reason":session[13]},
                    "lines": [{"id":str(r[0]),"line_no":r[1],"stock_balance_id":str(r[2]),
                        "product_id":str(r[3]),"internal_code":r[4],"product":r[5],
                        "location_id":str(r[6]),"location":r[7],
                        "system_quantity":format(r[8],"f"),
                        "counted_quantity":format(r[9],"f") if r[9] is not None else None,
                        "discrepancy":format(r[10],"f"),
                        "counted_by":str(r[11]) if r[11] else None,"counted_at":r[12],
                        "count_revision":r[13],"risk_percentage":str(r[14]) if r[14] is not None else None,
                        "requires_independent_review":r[15],
                        "risk_rule_id":str(r[16]) if r[16] else None,"risk_severity":r[17],
                        "requires_evidence":r[18]}
                        for r in lines],
                    "next_after_line_no": next_after_line_no}, request_id)

            if method == "GET" and path == "/v1/stock":
                self._require(auth, "stock.read")
                query = parse_qs(environ.get("QUERY_STRING", ""))
                limit = int(query.get("limit", ["50"])[0])
                if not 1 <= limit <= 200:
                    raise APIError(400, "invalid_limit", "limit must be between 1 and 200")
                after = query.get("after", [None])[0]
                after_id = uuid.UUID(after) if after else None
                with self.connect() as conn:
                    rows = conn.execute(
                        """SELECT b.id,b.product_id,p.internal_code,p.name,b.location_id,l.address,
                                  b.lot_id,b.quality_status,b.section_code,b.quantity,b.reserved_quantity,p.base_unit,p.quantity_precision
                           FROM qr_sklad.stock_balances b
                           JOIN qr_sklad.products p ON p.id=b.product_id
                           JOIN qr_sklad.locations l ON l.id=b.location_id
                           WHERE (%s::uuid IS NULL OR b.id>%s::uuid)
                           ORDER BY b.id LIMIT %s""", (after_id, after_id, limit + 1)).fetchall()
                has_more = len(rows) > limit
                rows = rows[:limit]
                items = [{"id":str(x[0]),"product_id":str(x[1]),"internal_code":x[2],"product":x[3],
                          "location_id":str(x[4]),"location":x[5],"lot_id":str(x[6]) if x[6] else None,
                          "quality_status":x[7],"section_code":x[8],"quantity":format(x[9],"f"),
                          "reserved_quantity":format(x[10],"f"),"unit":x[11],"quantity_precision":x[12]} for x in rows]
                return self._respond(start_response, 200, {
                    "items":items,"next_cursor":items[-1]["id"] if has_more and items else None}, request_id)
            if method == "GET" and path == "/v1/admin/users":
                self._require(auth, "admin.users")
                query = parse_qs(environ.get("QUERY_STRING", ""), keep_blank_values=True)
                try:
                    limit = int(query.get("limit", ["100"])[0])
                except (TypeError, ValueError):
                    raise APIError(400, "invalid_limit", "limit must be an integer between 1 and 200")
                if not 1 <= limit <= 200:
                    raise APIError(400, "invalid_limit", "limit must be an integer between 1 and 200")
                after_value = query.get("after", [None])[0]
                try:
                    after_id = uuid.UUID(after_value) if after_value else None
                except (TypeError, ValueError):
                    raise APIError(400, "invalid_cursor", "after must be a user UUID")
                with self.connect() as conn:
                    rows = conn.execute(
                        """SELECT u.id,u.login,u.display_name,u.is_active,u.created_at,
                                  COALESCE(array_agg(r.role_key ORDER BY r.role_key)
                                    FILTER (WHERE r.role_key IS NOT NULL), ARRAY[]::text[])
                           FROM qr_sklad.app_users u
                           LEFT JOIN qr_sklad.user_roles ur ON ur.user_id=u.id
                           LEFT JOIN qr_sklad.roles r ON r.id=ur.role_id
                           WHERE (%s::uuid IS NULL OR u.id>%s::uuid)
                           GROUP BY u.id,u.login,u.display_name,u.is_active,u.created_at
                           ORDER BY u.id LIMIT %s""",
                        (after_id, after_id, limit + 1)).fetchall()
                has_more = len(rows) > limit
                rows = rows[:limit]
                items = [{
                    "user_id": str(row[0]), "login": row[1], "display_name": row[2],
                    "is_active": row[3], "created_at": row[4],
                    "roles": row[5],
                } for row in rows]
                return self._respond(start_response, 200, {
                    "items": items,
                    "next_cursor": items[-1]["user_id"] if has_more and items else None,
                }, request_id)
            if method == "POST" and path.startswith("/v1/admin/users/") and path.endswith("/deactivate"):
                self._require(auth, "admin.users")
                target_id = uuid.UUID(path.split("/")[4])
                result = self._deactivate_user(auth, target_id, ip)
                return self._respond(start_response, 200, result, request_id)
            if method == "POST" and path.startswith("/v1/admin/users/") and path.endswith("/permissions"):
                self._require(auth, "admin.users")
                parts = path.split("/")
                if len(parts) != 6:
                    raise APIError(404, "not_found", "route not found")
                target_id = uuid.UUID(parts[4])
                permission_key = body.get("permission_key")
                action = body.get("action")
                if permission_key != "inventory.risk.manage" or action not in {"grant", "revoke"}:
                    raise APIError(422, "invalid_permission_change",
                                   "only inventory.risk.manage may be individually granted or revoked here")
                with self.connect() as conn:
                    target = conn.execute("SELECT id FROM qr_sklad.app_users WHERE id=%s FOR UPDATE",
                                          (target_id,)).fetchone()
                    if target is None:
                        raise APIError(404, "user_not_found", "user not found")
                    if action == "grant":
                        conn.execute(
                            """INSERT INTO qr_sklad.user_permission_overrides
                                 (user_id,permission_key,effect,granted_by)
                               VALUES(%s,%s,'grant',%s)
                               ON CONFLICT(user_id,permission_key) WHERE revoked_at IS NULL
                               DO UPDATE SET effect='grant',granted_by=EXCLUDED.granted_by,
                                             created_at=now(),revoked_at=NULL""",
                            (target_id, permission_key, auth["user_id"]))
                    else:
                        conn.execute(
                            """UPDATE qr_sklad.user_permission_overrides SET revoked_at=now()
                               WHERE user_id=%s AND permission_key=%s AND revoked_at IS NULL""",
                            (target_id, permission_key))
                    self._audit_security(conn, "admin.user_permission_changed", user_id=auth["user_id"],
                                         login_hash=None, source_ip=ip,
                                         details={"target_user_id":str(target_id),
                                                  "permission_key":permission_key,"action":action})
                return self._respond(start_response, 200,
                    {"user_id":str(target_id),"permission_key":permission_key,"action":action}, request_id)
            if method == "POST" and path == "/v1/admin/users":
                self._require(auth, "admin.users")
                result = self._create_user(auth, body, ip)
                return self._respond(start_response, 201, result, request_id)
            if method == "GET" and path == "/v1/admin/reconciliation/detail":
                self._require(auth, "integration.reconcile.read")
                report = run_reconciliation(self.connect, sample_limit=50)
                return self._respond(start_response, 200, report, request_id)
            if method == "GET" and path == "/v1/admin/reconciliation/locations":
                self._require(auth, "integration.reconcile.read")
                query = parse_qs(environ.get("QUERY_STRING", ""))
                location_value = query.get("location_id", [None])[0]
                limit = int(query.get("limit", ["200"])[0])
                if not 1 <= limit <= 500:
                    raise APIError(400, "invalid_limit", "limit must be between 1 and 500")
                report = run_location_reconciliation(
                    self.connect, location_id=location_value, sample_limit=limit)
                return self._respond(start_response, 200, report, request_id)
            if method == "GET" and path == "/v1/admin/reconciliation":
                self._require(auth, "integration.reconcile.read")
                with self.connect() as conn:
                    inbox = conn.execute(
                        "SELECT status,count(*),min(received_at) FROM qr_sklad.integration_inbox GROUP BY status ORDER BY status"
                    ).fetchall()
                    outbox = conn.execute(
                        "SELECT status,count(*),min(created_at) FROM qr_sklad.integration_outbox GROUP BY status ORDER BY status"
                    ).fetchall()
                    expired = conn.execute(
                        """SELECT
                          (SELECT count(*) FROM qr_sklad.integration_inbox WHERE status='processing' AND lease_until<=now()) +
                          (SELECT count(*) FROM qr_sklad.integration_outbox WHERE status='processing' AND lease_until<=now())"""
                    ).fetchone()[0]
                    overdue = conn.execute("SELECT count(*) FROM qr_sklad.custody_records WHERE status='overdue'").fetchone()[0]
                return self._respond(start_response, 200, {
                    "inbox":[{"status":x[0],"count":x[1],"oldest_at":x[2]} for x in inbox],
                    "outbox":[{"status":x[0],"count":x[1],"oldest_at":x[2]} for x in outbox],
                    "expired_leases":expired,"overdue_custody":overdue}, request_id)
            if method == "POST" and path.startswith("/v1/admin/dlq/"):
                self._require(auth, "integration.dlq.replay")
                key = environ.get("HTTP_IDEMPOTENCY_KEY")
                if not key or not key.strip() or len(key) > 200:
                    raise APIError(400, "idempotency_key_required", "Idempotency-Key header is required")
                parts = path.split("/")
                if len(parts) != 7 or parts[4] not in {"inbox","outbox"} or parts[6] != "replay":
                    raise APIError(404, "not_found", "route not found")
                message_id = uuid.UUID(parts[5])
                target = parts[4]
                function = "replay_inbox_dead_letter" if target == "inbox" else "replay_outbox_dead_letter"
                reason = body.get("reason")
                if not isinstance(reason, str) or not reason.strip() or len(reason.strip()) > 1000:
                    raise APIError(400, "replay_reason_required", "A replay reason of 1..1000 characters is required")
                def replay_operation(conn):
                    conn.execute(f"SELECT qr_sklad.{function}(%s,%s,%s)",
                                 (message_id, auth["user_id"], reason.strip()))
                    return ({"accepted":True,"message_id":str(message_id),"queue":target,
                             "status":"retry","reason":reason.strip()}, None)
                replay_result = execute_idempotent(
                    self.connect, scope=f"user:{auth['user_id']}", idempotency_key=key,
                    command_type=f"integration.dlq.replay_{target}.v1",
                    payload={"message_id":str(message_id),"reason":reason.strip()}, operation=replay_operation)
                return self._respond(start_response, 202, {
                    "result":dict(replay_result.response),"replayed":replay_result.replayed}, request_id)
            if method == "GET" and path == "/v1/admin/access-policies":
                self._require(auth, "admin.users")
                result = self._get_access_policies()
                return self._respond(start_response, 200, result, request_id)
            if method == "PUT" and path == "/v1/admin/access-policies":
                self._require(auth, "admin.users")
                result = self._set_access_policies(auth, body, ip)
                return self._respond(start_response, 200, result, request_id)
            if method == "PUT" and path.startswith("/v1/admin/users/") and path.endswith("/access"):
                self._require(auth, "admin.users")
                target_id = uuid.UUID(path.split("/")[4])
                result = self._set_user_access(auth, target_id, body, ip)
                return self._respond(start_response, 200, result, request_id)
            role_parts = path.split("/")
            if len(role_parts) == 7 and role_parts[:4] == ["", "v1", "admin", "users"] and role_parts[5] == "roles" and method in {"POST", "DELETE"}:
                self._require(auth, "admin.users")
                target_id = uuid.UUID(role_parts[4])
                result = self._change_user_role(auth, target_id, role_parts[6], "grant" if method == "POST" else "revoke", ip)
                return self._respond(start_response, 200, result, request_id)
            if method == "PUT" and path.startswith("/v1/admin/users/") and path.endswith("/roles"):
                self._require(auth, "admin.users")
                target_id = uuid.UUID(path.split("/")[4])
                result = self._set_user_roles(auth, target_id, body, ip)
                return self._respond(start_response, 200, result, request_id)
            key = environ.get("HTTP_IDEMPOTENCY_KEY")
            if method == "POST" and path.startswith("/v1/"):
                if not key or len(key) > 200 or not key.strip():
                    raise APIError(400, "idempotency_key_required", "Idempotency-Key header is required")
                scope = f"user:{auth['user_id']}"
                actor = auth["user_id"]
                result = None
                if path == "/v1/projects":
                    self._require(auth, "project.plan.prepare")
                    code, name = body.get("project_code"), body.get("name")
                    if not isinstance(code,str) or not isinstance(name,str):
                        raise APIError(422,"invalid_project","project_code and name are required")
                    payload = {"project_code":code,"name":name,"description":body.get("description","")}
                    result = self._run_sql_idempotent(scope=scope,idempotency_key=key,
                        command_type="project.create.v1",payload=payload,
                        statement="SELECT qr_sklad.create_project(%s,%s,%s,%s)",
                        params=(code,name,payload["description"],actor),response_key="project_id")
                elif path.startswith("/v1/projects/") and path.endswith("/plan-versions"):
                    self._require(auth,"project.plan.prepare")
                    project_id=uuid.UUID(path.split("/")[3])
                    title,summary=body.get("title"),body.get("summary","")
                    if not isinstance(title,str):
                        raise APIError(422,"invalid_plan","title is required")
                    payload={"project_id":str(project_id),"title":title,"summary":summary}
                    result=self._run_sql_idempotent(scope=scope,idempotency_key=key,
                        command_type="project.plan_version.create.v1",payload=payload,
                        statement="SELECT qr_sklad.create_project_plan_version(%s,%s,%s,%s)",
                        params=(project_id,title,summary,actor),response_key="plan_version_id")
                elif path.startswith("/v1/project-plan-versions/") and path.endswith("/items"):
                    self._require(auth,"project.plan.prepare")
                    plan_id=uuid.UUID(path.split("/")[3])
                    try:
                        line_no=int(body.get("line_no")); sequence_no=int(body.get("sequence_no",1))
                    except (TypeError,ValueError):
                        raise APIError(422,"invalid_plan_item","line_no and sequence_no must be integers")
                    title,stage_key=body.get("title"),body.get("stage_key")
                    if not isinstance(title,str) or not isinstance(stage_key,str):
                        raise APIError(422,"invalid_plan_item","title and stage_key are required")
                    start,finish=body.get("planned_start"),body.get("planned_finish")
                    for value in (start,finish):
                        if value is not None and not isinstance(value,str):
                            raise APIError(422,"invalid_plan_date","planned dates must be ISO date strings")
                    payload={"plan_version_id":str(plan_id),"line_no":line_no,"stage_key":stage_key,
                        "title":title,"description":body.get("description",""),"sequence_no":sequence_no,
                        "planned_start":start,"planned_finish":finish}
                    result=self._run_sql_idempotent(scope=scope,idempotency_key=key,
                        command_type="project.plan_item.add.v1",payload=payload,
                        statement="SELECT qr_sklad.add_project_plan_item(%s,%s,%s,%s,%s,%s,%s::date,%s::date,%s)",
                        params=(plan_id,line_no,stage_key,title,payload["description"],sequence_no,start,finish,actor),
                        response_key="plan_item_id")

                elif path.startswith("/v1/project-plan-items/") and path.endswith("/update"):
                    self._require(auth,"project.plan.prepare")
                    try:
                        item_id=uuid.UUID(path.split("/")[3])
                        line_no=int(body.get("line_no")); sequence_no=int(body.get("sequence_no"))
                    except (TypeError,ValueError):
                        raise APIError(422,"invalid_plan_item","item_id, line_no and sequence_no are required")
                    stage_key,title,description=body.get("stage_key"),body.get("title"),body.get("description")
                    if not all(isinstance(v,str) for v in (stage_key,title,description)):
                        raise APIError(422,"invalid_plan_item","stage_key, title and description must be strings")
                    start,finish=body.get("planned_start"),body.get("planned_finish")
                    try:
                        start=date.fromisoformat(start) if start is not None else None
                        finish=date.fromisoformat(finish) if finish is not None else None
                    except (TypeError,ValueError):
                        raise APIError(422,"invalid_plan_date","planned dates must be ISO date strings")
                    payload={"item_id":str(item_id),"line_no":line_no,"stage_key":stage_key,"title":title,
                        "description":description,"sequence_no":sequence_no,
                        "planned_start":start.isoformat() if start else None,
                        "planned_finish":finish.isoformat() if finish else None}
                    result=self._run_sql_idempotent(scope=scope,idempotency_key=key,
                        command_type="project.plan_item.update.v1",payload=payload,
                        statement="SELECT qr_sklad.update_project_plan_item(%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                        params=(item_id,line_no,stage_key,title,description,sequence_no,start,finish,actor))
                elif path.startswith("/v1/project-plan-items/") and path.endswith("/delete"):
                    self._require(auth,"project.plan.prepare")
                    try: item_id=uuid.UUID(path.split("/")[3])
                    except (TypeError,ValueError): raise APIError(400,"invalid_plan_item_id","item_id must be a UUID")
                    reason=body.get("reason")
                    if not isinstance(reason,str): raise APIError(422,"invalid_delete_reason","reason is required")
                    payload={"item_id":str(item_id),"reason":reason}
                    result=self._run_sql_idempotent(scope=scope,idempotency_key=key,
                        command_type="project.plan_item.delete.v1",payload=payload,
                        statement="SELECT qr_sklad.delete_project_plan_item(%s,%s,%s)",
                        params=(item_id,reason,actor))
                elif path.startswith("/v1/project-plan-versions/") and path.endswith("/submit"):
                    self._require(auth,"project.plan.prepare")
                    plan_id=uuid.UUID(path.split("/")[3]); payload={"plan_version_id":str(plan_id)}
                    result=self._run_sql_idempotent(scope=scope,idempotency_key=key,
                        command_type="project.plan.submit.v1",payload=payload,
                        statement="SELECT qr_sklad.submit_project_plan(%s,%s)",params=(plan_id,actor))
                elif path.startswith("/v1/project-plan-versions/") and path.endswith("/technical-review"):
                    self._require(auth,"project.plan.review")
                    plan_id=uuid.UUID(path.split("/")[3]); approved=body.get("approved"); notes=body.get("notes","")
                    if not isinstance(approved,bool) or not isinstance(notes,str):
                        raise APIError(422,"invalid_review","approved boolean and notes string are required")
                    payload={"plan_version_id":str(plan_id),"approved":approved,"notes":notes}
                    result=self._run_sql_idempotent(scope=scope,idempotency_key=key,
                        command_type="project.plan.review.v1",payload=payload,
                        statement="SELECT qr_sklad.review_project_plan(%s,%s,%s,%s)",
                        params=(plan_id,approved,notes,actor))
                elif path.startswith("/v1/project-plan-versions/") and path.endswith("/approve"):
                    self._require(auth,"project.plan.approve")
                    plan_id=uuid.UUID(path.split("/")[3]); payload={"plan_version_id":str(plan_id)}
                    result=self._run_sql_idempotent(scope=scope,idempotency_key=key,
                        command_type="project.plan.approve.v1",payload=payload,
                        statement="SELECT qr_sklad.approve_project_plan(%s,%s)",params=(plan_id,actor))
                elif path.startswith("/v1/projects/") and path.endswith("/bom-versions"):
                    self._require(auth,"project.bom.prepare")
                    project_id=uuid.UUID(path.split("/")[3])
                    try: plan_id=uuid.UUID(body.get("plan_version_id"))
                    except (TypeError,ValueError): raise APIError(422,"invalid_bom","plan_version_id is required")
                    title=body.get("title")
                    if not isinstance(title,str): raise APIError(422,"invalid_bom","title is required")
                    payload={"project_id":str(project_id),"plan_version_id":str(plan_id),"title":title}
                    result=self._run_sql_idempotent(scope=scope,idempotency_key=key,
                        command_type="project.bom_version.create.v1",payload=payload,
                        statement="SELECT qr_sklad.create_bom_version(%s,%s,%s,%s)",
                        params=(project_id,plan_id,title,actor),response_key="bom_version_id")
                elif path.startswith("/v1/bom-versions/") and path.endswith("/lines"):
                    self._require(auth,"project.bom.prepare")
                    bom_id=uuid.UUID(path.split("/")[3])
                    try: line_no=int(body.get("line_no")); product_id=uuid.UUID(body.get("product_id"))
                    except (TypeError,ValueError): raise APIError(422,"invalid_bom_line","line_no and product_id are required")
                    try: quantity=Decimal(str(body.get("required_quantity")))
                    except (InvalidOperation,TypeError,ValueError): raise APIError(422,"invalid_bom_line","required_quantity must be numeric")
                    stage_key=body.get("stage_key")
                    if stage_key is not None and not isinstance(stage_key,str):
                        raise APIError(422,"invalid_bom_line","stage_key must be a string or null")
                    notes=body.get("notes","")
                    payload={"bom_version_id":str(bom_id),"line_no":line_no,"product_id":str(product_id),
                        "stage_key":stage_key,"required_quantity":str(quantity),"notes":notes}
                    result=self._run_sql_idempotent(scope=scope,idempotency_key=key,
                        command_type="project.bom_line.add.v1",payload=payload,
                        statement="SELECT qr_sklad.add_bom_line(%s,%s,%s,%s,%s,%s,%s)",
                        params=(bom_id,line_no,product_id,stage_key,quantity,notes,actor),response_key="bom_line_id")

                elif path.startswith("/v1/bom-lines/") and path.endswith("/update"):
                    self._require(auth,"project.bom.prepare")
                    try:
                        line_id=uuid.UUID(path.split("/")[3])
                        line_no=int(body.get("line_no")); product_id=uuid.UUID(body.get("product_id"))
                        quantity=Decimal(str(body.get("required_quantity")))
                    except (TypeError,ValueError,InvalidOperation):
                        raise APIError(422,"invalid_bom_line","line_id, line_no, product_id and decimal quantity are required")
                    stage_key=body.get("stage_key"); notes=body.get("notes")
                    if (stage_key is not None and not isinstance(stage_key,str)) or not isinstance(notes,str):
                        raise APIError(422,"invalid_bom_line","stage_key must be a string or null and notes must be a string")
                    payload={"line_id":str(line_id),"line_no":line_no,"product_id":str(product_id),
                        "stage_key":stage_key,"required_quantity":str(quantity),"notes":notes}
                    result=self._run_sql_idempotent(scope=scope,idempotency_key=key,
                        command_type="project.bom_line.update.v1",payload=payload,
                        statement="SELECT qr_sklad.update_bom_line(%s,%s,%s,%s,%s,%s,%s)",
                        params=(line_id,line_no,product_id,stage_key,quantity,notes,actor))
                elif path.startswith("/v1/bom-lines/") and path.endswith("/delete"):
                    self._require(auth,"project.bom.prepare")
                    try: line_id=uuid.UUID(path.split("/")[3])
                    except (TypeError,ValueError): raise APIError(400,"invalid_bom_line_id","line_id must be a UUID")
                    reason=body.get("reason")
                    if not isinstance(reason,str): raise APIError(422,"invalid_delete_reason","reason is required")
                    payload={"line_id":str(line_id),"reason":reason}
                    result=self._run_sql_idempotent(scope=scope,idempotency_key=key,
                        command_type="project.bom_line.delete.v1",payload=payload,
                        statement="SELECT qr_sklad.delete_bom_line(%s,%s,%s)",
                        params=(line_id,reason,actor))
                elif path.startswith("/v1/bom-versions/") and path.endswith("/submit"):
                    self._require(auth,"project.bom.prepare")
                    bom_id=uuid.UUID(path.split("/")[3]); payload={"bom_version_id":str(bom_id)}
                    result=self._run_sql_idempotent(scope=scope,idempotency_key=key,
                        command_type="project.bom.submit.v1",payload=payload,
                        statement="SELECT qr_sklad.submit_bom_version(%s,%s)",params=(bom_id,actor))
                elif path.startswith("/v1/bom-versions/") and path.endswith("/technical-review"):
                    self._require(auth,"project.bom.review")
                    bom_id=uuid.UUID(path.split("/")[3]); approved=body.get("approved"); notes=body.get("notes","")
                    if not isinstance(approved,bool) or not isinstance(notes,str):
                        raise APIError(422,"invalid_review","approved boolean and notes string are required")
                    payload={"bom_version_id":str(bom_id),"approved":approved,"notes":notes}
                    result=self._run_sql_idempotent(scope=scope,idempotency_key=key,
                        command_type="project.bom.review.v1",payload=payload,
                        statement="SELECT qr_sklad.review_bom_version(%s,%s,%s,%s)",
                        params=(bom_id,approved,notes,actor))
                elif path.startswith("/v1/bom-versions/") and path.endswith("/approve"):
                    self._require(auth,"project.bom.approve")
                    bom_id=uuid.UUID(path.split("/")[3]); payload={"bom_version_id":str(bom_id)}
                    result=self._run_sql_idempotent(scope=scope,idempotency_key=key,
                        command_type="project.bom.approve.v1",payload=payload,
                        statement="SELECT qr_sklad.approve_bom_version(%s,%s)",params=(bom_id,actor))



                elif path == "/v1/emergency-paper-forms":
                    self._require(auth,"emergency.paper.issue")
                    issued_to,reason=body.get("issued_to"),body.get("reason")
                    try: issued_to=uuid.UUID(issued_to)
                    except (TypeError,ValueError): raise APIError(422,"invalid_paper_form","issued_to user UUID is required")
                    if not isinstance(reason,str):
                        raise APIError(422,"invalid_paper_form","reason is required")
                    payload={"issued_to":str(issued_to),"reason":reason}
                    result=self._run_sql_idempotent(scope=scope,idempotency_key=key,
                        command_type="emergency.paper_form.issue.v1",payload=payload,
                        statement="SELECT qr_sklad.issue_emergency_paper_form(%s,%s,%s)",
                        params=(issued_to,reason,actor),response_key="form_id")
                elif path.startswith("/v1/emergency-paper-forms/") and path.endswith("/void"):
                    self._require(auth,"emergency.paper.issue")
                    form_id=uuid.UUID(path.split("/")[3]); reason=body.get("reason")
                    if not isinstance(reason,str):
                        raise APIError(422,"invalid_paper_form_void","reason is required")
                    payload={"form_id":str(form_id),"reason":reason}
                    result=self._run_sql_idempotent(scope=scope,idempotency_key=key,
                        command_type="emergency.paper_form.void.v1",payload=payload,
                        statement="SELECT qr_sklad.void_emergency_paper_form(%s,%s,%s)",
                        params=(form_id,reason,actor))
                elif path.startswith("/v1/emergency-paper-forms/") and path.endswith("/entries"):
                    self._require(auth,"emergency.paper.register")
                    form_id=uuid.UUID(path.split("/")[3])
                    try:
                        event_id=uuid.UUID(body.get("stock_event_id"))
                        recipient=uuid.UUID(body.get("recipient_user_id"))
                        project=uuid.UUID(body.get("project_id")) if body.get("project_id") else None
                        occurred_at=datetime.fromisoformat(str(body.get("occurred_at")).replace("Z","+00:00"))
                        confirmed_at=datetime.fromisoformat(str(body.get("recipient_confirmed_at")).replace("Z","+00:00"))
                    except (TypeError,ValueError):
                        raise APIError(422,"invalid_paper_entry","event, recipient and offset-aware timestamps are required")
                    if occurred_at.tzinfo is None or confirmed_at.tzinfo is None:
                        raise APIError(422,"invalid_paper_entry","timestamps must include a timezone offset")
                    operation_type=body.get("operation_type"); purpose=body.get("purpose")
                    basis=body.get("basis"); source_reference=body.get("source_reference"); lines=body.get("lines")
                    if (not isinstance(operation_type,str) or not isinstance(purpose,str)
                        or not isinstance(basis,str) or not isinstance(source_reference,str)
                        or not isinstance(lines,list) or not 1<=len(lines)<=100):
                        raise APIError(422,"invalid_paper_entry","operation_type, purpose, basis, source_reference and 1..100 lines are required")
                    normalized=[]
                    for line in lines:
                        if not isinstance(line,dict):
                            raise APIError(422,"invalid_paper_entry_line","each paper line must be an object")
                        try:
                            product=uuid.UUID(line.get("product_id"))
                            quantity=Decimal(str(line.get("quantity")))
                            from_location=uuid.UUID(line.get("from_location_id")) if line.get("from_location_id") else None
                            to_location=uuid.UUID(line.get("to_location_id")) if line.get("to_location_id") else None
                        except (TypeError,ValueError,InvalidOperation):
                            raise APIError(422,"invalid_paper_entry_line","product, quantity and optional location UUIDs are required")
                        notes=line.get("notes","")
                        if not isinstance(notes,str):
                            raise APIError(422,"invalid_paper_entry_line","notes must be a string")
                        normalized.append({"product_id":str(product),"quantity":str(quantity),
                                           "from_location_id":str(from_location) if from_location else None,
                                           "to_location_id":str(to_location) if to_location else None,"notes":notes})
                    payload={"form_id":str(form_id),"stock_event_id":str(event_id),"operation_type":operation_type,
                             "occurred_at":occurred_at.isoformat(),"recipient_user_id":str(recipient),
                             "project_id":str(project) if project else None,"purpose":purpose,"basis":basis,
                             "recipient_confirmed_at":confirmed_at.isoformat(),"source_reference":source_reference,
                             "lines":normalized}
                    result=self._run_sql_idempotent(scope=scope,idempotency_key=key,
                        command_type="emergency.paper_entry.register.v1",payload=payload,
                        statement="SELECT qr_sklad.register_emergency_paper_entry(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb,%s)",
                        params=(form_id,event_id,operation_type,occurred_at,recipient,project,purpose,basis,
                                confirmed_at,source_reference,json.dumps(normalized),actor),
                        response_key="entry_id")

                elif path.startswith("/v1/projects/") and path.endswith("/boxes"):
                    self._require(auth,"project.box.manage")
                    project_id=uuid.UUID(path.split("/")[3])
                    try: location_id=uuid.UUID(body.get("location_id"))
                    except (TypeError,ValueError): raise APIError(422,"invalid_project_box","location_id is required")
                    notes=body.get("notes","")
                    if not isinstance(notes,str):
                        raise APIError(422,"invalid_project_box","notes must be a string")
                    payload={"project_id":str(project_id),"location_id":str(location_id),"notes":notes}
                    result=self._run_sql_idempotent(scope=scope,idempotency_key=key,
                        command_type="project.stock_box.assign.v1",payload=payload,
                        statement="SELECT qr_sklad.assign_project_stock_box(%s,%s,%s,%s)",
                        params=(project_id,location_id,notes,actor),response_key="project_stock_box_id")
                elif path.startswith("/v1/project-stock-boxes/") and path.endswith("/release"):
                    self._require(auth,"project.box.manage")
                    box_id=uuid.UUID(path.split("/")[3]); notes=body.get("notes")
                    if not isinstance(notes,str):
                        raise APIError(422,"invalid_project_box_release","release notes are required")
                    payload={"project_stock_box_id":str(box_id),"notes":notes}
                    result=self._run_sql_idempotent(scope=scope,idempotency_key=key,
                        command_type="project.stock_box.release.v1",payload=payload,
                        statement="SELECT qr_sklad.release_project_stock_box(%s,%s,%s)",
                        params=(box_id,notes,actor))

                elif path == "/v1/project-reserve-borrowings":
                    self._require(auth,"project.reserve.borrow")
                    try:
                        reservation_id=uuid.UUID(body.get("reservation_id"))
                        line_id=uuid.UUID(body.get("reservation_line_id"))
                        borrower=uuid.UUID(body.get("borrower_project_id"))
                        quantity=Decimal(str(body.get("quantity")))
                    except (TypeError,ValueError,InvalidOperation):
                        raise APIError(422,"invalid_project_reserve_borrowing","reservation, line, borrower project and quantity are required")
                    notes=body.get("notes","")
                    if not isinstance(notes,str):
                        raise APIError(422,"invalid_project_reserve_borrowing","notes must be a string")
                    payload={"reservation_id":str(reservation_id),"reservation_line_id":str(line_id),
                             "borrower_project_id":str(borrower),"quantity":str(quantity),"notes":notes}
                    result=self._run_sql_idempotent(scope=scope,idempotency_key=key,
                        command_type="project.reserve.borrow.v1",payload=payload,
                        statement="SELECT qr_sklad.create_project_reserve_borrowing(%s,%s,%s,%s,%s,%s)",
                        params=(reservation_id,line_id,borrower,quantity,notes,actor),
                        response_key="replenishment_obligation_id")
                elif path == "/v1/business-calendar":
                    self._require(auth,"calendar.manage")
                    try: calendar_date=date.fromisoformat(body.get("date"))
                    except (TypeError,ValueError): raise APIError(422,"invalid_calendar_day","date must be YYYY-MM-DD")
                    working=body.get("is_working_day"); reason=body.get("reason")
                    if not isinstance(working,bool) or not isinstance(reason,str):
                        raise APIError(422,"invalid_calendar_day","is_working_day boolean and reason are required")
                    payload={"date":calendar_date.isoformat(),"is_working_day":working,"reason":reason}
                    result=self._run_sql_idempotent(scope=scope,idempotency_key=key,
                        command_type="business.calendar.set.v1",payload=payload,
                        statement="SELECT qr_sklad.set_business_calendar_day(%s,%s,%s,%s)",
                        params=(calendar_date,working,reason,actor))
                elif path.startswith("/v1/project-replenishment-obligations/") and path.endswith("/fulfil"):
                    self._require(auth,"project.reserve.replenish")
                    obligation_id=uuid.UUID(path.split("/")[3])
                    try:
                        balance_id=uuid.UUID(body.get("stock_balance_id"))
                        quantity=Decimal(str(body.get("quantity")))
                    except (TypeError,ValueError,InvalidOperation):
                        raise APIError(422,"invalid_replenishment","stock_balance_id and decimal quantity are required")
                    payload={"obligation_id":str(obligation_id),"stock_balance_id":str(balance_id),"quantity":str(quantity)}
                    def replenish_operation(conn):
                        obligation=conn.execute(
                            """SELECT lender_project_id,product_id,quantity-fulfilled_quantity
                               FROM qr_sklad.project_replenishment_obligations
                               WHERE id=%s AND status IN ('open','partially_fulfilled') FOR UPDATE""",
                            (obligation_id,)).fetchone()
                        if obligation is None:
                            raise CommandValidationError("replenishment obligation is not open")
                        lender,product,outstanding=obligation
                        balance_product=conn.execute("SELECT product_id FROM qr_sklad.stock_balances WHERE id=%s",
                                                      (balance_id,)).fetchone()
                        if balance_product is None or balance_product[0]!=product:
                            raise CommandValidationError("replenishment stock balance must contain the obligated product")
                        if quantity<=0 or quantity>outstanding:
                            raise CommandValidationError("replenishment quantity exceeds outstanding obligation")
                        reservation_result,event_id=reserve_stock_operation(
                            conn,stock_balance_id=balance_id,quantity=quantity,actor_user_id=actor,
                            purpose_type="project",purpose_ref=str(lender))
                        reservation_id=uuid.UUID(reservation_result["reservation_id"])
                        line_id=uuid.UUID(reservation_result["reservation_line_id"])
                        fulfilment_id=conn.execute(
                            "SELECT qr_sklad.record_project_replenishment_fulfilment(%s,%s,%s,%s,%s,%s,%s)",
                            (obligation_id,balance_id,quantity,reservation_id,line_id,event_id,actor)
                        ).fetchone()[0]
                        return ({"fulfilment_id":str(fulfilment_id),"reservation_id":str(reservation_id),
                                 "reservation_line_id":str(line_id),"event_id":str(event_id)},event_id)
                    result=execute_idempotent(self.connect,scope=scope,idempotency_key=key,
                        command_type="project.reserve.replenish.v1",payload=payload,operation=replenish_operation)
                elif path == "/v1/stock-holds":
                    self._require(auth,"stock.hold.manage")
                    try:
                        balance_id=uuid.UUID(body.get("stock_balance_id"))
                        quantity=Decimal(str(body.get("quantity")))
                    except (TypeError,ValueError,InvalidOperation):
                        raise APIError(422,"invalid_stock_hold","stock_balance_id and decimal quantity are required")
                    source_type,source_ref,reason=body.get("source_type"),body.get("source_ref"),body.get("reason")
                    if not isinstance(source_type,str) or not isinstance(reason,str) or (source_ref is not None and not isinstance(source_ref,str)):
                        raise APIError(422,"invalid_stock_hold","source_type, reason and optional source_ref are required")
                    payload={"stock_balance_id":str(balance_id),"quantity":str(quantity),"source_type":source_type,
                             "source_ref":source_ref,"reason":reason}
                    result=self._run_sql_idempotent(scope=scope,idempotency_key=key,
                        command_type="stock.hold.create.v1",payload=payload,
                        statement="SELECT qr_sklad.create_stock_hold(%s,%s,%s,%s,%s,%s)",
                        params=(balance_id,quantity,source_type,source_ref,reason,actor),response_key="stock_hold_id")

                elif path.startswith("/v1/stock-holds/") and path.endswith("/dispose"):
                    self._require(auth,"stock.hold.dispose")
                    hold_id=uuid.UUID(path.split("/")[3]); reason=body.get("reason")
                    if not isinstance(reason,str):
                        raise APIError(422,"invalid_stock_hold_disposition","reason is required")
                    payload={"stock_hold_id":str(hold_id),"reason":reason}
                    result=self._run_sql_idempotent(scope=scope,idempotency_key=key,
                        command_type="stock.hold.dispose.v1",payload=payload,
                        statement="SELECT qr_sklad.dispose_rejected_stock_hold(%s,%s,%s)",
                        params=(hold_id,reason,actor),response_key="stock_event_id")
                elif path.startswith("/v1/stock-holds/") and path.endswith("/inspection"):
                    self._require(auth,"stock.hold.inspect")
                    hold_id=uuid.UUID(path.split("/")[3])
                    decision,notes=body.get("decision"),body.get("notes")
                    if not isinstance(decision,str) or not isinstance(notes,str):
                        raise APIError(422,"invalid_stock_hold_inspection","decision and notes are required")
                    payload={"stock_hold_id":str(hold_id),"decision":decision,"notes":notes}
                    result=self._run_sql_idempotent(scope=scope,idempotency_key=key,
                        command_type="stock.hold.inspect.v1",payload=payload,
                        statement="SELECT qr_sklad.inspect_stock_hold(%s,%s,%s,%s)",
                        params=(hold_id,decision,notes,actor))

                elif path.startswith("/v1/suppliers/") and path.endswith("/status"):
                    self._require(auth,"supplier.manage")
                    try: supplier_id=uuid.UUID(path.split("/")[3])
                    except (TypeError,ValueError): raise APIError(400,"invalid_supplier_id","supplier_id must be a UUID")
                    active=body.get("is_active"); reason=body.get("reason")
                    if not isinstance(active,bool) or not isinstance(reason,str):
                        raise APIError(422,"invalid_supplier_status","is_active boolean and reason are required")
                    payload={"supplier_id":str(supplier_id),"is_active":active,"reason":reason}
                    result=self._run_sql_idempotent(scope=scope,idempotency_key=key,
                        command_type="supplier.status.set.v1",payload=payload,
                        statement="SELECT qr_sklad.set_supplier_active(%s,%s,%s,%s)",
                        params=(supplier_id,active,reason,actor))
                elif path == "/v1/suppliers":
                    self._require(auth, "supplier.manage")
                    code,name,notes=body.get("supplier_code"),body.get("name"),body.get("notes","")
                    if not isinstance(code,str) or not isinstance(name,str) or not isinstance(notes,str):
                        raise APIError(422,"invalid_supplier","supplier_code, name and notes must be strings")
                    payload={"supplier_code":code,"name":name,"notes":notes}
                    result=self._run_sql_idempotent(scope=scope,idempotency_key=key,
                        command_type="supplier.create.v1",payload=payload,
                        statement="SELECT qr_sklad.create_supplier(%s,%s,%s,%s)",
                        params=(code,name,notes,actor),response_key="supplier_id")
                elif path == "/v1/purchase-requests":
                    self._require(auth,"procurement.request")
                    code,title=body.get("request_code"),body.get("title")
                    notes=body.get("notes","")
                    project_value=body.get("project_id")
                    if not isinstance(code,str) or not isinstance(title,str) or not isinstance(notes,str):
                        raise APIError(422,"invalid_purchase_request","request_code, title and notes are required")
                    project_id=uuid.UUID(project_value) if project_value else None
                    payload={"request_code":code,"title":title,"notes":notes,"project_id":str(project_id) if project_id else None}
                    result=self._run_sql_idempotent(scope=scope,idempotency_key=key,
                        command_type="procurement.request.create.v1",payload=payload,
                        statement="SELECT qr_sklad.create_purchase_request(%s,%s,%s,%s,%s)",
                        params=(code,title,project_id,notes,actor),response_key="purchase_request_id")
                elif path.startswith("/v1/purchase-requests/") and path.endswith("/lines"):
                    self._require(auth,"procurement.request")
                    request_id=uuid.UUID(path.split("/")[3])
                    try:
                        line_no=int(body.get("line_no")); product_id=uuid.UUID(body.get("product_id"))
                        quantity=Decimal(str(body.get("requested_quantity")))
                    except (TypeError,ValueError,InvalidOperation):
                        raise APIError(422,"invalid_purchase_request_line","line_no, product_id and requested_quantity are required")
                    notes=body.get("notes","")
                    if not isinstance(notes,str):
                        raise APIError(422,"invalid_purchase_request_line","notes must be a string")
                    payload={"request_id":str(request_id),"line_no":line_no,"product_id":str(product_id),
                             "requested_quantity":str(quantity),"notes":notes}
                    result=self._run_sql_idempotent(scope=scope,idempotency_key=key,
                        command_type="procurement.request_line.add.v1",payload=payload,
                        statement="SELECT qr_sklad.add_purchase_request_line(%s,%s,%s,%s,%s,%s)",
                        params=(request_id,line_no,product_id,quantity,notes,actor),response_key="request_line_id")
                elif path.startswith("/v1/purchase-requests/") and path.endswith("/submit"):
                    self._require(auth,"procurement.request")
                    request_id=uuid.UUID(path.split("/")[3]); payload={"request_id":str(request_id)}
                    result=self._run_sql_idempotent(scope=scope,idempotency_key=key,
                        command_type="procurement.request.submit.v1",payload=payload,
                        statement="SELECT qr_sklad.submit_purchase_request(%s,%s)",params=(request_id,actor))
                elif path.startswith("/v1/purchase-requests/") and path.endswith("/review"):
                    self._require(auth,"procurement.approve")
                    request_id=uuid.UUID(path.split("/")[3]); approved=body.get("approved"); notes=body.get("notes","")
                    if not isinstance(approved,bool) or not isinstance(notes,str):
                        raise APIError(422,"invalid_purchase_review","approved boolean and notes string are required")
                    payload={"request_id":str(request_id),"approved":approved,"notes":notes}
                    result=self._run_sql_idempotent(scope=scope,idempotency_key=key,
                        command_type="procurement.request.review.v1",payload=payload,
                        statement="SELECT qr_sklad.review_purchase_request(%s,%s,%s,%s)",
                        params=(request_id,approved,notes,actor))
                elif path == "/v1/purchase-orders":
                    self._require(auth,"procurement.order")
                    code=body.get("order_code")
                    try: request_id=uuid.UUID(body.get("request_id")); supplier_id=uuid.UUID(body.get("supplier_id"))
                    except (TypeError,ValueError): raise APIError(422,"invalid_purchase_order","request_id and supplier_id are required")
                    if not isinstance(code,str): raise APIError(422,"invalid_purchase_order","order_code is required")
                    payload={"order_code":code,"request_id":str(request_id),"supplier_id":str(supplier_id)}
                    result=self._run_sql_idempotent(scope=scope,idempotency_key=key,
                        command_type="procurement.order.create.v1",payload=payload,
                        statement="SELECT qr_sklad.create_purchase_order(%s,%s,%s,%s)",
                        params=(code,request_id,supplier_id,actor),response_key="purchase_order_id")
                elif path.startswith("/v1/purchase-orders/") and path.endswith("/approve"):
                    self._require(auth,"procurement.order")
                    order_id=uuid.UUID(path.split("/")[3]); payload={"order_id":str(order_id)}
                    result=self._run_sql_idempotent(scope=scope,idempotency_key=key,
                        command_type="procurement.order.approve.v1",payload=payload,
                        statement="SELECT qr_sklad.approve_purchase_order(%s,%s)",params=(order_id,actor))
                elif path.startswith("/v1/purchase-orders/") and path.endswith("/receipts"):
                    self._require(auth,"procurement.receive")
                    order_id=uuid.UUID(path.split("/")[3])
                    receipt_code=body.get("receipt_code"); source_reference=body.get("source_reference","")
                    lines=body.get("lines")
                    if not isinstance(receipt_code,str) or not isinstance(source_reference,str) or not isinstance(lines,list) or not lines or len(lines)>100:
                        raise APIError(422,"invalid_purchase_receipt","receipt_code, source_reference and 1..100 lines are required")
                    normalized=[]
                    for line in lines:
                        if not isinstance(line,dict):
                            raise APIError(422,"invalid_purchase_receipt_line","each line must be an object")
                        try:
                            order_line_id=uuid.UUID(line.get("order_line_id"))
                            received=Decimal(str(line.get("quantity_received")))
                            accepted=Decimal(str(line.get("quantity_accepted")))
                            location_id=uuid.UUID(line.get("location_id")) if accepted>0 else None
                        except (TypeError,ValueError,InvalidOperation):
                            raise APIError(422,"invalid_purchase_receipt_line","line identifiers and decimal quantities are required")
                        reason=line.get("discrepancy_reason","")
                        if not isinstance(reason,str):
                            raise APIError(422,"invalid_purchase_receipt_line","discrepancy_reason must be a string")
                        normalized.append({"order_line_id":order_line_id,"received":received,"accepted":accepted,
                                           "location_id":location_id,"lot_id":line.get("lot_id"),
                                           "reason":reason,"section_code":line.get("section_code","")})
                    payload={"order_id":str(order_id),"receipt_code":receipt_code,"source_reference":source_reference,
                             "lines":[{"order_line_id":str(x["order_line_id"]),"received":str(x["received"]),
                                       "accepted":str(x["accepted"]),"location_id":str(x["location_id"]) if x["location_id"] else None,
                                       "lot_id":x["lot_id"],"reason":x["reason"],"section_code":x["section_code"]} for x in normalized]}
                    def receipt_operation(conn):
                        receipt=conn.execute("SELECT qr_sklad.create_purchase_receipt(%s,%s,%s,%s)",
                                             (receipt_code,order_id,source_reference,actor)).fetchone()[0]
                        event_ids=[]
                        receipt_lines=[]
                        for item in normalized:
                            product=conn.execute("SELECT product_id FROM qr_sklad.purchase_order_lines WHERE id=%s AND order_id=%s",
                                                 (item["order_line_id"],order_id)).fetchone()
                            if product is None:
                                raise CommandValidationError("purchase order line does not belong to this order")
                            event_id=None
                            if item["accepted"]>0:
                                stock_payload={"product_id":str(product[0]),"location_id":str(item["location_id"]),
                                    "quantity":str(item["accepted"]),"quality_status":"good","section_code":item["section_code"]}
                                if item["lot_id"] is not None:
                                    stock_payload["lot_id"]=item["lot_id"]
                                stock_result,event_id=receive_stock_operation(conn,payload=stock_payload,actor_user_id=actor)
                                event_ids.append(str(event_id))
                            line_id=conn.execute(
                                "SELECT qr_sklad.record_purchase_receipt_line(%s,%s,%s,%s,%s,%s,%s)",
                                (receipt,item["order_line_id"],item["received"],item["accepted"],event_id,
                                 item["reason"],actor)).fetchone()[0]
                            receipt_lines.append(str(line_id))
                        return ({"receipt_id":str(receipt),"receipt_line_ids":receipt_lines,
                                 "stock_event_ids":event_ids}, event_ids[0] if event_ids else None)
                    result=execute_idempotent(self.connect,scope=scope,idempotency_key=key,
                        command_type="procurement.receipt.record.v1",payload=payload,operation=receipt_operation)
                elif path.startswith("/v1/purchase-claims/") and path.endswith("/resolve"):
                    self._require(auth,"procurement.claim")
                    claim_id=uuid.UUID(path.split("/")[3]); status=body.get("status"); notes=body.get("notes","")
                    if not isinstance(status,str) or not isinstance(notes,str):
                        raise APIError(422,"invalid_purchase_claim","status and notes are required")
                    payload={"claim_id":str(claim_id),"status":status,"notes":notes}
                    result=self._run_sql_idempotent(scope=scope,idempotency_key=key,
                        command_type="procurement.claim.resolve.v1",payload=payload,
                        statement="SELECT qr_sklad.resolve_purchase_claim(%s,%s,%s,%s)",
                        params=(claim_id,status,notes,actor))
                elif path == "/v1/stock/receipts":
                    self._require(auth, "stock.receive")
                    result = receive_stock(self.connect, scope=scope, idempotency_key=key,
                                           payload=body, actor_user_id=actor)
                elif path == "/v1/reservations":
                    self._require(auth, "stock.reserve")
                    result = reserve_stock(self.connect, scope=scope, idempotency_key=key,
                        stock_balance_id=body.get("stock_balance_id"), quantity=body.get("quantity"),
                        purpose_type=body.get("purpose_type"), purpose_ref=body.get("purpose_ref"),
                        actor_user_id=actor)
                elif path == "/v1/custody":
                    self._require(auth, "custody.manage")
                    result = create_custody(self.connect, scope=scope, idempotency_key=key,
                        recipient_type=body.get("recipient_type"), recipient_ref=body.get("recipient_ref"),
                        purpose_type=body.get("purpose_type"), purpose_ref=body.get("purpose_ref"),
                        expected_return_at=body.get("expected_return_at"), lines=body.get("lines"),
                        actor_user_id=actor)
                elif path == "/v1/workshop/issues":
                    self._require(auth, "custody.manage")
                    result = issue_to_workshop(self.connect, scope=scope, idempotency_key=key,
                        workshop_ref=body.get("workshop_ref"), purpose_ref=body.get("purpose_ref"),
                        expected_return_at=body.get("expected_return_at"), lines=body.get("lines"),
                        actor_user_id=actor)
                elif path.startswith("/v1/workshop/") and path.endswith("/returns"):
                    self._require(auth, "custody.manage")
                    result = return_from_workshop(self.connect, scope=scope, idempotency_key=key,
                        custody_id=uuid.UUID(path.split("/")[3]), line_id=body.get("line_id"),
                        quantity=body.get("quantity"), condition=body.get("condition"), actor_user_id=actor)
                elif path == "/v1/transfers":
                    self._require(auth, "transfer.manage")
                    result = create_draft_transfer(self.connect, scope=scope, idempotency_key=key,
                        source_location_id=body.get("source_location_id"),
                        destination_location_id=body.get("destination_location_id"),
                        transit_location_id=body.get("transit_location_id"),
                        lines=body.get("lines"), actor_user_id=actor)
                elif path.startswith("/v1/transfers/") and path.endswith("/cancel"):
                    self._require(auth, "transfer.manage")
                    result = cancel_draft_transfer(self.connect, scope=scope, idempotency_key=key,
                        transfer_id=uuid.UUID(path.split("/")[3]), reason=body.get("reason"), actor_user_id=actor)
                elif path.startswith("/v1/transfers/") and "/lines/" in path and path.endswith("/reverse"):
                    self._require(auth, "transfer.manage")
                    parts = path.split("/")
                    result = reverse_transfer_line(self.connect, scope=scope, idempotency_key=key,
                        transfer_id=uuid.UUID(parts[3]), line_id=uuid.UUID(parts[5]),
                        quantity=body.get("quantity"), reason=body.get("reason"), actor_user_id=actor)
                elif path.startswith("/v1/transfers/") and path.endswith("/dispatch"):
                    self._require(auth, "transfer.manage")
                    transfer_id = uuid.UUID(path.split("/")[3])
                    result = dispatch_transfer(self.connect, scope=scope, idempotency_key=key,
                        transfer_id=transfer_id, actor_user_id=actor)
                elif path.startswith("/v1/transfers/") and path.endswith("/receive"):
                    self._require(auth, "transfer.manage")
                    transfer_id = uuid.UUID(path.split("/")[3])
                    result = receive_transfer(self.connect, scope=scope, idempotency_key=key,
                        transfer_id=transfer_id, receipts=body.get("receipts"), actor_user_id=actor)
                elif path.startswith("/v1/reservations/") and (path.endswith("/release") or path.endswith("/fulfil")):
                    self._require(auth, "stock.reserve")
                    parts = path.split("/")
                    action = parts[4]
                    command = release_reservation if action == "release" else fulfil_reservation
                    result = command(self.connect, scope=scope, idempotency_key=key,
                        reservation_id=uuid.UUID(parts[3]), line_id=body.get("line_id"),
                        quantity=body.get("quantity"), actor_user_id=actor)
                elif path.startswith("/v1/custody/") and path.endswith("/extend"):
                    self._require(auth, "custody.manage")
                    result = extend_custody(self.connect, scope=scope, idempotency_key=key,
                        custody_id=uuid.UUID(path.split("/")[3]),
                        expected_return_at=body.get("expected_return_at"), actor_user_id=actor)
                elif path.startswith("/v1/custody/") and path.endswith("/overdue"):
                    self._require(auth, "custody.manage")
                    result = mark_custody_overdue(self.connect, scope=scope, idempotency_key=key,
                        custody_id=uuid.UUID(path.split("/")[3]), actor_user_id=actor)
                elif path.startswith("/v1/custody/") and path.endswith("/close"):
                    self._require(auth, "custody.manage")
                    result = close_custody(self.connect, scope=scope, idempotency_key=key,
                        custody_id=uuid.UUID(path.split("/")[3]), actor_user_id=actor)
                elif path == "/v1/inventory/risk-profiles":
                    self._require(auth, "inventory.risk.manage")
                    percentage = body.get("percentage_threshold", "0")
                    zero_absolute = body.get("zero_system_absolute_threshold", "0")
                    if isinstance(percentage, (float, bool)) or isinstance(zero_absolute, (float, bool)):
                        raise APIError(422, "invalid_threshold", "thresholds must be decimal strings")
                    try:
                        percentage = Decimal(str(percentage))
                        zero_absolute = Decimal(str(zero_absolute))
                    except (InvalidOperation, ValueError):
                        raise APIError(422, "invalid_threshold", "thresholds must be decimal strings")
                    if not percentage.is_finite() or not zero_absolute.is_finite():
                        raise APIError(422, "invalid_threshold", "thresholds must be finite")
                    payload = {"profile_key":body.get("profile_key"),"display_name":body.get("display_name"),
                               "description":body.get("description",""),"percentage_threshold":str(percentage),
                               "zero_system_absolute_threshold":str(zero_absolute),
                               "require_evidence":bool(body.get("require_evidence",False))}
                    result = self._run_sql_idempotent(scope=scope,idempotency_key=key,
                        command_type="inventory.risk_profile.create.v1",payload=payload,
                        statement="SELECT qr_sklad.create_inventory_risk_profile(%s,%s,%s,%s,%s,%s,%s)",
                        params=(payload["profile_key"],payload["display_name"],payload["description"],
                                percentage,zero_absolute,payload["require_evidence"],actor),response_key="profile_id")
                    return self._respond(start_response, 201,
                        {"result":dict(result.response),"replayed":result.replayed}, request_id)
                elif path.startswith("/v1/inventory/risk-profiles/") and path.endswith("/versions"):
                    self._require(auth, "inventory.risk.manage")
                    profile_id = uuid.UUID(path.split("/")[4])
                    percentage, zero_absolute = body.get("percentage_threshold", "0"), body.get("zero_system_absolute_threshold", "0")
                    if isinstance(percentage, (float, bool)) or isinstance(zero_absolute, (float, bool)):
                        raise APIError(422, "invalid_threshold", "thresholds must be decimal strings")
                    try:
                        percentage, zero_absolute = Decimal(str(percentage)), Decimal(str(zero_absolute))
                    except (InvalidOperation, ValueError):
                        raise APIError(422, "invalid_threshold", "thresholds must be decimal strings")
                    if not percentage.is_finite() or not zero_absolute.is_finite():
                        raise APIError(422, "invalid_threshold", "thresholds must be finite")
                    payload = {"profile_id":str(profile_id),"display_name":body.get("display_name"),
                               "description":body.get("description",""),"percentage_threshold":str(percentage),
                               "zero_system_absolute_threshold":str(zero_absolute),
                               "require_evidence":bool(body.get("require_evidence",False))}
                    result = self._run_sql_idempotent(scope=scope,idempotency_key=key,
                        command_type="inventory.risk_profile.version.v1",payload=payload,
                        statement="SELECT qr_sklad.add_inventory_risk_profile_version(%s,%s,%s,%s,%s,%s,%s)",
                        params=(profile_id,payload["display_name"],payload["description"],percentage,
                                zero_absolute,payload["require_evidence"],actor),response_key="version")
                    return self._respond(start_response, 201,
                        {"result":{"profile_id":str(profile_id),"version":int(result.response["version"])},
                         "replayed":result.replayed}, request_id)
                elif path.startswith("/v1/inventory/risk-profiles/") and path.endswith("/activate"):
                    self._require(auth, "inventory.risk.manage")
                    profile_id = uuid.UUID(path.split("/")[4])
                    version = body.get("version")
                    if not isinstance(version, int) or isinstance(version, bool) or version < 1:
                        raise APIError(422, "invalid_version", "version must be a positive integer")
                    payload = {"profile_id":str(profile_id),"version":version}
                    result = self._run_sql_idempotent(scope=scope,idempotency_key=key,
                        command_type="inventory.risk_profile.activate.v1",payload=payload,
                        statement="SELECT qr_sklad.activate_inventory_risk_profile(%s,%s,%s)",
                        params=(profile_id,version,actor))
                    return self._respond(start_response, 200,
                        {"result":{"profile_id":str(profile_id),"active_version":version},
                         "replayed":result.replayed}, request_id)
                elif path.startswith("/v1/inventory/risk-profiles/") and path.endswith("/rules"):
                    self._require(auth, "inventory.risk.manage")
                    profile_id = uuid.UUID(path.split("/")[4])
                    version = body.get("version")
                    if not isinstance(version,int) or isinstance(version,bool) or version<1:
                        raise APIError(422,"invalid_version","version must be a positive integer")
                    scope_type = body.get("scope_type","global")
                    try:
                        product_id = uuid.UUID(body["product_id"]) if body.get("product_id") else None
                        location_id = uuid.UUID(body["location_id"]) if body.get("location_id") else None
                    except (ValueError, TypeError) as exc:
                        raise APIError(422,"invalid_scope_id","product_id and location_id must be UUIDs") from exc
                    percentage = body.get("percentage_threshold")
                    zero_absolute = body.get("zero_system_absolute_threshold")
                    if isinstance(percentage,(float,bool)) or isinstance(zero_absolute,(float,bool)):
                        raise APIError(422,"invalid_threshold","thresholds must be decimal strings or null")
                    try:
                        percentage = Decimal(str(percentage)) if percentage is not None else None
                        zero_absolute = Decimal(str(zero_absolute)) if zero_absolute is not None else None
                    except (InvalidOperation,ValueError):
                        raise APIError(422,"invalid_threshold","thresholds must be decimal strings or null")
                    if ((percentage is not None and not percentage.is_finite())
                            or (zero_absolute is not None and not zero_absolute.is_finite())):
                        raise APIError(422,"invalid_threshold","thresholds must be finite")
                    priority = body.get("priority",100)
                    if not isinstance(priority,int) or isinstance(priority,bool) or priority<0:
                        raise APIError(422,"invalid_priority","priority must be a non-negative integer")
                    payload = {"profile_id":str(profile_id),"version":version,"rule_key":body.get("rule_key"),
                               "scope_type":scope_type,"product_id":str(product_id) if product_id else None,
                               "location_id":str(location_id) if location_id else None,
                               "percentage_threshold":str(percentage) if percentage is not None else None,
                               "zero_system_absolute_threshold":str(zero_absolute) if zero_absolute is not None else None,
                               "severity":body.get("severity","warning"),
                               "variance_direction":body.get("variance_direction","any"),"priority":priority,
                               "require_review":bool(body.get("require_review",True)),
                               "requires_evidence":bool(body.get("requires_evidence",False))}
                    result = self._run_sql_idempotent(scope=scope,idempotency_key=key,
                        command_type="inventory.risk_rule.create.v1",payload=payload,
                        statement="""SELECT qr_sklad.add_inventory_risk_rule(
                          %s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                        params=(profile_id,version,payload["rule_key"],scope_type,product_id,location_id,
                                percentage,zero_absolute,payload["severity"],payload["variance_direction"],
                                priority,payload["require_review"],payload["requires_evidence"],actor),
                        response_key="rule_id")
                    return self._respond(start_response,201,
                        {"result":dict(result.response),"replayed":result.replayed},request_id)
                elif path.startswith("/v1/inventory/risk-profiles/") and path.endswith("/criteria"):
                    self._require(auth, "inventory.risk.manage")
                    profile_id = uuid.UUID(path.split("/")[4])
                    version = body.get("version")
                    criterion_key, display_name = body.get("criterion_key"), body.get("display_name")
                    severity = body.get("severity", "warning")
                    if (not isinstance(version, int) or isinstance(version, bool) or version < 1
                            or not isinstance(criterion_key, str) or not isinstance(display_name, str)
                            or severity not in {"info", "warning", "critical"}):
                        raise APIError(422, "invalid_criterion", "criterion key, name, version and severity are required")
                    payload = {"profile_id":str(profile_id),"version":version,"criterion_key":criterion_key,
                               "display_name":display_name,"description":body.get("description",""),
                               "severity":severity,"requires_evidence":bool(body.get("requires_evidence",False))}
                    result = self._run_sql_idempotent(scope=scope,idempotency_key=key,
                        command_type="inventory.review_criterion.create.v1",payload=payload,
                        statement="""INSERT INTO qr_sklad.inventory_review_criteria
                          (profile_id,profile_version,criterion_key,display_name,description,severity,requires_evidence)
                          VALUES(%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
                        params=(profile_id,version,criterion_key,display_name,payload["description"],
                                severity,payload["requires_evidence"]),response_key="criterion_id")
                    return self._respond(start_response, 201,
                        {"result":dict(result.response),"replayed":result.replayed}, request_id)
                elif path.startswith("/v1/inventory/") and path.endswith("/takeover"):
                    self._require(auth, "inventory.guard.takeover")
                    session_id = uuid.UUID(path.split("/")[3])
                    payload = {"session_id":str(session_id),"reason":body.get("reason")}
                    result = self._run_sql_idempotent(scope=scope,idempotency_key=key,
                        command_type="inventory.guard.takeover.v1",payload=payload,
                        statement="SELECT qr_sklad.takeover_inventory_session_guard(%s,%s,%s)",
                        params=(session_id,actor,payload["reason"]),response_key="guards_taken_over")
                    return self._respond(start_response, 200,
                        {"result":{"session_id":str(session_id),"guards_taken_over":int(result.response["guards_taken_over"]),
                                   "lease_seconds":1800},"replayed":result.replayed}, request_id)
                elif path.startswith("/v1/inventory/") and path.endswith("/decisions"):
                    self._require(auth, "inventory.decision.record")
                    session_id = uuid.UUID(path.split("/")[3])
                    line_id = uuid.UUID(body["line_id"]) if body.get("line_id") else None
                    evidence = body.get("evidence", {})
                    if not isinstance(evidence, dict):
                        raise APIError(422, "invalid_evidence", "evidence must be an object")
                    payload = {"session_id":str(session_id),"decision":body.get("decision"),
                               "notes":body.get("notes"),"line_id":str(line_id) if line_id else None,"evidence":evidence}
                    result = self._run_sql_idempotent(scope=scope,idempotency_key=key,
                        command_type="inventory.review_decision.v1",payload=payload,
                        statement="SELECT qr_sklad.record_inventory_review_decision(%s,%s,%s,%s,%s,%s::jsonb)",
                        params=(session_id,payload["decision"],payload["notes"],actor,line_id,json.dumps(evidence)),
                        response_key="decision_id")
                    return self._respond(start_response, 201,
                        {"result":dict(result.response),"replayed":result.replayed}, request_id)
                elif path.startswith("/v1/inventory/") and path.endswith("/cancel"):
                    self._require(auth, "inventory.risk.manage")
                    session_id = uuid.UUID(path.split("/")[3])
                    payload = {"session_id":str(session_id),"reason":body.get("reason")}
                    result = self._run_sql_idempotent(scope=scope,idempotency_key=key,
                        command_type="inventory.session.cancel.v1",payload=payload,
                        statement="SELECT qr_sklad.cancel_inventory_session(%s,%s,%s)",
                        params=(session_id,payload["reason"],actor))
                    return self._respond(start_response, 200,
                        {"result":{"session_id":str(session_id),"status":"cancelled"},
                         "replayed":result.replayed}, request_id)
                elif path == "/v1/inventory":
                    self._require(auth, "inventory.count")
                    result = start_inventory_session(self.connect, scope=scope, idempotency_key=key,
                        location_id=body.get("location_id"), notes=body.get("notes"), actor_user_id=actor)
                elif path.startswith("/v1/inventory/") and path.endswith("/review"):
                    self._require(auth, "inventory.review")
                    session_id = uuid.UUID(path.split("/")[3])
                    result = review_inventory_session(self.connect, scope=scope, idempotency_key=key,
                        session_id=session_id, actor_user_id=actor)
                elif path.startswith("/v1/inventory/") and path.endswith("/post"):
                    self._require(auth, "inventory.post")
                    session_id = uuid.UUID(path.split("/")[3])
                    result = post_inventory_session(self.connect, scope=scope, idempotency_key=key,
                        session_id=session_id, actor_user_id=actor)
                elif path.startswith("/v1/inventory/") and "/lines/" in path and path.endswith("/count"):
                    self._require(auth, "inventory.count")
                    parts = path.split("/")
                    result = count_inventory_line(self.connect, scope=scope, idempotency_key=key,
                        session_id=uuid.UUID(parts[3]), line_id=uuid.UUID(parts[5]),
                        counted_quantity=body.get("counted_quantity"), actor_user_id=actor,
                        reason=body.get("reason"))
                elif path.startswith("/v1/custody/") and path.endswith("/returns"):
                    self._require(auth, "custody.manage")
                    custody_id = uuid.UUID(path.split("/")[3])
                    result = return_custody_line(self.connect, scope=scope, idempotency_key=key,
                        custody_id=custody_id, line_id=body.get("line_id"), quantity=body.get("quantity"),
                        condition=body.get("condition"), actor_user_id=actor)
                else:
                    raise APIError(404, "not_found", "route not found")
                return self._respond(start_response, 200, {
                    "result": dict(result.response), "event_id": str(result.event_id) if result.event_id else None,
                    "replayed": result.replayed}, request_id)
            raise APIError(404, "not_found", "route not found")
        except APIError as exc:
            return self._respond(start_response, exc.status, {"error": exc.code, "message": exc.message}, request_id)
        except CommandValidationError as exc:
            return self._respond(start_response, 422, {"error": "validation_error", "message": str(exc)}, request_id)
        except IdempotencyInProgress as exc:
            return self._respond(start_response, 409, {"error": "idempotency_in_progress", "message": str(exc)}, request_id)
        except (ValueError, TypeError, KeyError, json.JSONDecodeError) as exc:
            return self._respond(start_response, 400, {"error": "invalid_request", "message": str(exc)}, request_id)
        except psycopg.Error:
            return self._respond(start_response, 409, {"error": "operation_conflict", "message": "operation rejected by database constraints"}, request_id)
        except Exception:
            return self._respond(start_response, 500, {"error": "internal_error", "message": "internal server error"}, request_id)

    @staticmethod
    def _require(auth: dict[str, Any], permission: str) -> None:
        if permission not in auth["permissions"]:
            raise APIError(403, "forbidden", "permission denied")

    @staticmethod
    def _require_any(auth: dict[str, Any], permissions: set[str]) -> None:
        if not permissions.intersection(auth["permissions"]):
            raise APIError(403, "forbidden", "permission denied")

    @staticmethod
    def _read_raw_body(environ: dict[str, Any]) -> bytes:
        try:
            size = int(environ.get("CONTENT_LENGTH") or 0)
        except ValueError as exc:
            raise APIError(400, "invalid_content_length", "invalid content length") from exc
        if size < 0 or size > MAX_BODY_BYTES:
            raise APIError(413, "payload_too_large", "request body exceeds 1 MiB")
        if not size:
            return b"{}"
        raw = environ["wsgi.input"].read(size)
        if len(raw) != size:
            raise APIError(400, "incomplete_body", "request body is shorter than Content-Length")
        return raw

    @staticmethod
    def _read_body(environ: dict[str, Any]) -> dict[str, Any]:
        raw = QRSkaldAPI._read_raw_body(environ)
        try:
            value = json.loads(raw)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise APIError(400, "invalid_json", "request body must be JSON") from exc
        if not isinstance(value, dict):
            raise APIError(400, "invalid_json", "request body must be a JSON object")
        return value

    @staticmethod
    def _respond(start_response: Callable[..., Any], status: int, payload: dict[str, Any],
                 request_id: str) -> list[bytes]:
        body = json.dumps(payload, ensure_ascii=False, default=_json_default).encode("utf-8")
        phrase = HTTPStatus(status).phrase
        start_response(f"{status} {phrase}", [
            ("Content-Type", "application/json; charset=utf-8"),
            ("Content-Length", str(len(body))), ("Cache-Control", "no-store"),
            ("X-Request-ID", request_id), ("X-Content-Type-Options", "nosniff"),
        ])
        return [body]


def create_app(dsn: str | None = None) -> QRSkaldAPI:
    database_url = dsn or os.environ.get("QR_SKLAD_DSN")
    if not database_url:
        raise RuntimeError("QR_SKLAD_DSN must be configured")
    return QRSkaldAPI(lambda **kwargs: psycopg.connect(database_url, **kwargs))
