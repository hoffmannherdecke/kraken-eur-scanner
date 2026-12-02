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
 const positions=[];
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
  purchase+=r.buy_cost_eur;remaining+=r.remaining_cost_eur;released+=r.cash_released_eur;realized+=r.realized_net_pnl_eur;
 }
 if(!same(purchase,a.total_buy_cost_eur)||!same(remaining,a.open_cost_eur)||!same(released,a.cash_released_eur)||!same(realized,a.realized_net_pnl_eur)||!same(a.total_buy_cost_eur,a.open_cost_eur+a.cash_released_eur-a.realized_net_pnl_eur))return null;
 let nativeBudget=null,nativeAvailable=null,nativeSpendable=null;
 if(a.initial_budget_eur===null){
  if(a.available_cash_eur!==null||a.spendable_cash_eur!==null)return null;
 }else{
  if(!nonnegative(a.initial_budget_eur)||!number(a.available_cash_eur)||!nonnegative(a.spendable_cash_eur)||!same(a.available_cash_eur,a.initial_budget_eur-a.total_buy_cost_eur+a.cash_released_eur)||!same(a.spendable_cash_eur,Math.max(0,a.available_cash_eur)))return null;
  nativeBudget=toCents(a.initial_budget_eur);nativeAvailable=toCents(a.available_cash_eur);nativeSpendable=toCents(a.spendable_cash_eur);
  if([nativeBudget,nativeAvailable,nativeSpendable].some(v=>v===null)||Math.abs(a.initial_budget_eur*100-nativeBudget)>0.00001)return null;
 }
 const [purchaseCost,remainingCost,netProceeds,realizedNet]=fields.map(k=>toCents(a[k]));
 if([purchaseCost,remainingCost,netProceeds,realizedNet].some(v=>v===null))return null;
 return {verified:true,accountingKind:a.kind,seriesId:p.seriesId,observedAtMs:p.observedAtMs,purchaseCost,remainingCost,netProceeds,realizedNet,nativeBudget,nativeAvailable,nativeSpendable,openCount,closedCount,profitableClosedCount,positions};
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
if(typeof module!=='undefined'&&module.exports)module.exports={calculatePaperFinance,evaluatePaperFinanceSnapshot,readPaperBudgetCents,paperPurchaseBudgetRemainder,paperEntryMark,nativePaperAccountingLedger};
