-- QR-Sklad migration v0.9: authentication, RBAC, sessions and security audit.
-- Additive only; migrations 0001-0008 remain immutable.
BEGIN;

CREATE TABLE qr_sklad.roles (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 role_key text NOT NULL UNIQUE,
 display_name text NOT NULL,
 is_system boolean NOT NULL DEFAULT true,
 created_at timestamptz NOT NULL DEFAULT now(),
 CHECK (role_key ~ '^[a-z][a-z0-9_]{1,63}$')
);
CREATE TABLE qr_sklad.permissions (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 permission_key text NOT NULL UNIQUE,
 description text NOT NULL,
 created_at timestamptz NOT NULL DEFAULT now(),
 CHECK (permission_key ~ '^[a-z][a-z0-9_.]{1,127}$')
);
CREATE TABLE qr_sklad.role_permissions (
 role_id uuid NOT NULL REFERENCES qr_sklad.roles(id) ON DELETE CASCADE,
 permission_id uuid NOT NULL REFERENCES qr_sklad.permissions(id) ON DELETE CASCADE,
 PRIMARY KEY(role_id,permission_id)
);
CREATE TABLE qr_sklad.user_roles (
 user_id uuid NOT NULL REFERENCES qr_sklad.app_users(id) ON DELETE CASCADE,
 role_id uuid NOT NULL REFERENCES qr_sklad.roles(id) ON DELETE RESTRICT,
 granted_by uuid REFERENCES qr_sklad.app_users(id),
 granted_at timestamptz NOT NULL DEFAULT now(),
 PRIMARY KEY(user_id,role_id)
);
CREATE INDEX ix_user_roles_user ON qr_sklad.user_roles(user_id);

CREATE TABLE qr_sklad.auth_sessions (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 user_id uuid NOT NULL REFERENCES qr_sklad.app_users(id) ON DELETE CASCADE,
 token_hash char(64) NOT NULL UNIQUE,
 created_at timestamptz NOT NULL DEFAULT now(),
 expires_at timestamptz NOT NULL,
 last_seen_at timestamptz NOT NULL DEFAULT now(),
 revoked_at timestamptz,
 source_ip inet,
 user_agent text,
 CHECK (token_hash ~ '^[0-9a-f]{64}$'),
 CHECK (expires_at > created_at)
);
CREATE INDEX ix_auth_sessions_active ON qr_sklad.auth_sessions(user_id,expires_at)
 WHERE revoked_at IS NULL;

CREATE TABLE qr_sklad.login_throttles (
 login_key_hash char(64) PRIMARY KEY,
 window_started_at timestamptz NOT NULL,
 failed_attempts integer NOT NULL DEFAULT 0,
 locked_until timestamptz,
 updated_at timestamptz NOT NULL DEFAULT now(),
 CHECK (login_key_hash ~ '^[0-9a-f]{64}$'),
 CHECK (failed_attempts >= 0)
);

CREATE TABLE qr_sklad.security_audit (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 actor_user_id uuid REFERENCES qr_sklad.app_users(id),
 action text NOT NULL,
 login_key_hash char(64),
 source_ip inet,
 details jsonb NOT NULL DEFAULT '{}'::jsonb,
 occurred_at timestamptz NOT NULL DEFAULT now(),
 CHECK (jsonb_typeof(details)='object')
);
CREATE INDEX ix_security_audit_actor ON qr_sklad.security_audit(actor_user_id,occurred_at DESC);
CREATE INDEX ix_security_audit_action ON qr_sklad.security_audit(action,occurred_at DESC);

INSERT INTO qr_sklad.roles(role_key,display_name) VALUES
 ('admin','Administrator'),('warehouse_operator','Warehouse operator'),
 ('inventory_counter','Inventory counter'),('inventory_reviewer','Inventory reviewer'),
 ('viewer','Read-only viewer')
ON CONFLICT(role_key) DO NOTHING;

INSERT INTO qr_sklad.permissions(permission_key,description) VALUES
 ('stock.read','Read stock and warehouse records'),
 ('stock.receive','Receive stock'),
 ('stock.reserve','Reserve and fulfil stock'),
 ('transfer.manage','Create, dispatch and receive transfers'),
 ('custody.manage','Manage custody and workshop issues/returns'),
 ('inventory.count','Start and count inventory sessions'),
 ('inventory.review','Review inventory sessions'),
 ('inventory.post','Post reviewed inventory corrections'),
 ('admin.users','Manage users and role grants'),
 ('audit.read','Read operational and security audit')
ON CONFLICT(permission_key) DO NOTHING;

INSERT INTO qr_sklad.role_permissions(role_id,permission_id)
SELECT r.id,p.id FROM qr_sklad.roles r CROSS JOIN qr_sklad.permissions p
WHERE r.role_key='admin'
ON CONFLICT DO NOTHING;

INSERT INTO qr_sklad.role_permissions(role_id,permission_id)
SELECT r.id,p.id FROM qr_sklad.roles r JOIN qr_sklad.permissions p
 ON p.permission_key IN ('stock.read','stock.receive','stock.reserve','transfer.manage','custody.manage')
WHERE r.role_key='warehouse_operator'
ON CONFLICT DO NOTHING;

INSERT INTO qr_sklad.role_permissions(role_id,permission_id)
SELECT r.id,p.id FROM qr_sklad.roles r JOIN qr_sklad.permissions p
 ON p.permission_key IN ('stock.read','inventory.count')
WHERE r.role_key='inventory_counter'
ON CONFLICT DO NOTHING;

INSERT INTO qr_sklad.role_permissions(role_id,permission_id)
SELECT r.id,p.id FROM qr_sklad.roles r JOIN qr_sklad.permissions p
 ON p.permission_key IN ('stock.read','inventory.review','inventory.post')
WHERE r.role_key='inventory_reviewer'
ON CONFLICT DO NOTHING;

INSERT INTO qr_sklad.role_permissions(role_id,permission_id)
SELECT r.id,p.id FROM qr_sklad.roles r JOIN qr_sklad.permissions p
 ON p.permission_key='stock.read'
WHERE r.role_key='viewer'
ON CONFLICT DO NOTHING;

CREATE OR REPLACE FUNCTION qr_sklad.revoke_user_sessions(p_user_id uuid,p_actor_user_id uuid)
RETURNS integer LANGUAGE plpgsql AS $$
DECLARE v_count integer;
BEGIN
 UPDATE qr_sklad.auth_sessions SET revoked_at=now()
 WHERE user_id=p_user_id AND revoked_at IS NULL;
 GET DIAGNOSTICS v_count=ROW_COUNT;
 INSERT INTO qr_sklad.security_audit(actor_user_id,action,details)
 VALUES(p_actor_user_id,'auth.sessions_revoked',
        jsonb_build_object('target_user_id',p_user_id,'count',v_count));
 RETURN v_count;
END;
$$;

COMMIT;
