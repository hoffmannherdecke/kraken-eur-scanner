-- Source only. Existing signed originalhost release operator must verify
-- the exact package, personal CMS, independent dry-run packet and STOP
-- receipt before unlocking this template. Never execute in the SQL editor.
BEGIN;
SET LOCAL lock_timeout='5s';
SET LOCAL statement_timeout='30s';
DO $install$
BEGIN
 IF session_user<>'postgres' OR current_user<>'postgres'
    OR current_setting('v3_same_series.scope',true) IS DISTINCT FROM 'V3_PAPER_SAME_SERIES_INSTALL'
    OR NOT pg_try_advisory_xact_lock(82314,4) THEN
  RAISE EXCEPTION 'V3_SAME_SERIES_INSTALL_HOLD';
 END IF;
 RAISE EXCEPTION 'V3_SAME_SERIES_SOURCE_INACTIVE_SIGNED_OPERATOR_REQUIRED';
 IF NOT EXISTS (
   SELECT 1 FROM pg_proc p
   WHERE p.oid=to_regprocedure('v3_cas_audit.read_paper_release_epoch_v1(text)')
     AND pg_get_userbyid(p.proowner)='postgres' AND p.prosecdef AND p.provolatile='s'
     AND p.proacl::text='{postgres=X/postgres,v3_cas_audit_reader=X/postgres}'
     AND encode(sha256(convert_to(pg_get_functiondef(p.oid),'UTF8')),'hex')=
         'ffb6c5611e2d0c4284854371e9355f9737fd4efd6c24d8589bc4c6a01152f784'
 ) THEN RAISE EXCEPTION 'V3_SAME_SERIES_ORIGINAL_READER_DRIFT'; END IF;
END $install$;

-- Historical epoch rows are never updated. Store only new approved transitions
-- inside the existing private audit schema, not the service_role-writable config.
CREATE TABLE v3_cas_audit.runtime_rebind_v1 (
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
 PRIMARY KEY(epoch_id,ordinal)
);
ALTER TABLE v3_cas_audit.runtime_rebind_v1 ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON v3_cas_audit.runtime_rebind_v1 FROM PUBLIC,anon,authenticated,service_role,
 v3_cas_audit_reader,v3_cas_audit_reader_actor,v3_cas_audit_writer,v3_cas_executor,v3_cas_executor_actor;

CREATE FUNCTION v3_cas_audit.rebind_paper_runtime_v1(
 p_epoch text,p_transition_text text,p_transition_sha text,p_approval_sha text,
 p_stop_sha text,p_packet_sha text
) RETURNS jsonb LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog AS $rebind$
DECLARE t jsonb; old_id jsonb; new_id jsonb; cfg jsonb; new_cfg jsonb;
 e record; last_binding v3_cas_audit.runtime_rebind_v1%ROWTYPE;
 seq bigint; affected integer; k text;
