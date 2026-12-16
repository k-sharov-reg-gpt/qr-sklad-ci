-- QR-Sklad migration 0031: versioned inventory risk policy, immutable count history and session guards.
-- Additive only. Existing migrations 0001-0030 are immutable.
BEGIN;

INSERT INTO qr_sklad.permissions(permission_key,description) VALUES
 ('inventory.risk.manage','Create, edit, approve and activate inventory risk profiles'),
 ('inventory.decision.record','Record an inventory review decision')
ON CONFLICT(permission_key) DO NOTHING;

-- The deputy is explicitly granted inventory.risk.manage to an individual account
-- through user_permission_overrides (effect='grant'); no job-title auto-grant is made.
CREATE TABLE qr_sklad.inventory_risk_profiles (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 profile_key text NOT NULL UNIQUE CHECK(profile_key ~ '^[a-z][a-z0-9_-]{1,63}$'),
 display_name text NOT NULL CHECK(length(trim(display_name)) BETWEEN 1 AND 200),
 description text NOT NULL DEFAULT '',
 active_version integer,
 is_active boolean NOT NULL DEFAULT false,
 created_by uuid REFERENCES qr_sklad.app_users(id) ON DELETE RESTRICT,
 created_at timestamptz NOT NULL DEFAULT now(),
 updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE UNIQUE INDEX ux_inventory_risk_profile_single_active ON qr_sklad.inventory_risk_profiles(is_active) WHERE is_active;

CREATE TABLE qr_sklad.inventory_risk_profile_versions (
 profile_id uuid NOT NULL REFERENCES qr_sklad.inventory_risk_profiles(id) ON DELETE RESTRICT,
 version integer NOT NULL CHECK(version > 0),
 percentage_threshold numeric(9,4) NOT NULL DEFAULT 0 CHECK(percentage_threshold >= 0 AND percentage_threshold <= 100),
 zero_system_absolute_threshold numeric(20,6) NOT NULL DEFAULT 0 CHECK(zero_system_absolute_threshold >= 0),
 require_independent_review boolean NOT NULL DEFAULT true,
 require_evidence boolean NOT NULL DEFAULT false,
 rules jsonb NOT NULL DEFAULT '{}'::jsonb CHECK(jsonb_typeof(rules)='object'),
 created_by uuid REFERENCES qr_sklad.app_users(id) ON DELETE RESTRICT,
 created_at timestamptz NOT NULL DEFAULT now(),
 PRIMARY KEY(profile_id,version)
);

ALTER TABLE qr_sklad.inventory_risk_profiles
 ADD CONSTRAINT inventory_risk_profiles_active_version_fk
 FOREIGN KEY(id,active_version)
 REFERENCES qr_sklad.inventory_risk_profile_versions(profile_id,version)
 DEFERRABLE INITIALLY DEFERRED;

CREATE TABLE qr_sklad.inventory_review_criteria (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 profile_id uuid NOT NULL,
 profile_version integer NOT NULL,
 criterion_key text NOT NULL CHECK(criterion_key ~ '^[a-z][a-z0-9_.-]{1,63}$'),
 display_name text NOT NULL CHECK(length(trim(display_name)) BETWEEN 1 AND 200),
 description text NOT NULL DEFAULT '',
 severity text NOT NULL CHECK(severity IN ('info','warning','critical')),
 requires_evidence boolean NOT NULL DEFAULT false,
 created_at timestamptz NOT NULL DEFAULT now(),
 FOREIGN KEY(profile_id,profile_version)
  REFERENCES qr_sklad.inventory_risk_profile_versions(profile_id,version) ON DELETE RESTRICT,
 UNIQUE(profile_id,profile_version,criterion_key)
);

-- The fallback profile is deliberately conservative: any non-zero variance needs review.
INSERT INTO qr_sklad.inventory_risk_profiles(profile_key,display_name,description,created_by)
SELECT 'default','Безопасный профиль по умолчанию',
 'До ручной настройки: любое ненулевое расхождение требует независимой проверки.',
 (SELECT id FROM qr_sklad.app_users WHERE is_active ORDER BY created_at,id LIMIT 1)
ON CONFLICT(profile_key) DO NOTHING;

INSERT INTO qr_sklad.inventory_risk_profile_versions
 (profile_id,version,percentage_threshold,zero_system_absolute_threshold,
  require_independent_review,require_evidence,rules,created_by)
SELECT p.id,1,0,0,true,false,'{"mode":"percentage_with_zero_absolute","safe_default":true}'::jsonb,p.created_by
FROM qr_sklad.inventory_risk_profiles p
WHERE p.profile_key='default'
ON CONFLICT(profile_id,version) DO NOTHING;
UPDATE qr_sklad.inventory_risk_profiles SET active_version=1,is_active=true,updated_at=now()
WHERE profile_key='default' AND active_version IS NULL;

ALTER TABLE qr_sklad.inventory_sessions
 ADD COLUMN risk_profile_id uuid,
 ADD COLUMN risk_profile_version integer,
 ADD COLUMN risk_policy_snapshot jsonb NOT NULL DEFAULT '{}'::jsonb,
 ADD COLUMN cancelled_by uuid REFERENCES qr_sklad.app_users(id) ON DELETE RESTRICT,
 ADD COLUMN cancelled_at timestamptz,
 ADD COLUMN cancellation_reason text,
 ADD CONSTRAINT inventory_session_risk_profile_fk
  FOREIGN KEY(risk_profile_id,risk_profile_version)
  REFERENCES qr_sklad.inventory_risk_profile_versions(profile_id,version) ON DELETE RESTRICT,
 ADD CONSTRAINT inventory_session_cancel_fields_check CHECK(
  (cancelled_by IS NULL AND cancelled_at IS NULL AND cancellation_reason IS NULL)
  OR (cancelled_by IS NOT NULL AND cancelled_at IS NOT NULL
      AND length(trim(coalesce(cancellation_reason,''))) BETWEEN 1 AND 2000)
 );

ALTER TABLE qr_sklad.inventory_lines
 ADD COLUMN count_revision integer NOT NULL DEFAULT 0 CHECK(count_revision >= 0);

CREATE TABLE qr_sklad.inventory_line_count_history (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 session_id uuid NOT NULL REFERENCES qr_sklad.inventory_sessions(id) ON DELETE RESTRICT,
 line_id uuid NOT NULL REFERENCES qr_sklad.inventory_lines(id) ON DELETE RESTRICT,
 revision integer NOT NULL CHECK(revision > 0),
 previous_quantity numeric(20,6),
 counted_quantity numeric(20,6) NOT NULL CHECK(counted_quantity >= 0),
 actor_user_id uuid NOT NULL REFERENCES qr_sklad.app_users(id) ON DELETE RESTRICT,
 reason text,
 recorded_at timestamptz NOT NULL DEFAULT now(),
 UNIQUE(line_id,revision)
);
CREATE INDEX ix_inventory_count_history_session ON qr_sklad.inventory_line_count_history(session_id,line_id,revision);

CREATE TABLE qr_sklad.inventory_review_decisions (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 session_id uuid NOT NULL REFERENCES qr_sklad.inventory_sessions(id) ON DELETE RESTRICT,
 decision text NOT NULL CHECK(decision IN ('approve','recount','reject')),
 actor_user_id uuid NOT NULL REFERENCES qr_sklad.app_users(id) ON DELETE RESTRICT,
 notes text NOT NULL CHECK(length(trim(notes)) BETWEEN 1 AND 2000),
 line_id uuid REFERENCES qr_sklad.inventory_lines(id) ON DELETE RESTRICT,
 count_revision integer,
 evidence jsonb NOT NULL DEFAULT '{}'::jsonb CHECK(jsonb_typeof(evidence)='object'),
 created_at timestamptz NOT NULL DEFAULT now(),
 CHECK((line_id IS NULL AND count_revision IS NULL) OR (line_id IS NOT NULL AND count_revision IS NOT NULL))
);
CREATE INDEX ix_inventory_review_decisions_session ON qr_sklad.inventory_review_decisions(session_id,created_at DESC);

-- Separate guard rows: they do not reduce available stock or alter quantity holds.
-- Ordinary warehouse movements remain possible and are detected as stale snapshots at posting.
CREATE TABLE qr_sklad.inventory_session_guards (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 session_id uuid NOT NULL REFERENCES qr_sklad.inventory_sessions(id) ON DELETE RESTRICT,
 line_id uuid NOT NULL REFERENCES qr_sklad.inventory_lines(id) ON DELETE RESTRICT,
 stock_balance_id uuid NOT NULL REFERENCES qr_sklad.stock_balances(id) ON DELETE RESTRICT,
 acquired_at timestamptz NOT NULL DEFAULT now(),
 lease_until timestamptz,
 released_at timestamptz,
 released_reason text,
 released_by uuid REFERENCES qr_sklad.app_users(id) ON DELETE RESTRICT,
 UNIQUE(session_id,stock_balance_id),
 CHECK((released_at IS NULL AND released_reason IS NULL) OR
       (released_at IS NOT NULL AND length(trim(coalesce(released_reason,'')))>0))
);
CREATE UNIQUE INDEX ux_inventory_guard_active_balance
 ON qr_sklad.inventory_session_guards(stock_balance_id) WHERE released_at IS NULL;
CREATE INDEX ix_inventory_guard_session ON qr_sklad.inventory_session_guards(session_id,released_at);

-- Immutable policy versions and append-only count/decision history.
CREATE FUNCTION qr_sklad.reject_inventory_policy_version_mutation()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 RAISE EXCEPTION 'inventory risk policy versions are immutable; create a new version'
  USING ERRCODE='55000';
END; $$;
CREATE TRIGGER trg_inventory_policy_version_immutable
 BEFORE UPDATE OR DELETE ON qr_sklad.inventory_risk_profile_versions
 FOR EACH ROW EXECUTE FUNCTION qr_sklad.reject_inventory_policy_version_mutation();
CREATE FUNCTION qr_sklad.reject_inventory_history_mutation()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN RAISE EXCEPTION 'inventory history and decisions are append-only' USING ERRCODE='55000'; END; $$;
CREATE TRIGGER trg_inventory_count_history_immutable
 BEFORE UPDATE OR DELETE ON qr_sklad.inventory_line_count_history
 FOR EACH ROW EXECUTE FUNCTION qr_sklad.reject_inventory_history_mutation();
CREATE TRIGGER trg_inventory_review_decisions_immutable
 BEFORE UPDATE OR DELETE ON qr_sklad.inventory_review_decisions
 FOR EACH ROW EXECUTE FUNCTION qr_sklad.reject_inventory_history_mutation();

CREATE FUNCTION qr_sklad.capture_inventory_count_revision()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF NEW.counted_quantity IS DISTINCT FROM OLD.counted_quantity THEN
  NEW.count_revision := OLD.count_revision + 1;
  INSERT INTO qr_sklad.inventory_line_count_history
   (session_id,line_id,revision,previous_quantity,counted_quantity,actor_user_id)
  VALUES(NEW.session_id,NEW.id,NEW.count_revision,OLD.counted_quantity,NEW.counted_quantity,
         coalesce(NEW.counted_by,OLD.counted_by));
 END IF;
 RETURN NEW;
END; $$;
CREATE TRIGGER trg_inventory_count_revision
 BEFORE UPDATE OF counted_quantity ON qr_sklad.inventory_lines
 FOR EACH ROW WHEN (NEW.counted_quantity IS DISTINCT FROM OLD.counted_quantity)
 EXECUTE FUNCTION qr_sklad.capture_inventory_count_revision();

-- On completion/cancellation release guards transactionally; lease expiry alone never releases them.
CREATE FUNCTION qr_sklad.release_inventory_session_guards()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF NEW.status IN ('posted','cancelled') AND OLD.status IS DISTINCT FROM NEW.status THEN
  UPDATE qr_sklad.inventory_session_guards
   SET released_at=now(),released_reason=CASE WHEN NEW.status='posted' THEN 'session_posted' ELSE 'session_cancelled' END,
       released_by=coalesce(NEW.cancelled_by,NEW.reviewed_by,NEW.started_by)
   WHERE session_id=NEW.id AND released_at IS NULL;
 END IF;
 RETURN NEW;
END; $$;
CREATE TRIGGER trg_inventory_session_guard_release
 AFTER UPDATE OF status ON qr_sklad.inventory_sessions
 FOR EACH ROW EXECUTE FUNCTION qr_sklad.release_inventory_session_guards();

CREATE FUNCTION qr_sklad.create_inventory_risk_profile(
 p_key text,p_name text,p_description text,p_percentage numeric,p_zero_absolute numeric,
 p_require_evidence boolean,p_actor uuid
) RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,qr_sklad AS $$
DECLARE v_id uuid:=gen_random_uuid();
BEGIN
 PERFORM 1 FROM qr_sklad.app_users WHERE id=p_actor AND is_active FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'actor inactive' USING ERRCODE='P0001'; END IF;
 IF p_key !~ '^[a-z][a-z0-9_-]{1,63}$' OR length(trim(coalesce(p_name,''))) NOT BETWEEN 1 AND 200
   OR p_percentage IS NULL OR p_percentage<0 OR p_percentage>100
   OR p_zero_absolute IS NULL OR p_zero_absolute<0 THEN
  RAISE EXCEPTION 'invalid inventory risk profile fields' USING ERRCODE='22023';
 END IF;
 INSERT INTO qr_sklad.inventory_risk_profiles(id,profile_key,display_name,description,created_by)
 VALUES(v_id,p_key,trim(p_name),coalesce(p_description,''),p_actor);
 INSERT INTO qr_sklad.inventory_risk_profile_versions
  (profile_id,version,percentage_threshold,zero_system_absolute_threshold,require_independent_review,
   require_evidence,rules,created_by)
 VALUES(v_id,1,p_percentage,p_zero_absolute,true,coalesce(p_require_evidence,false),
  jsonb_build_object('mode','percentage_with_zero_absolute'),p_actor);
 INSERT INTO qr_sklad.audit_log(actor_user_id,action,entity_type,entity_id,details)
 VALUES(p_actor,'inventory.risk_profile.created','inventory_risk_profile',v_id,
  jsonb_build_object('version',1,'percentage_threshold',p_percentage,'zero_system_absolute_threshold',p_zero_absolute));
 RETURN v_id;
END; $$;

CREATE FUNCTION qr_sklad.add_inventory_risk_profile_version(
 p_profile uuid,p_name text,p_description text,p_percentage numeric,p_zero_absolute numeric,
 p_require_evidence boolean,p_actor uuid
) RETURNS integer LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,qr_sklad AS $$
DECLARE v_version integer;
BEGIN
 PERFORM 1 FROM qr_sklad.app_users WHERE id=p_actor AND is_active FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'actor inactive' USING ERRCODE='P0001'; END IF;
 PERFORM 1 FROM qr_sklad.inventory_risk_profiles WHERE id=p_profile FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'risk profile not found' USING ERRCODE='P0001'; END IF;
 IF length(trim(coalesce(p_name,''))) NOT BETWEEN 1 AND 200 OR p_percentage IS NULL
  OR p_percentage<0 OR p_percentage>100 OR p_zero_absolute IS NULL OR p_zero_absolute<0 THEN
  RAISE EXCEPTION 'invalid inventory risk profile fields' USING ERRCODE='22023';
 END IF;
 SELECT coalesce(max(version),0)+1 INTO v_version
 FROM qr_sklad.inventory_risk_profile_versions WHERE profile_id=p_profile;
 UPDATE qr_sklad.inventory_risk_profiles
 SET display_name=trim(p_name),description=coalesce(p_description,''),updated_at=now()
 WHERE id=p_profile;
 INSERT INTO qr_sklad.inventory_risk_profile_versions
  (profile_id,version,percentage_threshold,zero_system_absolute_threshold,require_independent_review,
   require_evidence,rules,created_by)
 VALUES(p_profile,v_version,p_percentage,p_zero_absolute,true,coalesce(p_require_evidence,false),
  jsonb_build_object('mode','percentage_with_zero_absolute'),p_actor);
 INSERT INTO qr_sklad.audit_log(actor_user_id,action,entity_type,entity_id,details)
 VALUES(p_actor,'inventory.risk_profile.version_created','inventory_risk_profile',p_profile,
  jsonb_build_object('version',v_version,'percentage_threshold',p_percentage,'zero_system_absolute_threshold',p_zero_absolute));
 RETURN v_version;
END; $$;

CREATE FUNCTION qr_sklad.activate_inventory_risk_profile(p_profile uuid,p_version integer,p_actor uuid)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,qr_sklad AS $$
BEGIN
 PERFORM 1 FROM qr_sklad.app_users WHERE id=p_actor AND is_active FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'actor inactive' USING ERRCODE='P0001'; END IF;
 PERFORM 1 FROM qr_sklad.inventory_risk_profile_versions
  WHERE profile_id=p_profile AND version=p_version;
 IF NOT FOUND THEN RAISE EXCEPTION 'risk profile version not found' USING ERRCODE='P0001'; END IF;
 UPDATE qr_sklad.inventory_risk_profiles SET is_active=false,updated_at=now() WHERE is_active;
 UPDATE qr_sklad.inventory_risk_profiles SET active_version=p_version,is_active=true,updated_at=now()
 WHERE id=p_profile;
 IF NOT FOUND THEN RAISE EXCEPTION 'risk profile not found' USING ERRCODE='P0001'; END IF;
 INSERT INTO qr_sklad.audit_log(actor_user_id,action,entity_type,entity_id,details)
 VALUES(p_actor,'inventory.risk_profile.activated','inventory_risk_profile',p_profile,
  jsonb_build_object('version',p_version));
END; $$;

CREATE FUNCTION qr_sklad.record_inventory_review_decision(
 p_session uuid,p_decision text,p_notes text,p_actor uuid,p_line uuid DEFAULT NULL,
 p_evidence jsonb DEFAULT '{}'::jsonb
) RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,qr_sklad AS $$
DECLARE v_id uuid:=gen_random_uuid(); v_started uuid; v_status text; v_revision integer;
BEGIN
 PERFORM 1 FROM qr_sklad.app_users WHERE id=p_actor AND is_active FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'actor inactive' USING ERRCODE='P0001'; END IF;
 IF p_decision NOT IN ('approve','recount','reject') OR length(trim(coalesce(p_notes,''))) NOT BETWEEN 1 AND 2000
   OR jsonb_typeof(coalesce(p_evidence,'{}'::jsonb))<>'object' THEN
  RAISE EXCEPTION 'decision, notes and evidence are invalid' USING ERRCODE='22023';
 END IF;
 SELECT started_by,status INTO v_started,v_status FROM qr_sklad.inventory_sessions
 WHERE id=p_session FOR UPDATE;
 IF NOT FOUND OR v_status NOT IN ('in_progress','counted','reviewed') THEN
  RAISE EXCEPTION 'inventory session is not reviewable' USING ERRCODE='P0001';
 END IF;
 IF p_actor=v_started OR EXISTS(SELECT 1 FROM qr_sklad.inventory_lines
    WHERE session_id=p_session AND counted_by=p_actor) THEN
  RAISE EXCEPTION 'reviewer must be independent from starter and counters' USING ERRCODE='42501';
 END IF;
 IF p_line IS NOT NULL THEN
  SELECT count_revision INTO v_revision FROM qr_sklad.inventory_lines
  WHERE id=p_line AND session_id=p_session FOR UPDATE;
  IF NOT FOUND THEN RAISE EXCEPTION 'inventory line not found' USING ERRCODE='P0001'; END IF;
 END IF;
 INSERT INTO qr_sklad.inventory_review_decisions
  (id,session_id,decision,actor_user_id,notes,line_id,count_revision,evidence)
 VALUES(v_id,p_session,p_decision,p_actor,trim(p_notes),p_line,v_revision,coalesce(p_evidence,'{}'::jsonb));
 INSERT INTO qr_sklad.audit_log(actor_user_id,action,entity_type,entity_id,details)
 VALUES(p_actor,'inventory.review_decision.'||p_decision,'inventory_session',p_session,
  jsonb_build_object('decision_id',v_id,'line_id',p_line,'count_revision',v_revision));
 IF p_decision='approve' AND v_status='counted' THEN
  PERFORM qr_sklad.review_inventory_session(p_session,p_actor);
 END IF;
 RETURN v_id;
END; $$;

CREATE FUNCTION qr_sklad.cancel_inventory_session(p_session uuid,p_reason text,p_actor uuid)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,qr_sklad AS $$
DECLARE v_status text;
BEGIN
 PERFORM 1 FROM qr_sklad.app_users WHERE id=p_actor AND is_active FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'actor inactive' USING ERRCODE='P0001'; END IF;
 IF length(trim(coalesce(p_reason,''))) NOT BETWEEN 1 AND 2000 THEN
  RAISE EXCEPTION 'cancellation reason is required' USING ERRCODE='22023';
 END IF;
 SELECT status INTO v_status FROM qr_sklad.inventory_sessions WHERE id=p_session FOR UPDATE;
 IF NOT FOUND OR v_status IN ('posted','cancelled') THEN
  RAISE EXCEPTION 'inventory session cannot be cancelled' USING ERRCODE='P0001';
 END IF;
 UPDATE qr_sklad.inventory_sessions SET status='cancelled',cancelled_by=p_actor,
  cancelled_at=now(),cancellation_reason=trim(p_reason) WHERE id=p_session;
 INSERT INTO qr_sklad.audit_log(actor_user_id,action,entity_type,entity_id,details)
 VALUES(p_actor,'inventory.cancelled','inventory_session',p_session,jsonb_build_object('reason',trim(p_reason)));
END; $$;

-- Snapshot profile and lock every stock balance in deterministic order before creating guards.
CREATE OR REPLACE FUNCTION qr_sklad.start_inventory_session(
 p_location_id uuid,p_actor_user_id uuid,p_notes text DEFAULT NULL
) RETURNS uuid LANGUAGE plpgsql AS $$
DECLARE v_id uuid:=gen_random_uuid(); v_line_count integer; v_profile uuid; v_version integer; v_snapshot jsonb;
BEGIN
 PERFORM 1 FROM qr_sklad.app_users WHERE id=p_actor_user_id AND is_active FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'actor does not exist or is inactive' USING ERRCODE='P0001'; END IF;
 PERFORM 1 FROM qr_sklad.locations WHERE id=p_location_id AND is_active FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'inventory location is missing or inactive' USING ERRCODE='P0001'; END IF;
 PERFORM id FROM qr_sklad.stock_balances WHERE location_id=p_location_id ORDER BY id FOR UPDATE;
 SELECT id,active_version INTO v_profile,v_version FROM qr_sklad.inventory_risk_profiles
 WHERE is_active ORDER BY updated_at DESC,id LIMIT 1;
 IF v_profile IS NULL THEN RAISE EXCEPTION 'default inventory risk profile is not active' USING ERRCODE='55000'; END IF;
 SELECT jsonb_build_object('profile_id',v_profile,'version',v_version,
   'percentage_threshold',percentage_threshold,
   'zero_system_absolute_threshold',zero_system_absolute_threshold,
   'require_independent_review',require_independent_review,
   'require_evidence',require_evidence,'rules',rules)
 INTO v_snapshot FROM qr_sklad.inventory_risk_profile_versions
 WHERE profile_id=v_profile AND version=v_version;
 INSERT INTO qr_sklad.inventory_sessions
  (id,location_id,status,started_by,started_at,notes,risk_profile_id,risk_profile_version,risk_policy_snapshot)
 VALUES(v_id,p_location_id,'in_progress',p_actor_user_id,now(),p_notes,v_profile,v_version,v_snapshot);
 INSERT INTO qr_sklad.inventory_lines(session_id,line_no,stock_balance_id,system_quantity)
  SELECT v_id,row_number() OVER(ORDER BY b.id),b.id,b.quantity
  FROM qr_sklad.stock_balances b WHERE b.location_id=p_location_id ORDER BY b.id;
 GET DIAGNOSTICS v_line_count = ROW_COUNT;
 INSERT INTO qr_sklad.inventory_session_guards(session_id,line_id,stock_balance_id)
 SELECT il.session_id,il.id,il.stock_balance_id FROM qr_sklad.inventory_lines il
 WHERE il.session_id=v_id;
 IF v_line_count=0 THEN
  UPDATE qr_sklad.inventory_sessions SET status='counted',completed_at=now() WHERE id=v_id;
 END IF;
 RETURN v_id;
END; $$;

REVOKE ALL ON FUNCTION qr_sklad.create_inventory_risk_profile(text,text,text,numeric,numeric,boolean,uuid) FROM PUBLIC;
REVOKE ALL ON FUNCTION qr_sklad.add_inventory_risk_profile_version(uuid,text,text,numeric,numeric,boolean,uuid) FROM PUBLIC;
REVOKE ALL ON FUNCTION qr_sklad.activate_inventory_risk_profile(uuid,integer,uuid) FROM PUBLIC;
REVOKE ALL ON FUNCTION qr_sklad.record_inventory_review_decision(uuid,text,text,uuid,uuid,jsonb) FROM PUBLIC;
REVOKE ALL ON FUNCTION qr_sklad.cancel_inventory_session(uuid,text,uuid) FROM PUBLIC;
COMMIT;
