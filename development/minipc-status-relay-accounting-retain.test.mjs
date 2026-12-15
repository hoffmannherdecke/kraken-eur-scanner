import {test} from 'node:test';
import assert from 'node:assert/strict';
import {preserveConfirmedAccounting as retain} from './minipc-status-relay-accounting-retain.mjs';
const sid='PAPER-V3-20000101T000000Z',gap='ACCOUNTING_PROJECT_REPORT_AFTER_HEARTBEAT',at='2000-01-01T00:03:00Z',previousAt='2000-01-01T00:01:00Z';
const binding=t=>({series_id:sid,runtime_scope:'V3_PAPER_RUNTIME_UNTIL_REVOKED',release_repo_sha:'a'.repeat(40),runtime_bundle_sha256:'b'.repeat(64),strategy_sha256:'c'.repeat(64),host_report_only:true,observed_at_utc:t});
const snapshot={verified:true,source:'LOCAL_ORIGINAL_JOURNAL',series_id:sid,observed_at:'2000-01-01T00:00:30Z',accounting:{kind:'V3_PAPER_POSITION_ACCOUNTING_V1',complete:true,paper_only:true,real_money_actions:false,cloud_trade_ack_complete:true,cloud_inventory_verified:false,positions:{}}};
const payload=(t,check,e)=>({checks:{v3_paper_single_writer:{ok:true},v3_paper_accounting_projection:{detail:check}},paper_successor_observation:binding(t),paper_position_accounting:e});
const prev=()=>({status:'HEALTHY',observed_at:previousAt,payload:payload(previousAt,'ACCOUNTING_VERIFIED',structuredClone(snapshot))});
const current=()=>payload(at,gap,null);
test('carry original bytes only in known gap, not new timestamps or diagnostic',()=>{const p=prev(),c=current(),r=retain('MINI-PC','HEALTHY',c,at,p);assert.deepEqual(r.paper_position_accounting,snapshot);assert.equal(r.checks.v3_paper_accounting_projection.detail,gap);assert.equal(c.paper_position_accounting,null);assert.equal(r.paper_position_accounting.observed_at,snapshot.observed_at);});
test('new valid data always replaces history; reject other diagnostic, changed series/runtime, bad proof and unhealthy host',()=>{
 for(const patch of [c=>c.paper_position_accounting={fresh:true},c=>c.checks.v3_paper_accounting_projection.detail='ACCOUNTING_PROJECT_REPORT_CONFLICTS',c=>c.paper_successor_observation.series_id='PAPER-V3-20000102T000000Z',c=>c.paper_successor_observation.release_repo_sha='d'.repeat(40),c=>c.checks.v3_paper_single_writer.ok=false]){const c=current();patch(c);assert.equal(retain('MINI-PC','HEALTHY',c,at,prev()),c);}
 const p=prev(),c=current();p.payload.paper_position_accounting.accounting.complete=false;assert.equal(retain('MINI-PC','HEALTHY',c,at,p),c);assert.equal(retain('MINI-PC','WARNING',c,at,prev()),c);
});
test('repeated gaps have hard bound from the actual original observation',()=>{let p=prev(),c=current();const r=retain('MINI-PC','HEALTHY',c,at,p);p={status:'HEALTHY',observed_at:at,payload:r};c=payload('2000-01-01T00:09:00Z',gap,null);assert.deepEqual(retain('MINI-PC','HEALTHY',c,'2000-01-01T00:09:00Z',p).paper_position_accounting,snapshot);c=payload('2000-01-01T00:09:01Z',gap,null);assert.equal(retain('MINI-PC','HEALTHY',c,'2000-01-01T00:09:01Z',p),c);});
