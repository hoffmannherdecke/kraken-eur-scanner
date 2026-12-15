'use strict';
// App-only arithmetic. Inputs are normalized, verified aggregates supplied by
// the canonical contract adapter, NOT a Cloud wire format or position ledger.
// All money is integer EUR cents. No source reconstruction or trade decisions.
function calculatePaperFinance(input) {
 const x=input||{}, unknown={available:null,bound:null,value:null,realized:null,unrealized:null,returnPct:null,hitRate:null};
 const cents=n=>Number.isSafeInteger(n)&&n>=0;
 const signed=n=>Number.isSafeInteger(n);
 const time=n=>typeof n==='number'&&Number.isFinite(n);
 const series=typeof x.seriesId==='string'&&/^PAPER-V3-\d{8}T\d{6}Z$/.test(x.seriesId);
 const l=x.ledger, q=x.valuation;
 if(!series||!time(x.readAtMs)||!l||l.verified!==true||l.seriesId!==x.seriesId||!time(l.observedAtMs)||l.observedAtMs>x.readAtMs||!time(x.maxLedgerAgeMs)||x.maxLedgerAgeMs<0||x.readAtMs-l.observedAtMs>x.maxLedgerAgeMs)return unknown;
 if(![l.purchaseCost,l.remainingCost,l.openCount].every(cents)||l.remainingCost>l.purchaseCost||(l.openCount===0&&l.remainingCost!==0))return unknown;
 const native=l.accountingKind==='V3_PAPER_POSITION_ACCOUNTING_V1';
 let proceeds,realized;
 if(native){
  // The native contract supplies net cash released, not separate gross sales/fees.
  // Independently rounded aggregates can differ by one cent; preserve original PnL.
  if(!cents(l.netProceeds)||!signed(l.realizedNet)||Math.abs(l.realizedNet-(l.netProceeds-(l.purchaseCost-l.remainingCost)))>1)return unknown;
  proceeds=l.netProceeds;realized=l.realizedNet;
 }else{
  if(![l.saleGross,l.saleFees].every(cents))return unknown;
  proceeds=l.saleGross-l.saleFees;realized=proceeds-(l.purchaseCost-l.remainingCost);
 }
 if(!signed(realized))return unknown;
 const budget=cents(x.budget)&&x.budget>0&&(!native||l.nativeBudget===x.budget)?x.budget:null;
 const available=budget===null?null:native?l.nativeAvailable:budget-l.purchaseCost+proceeds;
 if(native&&budget!==null&&(!signed(available)||Math.abs(available-(budget-l.purchaseCost+proceeds))>1))return unknown;
 const result={...unknown,available:signed(available)?available:null,bound:l.remainingCost,realized};
 if(cents(l.closedCount)&&l.closedCount>0&&cents(l.profitableClosedCount)&&l.profitableClosedCount<=l.closedCount)result.hitRate=l.profitableClosedCount/l.closedCount*100;
 // A verified empty inventory needs no market quotes. Zero cost alone does not establish emptiness.
 if(l.openCount===0&&l.remainingCost===0){result.value=0;result.unrealized=0;}
 else if(cents(l.openCount)&&l.openCount>0&&q&&q.verified===true&&q.seriesId===x.seriesId&&q.ledgerObservedAtMs===l.observedAtMs&&q.coveredOpenCount===l.openCount&&time(q.oldestQuoteAtMs)&&time(q.newestQuoteAtMs)&&q.oldestQuoteAtMs<=q.newestQuoteAtMs&&q.newestQuoteAtMs<=x.readAtMs&&time(x.maxQuoteAgeMs)&&x.maxQuoteAgeMs>=0&&x.readAtMs-q.oldestQuoteAtMs<=x.maxQuoteAgeMs&&cents(q.grossValue)){
  result.value=q.grossValue;
  if(cents(q.estimatedExitFees)&&signed(q.grossValue-q.estimatedExitFees-l.remainingCost))result.unrealized=q.grossValue-q.estimatedExitFees-l.remainingCost;
 }
 if(budget!==null&&result.unrealized!==null&&signed(realized+result.unrealized))result.returnPct=(realized+result.unrealized)/budget*100;
 return result;
}
// Normalize the native financial_snapshot contract in
// paper_evaluator/v3_paper_position_protection_v1.py. The payload itself does
// not contain a series ID or observation timestamp. A trusted transport must
// establish both and attest the original projection; trade ACKs alone do not
// prove Cloud inventory completeness. No receipt reconstruction or guessed
// wire keys, and no market valuation is inferred from this accounting payload.
function nativePaperAccountingLedger(a,provenance){
 const p=provenance;
 const object=v=>v!==null&&typeof v==='object'&&!Array.isArray(v);
 const number=v=>typeof v==='number'&&Number.isFinite(v);
 const nonnegative=v=>number(v)&&v>=0;
 const same=(x,y)=>number(x)&&number(y)&&Math.abs(x-y)<=Math.max(1e-9,1e-8*Math.max(Math.abs(x),Math.abs(y)));
 const toCents=v=>{if(!number(v))return null;const n=Math.sign(v)*Math.round(Math.abs(v)*100);return Number.isSafeInteger(n)?n: null;};
 if(!object(a)||!object(p)||p.verified!==true||typeof p.seriesId!=='string'||!/^PAPER-V3-\d{8}T\d{6}Z$/.test(p.seriesId)||!nonnegative(p.observedAtMs))return null;
 if(a.kind!=='V3_PAPER_POSITION_ACCOUNTING_V1'||a.complete!==true||a.paper_only!==true||a.real_money_actions!==false||a.ledger_scope!=='LOCAL_ORIGINAL_JOURNAL'||a.cloud_inventory_verified!==false||a.cloud_trade_ack_complete!==true||!object(a.positions))return null;
 const fields=['total_buy_cost_eur','open_cost_eur','cash_released_eur','realized_net_pnl_eur'];
 if(!fields.slice(0,3).every(k=>nonnegative(a[k]))||!number(a.realized_net_pnl_eur))return null;
 let purchase=0,remaining=0,released=0,realized=0,openCount=0,closedCount=0,profitableClosedCount=0;
 const positions=[],positionRows=[];
 for(const [id,r] of Object.entries(a.positions)){
  if(!id||!object(r)||typeof r.pair!=='string'||!r.pair.endsWith('/EUR')||r.trade_cloud_acked!==true||!number(r.buy_cost_eur)||r.buy_cost_eur<=0||![r.remaining_cost_eur,r.remaining_qty,r.cash_released_eur].every(nonnegative)||!number(r.realized_net_pnl_eur)||r.remaining_cost_eur>r.buy_cost_eur||!same(r.buy_cost_eur,r.remaining_cost_eur+r.cash_released_eur-r.realized_net_pnl_eur))return null;
  if(r.position_status==='OPEN'){
   if(r.remaining_qty<=0||r.remaining_cost_eur<=0)return null;
   openCount++;
   positions.push({candidateId:id,pair:r.pair,remainingQty:r.remaining_qty,remainingCostEur:r.remaining_cost_eur});
  }else if(r.position_status==='CLOSED'){
   if(r.remaining_qty!==0||r.remaining_cost_eur!==0)return null;
   closedCount++;if(r.realized_net_pnl_eur>0)profitableClosedCount++;
  }else return null;
  positionRows.push({candidateId:id,pair:r.pair,status:r.position_status,remainingQty:r.remaining_qty,remainingCostEur:r.remaining_cost_eur,buyCostEur:r.buy_cost_eur,realizedNetEur:r.realized_net_pnl_eur,cashReleasedEur:r.cash_released_eur,partialFilled:r.partial_filled===true,stage2Filled:r.stage2_filled===true});
  purchase+=r.buy_cost_eur;remaining+=r.remaining_cost_eur;released+=r.cash_released_eur;realized+=r.realized_net_pnl_eur;
 }
 if(!same(purchase,a.total_buy_cost_eur)||!same(remaining,a.open_cost_eur)||!same(released,a.cash_released_eur)||!same(realized,a.realized_net_pnl_eur)||!same(a.total_buy_cost_eur,a.open_cost_eur+a.cash_released_eur-a.realized_net_pnl_eur))return null;
 let nativeBudget=null,nativeAvailable=null,nativeSpendable=null;
 const has=k=>Object.prototype.hasOwnProperty.call(a,k),shared=has('paper_budget')||has('configured_paper_budget_eur');
 let budget=a.initial_budget_eur;
 if(shared){
  if(budget!==null||!has('paper_budget')||!has('configured_paper_budget_eur'))return null;
  const b=a.paper_budget;budget=a.configured_paper_budget_eur;
  if(b===null){if(budget!==null)return null;}
  else{
   const stamp=typeof b?.read_at==='string'?Date.parse(b.read_at):NaN;
   if(!object(b)||Object.keys(b).sort().join(',')!=='amount_eur,currency,kind,read_at,real_money,series_id,source'||b.kind!=='PAPER_APP_BUDGET_V1'||b.series_id!==p.seriesId||b.currency!=='EUR'||b.source!=='OWNER_CONFIGURED_PAPER'||b.real_money!==false||!Number.isFinite(stamp)||stamp>p.observedAtMs||p.observedAtMs-stamp>90000||!number(budget)||budget<=0||budget>1000000000||Math.abs(budget*100-Math.round(budget*100))>0.00001||b.amount_eur!==budget)return null;
  }
 }
 if(budget===null){
  if(a.available_cash_eur!==null||a.spendable_cash_eur!==null)return null;
 }else{
  if(!nonnegative(budget)||!number(a.available_cash_eur)||!nonnegative(a.spendable_cash_eur)||!same(a.available_cash_eur,budget-a.total_buy_cost_eur+a.cash_released_eur)||!same(a.spendable_cash_eur,Math.max(0,a.available_cash_eur)))return null;
  nativeBudget=toCents(budget);nativeAvailable=toCents(a.available_cash_eur);nativeSpendable=toCents(a.spendable_cash_eur);
  if([nativeBudget,nativeAvailable,nativeSpendable].some(v=>v===null)||Math.abs(budget*100-nativeBudget)>0.00001)return null;
 }
 const [purchaseCost,remainingCost,netProceeds,realizedNet]=fields.map(k=>toCents(a[k]));
 if([purchaseCost,remainingCost,netProceeds,realizedNet].some(v=>v===null))return null;
 return {verified:true,accountingKind:a.kind,seriesId:p.seriesId,observedAtMs:p.observedAtMs,purchaseCost,remainingCost,netProceeds,realizedNet,nativeBudget,nativeAvailable,nativeSpendable,openCount,closedCount,profitableClosedCount,positions,positionRows};
}
// Existing read-only Cloud snapshot seam. The supplied adapters must validate the
// authoritative contract, including all identities and completeness.
// No new query, persistence, position model, or speculative Supabase field names.
// Shared validation of the existing centrally configured Paper budget.
function readPaperBudgetCents(snapshot) {
 const s=snapshot?.series,b=snapshot?.paper_budget,at=snapshot?.read_at;
 if(!Array.isArray(s)||s.length!==1||s[0]?.status!=='active'||typeof s[0].series_id!=='string'||!/^PAPER-V3-\d{8}T\d{6}Z$/.test(s[0].series_id)||typeof at!=='string'||!Number.isFinite(Date.parse(at)))return null;
 if(b?.kind!=='PAPER_APP_BUDGET_V1'||b.series_id!==s[0].series_id||b.read_at!==at||b.currency!=='EUR'||b.source!=='OWNER_CONFIGURED_PAPER'||b.real_money!==false||typeof b.amount_eur!=='number'||!Number.isFinite(b.amount_eur)||b.amount_eur<=0||b.amount_eur>1000000000||Math.abs(b.amount_eur*100-Math.round(b.amount_eur*100))>0.00001)return null;
 const n=Math.round(b.amount_eur*100);
 return Number.isSafeInteger(n)&&n>0?n:null;
}
// Illustrative remainder only; this deliberately excludes all sale proceeds.
function paperPurchaseBudgetRemainder(budgetCents,purchaseEur){
 if(!Number.isSafeInteger(budgetCents)||budgetCents<=0||typeof purchaseEur!=='number'||!Number.isFinite(purchaseEur)||purchaseEur<0)return null;
 const purchaseCents=Math.round(purchaseEur*100);
 if(!Number.isSafeInteger(purchaseCents))return null;
 const rest=budgetCents-purchaseCents;
 return Number.isSafeInteger(rest)?rest:null;
}
function evaluatePaperFinanceSnapshot(snapshot, adapters, policy) {
 const s=snapshot?.series, at=snapshot?.read_at;
 if(!Array.isArray(s)||s.length!==1||s[0]?.status!=='active'||typeof s[0].series_id!=='string'||typeof at!=='string')return calculatePaperFinance(null);
 const seriesId=s[0].series_id,readAtMs=Date.parse(at);
 if(!/^PAPER-V3-\d{8}T\d{6}Z$/.test(seriesId)||!Number.isFinite(readAtMs))return calculatePaperFinance(null);
 const budget=readPaperBudgetCents(snapshot);
 let ledger=null,valuation=null;
 try{if(typeof adapters?.ledger==='function')ledger=adapters.ledger(snapshot);}catch{}
 try{if(typeof adapters?.valuation==='function')valuation=adapters.valuation(snapshot,ledger);}catch{}
 return calculatePaperFinance({seriesId,readAtMs,budget,ledger,valuation,maxLedgerAgeMs:policy?.maxLedgerAgeMs,maxQuoteAgeMs:policy?.maxQuoteAgeMs});
}

