-- QR-Sklad PostgreSQL schema draft v0.1
-- Target PostgreSQL 15+; CI validation target PostgreSQL 16.
BEGIN;
CREATE SCHEMA IF NOT EXISTS qr_sklad;
CREATE TABLE IF NOT EXISTS qr_sklad.app_users (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 login text NOT NULL UNIQUE,
 display_name text NOT NULL,
 password_hash text,
 is_active boolean NOT NULL DEFAULT true,
 created_at timestamptz NOT NULL DEFAULT now(),
 CHECK (length(trim(login)) > 0),
 CHECK (length(trim(display_name)) > 0)
);
CREATE TABLE IF NOT EXISTS qr_sklad.products (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 internal_code text UNIQUE,
 name text NOT NULL,
 description text,
 base_unit text NOT NULL,
 quantity_precision smallint NOT NULL DEFAULT 0,
 requires_lot boolean NOT NULL DEFAULT false,
 is_active boolean NOT NULL DEFAULT true,
 created_at timestamptz NOT NULL DEFAULT now(),
 updated_at timestamptz NOT NULL DEFAULT now(),
 CHECK (length(trim(name)) > 0),
 CHECK (length(trim(base_unit)) > 0),
 CHECK (quantity_precision BETWEEN 0 AND 6)
);
CREATE TABLE IF NOT EXISTS qr_sklad.external_product_refs (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 product_id uuid NOT NULL REFERENCES qr_sklad.products(id),
 provider text NOT NULL,
 external_id text NOT NULL,
 external_href text,
 last_seen_at timestamptz,
 UNIQUE (provider, external_id),
 UNIQUE (product_id, provider),
 CHECK (length(trim(provider)) > 0),
 CHECK (length(trim(external_id)) > 0)
);
CREATE TABLE IF NOT EXISTS qr_sklad.locations (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 parent_location_id uuid REFERENCES qr_sklad.locations(id),
 location_type text NOT NULL CHECK (location_type IN (
  'warehouse','area','rack','row','bin','receiving','transit',
  'custody','production','quarantine','defect','external'
 )),
 address text NOT NULL UNIQUE,
 display_name text,
 qr_id uuid UNIQUE,
 system_key text UNIQUE,
 is_active boolean NOT NULL DEFAULT true,
 created_at timestamptz NOT NULL DEFAULT now(),
 CHECK (length(trim(address)) > 0),
 CHECK (parent_location_id IS NULL OR parent_location_id <> id),
 CHECK (qr_id IS NULL OR location_type = 'bin')
);
CREATE TABLE IF NOT EXISTS qr_sklad.lots (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 product_id uuid NOT NULL REFERENCES qr_sklad.products(id),
 lot_code text NOT NULL,
 supplier_ref text,
 manufactured_at date,
 expires_at date,
 created_at timestamptz NOT NULL DEFAULT now(),
 UNIQUE (product_id, lot_code),
 UNIQUE (id, product_id),
 CHECK (length(trim(lot_code)) > 0),
 CHECK (expires_at IS NULL OR manufactured_at IS NULL OR expires_at >= manufactured_at)
);
CREATE TABLE IF NOT EXISTS qr_sklad.stock_balances (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 product_id uuid NOT NULL REFERENCES qr_sklad.products(id),
 location_id uuid NOT NULL REFERENCES qr_sklad.locations(id),
 lot_id uuid,
 quality_status text NOT NULL DEFAULT 'good'
  CHECK (quality_status IN ('good','inspection','quarantine','defective','incomplete')),
 section_code text NOT NULL DEFAULT '',
 quantity numeric(20,6) NOT NULL DEFAULT 0,
 reserved_quantity numeric(20,6) NOT NULL DEFAULT 0,
 updated_at timestamptz NOT NULL DEFAULT now(),
 FOREIGN KEY (lot_id,product_id) REFERENCES qr_sklad.lots(id,product_id),
 UNIQUE NULLS NOT DISTINCT (product_id,location_id,lot_id,quality_status,section_code),
 UNIQUE (id,product_id),
 CHECK (quantity >= 0),
 CHECK (reserved_quantity >= 0),
 CHECK (reserved_quantity <= quantity),
 CHECK (section_code = trim(section_code))
);
CREATE INDEX IF NOT EXISTS ix_stock_balances_product ON qr_sklad.stock_balances(product_id,location_id);
CREATE INDEX IF NOT EXISTS ix_stock_balances_location ON qr_sklad.stock_balances(location_id,product_id);
CREATE INDEX IF NOT EXISTS ix_stock_balances_available
 ON qr_sklad.stock_balances(product_id,location_id)
 WHERE quality_status='good' AND quantity > reserved_quantity;
