-- QR-Sklad migration 0015: permit inventory counters to self-post ordinary zero-variance counts.
-- Migration 0014 implements the zero-variance-only self-confirmation rule; non-zero variance still needs a reviewer.
BEGIN;
INSERT INTO qr_sklad.role_permissions(role_id,permission_id)
SELECT r.id,p.id FROM qr_sklad.roles r CROSS JOIN qr_sklad.permissions p
WHERE r.role_key='inventory_counter' AND p.permission_key='inventory.post'
ON CONFLICT DO NOTHING;
COMMIT;
