-- QR-Sklad migration v0.12: provider-scoped outbox leasing.
-- Existing 0001-0011 migrations are immutable.
BEGIN;

DROP FUNCTION qr_sklad.claim_outbox(uuid,integer,interval);

CREATE FUNCTION qr_sklad.claim_outbox(
 p_worker uuid,p_limit integer DEFAULT 20,p_lease interval DEFAULT interval '60 seconds',
 p_provider text DEFAULT NULL
) RETURNS SETOF qr_sklad.integration_outbox LANGUAGE plpgsql AS $$
BEGIN
 IF p_worker IS NULL OR p_limit NOT BETWEEN 1 AND 500 OR p_lease <= interval '0 seconds'
    OR p_provider IS NOT NULL AND length(trim(p_provider))=0 THEN
  RAISE EXCEPTION 'invalid outbox claim parameters' USING ERRCODE='22023';
 END IF;
 UPDATE qr_sklad.integration_outbox
 SET status='dead_letter',lease_owner=NULL,lease_until=NULL,
     last_error=coalesce(last_error,'worker lease expired after maximum attempts')
 WHERE status='processing' AND lease_until<=now() AND attempts>=max_attempts
   AND (p_provider IS NULL OR provider=p_provider);
 RETURN QUERY
 WITH picked AS (
  SELECT id FROM qr_sklad.integration_outbox
  WHERE attempts<max_attempts
    AND (p_provider IS NULL OR provider=p_provider)
    AND ((status IN ('pending','retry') AND next_attempt_at<=now())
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

COMMIT;
