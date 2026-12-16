-- QR-Sklad PostgreSQL migration v0.3
-- Transactional idempotency primitives and leased inbox/outbox workers.
-- Requires migrations 0001 and 0002. PostgreSQL 16 CI target.
BEGIN;

-- Idempotency rows are created and completed in the SAME transaction as the
-- stock event, balance changes and outbox inserts. A committed 'processing'
-- row is therefore a protocol violation/recovery case, never normal progress.
CREATE OR REPLACE FUNCTION qr_sklad.begin_idempotent_request(
 p_scope text, p_key text, p_request_hash char(64)
) RETURNS TABLE(outcome text,response_json jsonb,event_id uuid)
LANGUAGE plpgsql AS $$
DECLARE v_row qr_sklad.idempotency_keys%ROWTYPE; v_id uuid;
BEGIN
 IF p_scope IS NULL OR length(trim(p_scope))=0 OR p_key IS NULL OR length(trim(p_key))=0
    OR p_request_hash IS NULL OR p_request_hash !~ '^[0-9a-f]{64}$' THEN
  RAISE EXCEPTION 'invalid idempotency scope, key or SHA-256 hash' USING ERRCODE='22023';
 END IF;
 INSERT INTO qr_sklad.idempotency_keys(scope,idempotency_key,request_hash,status)
 VALUES(p_scope,p_key,p_request_hash,'processing')
 ON CONFLICT(scope,idempotency_key) DO NOTHING
 RETURNING id INTO v_id;
 IF FOUND THEN
  RETURN QUERY SELECT 'started'::text,NULL::jsonb,NULL::uuid;
  RETURN;
 END IF;
 SELECT * INTO v_row FROM qr_sklad.idempotency_keys
  WHERE scope=p_scope AND idempotency_key=p_key FOR UPDATE;
 IF v_row.request_hash <> p_request_hash THEN
  RAISE EXCEPTION 'Idempotency-Key-Reused: key already used with a different request hash'
   USING ERRCODE='22023',CONSTRAINT='idempotency_request_hash';
 END IF;
 IF v_row.status='completed' THEN
  RETURN QUERY SELECT 'replay'::text,v_row.response_json,v_row.event_id;
 ELSE
  RETURN QUERY SELECT 'in_progress'::text,NULL::jsonb,NULL::uuid;
 END IF;
END;
$$;

CREATE OR REPLACE FUNCTION qr_sklad.complete_idempotent_request(
 p_scope text,p_key text,p_request_hash char(64),p_response jsonb,p_event_id uuid
) RETURNS void LANGUAGE plpgsql AS $$
BEGIN
 IF p_response IS NULL OR jsonb_typeof(p_response)<>'object' THEN
  RAISE EXCEPTION 'idempotency response must be a JSON object' USING ERRCODE='22023';
 END IF;
 UPDATE qr_sklad.idempotency_keys
 SET status='completed',response_json=p_response,event_id=p_event_id,completed_at=now()
 WHERE scope=p_scope AND idempotency_key=p_key AND request_hash=p_request_hash AND status='processing';
 IF NOT FOUND THEN
  RAISE EXCEPTION 'idempotency request is absent, completed or hash differs' USING ERRCODE='P0002';
 END IF;
END;
$$;

-- Leases allow crashed workers to be reclaimed. A worker may acknowledge only
-- rows still leased to its UUID; stale workers cannot overwrite a newer claim.
ALTER TABLE qr_sklad.integration_inbox
 ADD COLUMN next_attempt_at timestamptz NOT NULL DEFAULT now(),
 ADD COLUMN lease_owner uuid,
 ADD COLUMN lease_until timestamptz,
 ADD COLUMN max_attempts integer NOT NULL DEFAULT 8 CHECK(max_attempts > 0),
 ADD CONSTRAINT ck_inbox_lease_pair CHECK((lease_owner IS NULL)=(lease_until IS NULL));

ALTER TABLE qr_sklad.integration_outbox
 ADD COLUMN lease_owner uuid,
 ADD COLUMN lease_until timestamptz,
 ADD COLUMN max_attempts integer NOT NULL DEFAULT 8 CHECK(max_attempts > 0),
 ADD CONSTRAINT ck_outbox_lease_pair CHECK((lease_owner IS NULL)=(lease_until IS NULL));

CREATE INDEX ix_inbox_due ON qr_sklad.integration_inbox(next_attempt_at,received_at)
 WHERE status IN ('received','retry','processing');
CREATE INDEX ix_outbox_due ON qr_sklad.integration_outbox(next_attempt_at,created_at)
 WHERE status IN ('pending','retry','processing');