// App transport boundary for the unchanged native journal contract. The existing
// authenticated read interface must supply this envelope from an actual original
// host projection, not reconstruct it from the 180-day receipt list.
// Missing, old, partial, foreign or unverified projections remain unavailable.
const PAPER_FINANCE_LEDGER_AGE_MS=150000;
const PAPER_FINANCE_HOST_DUE_MS=180000;
const PAPER_FINANCE_LAST_CONFIRMED_AGE_MS=PAPER_FINANCE_LEDGER_AGE_MS+2*PAPER_FINANCE_HOST_DUE_MS;
const PAPER_FINANCE_QUOTE_AGE_MS=90000;
function paperNativeQuoteValuation(ledger,cache,costs,now,maxAge=PAPER_FINANCE_QUOTE_AGE_MS){
 if(!ledger?.verified||!Array.isArray(ledger.positions)||ledger.openCount!==ledger.positions.length||!Number.isFinite(now)||!Number.isFinite(maxAge)||maxAge<0)return null;
 if(ledger.openCount===0)return {verified:true,seriesId:ledger.seriesId,ledgerObservedAtMs:ledger.observedAtMs,coveredOpenCount:0,grossValue:0,estimatedExitFees:0,oldestQuoteAtMs:now,newestQuoteAtMs:now,marks:[]};
 const at=Date.parse(cache?.at);
 if(!cache||cache.stale===true||!Array.isArray(cache.rows)||!Number.isFinite(at)||at>now||now-at>maxAge)return null;
 const rate=n=>typeof n==='number'&&Number.isFinite(n)&&n>=0&&n<1;
 const knownCosts=costs?.verified===true&&rate(costs.fee_rate)&&rate(costs.slippage_rate);
 const round=v=>Number.isFinite(v)&&Number.isSafeInteger(Math.round(v*100))?Math.round(v*100):null;
 let gross=0,net=0;const marks=[];
 for(const p of ledger.positions){
  const matches=cache.rows.filter(q=>q?.pair===p.pair);
  const q=matches[0];
  if(matches.length!==1||q.available!==true||typeof q.bid!=='number'||!Number.isFinite(q.bid)||q.bid<=0||!Number.isFinite(p.remainingQty)||p.remainingQty<=0)return null;
  const g=p.remainingQty*q.bid,n=knownCosts?g*(1-costs.slippage_rate)*(1-costs.fee_rate):null;
  if(!Number.isFinite(g)||g<=0||knownCosts&&!Number.isFinite(n))return null;
  gross+=g;if(knownCosts)net+=n;
  marks.push({candidateId:p.candidateId,pair:p.pair,bid:q.bid,grossEur:g,netEur:n,at:cache.at});
 }
 const grossValue=round(gross),estimatedExitFees=knownCosts&&grossValue!==null&&round(net)!==null?grossValue-round(net):null;
 if(grossValue===null||knownCosts&&(!Number.isSafeInteger(estimatedExitFees)||estimatedExitFees<0))return null;
 return {verified:true,seriesId:ledger.seriesId,ledgerObservedAtMs:ledger.observedAtMs,coveredOpenCount:ledger.openCount,grossValue,estimatedExitFees,oldestQuoteAtMs:at,newestQuoteAtMs:at,marks};
}
function paperFinanceHistoryPoints(snapshot,envelope,readAtMs){
 const h=envelope?.history,s=snapshot?.series?.[0];
 const started=Date.parse(s?.started_at);
 if(!h||h.verified!==true||h.complete!==true||h.series_id!==s?.series_id||!Number.isFinite(started)||!Array.isArray(h.points)||h.points.length<2||h.points.length>500)return null;
 const limit=Math.min(readAtMs,Date.parse(envelope.observed_at??snapshot.read_at));
 if(!Number.isFinite(limit))return null;
 const result=[];let last=-Infinity;
 for(const p of h.points){
  const at=Date.parse(p?.observed_at),equity=p?.equity_eur,budget=p?.budget_eur;
  if(!Number.isFinite(at)||at<started||at>limit||at<=last||typeof equity!=='number'||!Number.isFinite(equity)||typeof budget!=='number'||!Number.isFinite(budget)||budget<=0)return null;
  result.push({at,equity,budget});last=at;
 }
 if(h.coverage==='OBSERVED_INTERVAL'){
  return result[0].at>started&&Date.parse(h.observed_from)===result[0].at&&Date.parse(h.observed_through)===result.at(-1).at?result:null;
 }
 return (h.coverage===undefined||h.coverage==='SERIES_START')&&result[0].at===started?result:null;
}
function paperFinanceSnapshotModel(snapshot,quoteCache,now=Date.now(),policy={}){
 const s=snapshot?.series,readAt=Date.parse(snapshot?.read_at),e=snapshot?.paper_position_accounting;
 const ledgerAge=policy.maxLedgerAgeMs??PAPER_FINANCE_LEDGER_AGE_MS,quoteAge=policy.maxQuoteAgeMs??PAPER_FINANCE_QUOTE_AGE_MS;
 const observed=Date.parse(e?.observed_at);
 if(e?.freshness!==undefined&&!(e.freshness==='LAST_CONFIRMED'&&policy.lastConfirmed===true))return null;
 if(!Array.isArray(s)||s.length!==1||s[0]?.status!=='active'||!Number.isFinite(now)||!Number.isFinite(ledgerAge)||ledgerAge<0||!Number.isFinite(quoteAge)||quoteAge<0||!Number.isFinite(readAt)||readAt>now||now-readAt>ledgerAge||!e||e.verified!==true||e.source!=='LOCAL_ORIGINAL_JOURNAL'||e.series_id!==s[0].series_id||e.read_at!==snapshot.read_at||!Number.isFinite(observed)||observed>readAt||now-observed>ledgerAge)return null;
 const ledger=nativePaperAccountingLedger(e.accounting,{verified:true,seriesId:e.series_id,observedAtMs:observed});
 if(!ledger)return null;
 const budget=readPaperBudgetCents(snapshot),valuation=paperNativeQuoteValuation(ledger,quoteCache,e.execution_costs,now,quoteAge);
 const result=calculatePaperFinance({seriesId:e.series_id,readAtMs:now,budget,ledger,valuation,maxLedgerAgeMs:ledgerAge,maxQuoteAgeMs:quoteAge});
 if(result.bound===null||result.realized===null)return null;
 const netValue=ledger.openCount===0?0:valuation&&Number.isSafeInteger(valuation.estimatedExitFees)&&result.unrealized!==null?result.value-valuation.estimatedExitFees:null;
 const outcome=Number.isSafeInteger(result.realized)&&Number.isSafeInteger(result.unrealized)&&Number.isSafeInteger(result.realized+result.unrealized)?result.realized+result.unrealized:null;
 const total=outcome!==null&&result.available!==null&&Number.isSafeInteger(budget+outcome)&&netValue!==null&&Math.abs((result.available+netValue)-(budget+outcome))<=2?budget+outcome:null;
 const unrealizedPct=Number.isSafeInteger(result.unrealized)&&result.bound>0?result.unrealized/result.bound*100:null;
 return {ledger,result,budget,netValue,unrealizedPct,outcome,total,spendable:result.available!==null?ledger.nativeSpendable:null,observedAt:e.observed_at,quoteAt:valuation&&ledger.openCount?quoteCache.at:null,marks:valuation?.marks??[],history:paperFinanceHistoryPoints(snapshot,e,readAt)};
}

