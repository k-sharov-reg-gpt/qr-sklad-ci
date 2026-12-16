-- QR-Sklad migration 0014: approved inventory, transfer and DLQ alignment.
-- Additive only; migrations 0001-0013 are immutable.
BEGIN;

INSERT INTO qr_sklad.roles(role_key,display_name)
VALUES ('deputy_general_manager','Deputy General Manager') ON CONFLICT(role_key) DO NOTHING;
INSERT INTO qr_sklad.role_permissions(role_id,permission_id)
SELECT r.id,p.id FROM qr_sklad.roles r CROSS JOIN qr_sklad.permissions p
WHERE r.role_key='deputy_general_manager' AND p.permission_key='integration.dlq.replay'
ON CONFLICT DO NOTHING;

DROP FUNCTION qr_sklad.replay_inbox_dead_letter(uuid,uuid);
DROP FUNCTION qr_sklad.replay_outbox_dead_letter(uuid,uuid);
CREATE FUNCTION qr_sklad.replay_inbox_dead_letter(p_id uuid,p_actor_user_id uuid,p_reason text)
RETURNS uuid LANGUAGE plpgsql AS $$
DECLARE v_message qr_sklad.integration_inbox%ROWTYPE;
BEGIN
 PERFORM 1 FROM qr_sklad.app_users WHERE id=p_actor_user_id AND is_active FOR SHARE;
 IF NOT FOUND OR NOT EXISTS(SELECT 1 FROM qr_sklad.user_roles ur JOIN qr_sklad.role_permissions rp ON rp.role_id=ur.role_id
  JOIN qr_sklad.permissions p ON p.id=rp.permission_id WHERE ur.user_id=p_actor_user_id AND p.permission_key='integration.dlq.replay')
 THEN RAISE EXCEPTION 'actor is not authorized to replay dead letters' USING ERRCODE='42501'; END IF;
 IF p_reason IS NULL OR length(trim(p_reason)) NOT BETWEEN 1 AND 1000 THEN
  RAISE EXCEPTION 'replay reason is required' USING ERRCODE='22023'; END IF;
 SELECT * INTO v_message FROM qr_sklad.integration_inbox WHERE id=p_id AND status='dead_letter' FOR UPDATE;
 IF NOT FOUND OR v_message.attempts<1 OR v_message.last_error IS NULL THEN
  RAISE EXCEPTION 'inbox dead-letter row has no recorded failed attempt' USING ERRCODE='P0001'; END IF;
 UPDATE qr_sklad.integration_inbox SET status='retry',attempts=0,next_attempt_at=now(),processed_at=NULL,
  lease_owner=NULL,lease_until=NULL,last_error=NULL WHERE id=p_id;
 INSERT INTO qr_sklad.security_audit(actor_user_id,action,details)
 VALUES(p_actor_user_id,'integration.inbox_dlq_replayed',jsonb_build_object('message_id',p_id,
  'provider',v_message.provider,'request_id',v_message.request_id,'previous_attempts',v_message.attempts,
  'previous_error',v_message.last_error,'reason',trim(p_reason)));
 RETURN p_id;