CREATE OR REPLACE FUNCTION qr_sklad.claim_inbox(
 p_worker uuid,p_limit integer DEFAULT 20,p_lease interval DEFAULT interval '60 seconds'
) RETURNS SETOF qr_sklad.integration_inbox LANGUAGE plpgsql AS $$
BEGIN
 IF p_worker IS NULL OR p_limit NOT BETWEEN 1 AND 500 OR p_lease <= interval '0 seconds' THEN
  RAISE EXCEPTION 'invalid inbox claim parameters' USING ERRCODE='22023';
 END IF;
 UPDATE qr_sklad.integration_inbox
 SET status='dead_letter',lease_owner=NULL,lease_until=NULL,
     last_error=coalesce(last_error,'worker lease expired after maximum attempts')
 WHERE status='processing' AND lease_until<=now() AND attempts>=max_attempts;
 RETURN QUERY
 WITH picked AS (
  SELECT id FROM qr_sklad.integration_inbox
  WHERE attempts<max_attempts AND ((status IN ('received','retry') AND next_attempt_at<=now())
      OR (status='processing' AND lease_until<=now()))
  ORDER BY next_attempt_at,received_at,id
  FOR UPDATE SKIP LOCKED LIMIT p_limit
 )
 UPDATE qr_sklad.integration_inbox i
 SET status='processing',attempts=i.attempts+1,lease_owner=p_worker,
     lease_until=now()+p_lease,last_error=NULL
 FROM picked WHERE i.id=picked.id
 RETURNING i.*;
END;
$$;

CREATE OR REPLACE FUNCTION qr_sklad.finish_inbox(
 p_id uuid,p_worker uuid,p_success boolean,p_error text DEFAULT NULL,
 p_retry_at timestamptz DEFAULT NULL
) RETURNS text LANGUAGE plpgsql AS $$
DECLARE v_status text;
BEGIN
 UPDATE qr_sklad.integration_inbox
 SET status=CASE WHEN p_success THEN 'processed'
                 WHEN attempts>=max_attempts THEN 'dead_letter' ELSE 'retry' END,
     processed_at=CASE WHEN p_success THEN now() ELSE NULL END,
     last_error=CASE WHEN p_success THEN NULL ELSE left(coalesce(p_error,'processing failed'),4000) END,
     next_attempt_at=CASE WHEN p_success THEN next_attempt_at ELSE coalesce(p_retry_at,now()+interval '30 seconds') END,
     lease_owner=NULL,lease_until=NULL
 WHERE id=p_id AND status='processing' AND lease_owner=p_worker
 RETURNING status INTO v_status;
 IF NOT FOUND THEN RAISE EXCEPTION 'inbox lease lost or row not processing' USING ERRCODE='P0002'; END IF;
 RETURN v_status;
END;
$$;

CREATE OR REPLACE FUNCTION qr_sklad.claim_outbox(
 p_worker uuid,p_limit integer DEFAULT 20,p_lease interval DEFAULT interval '60 seconds'
) RETURNS SETOF qr_sklad.integration_outbox LANGUAGE plpgsql AS $$
BEGIN
 IF p_worker IS NULL OR p_limit NOT BETWEEN 1 AND 500 OR p_lease <= interval '0 seconds' THEN
  RAISE EXCEPTION 'invalid outbox claim parameters' USING ERRCODE='22023';
 END IF;
 UPDATE qr_sklad.integration_outbox
 SET status='dead_letter',lease_owner=NULL,lease_until=NULL,
     last_error=coalesce(last_error,'worker lease expired after maximum attempts')
 WHERE status='processing' AND lease_until<=now() AND attempts>=max_attempts;
 RETURN QUERY
 WITH picked AS (
  SELECT id FROM qr_sklad.integration_outbox
  WHERE attempts<max_attempts AND ((status IN ('pending','retry') AND next_attempt_at<=now())
      OR (status='processing' AND lease_until<=now()))
  ORDER BY next_attempt_at,created_at,id
  FOR UPDATE SKIP LOCKED LIMIT p_limit
 )
 UPDATE qr_sklad.integration_outbox o
 SET status='processing',attempts=o.attempts+1,lease_owner=p_worker,
     lease_until=now()+p_lease,last_error=NULL
 FROM picked WHERE o.id=picked.id
 RETURNING o.*;
END;
$$;

CREATE OR REPLACE FUNCTION qr_sklad.finish_outbox(
 p_id uuid,p_worker uuid,p_success boolean,p_error text DEFAULT NULL,
 p_retry_at timestamptz DEFAULT NULL
) RETURNS text LANGUAGE plpgsql AS $$
DECLARE v_status text;
BEGIN
 UPDATE qr_sklad.integration_outbox
 SET status=CASE WHEN p_success THEN 'sent'
                 WHEN attempts>=max_attempts THEN 'dead_letter' ELSE 'retry' END,
     sent_at=CASE WHEN p_success THEN now() ELSE NULL END,
     last_error=CASE WHEN p_success THEN NULL ELSE left(coalesce(p_error,'delivery failed'),4000) END,
     next_attempt_at=CASE WHEN p_success THEN next_attempt_at ELSE coalesce(p_retry_at,now()+interval '30 seconds') END,
     lease_owner=NULL,lease_until=NULL
 WHERE id=p_id AND status='processing' AND lease_owner=p_worker
 RETURNING status INTO v_status;
 IF NOT FOUND THEN RAISE EXCEPTION 'outbox lease lost or row not processing' USING ERRCODE='P0002'; END IF;
 RETURN v_status;
END;
$$;

COMMIT;
