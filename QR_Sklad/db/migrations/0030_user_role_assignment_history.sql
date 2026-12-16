-- QR-Sklad migration 0030: durable role grant/revoke history.
CREATE TABLE qr_sklad.user_role_events (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES qr_sklad.app_users(id) ON DELETE RESTRICT,
    role_id uuid NOT NULL REFERENCES qr_sklad.roles(id) ON DELETE RESTRICT,
    action text NOT NULL CHECK (action IN ('granted','revoked')),
    actor_user_id uuid REFERENCES qr_sklad.app_users(id) ON DELETE RESTRICT,
    occurred_at timestamptz NOT NULL DEFAULT now(),
    source text NOT NULL DEFAULT 'admin_api' CHECK (source IN ('admin_api','migration_backfill'))
);
CREATE INDEX ix_user_role_events_user_time
    ON qr_sklad.user_role_events(user_id, occurred_at DESC, id DESC);
CREATE INDEX ix_user_role_events_role_time
    ON qr_sklad.user_role_events(role_id, occurred_at DESC);

-- Preserve the best available grant provenance for roles already assigned.
INSERT INTO qr_sklad.user_role_events(user_id, role_id, action, actor_user_id, occurred_at, source)
SELECT user_id, role_id, 'granted', granted_by, granted_at, 'migration_backfill'
FROM qr_sklad.user_roles;