END; $$;
CREATE FUNCTION qr_sklad.replay_outbox_dead_letter(p_id uuid,p_actor_user_id uuid,p_reason text)
RETURNS uuid LANGUAGE plpgsql AS $$
DECLARE v_message qr_sklad.integration_outbox%ROWTYPE;
BEGIN
 PERFORM 1 FROM qr_sklad.app_users WHERE id=p_actor_user_id AND is_active FOR SHARE;
 IF NOT FOUND OR NOT EXISTS(SELECT 1 FROM qr_sklad.user_roles ur JOIN qr_sklad.role_permissions rp ON rp.role_id=ur.role_id
  JOIN qr_sklad.permissions p ON p.id=rp.permission_id WHERE ur.user_id=p_actor_user_id AND p.permission_key='integration.dlq.replay')
 THEN RAISE EXCEPTION 'actor is not authorized to replay dead letters' USING ERRCODE='42501'; END IF;
 IF p_reason IS NULL OR length(trim(p_reason)) NOT BETWEEN 1 AND 1000 THEN
  RAISE EXCEPTION 'replay reason is required' USING ERRCODE='22023'; END IF;
 SELECT * INTO v_message FROM qr_sklad.integration_outbox WHERE id=p_id AND status='dead_letter' FOR UPDATE;
 IF NOT FOUND OR v_message.attempts<1 OR v_message.last_error IS NULL THEN
  RAISE EXCEPTION 'outbox dead-letter row has no recorded failed attempt' USING ERRCODE='P0001'; END IF;
 UPDATE qr_sklad.integration_outbox SET status='retry',attempts=0,next_attempt_at=now(),sent_at=NULL,
  lease_owner=NULL,lease_until=NULL,last_error=NULL WHERE id=p_id;
 INSERT INTO qr_sklad.security_audit(actor_user_id,action,details)
 VALUES(p_actor_user_id,'integration.outbox_dlq_replayed',jsonb_build_object('message_id',p_id,
  'provider',v_message.provider,'message_type',v_message.message_type,'previous_attempts',v_message.attempts,
  'previous_error',v_message.last_error,'reason',trim(p_reason)));
 RETURN p_id;
END; $$;

ALTER TABLE qr_sklad.transfers ADD COLUMN cancelled_by uuid REFERENCES qr_sklad.app_users(id),
 ADD COLUMN cancelled_at timestamptz, ADD COLUMN cancel_reason text;
CREATE FUNCTION qr_sklad.cancel_draft_transfer(p_transfer_id uuid,p_actor_user_id uuid,p_reason text)
RETURNS void LANGUAGE plpgsql AS $$
DECLARE v_status text;
BEGIN
 PERFORM 1 FROM qr_sklad.app_users WHERE id=p_actor_user_id AND is_active FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'actor is inactive' USING ERRCODE='P0001'; END IF;
 IF p_reason IS NULL OR length(trim(p_reason)) NOT BETWEEN 1 AND 1000 THEN
  RAISE EXCEPTION 'cancellation reason is required' USING ERRCODE='22023'; END IF;
 SELECT status INTO v_status FROM qr_sklad.transfers WHERE id=p_transfer_id FOR UPDATE;
 IF NOT FOUND OR v_status<>'draft' THEN RAISE EXCEPTION 'only a draft transfer can be cancelled' USING ERRCODE='P0001'; END IF;
 UPDATE qr_sklad.transfers SET status='cancelled',cancelled_by=p_actor_user_id,cancelled_at=now(),
  cancel_reason=trim(p_reason) WHERE id=p_transfer_id;
 INSERT INTO qr_sklad.audit_log(actor_user_id,action,entity_type,entity_id,event_id,details)
 VALUES(p_actor_user_id,'transfer.draft_cancelled','transfer',p_transfer_id,NULL,
  jsonb_build_object('reason',trim(p_reason),'physical_movement',false));
END; $$;

ALTER TABLE qr_sklad.transfer_lines ADD COLUMN quantity_reversed numeric(20,6) NOT NULL DEFAULT 0
 CHECK(quantity_reversed>=0 AND quantity_reversed<=quantity_received);
CREATE FUNCTION qr_sklad.reverse_transfer_line(p_transfer_id uuid,p_line_id uuid,p_quantity numeric,
 p_actor_user_id uuid,p_reason text) RETURNS uuid LANGUAGE plpgsql AS $$
DECLARE v_transfer qr_sklad.transfers%ROWTYPE; v_line qr_sklad.transfer_lines%ROWTYPE;
 v_destination qr_sklad.stock_balances%ROWTYPE; v_event uuid:=gen_random_uuid();