CREATE TABLE IF NOT EXISTS qr_sklad.stock_events (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 event_type text NOT NULL CHECK (event_type IN (
  'receipt','placement','movement','transfer_dispatch','transfer_receipt',
  'reservation_created','reservation_released','reservation_fulfilled',
  'issue','custody_handover','custody_return','consumption_confirmed',
  'inventory_counted','correction','write_off','quality_changed','qr_replaced','external_sync'
 )),
 actor_user_id uuid REFERENCES qr_sklad.app_users(id),
 device_id text,
 occurred_at timestamptz,
 recorded_at timestamptz NOT NULL DEFAULT now(),
 correlation_id uuid,
 causation_event_id uuid REFERENCES qr_sklad.stock_events(id),
 payload jsonb NOT NULL DEFAULT '{}'::jsonb,
 CHECK (jsonb_typeof(payload)='object')
);
CREATE INDEX IF NOT EXISTS ix_stock_events_recorded ON qr_sklad.stock_events(recorded_at DESC,id);
CREATE TABLE IF NOT EXISTS qr_sklad.stock_movements (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 event_id uuid NOT NULL REFERENCES qr_sklad.stock_events(id),
 line_no integer NOT NULL,
 product_id uuid NOT NULL REFERENCES qr_sklad.products(id),
 from_balance_id uuid,
 to_balance_id uuid,
 quantity numeric(20,6) NOT NULL,
 created_at timestamptz NOT NULL DEFAULT now(),
 UNIQUE (event_id,line_no),
 FOREIGN KEY (from_balance_id,product_id) REFERENCES qr_sklad.stock_balances(id,product_id),
 FOREIGN KEY (to_balance_id,product_id) REFERENCES qr_sklad.stock_balances(id,product_id),
 CHECK (quantity > 0),
 CHECK (from_balance_id IS NOT NULL OR to_balance_id IS NOT NULL),
 CHECK (from_balance_id IS NULL OR to_balance_id IS NULL OR from_balance_id <> to_balance_id)
);
CREATE INDEX IF NOT EXISTS ix_stock_movements_product ON qr_sklad.stock_movements(product_id,created_at DESC);
CREATE TABLE IF NOT EXISTS qr_sklad.reservations (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 status text NOT NULL DEFAULT 'active'
  CHECK (status IN ('active','partially_fulfilled','fulfilled','released','cancelled')),
 purpose_type text NOT NULL CHECK (purpose_type IN ('sale','order','project','machine','production','other')),
 purpose_ref text,
 external_document_ref text,
 created_by uuid REFERENCES qr_sklad.app_users(id),
 created_event_id uuid NOT NULL REFERENCES qr_sklad.stock_events(id),
 created_at timestamptz NOT NULL DEFAULT now(),
 closed_at timestamptz
);
CREATE TABLE IF NOT EXISTS qr_sklad.reservation_lines (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 reservation_id uuid NOT NULL REFERENCES qr_sklad.reservations(id),
 line_no integer NOT NULL,
 product_id uuid NOT NULL REFERENCES qr_sklad.products(id),
 stock_balance_id uuid NOT NULL,
 quantity numeric(20,6) NOT NULL,
 remaining_quantity numeric(20,6) NOT NULL,
 UNIQUE (reservation_id,line_no),
 FOREIGN KEY (stock_balance_id,product_id) REFERENCES qr_sklad.stock_balances(id,product_id),
 CHECK (quantity > 0),
 CHECK (remaining_quantity >= 0 AND remaining_quantity <= quantity)
);
CREATE INDEX IF NOT EXISTS ix_reservation_lines_balance
 ON qr_sklad.reservation_lines(stock_balance_id) WHERE remaining_quantity > 0;
