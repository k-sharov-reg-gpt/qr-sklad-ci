-- QR-Sklad PostgreSQL migration v0.2
-- Atomic transfer dispatch and partial receipt; custody and inventory document foundations.
-- Requires 0001_initial_schema.sql and PostgreSQL 15+.
BEGIN;
ALTER TABLE qr_sklad.transfer_lines ADD COLUMN planned_quantity numeric(20,6) NOT NULL DEFAULT 0;
UPDATE qr_sklad.transfer_lines SET planned_quantity=quantity_dispatched;
ALTER TABLE qr_sklad.transfer_lines ADD CONSTRAINT ck_transfer_line_planned_positive CHECK (planned_quantity > 0 OR quantity_dispatched = 0);

CREATE TABLE qr_sklad.custody_records (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 status text NOT NULL DEFAULT 'active' CHECK (status IN ('active','partially_returned','returned','overdue','closed','lost')),
 recipient_type text NOT NULL CHECK (recipient_type IN ('employee','team','department','contractor','other')),
 recipient_ref text NOT NULL,
 purpose_type text NOT NULL CHECK (purpose_type IN ('order','project','machine','repair','maintenance','other','unknown')),
 purpose_ref text,
 handed_over_event_id uuid NOT NULL REFERENCES qr_sklad.stock_events(id),
 created_by uuid REFERENCES qr_sklad.app_users(id),
 handed_over_at timestamptz NOT NULL DEFAULT now(),
 expected_return_at timestamptz,
 closed_at timestamptz,
 CHECK (length(trim(recipient_ref)) > 0)
);
CREATE TABLE qr_sklad.custody_lines (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 custody_id uuid NOT NULL REFERENCES qr_sklad.custody_records(id),
 line_no integer NOT NULL,
 product_id uuid NOT NULL REFERENCES qr_sklad.products(id),
 source_balance_id uuid NOT NULL,
 quantity_handed_over numeric(20,6) NOT NULL CHECK (quantity_handed_over > 0),
 quantity_returned numeric(20,6) NOT NULL DEFAULT 0,
 quantity_damaged numeric(20,6) NOT NULL DEFAULT 0,
 quantity_lost numeric(20,6) NOT NULL DEFAULT 0,
 UNIQUE(custody_id,line_no),
 FOREIGN KEY(source_balance_id,product_id) REFERENCES qr_sklad.stock_balances(id,product_id),
 CHECK(quantity_returned >= 0 AND quantity_damaged >= 0 AND quantity_lost >= 0),
 CHECK(quantity_returned + quantity_damaged + quantity_lost <= quantity_handed_over)
);
CREATE TABLE qr_sklad.inventory_sessions (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 status text NOT NULL DEFAULT 'draft' CHECK(status IN ('draft','in_progress','counted','reviewed','posted','cancelled')),
 started_by uuid REFERENCES qr_sklad.app_users(id),
 reviewed_by uuid REFERENCES qr_sklad.app_users(id),
 started_at timestamptz,
 completed_at timestamptz,
 created_at timestamptz NOT NULL DEFAULT now(),
 notes text
);
CREATE TABLE qr_sklad.inventory_lines (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 session_id uuid NOT NULL REFERENCES qr_sklad.inventory_sessions(id),
 line_no integer NOT NULL,
 stock_balance_id uuid NOT NULL REFERENCES qr_sklad.stock_balances(id),
 system_quantity numeric(20,6) NOT NULL CHECK(system_quantity >= 0),
 counted_quantity numeric(20,6) CHECK(counted_quantity >= 0),
 counted_by uuid REFERENCES qr_sklad.app_users(id),
 counted_at timestamptz,
 discrepancy numeric(20,6) GENERATED ALWAYS AS (COALESCE(counted_quantity,system_quantity)-system_quantity) STORED,
 UNIQUE(session_id,line_no),
 UNIQUE(session_id,stock_balance_id),
 CHECK((counted_quantity IS NULL AND counted_at IS NULL) OR (counted_quantity IS NOT NULL AND counted_at IS NOT NULL))
);
CREATE INDEX ix_custody_active ON qr_sklad.custody_records(status,expected_return_at) WHERE status IN ('active','partially_returned','overdue');
CREATE INDEX ix_inventory_session_status ON qr_sklad.inventory_sessions(status,created_at DESC);

