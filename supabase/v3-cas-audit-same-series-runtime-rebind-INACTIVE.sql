-- Source only. Existing signed originalhost release operator must verify
-- the exact package, personal CMS, independent dry-run packet and STOP
-- receipt before unlocking this template. Never execute in the SQL editor.
BEGIN;
SET LOCAL lock_timeout='5s';
SET LOCAL statement_timeout='30s';
DO $install$
DECLARE migrated boolean;
BEGIN
 PERFORM set_config('v3_same_series.migrating_rebind','off',true);
 IF session_user<>'postgres' OR current_user<>'postgres'
    OR current_setting('v3_same_series.scope',true) IS DISTINCT FROM 'V3_PAPER_SAME_SERIES_INSTALL'
    OR NOT pg_try_advisory_xact_lock(82314,4) THEN
  RAISE EXCEPTION 'V3_SAME_SERIES_INSTALL_HOLD';
 END IF;
 RAISE EXCEPTION 'V3_SAME_SERIES_SOURCE_INACTIVE_SIGNED_OPERATOR_REQUIRED';
 IF to_regclass('v3_cas_audit.runtime_rebind_v1') IS NULL THEN
  IF to_regprocedure('v3_cas_audit.rebind_paper_runtime_v1(text,text,text,text,text,text)') IS NOT NULL
  THEN RAISE EXCEPTION 'V3_SAME_SERIES_PARTIAL_INSTALL_HOLD'; END IF;
  IF NOT EXISTS (
    SELECT 1 FROM pg_proc p
    WHERE p.oid=to_regprocedure('v3_cas_audit.read_paper_release_epoch_v1(text)')
      AND pg_get_userbyid(p.proowner)='postgres' AND p.prosecdef AND p.provolatile='s'
      AND p.proacl::text='{postgres=X/postgres,v3_cas_audit_reader=X/postgres}'
      AND encode(sha256(convert_to(pg_get_functiondef(p.oid),'UTF8')),'hex')=
          'ffb6c5611e2d0c4284854371e9355f9737fd4efd6c24d8589bc4c6a01152f784'
  ) THEN RAISE EXCEPTION 'V3_SAME_SERIES_ORIGINAL_READER_DRIFT'; END IF;
 ELSE
  SELECT EXISTS (SELECT 1 FROM pg_attribute
    WHERE attrelid=to_regclass('v3_cas_audit.runtime_rebind_v1') AND attname='outcome' AND NOT attisdropped)
   INTO migrated;
  -- Resume after a lost COMMIT response only on the exact repair body.
  IF NOT EXISTS (
   SELECT 1 FROM pg_proc p
   WHERE p.oid=to_regprocedure('v3_cas_audit.rebind_paper_runtime_v1(text,text,text,text,text,text)')
     AND pg_get_userbyid(p.proowner)='postgres' AND NOT p.prosecdef AND p.provolatile='v'
     AND (CASE WHEN migrated THEN encode(sha256(convert_to(p.prosrc,'UTF8')),'hex')=
          current_setting('v3_same_series.repair_body_sha256',true)
          OR (current_setting('v3_same_series.committed_package_correction',true)='on'
              AND encode(sha256(convert_to(p.prosrc,'UTF8')),'hex')='12a0810ec4f779df248531b83f2e438b4cf1d863ea214b7effe629c2ee1b941f')
         ELSE encode(sha256(convert_to(pg_get_functiondef(p.oid),'UTF8')),'hex')=
          current_setting('v3_same_series.predecessor_rebind_sha256',true) END)
     AND NOT EXISTS (SELECT 1 FROM aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) a
                     WHERE a.grantee<>p.proowner)
  ) OR NOT EXISTS (
   SELECT 1 FROM pg_proc p
   WHERE p.oid=to_regprocedure('v3_cas_audit.read_paper_release_epoch_v1(text)')
     AND pg_get_userbyid(p.proowner)='postgres' AND p.prosecdef AND p.provolatile='s'
     AND p.proacl::text='{postgres=X/postgres,v3_cas_audit_reader=X/postgres}'
     AND (migrated OR encode(sha256(convert_to(pg_get_functiondef(p.oid),'UTF8')),'hex')=
         current_setting('v3_same_series.predecessor_reader_sha256',true))
  ) OR NOT EXISTS (
   SELECT 1 FROM pg_class c
   WHERE c.oid=to_regclass('v3_cas_audit.runtime_rebind_v1')
     AND c.relkind='r' AND pg_get_userbyid(c.relowner)='postgres' AND c.relrowsecurity
     AND NOT EXISTS (SELECT 1 FROM aclexplode(coalesce(c.relacl,acldefault('r',c.relowner))) a
                     WHERE a.grantee<>c.relowner)
  ) THEN RAISE EXCEPTION 'V3_SAME_SERIES_INSTALLED_MIGRATION_BINDING_HOLD'; END IF;

  IF NOT migrated THEN
   ALTER TABLE v3_cas_audit.runtime_rebind_v1
    ADD COLUMN outcome text NOT NULL DEFAULT 'COMMITTED' CHECK(outcome IN ('COMMITTED','NOT_EXECUTED'));
  END IF;
  PERFORM set_config('v3_same_series.migrating_rebind',CASE WHEN migrated THEN 'already' ELSE 'on' END,true);
 END IF;
