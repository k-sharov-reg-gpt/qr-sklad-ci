-- QR-Sklad migration 0020: partial disputed-quantity holds and inspection.
-- Additive only; migrations 0001-0019 are immutable.
BEGIN;

INSERT INTO qr_sklad.permissions(permission_key,description) VALUES
 ('stock.hold.manage','Place a partial hold on disputed stock quantity'),
 ('stock.hold.inspect','Inspect and release or reject a disputed stock hold')
ON CONFLICT(permission_key) DO NOTHING;

INSERT INTO qr_sklad.role_permissions(role_id,permission_id)
SELECT r.id,p.id FROM qr_sklad.roles r CROSS JOIN qr_sklad.permissions p
WHERE r.role_key='admin' AND p.permission_key IN ('stock.hold.manage','stock.hold.inspect')
ON CONFLICT DO NOTHING;

ALTER TABLE qr_sklad.stock_events DROP CONSTRAINT IF EXISTS stock_events_event_type_check;
ALTER TABLE qr_sklad.stock_events ADD CONSTRAINT stock_events_event_type_check CHECK(event_type IN (
 'receipt','placement','movement','transfer_created','transfer_dispatch','transfer_receipt',
 'reservation_created','reservation_released','reservation_fulfilled',
 'issue','custody_handover','custody_return','custody_extended','custody_overdue','custody_closed','consumption_confirmed',
 'inventory_counted','correction','write_off','quality_changed','qr_replaced','external_sync',
 'stock_hold_created','stock_hold_released','stock_hold_rejected'
));

CREATE TABLE qr_sklad.stock_holds (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 stock_balance_id uuid NOT NULL REFERENCES qr_sklad.stock_balances(id) ON DELETE RESTRICT,
 quantity numeric(20,6) NOT NULL CHECK(quantity>0),
 status text NOT NULL DEFAULT 'active' CHECK(status IN ('active','released','rejected')),
 source_type text NOT NULL CHECK(source_type IN ('inventory','damage','quality_review','other')),
 source_ref text,
 reason text NOT NULL CHECK(length(trim(reason)) BETWEEN 1 AND 2000),
 created_by uuid NOT NULL REFERENCES qr_sklad.app_users(id) ON DELETE RESTRICT,
 created_at timestamptz NOT NULL DEFAULT now(),
 created_event_id uuid NOT NULL REFERENCES qr_sklad.stock_events(id) ON DELETE RESTRICT,
 inspected_by uuid REFERENCES qr_sklad.app_users(id) ON DELETE RESTRICT,
 inspected_at timestamptz,
 inspection_notes text,
 inspection_event_id uuid REFERENCES qr_sklad.stock_events(id) ON DELETE RESTRICT,
 CHECK((inspected_at IS NULL AND inspected_by IS NULL AND inspection_event_id IS NULL)
    OR (inspected_at IS NOT NULL AND inspected_by IS NOT NULL AND inspection_event_id IS NOT NULL))
);
CREATE INDEX ix_stock_holds_active_balance ON qr_sklad.stock_holds(stock_balance_id,created_at)
 WHERE status IN ('active','rejected');
CREATE INDEX ix_stock_holds_status ON qr_sklad.stock_holds(status,created_at DESC);

CREATE FUNCTION qr_sklad.guard_stock_balance_holds() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE v_held numeric;
BEGIN
 SELECT coalesce(sum(quantity),0) INTO v_held
 FROM qr_sklad.stock_holds
 WHERE stock_balance_id=NEW.id AND status IN ('active','rejected');
 IF NEW.reserved_quantity+v_held>NEW.quantity THEN
  RAISE EXCEPTION 'stock quantity cannot fall below reservations plus disputed holds' USING ERRCODE='23514';
 END IF;
 IF v_held>0 AND NEW.quality_status<>'good' THEN
  RAISE EXCEPTION 'stock quality cannot be changed while a partial hold is active' USING ERRCODE='23514';
 END IF;
 RETURN NEW;
END; $$;
CREATE TRIGGER trg_stock_balance_hold_guard
 BEFORE UPDATE OF quantity,reserved_quantity,quality_status ON qr_sklad.stock_balances
 FOR EACH ROW EXECUTE FUNCTION qr_sklad.guard_stock_balance_holds();

CREATE FUNCTION qr_sklad.guard_stock_hold_balance() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE v_quantity numeric; v_reserved numeric; v_quality text; v_other_holds numeric;
BEGIN
 IF NEW.status IN ('active','rejected') THEN
  SELECT quantity,reserved_quantity,quality_status INTO v_quantity,v_reserved,v_quality
  FROM qr_sklad.stock_balances WHERE id=NEW.stock_balance_id FOR UPDATE;
  IF NOT FOUND OR v_quality<>'good' THEN
   RAISE EXCEPTION 'partial holds require a good-quality stock balance' USING ERRCODE='23514';
  END IF;
  SELECT coalesce(sum(quantity),0) INTO v_other_holds
  FROM qr_sklad.stock_holds
  WHERE stock_balance_id=NEW.stock_balance_id AND status IN ('active','rejected')
    AND id IS DISTINCT FROM NEW.id;
  IF v_reserved+v_other_holds+NEW.quantity>v_quantity THEN
   RAISE EXCEPTION 'partial hold exceeds unreserved and unheld stock quantity' USING ERRCODE='23514';
  END IF;
 END IF;
 RETURN NEW;
END; $$;
CREATE TRIGGER trg_stock_hold_balance_guard
 BEFORE INSERT OR UPDATE OF stock_balance_id,quantity,status ON qr_sklad.stock_holds
 FOR EACH ROW EXECUTE FUNCTION qr_sklad.guard_stock_hold_balance();

