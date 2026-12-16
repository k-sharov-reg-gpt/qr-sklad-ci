-- QR-Sklad migration 0027: enforce aggregate paper-to-ledger movement reconciliation.
-- Additive only. Previously published migrations remain immutable.
BEGIN;

CREATE FUNCTION qr_sklad.assert_emergency_paper_entry_matches_event(p_entry uuid)
RETURNS void
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path=pg_catalog,qr_sklad
AS $$
DECLARE
    v_event uuid;
    v_mismatch boolean;
BEGIN
    SELECT stock_event_id INTO v_event
    FROM qr_sklad.emergency_paper_entries
    WHERE id=p_entry;

    IF NOT FOUND THEN
        RETURN;
    END IF;

    /*
     * Compare grouped physical movements and paper lines in both directions.
     * Grouping permits a physical movement to be split into several paper
     * lines, but the aggregate quantity for each product/from/to tuple must
     * match exactly. A single movement therefore cannot be counted twice.
     */
    WITH paper AS (
        SELECT product_id,from_location_id,to_location_id,sum(quantity) AS quantity
        FROM qr_sklad.emergency_paper_entry_lines
        WHERE entry_id=p_entry
        GROUP BY product_id,from_location_id,to_location_id
    ),
    ledger AS (
        SELECT sm.product_id,fb.location_id AS from_location_id,
               tb.location_id AS to_location_id,sum(sm.quantity) AS quantity
        FROM qr_sklad.stock_movements sm
        LEFT JOIN qr_sklad.stock_balances fb ON fb.id=sm.from_balance_id
        LEFT JOIN qr_sklad.stock_balances tb ON tb.id=sm.to_balance_id
        WHERE sm.event_id=v_event
        GROUP BY sm.product_id,fb.location_id,tb.location_id
    )
    SELECT EXISTS (
        SELECT 1
        FROM paper p
        FULL OUTER JOIN ledger l
          ON l.product_id=p.product_id
         AND l.from_location_id IS NOT DISTINCT FROM p.from_location_id
         AND l.to_location_id IS NOT DISTINCT FROM p.to_location_id
        WHERE p.product_id IS NULL
           OR l.product_id IS NULL
           OR p.quantity IS DISTINCT FROM l.quantity
    ) INTO v_mismatch;

    IF v_mismatch THEN
        RAISE EXCEPTION
          'paper entry lines must exactly reconcile with all stock movements in the linked event'
          USING ERRCODE='23514';
    END IF;
END;
$$;

CREATE FUNCTION qr_sklad.check_emergency_paper_entry_reconciliation()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path=pg_catalog,qr_sklad
AS $$
DECLARE
    v_entry uuid;
BEGIN
    IF TG_TABLE_NAME='emergency_paper_entries' THEN
        v_entry := CASE WHEN TG_OP='DELETE' THEN OLD.id ELSE NEW.id END;
    ELSE
        v_entry := CASE WHEN TG_OP='DELETE' THEN OLD.entry_id ELSE NEW.entry_id END;
    END IF;

    PERFORM qr_sklad.assert_emergency_paper_entry_matches_event(v_entry);
    RETURN NULL;
END;
$$;

CREATE CONSTRAINT TRIGGER emergency_paper_entry_reconcile_lines
AFTER INSERT OR UPDATE OR DELETE ON qr_sklad.emergency_paper_entry_lines
DEFERRABLE INITIALLY DEFERRED
FOR EACH ROW
EXECUTE FUNCTION qr_sklad.check_emergency_paper_entry_reconciliation();

CREATE CONSTRAINT TRIGGER emergency_paper_entry_reconcile_header
AFTER INSERT OR UPDATE ON qr_sklad.emergency_paper_entries
DEFERRABLE INITIALLY DEFERRED
FOR EACH ROW
EXECUTE FUNCTION qr_sklad.check_emergency_paper_entry_reconciliation();

REVOKE ALL ON FUNCTION qr_sklad.assert_emergency_paper_entry_matches_event(uuid) FROM PUBLIC;
REVOKE ALL ON FUNCTION qr_sklad.check_emergency_paper_entry_reconciliation() FROM PUBLIC;

COMMIT;
