-- QR-Sklad migration 0022: controlled physical disposition of rejected partial holds.
-- Additive only; migrations 0001-0021 are immutable.
BEGIN;

INSERT INTO qr_sklad.permissions(permission_key,description)
VALUES ('stock.hold.dispose','Write off rejected held stock through an audited physical movement')
ON CONFLICT(permission_key) DO NOTHING;
INSERT INTO qr_sklad.role_permissions(role_id,permission_id)
SELECT r.id,p.id FROM qr_sklad.roles r CROSS JOIN qr_sklad.permissions p
WHERE r.role_key='admin' AND p.permission_key='stock.hold.dispose'
ON CONFLICT DO NOTHING;

ALTER TABLE qr_sklad.stock_holds DROP CONSTRAINT IF EXISTS stock_holds_status_check;
ALTER TABLE qr_sklad.stock_holds ADD CONSTRAINT stock_holds_status_check
 CHECK(status IN ('active','released','rejected','disposed'));
ALTER TABLE qr_sklad.stock_holds
 ADD COLUMN disposed_by uuid REFERENCES qr_sklad.app_users(id) ON DELETE RESTRICT,
 ADD COLUMN disposed_at timestamptz,
 ADD COLUMN disposition_reason text,
 ADD COLUMN disposition_event_id uuid REFERENCES qr_sklad.stock_events(id) ON DELETE RESTRICT,
 ADD CONSTRAINT stock_holds_disposition_fields_check CHECK(
   (disposed_by IS NULL AND disposed_at IS NULL AND disposition_reason IS NULL AND disposition_event_id IS NULL)
   OR (disposed_by IS NOT NULL AND disposed_at IS NOT NULL
       AND length(trim(coalesce(disposition_reason,'')))>0 AND disposition_event_id IS NOT NULL)
 );

CREATE FUNCTION qr_sklad.dispose_rejected_stock_hold(p_hold uuid,p_reason text,p_actor uuid)
RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog,qr_sklad AS $$
DECLARE
 v_balance uuid; v_product uuid; v_hold_quantity numeric; v_status text;
 v_balance_quantity numeric; v_reserved numeric; v_other_holds numeric;
 v_event uuid:=gen_random_uuid();
BEGIN
 PERFORM 1 FROM qr_sklad.app_users WHERE id=p_actor AND is_active FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'disposition actor is inactive' USING ERRCODE='P0001'; END IF;
 IF p_reason IS NULL OR length(trim(p_reason)) NOT BETWEEN 1 AND 2000 THEN
  RAISE EXCEPTION 'physical disposition reason is required' USING ERRCODE='22023';
 END IF;
 SELECT stock_balance_id,quantity,status INTO v_balance,v_hold_quantity,v_status
 FROM qr_sklad.stock_holds WHERE id=p_hold FOR UPDATE;
 IF NOT FOUND OR v_status<>'rejected' THEN
  RAISE EXCEPTION 'only a rejected stock hold can be physically disposed' USING ERRCODE='P0001';
 END IF;
 SELECT product_id,quantity,reserved_quantity INTO v_product,v_balance_quantity,v_reserved
 FROM qr_sklad.stock_balances WHERE id=v_balance FOR UPDATE;
 IF NOT FOUND OR v_hold_quantity>v_balance_quantity-v_reserved THEN
  RAISE EXCEPTION 'rejected hold no longer fits the physical balance after reservations' USING ERRCODE='23514';
 END IF;
 SELECT coalesce(sum(quantity),0) INTO v_other_holds
 FROM qr_sklad.stock_holds WHERE stock_balance_id=v_balance
   AND status IN ('active','rejected') AND id<>p_hold;
 IF v_reserved+v_other_holds>v_balance_quantity-v_hold_quantity THEN
  RAISE EXCEPTION 'disposition would consume quantity held or reserved for another operation' USING ERRCODE='23514';
 END IF;

 INSERT INTO qr_sklad.stock_events(id,event_type,actor_user_id,payload)
 VALUES(v_event,'write_off',p_actor,jsonb_build_object(
   'stock_hold_id',p_hold,'stock_balance_id',v_balance,'product_id',v_product,
   'quantity',v_hold_quantity,'reason',trim(p_reason),'disposition','rejected_hold'));
 INSERT INTO qr_sklad.stock_movements(event_id,line_no,product_id,from_balance_id,to_balance_id,quantity)
 VALUES(v_event,1,v_product,v_balance,NULL,v_hold_quantity);

 -- Release the hold only inside this transaction, immediately before reducing physical quantity.
 UPDATE qr_sklad.stock_holds
 SET status='disposed',disposed_by=p_actor,disposed_at=now(),
     disposition_reason=trim(p_reason),disposition_event_id=v_event
 WHERE id=p_hold;
 UPDATE qr_sklad.stock_balances SET quantity=quantity-v_hold_quantity WHERE id=v_balance;

 INSERT INTO qr_sklad.audit_log(actor_user_id,action,entity_type,entity_id,event_id,details)
 VALUES(p_actor,'stock.rejected_hold_disposed','stock_hold',p_hold,v_event,
  jsonb_build_object('stock_balance_id',v_balance,'product_id',v_product,
   'quantity',v_hold_quantity,'reason',trim(p_reason)));
 RETURN v_event;
END; $$;

REVOKE ALL ON FUNCTION qr_sklad.dispose_rejected_stock_hold(uuid,text,uuid) FROM PUBLIC;
COMMIT;