END $install$;

-- Historical epoch rows are never updated. Record committed transitions and
-- terminal non-execution in the same private audit table.
CREATE TABLE IF NOT EXISTS v3_cas_audit.runtime_rebind_v1 (
 epoch_id text NOT NULL,
 ordinal bigint NOT NULL CHECK(ordinal>0),
 series_id text NOT NULL CHECK(series_id~'^PAPER-V3-[0-9]{8}T[0-9]{6}Z$'),
 historical_cas_commit text NOT NULL CHECK(historical_cas_commit~'^[a-f0-9]{40}$'),
 transition jsonb NOT NULL,
 transition_sha256 text NOT NULL UNIQUE CHECK(transition_sha256~'^[a-f0-9]{64}$'),
 approval_sha256 text NOT NULL UNIQUE CHECK(approval_sha256~'^[a-f0-9]{64}$'),
 stop_receipt_sha256 text NOT NULL UNIQUE CHECK(stop_receipt_sha256~'^[a-f0-9]{64}$'),
 release_packet_sha256 text NOT NULL CHECK(release_packet_sha256~'^[a-f0-9]{64}$'),
 recorded_at_utc timestamptz NOT NULL DEFAULT clock_timestamp(),
 outcome text NOT NULL DEFAULT 'COMMITTED' CHECK(outcome IN ('COMMITTED','NOT_EXECUTED')),
 PRIMARY KEY(epoch_id,ordinal)
);
ALTER TABLE v3_cas_audit.runtime_rebind_v1 ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON v3_cas_audit.runtime_rebind_v1 FROM PUBLIC,anon,authenticated,service_role,
 v3_cas_audit_reader,v3_cas_audit_reader_actor,v3_cas_audit_writer,v3_cas_executor,v3_cas_executor_actor;

CREATE OR REPLACE FUNCTION v3_cas_audit.rebind_paper_runtime_v1(
 p_epoch text,p_transition_text text,p_transition_sha text,p_approval_sha text,
 p_stop_sha text,p_packet_sha text
) RETURNS jsonb LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog AS $rebind$
DECLARE t jsonb; old_id jsonb; new_id jsonb; cfg jsonb; new_cfg jsonb;
 e record;
 attempt v3_cas_audit.runtime_rebind_v1%ROWTYPE;
 last_binding v3_cas_audit.runtime_rebind_v1%ROWTYPE;
 resolve_attempt boolean; expected_active jsonb; cloud_old jsonb; link jsonb; linked v3_cas_audit.runtime_rebind_v1%ROWTYPE;
 seq bigint; affected integer; k text;