CREATE OR REPLACE FUNCTION qr_sklad.dispatch_transfer(p_transfer_id uuid,p_actor_user_id uuid)
RETURNS uuid LANGUAGE plpgsql AS $$
DECLARE v_transfer qr_sklad.transfers%ROWTYPE; v_event_id uuid := gen_random_uuid(); v_line record;
BEGIN
 SELECT * INTO v_transfer FROM qr_sklad.transfers WHERE id=p_transfer_id FOR UPDATE;
 IF NOT FOUND OR v_transfer.status <> 'draft' THEN RAISE EXCEPTION 'transfer must exist in draft status' USING ERRCODE='P0001'; END IF;
 IF NOT EXISTS (SELECT 1 FROM qr_sklad.transfer_lines WHERE transfer_id=p_transfer_id) THEN RAISE EXCEPTION 'transfer has no lines' USING ERRCODE='P0001'; END IF;
 IF EXISTS (SELECT 1 FROM qr_sklad.transfer_lines WHERE transfer_id=p_transfer_id AND planned_quantity <= 0) THEN RAISE EXCEPTION 'every transfer line requires a positive planned quantity' USING ERRCODE='P0001'; END IF;
 IF EXISTS (
  SELECT 1 FROM qr_sklad.transfer_lines tl
  JOIN qr_sklad.stock_balances s ON s.id=tl.source_balance_id
  JOIN qr_sklad.stock_balances t ON t.id=tl.transit_balance_id
  JOIN qr_sklad.stock_balances d ON d.id=tl.destination_balance_id
  WHERE tl.transfer_id=p_transfer_id AND
   (s.location_id<>v_transfer.source_location_id OR t.location_id<>v_transfer.transit_location_id OR d.location_id<>v_transfer.destination_location_id OR
    s.product_id<>tl.product_id OR t.product_id<>tl.product_id OR d.product_id<>tl.product_id)
 ) THEN RAISE EXCEPTION 'transfer line balances do not match document locations/products' USING ERRCODE='23514'; END IF;
 PERFORM b.id FROM qr_sklad.stock_balances b
  JOIN qr_sklad.transfer_lines tl ON b.id IN (tl.source_balance_id,tl.transit_balance_id,tl.destination_balance_id)
  WHERE tl.transfer_id=p_transfer_id ORDER BY b.id FOR UPDATE OF b;
 IF EXISTS (SELECT 1 FROM qr_sklad.transfer_lines tl JOIN qr_sklad.stock_balances s ON s.id=tl.source_balance_id
            WHERE tl.transfer_id=p_transfer_id AND s.quantity-s.reserved_quantity<tl.planned_quantity) THEN
  RAISE EXCEPTION 'insufficient available stock for complete transfer' USING ERRCODE='P0001';
 END IF;
 INSERT INTO qr_sklad.stock_events(id,event_type,actor_user_id,payload)
 VALUES(v_event_id,'transfer_dispatch',p_actor_user_id,jsonb_build_object('transfer_id',p_transfer_id,'line_count',(SELECT count(*) FROM qr_sklad.transfer_lines WHERE transfer_id=p_transfer_id)));
 FOR v_line IN SELECT tl.* FROM qr_sklad.transfer_lines tl WHERE tl.transfer_id=p_transfer_id ORDER BY tl.line_no LOOP
  UPDATE qr_sklad.stock_balances SET quantity=quantity-v_line.planned_quantity,updated_at=now() WHERE id=v_line.source_balance_id;
  UPDATE qr_sklad.stock_balances SET quantity=quantity+v_line.planned_quantity,updated_at=now() WHERE id=v_line.transit_balance_id;
  UPDATE qr_sklad.transfer_lines SET quantity_dispatched=v_line.planned_quantity,quantity_received=0 WHERE id=v_line.id;
  INSERT INTO qr_sklad.stock_movements(event_id,line_no,product_id,from_balance_id,to_balance_id,quantity)
   VALUES(v_event_id,v_line.line_no,v_line.product_id,v_line.source_balance_id,v_line.transit_balance_id,v_line.planned_quantity);
 END LOOP;
 UPDATE qr_sklad.transfers SET status='dispatched',dispatched_at=now() WHERE id=p_transfer_id;
 RETURN v_event_id;
END;
$$;

