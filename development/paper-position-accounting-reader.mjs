// Pure projection for the existing authenticated krypto-app-read GET route.
// The Mini-PC status publisher must supply an actual read-only native
// financial_snapshot, with independent series/time provenance. No reconstruction
// from truncated receipts, no database writes, no new authority or service.
export function appNativePositionAccounting(rows,series,at){
 const object=v=>v!==null&&typeof v==='object'&&!Array.isArray(v);
 const number=v=>typeof v==='number'&&Number.isFinite(v);
 const positive=v=>number(v)&&v>0;
 const nonnegative=v=>number(v)&&v>=0;
 const same=(x,y)=>number(x)&&number(y)&&Math.abs(x-y)<=Math.max(1e-9,1e-8*Math.max(Math.abs(x),Math.abs(y)));
 const date=v=>typeof v==='string'?Date.parse(v):NaN;
 const t=date(at),maxAge=150000,maxHostAge=180000,maxConfirmedAge=maxAge+2*maxHostAge;
 if(!Array.isArray(rows)||!Array.isArray(series)||series.length!==1||series[0]?.status!=='active'||!/^PAPER-V3-\d{8}T\d{6}Z$/.test(series[0]?.series_id||'')||!Number.isFinite(t))return null;
 const matches=rows.filter(r=>r?.node_id==='MINI-PC');
 if(matches.length!==1)return null;
 const host=matches[0],e=host.position_accounting,hostAt=date(host.observed_at),obs=date(e?.observed_at),sid=series[0].series_id;
 if(!object(e)||e.verified!==true||e.source!=='LOCAL_ORIGINAL_JOURNAL'||e.series_id!==sid||!Number.isFinite(hostAt)||!Number.isFinite(obs)||obs>hostAt||hostAt>t||t-obs>maxConfirmedAge)return null;
 const check=host.accounting_check?.detail,carried=check==='ACCOUNTING_PROJECT_REPORT_AFTER_HEARTBEAT';
 const historical=carried||t-obs>maxAge;
 // A genuine observation was fresh at its original host check; only the transport delay is tolerated.
 if(!carried&&hostAt-obs>maxAge||historical&&(t-hostAt>maxHostAge||!['ACCOUNTING_VERIFIED','ACCOUNTING_PROJECT_REPORT_AFTER_HEARTBEAT'].includes(check)))return null;
 const a=e.accounting;
 if(!object(a)||a.kind!=='V3_PAPER_POSITION_ACCOUNTING_V1'||a.complete!==true||a.paper_only!==true||a.real_money_actions!==false||a.ledger_scope!=='LOCAL_ORIGINAL_JOURNAL'||a.cloud_inventory_verified!==false||a.cloud_trade_ack_complete!==true||!object(a.positions))return null;
 if(![a.total_buy_cost_eur,a.open_cost_eur,a.cash_released_eur].every(nonnegative)||!number(a.realized_net_pnl_eur))return null;
 const items=Object.entries(a.positions);
 if(items.length>5000)return null;
 const positions=Object.create(null);let buy=0,open=0,released=0,realized=0;
 for(const [id,p] of items){
  if(typeof id!=='string'||id.length<1||id.length>160||['__proto__','constructor','prototype'].includes(id)||!object(p)||typeof p.pair!=='string'||!/^[A-Z0-9]{1,20}\/EUR$/.test(p.pair)||p.trade_cloud_acked!==true||!positive(p.buy_cost_eur)||![p.remaining_cost_eur,p.remaining_qty,p.cash_released_eur].every(nonnegative)||!number(p.realized_net_pnl_eur)||p.remaining_cost_eur>p.buy_cost_eur||!same(p.buy_cost_eur,p.remaining_cost_eur+p.cash_released_eur-p.realized_net_pnl_eur))return null;
  if(p.position_status==='OPEN'){if(!positive(p.remaining_qty)||!positive(p.remaining_cost_eur))return null;}
  else if(p.position_status==='CLOSED'){if(p.remaining_qty!==0||p.remaining_cost_eur!==0)return null;}
  else return null;
  buy+=p.buy_cost_eur;open+=p.remaining_cost_eur;released+=p.cash_released_eur;realized+=p.realized_net_pnl_eur;
  const row={pair:p.pair,buy_cost_eur:p.buy_cost_eur,remaining_cost_eur:p.remaining_cost_eur,remaining_qty:p.remaining_qty,realized_net_pnl_eur:p.realized_net_pnl_eur,cash_released_eur:p.cash_released_eur,trade_cloud_acked:true,position_status:p.position_status};
  for(const k of ['partial_filled','stage2_filled'])if(typeof p[k]==='boolean')row[k]=p[k];
  positions[id]=row;
 }
 if(!same(buy,a.total_buy_cost_eur)||!same(open,a.open_cost_eur)||!same(released,a.cash_released_eur)||!same(realized,a.realized_net_pnl_eur)||!same(a.total_buy_cost_eur,a.open_cost_eur+a.cash_released_eur-a.realized_net_pnl_eur))return null;
 const has=k=>Object.prototype.hasOwnProperty.call(a,k),shared=has('paper_budget')||has('configured_paper_budget_eur');
 let budget=a.initial_budget_eur;
 if(shared){
  if(budget!==null||!has('paper_budget')||!has('configured_paper_budget_eur'))return null;
  const b=a.paper_budget;budget=a.configured_paper_budget_eur;
  if(b===null){if(budget!==null)return null;}
  else{
   const stamp=typeof b?.read_at==='string'?Date.parse(b.read_at):NaN;
   if(!object(b)||Object.keys(b).sort().join(',')!=='amount_eur,currency,kind,read_at,real_money,series_id,source'||b.kind!=='PAPER_APP_BUDGET_V1'||b.series_id!==sid||b.currency!=='EUR'||b.source!=='OWNER_CONFIGURED_PAPER'||b.real_money!==false||!Number.isFinite(stamp)||stamp>obs||obs-stamp>90000||!number(budget)||budget<=0||budget>1000000000||Math.abs(budget*100-Math.round(budget*100))>0.00001||b.amount_eur!==budget)return null;
  }
 }
 if(budget===null){
  if(a.available_cash_eur!==null||a.spendable_cash_eur!==null)return null;
 }else if(!nonnegative(budget)||!number(a.available_cash_eur)||!nonnegative(a.spendable_cash_eur)||!same(a.available_cash_eur,budget-a.total_buy_cost_eur+a.cash_released_eur)||!same(a.spendable_cash_eur,Math.max(0,a.available_cash_eur)))return null;
 const accounting={kind:a.kind,complete:true,paper_only:true,real_money_actions:false,ledger_scope:a.ledger_scope,cloud_inventory_verified:false,cloud_trade_ack_complete:true,initial_budget_eur:a.initial_budget_eur,available_cash_eur:a.available_cash_eur,spendable_cash_eur:a.spendable_cash_eur,open_cost_eur:a.open_cost_eur,realized_net_pnl_eur:a.realized_net_pnl_eur,cash_released_eur:a.cash_released_eur,total_buy_cost_eur:a.total_buy_cost_eur,positions};
 if(shared){accounting.paper_budget=a.paper_budget;accounting.configured_paper_budget_eur=a.configured_paper_budget_eur;}
 const c=e.execution_costs,rate=n=>nonnegative(n)&&n<1;
 const execution_costs=c?.verified===true&&rate(c.fee_rate)&&rate(c.slippage_rate)?{verified:true,fee_rate:c.fee_rate,slippage_rate:c.slippage_rate}:null;
 const h=e.history,started=date(series[0].started_at);let history=null;
 if(h?.verified===true&&h.complete===true&&h.series_id===sid&&Number.isFinite(started)&&Array.isArray(h.points)&&h.points.length>=2&&h.points.length<=500){
  let last=-Infinity,valid=true;const points=[];
  for(const p of h.points){
   const stamp=date(p?.observed_at);
   if(!Number.isFinite(stamp)||stamp<=last||stamp<started||stamp>obs||!number(p.equity_eur)||!positive(p.budget_eur)){valid=false;break}
   points.push({observed_at:p.observed_at,equity_eur:p.equity_eur,budget_eur:p.budget_eur});last=stamp;
  }
  if(valid){
   const first=date(points[0]?.observed_at),end=date(points.at(-1)?.observed_at);
   if(h.coverage==='OBSERVED_INTERVAL'){
    if(first>started&&date(h.observed_from)===first&&date(h.observed_through)===end)history={verified:true,complete:true,series_id:sid,coverage:'OBSERVED_INTERVAL',observed_from:points[0].observed_at,observed_through:points.at(-1).observed_at,points};
   }else if((h.coverage===undefined||h.coverage==='SERIES_START')&&first===started)history={verified:true,complete:true,series_id:sid,points};
  }
 }
 return {verified:true,source:'LOCAL_ORIGINAL_JOURNAL',series_id:sid,read_at:at,observed_at:e.observed_at,accounting,execution_costs,history,...(historical?{freshness:'LAST_CONFIRMED',host_observed_at:host.observed_at}:{})};
}
