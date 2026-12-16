-- QR-Sklad migration 0017: independent job positions, functional groups and user permission overrides.
-- Additive only; migrations 0001-0016 are immutable.
BEGIN;
CREATE TABLE qr_sklad.job_positions (
 position_key text PRIMARY KEY CHECK(position_key ~ '^[a-z][a-z0-9_]{1,63}$'),
 display_name text NOT NULL CHECK(length(trim(display_name)) BETWEEN 1 AND 200),
 is_active boolean NOT NULL DEFAULT true, created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE qr_sklad.functional_groups (
 group_key text PRIMARY KEY CHECK(group_key ~ '^[a-z][a-z0-9_]{1,63}$'),
 display_name text NOT NULL CHECK(length(trim(display_name)) BETWEEN 1 AND 200),
 is_active boolean NOT NULL DEFAULT true, created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE qr_sklad.position_permissions (
 position_key text NOT NULL REFERENCES qr_sklad.job_positions(position_key) ON DELETE CASCADE,
 permission_key text NOT NULL REFERENCES qr_sklad.permissions(permission_key) ON DELETE CASCADE,
 PRIMARY KEY(position_key,permission_key)
);
CREATE TABLE qr_sklad.functional_group_permissions (
 group_key text NOT NULL REFERENCES qr_sklad.functional_groups(group_key) ON DELETE CASCADE,
 permission_key text NOT NULL REFERENCES qr_sklad.permissions(permission_key) ON DELETE CASCADE,
 PRIMARY KEY(group_key,permission_key)
);
CREATE TABLE qr_sklad.user_position_assignments (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 user_id uuid NOT NULL REFERENCES qr_sklad.app_users(id) ON DELETE RESTRICT,
 position_key text NOT NULL REFERENCES qr_sklad.job_positions(position_key) ON DELETE RESTRICT,
 assigned_by uuid REFERENCES qr_sklad.app_users(id), assigned_at timestamptz NOT NULL DEFAULT now(),
 ended_at timestamptz, CHECK(ended_at IS NULL OR ended_at>=assigned_at)
);
CREATE UNIQUE INDEX ux_user_current_position ON qr_sklad.user_position_assignments(user_id) WHERE ended_at IS NULL;
CREATE INDEX ix_user_position_history ON qr_sklad.user_position_assignments(user_id,assigned_at DESC);
CREATE TABLE qr_sklad.user_functional_groups (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 user_id uuid NOT NULL REFERENCES qr_sklad.app_users(id) ON DELETE RESTRICT,
 group_key text NOT NULL REFERENCES qr_sklad.functional_groups(group_key) ON DELETE RESTRICT,
 granted_by uuid REFERENCES qr_sklad.app_users(id), granted_at timestamptz NOT NULL DEFAULT now(),
 revoked_at timestamptz, CHECK(revoked_at IS NULL OR revoked_at>=granted_at)
);
CREATE UNIQUE INDEX ux_user_active_functional_group ON qr_sklad.user_functional_groups(user_id,group_key) WHERE revoked_at IS NULL;
CREATE INDEX ix_user_functional_groups_user ON qr_sklad.user_functional_groups(user_id,granted_at DESC);
CREATE TABLE qr_sklad.user_permission_overrides (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 user_id uuid NOT NULL REFERENCES qr_sklad.app_users(id) ON DELETE RESTRICT,
 permission_key text NOT NULL REFERENCES qr_sklad.permissions(permission_key) ON DELETE RESTRICT,
 effect text NOT NULL CHECK(effect IN ('grant','deny')),
 granted_by uuid REFERENCES qr_sklad.app_users(id), created_at timestamptz NOT NULL DEFAULT now(),
 revoked_at timestamptz, CHECK(revoked_at IS NULL OR revoked_at>=created_at)
);
CREATE UNIQUE INDEX ux_user_active_permission_override ON qr_sklad.user_permission_overrides(user_id,permission_key) WHERE revoked_at IS NULL;
CREATE INDEX ix_user_permission_overrides_user ON qr_sklad.user_permission_overrides(user_id,created_at DESC);
COMMIT;
