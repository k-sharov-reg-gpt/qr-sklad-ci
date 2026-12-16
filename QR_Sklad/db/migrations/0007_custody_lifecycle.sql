-- QR-Sklad migration v0.7: custody extension, overdue transition and close.
-- Additive only; migrations 0001-0006 remain immutable.
BEGIN;

ALTER TABLE qr_sklad.stock_events DROP CONSTRAINT stock_events_event_type_check;
ALTER TABLE qr_sklad.stock_events ADD CONSTRAINT stock_events_event_type_check CHECK (event_type IN (
 'receipt','placement','movement','transfer_created','transfer_dispatch','transfer_receipt',
 'reservation_created','reservation_released','reservation_fulfilled',
 'issue','custody_handover','custody_return','custody_extended','custody_overdue','custody_closed',
 'consumption_confirmed','inventory_counted','correction','write_off','quality_changed','qr_replaced','external_sync'
));

CREATE OR REPLACE FUNCTION qr_sklad.extend_custody(
 p_custody_id uuid,p_expected_return_at timestamptz,p_actor_user_id uuid
) RETURNS uuid LANGUAGE plpgsql AS $$
DECLARE v_record qr_sklad.custody_records%ROWTYPE; v_event uuid:=gen_random_uuid();
BEGIN
 PERFORM 1 FROM qr_sklad.app_users WHERE id=p_actor_user_id AND is_active FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'actor does not exist or is inactive' USING ERRCODE='P0001'; END IF;
 SELECT * INTO v_record FROM qr_sklad.custody_records WHERE id=p_custody_id FOR UPDATE;
 IF NOT FOUND OR v_record.status NOT IN ('active','partially_returned','overdue') THEN
  RAISE EXCEPTION 'custody record cannot be extended' USING ERRCODE='P0001';
 END IF;
 IF p_expected_return_at IS NULL OR p_expected_return_at<=now()
    OR v_record.expected_return_at IS NOT NULL AND p_expected_return_at<=v_record.expected_return_at THEN
  RAISE EXCEPTION 'new expected return date must be in the future and later than current date' USING ERRCODE='22023';
 END IF;
 INSERT INTO qr_sklad.stock_events(id,event_type,actor_user_id,payload)
 VALUES(v_event,'custody_extended',p_actor_user_id,
  jsonb_build_object('custody_id',p_custody_id,'previous_expected_return_at',v_record.expected_return_at,
                     'expected_return_at',p_expected_return_at));
 UPDATE qr_sklad.custody_records SET expected_return_at=p_expected_return_at,
  status=CASE WHEN EXISTS (
   SELECT 1 FROM qr_sklad.custody_lines cl WHERE cl.custody_id=p_custody_id
    AND cl.quantity_returned+cl.quantity_damaged+cl.quantity_lost>0
  ) THEN 'partially_returned' ELSE 'active' END
 WHERE id=p_custody_id;
 INSERT INTO qr_sklad.audit_log(actor_user_id,action,entity_type,entity_id,event_id,details)
 VALUES(p_actor_user_id,'custody.extended','custody',p_custody_id,v_event,
  jsonb_build_object('previous_expected_return_at',v_record.expected_return_at,
                     'expected_return_at',p_expected_return_at));
 RETURN v_event;
END;
$$;

CREATE OR REPLACE FUNCTION qr_sklad.mark_custody_overdue(
 p_custody_id uuid,p_actor_user_id uuid
) RETURNS uuid LANGUAGE plpgsql AS $$
DECLARE v_record qr_sklad.custody_records%ROWTYPE; v_event uuid:=gen_random_uuid();
BEGIN
 PERFORM 1 FROM qr_sklad.app_users WHERE id=p_actor_user_id AND is_active FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'actor does not exist or is inactive' USING ERRCODE='P0001'; END IF;
 SELECT * INTO v_record FROM qr_sklad.custody_records WHERE id=p_custody_id FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'custody record not found' USING ERRCODE='P0001'; END IF;
 IF v_record.status='overdue' THEN RETURN NULL; END IF;
 IF v_record.status NOT IN ('active','partially_returned') OR
    v_record.expected_return_at IS NULL OR v_record.expected_return_at>now() OR
    NOT EXISTS (SELECT 1 FROM qr_sklad.custody_lines cl WHERE cl.custody_id=p_custody_id
     AND cl.quantity_returned+cl.quantity_damaged+cl.quantity_lost<cl.quantity_handed_over) THEN
  RAISE EXCEPTION 'custody record is not overdue' USING ERRCODE='P0001';
 END IF;
 INSERT INTO qr_sklad.stock_events(id,event_type,actor_user_id,payload)
 VALUES(v_event,'custody_overdue',p_actor_user_id,
  jsonb_build_object('custody_id',p_custody_id,'expected_return_at',v_record.expected_return_at));
 UPDATE qr_sklad.custody_records SET status='overdue' WHERE id=p_custody_id;
 INSERT INTO qr_sklad.audit_log(actor_user_id,action,entity_type,entity_id,event_id,details)
 VALUES(p_actor_user_id,'custody.overdue','custody',p_custody_id,v_event,
  jsonb_build_object('expected_return_at',v_record.expected_return_at));
 RETURN v_event;
END;
$$;

CREATE OR REPLACE FUNCTION qr_sklad.close_custody(
 p_custody_id uuid,p_actor_user_id uuid
) RETURNS uuid LANGUAGE plpgsql AS $$
DECLARE v_record qr_sklad.custody_records%ROWTYPE; v_event uuid:=gen_random_uuid();
BEGIN
 PERFORM 1 FROM qr_sklad.app_users WHERE id=p_actor_user_id AND is_active FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'actor does not exist or is inactive' USING ERRCODE='P0001'; END IF;
 SELECT * INTO v_record FROM qr_sklad.custody_records WHERE id=p_custody_id FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'custody record not found' USING ERRCODE='P0001'; END IF;
 IF v_record.status='closed' THEN RETURN NULL; END IF;
 IF v_record.status<>'returned' OR EXISTS (
  SELECT 1 FROM qr_sklad.custody_lines cl WHERE cl.custody_id=p_custody_id
   AND cl.quantity_returned+cl.quantity_damaged+cl.quantity_lost<cl.quantity_handed_over
 ) THEN
  RAISE EXCEPTION 'custody cannot be closed while quantities remain outstanding' USING ERRCODE='P0001';
 END IF;
 INSERT INTO qr_sklad.stock_events(id,event_type,actor_user_id,payload)
 VALUES(v_event,'custody_closed',p_actor_user_id,jsonb_build_object('custody_id',p_custody_id));
 UPDATE qr_sklad.custody_records SET status='closed',closed_at=COALESCE(closed_at,now())
 WHERE id=p_custody_id;
 INSERT INTO qr_sklad.audit_log(actor_user_id,action,entity_type,entity_id,event_id,details)
 VALUES(p_actor_user_id,'custody.closed','custody',p_custody_id,v_event,'{}'::jsonb);
 RETURN v_event;
END;
$$;

COMMIT;
