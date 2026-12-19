import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {runInNewContext} from 'node:vm';
import {appJournalSummary,unavailableJournal} from './app-journal-summary.mjs';
const at='2026-12-19T19:55:30.000Z',sid='PAPER-V3-TEST';
const decision=i=>({candidate_id:'C'+i,pair:'BTC/EUR',phase:'P4_VALIDATION',result:'WAIT',source_known_at:at,received_at:at,reasons:['RULE']});
const large={events_count:6032,candidate_count:1467,fill_count:11,exit_count:11,latest_receipt:at,decisions:Array.from({length:30},(_,i)=>decision(i))};
const read=(v,status=200)=>appJournalSummary(sid,at,async(url,opts)=>{
 assert.equal(url.pathname,'/rest/v1/rpc/krypto_app_journal_summary_v1');
 assert.equal(url.searchParams.get('p_series_id'),sid);
 assert.equal(url.searchParams.get('p_at'),at);
 assert.equal(opts.method,'GET');assert.equal(opts.headers.Authorization,'Bearer test-only');
 return new Response(JSON.stringify(v),{status});
},'https://example.invalid','test-only');
test('large journal: one exact projection, no receipt volume cap',async()=>{
 assert.deepEqual(await read(large),large);
 assert.deepEqual(await read({...large,events_count:1_000_000}),{...large,events_count:1_000_000});
});
test('empty journal is a confirmed zero',async()=>{
 const zero={events_count:0,candidate_count:0,fill_count:0,exit_count:0,latest_receipt:null,decisions:[]};
 assert.deepEqual(await read(zero),zero);
});
test('reject invalid or incomplete summaries, never silently fabricate zero',async()=>{
 for(const bad of [{...large,events_count:null},{...large,candidate_count:6033},{...large,fill_count:6032},{...large,latest_receipt:null},{...large,decisions:[decision(1),decision(1)]},{...large,decisions:[...large.decisions,decision(31)]},{...large,decisions:[{...decision(1),reasons:[1]}]}])await assert.rejects(read(bad));
 await assert.rejects(read(null,503));
 assert.deepEqual(unavailableJournal(),{journal_status:'UNAVAILABLE',events_count:null,candidate_count:null,fill_count:null,exit_count:null,latest_receipt:null,decisions:[]});
});
const ui=readFileSync(new URL('../ui.js',import.meta.url),'utf8');
const normalize=runInNewContext(ui.slice(ui.indexOf('function normalize('),ui.indexOf("document.querySelectorAll('nav button')",ui.indexOf('function normalize(')))+';normalize');
const snapshot={read_at:at,hosts:[],series:[{series_id:sid,status:'active'}]};
test('app accepts exact counts or explicit partial journal, not unmarked nulls',()=>{
 assert.equal(normalize({...snapshot,...large}).events_count,6032);
 assert.equal(normalize({...snapshot,...unavailableJournal()}).journal_status,'UNAVAILABLE');
 assert.throws(()=>normalize({...snapshot,...unavailableJournal(),journal_status:undefined}));
 assert.throws(()=>normalize({...snapshot,...unavailableJournal(),events_count:1}));
 assert.throws(()=>normalize({...snapshot,...unavailableJournal(),decisions:[decision(1)]}));
});
test('UI distinguishes missing values and never claims no decisions on degradation',()=>{
 assert.match(ui,/Journalübersicht vorübergehend nicht verfügbar/);
 assert.match(ui,/n===null\?'Nicht belegt'/);
 assert.match(readFileSync(new URL('../receipt-overview.js',import.meta.url),'utf8'),/data\[field\]===null\?'–'/);
});
