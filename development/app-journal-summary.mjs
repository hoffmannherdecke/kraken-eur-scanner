// Exact server-side journal summary. A failure is independent of host/finance reads.
const fields=['events_count','candidate_count','fill_count','exit_count'];
export const unavailableJournal=()=>({journal_status:'UNAVAILABLE',events_count:null,candidate_count:null,fill_count:null,exit_count:null,latest_receipt:null,decisions:[]});
export async function appJournalSummary(seriesId,at,fetchImpl,base,key){
  const url=new URL('/rest/v1/rpc/krypto_app_journal_summary_v1',base);
  url.searchParams.set('p_series_id',seriesId);
  url.searchParams.set('p_at',at);
  const response=await fetchImpl(url,{method:'GET',headers:{apikey:key,Authorization:'Bearer '+key,Accept:'application/json'},signal:AbortSignal.timeout(8000)});
  if(!response.ok)throw Error('Journal summary unavailable');
  const v=await response.json();
  if(!v||!fields.every(k=>Number.isSafeInteger(v[k])&&v[k]>=0)||
     v.candidate_count>v.events_count||v.fill_count+v.exit_count>v.events_count||
     (v.events_count===0?v.latest_receipt!==null:(!Number.isFinite(Date.parse(v.latest_receipt))||Date.parse(v.latest_receipt)>Date.parse(at)))||
     !Array.isArray(v.decisions)||v.decisions.length>Math.min(30,v.candidate_count)||
     new Set(v.decisions.map(d=>d?.candidate_id)).size!==v.decisions.length||
     !v.decisions.every(d=>d&&['candidate_id','pair','phase','result'].every(k=>typeof d[k]==='string')&&
       Number.isFinite(Date.parse(d.source_known_at))&&Number.isFinite(Date.parse(d.received_at))&&
       Date.parse(d.received_at)<=Date.parse(at)&&Array.isArray(d.reasons)&&d.reasons.length<=30&&d.reasons.every(r=>typeof r==='string')))throw Error('Invalid journal summary');
  return {...Object.fromEntries(fields.map(k=>[k,v[k]])),latest_receipt:v.latest_receipt,decisions:v.decisions};
}