BEGIN
 -- Only the existing local signed operator may dispatch under the existing
 -- postgres identity. A supplied hash or custom GUC is not a CMS verification.
 IF session_user<>'postgres' OR current_user<>'postgres'
    OR coalesce(current_setting('v3_same_series.scope',true),'') NOT IN
       ('V3_PAPER_SAME_SERIES_REBIND','V3_PAPER_SAME_SERIES_REBIND_RESOLVE')
    OR current_setting('transaction_isolation') IS DISTINCT FROM 'read committed'
    OR NOT pg_try_advisory_xact_lock(82314,4)
    OR p_epoch IS NULL OR p_epoch !~ '^V3CAS-AUDIT-[a-f0-9]{32}$'
    OR p_transition_text IS NULL OR octet_length(p_transition_text)>16384
    OR p_transition_sha IS NULL OR p_approval_sha IS NULL OR p_stop_sha IS NULL OR p_packet_sha IS NULL
    OR p_transition_sha !~ '^[a-f0-9]{64}$' OR p_approval_sha !~ '^[a-f0-9]{64}$'
    OR p_stop_sha !~ '^[a-f0-9]{64}$' OR p_packet_sha !~ '^[a-f0-9]{64}$'
    OR encode(sha256(convert_to(p_transition_text,'UTF8')),'hex') IS DISTINCT FROM p_transition_sha
 THEN RAISE EXCEPTION 'V3_SAME_SERIES_AUTHORITY_OR_INPUT_HOLD'; END IF;
 resolve_attempt:=current_setting('v3_same_series.scope',true)='V3_PAPER_SAME_SERIES_REBIND_RESOLVE';
 t:=p_transition_text::jsonb; old_id:=t->'previous'; new_id:=t->'next';
 IF t->>'kind' IS DISTINCT FROM 'V3_SAME_SERIES_RUNTIME_TRANSITION_V1'
    OR coalesce(t->>'series_id','') !~ '^PAPER-V3-[0-9]{8}T[0-9]{6}Z$'
    OR coalesce(t->>'previous_release_packet_sha256','') !~ '^[a-f0-9]{64}$'
    OR coalesce(t->>'rollback_bundle_sha256','') !~ '^[a-f0-9]{64}$'
    OR jsonb_typeof(old_id) IS DISTINCT FROM 'object'
    OR jsonb_typeof(new_id) IS DISTINCT FROM 'object'
    OR old_id=new_id
 THEN RAISE EXCEPTION 'V3_SAME_SERIES_TRANSITION_HOLD'; END IF;
 FOREACH k IN ARRAY ARRAY['repo_sha','bundle_sha256','strategy_sha256','manifest_sha256'] LOOP
  IF coalesce(old_id->>k,'') !~ (CASE WHEN k='repo_sha' THEN '^[a-f0-9]{40}$' ELSE '^[a-f0-9]{64}$' END)
     OR coalesce(new_id->>k,'') !~ (CASE WHEN k='repo_sha' THEN '^[a-f0-9]{40}$' ELSE '^[a-f0-9]{64}$' END)
  THEN RAISE EXCEPTION 'V3_SAME_SERIES_RUNTIME_PIN_HOLD'; END IF;
 END LOOP;
 -- Sealed historical epoch is read-only under the existing audit ACL.
 -- The existing advisory transaction lock serializes release operations.
 SELECT * INTO e FROM v3_cas_audit.epoch_v1 WHERE epoch_id=p_epoch AND sealed;
 IF NOT FOUND OR e.paper_release_commit IS NULL THEN RAISE EXCEPTION 'V3_SAME_SERIES_EPOCH_HOLD'; END IF;
 -- Resolve and dispatch both hold the transaction lock before reading or
 -- writing an attempt. A rollback of the resolution transaction leaves no
 -- terminal result. A committed terminal row permanently consumes its pins.
 SELECT * INTO attempt FROM v3_cas_audit.runtime_rebind_v1
  WHERE transition_sha256=p_transition_sha;
 IF FOUND THEN
  IF attempt.epoch_id IS DISTINCT FROM p_epoch
     OR attempt.series_id IS DISTINCT FROM t->>'series_id'
     OR attempt.historical_cas_commit IS DISTINCT FROM e.paper_release_commit
     OR attempt.transition IS DISTINCT FROM t
     OR attempt.approval_sha256 IS DISTINCT FROM p_approval_sha
     OR attempt.stop_receipt_sha256 IS DISTINCT FROM p_stop_sha
     OR attempt.release_packet_sha256 IS DISTINCT FROM p_packet_sha
  THEN RAISE EXCEPTION 'V3_SAME_SERIES_ATTEMPT_BINDING_HOLD'; END IF;
  IF NOT resolve_attempt THEN
   IF attempt.outcome='NOT_EXECUTED' THEN RAISE EXCEPTION 'V3_SAME_SERIES_ATTEMPT_CLOSED_HOLD'; END IF;
   RAISE EXCEPTION 'V3_SAME_SERIES_ATTEMPT_ALREADY_COMMITTED_HOLD';
  END IF;
 ELSIF EXISTS (SELECT 1 FROM v3_cas_audit.runtime_rebind_v1
               WHERE approval_sha256=p_approval_sha OR stop_receipt_sha256=p_stop_sha) THEN
  RAISE EXCEPTION 'V3_SAME_SERIES_ATTEMPT_BINDING_HOLD';
 END IF;
 -- A corrective successor retains the real physical predecessor.
 -- The Cloud predecessor is the exact previously committed, unstarted
 -- transition independently witnessed and signed at the native boundary.
 cloud_old:=old_id;
 IF t ? 'committed_predecessor' THEN
  link:=t->'committed_predecessor';
  IF jsonb_typeof(link) IS DISTINCT FROM 'object'
     OR (SELECT count(*) FROM jsonb_object_keys(link))<>5
     OR NOT (link ?& ARRAY['transition_sha256','approval_sha256','stop_receipt_sha256','release_packet_sha256','identity'])
  THEN RAISE EXCEPTION 'V3_SAME_SERIES_CORRECTION_LINK_HOLD'; END IF;
  SELECT * INTO linked FROM v3_cas_audit.runtime_rebind_v1
   WHERE epoch_id=p_epoch AND outcome='COMMITTED'
     AND transition_sha256=link->>'transition_sha256'
     AND approval_sha256=link->>'approval_sha256'
     AND stop_receipt_sha256=link->>'stop_receipt_sha256'
     AND release_packet_sha256=link->>'release_packet_sha256';
  IF NOT FOUND OR linked.series_id IS DISTINCT FROM t->>'series_id'
     OR linked.historical_cas_commit IS DISTINCT FROM e.paper_release_commit
     OR linked.transition->'previous' IS DISTINCT FROM old_id
     OR linked.transition->>'previous_release_packet_sha256' IS DISTINCT FROM t->>'previous_release_packet_sha256'
     OR linked.transition->'next' IS DISTINCT FROM link->'identity'
     OR linked.transition->'next'=new_id
  THEN RAISE EXCEPTION 'V3_SAME_SERIES_CORRECTION_LINK_HOLD'; END IF;
  cloud_old:=linked.transition->'next';
 END IF;
 expected_active:=CASE WHEN attempt.outcome='COMMITTED' THEN new_id ELSE cloud_old END;
 SELECT config INTO cfg FROM public.paper_series WHERE status='active' AND series_id=t->>'series_id' FOR UPDATE;
 IF NOT FOUND OR (SELECT count(*) FROM public.paper_series WHERE status='active')<>1
    OR cfg->>'series_id' IS DISTINCT FROM t->>'series_id'
    OR cfg->>'preinvoke_epoch_id' IS DISTINCT FROM p_epoch
    OR cfg->>'predecessor_series_id' IS DISTINCT FROM e.predecessor_series_id
    OR cfg->>'preinvoke_source_sha256' IS DISTINCT FROM e.source_sha256
    OR cfg->>'preinvoke_fence_sha256' IS DISTINCT FROM e.original_fence_sha256
    OR cfg->>'preinvoke_caller_acl_sha256' IS DISTINCT FROM e.approved_caller_acl_sha256
    OR cfg->>'paper_only' IS DISTINCT FROM 'true'
    OR cfg->>'real_money_actions_enabled' IS DISTINCT FROM 'false'
    OR cfg->>'automatic_activation_allowed' IS DISTINCT FROM 'false'
    OR cfg->>'release_repo_sha' IS DISTINCT FROM expected_active->>'repo_sha'
    OR cfg->>'runtime_bundle_fingerprint_sha256' IS DISTINCT FROM expected_active->>'bundle_sha256'
    OR cfg->>'strategy_fingerprint_sha256' IS DISTINCT FROM expected_active->>'strategy_sha256'
 THEN RAISE EXCEPTION 'V3_SAME_SERIES_STALE_OR_UNSAFE_RUNTIME'; END IF;
 SELECT * INTO last_binding FROM v3_cas_audit.runtime_rebind_v1
  WHERE epoch_id=p_epoch AND outcome='COMMITTED' ORDER BY ordinal DESC LIMIT 1;
 IF attempt.outcome='COMMITTED' THEN
  IF last_binding.ordinal IS DISTINCT FROM attempt.ordinal
  THEN RAISE EXCEPTION 'V3_SAME_SERIES_ATTEMPT_SUPERSEDED_HOLD'; END IF;
 ELSIF FOUND THEN
  IF last_binding.series_id IS DISTINCT FROM t->>'series_id'
     OR last_binding.historical_cas_commit IS DISTINCT FROM e.paper_release_commit
     OR last_binding.transition->'next' IS DISTINCT FROM cloud_old
     OR (CASE WHEN t ? 'committed_predecessor' THEN last_binding.ordinal IS DISTINCT FROM linked.ordinal
              ELSE last_binding.release_packet_sha256 IS DISTINCT FROM t->>'previous_release_packet_sha256' END)
  THEN RAISE EXCEPTION 'V3_SAME_SERIES_CHAIN_HOLD'; END IF;
 ELSE
  IF t ? 'committed_predecessor' OR old_id->>'repo_sha' IS DISTINCT FROM e.paper_release_commit
  THEN RAISE EXCEPTION 'V3_SAME_SERIES_HISTORICAL_ANCHOR_HOLD'; END IF;
 END IF;
 IF attempt.ordinal IS NULL THEN
  SELECT coalesce(max(ordinal),0)+1 INTO seq FROM v3_cas_audit.runtime_rebind_v1 WHERE epoch_id=p_epoch;
  IF NOT resolve_attempt THEN
   new_cfg:=cfg||jsonb_build_object('release_repo_sha',new_id->>'repo_sha',
     'runtime_bundle_fingerprint_sha256',new_id->>'bundle_sha256',
     'strategy_fingerprint_sha256',new_id->>'strategy_sha256');
   UPDATE public.paper_series SET config=new_cfg
    WHERE status='active' AND series_id=t->>'series_id' AND config=cfg;
   GET DIAGNOSTICS affected=ROW_COUNT;
   IF affected<>1 THEN RAISE EXCEPTION 'V3_SAME_SERIES_CAS_HOLD'; END IF;
  END IF;
  INSERT INTO v3_cas_audit.runtime_rebind_v1(epoch_id,ordinal,series_id,historical_cas_commit,
   transition,transition_sha256,approval_sha256,stop_receipt_sha256,release_packet_sha256,outcome)
  VALUES(p_epoch,seq,t->>'series_id',e.paper_release_commit,t,p_transition_sha,p_approval_sha,p_stop_sha,p_packet_sha,
   CASE WHEN resolve_attempt THEN 'NOT_EXECUTED' ELSE 'COMMITTED' END)
  RETURNING * INTO attempt;
 END IF;
 RETURN jsonb_build_object('kind',CASE WHEN attempt.outcome='COMMITTED' THEN 'V3_SAME_SERIES_RUNTIME_REBIND_V1'
   ELSE 'V3_SAME_SERIES_REBIND_NOT_EXECUTED_V1' END,'epoch_id',p_epoch,
  'series_id',t->>'series_id','ordinal',attempt.ordinal,'transition_sha256',p_transition_sha,
  'approval_sha256',p_approval_sha,'stop_receipt_sha256',p_stop_sha,'release_packet_sha256',p_packet_sha,
  'previous',old_id,'next',new_id);
