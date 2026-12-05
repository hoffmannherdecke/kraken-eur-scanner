-- Only included by existing disposable PostgreSQL 17 architecture smoke.
-- Synthetic rows and pins are not Originalhost/Cloud release evidence.
-- The surrounding original CAS fixture owns the transaction and rollback.
\set ON_ERROR_STOP on
set local v3_same_series.scope='V3_PAPER_SAME_SERIES_INSTALL';
select set_config('v3_same_series.ci_original_reader_sha256',
 encode(sha256(convert_to(pg_get_functiondef(
  'v3_cas_audit.read_paper_release_epoch_v1(text)'::regprocedure),'UTF8')),'hex'),true) \gset
\i /v3_ci/v3_same_series_ci_unlocked.sql

-- Assert the original role boundary, not only the direct ACL text.
do $acl$
declare role_name text;
begin
 foreach role_name in array array['anon','authenticated','service_role',
   'v3_cas_audit_reader','v3_cas_audit_reader_actor','v3_cas_executor',
   'v3_cas_executor_actor','v3_cas_audit_writer','v3_cas_audit_writer_actor'] loop
  if has_table_privilege(role_name,'v3_cas_audit.runtime_rebind_v1','INSERT,UPDATE,DELETE,TRUNCATE')
     or has_function_privilege(role_name,
       'v3_cas_audit.rebind_paper_runtime_v1(text,text,text,text,text,text)','EXECUTE') then
   raise exception 'same-series foreign write authority: %',role_name;
  end if;
 end loop;
end $acl$;

-- Before any rebind, the independent reader must remain backward compatible.
set session authorization v3_cas_audit_reader_actor;
set role v3_cas_audit_reader;
do $before$
declare r jsonb;
begin
 r:=v3_cas_audit.read_paper_release_epoch_v1('V3CAS-AUDIT-aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa');
 if r->>'state' is distinct from 'CAS_COMMITTED_EXACT_SUCCESSOR_SINGLE_ACTIVE'
    or r->>'repo_sha' is distinct from repeat('d',40)
    or r ? 'same_series_runtime_transition' then
  raise exception 'historical reader compatibility drift';
 end if;
end $before$;
reset role;
set session authorization postgres;

set local v3_same_series.scope='V3_PAPER_SAME_SERIES_REBIND';
do $cas$
declare
 epoch constant text:='V3CAS-AUDIT-aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa';
 old_config jsonb; sid text; trans jsonb; old_id jsonb; next_id jsonb;
 raw text; digest text; r jsonb; before_epoch jsonb; caught boolean;