BEGIN
 PERFORM 1 FROM qr_sklad.app_users WHERE id=p_actor_user_id AND is_active FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'actor is inactive' USING ERRCODE='P0001'; END IF;
 IF p_quantity IS NULL OR p_quantity<=0 OR p_quantity<>round(p_quantity,6)
  OR p_reason IS NULL OR length(trim(p_reason)) NOT BETWEEN 1 AND 1000 THEN
  RAISE EXCEPTION 'positive quantity and reason are required' USING ERRCODE='22023'; END IF;
 SELECT * INTO v_transfer FROM qr_sklad.transfers WHERE id=p_transfer_id FOR UPDATE;
 IF NOT FOUND OR v_transfer.status NOT IN ('dispatched','partially_received','received') THEN
  RAISE EXCEPTION 'transfer is not eligible for physical reversal' USING ERRCODE='P0001'; END IF;
 SELECT * INTO v_line FROM qr_sklad.transfer_lines WHERE id=p_line_id AND transfer_id=p_transfer_id FOR UPDATE;
 IF NOT FOUND OR v_line.quantity_received-v_line.quantity_reversed<p_quantity THEN
  RAISE EXCEPTION 'reversal exceeds received and not-yet-reversed quantity' USING ERRCODE='22023'; END IF;
 PERFORM id FROM qr_sklad.stock_balances WHERE id IN(v_line.source_balance_id,v_line.destination_balance_id)
  ORDER BY id FOR UPDATE;
 SELECT * INTO v_destination FROM qr_sklad.stock_balances WHERE id=v_line.destination_balance_id;
 IF v_destination.quantity-v_destination.reserved_quantity<p_quantity THEN
  RAISE EXCEPTION 'destination stock is not available for reversal' USING ERRCODE='P0001'; END IF;
 UPDATE qr_sklad.stock_balances SET quantity=quantity-p_quantity,updated_at=now() WHERE id=v_line.destination_balance_id;
 UPDATE qr_sklad.stock_balances SET quantity=quantity+p_quantity,updated_at=now() WHERE id=v_line.source_balance_id;
 UPDATE qr_sklad.transfer_lines SET quantity_reversed=quantity_reversed+p_quantity WHERE id=p_line_id;
 INSERT INTO qr_sklad.stock_events(id,event_type,actor_user_id,payload)
 VALUES(v_event,'movement',p_actor_user_id,jsonb_build_object('transfer_id',p_transfer_id,'transfer_line_id',p_line_id,
  'direction','reverse_to_source','quantity',p_quantity,'reason',trim(p_reason)));
 INSERT INTO qr_sklad.stock_movements(event_id,line_no,product_id,from_balance_id,to_balance_id,quantity)
 VALUES(v_event,1,v_line.product_id,v_line.destination_balance_id,v_line.source_balance_id,p_quantity);
 INSERT INTO qr_sklad.audit_log(actor_user_id,action,entity_type,entity_id,event_id,details)
 VALUES(p_actor_user_id,'transfer.physical_reversal','transfer',p_transfer_id,v_event,
  jsonb_build_object('line_id',p_line_id,'quantity',p_quantity,'reason',trim(p_reason)));
 RETURN v_event;
END; $$;

-- Until measured materiality thresholds are approved, any non-zero variance is independently reviewed.
CREATE OR REPLACE FUNCTION qr_sklad.post_inventory_session(p_session_id uuid,p_actor_user_id uuid)
RETURNS uuid LANGUAGE plpgsql AS $$
DECLARE v_session qr_sklad.inventory_sessions%ROWTYPE; v_event uuid:=gen_random_uuid();
 v_line record; v_delta numeric(20,6); v_no integer:=0; v_has_discrepancy boolean;
