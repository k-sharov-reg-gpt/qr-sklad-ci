-- QR-Sklad migration 0035: scoped, immutable risk rules with severity and evidence policy.
BEGIN;

CREATE TABLE qr_sklad.inventory_risk_profile_publications (
 profile_id uuid NOT NULL,
 profile_version integer NOT NULL,
 activated_by uuid REFERENCES qr_sklad.app_users(id) ON DELETE RESTRICT,
 activated_at timestamptz NOT NULL DEFAULT now(),
 PRIMARY KEY(profile_id,profile_version),
 FOREIGN KEY(profile_id,profile_version)
  REFERENCES qr_sklad.inventory_risk_profile_versions(profile_id,version) ON DELETE RESTRICT
);
CREATE FUNCTION qr_sklad.reject_inventory_publication_mutation()
RETURNS trigger LANGUAGE plpgsql AS $publication$
BEGIN RAISE EXCEPTION 'published inventory risk versions are immutable' USING ERRCODE='55000'; END;
$publication$;
CREATE TRIGGER trg_inventory_risk_publication_immutable
 BEFORE UPDATE OR DELETE ON qr_sklad.inventory_risk_profile_publications
 FOR EACH ROW EXECUTE FUNCTION qr_sklad.reject_inventory_publication_mutation();
INSERT INTO qr_sklad.inventory_risk_profile_publications(profile_id,profile_version,activated_by)
SELECT id,active_version,created_by FROM qr_sklad.inventory_risk_profiles
WHERE is_active AND active_version IS NOT NULL
ON CONFLICT(profile_id,profile_version) DO NOTHING;

CREATE TABLE qr_sklad.inventory_risk_rules (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 profile_id uuid NOT NULL,
 profile_version integer NOT NULL,
 rule_key text NOT NULL CHECK(rule_key ~ '^[a-z][a-z0-9_.-]{1,63}$'),
 scope_type text NOT NULL CHECK(scope_type IN ('global','product','location','product_location')),
 product_id uuid REFERENCES qr_sklad.products(id) ON DELETE RESTRICT,
 location_id uuid REFERENCES qr_sklad.locations(id) ON DELETE RESTRICT,
 percentage_threshold numeric(9,4) CHECK(percentage_threshold IS NULL OR percentage_threshold BETWEEN 0 AND 100),
 zero_system_absolute_threshold numeric(20,6) CHECK(zero_system_absolute_threshold IS NULL OR zero_system_absolute_threshold>=0),
 severity text NOT NULL CHECK(severity IN ('info','warning','critical')),
 variance_direction text NOT NULL DEFAULT 'any' CHECK(variance_direction IN ('any','shortage','surplus')),
 priority integer NOT NULL DEFAULT 100,
 require_review boolean NOT NULL DEFAULT true,
 requires_evidence boolean NOT NULL DEFAULT false,
 created_by uuid NOT NULL REFERENCES qr_sklad.app_users(id) ON DELETE RESTRICT,
 created_at timestamptz NOT NULL DEFAULT now(),
 FOREIGN KEY(profile_id,profile_version)
  REFERENCES qr_sklad.inventory_risk_profile_versions(profile_id,version) ON DELETE RESTRICT,
 UNIQUE(profile_id,profile_version,rule_key),
 CHECK(
  (scope_type='global' AND product_id IS NULL AND location_id IS NULL) OR
  (scope_type='product' AND product_id IS NOT NULL AND location_id IS NULL) OR
  (scope_type='location' AND product_id IS NULL AND location_id IS NOT NULL) OR
  (scope_type='product_location' AND product_id IS NOT NULL AND location_id IS NOT NULL)
 )
);
CREATE INDEX ix_inventory_risk_rules_match
 ON qr_sklad.inventory_risk_rules(profile_id,profile_version,scope_type,priority DESC);