begin
 select series_id,config into strict sid,old_config from public.paper_series where status='active';
 select to_jsonb(e) into strict before_epoch from v3_cas_audit.epoch_v1 e where epoch_id=epoch;
 old_id:=jsonb_build_object('repo_sha',old_config->>'release_repo_sha',
  'bundle_sha256',old_config->>'runtime_bundle_fingerprint_sha256',
  'strategy_sha256',old_config->>'strategy_fingerprint_sha256','manifest_sha256',repeat('1',64));
 next_id:=jsonb_build_object('repo_sha',repeat('9',40),'bundle_sha256',repeat('8',64),
  'strategy_sha256',repeat('7',64),'manifest_sha256',repeat('2',64));
 trans:=jsonb_build_object('kind','V3_SAME_SERIES_RUNTIME_TRANSITION_V1','series_id',sid,
  'previous',old_id,'next',next_id,'previous_release_packet_sha256',repeat('3',64),
  'rollback_bundle_sha256',repeat('4',64));
 raw:=trans::text; digest:=encode(sha256(convert_to(raw,'UTF8')),'hex');

 -- A caller's invalid transition digest must not change active state.
 caught:=false;
 begin
  perform v3_cas_audit.rebind_paper_runtime_v1(epoch,raw,repeat('0',64),repeat('5',64),repeat('6',64),repeat('a',64));
 exception when others then
  if sqlerrm<>'V3_SAME_SERIES_AUTHORITY_OR_INPUT_HOLD' then raise; end if;
  caught:=true;
 end;
 if not caught or exists(select from v3_cas_audit.runtime_rebind_v1)
    or (select config from public.paper_series where series_id=sid) is distinct from old_config then
  raise exception 'incorrect transition digest was accepted';
 end if;

 -- Exact CAS, no second series, no historical epoch rewrite.
 r:=v3_cas_audit.rebind_paper_runtime_v1(epoch,raw,digest,repeat('5',64),repeat('6',64),repeat('a',64));
 if r->>'kind' is distinct from 'V3_SAME_SERIES_RUNTIME_REBIND_V1'
    or r->'next' is distinct from next_id or (r->>'ordinal')::int<>1
    or (select count(*) from public.paper_series where status='active')<>1
    or (select config from public.paper_series where series_id=sid) is distinct from
      old_config||jsonb_build_object('release_repo_sha',repeat('9',40),
       'runtime_bundle_fingerprint_sha256',repeat('8',64),'strategy_fingerprint_sha256',repeat('7',64))
    or (select to_jsonb(e) from v3_cas_audit.epoch_v1 e where epoch_id=epoch) is distinct from before_epoch
    or (select count(*) from v3_cas_audit.runtime_rebind_v1)<>1 then
  raise exception 'same-series exact CAS or historic preservation failed';
 end if;
 -- Neither stale previous identity nor repeated dispatch may be accepted.
 caught:=false;
 begin
  perform v3_cas_audit.rebind_paper_runtime_v1(epoch,raw,digest,repeat('b',64),repeat('c',64),repeat('d',64));
 exception when others then
  if sqlerrm<>'V3_SAME_SERIES_ATTEMPT_BINDING_HOLD' then raise; end if;
  caught:=true;
 end;
 if not caught or (select count(*) from v3_cas_audit.runtime_rebind_v1)<>1 then
  raise exception 'stale predecessor CAS accepted';
 end if;
 if (select followup->>'horizon6h' from public.paper_candidate_outcomes where candidate_id='preserve-old-wait')<>'PENDING'
    or (select status from public.paper_trade_results where candidate_id='preserve-old-open-trade')<>'OPEN' then
  raise exception 'historical positions or followup changed';
 end if;
end $cas$;

set session authorization v3_cas_audit_reader_actor;
set role v3_cas_audit_reader;
do $after$
declare r jsonb;
begin
 r:=v3_cas_audit.read_paper_release_epoch_v1('V3CAS-AUDIT-aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa');
 if r->>'state' is distinct from 'CAS_COMMITTED_EXACT_SUCCESSOR_SINGLE_ACTIVE'
    or r->>'release_commit' is distinct from repeat('d',40)
    or r->>'repo_sha' is distinct from repeat('9',40)
    or r->'same_series_runtime_transition'->'next'->>'bundle_sha256' is distinct from repeat('8',64)
    or r->>'runtime_transition_approval_sha256' is distinct from repeat('5',64)
    or r->>'runtime_transition_stop_receipt_sha256' is distinct from repeat('6',64)
    or r->>'runtime_transition_release_packet_sha256' is distinct from repeat('a',64)
    or coalesce(r->>'runtime_transition_sha256','') !~ '^[a-f0-9]{64}$' then
  raise exception 'independent same-series witness mismatch';
 end if;
end $after$;
reset role;
set session authorization postgres;

-- Rewriting only the service-role-writable runtime config cannot forge the
-- protected reader witness, including a return to the historical CAS commit.
savepoint rebind_drift;
update public.paper_series set config=config||jsonb_build_object('release_repo_sha',repeat('d',40)) where status='active';
set session authorization v3_cas_audit_reader_actor;
set role v3_cas_audit_reader;
do $drift$
begin
 perform v3_cas_audit.read_paper_release_epoch_v1('V3CAS-AUDIT-aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa');
 raise exception 'same-series config drift was signed';
exception when others then
 if sqlerrm<>'V3_PAPER_FOLLOWUP_POSTCAS_SUCCESSOR_HOLD' then raise; end if;
end $drift$;
reset role;
set session authorization postgres;
rollback to rebind_drift;
\echo V3_SAME_SERIES_PG17_ATOMIC_REBIND_READER_ACL_AND_DRIFT_PASS