CREATE FUNCTION qr_sklad.create_stock_hold(p_balance uuid,p_quantity numeric,p_source_type text,
 p_source_ref text,p_reason text,p_actor uuid)
RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog,qr_sklad AS $$
DECLARE v_id uuid:=gen_random_uuid(); v_event uuid:=gen_random_uuid();
 v_product uuid; v_quantity numeric; v_reserved numeric; v_quality text; v_precision integer; v_held numeric;
BEGIN
 PERFORM 1 FROM qr_sklad.app_users WHERE id=p_actor AND is_active FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'actor is inactive' USING ERRCODE='P0001'; END IF;
 SELECT b.product_id,b.quantity,b.reserved_quantity,b.quality_status,p.quantity_precision
 INTO v_product,v_quantity,v_reserved,v_quality,v_precision
 FROM qr_sklad.stock_balances b JOIN qr_sklad.products p ON p.id=b.product_id
 WHERE b.id=p_balance AND p.is_active FOR UPDATE OF b;
 IF NOT FOUND OR v_quality<>'good' THEN
  RAISE EXCEPTION 'only active good-quality stock can be partially held' USING ERRCODE='P0001';
 END IF;
 SELECT coalesce(sum(quantity),0) INTO v_held FROM qr_sklad.stock_holds
 WHERE stock_balance_id=p_balance AND status IN ('active','rejected');
 IF p_quantity IS NULL OR p_quantity<=0 OR p_quantity<>round(p_quantity,v_precision)
    OR p_quantity>v_quantity-v_reserved-v_held THEN
  RAISE EXCEPTION 'hold quantity exceeds unreserved and unheld good stock' USING ERRCODE='22023';
 END IF;
 IF p_source_type IS NULL OR p_source_type NOT IN ('inventory','damage','quality_review','other')
    OR p_reason IS NULL OR length(trim(p_reason)) NOT BETWEEN 1 AND 2000 THEN
  RAISE EXCEPTION 'hold source and reason are required' USING ERRCODE='22023';
 END IF;
 INSERT INTO qr_sklad.stock_events(id,event_type,actor_user_id,payload)
 VALUES(v_event,'stock_hold_created',p_actor,
  jsonb_build_object('stock_balance_id',p_balance,'product_id',v_product,
   'quantity',p_quantity,'source_type',p_source_type,'source_ref',p_source_ref,'reason',trim(p_reason)));
 INSERT INTO qr_sklad.stock_holds(id,stock_balance_id,quantity,source_type,source_ref,reason,created_by,created_event_id)
 VALUES(v_id,p_balance,p_quantity,p_source_type,p_source_ref,trim(p_reason),p_actor,v_event);
 INSERT INTO qr_sklad.audit_log(actor_user_id,action,entity_type,entity_id,event_id,details)
 VALUES(p_actor,'stock.partial_hold_created','stock_hold',v_id,v_event,
  jsonb_build_object('stock_balance_id',p_balance,'quantity',p_quantity,'source_type',p_source_type,'source_ref',p_source_ref));
 RETURN v_id;
END; $$;

CREATE FUNCTION qr_sklad.inspect_stock_hold(p_hold uuid,p_decision text,p_notes text,p_actor uuid)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog,qr_sklad AS $$
DECLARE v_balance uuid; v_quantity numeric; v_event uuid:=gen_random_uuid(); v_status text;
BEGIN
 PERFORM 1 FROM qr_sklad.app_users WHERE id=p_actor AND is_active FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'actor is inactive' USING ERRCODE='P0001'; END IF;
 IF p_decision IS NULL OR p_decision NOT IN ('release','reject') OR p_notes IS NULL OR length(trim(p_notes)) NOT BETWEEN 1 AND 2000 THEN
  RAISE EXCEPTION 'inspection decision and notes are required' USING ERRCODE='22023';
 END IF;
 SELECT stock_balance_id,quantity,status INTO v_balance,v_quantity,v_status
 FROM qr_sklad.stock_holds WHERE id=p_hold FOR UPDATE;
 IF NOT FOUND OR v_status<>'active' THEN
  RAISE EXCEPTION 'only an active stock hold can be inspected' USING ERRCODE='P0001';
 END IF;
 INSERT INTO qr_sklad.stock_events(id,event_type,actor_user_id,payload)
 VALUES(v_event,CASE WHEN p_decision='release' THEN 'stock_hold_released' ELSE 'stock_hold_rejected' END,
  p_actor,jsonb_build_object('stock_hold_id',p_hold,'stock_balance_id',v_balance,
   'quantity',v_quantity,'decision',p_decision,'notes',trim(p_notes)));
 UPDATE qr_sklad.stock_holds SET status=CASE WHEN p_decision='release' THEN 'released' ELSE 'rejected' END,
  inspected_by=p_actor,inspected_at=now(),inspection_notes=trim(p_notes),inspection_event_id=v_event
 WHERE id=p_hold;
 INSERT INTO qr_sklad.audit_log(actor_user_id,action,entity_type,entity_id,event_id,details)
 VALUES(p_actor,CASE WHEN p_decision='release' THEN 'stock.partial_hold_released' ELSE 'stock.partial_hold_rejected' END,
  'stock_hold',p_hold,v_event,jsonb_build_object('decision',p_decision,'notes',trim(p_notes)));
END; $$;

REVOKE ALL ON FUNCTION qr_sklad.create_stock_hold(uuid,numeric,text,text,text,uuid) FROM PUBLIC;
REVOKE ALL ON FUNCTION qr_sklad.inspect_stock_hold(uuid,text,text,uuid) FROM PUBLIC;

COMMIT;