CREATE TABLE IF NOT EXISTS qr_sklad.transfers (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 source_location_id uuid NOT NULL REFERENCES qr_sklad.locations(id),
 destination_location_id uuid NOT NULL REFERENCES qr_sklad.locations(id),
 transit_location_id uuid NOT NULL UNIQUE REFERENCES qr_sklad.locations(id),
 status text NOT NULL DEFAULT 'draft'
  CHECK (status IN ('draft','dispatched','partially_received','received','cancelled')),
 created_by uuid REFERENCES qr_sklad.app_users(id),
 created_event_id uuid NOT NULL REFERENCES qr_sklad.stock_events(id),
 dispatched_at timestamptz,
 completed_at timestamptz,
 CHECK (source_location_id <> destination_location_id),
 CHECK (transit_location_id <> source_location_id AND transit_location_id <> destination_location_id)
);
CREATE TABLE IF NOT EXISTS qr_sklad.transfer_lines (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 transfer_id uuid NOT NULL REFERENCES qr_sklad.transfers(id),
 line_no integer NOT NULL,
 product_id uuid NOT NULL REFERENCES qr_sklad.products(id),
 source_balance_id uuid NOT NULL,
 transit_balance_id uuid NOT NULL,
 destination_balance_id uuid NOT NULL,
 quantity_dispatched numeric(20,6) NOT NULL DEFAULT 0,
 quantity_received numeric(20,6) NOT NULL DEFAULT 0,
 UNIQUE (transfer_id,line_no),
 FOREIGN KEY (source_balance_id,product_id) REFERENCES qr_sklad.stock_balances(id,product_id),
 FOREIGN KEY (transit_balance_id,product_id) REFERENCES qr_sklad.stock_balances(id,product_id),
 FOREIGN KEY (destination_balance_id,product_id) REFERENCES qr_sklad.stock_balances(id,product_id),
 CHECK (quantity_dispatched >= 0),
 CHECK (quantity_received >= 0 AND quantity_received <= quantity_dispatched),
 CHECK (source_balance_id <> transit_balance_id AND source_balance_id <> destination_balance_id
        AND transit_balance_id <> destination_balance_id)
);
CREATE TABLE IF NOT EXISTS qr_sklad.idempotency_keys (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 scope text NOT NULL,
 idempotency_key text NOT NULL,
 request_hash char(64) NOT NULL,
 status text NOT NULL DEFAULT 'completed' CHECK (status IN ('processing','completed')),
 response_json jsonb,
 event_id uuid REFERENCES qr_sklad.stock_events(id),
 created_at timestamptz NOT NULL DEFAULT now(),
 completed_at timestamptz,
 UNIQUE (scope,idempotency_key),
 CHECK (length(trim(scope)) > 0 AND length(trim(idempotency_key)) > 0),
 CHECK (request_hash ~ '^[0-9a-f]{64}$'),
 CHECK (status <> 'completed' OR completed_at IS NOT NULL)
);
CREATE TABLE IF NOT EXISTS qr_sklad.integration_inbox (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 provider text NOT NULL,
 request_id text NOT NULL,
 event_type text,
 payload jsonb NOT NULL,
 status text NOT NULL DEFAULT 'received'
  CHECK (status IN ('received','processing','processed','retry','dead_letter')),
 attempts integer NOT NULL DEFAULT 0,
 received_at timestamptz NOT NULL DEFAULT now(),
 processed_at timestamptz,
 last_error text,
 UNIQUE (provider,request_id),
 CHECK (attempts >= 0)
);
CREATE INDEX IF NOT EXISTS ix_integration_inbox_pending
 ON qr_sklad.integration_inbox(status,received_at) WHERE status IN ('received','retry');