-- Resolve both a lost successful return and a never-executed attempt.
-- An attempted late dispatch of the terminal record must leave runtime unchanged.
do $resolve$
declare committed v3_cas_audit.runtime_rebind_v1%rowtype;
        original_config jsonb; candidate jsonb; raw text; digest text; r jsonb;
begin
 select * into strict committed from v3_cas_audit.runtime_rebind_v1;
 select config into strict original_config from public.paper_series where status='active';
 perform set_config('v3_same_series.scope','V3_PAPER_SAME_SERIES_REBIND_RESOLVE',true);
 r:=v3_cas_audit.rebind_paper_runtime_v1(committed.epoch_id,committed.transition::text,
   committed.transition_sha256,committed.approval_sha256,committed.stop_receipt_sha256,committed.release_packet_sha256);
 if r->>'kind' is distinct from 'V3_SAME_SERIES_RUNTIME_REBIND_V1'
    or r->>'transition_sha256' is distinct from committed.transition_sha256
    or (select count(*) from v3_cas_audit.runtime_rebind_v1)<>1 then
  raise exception 'committed attempt was not resolved without replay';
 end if;

 candidate:=committed.transition||jsonb_build_object(
   'previous',committed.transition->'next',
   'next',(committed.transition->'next')||jsonb_build_object('repo_sha',repeat('1',40)),
   'previous_release_packet_sha256',committed.release_packet_sha256);
 raw:=candidate::text;
 digest:=encode(sha256(convert_to(raw,'UTF8')),'hex');
 r:=v3_cas_audit.rebind_paper_runtime_v1(committed.epoch_id,raw,digest,repeat('b',64),repeat('c',64),repeat('e',64));
 if r->>'kind' is distinct from 'V3_SAME_SERIES_REBIND_NOT_EXECUTED_V1'
    or not exists(select from v3_cas_audit.runtime_rebind_v1 where transition_sha256=digest and outcome='NOT_EXECUTED') then
  raise exception 'non-execution was not made terminal';
 end if;
 perform set_config('v3_same_series.scope','V3_PAPER_SAME_SERIES_REBIND',true);
 begin
  perform v3_cas_audit.rebind_paper_runtime_v1(committed.epoch_id,raw,digest,repeat('b',64),repeat('c',64),repeat('e',64));
  raise exception 'late Rebind was accepted';
 exception when others then
  if sqlerrm<>'V3_SAME_SERIES_ATTEMPT_CLOSED_HOLD' then raise; end if;
 end;
 if (select config from public.paper_series where status='active') is distinct from original_config
    or (select to_jsonb(x) from v3_cas_audit.runtime_rebind_v1 x where x.transition_sha256=committed.transition_sha256)
       is distinct from to_jsonb(committed) then
  raise exception 'resolution changed the runtime or the committed audit row';
 end if;
 perform set_config('v3_same_series.read_transition_sha256',digest,true);
 perform set_config('v3_same_series.read_approval_sha256',repeat('b',64),true);
 perform set_config('v3_same_series.read_stop_receipt_sha256',repeat('c',64),true);
 perform set_config('v3_same_series.read_release_packet_sha256',repeat('e',64),true);
end $resolve$;