END $rebind$;
REVOKE ALL ON FUNCTION v3_cas_audit.rebind_paper_runtime_v1(text,text,text,text,text,text)
 FROM PUBLIC,anon,authenticated,service_role,v3_cas_audit_reader,v3_cas_audit_reader_actor,
 v3_cas_audit_writer,v3_cas_executor,v3_cas_executor_actor;

-- Patch only the exact installed reader predicate. All historical epoch,
-- actor, ACL, intent, fence and single-active-series checks remain intact.
DO $reader_patch$
DECLARE d text; prior text; migrated_anchor text; anchor text:=$a$     AND config->>'release_repo_sha'=e.paper_release_commit$a$;
 replacement text:=$b$     AND (
       (NOT EXISTS (SELECT 1 FROM v3_cas_audit.runtime_rebind_v1 x WHERE x.epoch_id=p_epoch_id AND x.outcome='COMMITTED')
        AND config->>'release_repo_sha'=e.paper_release_commit)
       OR EXISTS (
        SELECT 1 FROM (SELECT * FROM v3_cas_audit.runtime_rebind_v1 x
          WHERE x.epoch_id=p_epoch_id AND x.outcome='COMMITTED' ORDER BY ordinal DESC LIMIT 1) rb
        WHERE rb.series_id=paper_series.series_id AND rb.historical_cas_commit=e.paper_release_commit
          AND rb.transition->'next'->>'repo_sha'=paper_series.config->>'release_repo_sha'
          AND rb.transition->'next'->>'bundle_sha256'=paper_series.config->>'runtime_bundle_fingerprint_sha256'
          AND rb.transition->'next'->>'strategy_sha256'=paper_series.config->>'strategy_fingerprint_sha256'
       ))$b$;
 tail text:=$c$     ELSE '{}'::jsonb END;$c$;
 extra text:=$f$     ELSE '{}'::jsonb END
  || CASE WHEN witness_state='CAS_COMMITTED_EXACT_SUCCESSOR_SINGLE_ACTIVE' THEN coalesce((
     SELECT jsonb_build_object('same_series_runtime_transition',rb.transition,
       'runtime_transition_sha256',rb.transition_sha256,'runtime_transition_approval_sha256',rb.approval_sha256,
       'runtime_transition_stop_receipt_sha256',rb.stop_receipt_sha256,
       'runtime_transition_release_packet_sha256',rb.release_packet_sha256)
       FROM v3_cas_audit.runtime_rebind_v1 rb WHERE rb.epoch_id=p_epoch_id AND rb.outcome='COMMITTED'
       ORDER BY rb.ordinal DESC LIMIT 1),'{}'::jsonb) ELSE '{}'::jsonb END;$f$;
 resolution_anchor text:=$a$       ORDER BY rb.ordinal DESC LIMIT 1),'{}'::jsonb) ELSE '{}'::jsonb END;$a$;
 resolution_extra text:=$a$       ORDER BY rb.ordinal DESC LIMIT 1),'{}'::jsonb) ELSE '{}'::jsonb END
  || CASE WHEN witness_state='CAS_COMMITTED_EXACT_SUCCESSOR_SINGLE_ACTIVE' THEN coalesce((
     SELECT jsonb_build_object('rebind_resolution',jsonb_build_object(
       'outcome', r.outcome,'transition_sha256',r.transition_sha256,
       'approval_sha256',r.approval_sha256,'stop_receipt_sha256',r.stop_receipt_sha256,
       'release_packet_sha256',r.release_packet_sha256))
     FROM v3_cas_audit.runtime_rebind_v1 r
     WHERE r.epoch_id=p_epoch_id AND r.historical_cas_commit=e.paper_release_commit
       AND r.transition_sha256=current_setting('v3_same_series.read_transition_sha256',true)
       AND r.approval_sha256=current_setting('v3_same_series.read_approval_sha256',true)
       AND r.stop_receipt_sha256=current_setting('v3_same_series.read_stop_receipt_sha256',true)
       AND r.release_packet_sha256=current_setting('v3_same_series.read_release_packet_sha256',true)
       AND EXISTS (
        SELECT 1 FROM public.paper_series ps WHERE ps.status='active' AND ps.series_id=r.series_id
         AND ps.config->>'release_repo_sha'=r.transition->(CASE WHEN r.outcome='COMMITTED' THEN 'next' ELSE 'previous' END)->>'repo_sha'
         AND ps.config->>'runtime_bundle_fingerprint_sha256'=r.transition->(CASE WHEN r.outcome='COMMITTED' THEN 'next' ELSE 'previous' END)->>'bundle_sha256'
         AND ps.config->>'strategy_fingerprint_sha256'=r.transition->(CASE WHEN r.outcome='COMMITTED' THEN 'next' ELSE 'previous' END)->>'strategy_sha256'
       )
       AND (r.outcome='NOT_EXECUTED' OR NOT EXISTS (
        SELECT 1 FROM v3_cas_audit.runtime_rebind_v1 later
        WHERE later.epoch_id=r.epoch_id AND later.outcome='COMMITTED' AND later.ordinal>r.ordinal
       ))
   ),'{}'::jsonb) ELSE '{}'::jsonb END;$a$;
 attempt_state_extra text:=$a$
  || CASE WHEN current_setting('v3_same_series.read_attempt_state',true)='on' THEN (
   WITH inputs AS (
    SELECT current_setting('v3_same_series.read_transition_sha256',true) AS transition_pin,
           current_setting('v3_same_series.read_approval_sha256',true) AS approval_pin,
           current_setting('v3_same_series.read_stop_receipt_sha256',true) AS stop_pin,
           current_setting('v3_same_series.read_release_packet_sha256',true) AS packet_pin
   ), candidates AS (
    SELECT r.* FROM v3_cas_audit.runtime_rebind_v1 r CROSS JOIN inputs probe
     WHERE r.transition_sha256=probe.transition_pin OR r.approval_sha256=probe.approval_pin
        OR r.stop_receipt_sha256=probe.stop_pin
   ), audit AS (
    SELECT count(*) AS relevant,
           count(*) FILTER (WHERE c.epoch_id=p_epoch_id AND c.historical_cas_commit=e.paper_release_commit
            AND c.transition_sha256=probe.transition_pin AND c.approval_sha256=probe.approval_pin
            AND c.stop_receipt_sha256=probe.stop_pin AND c.release_packet_sha256=probe.packet_pin) AS exact
    FROM candidates c CROSS JOIN inputs probe
   )
   SELECT jsonb_build_object('rebind_attempt_state',CASE
    WHEN NOT coalesce(probe.transition_pin~'^[a-f0-9]{64}$' AND probe.approval_pin~'^[a-f0-9]{64}$'
                   AND probe.stop_pin~'^[a-f0-9]{64}$' AND probe.packet_pin~'^[a-f0-9]{64}$',false)
      THEN 'UNRESOLVED'
    WHEN NOT pg_try_advisory_xact_lock_shared(82314,4) OR counts.relevant>1 THEN 'UNRESOLVED'
    WHEN counts.exact=1 THEN 'EXACT_MATCH'
    WHEN counts.relevant=1 THEN 'BINDING_MISMATCH'
    WHEN witness_state='CAS_COMMITTED_EXACT_SUCCESSOR_SINGLE_ACTIVE' AND EXISTS (
     SELECT 1 FROM public.paper_series ps WHERE ps.status='active'
       AND ps.config->>'preinvoke_epoch_id'=p_epoch_id
       AND ps.config->>'release_repo_sha'=current_setting('v3_same_series.read_expected_repo_sha',true)
       AND ps.config->>'runtime_bundle_fingerprint_sha256'=current_setting('v3_same_series.read_expected_bundle_sha256',true)
       AND ps.config->>'strategy_fingerprint_sha256'=current_setting('v3_same_series.read_expected_strategy_sha256',true)
    ) THEN 'NO_ATTEMPT'
    ELSE 'UNRESOLVED' END)
   FROM inputs probe CROSS JOIN audit counts
  ) ELSE '{}'::jsonb END$a$;
 resolved_definition text;
 installed_definition text;
 expected_definition text;
 expected_reader_sha256 text;
 verify_only boolean:=current_setting('v3_same_series.reader_verify_only',true) IS NOT DISTINCT FROM 'on';
 migration_state text:=current_setting('v3_same_series.migrating_rebind',true);
