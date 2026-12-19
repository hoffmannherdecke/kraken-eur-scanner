import test from 'node:test';
import assert from 'node:assert/strict';
import { appJournalWindow } from './app-journal-window-reader.mjs';
const at='2026-12-19T19:44:07.724Z', since='2026-12-18T19:44:07.724Z';
const phases=new Set(['P4_VALIDATION','WAIT_RECHECK','WAIT_EXPIRY','WAIT_WATCH','PAPER_FILL','PAPER_EXIT']);
const row=(i)=>({event_id:'e'+i,candidate_id:'c'+Math.floor(i/2),pair:'TEST/EUR',
  phase:i%2?'PAPER_FILL':'P4_VALIDATION',result:i%2?'PAPER_FILLED':'REJECT',
  source_known_at:at,received_at:new Date(Date.parse(at)-i*1000).toISOString(),
  p4_reason_codes:i%2?['REASON',null]:null});
const fixture=async (n,serverLimit=1000,mutate=(r)=>r)=>{
 const rows=Array.from({length:n},(_,i)=>row(i)); const calls=[];
 const read=async (table,params,count)=>{
  assert.equal(table,'v3_paper_event_receipts');
  assert.equal(params.received_at,'lte.'+at);
  const offset=Number(params.offset??0); calls.push({offset,count});
  const page=rows.slice(offset,offset+serverLimit);
  return {rows:mutate(page,offset),total:n};
 };
 return {result:await appJournalWindow(read,'PAPER-V3-FIXTURE',at,since,phases),calls};
};
test('real incident volume 6067: exact full coverage, 7 reads, no 503 cap',async()=>{
 const {result,calls}=await fixture(6067);
 assert.equal(result.events_count,6067); assert.equal(result.candidate_count,3034);
 assert.equal(result.fill_count,3033); assert.equal(result.exit_count,0);
 assert.equal(result.latest_receipt,at); assert.equal(result.decisions.length,30);
 assert.deepEqual(result.decisions[0].reasons,['REASON']); assert.equal(calls.length,7);
});
test('larger window and API page clamp are complete',async()=>{
 const {result,calls}=await fixture(12001,500);
 assert.equal(result.events_count,12001); assert.equal(result.candidate_count,6001);
 assert.equal(calls.length,25);
});
test('empty journal is a valid zero',async()=>{
 const {result,calls}=await fixture(0);
 assert.equal(result.events_count,0); assert.equal(result.latest_receipt,null);
 assert.deepEqual(result.decisions,[]); assert.equal(calls.length,1);
});
test('duplicate IDs fail closed',async()=>{
 await assert.rejects(fixture(1001,1000,(rows,offset)=>offset?[row(0)]:rows),/Inconsistent/);
});
test('missing page fails closed',async()=>{
 await assert.rejects(fixture(1001,1000,(rows,offset)=>offset?[]:rows),/Incomplete/);
});
test('overshoot of exact initial count fails closed',async()=>{
 await assert.rejects(fixture(1,1000,rows=>[...rows,row(1)]),/Inconsistent/);
});
test('late reason is preserved and latest receipt uses received time',async()=>{
 const {result}=await fixture(1002,1000,(rows,offset)=>rows.map(e=>e.event_id==='e1001'?{...e,candidate_id:'c0',p4_reason_codes:['LATE'],received_at:'2026-12-19T19:44:06.724Z'}:e.event_id==='e1'?{...e,p4_reason_codes:null}:e));
 assert.deepEqual(result.decisions[0].reasons,['LATE']); assert.equal(result.latest_receipt,at);
});