ALTER TABLE qr_sklad.inventory_lines
 ADD COLUMN risk_rule_id uuid REFERENCES qr_sklad.inventory_risk_rules(id) ON DELETE RESTRICT,
 ADD COLUMN risk_severity text NOT NULL DEFAULT 'info' CHECK(risk_severity IN ('info','warning','critical')),
 ADD COLUMN requires_evidence boolean NOT NULL DEFAULT false;

CREATE FUNCTION qr_sklad.reject_inventory_policy_child_mutation()
RETURNS trigger LANGUAGE plpgsql AS $child$
BEGIN
 RAISE EXCEPTION 'inventory policy rules and criteria are immutable; create a new profile version'
  USING ERRCODE='55000';
END; $child$;
CREATE TRIGGER trg_inventory_risk_rules_immutable
 BEFORE UPDATE OR DELETE ON qr_sklad.inventory_risk_rules
 FOR EACH ROW EXECUTE FUNCTION qr_sklad.reject_inventory_policy_child_mutation();

CREATE OR REPLACE FUNCTION qr_sklad.require_inactive_inventory_policy_version_for_children()
RETURNS trigger LANGUAGE plpgsql AS $child$
BEGIN
 PERFORM 1 FROM qr_sklad.inventory_risk_profiles WHERE id=NEW.profile_id FOR SHARE;
 IF NOT FOUND OR NOT EXISTS(SELECT 1 FROM qr_sklad.inventory_risk_profile_versions
               WHERE profile_id=NEW.profile_id AND version=NEW.profile_version)
   OR EXISTS(SELECT 1 FROM qr_sklad.inventory_risk_profile_publications
             WHERE profile_id=NEW.profile_id AND profile_version=NEW.profile_version) THEN
  RAISE EXCEPTION 'policy rules and criteria can only be added before a version is first activated'
   USING ERRCODE='55000';
 END IF;
 RETURN NEW;
END; $child$;
CREATE TRIGGER trg_inventory_risk_rule_inactive_version
 BEFORE INSERT ON qr_sklad.inventory_risk_rules
 FOR EACH ROW EXECUTE FUNCTION qr_sklad.require_inactive_inventory_policy_version_for_children();
CREATE TRIGGER trg_inventory_criteria_inactive_version
 BEFORE INSERT ON qr_sklad.inventory_review_criteria
 FOR EACH ROW EXECUTE FUNCTION qr_sklad.require_inactive_inventory_policy_version_for_children();

CREATE OR REPLACE FUNCTION qr_sklad.evaluate_inventory_line_risk()
RETURNS trigger LANGUAGE plpgsql AS $risk$
DECLARE
 v_snapshot jsonb; v_profile uuid; v_version integer;
 v_product uuid; v_location uuid;
 v_rule qr_sklad.inventory_risk_rules%ROWTYPE;
 v_has_rule boolean:=false; v_percentage_threshold numeric; v_zero_threshold numeric;
 v_require_review boolean; v_delta numeric; v_direction text;
