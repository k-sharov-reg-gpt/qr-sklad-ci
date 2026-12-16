-- QR-Sklad migration 0019: supplier and procurement workflow.
-- Additive only; migrations 0001-0018 are immutable. No prices, taxes or payment terms are inferred.
BEGIN;

INSERT INTO qr_sklad.permissions(permission_key,description) VALUES
 ('project.read','Read projects, plan versions and BOM versions'),
 ('supplier.manage','Create and maintain supplier master records'),
 ('procurement.request','Prepare and submit purchase requests'),
 ('procurement.approve','Review and approve purchase requests'),
 ('procurement.order','Create and approve purchase orders'),
 ('procurement.receive','Register physical purchase receipts'),
 ('procurement.claim','Review and resolve supplier discrepancies')
ON CONFLICT(permission_key) DO NOTHING;

INSERT INTO qr_sklad.role_permissions(role_id,permission_id)
SELECT r.id,p.id FROM qr_sklad.roles r CROSS JOIN qr_sklad.permissions p
WHERE r.role_key='admin'
  AND p.permission_key IN ('project.read','supplier.manage','procurement.request',
      'procurement.approve','procurement.order','procurement.receive','procurement.claim')
ON CONFLICT DO NOTHING;

CREATE TABLE qr_sklad.suppliers (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 supplier_code text NOT NULL UNIQUE CHECK(length(trim(supplier_code)) BETWEEN 1 AND 64),
 name text NOT NULL CHECK(length(trim(name)) BETWEEN 1 AND 200),
 notes text NOT NULL DEFAULT '',
 is_active boolean NOT NULL DEFAULT true,
 created_by uuid NOT NULL REFERENCES qr_sklad.app_users(id) ON DELETE RESTRICT,
 created_at timestamptz NOT NULL DEFAULT now(),
 updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ix_suppliers_active_name ON qr_sklad.suppliers(is_active,name);

CREATE TABLE qr_sklad.purchase_requests (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 request_code text NOT NULL UNIQUE CHECK(length(trim(request_code)) BETWEEN 1 AND 64),
 title text NOT NULL CHECK(length(trim(title)) BETWEEN 1 AND 200),
 project_id uuid REFERENCES qr_sklad.projects(id) ON DELETE RESTRICT,
 status text NOT NULL DEFAULT 'draft'
   CHECK(status IN ('draft','submitted','approved','rejected','cancelled')),
 notes text NOT NULL DEFAULT '',
 created_by uuid NOT NULL REFERENCES qr_sklad.app_users(id) ON DELETE RESTRICT,
 created_at timestamptz NOT NULL DEFAULT now(),
 submitted_at timestamptz,
 reviewed_by uuid REFERENCES qr_sklad.app_users(id) ON DELETE RESTRICT,
 reviewed_at timestamptz,
 review_notes text
);
CREATE INDEX ix_purchase_requests_status ON qr_sklad.purchase_requests(status,created_at DESC);

CREATE TABLE qr_sklad.purchase_request_lines (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 request_id uuid NOT NULL REFERENCES qr_sklad.purchase_requests(id) ON DELETE RESTRICT,
 line_no integer NOT NULL CHECK(line_no>0),
 product_id uuid NOT NULL REFERENCES qr_sklad.products(id) ON DELETE RESTRICT,
 requested_quantity numeric(20,6) NOT NULL CHECK(requested_quantity>0),
 notes text NOT NULL DEFAULT '',
 created_at timestamptz NOT NULL DEFAULT now(),
 UNIQUE(request_id,line_no)
);
CREATE INDEX ix_purchase_request_lines_request ON qr_sklad.purchase_request_lines(request_id,line_no);

CREATE TABLE qr_sklad.purchase_orders (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 order_code text NOT NULL UNIQUE CHECK(length(trim(order_code)) BETWEEN 1 AND 64),
 request_id uuid NOT NULL UNIQUE REFERENCES qr_sklad.purchase_requests(id) ON DELETE RESTRICT,
 supplier_id uuid NOT NULL REFERENCES qr_sklad.suppliers(id) ON DELETE RESTRICT,
 status text NOT NULL DEFAULT 'draft'
   CHECK(status IN ('draft','approved','partially_received','received','closed','cancelled')),
 created_by uuid NOT NULL REFERENCES qr_sklad.app_users(id) ON DELETE RESTRICT,
 created_at timestamptz NOT NULL DEFAULT now(),
 approved_by uuid REFERENCES qr_sklad.app_users(id) ON DELETE RESTRICT,
 approved_at timestamptz
);
CREATE INDEX ix_purchase_orders_supplier_status ON qr_sklad.purchase_orders(supplier_id,status,created_at DESC);

CREATE TABLE qr_sklad.purchase_order_lines (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 order_id uuid NOT NULL REFERENCES qr_sklad.purchase_orders(id) ON DELETE RESTRICT,
 request_line_id uuid NOT NULL REFERENCES qr_sklad.purchase_request_lines(id) ON DELETE RESTRICT,
 line_no integer NOT NULL CHECK(line_no>0),
 product_id uuid NOT NULL REFERENCES qr_sklad.products(id) ON DELETE RESTRICT,
 ordered_quantity numeric(20,6) NOT NULL CHECK(ordered_quantity>0),
 received_quantity numeric(20,6) NOT NULL DEFAULT 0 CHECK(received_quantity>=0 AND received_quantity<=ordered_quantity),
 notes text NOT NULL DEFAULT '',
 UNIQUE(order_id,line_no),
 UNIQUE(order_id,request_line_id)
);
CREATE INDEX ix_purchase_order_lines_order ON qr_sklad.purchase_order_lines(order_id,line_no);

CREATE TABLE qr_sklad.purchase_receipts (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 receipt_code text NOT NULL UNIQUE CHECK(length(trim(receipt_code)) BETWEEN 1 AND 64),
 order_id uuid NOT NULL REFERENCES qr_sklad.purchase_orders(id) ON DELETE RESTRICT,
 source_reference text NOT NULL DEFAULT '',
 received_at timestamptz NOT NULL DEFAULT now(),
 created_by uuid NOT NULL REFERENCES qr_sklad.app_users(id) ON DELETE RESTRICT,
 created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ix_purchase_receipts_order ON qr_sklad.purchase_receipts(order_id,received_at DESC);

CREATE TABLE qr_sklad.purchase_receipt_lines (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 receipt_id uuid NOT NULL REFERENCES qr_sklad.purchase_receipts(id) ON DELETE RESTRICT,
 order_line_id uuid NOT NULL REFERENCES qr_sklad.purchase_order_lines(id) ON DELETE RESTRICT,
 quantity_received numeric(20,6) NOT NULL CHECK(quantity_received>0),
 quantity_accepted numeric(20,6) NOT NULL CHECK(quantity_accepted>=0 AND quantity_accepted<=quantity_received),
 stock_event_id uuid UNIQUE REFERENCES qr_sklad.stock_events(id) ON DELETE RESTRICT,
 discrepancy_reason text,
 created_at timestamptz NOT NULL DEFAULT now(),
 CHECK((quantity_accepted=0 AND stock_event_id IS NULL) OR (quantity_accepted>0 AND stock_event_id IS NOT NULL)),
 CHECK((quantity_received=quantity_accepted) OR length(trim(coalesce(discrepancy_reason,'')))>0)
);
CREATE INDEX ix_purchase_receipt_lines_receipt ON qr_sklad.purchase_receipt_lines(receipt_id);

CREATE TABLE qr_sklad.purchase_claims (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 receipt_line_id uuid NOT NULL REFERENCES qr_sklad.purchase_receipt_lines(id) ON DELETE RESTRICT,
 status text NOT NULL DEFAULT 'open' CHECK(status IN ('open','investigating','resolved','closed')),
 reason text NOT NULL CHECK(length(trim(reason)) BETWEEN 1 AND 2000),
 resolution_notes text,
 created_at timestamptz NOT NULL DEFAULT now(),
 resolved_by uuid REFERENCES qr_sklad.app_users(id) ON DELETE RESTRICT,
 resolved_at timestamptz
);
CREATE INDEX ix_purchase_claims_status ON qr_sklad.purchase_claims(status,created_at DESC);

CREATE FUNCTION qr_sklad.create_supplier(p_code text,p_name text,p_notes text,p_actor uuid)
RETURNS uuid LANGUAGE plpgsql AS $$
DECLARE v_id uuid:=gen_random_uuid();
BEGIN
 PERFORM 1 FROM qr_sklad.app_users WHERE id=p_actor AND is_active FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'actor is inactive' USING ERRCODE='P0001'; END IF;
 IF p_code IS NULL OR length(trim(p_code)) NOT BETWEEN 1 AND 64
    OR p_name IS NULL OR length(trim(p_name)) NOT BETWEEN 1 AND 200 THEN
  RAISE EXCEPTION 'supplier code and name are required' USING ERRCODE='22023';
 END IF;
 INSERT INTO qr_sklad.suppliers(id,supplier_code,name,notes,created_by)
 VALUES(v_id,trim(p_code),trim(p_name),coalesce(p_notes,''),p_actor);
 INSERT INTO qr_sklad.audit_log(actor_user_id,action,entity_type,entity_id,details)
 VALUES(p_actor,'supplier.created','supplier',v_id,jsonb_build_object('supplier_code',trim(p_code)));
 RETURN v_id;
END; $$;

CREATE FUNCTION qr_sklad.create_purchase_request(p_code text,p_title text,p_project uuid,p_notes text,p_actor uuid)
RETURNS uuid LANGUAGE plpgsql AS $$
DECLARE v_id uuid:=gen_random_uuid();
BEGIN
 PERFORM 1 FROM qr_sklad.app_users WHERE id=p_actor AND is_active FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'actor is inactive' USING ERRCODE='P0001'; END IF;
 IF p_code IS NULL OR length(trim(p_code)) NOT BETWEEN 1 AND 64
    OR p_title IS NULL OR length(trim(p_title)) NOT BETWEEN 1 AND 200 THEN
  RAISE EXCEPTION 'request code and title are required' USING ERRCODE='22023';
 END IF;
 IF p_project IS NOT NULL AND NOT EXISTS(SELECT 1 FROM qr_sklad.projects WHERE id=p_project) THEN
  RAISE EXCEPTION 'project not found' USING ERRCODE='P0001';
 END IF;
 INSERT INTO qr_sklad.purchase_requests(id,request_code,title,project_id,notes,created_by)
 VALUES(v_id,trim(p_code),trim(p_title),p_project,coalesce(p_notes,''),p_actor);
 INSERT INTO qr_sklad.audit_log(actor_user_id,action,entity_type,entity_id,details)
 VALUES(p_actor,'procurement.request_created','purchase_request',v_id,jsonb_build_object('request_code',trim(p_code)));
 RETURN v_id;
END; $$;

CREATE FUNCTION qr_sklad.add_purchase_request_line(p_request uuid,p_line integer,p_product uuid,
 p_quantity numeric,p_notes text,p_actor uuid) RETURNS uuid LANGUAGE plpgsql AS $$
DECLARE v_id uuid:=gen_random_uuid(); v_precision integer;
BEGIN
 PERFORM 1 FROM qr_sklad.app_users WHERE id=p_actor AND is_active FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'actor is inactive' USING ERRCODE='P0001'; END IF;
 PERFORM 1 FROM qr_sklad.purchase_requests WHERE id=p_request AND status='draft' FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'purchase request is not a draft' USING ERRCODE='P0001'; END IF;
 SELECT quantity_precision INTO v_precision FROM qr_sklad.products WHERE id=p_product AND is_active FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'product not found or inactive' USING ERRCODE='P0001'; END IF;
 IF p_line<=0 OR p_quantity IS NULL OR p_quantity<=0 OR p_quantity<>round(p_quantity,v_precision) THEN
  RAISE EXCEPTION 'invalid purchase request line quantity or number' USING ERRCODE='22023';
 END IF;
 INSERT INTO qr_sklad.purchase_request_lines(id,request_id,line_no,product_id,requested_quantity,notes)
 VALUES(v_id,p_request,p_line,p_product,p_quantity,coalesce(p_notes,''));
 INSERT INTO qr_sklad.audit_log(actor_user_id,action,entity_type,entity_id,details)
 VALUES(p_actor,'procurement.request_line_added','purchase_request_line',v_id,
  jsonb_build_object('request_id',p_request,'product_id',p_product,'quantity',p_quantity));
 RETURN v_id;
END; $$;

CREATE FUNCTION qr_sklad.submit_purchase_request(p_request uuid,p_actor uuid) RETURNS void LANGUAGE plpgsql AS $$
BEGIN
 PERFORM 1 FROM qr_sklad.app_users WHERE id=p_actor AND is_active FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'actor is inactive' USING ERRCODE='P0001'; END IF;
 PERFORM 1 FROM qr_sklad.purchase_requests WHERE id=p_request AND status='draft' FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'purchase request is not a draft' USING ERRCODE='P0001'; END IF;
 IF NOT EXISTS(SELECT 1 FROM qr_sklad.purchase_request_lines WHERE request_id=p_request) THEN
  RAISE EXCEPTION 'purchase request requires at least one line' USING ERRCODE='22023';
 END IF;
 UPDATE qr_sklad.purchase_requests SET status='submitted',submitted_at=now() WHERE id=p_request;
 INSERT INTO qr_sklad.audit_log(actor_user_id,action,entity_type,entity_id,details)
 VALUES(p_actor,'procurement.request_submitted','purchase_request',p_request,'{}');
END; $$;

CREATE FUNCTION qr_sklad.review_purchase_request(p_request uuid,p_approved boolean,p_notes text,p_actor uuid)
RETURNS void LANGUAGE plpgsql AS $$
BEGIN
 PERFORM 1 FROM qr_sklad.app_users WHERE id=p_actor AND is_active FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'actor is inactive' USING ERRCODE='P0001'; END IF;
 IF p_approved IS NULL OR (NOT p_approved AND length(trim(coalesce(p_notes,'')))=0) THEN
  RAISE EXCEPTION 'review decision and rejection reason are required' USING ERRCODE='22023';
 END IF;
 PERFORM 1 FROM qr_sklad.purchase_requests WHERE id=p_request AND status='submitted' FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'purchase request is not submitted' USING ERRCODE='P0001'; END IF;
 UPDATE qr_sklad.purchase_requests SET status=CASE WHEN p_approved THEN 'approved' ELSE 'rejected' END,
  reviewed_by=p_actor,reviewed_at=now(),review_notes=coalesce(p_notes,'') WHERE id=p_request;
 INSERT INTO qr_sklad.audit_log(actor_user_id,action,entity_type,entity_id,details)
 VALUES(p_actor,'procurement.request_reviewed','purchase_request',p_request,
  jsonb_build_object('approved',p_approved,'notes',coalesce(p_notes,'')));
END; $$;

CREATE FUNCTION qr_sklad.create_purchase_order(p_code text,p_request uuid,p_supplier uuid,p_actor uuid)
RETURNS uuid LANGUAGE plpgsql AS $$
DECLARE v_id uuid:=gen_random_uuid();
BEGIN
 PERFORM 1 FROM qr_sklad.app_users WHERE id=p_actor AND is_active FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'actor is inactive' USING ERRCODE='P0001'; END IF;
 PERFORM 1 FROM qr_sklad.purchase_requests WHERE id=p_request AND status='approved' FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'purchase request must be approved' USING ERRCODE='P0001'; END IF;
 PERFORM 1 FROM qr_sklad.suppliers WHERE id=p_supplier AND is_active FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'supplier not found or inactive' USING ERRCODE='P0001'; END IF;
 IF p_code IS NULL OR length(trim(p_code)) NOT BETWEEN 1 AND 64 THEN
  RAISE EXCEPTION 'purchase order code is required' USING ERRCODE='22023';
 END IF;
 INSERT INTO qr_sklad.purchase_orders(id,order_code,request_id,supplier_id,created_by)
 VALUES(v_id,trim(p_code),p_request,p_supplier,p_actor);
 INSERT INTO qr_sklad.purchase_order_lines(order_id,request_line_id,line_no,product_id,ordered_quantity,notes)
 SELECT v_id,id,line_no,product_id,requested_quantity,notes
 FROM qr_sklad.purchase_request_lines WHERE request_id=p_request ORDER BY line_no;
 INSERT INTO qr_sklad.audit_log(actor_user_id,action,entity_type,entity_id,details)
 VALUES(p_actor,'procurement.order_created','purchase_order',v_id,
  jsonb_build_object('request_id',p_request,'supplier_id',p_supplier));
 RETURN v_id;
END; $$;

CREATE FUNCTION qr_sklad.approve_purchase_order(p_order uuid,p_actor uuid) RETURNS void LANGUAGE plpgsql AS $$
BEGIN
 PERFORM 1 FROM qr_sklad.app_users WHERE id=p_actor AND is_active FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'actor is inactive' USING ERRCODE='P0001'; END IF;
 PERFORM 1 FROM qr_sklad.purchase_orders WHERE id=p_order AND status='draft' FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'purchase order is not a draft' USING ERRCODE='P0001'; END IF;
 UPDATE qr_sklad.purchase_orders SET status='approved',approved_by=p_actor,approved_at=now() WHERE id=p_order;
 INSERT INTO qr_sklad.audit_log(actor_user_id,action,entity_type,entity_id,details)
 VALUES(p_actor,'procurement.order_approved','purchase_order',p_order,'{}');
END; $$;

CREATE FUNCTION qr_sklad.create_purchase_receipt(p_code text,p_order uuid,p_source text,p_actor uuid)
RETURNS uuid LANGUAGE plpgsql AS $$
DECLARE v_id uuid:=gen_random_uuid();
BEGIN
 PERFORM 1 FROM qr_sklad.app_users WHERE id=p_actor AND is_active FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'actor is inactive' USING ERRCODE='P0001'; END IF;
 PERFORM 1 FROM qr_sklad.purchase_orders WHERE id=p_order AND status IN ('approved','partially_received') FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'purchase order is not open for receipt' USING ERRCODE='P0001'; END IF;
 IF p_code IS NULL OR length(trim(p_code)) NOT BETWEEN 1 AND 64 THEN
  RAISE EXCEPTION 'receipt code is required' USING ERRCODE='22023';
 END IF;
 INSERT INTO qr_sklad.purchase_receipts(id,receipt_code,order_id,source_reference,created_by)
 VALUES(v_id,trim(p_code),p_order,coalesce(p_source,''),p_actor);
 RETURN v_id;
END; $$;

CREATE FUNCTION qr_sklad.record_purchase_receipt_line(p_receipt uuid,p_order_line uuid,
 p_received numeric,p_accepted numeric,p_stock_event uuid,p_reason text,p_actor uuid)
RETURNS uuid LANGUAGE plpgsql AS $$
DECLARE v_id uuid:=gen_random_uuid(); v_order uuid; v_product uuid; v_ordered numeric; v_already numeric;
 v_precision integer; v_payload jsonb;
BEGIN
 PERFORM 1 FROM qr_sklad.app_users WHERE id=p_actor AND is_active FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'actor is inactive' USING ERRCODE='P0001'; END IF;
 SELECT order_id INTO v_order FROM qr_sklad.purchase_receipts WHERE id=p_receipt FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'purchase receipt not found' USING ERRCODE='P0001'; END IF;
 SELECT product_id,ordered_quantity,received_quantity INTO v_product,v_ordered,v_already
 FROM qr_sklad.purchase_order_lines WHERE id=p_order_line AND order_id=v_order FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'purchase order line not found' USING ERRCODE='P0001'; END IF;
 SELECT quantity_precision INTO v_precision FROM qr_sklad.products WHERE id=v_product;
 IF p_received IS NULL OR p_received<=0 OR p_accepted IS NULL OR p_accepted<0 OR p_accepted>p_received
    OR p_received<>round(p_received,v_precision) OR p_accepted<>round(p_accepted,v_precision)
    OR v_already+p_received>v_ordered THEN
  RAISE EXCEPTION 'invalid receipt quantities or receipt exceeds ordered quantity' USING ERRCODE='22023';
 END IF;
 IF p_accepted=0 AND p_stock_event IS NOT NULL OR p_accepted>0 AND p_stock_event IS NULL THEN
  RAISE EXCEPTION 'accepted quantity must be linked to its stock receipt event' USING ERRCODE='22023';
 END IF;
 IF p_received<>p_accepted AND length(trim(coalesce(p_reason,'')))=0 THEN
  RAISE EXCEPTION 'discrepancy reason is required' USING ERRCODE='22023';
 END IF;
 IF p_stock_event IS NOT NULL THEN
  SELECT payload INTO v_payload FROM qr_sklad.stock_events
  WHERE id=p_stock_event AND event_type='receipt' FOR SHARE;
  IF NOT FOUND OR v_payload->>'product_id' IS DISTINCT FROM v_product::text
     OR (v_payload->>'quantity')::numeric IS DISTINCT FROM p_accepted THEN
   RAISE EXCEPTION 'stock event does not match accepted purchase quantity and product' USING ERRCODE='22023';
  END IF;
 END IF;
 INSERT INTO qr_sklad.purchase_receipt_lines(id,receipt_id,order_line_id,quantity_received,
  quantity_accepted,stock_event_id,discrepancy_reason)
 VALUES(v_id,p_receipt,p_order_line,p_received,p_accepted,p_stock_event,
  CASE WHEN p_received=p_accepted THEN NULL ELSE trim(p_reason) END);
 UPDATE qr_sklad.purchase_order_lines SET received_quantity=received_quantity+p_received
 WHERE id=p_order_line;
 UPDATE qr_sklad.purchase_orders po SET status=CASE
  WHEN NOT EXISTS(SELECT 1 FROM qr_sklad.purchase_order_lines l
                  WHERE l.order_id=po.id AND l.received_quantity<l.ordered_quantity) THEN 'received'
  ELSE 'partially_received' END
 WHERE po.id=v_order;
 IF p_received<>p_accepted THEN
  INSERT INTO qr_sklad.purchase_claims(receipt_line_id,reason)
  VALUES(v_id,trim(p_reason));
 END IF;
 INSERT INTO qr_sklad.audit_log(actor_user_id,action,entity_type,entity_id,details)
 VALUES(p_actor,'procurement.receipt_line_recorded','purchase_receipt_line',v_id,
  jsonb_build_object('receipt_id',p_receipt,'order_line_id',p_order_line,
    'quantity_received',p_received,'quantity_accepted',p_accepted,'stock_event_id',p_stock_event));
 RETURN v_id;
END; $$;

CREATE FUNCTION qr_sklad.resolve_purchase_claim(p_claim uuid,p_status text,p_notes text,p_actor uuid)
RETURNS void LANGUAGE plpgsql AS $$
BEGIN
 PERFORM 1 FROM qr_sklad.app_users WHERE id=p_actor AND is_active FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'actor is inactive' USING ERRCODE='P0001'; END IF;
 IF p_status NOT IN ('investigating','resolved','closed') OR p_status IS NULL
    OR (p_status IN ('resolved','closed') AND length(trim(coalesce(p_notes,'')))=0) THEN
  RAISE EXCEPTION 'valid claim status and resolution notes are required' USING ERRCODE='22023';
 END IF;
 PERFORM 1 FROM qr_sklad.purchase_claims WHERE id=p_claim AND status IN ('open','investigating') FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'purchase claim is not open' USING ERRCODE='P0001'; END IF;
 UPDATE qr_sklad.purchase_claims SET status=p_status,
  resolution_notes=CASE WHEN p_status IN ('resolved','closed') THEN trim(p_notes) ELSE resolution_notes END,
  resolved_by=CASE WHEN p_status IN ('resolved','closed') THEN p_actor ELSE resolved_by END,
  resolved_at=CASE WHEN p_status IN ('resolved','closed') THEN now() ELSE resolved_at END
 WHERE id=p_claim;
 INSERT INTO qr_sklad.audit_log(actor_user_id,action,entity_type,entity_id,details)
 VALUES(p_actor,'procurement.claim_updated','purchase_claim',p_claim,
  jsonb_build_object('status',p_status,'notes',coalesce(p_notes,'')));
END; $$;

COMMIT;