BEGIN
 IF NOT pg_try_advisory_xact_lock(82314,4) THEN
  RAISE EXCEPTION 'V3_SAME_SERIES_READER_MIGRATION_LOCK_HOLD';
 END IF;
 d:=pg_get_functiondef(to_regprocedure('v3_cas_audit.read_paper_release_epoch_v1(text)'));
 installed_definition:=d;
 IF verify_only THEN
  IF encode(sha256(convert_to(installed_definition,'UTF8')),'hex') IS NOT DISTINCT FROM
     current_setting('v3_same_series.predecessor_reader_sha256',true) THEN
   expected_definition:=installed_definition;
  ELSE
   migration_state:='already';
  END IF;
 END IF;
 IF expected_definition IS NOT NULL THEN
  NULL;
 ELSIF migration_state IN ('on','already') THEN
  prior:=d;
  IF migration_state='already' THEN
   resolved_definition:=replace(d,attempt_state_extra,'');
   IF (length(resolved_definition)-length(replace(resolved_definition,resolution_extra,'')))/length(resolution_extra)<>1
   THEN RAISE EXCEPTION 'V3_SAME_SERIES_READER_RESOLUTION_ANCHOR_HOLD'; END IF;
   prior:=replace(resolved_definition,resolution_extra,resolution_anchor);
  END IF;
  FOREACH anchor IN ARRAY ARRAY[
   'x WHERE x.epoch_id=p_epoch_id)',
   'WHERE x.epoch_id=p_epoch_id ORDER BY ordinal',
   'rb WHERE rb.epoch_id=p_epoch_id'||chr(10)
  ] LOOP
   migrated_anchor:=replace(anchor,'=p_epoch_id',
    '=p_epoch_id AND '||CASE WHEN left(anchor,2)='rb' THEN 'rb' ELSE 'x' END||'.outcome=''COMMITTED''');
   IF migration_state='already' THEN
    IF (length(prior)-length(replace(prior,migrated_anchor,'')))/length(migrated_anchor)<>1
    THEN RAISE EXCEPTION 'V3_SAME_SERIES_READER_MIGRATION_ANCHOR_HOLD'; END IF;
    prior:=replace(prior,migrated_anchor,anchor);
   ELSE
    IF (length(d)-length(replace(d,anchor,'')))/length(anchor)<>1
    THEN RAISE EXCEPTION 'V3_SAME_SERIES_READER_MIGRATION_ANCHOR_HOLD'; END IF;
    d:=replace(d,anchor,migrated_anchor);
   END IF;
  END LOOP;
  IF migration_state='already' THEN
   -- An operation prepared after the earlier resolution migration
   -- pins that exact definition, while older plans pin its ancestor.
   IF encode(sha256(convert_to(resolved_definition,'UTF8')),'hex') IS DISTINCT FROM
      current_setting('v3_same_series.predecessor_reader_sha256',true)
      AND encode(sha256(convert_to(prior,'UTF8')),'hex') IS DISTINCT FROM
      current_setting('v3_same_series.predecessor_reader_sha256',true)
   THEN RAISE EXCEPTION 'V3_SAME_SERIES_READER_MIGRATION_BINDING_HOLD'; END IF;
   expected_definition:=replace(resolved_definition,resolution_extra,left(resolution_extra,-1)||attempt_state_extra||';');
   IF installed_definition IS DISTINCT FROM resolved_definition AND
      installed_definition IS DISTINCT FROM expected_definition THEN
    RAISE EXCEPTION 'V3_SAME_SERIES_READER_MIGRATION_SUCCESSOR_DRIFT_HOLD';
   END IF;
  END IF;
 ELSE
  IF (length(d)-length(replace(d,anchor,'')))/length(anchor)<>1
     OR (length(d)-length(replace(d,tail,'')))/length(tail)<>1
  THEN RAISE EXCEPTION 'V3_SAME_SERIES_READER_ANCHOR_HOLD'; END IF;
  d:=replace(replace(d,anchor,replacement),tail,extra);
 END IF;
 IF expected_definition IS NULL THEN
  IF (length(d)-length(replace(d,resolution_anchor,'')))/length(resolution_anchor)<>1
  THEN RAISE EXCEPTION 'V3_SAME_SERIES_READER_RESOLUTION_ANCHOR_HOLD'; END IF;
  expected_definition:=replace(d,resolution_anchor,left(resolution_extra,-1)||attempt_state_extra||';');
 END IF;
 expected_reader_sha256:=encode(sha256(convert_to(expected_definition,'UTF8')),'hex');
 IF installed_definition IS DISTINCT FROM expected_definition THEN
  IF verify_only THEN
   RAISE EXCEPTION 'V3_SAME_SERIES_READER_MIGRATION_HASH_HOLD';
  END IF;
  EXECUTE expected_definition;
 END IF;
 IF encode(sha256(convert_to(pg_get_functiondef(
       to_regprocedure('v3_cas_audit.read_paper_release_epoch_v1(text)')),'UTF8')),'hex')
    IS DISTINCT FROM expected_reader_sha256 THEN
  RAISE EXCEPTION 'V3_SAME_SERIES_READER_MIGRATION_HASH_HOLD';
 END IF;
 IF NOT EXISTS (SELECT 1 FROM pg_proc p
   WHERE p.oid=to_regprocedure('v3_cas_audit.read_paper_release_epoch_v1(text)')
     AND pg_get_userbyid(p.proowner)='postgres' AND p.prosecdef AND p.provolatile='s'
     AND p.proacl::text='{postgres=X/postgres,v3_cas_audit_reader=X/postgres}')
 THEN RAISE EXCEPTION 'V3_SAME_SERIES_READER_ACL_DRIFT'; END IF;
 IF EXISTS (SELECT 1 FROM pg_class c,LATERAL aclexplode(coalesce(c.relacl,acldefault('r',c.relowner))) a
   WHERE c.oid='v3_cas_audit.runtime_rebind_v1'::regclass AND a.grantee<>c.relowner)
    OR EXISTS (SELECT 1 FROM pg_proc p,LATERAL aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) a
   WHERE p.oid='v3_cas_audit.rebind_paper_runtime_v1(text,text,text,text,text,text)'::regprocedure
    AND a.grantee<>p.proowner)
 THEN RAISE EXCEPTION 'V3_SAME_SERIES_FOREIGN_PRIVILEGE_HOLD'; END IF;
END $reader_patch$;
COMMIT;