BEGIN
 SELECT risk_policy_snapshot,risk_profile_id,risk_profile_version
 INTO v_snapshot,v_profile,v_version
 FROM qr_sklad.inventory_sessions WHERE id=NEW.session_id;
 SELECT product_id,location_id INTO v_product,v_location
 FROM qr_sklad.stock_balances WHERE id=NEW.stock_balance_id;

 IF NEW.counted_quantity < NEW.system_quantity THEN v_direction:='shortage';
 ELSIF NEW.counted_quantity > NEW.system_quantity THEN v_direction:='surplus';
 ELSE v_direction:='any';
 END IF;

 SELECT * INTO v_rule FROM qr_sklad.inventory_risk_rules r
 WHERE r.profile_id=v_profile AND r.profile_version=v_version
   AND (r.variance_direction='any' OR r.variance_direction=v_direction)
   AND (
    r.scope_type='global'
    OR (r.scope_type='product' AND r.product_id=v_product)
    OR (r.scope_type='location' AND r.location_id=v_location)
    OR (r.scope_type='product_location' AND r.product_id=v_product AND r.location_id=v_location)
   )
 ORDER BY CASE r.scope_type WHEN 'product_location' THEN 4 WHEN 'product' THEN 3
          WHEN 'location' THEN 2 ELSE 1 END DESC,
          r.priority DESC,r.rule_key
 LIMIT 1;
 v_has_rule:=FOUND;
 v_percentage_threshold:=coalesce(v_rule.percentage_threshold,(v_snapshot->>'percentage_threshold')::numeric,0);
 v_zero_threshold:=coalesce(v_rule.zero_system_absolute_threshold,
                             (v_snapshot->>'zero_system_absolute_threshold')::numeric,0);
 v_require_review:=CASE WHEN v_has_rule THEN v_rule.require_review
                        ELSE coalesce((v_snapshot->>'require_independent_review')::boolean,true) END;
 v_delta:=abs(NEW.counted_quantity-NEW.system_quantity);
 IF NEW.system_quantity=0 THEN
  NEW.risk_percentage:=NULL;
  NEW.requires_independent_review:=v_require_review AND v_delta>v_zero_threshold;
 ELSE
  NEW.risk_percentage:=v_delta/NEW.system_quantity*100;
  NEW.requires_independent_review:=v_require_review AND NEW.risk_percentage>v_percentage_threshold;
 END IF;
 NEW.risk_rule_id:=CASE WHEN v_has_rule THEN v_rule.id ELSE NULL END;
 NEW.risk_severity:=CASE WHEN NEW.requires_independent_review
   THEN coalesce(v_rule.severity,'warning') ELSE 'info' END;
 NEW.requires_evidence:=NEW.requires_independent_review AND
   (coalesce((v_snapshot->>'require_evidence')::boolean,false)
    OR (v_has_rule AND v_rule.requires_evidence));
 RETURN NEW;
END; $risk$;

CREATE OR REPLACE FUNCTION qr_sklad.enforce_inventory_review_evidence()
RETURNS trigger LANGUAGE plpgsql AS $evidence$
DECLARE v_required boolean;
BEGIN
 SELECT coalesce((risk_policy_snapshot->>'require_evidence')::boolean,false)
 INTO v_required FROM qr_sklad.inventory_sessions WHERE id=NEW.session_id;
 IF NEW.line_id IS NOT NULL THEN
  SELECT requires_evidence OR v_required INTO v_required
  FROM qr_sklad.inventory_lines WHERE id=NEW.line_id AND session_id=NEW.session_id;
 END IF;
 IF v_required AND NEW.evidence='{}'::jsonb THEN
  RAISE EXCEPTION 'evidence is required by the inventory risk policy snapshot or matching risk rule'
   USING ERRCODE='23514';
 END IF;
 RETURN NEW;
END; $evidence$;

CREATE OR REPLACE FUNCTION qr_sklad.activate_inventory_risk_profile(p_profile uuid,p_version integer,p_actor uuid)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,qr_sklad AS $activate$
BEGIN
 PERFORM 1 FROM qr_sklad.app_users WHERE id=p_actor AND is_active FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'actor inactive' USING ERRCODE='P0001'; END IF;
 PERFORM 1 FROM qr_sklad.inventory_risk_profiles WHERE id=p_profile FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'risk profile not found' USING ERRCODE='P0001'; END IF;
 PERFORM 1 FROM qr_sklad.inventory_risk_profile_versions
  WHERE profile_id=p_profile AND version=p_version;
 IF NOT FOUND THEN RAISE EXCEPTION 'risk profile version not found' USING ERRCODE='P0001'; END IF;
 INSERT INTO qr_sklad.inventory_risk_profile_publications(profile_id,profile_version,activated_by)
 VALUES(p_profile,p_version,p_actor) ON CONFLICT(profile_id,profile_version) DO NOTHING;
 UPDATE qr_sklad.inventory_risk_profiles SET is_active=false,updated_at=now() WHERE is_active;
 UPDATE qr_sklad.inventory_risk_profiles SET active_version=p_version,is_active=true,updated_at=now()
 WHERE id=p_profile;
 IF NOT FOUND THEN RAISE EXCEPTION 'risk profile not found' USING ERRCODE='P0001'; END IF;
 INSERT INTO qr_sklad.audit_log(actor_user_id,action,entity_type,entity_id,details)
 VALUES(p_actor,'inventory.risk_profile.activated','inventory_risk_profile',p_profile,
  jsonb_build_object('version',p_version));