BEGIN
 -- Only the existing local signed operator may dispatch under the existing
 -- postgres identity. A supplied hash or custom GUC is not a CMS verification.
 IF session_user<>'postgres' OR current_user<>'postgres'
    OR current_setting('v3_same_series.scope',true) IS DISTINCT FROM 'V3_PAPER_SAME_SERIES_REBIND'
    OR NOT pg_try_advisory_xact_lock(82314,4)
    OR p_epoch IS NULL OR p_epoch !~ '^V3CAS-AUDIT-[a-f0-9]{32}$'
    OR p_transition_text IS NULL OR octet_length(p_transition_text)>16384
    OR p_transition_sha IS NULL OR p_approval_sha IS NULL OR p_stop_sha IS NULL OR p_packet_sha IS NULL
    OR p_transition_sha !~ '^[a-f0-9]{64}$' OR p_approval_sha !~ '^[a-f0-9]{64}$'
    OR p_stop_sha !~ '^[a-f0-9]{64}$' OR p_packet_sha !~ '^[a-f0-9]{64}$'
    OR encode(sha256(convert_to(p_transition_text,'UTF8')),'hex') IS DISTINCT FROM p_transition_sha
 THEN RAISE EXCEPTION 'V3_SAME_SERIES_AUTHORITY_OR_INPUT_HOLD'; END IF;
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
    OR cfg->>'release_repo_sha' IS DISTINCT FROM old_id->>'repo_sha'
    OR cfg->>'runtime_bundle_fingerprint_sha256' IS DISTINCT FROM old_id->>'bundle_sha256'
    OR cfg->>'strategy_fingerprint_sha256' IS DISTINCT FROM old_id->>'strategy_sha256'
 THEN RAISE EXCEPTION 'V3_SAME_SERIES_STALE_OR_UNSAFE_RUNTIME'; END IF;
 SELECT * INTO last_binding FROM v3_cas_audit.runtime_rebind_v1
  WHERE epoch_id=p_epoch ORDER BY ordinal DESC LIMIT 1;
 IF FOUND THEN
  IF last_binding.series_id IS DISTINCT FROM t->>'series_id'
     OR last_binding.historical_cas_commit IS DISTINCT FROM e.paper_release_commit
     OR last_binding.transition->'next' IS DISTINCT FROM old_id
     OR last_binding.release_packet_sha256 IS DISTINCT FROM t->>'previous_release_packet_sha256'
  THEN RAISE EXCEPTION 'V3_SAME_SERIES_CHAIN_HOLD'; END IF;
  seq:=last_binding.ordinal+1;
 ELSE
  IF old_id->>'repo_sha' IS DISTINCT FROM e.paper_release_commit
  THEN RAISE EXCEPTION 'V3_SAME_SERIES_HISTORICAL_ANCHOR_HOLD'; END IF;
  seq:=1;
 END IF;
 new_cfg:=cfg||jsonb_build_object('release_repo_sha',new_id->>'repo_sha',
   'runtime_bundle_fingerprint_sha256',new_id->>'bundle_sha256',
   'strategy_fingerprint_sha256',new_id->>'strategy_sha256');
 UPDATE public.paper_series SET config=new_cfg
  WHERE status='active' AND series_id=t->>'series_id' AND config=cfg;
 GET DIAGNOSTICS affected=ROW_COUNT;
 IF affected<>1 THEN RAISE EXCEPTION 'V3_SAME_SERIES_CAS_HOLD'; END IF;
 INSERT INTO v3_cas_audit.runtime_rebind_v1(epoch_id,ordinal,series_id,historical_cas_commit,
  transition,transition_sha256,approval_sha256,stop_receipt_sha256,release_packet_sha256)
 VALUES(p_epoch,seq,t->>'series_id',e.paper_release_commit,t,p_transition_sha,p_approval_sha,p_stop_sha,p_packet_sha);
 RETURN jsonb_build_object('kind','V3_SAME_SERIES_RUNTIME_REBIND_V1','epoch_id',p_epoch,
  'series_id',t->>'series_id','ordinal',seq,'transition_sha256',p_transition_sha,
  'approval_sha256',p_approval_sha,'stop_receipt_sha256',p_stop_sha,'release_packet_sha256',p_packet_sha,
  'previous',old_id,'next',new_id);
END $rebind$;
REVOKE ALL ON FUNCTION v3_cas_audit.rebind_paper_runtime_v1(text,text,text,text,text,text)
 FROM PUBLIC,anon,authenticated,service_role,v3_cas_audit_reader,v3_cas_audit_reader_actor,
 v3_cas_audit_writer,v3_cas_executor,v3_cas_executor_actor;

-- Patch only the exact installed reader predicate. All historical epoch,
-- actor, ACL, intent, fence and single-active-series checks remain intact.
DO $reader_patch$
DECLARE d text; anchor text:=$a$     AND config->>'release_repo_sha'=e.paper_release_commit$a$;
 replacement text:=$b$     AND (
       (NOT EXISTS (SELECT 1 FROM v3_cas_audit.runtime_rebind_v1 x WHERE x.epoch_id=p_epoch_id)
        AND config->>'release_repo_sha'=e.paper_release_commit)
       OR EXISTS (
        SELECT 1 FROM (SELECT * FROM v3_cas_audit.runtime_rebind_v1 x
          WHERE x.epoch_id=p_epoch_id ORDER BY ordinal DESC LIMIT 1) rb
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
       FROM v3_cas_audit.runtime_rebind_v1 rb WHERE rb.epoch_id=p_epoch_id
       ORDER BY rb.ordinal DESC LIMIT 1),'{}'::jsonb) ELSE '{}'::jsonb END;$f$;
BEGIN
 d:=pg_get_functiondef(to_regprocedure('v3_cas_audit.read_paper_release_epoch_v1(text)'));
 IF (length(d)-length(replace(d,anchor,'')))/length(anchor)<>1
    OR (length(d)-length(replace(d,tail,'')))/length(tail)<>1
 THEN RAISE EXCEPTION 'V3_SAME_SERIES_READER_ANCHOR_HOLD'; END IF;
 EXECUTE replace(replace(d,anchor,replacement),tail,extra);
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
