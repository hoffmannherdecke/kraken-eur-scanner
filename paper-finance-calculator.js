'use strict';
// App-only arithmetic. Inputs are normalized, verified aggregates supplied by
// the future canonical contract adapter, NOT a Cloud wire format or position ledger.
// All money is integer EUR cents. No source reconstruction or trade decisions.
function calculatePaperFinance(input) {
 const x=input||{}, unknown={available:null,bound:null,value:null,realized:null,unrealized:null,returnPct:null,hitRate:null};
 const cents=n=>Number.isSafeInteger(n)&&n>=0;
 const signed=n=>Number.isSafeInteger(n);
 const time=n=>typeof n==='number'&&Number.isFinite(n);
 const series=typeof x.seriesId==='string'&&/^PAPER-V3-\d{8}T\d{6}Z$/.test(x.seriesId);
 const l=x.ledger, q=x.valuation;
 if(!series||!time(x.readAtMs)||!l||l.verified!==true||l.seriesId!==x.seriesId||!time(l.observedAtMs)||l.observedAtMs>x.readAtMs||!time(x.maxLedgerAgeMs)||x.maxLedgerAgeMs<0||x.readAtMs-l.observedAtMs>x.maxLedgerAgeMs)return unknown;
 if(![l.purchaseCost,l.saleGross,l.saleFees,l.remainingCost,l.openCount].every(cents)||l.remainingCost>l.purchaseCost||(l.openCount===0&&l.remainingCost!==0))return unknown;
 const proceeds=l.saleGross-l.saleFees, realized=proceeds-(l.purchaseCost-l.remainingCost);
 if(!signed(realized))return unknown;
 const budget=cents(x.budget)&&x.budget>0?x.budget:null;
 const available=budget===null?null:budget-l.purchaseCost+proceeds;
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
// Existing read-only Cloud snapshot seam. The supplied adapters must validate the
// future authoritative contract, including all identities and completeness.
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
if(typeof module!=='undefined'&&module.exports)module.exports={calculatePaperFinance,evaluatePaperFinanceSnapshot,readPaperBudgetCents,paperPurchaseBudgetRemainder,paperEntryMark};