-- p_receipts: [{"line_id":"UUID","quantity":"2.000000"}, ...]
CREATE OR REPLACE FUNCTION qr_sklad.receive_transfer_lines(p_transfer_id uuid,p_receipts jsonb,p_actor_user_id uuid)
RETURNS uuid LANGUAGE plpgsql AS $$
DECLARE v_transfer qr_sklad.transfers%ROWTYPE; v_event_id uuid := gen_random_uuid(); v_item record; v_line qr_sklad.transfer_lines%ROWTYPE; v_qty numeric; v_line_no integer := 0;
BEGIN
 IF p_receipts IS NULL OR jsonb_typeof(p_receipts)<>'array' OR jsonb_array_length(p_receipts)=0 THEN RAISE EXCEPTION 'receipt lines must be a non-empty JSON array' USING ERRCODE='22023'; END IF;
 SELECT * INTO v_transfer FROM qr_sklad.transfers WHERE id=p_transfer_id FOR UPDATE;
 IF NOT FOUND OR v_transfer.status NOT IN ('dispatched','partially_received') THEN RAISE EXCEPTION 'transfer is not awaiting receipt' USING ERRCODE='P0001'; END IF;
 IF EXISTS (SELECT 1 FROM jsonb_to_recordset(p_receipts) AS x(line_id uuid,quantity numeric) GROUP BY line_id HAVING count(*)>1) THEN RAISE EXCEPTION 'duplicate transfer line in receipt' USING ERRCODE='22023'; END IF;
 PERFORM b.id FROM qr_sklad.stock_balances b
  JOIN qr_sklad.transfer_lines tl ON b.id IN (tl.transit_balance_id,tl.destination_balance_id)
  JOIN jsonb_to_recordset(p_receipts) AS x(line_id uuid,quantity numeric) ON x.line_id=tl.id
  WHERE tl.transfer_id=p_transfer_id ORDER BY b.id FOR UPDATE OF b;
 FOR v_item IN SELECT x.line_id,x.quantity FROM jsonb_to_recordset(p_receipts) AS x(line_id uuid,quantity numeric) ORDER BY x.line_id LOOP
  SELECT * INTO v_line FROM qr_sklad.transfer_lines WHERE id=v_item.line_id AND transfer_id=p_transfer_id;
  IF NOT FOUND THEN RAISE EXCEPTION 'receipt references unknown transfer line' USING ERRCODE='P0001'; END IF;
  v_qty:=v_item.quantity;
  IF v_qty IS NULL OR v_qty<=0 OR v_qty<>round(v_qty,6) OR v_line.quantity_received+v_qty>v_line.quantity_dispatched THEN RAISE EXCEPTION 'invalid or excessive receipt quantity' USING ERRCODE='22023'; END IF;
  IF (SELECT quantity FROM qr_sklad.stock_balances WHERE id=v_line.transit_balance_id)<v_qty THEN RAISE EXCEPTION 'transit balance is lower than receipt quantity' USING ERRCODE='23514'; END IF;
 END LOOP;
 INSERT INTO qr_sklad.stock_events(id,event_type,actor_user_id,payload) VALUES(v_event_id,'transfer_receipt',p_actor_user_id,jsonb_build_object('transfer_id',p_transfer_id,'receipts',p_receipts));
 FOR v_item IN SELECT x.line_id,x.quantity FROM jsonb_to_recordset(p_receipts) AS x(line_id uuid,quantity numeric) ORDER BY x.line_id LOOP
  v_line_no:=v_line_no+1; SELECT * INTO v_line FROM qr_sklad.transfer_lines WHERE id=v_item.line_id; v_qty:=v_item.quantity;
  UPDATE qr_sklad.stock_balances SET quantity=quantity-v_qty,updated_at=now() WHERE id=v_line.transit_balance_id;
  UPDATE qr_sklad.stock_balances SET quantity=quantity+v_qty,updated_at=now() WHERE id=v_line.destination_balance_id;
  UPDATE qr_sklad.transfer_lines SET quantity_received=quantity_received+v_qty WHERE id=v_line.id;
  INSERT INTO qr_sklad.stock_movements(event_id,line_no,product_id,from_balance_id,to_balance_id,quantity)
   VALUES(v_event_id,v_line_no,v_line.product_id,v_line.transit_balance_id,v_line.destination_balance_id,v_qty);
 END LOOP;
 UPDATE qr_sklad.transfers t SET status=CASE WHEN NOT EXISTS (SELECT 1 FROM qr_sklad.transfer_lines tl WHERE tl.transfer_id=p_transfer_id AND tl.quantity_received<tl.quantity_dispatched) THEN 'received' ELSE 'partially_received' END,
 completed_at=CASE WHEN NOT EXISTS (SELECT 1 FROM qr_sklad.transfer_lines tl WHERE tl.transfer_id=p_transfer_id AND tl.quantity_received<tl.quantity_dispatched) THEN now() ELSE NULL END
 WHERE t.id=p_transfer_id;
 RETURN v_event_id;
END;
$$;
COMMIT;