BEGIN
 PERFORM 1 FROM qr_sklad.app_users WHERE id=p_actor_user_id AND is_active FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'actor is inactive' USING ERRCODE='P0001'; END IF;
 SELECT * INTO v_session FROM qr_sklad.inventory_sessions WHERE id=p_session_id AND status IN ('counted','reviewed') FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'inventory session is not ready to post' USING ERRCODE='P0001'; END IF;
 SELECT EXISTS(SELECT 1 FROM qr_sklad.inventory_lines WHERE session_id=p_session_id
  AND counted_quantity<>system_quantity) INTO v_has_discrepancy;
 IF v_session.status='counted' THEN
  IF v_has_discrepancy OR v_session.started_by IS DISTINCT FROM p_actor_user_id OR EXISTS(
   SELECT 1 FROM qr_sklad.inventory_lines WHERE session_id=p_session_id AND counted_by IS DISTINCT FROM p_actor_user_id)
  THEN RAISE EXCEPTION 'inventory with discrepancy or another counter requires independent review' USING ERRCODE='42501'; END IF;
 ELSIF v_session.reviewed_by IS DISTINCT FROM p_actor_user_id THEN
  RAISE EXCEPTION 'only the independent reviewer may post this inventory session' USING ERRCODE='42501'; END IF;
 IF EXISTS(SELECT 1 FROM qr_sklad.inventory_lines WHERE session_id=p_session_id AND counted_quantity IS NULL) THEN
  RAISE EXCEPTION 'inventory session has uncounted lines' USING ERRCODE='P0001'; END IF;
 PERFORM b.id FROM qr_sklad.stock_balances b JOIN qr_sklad.inventory_lines il ON il.stock_balance_id=b.id
  WHERE il.session_id=p_session_id ORDER BY b.id FOR UPDATE OF b;
 IF EXISTS(SELECT 1 FROM qr_sklad.inventory_lines il JOIN qr_sklad.stock_balances b ON b.id=il.stock_balance_id
  WHERE il.session_id=p_session_id AND (b.quantity<>il.system_quantity OR b.reserved_quantity>il.counted_quantity))
 THEN RAISE EXCEPTION 'inventory snapshot is stale or count would violate reservations' USING ERRCODE='40001'; END IF;
 INSERT INTO qr_sklad.stock_events(id,event_type,actor_user_id,payload)
 VALUES(v_event,'correction',p_actor_user_id,jsonb_build_object('inventory_session_id',p_session_id,
  'reviewed_by',v_session.reviewed_by,'independent_review_required',v_has_discrepancy));
 FOR v_line IN SELECT il.*,b.product_id FROM qr_sklad.inventory_lines il
  JOIN qr_sklad.stock_balances b ON b.id=il.stock_balance_id WHERE il.session_id=p_session_id ORDER BY il.stock_balance_id LOOP
  v_delta:=v_line.counted_quantity-v_line.system_quantity;
  IF v_delta<>0 THEN
   UPDATE qr_sklad.stock_balances SET quantity=v_line.counted_quantity,updated_at=now() WHERE id=v_line.stock_balance_id;
   v_no:=v_no+1;
   INSERT INTO qr_sklad.stock_movements(event_id,line_no,product_id,from_balance_id,to_balance_id,quantity)
   VALUES(v_event,v_no,v_line.product_id,CASE WHEN v_delta<0 THEN v_line.stock_balance_id ELSE NULL END,
    CASE WHEN v_delta>0 THEN v_line.stock_balance_id ELSE NULL END,abs(v_delta));
  END IF;
 END LOOP;
 UPDATE qr_sklad.inventory_sessions SET status='posted' WHERE id=p_session_id;
 INSERT INTO qr_sklad.audit_log(actor_user_id,action,entity_type,entity_id,event_id,details)
 VALUES(p_actor_user_id,'inventory.posted','inventory_session',p_session_id,v_event,
  jsonb_build_object('adjustment_lines',v_no,'reviewed_by',v_session.reviewed_by,
   'independent_review_required',v_has_discrepancy));
 RETURN v_event;
END; $$;

COMMIT;
