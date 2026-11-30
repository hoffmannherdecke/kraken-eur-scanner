'use strict';
const {test}=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const src=fs.readFileSync(path.join(__dirname,'health-view.js'),'utf8');
const model=src.slice(0,src.indexOf('let healthReceiptMs='));
const {healthModel}=new Function('HOST_REPORT_DUE_SEC','HOST_REPORT_STALE_SEC','CLOUD_RESPONSE_STALE_SEC',model+'\nreturn {healthModel};')(180,300,75);
const t='2026-11-30T08:07:26Z';
const fixture=()=>({read_at:t,series:[{series_id:'PAPER-V3-20261124T140152Z',status:'active'}],hosts:[{node_id:'MINI-PC',observed_at:t,status:'WARNING',writer:{ok:true,detail:'local task/process/heartbeat match=True age_sec=39.5 operating_level=1'},scanner_ok:true,issues:[{check:'runtime_supervisor',severity:'WARNING',detail:'status=WARNING age_sec=102.4 restarted= classification=EXPECTED_V3_FENCE_ONLY_V1'}]}]});
const cases=[
 ['sole expected fence',()=>{},0,true,'good'],
 ['level 2',v=>v.hosts[0].writer.detail=v.hosts[0].writer.detail.replace('level=1','level=2'),0,true,'warn'],
 ['missing level',v=>v.hosts[0].writer.detail='local task/process/heartbeat match=True age_sec=39.5',0,true,'warn'],
 ['wrong series',v=>v.series[0].series_id='bad',0,true,'warn'],
 ['actual shadow stall',v=>v.hosts[0].issues.push({check:'v2r4_ws_shadow_outcomes',severity:'WARNING',detail:'status=HEALTHY age_sec=492.2 active=438 sampled_active=438 recent_active_samples=0'}),0,true,'warn'],
 ['reported restart',v=>v.hosts[0].issues[0].detail=v.hosts[0].issues[0].detail.replace('restarted= ','restarted=Shadow '),0,true,'warn'],
 ['unknown classification',v=>v.hosts[0].issues[0].detail=v.hosts[0].issues[0].detail.replace('EXPECTED_V3_FENCE_ONLY_V1','UNKNOWN'),0,true,'warn'],
 ['critical',v=>v.hosts[0].issues[0].severity='CRITICAL',0,true,'bad'],
 ['stale response',()=>{},76,true,'unknown'],
 ['offline',()=>{},0,false,'unknown'],
 ['old host',v=>v.hosts[0].observed_at='2026-11-30T08:00:00Z',0,true,'unknown'],
 ['writer failure',v=>v.hosts[0].writer.ok=false,0,true,'bad'],
 ['scanner failure',v=>v.hosts[0].scanner_ok=false,0,true,'bad'],
 ['duplicate supervisor',v=>v.hosts[0].issues.push({...v.hosts[0].issues[0]}),0,true,'warn'],
 ['stale writer heartbeat despite positive flag',v=>v.hosts[0].writer.detail=v.hosts[0].writer.detail.replace('39.5','181'),0,true,'warn'],
 ['future writer heartbeat despite positive flag',v=>v.hosts[0].writer.detail=v.hosts[0].writer.detail.replace('39.5','-31'),0,true,'warn'],
 ['stale supervisor',v=>v.hosts[0].issues[0].detail=v.hosts[0].issues[0].detail.replace('102.4','301'),0,true,'warn'],
 ['unknown writer',v=>delete v.hosts[0].writer,0,true,'warn'],
 ['unknown scanner',v=>delete v.hosts[0].scanner_ok,0,true,'warn'],
 ['missing issues',v=>delete v.hosts[0].issues,0,true,'warn']
];
for(const [name,mutate,elapsed,connected,tone] of cases)test(name,()=>{const v=fixture();mutate(v);const m=healthModel(v,elapsed,connected);assert.equal(m.tone,tone);if(name==='sole expected fence'){assert.equal(m.fenceProtected,true);assert.match(m.note,/Betriebsinformation: erwarteter V3-Schutz-Fence aktiv/);assert.match(m.note,/keine Echtzeitgarantie/);}});
test('raw original warning remains visible in details',()=>{assert.ok(src.includes("Originalwarnung (WARNING): '+i.detail.slice(0,500)"));});
test('existing incident handling retained',()=>{const incident=fs.readFileSync(path.join(__dirname,'incident-view.js'),'utf8');assert.ok(incident.includes('!m.fenceProtected'));});