set session authorization v3_cas_audit_reader_actor;
set role v3_cas_audit_reader;
do $resolved_reader$
declare r jsonb;
begin
 r:=v3_cas_audit.read_paper_release_epoch_v1('V3CAS-AUDIT-aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa');
 if r->>'repo_sha' is distinct from repeat('9',40)
    or r->'rebind_resolution'->>'outcome' is distinct from 'NOT_EXECUTED' then
  raise exception 'independent Reader did not correlate terminal non-execution';
 end if;
 perform set_config('v3_same_series.read_stop_receipt_sha256',repeat('0',64),true);
 r:=v3_cas_audit.read_paper_release_epoch_v1('V3CAS-AUDIT-aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa');
 if r ? 'rebind_resolution' then raise exception 'Reader exposed mismatched resolution'; end if;
 perform set_config('v3_same_series.read_attempt_state','on',true);
 perform set_config('v3_same_series.read_expected_repo_sha',repeat('9',40),true);
 perform set_config('v3_same_series.read_expected_bundle_sha256',repeat('8',64),true);
 perform set_config('v3_same_series.read_expected_strategy_sha256',repeat('7',64),true);
 r:=v3_cas_audit.read_paper_release_epoch_v1('V3CAS-AUDIT-aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa');
 if r->>'rebind_attempt_state' is distinct from 'BINDING_MISMATCH' then
  raise exception 'Reader did not classify mismatched STOP';
 end if;
 perform set_config('v3_same_series.read_stop_receipt_sha256',repeat('c',64),true);
 r:=v3_cas_audit.read_paper_release_epoch_v1('V3CAS-AUDIT-aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa');
 if r->>'rebind_attempt_state' is distinct from 'EXACT_MATCH' then
  raise exception 'Reader did not classify the terminal exact attempt';
 end if;
 perform set_config('v3_same_series.read_transition_sha256',repeat('f',64),true);
 perform set_config('v3_same_series.read_approval_sha256',repeat('f',64),true);
 perform set_config('v3_same_series.read_stop_receipt_sha256',repeat('f',64),true);
 perform set_config('v3_same_series.read_release_packet_sha256',repeat('f',64),true);
 r:=v3_cas_audit.read_paper_release_epoch_v1('V3CAS-AUDIT-aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa');
 if r->>'rebind_attempt_state' is distinct from 'NO_ATTEMPT' then
  raise exception 'Reader did not classify the fresh attempt';
 end if;
 perform set_config('v3_same_series.read_expected_repo_sha',repeat('0',40),true);
 r:=v3_cas_audit.read_paper_release_epoch_v1('V3CAS-AUDIT-aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa');
 if r->>'rebind_attempt_state' is distinct from 'UNRESOLVED' then
  raise exception 'Reader accepted absent attempt with incorrect active predecessor';
 end if;
end $resolved_reader$;
reset role;
set session authorization postgres;
\echo V3_SAME_SERIES_PG17_RESOLUTION_AND_LATE_DISPATCH_PASS

-- A fresh successor may advance the same predecessor after a terminal
-- non-execution. Both the old approval and the old STOP receipt are consumed.
savepoint forward_after_resolution;
do $forward$
declare closed v3_cas_audit.runtime_rebind_v1%rowtype;
        active_before jsonb; candidate jsonb; raw text; digest text; r jsonb;
        new_approval text:=repeat('2',64); new_stop text:=repeat('3',64);
        new_packet text:=repeat('4',64);
begin
 select * into strict closed from v3_cas_audit.runtime_rebind_v1 where outcome='NOT_EXECUTED';
 select config into strict active_before from public.paper_series where status='active';
 candidate:=jsonb_set(closed.transition,'{next,repo_sha}',to_jsonb(repeat('5',40)));
 raw:=candidate::text;
 digest:=encode(sha256(convert_to(raw,'UTF8')),'hex');
 perform set_config('v3_same_series.scope','V3_PAPER_SAME_SERIES_REBIND',true);
 begin
  perform v3_cas_audit.rebind_paper_runtime_v1(closed.epoch_id,raw,digest,
    closed.approval_sha256,new_stop,new_packet);
  raise exception 'old approval accepted for new successor';
 exception when others then
  if sqlerrm<>'V3_SAME_SERIES_ATTEMPT_BINDING_HOLD' then raise; end if;
 end;
 begin
  perform v3_cas_audit.rebind_paper_runtime_v1(closed.epoch_id,raw,digest,
    new_approval,closed.stop_receipt_sha256,new_packet);
  raise exception 'old STOP receipt accepted for new successor';
 exception when others then
  if sqlerrm<>'V3_SAME_SERIES_ATTEMPT_BINDING_HOLD' then raise; end if;
 end;
 if (select config from public.paper_series where status='active') is distinct from active_before
    or exists(select from v3_cas_audit.runtime_rebind_v1 where transition_sha256=digest) then
  raise exception 'rejected bindings changed runtime or appended an audit row';
 end if;
 r:=v3_cas_audit.rebind_paper_runtime_v1(closed.epoch_id,raw,digest,new_approval,new_stop,new_packet);
 if r->>'kind' is distinct from 'V3_SAME_SERIES_RUNTIME_REBIND_V1'
    or r->>'transition_sha256' is distinct from digest
    or r->>'approval_sha256' is distinct from new_approval
    or r->>'stop_receipt_sha256' is distinct from new_stop
    or r->>'release_packet_sha256' is distinct from new_packet
    or (select config->>'release_repo_sha' from public.paper_series where status='active')
      is distinct from repeat('5',40) then
  raise exception 'fresh successor did not commit with its own bindings';
 end if;
 begin
  perform v3_cas_audit.rebind_paper_runtime_v1(closed.epoch_id,closed.transition::text,
    closed.transition_sha256,closed.approval_sha256,closed.stop_receipt_sha256,closed.release_packet_sha256);
  raise exception 'closed Rebind was accepted after forward recovery';
 exception when others then
  if sqlerrm<>'V3_SAME_SERIES_ATTEMPT_CLOSED_HOLD' then raise; end if;
 end;
 if (select to_jsonb(x) from v3_cas_audit.runtime_rebind_v1 x where x.transition_sha256=closed.transition_sha256)
    is distinct from to_jsonb(closed) then
  raise exception 'forward recovery altered the closed attempt';
 end if;
