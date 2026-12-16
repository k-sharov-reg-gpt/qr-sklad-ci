-- QR-Sklad migration v0.11: permission-gated, audited DLQ replay.
-- Additive only; migrations 0001-0010 remain immutable.
BEGIN;

INSERT INTO qr_sklad.permissions(permission_key,description) VALUES
 ('integration.dlq.replay','Replay dead-lettered inbox/outbox messages'),
 ('integration.reconcile.read','Read integration reconciliation status')
ON CONFLICT(permission_key) DO NOTHING;

INSERT INTO qr_sklad.role_permissions(role_id,permission_id)
SELECT r.id,p.id FROM qr_sklad.roles r CROSS JOIN qr_sklad.permissions p
WHERE r.role_key='admin' AND p.permission_key IN ('integration.dlq.replay','integration.reconcile.read')
ON CONFLICT DO NOTHING;

CREATE OR REPLACE FUNCTION qr_sklad.replay_inbox_dead_letter(
 p_id uuid,p_actor_user_id uuid
) RETURNS uuid LANGUAGE plpgsql AS $$
DECLARE v_message qr_sklad.integration_inbox%ROWTYPE;
BEGIN
 PERFORM 1 FROM qr_sklad.app_users WHERE id=p_actor_user_id AND is_active FOR SHARE;
 IF NOT FOUND OR NOT EXISTS (
  SELECT 1 FROM qr_sklad.user_roles ur
  JOIN qr_sklad.role_permissions rp ON rp.role_id=ur.role_id
  JOIN qr_sklad.permissions p ON p.id=rp.permission_id
  WHERE ur.user_id=p_actor_user_id AND p.permission_key='integration.dlq.replay'
 ) THEN
  RAISE EXCEPTION 'actor is not authorized to replay dead letters' USING ERRCODE='42501';
 END IF;
 SELECT * INTO v_message FROM qr_sklad.integration_inbox
 WHERE id=p_id AND status='dead_letter' FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'inbox dead-letter row not found' USING ERRCODE='P0001'; END IF;
 UPDATE qr_sklad.integration_inbox
 SET status='retry',attempts=0,next_attempt_at=now(),processed_at=NULL,
     lease_owner=NULL,lease_until=NULL,last_error=NULL
 WHERE id=p_id;
 INSERT INTO qr_sklad.security_audit(actor_user_id,action,details)
 VALUES(p_actor_user_id,'integration.inbox_dlq_replayed',
  jsonb_build_object('message_id',p_id,'provider',v_message.provider,'request_id',v_message.request_id));
 RETURN p_id;
END;
$$;

CREATE OR REPLACE FUNCTION qr_sklad.replay_outbox_dead_letter(
 p_id uuid,p_actor_user_id uuid
) RETURNS uuid LANGUAGE plpgsql AS $$
DECLARE v_message qr_sklad.integration_outbox%ROWTYPE;
BEGIN
 PERFORM 1 FROM qr_sklad.app_users WHERE id=p_actor_user_id AND is_active FOR SHARE;
 IF NOT FOUND OR NOT EXISTS (
  SELECT 1 FROM qr_sklad.user_roles ur
  JOIN qr_sklad.role_permissions rp ON rp.role_id=ur.role_id
  JOIN qr_sklad.permissions p ON p.id=rp.permission_id
  WHERE ur.user_id=p_actor_user_id AND p.permission_key='integration.dlq.replay'
 ) THEN
  RAISE EXCEPTION 'actor is not authorized to replay dead letters' USING ERRCODE='42501';
 END IF;
 SELECT * INTO v_message FROM qr_sklad.integration_outbox
 WHERE id=p_id AND status='dead_letter' FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'outbox dead-letter row not found' USING ERRCODE='P0001'; END IF;
 UPDATE qr_sklad.integration_outbox
 SET status='retry',attempts=0,next_attempt_at=now(),sent_at=NULL,
     lease_owner=NULL,lease_until=NULL,last_error=NULL
 WHERE id=p_id;
 INSERT INTO qr_sklad.security_audit(actor_user_id,action,details)
 VALUES(p_actor_user_id,'integration.outbox_dlq_replayed',
  jsonb_build_object('message_id',p_id,'provider',v_message.provider,'message_type',v_message.message_type));
 RETURN p_id;
END;
$$;

COMMIT;