END; $activate$;

CREATE FUNCTION qr_sklad.add_inventory_risk_rule(
 p_profile uuid,p_version integer,p_key text,p_scope text,p_product uuid,p_location uuid,
 p_percentage numeric,p_zero_absolute numeric,p_severity text,p_direction text,p_priority integer,
 p_require_review boolean,p_requires_evidence boolean,p_actor uuid
) RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,qr_sklad AS $add_rule$
DECLARE v_id uuid:=gen_random_uuid(); v_active integer; v_is_active boolean;
BEGIN
 PERFORM 1 FROM qr_sklad.app_users WHERE id=p_actor AND is_active FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'actor inactive' USING ERRCODE='P0001'; END IF;
 SELECT active_version,is_active INTO v_active,v_is_active
 FROM qr_sklad.inventory_risk_profiles WHERE id=p_profile FOR UPDATE;
 IF NOT FOUND OR EXISTS(SELECT 1 FROM qr_sklad.inventory_risk_profile_publications
                        WHERE profile_id=p_profile AND profile_version=p_version) THEN
  RAISE EXCEPTION 'rules can only be added before the profile version is first activated' USING ERRCODE='55000';
 END IF;
 IF p_key !~ '^[a-z][a-z0-9_.-]{1,63}$'
   OR p_scope NOT IN ('global','product','location','product_location')
   OR p_severity NOT IN ('info','warning','critical')
   OR p_direction NOT IN ('any','shortage','surplus')
   OR p_priority IS NULL OR p_priority<0
   OR (p_percentage IS NOT NULL AND (p_percentage<0 OR p_percentage>100))
   OR (p_zero_absolute IS NOT NULL AND p_zero_absolute<0)
   OR (p_scope='global' AND (p_product IS NOT NULL OR p_location IS NOT NULL))
   OR (p_scope='product' AND (p_product IS NULL OR p_location IS NOT NULL))
   OR (p_scope='location' AND (p_product IS NOT NULL OR p_location IS NULL))
   OR (p_scope='product_location' AND (p_product IS NULL OR p_location IS NULL)) THEN
  RAISE EXCEPTION 'invalid inventory risk rule fields or scope' USING ERRCODE='22023';
 END IF;
 INSERT INTO qr_sklad.inventory_risk_rules
  (id,profile_id,profile_version,rule_key,scope_type,product_id,location_id,
   percentage_threshold,zero_system_absolute_threshold,severity,variance_direction,
   priority,require_review,requires_evidence,created_by)
 VALUES(v_id,p_profile,p_version,p_key,p_scope,p_product,p_location,p_percentage,p_zero_absolute,
        p_severity,p_direction,p_priority,coalesce(p_require_review,true),
        coalesce(p_requires_evidence,false),p_actor);
 INSERT INTO qr_sklad.audit_log(actor_user_id,action,entity_type,entity_id,details)
 VALUES(p_actor,'inventory.risk_rule.created','inventory_risk_profile',p_profile,
  jsonb_build_object('rule_id',v_id,'version',p_version,'rule_key',p_key,'scope',p_scope,
                     'severity',p_severity,'direction',p_direction,'priority',p_priority));
 RETURN v_id;
END; $add_rule$;

REVOKE ALL ON FUNCTION qr_sklad.add_inventory_risk_rule(uuid,integer,text,text,uuid,uuid,numeric,numeric,text,text,integer,boolean,boolean,uuid) FROM PUBLIC;

COMMIT;
