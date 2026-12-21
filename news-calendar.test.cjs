'use strict';
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const stub={addEventListener(){}};
const ctx=vm.createContext({document:{querySelector:()=>stub},$:()=>stub});
vm.runInContext(fs.readFileSync(__dirname+'/news-view.js','utf8'),ctx);
const now=Date.parse('2026-12-21T19:20:00Z');
const rows=[{"source":"bea","label":"US-BIP (3. Schätzung, Q3 2026)","date":"2026-12-23","at":"2026-12-23T13:30:00Z","url":"https://www.bea.gov/news/schedule?full=1"},{"source":"bea","label":"US-Einkommen und Konsumausgaben (November 2026)","date":"2026-12-23","at":"2026-12-23T13:30:00Z","url":"https://www.bea.gov/news/schedule?full=1"},{"source":"bls","label":"US-Arbeitsmarktbericht (Dezember 2026)","date":"2027-01-08","at":"2027-01-08T13:30:00Z","url":"https://www.bls.gov/schedule/2027/01_sched_list.htm"},{"source":"bls","label":"US-Verbraucherpreisindex (Dezember 2026)","date":"2027-01-13","at":"2027-01-13T13:30:00Z","url":"https://www.bls.gov/schedule/2027/01_sched_list.htm"},{"source":"bls","label":"US-Erzeugerpreisindex (Dezember 2026)","date":"2027-01-14","at":"2027-01-14T13:30:00Z","url":"https://www.bls.gov/schedule/2027/01_sched_list.htm"},{"source":"fed","label":"FOMC-Sitzung, letzter Tag (vorläufig)","date":"2027-01-27","at":null,"url":"https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm"},{"source":"bea","label":"US-BIP (erste Schätzung, Q4 2026)","date":"2027-01-28","at":"2027-01-28T13:30:00Z","url":"https://www.bea.gov/news/schedule/next-year"},{"source":"bea","label":"US-Einkommen und Konsumausgaben (Dezember 2026)","date":"2027-01-28","at":"2027-01-28T13:30:00Z","url":"https://www.bea.gov/news/schedule/next-year"}];
const c=(events=rows,created_at='2026-12-21T19:16:21Z',id=1,login='hoffmannherdecke')=>({id,created_at,user:{login},body:'MARKET_CALENDAR_EVIDENCE_V1\n'+JSON.stringify({authority:'RESEARCH_ONLY',events})});
const parse=(a,n=now)=>ctx.parseProjectCalendar(a,n);
assert.equal(parse([c()]).events.length,8);
assert.equal(parse([c()]).events.find(e=>e.source==='fed').at,null);
assert.equal(parse([c()]).stale,false);
assert.equal(parse([c()],now+9*86400000).stale,true);
assert.equal(parse([c()],Date.parse('2027-01-29T00:00:00Z')).events.length,0);
assert.equal(parse([c(rows,'2026-12-22T00:00:00Z')]),null);
assert.equal(parse([c(rows,'2026-12-21T19:16:21Z',1,'stranger')]),null);
for(const bad of [{url:'https://www.bls.gov.evil.test/a'},{date:'2027-02-31'},{at:'2027-01-08T13:30:00+01:00'},{source:'constructor'},{url:'http://www.bea.gov/news'}]){
 const r=[{...rows[0],...bad}];assert.equal(parse([c(r)]),null);
}
assert.equal(parse([c([rows[0],rows[0]])]),null);
assert.equal(parse([c(),c([rows[1]],'2026-12-21T19:19:00Z',2)]).id,2);
assert.equal(parse([c(),c([{...rows[0],url:'https://wrong.test'}],'2026-12-21T19:19:00Z',2)]).id,1);
assert.equal(parse([]),null);
console.log('APP_CALENDAR_TEST_PASS (16 assertions)');
