// Preserve only a genuinely verified prior accounting observation during the
// existing, explicitly identified heartbeat-ordering gap. Never refresh its timestamp.
const GAP='ACCOUNTING_PROJECT_REPORT_AFTER_HEARTBEAT', VERIFIED='ACCOUNTING_VERIFIED';
const LIMIT_MS=150000+2*180000;
const object=v=>v!==null&&typeof v==='object'&&!Array.isArray(v);
const time=v=>typeof v==='string'?Date.parse(v):NaN;
const binding=v=>object(v)&&v.host_report_only===true&&v.runtime_scope==='V3_PAPER_RUNTIME_UNTIL_REVOKED'&&/^PAPER-V3-\d{8}T\d{6}Z$/.test(v.series_id)&&/^[a-f0-9]{40}$/.test(v.release_repo_sha)&&[v.runtime_bundle_sha256,v.strategy_sha256].every(x=>typeof x==='string'&&/^[a-f0-9]{64}$/.test(x));
export function preserveConfirmedAccounting(nodeId,status,payload,observedAt,existing){
 if(nodeId!=='MINI-PC'||status!=='HEALTHY'||payload?.paper_position_accounting!==null||payload?.checks?.v3_paper_accounting_projection?.detail!==GAP||payload?.checks?.v3_paper_single_writer?.ok!==true||existing?.status!=='HEALTHY')return payload;
 const prev=existing.payload,old=prev?.paper_position_accounting,oldCheck=prev?.checks?.v3_paper_accounting_projection?.detail;
 const a=payload.paper_successor_observation,b=prev?.paper_successor_observation;
 if(!binding(a)||!binding(b)||['series_id','release_repo_sha','runtime_bundle_sha256','strategy_sha256','runtime_scope'].some(k=>a[k]!==b[k])||prev?.checks?.v3_paper_single_writer?.ok!==true||![VERIFIED,GAP].includes(oldCheck))return payload;
 const o=time(old?.observed_at),p=time(existing.observed_at),n=time(observedAt),ao=time(a.observed_at_utc),bo=time(b.observed_at_utc);
 if(![o,p,n,ao,bo].every(Number.isFinite)||o>p||p>=n||bo>ao||ao>n||bo>p||n-o>LIMIT_MS||oldCheck===VERIFIED&&p-o>150000)return payload;
 const acc=old?.accounting;
 if(!object(old)||old.verified!==true||old.source!=='LOCAL_ORIGINAL_JOURNAL'||old.series_id!==a.series_id||!object(acc)||acc.kind!=='V3_PAPER_POSITION_ACCOUNTING_V1'||acc.complete!==true||acc.paper_only!==true||acc.real_money_actions!==false||acc.cloud_trade_ack_complete!==true||acc.cloud_inventory_verified!==false||!object(acc.positions))return payload;
 // The current diagnostic remains GAP. The untouched prior envelope cannot establish current inventory.
 return {...payload,paper_position_accounting:old};
}