// Read last-confirmed evidence on a cold start, never as current holdings.
function paperFinanceLastConfirmedModel(snapshot,now){
 const e=snapshot?.paper_position_accounting,readAt=Date.parse(snapshot?.read_at),hostAt=Date.parse(e?.host_observed_at),obs=Date.parse(e?.observed_at);
 if(e?.freshness!=='LAST_CONFIRMED'||![now,readAt,hostAt,obs].every(Number.isFinite)||obs>hostAt||hostAt>readAt||readAt>now||now-hostAt>PAPER_FINANCE_HOST_DUE_MS||now-readAt>PAPER_FINANCE_LEDGER_AGE_MS||now-obs>PAPER_FINANCE_LAST_CONFIRMED_AGE_MS)return null;
 const hosts=Array.isArray(snapshot.hosts)?snapshot.hosts.filter(h=>h?.node_id==='MINI-PC'):[];
 if(hosts.length!==1||Date.parse(hosts[0].observed_at)!==hostAt)return null;
 // Current quotes are not evidence of the value of historical open positions.
 return paperFinanceSnapshotModel(snapshot,null,now,{lastConfirmed:true,maxLedgerAgeMs:PAPER_FINANCE_LAST_CONFIRMED_AGE_MS});
}

// Original purchase quantity only; not a current position or realized profit.
function paperEntryMark(e,q,at,now){
 const positive=x=>typeof x==='number'&&Number.isFinite(x)&&x>0;
 const t=Date.parse(at);
 if(!e||!q||q.available!==true||e.pair!==q.pair||!positive(e.qty)||!positive(e.ask_eur)||typeof e.fee_eur!=='number'||!Number.isFinite(e.fee_eur)||e.fee_eur<0||!positive(q.bid)||!Number.isFinite(now)||!Number.isFinite(t)||t>now||now-t>90000)return null;
 const cost=e.qty*e.ask_eur,value=e.qty*q.bid,delta=value-cost,percent=delta/cost*100,net=delta-e.fee_eur;
 const estimatedExitFee=e.fee_eur<cost?value*(e.fee_eur/cost):null;
 if(![cost,value,delta,percent,net].every(Number.isFinite)||cost<=0||value<=0||estimatedExitFee!==null&&!Number.isFinite(estimatedExitFee))return null;
 return {bid:q.bid,value,delta,percent,net,estimatedExitFee,estimatedNet:estimatedExitFee===null?null:net-estimatedExitFee,at};
}
if(typeof module!=='undefined'&&module.exports)module.exports={calculatePaperFinance,evaluatePaperFinanceSnapshot,readPaperBudgetCents,paperPurchaseBudgetRemainder,paperEntryMark,nativePaperAccountingLedger,paperNativeQuoteValuation,paperFinanceSnapshotModel,paperFinanceHistoryPoints};