CREATE TABLE IF NOT EXISTS qr_sklad.integration_outbox (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 event_id uuid NOT NULL REFERENCES qr_sklad.stock_events(id),
 provider text NOT NULL,
 message_type text NOT NULL,
 payload jsonb NOT NULL,
 status text NOT NULL DEFAULT 'pending'
  CHECK (status IN ('pending','processing','sent','retry','dead_letter')),
 attempts integer NOT NULL DEFAULT 0,
 next_attempt_at timestamptz NOT NULL DEFAULT now(),
 created_at timestamptz NOT NULL DEFAULT now(),
 sent_at timestamptz,
 last_error text,
 UNIQUE (event_id,provider,message_type),
 CHECK (attempts >= 0)
);
CREATE INDEX IF NOT EXISTS ix_integration_outbox_pending
 ON qr_sklad.integration_outbox(status,next_attempt_at) WHERE status IN ('pending','retry');
CREATE TABLE IF NOT EXISTS qr_sklad.audit_log (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 actor_user_id uuid REFERENCES qr_sklad.app_users(id),
 action text NOT NULL,
 entity_type text NOT NULL,
 entity_id uuid,
 event_id uuid REFERENCES qr_sklad.stock_events(id),
 occurred_at timestamptz NOT NULL DEFAULT now(),
 source_ip inet,
 details jsonb NOT NULL DEFAULT '{}'::jsonb,
 CHECK (jsonb_typeof(details)='object')
);
CREATE INDEX IF NOT EXISTS ix_audit_log_entity ON qr_sklad.audit_log(entity_type,entity_id,occurred_at DESC);

CREATE OR REPLACE FUNCTION qr_sklad.reject_ledger_mutation()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 RAISE EXCEPTION 'append-only table: % is not allowed on %',TG_OP,TG_TABLE_NAME USING ERRCODE='55000';
END;
$$;
DROP TRIGGER IF EXISTS trg_stock_events_immutable ON qr_sklad.stock_events;
CREATE TRIGGER trg_stock_events_immutable BEFORE UPDATE OR DELETE ON qr_sklad.stock_events
 FOR EACH ROW EXECUTE FUNCTION qr_sklad.reject_ledger_mutation();
DROP TRIGGER IF EXISTS trg_stock_movements_immutable ON qr_sklad.stock_movements;
CREATE TRIGGER trg_stock_movements_immutable BEFORE UPDATE OR DELETE ON qr_sklad.stock_movements
 FOR EACH ROW EXECUTE FUNCTION qr_sklad.reject_ledger_mutation();
DROP TRIGGER IF EXISTS trg_audit_log_immutable ON qr_sklad.audit_log;
CREATE TRIGGER trg_audit_log_immutable BEFORE UPDATE OR DELETE ON qr_sklad.audit_log
 FOR EACH ROW EXECUTE FUNCTION qr_sklad.reject_ledger_mutation();

CREATE OR REPLACE FUNCTION qr_sklad.try_reserve_stock(p_stock_balance_id uuid,p_quantity numeric)
RETURNS numeric LANGUAGE plpgsql AS $$
DECLARE v_reserved numeric(20,6);
BEGIN
 IF p_quantity IS NULL OR p_quantity <= 0 OR p_quantity <> round(p_quantity,6) THEN
  RAISE EXCEPTION 'reservation quantity must be positive' USING ERRCODE='22023';
 END IF;
 UPDATE qr_sklad.stock_balances AS b
    SET reserved_quantity=b.reserved_quantity+p_quantity,updated_at=now()
   FROM qr_sklad.locations AS l
  WHERE b.id=p_stock_balance_id AND l.id=b.location_id
    AND l.location_type <> 'transit' AND b.quality_status='good'
    AND b.quantity-b.reserved_quantity >= p_quantity
 RETURNING b.reserved_quantity INTO v_reserved;
 IF NOT FOUND THEN
  RAISE EXCEPTION 'insufficient or non-reservable stock' USING ERRCODE='P0001';
 END IF;
 RETURN v_reserved;
END;
$$;
COMMIT;