end $forward$;
rollback to forward_after_resolution;
\echo V3_SAME_SERIES_PG17_FORWARD_AFTER_TERMINAL_RESOLUTION_PASS

-- A never-prepared committed successor may be corrected with a fresh
-- signed transition while the original physical STOP remains immutable.
savepoint committed_package_correction;
do $correction$
declare prior v3_cas_audit.runtime_rebind_v1%rowtype;
        active_before jsonb; candidate jsonb; link jsonb; raw text; digest text; r jsonb;
begin
 select * into strict prior from v3_cas_audit.runtime_rebind_v1 where outcome='COMMITTED';
 select config into strict active_before from public.paper_series where status='active';
 link:=jsonb_build_object('transition_sha256',prior.transition_sha256,'approval_sha256',prior.approval_sha256,
  'stop_receipt_sha256',prior.stop_receipt_sha256,'release_packet_sha256',prior.release_packet_sha256,
  'identity',prior.transition->'next');
 candidate:=jsonb_set(prior.transition,'{next,repo_sha}',to_jsonb(repeat('1',40)))
  ||jsonb_build_object('committed_predecessor',link);
 perform set_config('v3_same_series.scope','V3_PAPER_SAME_SERIES_REBIND',true);
 raw:=jsonb_set(candidate,'{committed_predecessor,release_packet_sha256}',to_jsonb(repeat('0',64)))::text;
 digest:=encode(sha256(convert_to(raw,'UTF8')),'hex');
 begin
  perform v3_cas_audit.rebind_paper_runtime_v1(prior.epoch_id,raw,digest,repeat('e',64),repeat('f',64),repeat('6',64));
  raise exception 'incorrect committed predecessor accepted';
 exception when others then
  if sqlerrm<>'V3_SAME_SERIES_CORRECTION_LINK_HOLD' then raise; end if;
 end;
 raw:=candidate::text; digest:=encode(sha256(convert_to(raw,'UTF8')),'hex');
 r:=v3_cas_audit.rebind_paper_runtime_v1(prior.epoch_id,raw,digest,repeat('e',64),repeat('f',64),repeat('6',64));
 if r->>'kind' is distinct from 'V3_SAME_SERIES_RUNTIME_REBIND_V1'
    or r->'previous' is distinct from prior.transition->'previous'
    or (select config from public.paper_series where status='active') is distinct from
      active_before||jsonb_build_object('release_repo_sha',repeat('1',40))
    or (select to_jsonb(x) from v3_cas_audit.runtime_rebind_v1 x where x.transition_sha256=prior.transition_sha256)
       is distinct from to_jsonb(prior) then
  raise exception 'corrective CAS altered original evidence or wrong binding';
 end if;
end $correction$;
rollback to committed_package_correction;
\echo V3_SAME_SERIES_PG17_COMMITTED_PACKAGE_CORRECTION_PASS
