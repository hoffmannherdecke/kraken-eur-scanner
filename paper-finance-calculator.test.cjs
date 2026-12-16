'use strict';
// Synthetic fixtures only. No original position data, no network or writes.
const {test,beforeEach}=require('node:test');
const assert=require('node:assert/strict');
const {calculatePaperFinance:calc,evaluatePaperFinanceSnapshot:evalSnapshot}=require('./paper-finance-calculator.js');
const sid='PAPER-V3-20000101T000000Z';
const base=()=>({seriesId:sid,readAtMs:10000,maxLedgerAgeMs:1000,maxQuoteAgeMs:500,budget:80000,ledger:{verified:true,seriesId:sid,observedAtMs:9500,purchaseCost:10060,saleGross:6000,saleFees:60,remainingCost:5030,openCount:1,closedCount:0,profitableClosedCount:0},valuation:{verified:true,seriesId:sid,ledgerObservedAtMs:9500,coveredOpenCount:1,oldestQuoteAtMs:9800,newestQuoteAtMs:9900,grossValue:6000,estimatedExitFees:36}});
const change=(f)=>{const x=base();f(x);return calc(x);};
test('partial sale, fees, no double count',()=>{const r=calc(base());assert.deepEqual(r,{available:75880,bound:5030,value:6000,realized:910,unrealized:934,returnPct:2.305,hitRate:null});assert.equal(r.available+r.value-36-80000,r.realized+r.unrealized);});
test('stale quote only blocks market values',()=>{const r=change(x=>x.valuation.oldestQuoteAtMs=9000);assert.equal(r.available,75880);assert.equal(r.realized,910);assert.equal(r.value,null);assert.equal(r.unrealized,null);assert.equal(r.returnPct,null);});
test('stale inventory blocks all',()=>assert.ok(Object.values(change(x=>x.ledger.observedAtMs=8000)).every(v=>v===null)));
test('unverified inventory blocks all',()=>assert.ok(Object.values(change(x=>x.ledger.verified=false)).every(v=>v===null)));
test('wrong series or live mode blocks all',()=>{for(const s of ['PAPER-V3-20000102T000000Z','LIVE'])assert.ok(Object.values(change(x=>x.seriesId=s)).every(v=>v===null));});
test('missing or incomplete valuation preserves cost basis',()=>{for(const f of [x=>delete x.valuation,x=>x.valuation.coveredOpenCount=0,x=>x.valuation.ledgerObservedAtMs=9499,x=>x.valuation.newestQuoteAtMs=10001,x=>x.valuation.verified=false]){const r=change(f);assert.equal(r.value,null);assert.equal(r.bound,5030);}});
test('unknown exit fee does not hide gross market value',()=>{const r=change(x=>delete x.valuation.estimatedExitFees);assert.equal(r.value,6000);assert.equal(r.unrealized,null);});
test('budget update does not modify results',()=>{const r=change(x=>x.budget=90000);assert.equal(r.available,85880);assert.equal(r.realized,910);assert.equal(r.unrealized,934);});
test('missing budget leaves independent values intact',()=>{const r=change(x=>delete x.budget);assert.equal(r.available,null);assert.equal(r.returnPct,null);assert.equal(r.realized,910);});
test('negative cash not clamped',()=>assert.equal(change(x=>x.budget=100).available,-4020));
test('verified empty inventory and loss',()=>{const r=change(x=>{Object.assign(x.ledger,{remainingCost:0,openCount:0,saleGross:9900,saleFees:0,closedCount:1,profitableClosedCount:0});delete x.valuation;});assert.equal(r.value,0);assert.equal(r.unrealized,0);assert.equal(r.realized,-160);assert.equal(r.hitRate,0);});
test('zero cost does not prove empty positions',()=>{const r=change(x=>{x.ledger.remainingCost=0;delete x.valuation;});assert.equal(r.value,null);});
test('invalid costs rejected',()=>{for(const f of [x=>x.ledger.remainingCost=10061,x=>x.ledger.saleFees=-1,x=>x.ledger.purchaseCost=1.2,x=>x.ledger.saleGross=Infinity])assert.ok(Object.values(change(f)).every(v=>v===null));});
test('hit rate only counts verified closed outcomes',()=>{assert.equal(change(x=>{x.ledger.closedCount=4;x.ledger.profitableClosedCount=3;}).hitRate,75);assert.equal(change(x=>{x.ledger.closedCount=1;x.ledger.profitableClosedCount=2;}).hitRate,null);});
test('unknown freshness policy fails closed',()=>{assert.equal(change(x=>delete x.maxQuoteAgeMs).value,null);assert.equal(change(x=>delete x.maxLedgerAgeMs).bound,null);});
test('contradictory empty inventory rejected',()=>assert.ok(Object.values(change(x=>x.ledger.openCount=0)).every(v=>v===null)));
const snapshot=()=>({read_at:new Date(10000).toISOString(),series:[{series_id:sid,status:'active'}],paper_budget:{kind:'PAPER_APP_BUDGET_V1',series_id:sid,read_at:new Date(10000).toISOString(),currency:'EUR',source:'OWNER_CONFIGURED_PAPER',real_money:false,amount_eur:800}});
const policy={maxLedgerAgeMs:1000,maxQuoteAgeMs:500}, adapters={ledger:()=>base().ledger,valuation:()=>base().valuation};
test('existing snapshot budget feeds isolated adapter',()=>assert.deepEqual(evalSnapshot(snapshot(),adapters,policy),calc(base())));
test('missing authoritative adapter fails closed',()=>assert.ok(Object.values(evalSnapshot(snapshot(),{},policy)).every(v=>v===null)));
test('quote adapter failure does not invalidate ledger',()=>{const r=evalSnapshot(snapshot(),{...adapters,valuation:()=>{throw Error('fixture');}},policy);assert.equal(r.value,null);assert.equal(r.available,75880);});
test('malformed or live budget never becomes paper cash',()=>{const s=snapshot();s.paper_budget.real_money=true;const r=evalSnapshot(s,adapters,policy);assert.equal(r.available,null);assert.equal(r.realized,910);});
test('inactive or multiple series fail closed',()=>{const s=snapshot();s.series.push(s.series[0]);assert.ok(Object.values(evalSnapshot(s,adapters,policy)).every(v=>v===null));});

// UI integration tests: use ONLY isolated synthetic snapshot and injected purchase
// aggregate; the production adapter is deliberately empty and never reads these fixtures.
const {readPaperBudgetCents,paperPurchaseBudgetRemainder}=require('./paper-finance-calculator.js');
const fs=require('node:fs'),path=require('node:path');
const tradeSource=fs.readFileSync(path.join(__dirname,'trade-view.js'),'utf8');
const calcSource=fs.readFileSync(path.join(__dirname,'paper-finance-calculator.js'),'utf8');
const htmlSource=fs.readFileSync(path.join(__dirname,'index.html'),'utf8');
function el(tag,txt,cls){return {tag,txt,className:cls||'',children:[],append(...x){this.children.push(...x);},replaceChildren(...x){this.children=x;}};}
function panel(...c){const x=el('div',undefined,'panel');x.append(...c);return x;}
const ui=new Function('el','panel','time','detail',calcSource+'\n'+tradeSource+'\nreturn {paperFinanceSummary,paperFinancePositionView,resetPaperFinanceCache,paperFinanceOverview,paperReceiptAccountingContext,paperReceiptAccountingMatch,paperTradeReceiptCard};')(el,panel,x=>x,(l,t)=>el(l,t));
beforeEach(()=>ui.resetPaperFinanceCache());
const flatten=x=>[x,...x.children.flatMap(flatten)];
const texts=x=>flatten(x).map(n=>n.txt).filter(Boolean);
const purchases={entry_cash_out_eur:251.50,entry_notional_eur:250,entry_fees_eur:1.50,entry_count:5};
const unknownText='Nicht belegt';
const uiText=(s,current=true,f=purchases)=>texts(ui.paperFinanceSummary(s,current,f));
test('central budget parser and exact cent remainder',()=>{assert.equal(readPaperBudgetCents(snapshot()),80000);assert.equal(paperPurchaseBudgetRemainder(80000,251.5),54850);assert.equal(paperPurchaseBudgetRemainder(20000,251.5),-5150);});
test('invalid or unknown budget never falls back to 800',()=>{for(const bad of [null,0,-1,800.001,'800',Infinity]){const s=snapshot();s.paper_budget.amount_eur=bad;assert.equal(readPaperBudgetCents(s),null);assert.ok(!uiText(s).some(t=>t.includes('800,00')||t.includes('548,50')));}});
test('budget wrong series, invalid series syntax or time rejected',()=>{for(const f of [s=>s.paper_budget.series_id='PAPER-V3-other',s=>{s.series[0].series_id='PAPER-V3-invalid';s.paper_budget.series_id=s.series[0].series_id;},s=>s.paper_budget.read_at='old',s=>s.paper_budget.real_money=true]){const s=snapshot();f(s);assert.equal(readPaperBudgetCents(s),null);}});
test('UI uses dynamic configured budget and current purchases',()=>{const s=snapshot();assert.ok(uiText(s).some(t=>t.includes('548,50')));s.paper_budget.amount_eur=1000;assert.ok(uiText(s).some(t=>t.includes('748,50')));assert.ok(uiText(s,true,{...purchases,entry_cash_out_eur:301.50}).some(t=>t.includes('698,50')));});
test('invalid purchase remainder stays unknown',()=>{for(const x of [null,undefined,-1,Infinity,Number.MAX_SAFE_INTEGER])assert.equal(paperPurchaseBudgetRemainder(80000,x),null);assert.ok(!uiText(snapshot(),true,null).some(t=>t.includes('548,50')));});
test('no canonical adapter means all position results remain unknown',()=>{const s=snapshot();s.ledger=base().ledger;s.valuation=base().valuation;s.paper_positions={verified:true};assert.ok(Object.values(ui.paperFinancePositionView(s,true)).every(x=>x===null));const view=ui.paperFinanceSummary(s,true,purchases);const cells=flatten(view).filter(x=>x.className==='paper-finance-unknown-item');assert.equal(cells.length,11);assert.ok(cells.slice(1).every(x=>x.children[1].txt===unknownText));});
test('stale Cloud snapshot cannot produce current positions',()=>{assert.equal(ui.paperFinancePositionView(snapshot(),false),null);assert.ok(uiText(snapshot(),false).some(t=>t.includes('nicht aktuell')));});
test('existing purchase display survives missing budget',()=>{const s=snapshot();delete s.paper_budget;const t=uiText(s);assert.ok(t.some(v=>v.includes('251,50')));assert.ok(t.includes('Budgetkonfiguration fehlt oder ist ungültig'));});
test('production loads calculator before trade view and never test file',()=>{const a=htmlSource.indexOf('src="./paper-finance-calculator.js?v=0.18.33"'),b=htmlSource.indexOf('src="./trade-view.js?v=0.18.34"');assert.ok(a>=0&&b>a);assert.ok(htmlSource.includes('Version 0.18.35'));assert.ok(!/<script[^>]+(?:test\.cjs|fixture)/i.test(htmlSource));});

const {paperEntryMark}=require('./paper-finance-calculator.js');
const quoteAt=new Date(100000).toISOString(),entry={pair:'TEST/EUR',qty:100,ask_eur:.5,fee_eur:.3},bid={pair:'TEST/EUR',available:true,bid:.55};
test('original quantity value and both fee estimates',()=>{const r=paperEntryMark(entry,bid,quoteAt,100000);assert.equal(Math.round(r.value*100),5500);assert.equal(Math.round(r.delta*100),500);assert.equal(Math.round(r.percent*100),1000);assert.equal(Math.round(r.net*100),470);assert.equal(Math.round(r.estimatedNet*100),437);});
test('loss and actual bid not last price',()=>{const r=paperEntryMark(entry,{...bid,bid:.45,last:99},quoteAt,100000);assert.equal(Math.round(r.delta*100),-500);assert.equal(Math.round(r.net*100),-530);});
test('stale future foreign missing invalid quotes fail closed',()=>{for(const q of [null,{...bid,pair:'OTHER/EUR'},{...bid,bid:0},{...bid,bid:Infinity},{...bid,available:false}])assert.equal(paperEntryMark(entry,q,quoteAt,100000),null);assert.equal(paperEntryMark(entry,bid,quoteAt,190001),null);assert.equal(paperEntryMark(entry,bid,quoteAt,99999),null);});
test('invalid receipt fails closed',()=>{for(const e of [{...entry,qty:0},{...entry,ask_eur:0},{...entry,fee_eur:null},{...entry,fee_eur:-1}])assert.equal(paperEntryMark(e,bid,quoteAt,100000),null);});
test('valuation never substitutes a remaining quantity',()=>{assert.equal(Math.round(paperEntryMark({...entry,remainingQty:1},bid,quoteAt,100000).value*100),5500);});
const quoteSource=fs.readFileSync(path.join(__dirname,'quotes-view.js'),'utf8');
const receiptSource=fs.readFileSync(path.join(__dirname,'receipt-overview.js'),'utf8');
const quoteApi=new Function('$','document',quoteSource+'\nreturn {quotePairs,quoteRows};')(()=>({addEventListener(){}}),{querySelectorAll:()=>[]});
test('receipt pairs prioritized and bounded, market behavior preserved',()=>{const s={series:[{status:'active'}],decisions:[{pair:'OLD/EUR'}]};assert.deepEqual(quoteApi.quotePairs(s),['BTC/EUR','ETH/EUR','SOL/EUR','OLD/EUR']);const p=Array.from({length:20},(_,i)=>'C'+i+'/EUR');assert.deepEqual(quoteApi.quotePairs(s,['INVALID',p[0],...p]),p.slice(0,15));});
test('quote data rejects crossed bid and ask',()=>{const map=new Map([['TEST/EUR','TESTEUR']]);assert.equal(quoteApi.quoteRows({error:[],result:{TESTEUR:{c:['.5'],b:['.55'],a:['.54']}}},['TEST/EUR'],map)[0].available,false);});
test('both receipt views use current state, one shared quote feed and no tests loaded',()=>{assert.ok(tradeSource.includes('paperTradeReceiptCard(d,finance,current,accounting)'));assert.ok(receiptSource.includes('paperTradeReceiptCard(d,finance,current,accounting)'));assert.ok(!quoteSource.includes('paperEntryMark('));assert.ok(quoteSource.includes('paperFinanceRefreshVisible()'));assert.ok(quoteSource.includes("krakenPublic('Ticker'"));assert.ok(htmlSource.includes('quotes-view.js?v=0.18.34'));assert.ok(htmlSource.includes('receipt-overview.js?v=0.18.34'));});

// Native original-journal accounting contract fixtures; never production data.
const {nativePaperAccountingLedger:nativeLedger}=require('./paper-finance-calculator.js');
const provenance={verified:true,seriesId:sid,observedAtMs:9500};
const nativeAccounting=()=>({
 kind:'V3_PAPER_POSITION_ACCOUNTING_V1',complete:true,paper_only:true,real_money_actions:false,
 ledger_scope:'LOCAL_ORIGINAL_JOURNAL',cloud_inventory_verified:false,cloud_trade_ack_complete:true,
 initial_budget_eur:800,available_cash_eur:749.1,spendable_cash_eur:749.1,open_cost_eur:50.3,
 realized_net_pnl_eur:-.6,cash_released_eur:49.7,total_buy_cost_eur:100.6,
 positions:{
  open:{pair:'TEST/EUR',buy_cost_eur:100.6,remaining_cost_eur:50.3,remaining_qty:25,realized_net_pnl_eur:-.6,cash_released_eur:49.7,trade_cloud_acked:true,position_status:'OPEN',partial_filled:true}
 }
});
test('native contract maps actual net cash and rest quantities without inventing sale fees',()=>{
 const l=nativeLedger(nativeAccounting(),provenance);
 assert.equal(l.purchaseCost,10060);assert.equal(l.remainingCost,5030);assert.equal(l.netProceeds,4970);assert.equal(l.realizedNet,-60);
 assert.equal(l.nativeAvailable,74910);assert.equal(l.nativeSpendable,74910);assert.equal(l.openCount,1);assert.equal(l.positions[0].remainingQty,25);assert.equal(l.saleGross,undefined);assert.equal(l.saleFees,undefined);
 const r=calc({...base(),ledger:l});
 assert.equal(r.available,74910);assert.equal(r.bound,5030);assert.equal(r.realized,-60);assert.equal(r.unrealized,934);
});
test('native contract flows through existing snapshot adapter and does not invent a quote',()=>{
 const r=evalSnapshot(snapshot(),{ledger:()=>nativeLedger(nativeAccounting(),provenance)},policy);
 assert.equal(r.available,74910);assert.equal(r.realized,-60);assert.equal(r.value,null);assert.equal(r.unrealized,null);assert.equal(r.returnPct,null);
});
test('native contract fails closed on incomplete or unacknowledged inventory and unknown provenance',()=>{
 for(const patch of [{complete:false},{paper_only:false},{real_money_actions:true},{cloud_trade_ack_complete:false},{ledger_scope:'OTHER'},{cloud_inventory_verified:true},{positions:[]},{positions:{}},{positions:null},{open_cost_eur:51},{cash_released_eur:99},{available_cash_eur:800},{spendable_cash_eur:800}]){
  assert.equal(nativeLedger({...nativeAccounting(),...patch},provenance),null);
 }
 const a=nativeAccounting();a.positions.open.trade_cloud_acked=false;assert.equal(nativeLedger(a,provenance),null);
 for(const p of [null,{...provenance,verified:false},{...provenance,seriesId:'LIVE'},{...provenance,observedAtMs:null}])assert.equal(nativeLedger(nativeAccounting(),p),null);
});
test('native ledger is subject to existing same-series and freshness checks',()=>{
 for(const p of [{...provenance,seriesId:'PAPER-V3-20000102T000000Z'},{...provenance,observedAtMs:8000},{...provenance,observedAtMs:10001}]){
  const r=calc({...base(),ledger:nativeLedger(nativeAccounting(),p)});assert.ok(Object.values(r).every(v=>v===null));
 }
});
test('native budget mismatch or missing opening budget cannot claim available cash or return',()=>{
 const l=nativeLedger(nativeAccounting(),provenance);
 const mismatch=calc({...base(),ledger:l,budget:90000});assert.equal(mismatch.available,null);assert.equal(mismatch.returnPct,null);assert.equal(mismatch.realized,-60);
 const a={...nativeAccounting(),initial_budget_eur:null,available_cash_eur:null,spendable_cash_eur:null};
 const r=calc({...base(),ledger:nativeLedger(a,provenance)});assert.equal(r.available,null);assert.equal(r.realized,-60);
});
test('native closed position includes partial and final results once, hit rate counts only closed positions',()=>{
 const a=nativeAccounting();
 a.positions.closed={pair:'OTHER/EUR',buy_cost_eur:50.3,remaining_cost_eur:0,remaining_qty:0,realized_net_pnl_eur:2,cash_released_eur:52.3,trade_cloud_acked:true,position_status:'CLOSED',partial_filled:true};
 Object.assign(a,{total_buy_cost_eur:150.9,cash_released_eur:102,realized_net_pnl_eur:1.4,available_cash_eur:751.1,spendable_cash_eur:751.1});
 const l=nativeLedger(a,provenance);assert.equal(l.closedCount,1);assert.equal(l.profitableClosedCount,1);assert.equal(l.openCount,1);const r=calc({...base(),ledger:l});assert.equal(r.hitRate,100);assert.equal(r.realized,140);assert.equal(r.available,75110);
});
test('native verified empty inventory needs no quote',()=>{
 const a={...nativeAccounting(),positions:{},open_cost_eur:0,total_buy_cost_eur:0,cash_released_eur:0,realized_net_pnl_eur:0,available_cash_eur:800,spendable_cash_eur:800};
 const r=calc({...base(),ledger:nativeLedger(a,provenance),valuation:null});assert.equal(r.available,80000);assert.equal(r.value,0);assert.equal(r.unrealized,0);assert.equal(r.returnPct,0);
});
test('native fractional EUR totals are rounded independently without changing native realized result',()=>{
 const a=nativeAccounting();
 Object.assign(a.positions.open,{buy_cost_eur:100.604,remaining_cost_eur:50.306,cash_released_eur:49.704,realized_net_pnl_eur:-.594});
 Object.assign(a,{total_buy_cost_eur:100.604,open_cost_eur:50.306,cash_released_eur:49.704,realized_net_pnl_eur:-.594,available_cash_eur:749.1,spendable_cash_eur:749.1});
 const r=calc({...base(),ledger:nativeLedger(a,provenance),valuation:null});assert.equal(r.realized,-59);assert.equal(r.available,74910);assert.equal(r.bound,5031);
});

// Real transport is never inferred from partial Cloud receipts. The following
// synthetic envelopes exercise the App's new authenticated read boundary only.
const {paperFinanceSnapshotModel:fullFinance,paperNativeQuoteValuation:nativeValuation,paperFinanceHistoryPoints:historyPoints}=require('./paper-finance-calculator.js');
const nativeTransport=()=>{
 const s=snapshot();s.series[0].started_at=new Date(5000).toISOString();
 s.paper_position_accounting={verified:true,source:'LOCAL_ORIGINAL_JOURNAL',series_id:sid,read_at:s.read_at,observed_at:new Date(9500).toISOString(),accounting:nativeAccounting(),execution_costs:{verified:true,fee_rate:.006,slippage_rate:.0008}};
 return s;
};
const nativeCache=()=>({at:new Date(9900).toISOString(),rows:[{pair:'TEST/EUR',available:true,bid:2.4}]});
test('native transport displays net rest-position value, realized and unrealized results without double counting',()=>{
 const m=fullFinance(nativeTransport(),nativeCache(),10000,policy);
 assert.equal(m.netValue,5959);assert.equal(m.result.realized,-60);assert.equal(m.result.unrealized,929);assert.equal(m.outcome,869);assert.equal(m.total,80869);assert.equal(m.spendable,74910);assert.equal(m.ledger.positionRows[0].remainingQty,25);
});
test('missing, foreign, stale or unverified native transport never yields current financial results',()=>{
 assert.equal(fullFinance(snapshot(),nativeCache(),10000,policy),null);
 for(const patch of [{verified:false},{source:'RECEIPTS_ONLY'},{series_id:'PAPER-V3-20000102T000000Z'},{read_at:'old'},{observed_at:new Date(8000).toISOString()},{observed_at:new Date(10001).toISOString()}]){
  const s=nativeTransport();Object.assign(s.paper_position_accounting,patch);assert.equal(fullFinance(s,nativeCache(),10000,policy),null);
 }
 const s=nativeTransport();s.paper_position_accounting.accounting.cloud_trade_ack_complete=false;assert.equal(fullFinance(s,nativeCache(),10000,policy),null);
});
test('missing, stale, duplicate or incomplete quotes preserve native cash and cost but never imply current net asset value',()=>{
 for(const cache of [null,{...nativeCache(),stale:true},{...nativeCache(),at:new Date(9000).toISOString()},{...nativeCache(),rows:[]},{...nativeCache(),rows:[...nativeCache().rows,...nativeCache().rows]}]){
  const m=fullFinance(nativeTransport(),cache,10000,policy);
  assert.equal(m.result.available,74910);assert.equal(m.result.bound,5030);assert.equal(m.result.realized,-60);assert.equal(m.netValue,null);assert.equal(m.total,null);assert.equal(m.outcome,null);
 }
});
test('unknown Paper exit cost policy is not replaced with guessed rates',()=>{
 const s=nativeTransport();delete s.paper_position_accounting.execution_costs;
 const m=fullFinance(s,nativeCache(),10000,policy);assert.equal(m.result.value,6000);assert.equal(m.netValue,null);assert.equal(m.result.unrealized,null);assert.equal(m.total,null);
});
test('budget mismatch retains independently verified results but blocks total asset and return',()=>{
 const s=nativeTransport();s.paper_budget.amount_eur=900;
 const m=fullFinance(s,nativeCache(),10000,policy);
 assert.equal(m.spendable,null);assert.equal(m.result.returnPct,null);assert.equal(m.total,null);assert.equal(m.result.realized,-60);
});
test('historical capital curve requires actual complete same-series equity observations from series start',()=>{
 const s=nativeTransport(),e=s.paper_position_accounting;assert.equal(historyPoints(s,e,10000),null);
 e.history={verified:true,complete:true,series_id:sid,points:[{observed_at:new Date(5000).toISOString(),equity_eur:800,budget_eur:800},{observed_at:new Date(9000).toISOString(),equity_eur:798,budget_eur:800}]};
 assert.equal(historyPoints(s,e,10000).length,2);
 for(const patch of [{complete:false},{verified:false},{series_id:'other'},{points:[e.history.points[1]]},{points:[...e.history.points,{...e.history.points[1]}]}])assert.equal(historyPoints(s,{...e,history:{...e.history,...patch}},10000),null);
});
test('remaining-position quote valuation uses all open positions, not original purchase quantities',()=>{
 const l=nativeLedger(nativeAccounting(),provenance);
 const m=nativeValuation(l,nativeCache(),{verified:true,fee_rate:.006,slippage_rate:.0008},10000,500);
 assert.equal(m.grossValue,6000);assert.equal(m.estimatedExitFees,41);assert.equal(m.coveredOpenCount,1);
});
test('finance UI presents central net result and preserves details without fabricating a historical chart',()=>{
 const p=ui.paperFinanceSummary(nativeTransport(),true,purchases,nativeCache(),10000),t=texts(p);
 assert.ok(t.includes('Aktuelles Gesamtergebnis'));
 assert.ok(t.some(v=>v.includes('8,69')));assert.ok(t.some(v=>v.includes('808,69')));assert.ok(t.some(v=>v.includes('749,10')));assert.ok(t.some(v=>v.includes('59,59')));
 assert.ok(t.some(v=>v.includes('Historische Nettovermögensstände seit Serienstart nicht belegt')));
});

// PR826 refinement: the accepted design is the six primary values, chart,
// then all other financial fields. Existing tests remain unchanged.
test('PR826 layout primary six fields before history; neutral amounts are not missing',()=>{
 const p=ui.paperFinanceSummary(nativeTransport(),true,purchases,nativeCache(),10000);
 const grids=flatten(p).filter(n=>n.className==='paper-finance-unknown paper-finance-summary-grid');
 assert.equal(grids.length,2);
 assert.deepEqual(grids[0].children.map(n=>n.children[0].txt),['Startkapital','Aktuelles Gesamtvermögen','Realisiertes Nettoergebnis','Unrealisiertes Nettoergebnis','Frei verfügbares Kapital','Aktueller Positionswert (netto)']);
 assert.equal(grids[0].children[0].children[1].className,'');
 assert.equal(grids[0].children[1].children[1].className,'');
 assert.equal(grids[1].children[0].children[0].txt,'Aktuell gebundenes Kapital');
 assert.ok(p.children.indexOf(grids[0])<p.children.findIndex(n=>n.className==='paper-finance-history'));
 assert.ok(p.children.findIndex(n=>n.className==='paper-finance-history')<p.children.findIndex(n=>n.className==='paper-finance-additional'));
});
test('PR826 layout distinguishes unavailable return denominator from known net outcome',()=>{
 const s=nativeTransport();s.paper_budget.amount_eur=900;
 const p=ui.paperFinanceSummary(s,true,purchases,nativeCache(),10000),t=texts(p);
 assert.ok(t.some(v=>v.includes('8,69')));assert.ok(t.includes('Gesamtrendite: Budgetabgleich fehlt'));
});
test('PR826 shared quote selection covers all finance pairs within one explicit bound',()=>{
 const select=new Function('$','document','PAPER_FINANCE_QUOTE_PAIR_LIMIT',quoteSource+'\nreturn financeQuoteSelection;')(()=>({addEventListener(){}}),{querySelectorAll:()=>[]},50);
 const s={series:[{status:'active'}],decisions:[]};
 for(const n of [1,20,50]){
  const pairs=Array.from({length:n},(_,i)=>'C'+i+'/EUR'),selected=select(s,pairs,['OLD/EUR'],false);
  assert.ok(pairs.every(p=>selected.includes(p)));assert.ok(selected.length<=50);
 }
 assert.deepEqual(select(s,['C1/EUR','C1/EUR'],['OLD/EUR'],false),['C1/EUR','OLD/EUR']);
});
test('PR826 quote selection over capacity fails explicitly without disrupting market or receipt view',()=>{
 const select=new Function('$','document','PAPER_FINANCE_QUOTE_PAIR_LIMIT',quoteSource+'\nreturn financeQuoteSelection;')(()=>({addEventListener(){}}),{querySelectorAll:()=>[]},50);
 const s={series:[{status:'active'}],decisions:[]},pairs=Array.from({length:51},(_,i)=>'C'+i+'/EUR');
 assert.deepEqual(select(s,pairs,['OLD/EUR'],false),['OLD/EUR']);
 assert.deepEqual(select(s,['C1/EUR'],['OLD/EUR'],true),['BTC/EUR','ETH/EUR','SOL/EUR']);
 assert.deepEqual(select({...s,series:[]},['C1/EUR'],['OLD/EUR'],false),[]);
});


test('shared adjustable native budget and current App budget must agree',()=>{const s=nativeTransport(),a=s.paper_position_accounting.accounting;Object.assign(a,{initial_budget_eur:null,configured_paper_budget_eur:800,paper_budget:{kind:'PAPER_APP_BUDGET_V1',series_id:sid,read_at:s.paper_position_accounting.observed_at,currency:'EUR',amount_eur:800,source:'OWNER_CONFIGURED_PAPER',real_money:false}});let m=fullFinance(s,nativeCache(),10000,policy);assert.equal(m.result.available,74910);assert.equal(m.spendable,74910);assert.equal(m.total,80869);s.paper_budget.amount_eur=900;m=fullFinance(s,nativeCache(),10000,policy);assert.equal(m.result.available,null);assert.equal(m.total,null);for(const patch of [{series_id:'OTHER'},{amount_eur:801},{real_money:true},{read_at:new Date(10001).toISOString()}]){const old=a.paper_budget;a.paper_budget={...old,...patch};assert.equal(fullFinance(s,nativeCache(),10000,policy),null);a.paper_budget=old;}a.spendable_cash_eur=750;assert.equal(fullFinance(s,nativeCache(),10000,policy),null);});

// Open portfolio is distinct from historical closed rows and remains discoverable when data are absent.
test('portfolio contains only open verified positions, with current net change',()=>{
 const p=ui.paperFinanceSummary(nativeTransport(),true,purchases,nativeCache(),10000);
 const portfolio=flatten(p).find(n=>n.className.includes('paper-finance-portfolio'));
 const closed=flatten(p).find(n=>n.className.includes('paper-finance-closed'));
 assert.ok(portfolio&&closed);
 assert.equal(portfolio.children[0].txt,'Portfolio · Offene Positionen (1)');
 assert.equal(flatten(portfolio).filter(n=>n.className==='paper-finance-position-row').length,1);
 assert.ok(texts(portfolio).some(t=>t.includes('TEST/EUR · Offen')));
 assert.ok(texts(portfolio).some(t=>t.includes('Unrealisiertes Nettoergebnis: +9,29')));
 assert.ok(!texts(portfolio).some(t=>t.includes('· Geschlossen')));
 assert.ok(!texts(closed).some(t=>t.includes('· Offen')));
});
test('portfolio remains clickable without original inventory, no guessed positions',()=>{
 for(const current of [true,false]){
  const p=ui.paperFinanceSummary(snapshot(),current,purchases,nativeCache(),10000);
  const portfolio=flatten(p).find(n=>n.className.includes('paper-finance-portfolio'));
  assert.equal(portfolio.tag,'details');assert.equal(portfolio.children[0].txt,'Portfolio · Offene Positionen (nicht belegt)');
  assert.equal(flatten(portfolio).filter(n=>n.className==='paper-finance-position-row').length,0);
 }
});
test('verified holdings without quotes display inventory but no net development',()=>{
 const p=ui.paperFinanceSummary(nativeTransport(),true,purchases,null,10000);
 const portfolio=flatten(p).find(n=>n.className.includes('paper-finance-portfolio'));
 assert.ok(texts(portfolio).some(t=>t.includes('TEST/EUR · Offen')));
 assert.ok(texts(portfolio).includes('Unrealisiertes Nettoergebnis: Nicht belegt'));
});
test('mixed ledger shows closed rows separately; negative open performance remains red',()=>{
 const s=nativeTransport(),a=s.paper_position_accounting.accounting;
 a.positions.closed={pair:'OTHER/EUR',buy_cost_eur:50.3,remaining_cost_eur:0,remaining_qty:0,realized_net_pnl_eur:2,cash_released_eur:52.3,trade_cloud_acked:true,position_status:'CLOSED',partial_filled:true};
 Object.assign(a,{total_buy_cost_eur:150.9,cash_released_eur:102,realized_net_pnl_eur:1.4,available_cash_eur:751.1,spendable_cash_eur:751.1});
 const q=nativeCache();q.rows[0].bid=1.8;
 const p=ui.paperFinanceSummary(s,true,purchases,q,10000);
 const portfolio=flatten(p).find(n=>n.className.includes('paper-finance-portfolio'));
 const closed=flatten(p).find(n=>n.className.includes('paper-finance-closed'));
 assert.ok(!texts(portfolio).some(t=>t.includes('OTHER/EUR')));
 assert.ok(texts(closed).some(t=>t.includes('OTHER/EUR · Geschlossen')));
 assert.ok(flatten(portfolio).some(n=>n.className==='finance-loss'&&n.txt.includes('Unrealisiertes Nettoergebnis: -')));
});
test('verified empty portfolio is zero, not missing',()=>{
 const s=nativeTransport(),a=s.paper_position_accounting.accounting;
 Object.assign(a,{positions:{},open_cost_eur:0,total_buy_cost_eur:0,cash_released_eur:0,realized_net_pnl_eur:0,available_cash_eur:800,spendable_cash_eur:800});
 const p=ui.paperFinanceSummary(s,true,purchases,null,10000);
 const portfolio=flatten(p).find(n=>n.className.includes('paper-finance-portfolio'));
 assert.equal(portfolio.children[0].txt,'Portfolio · Offene Positionen (0)');
 assert.ok(texts(portfolio).includes('Bestätigter Bestand: keine offenen Positionen.'));
});

test('last confirmed open inventory bridges a gap, with original timestamp and stale marker',()=>{
 const s=nativeTransport();
 ui.paperFinanceSummary(s,true,purchases,nativeCache(),10000);
 const gap={...s,paper_position_accounting:null};
 let t=texts(ui.paperFinanceSummary(gap,true,purchases,null,11000));
 assert.ok(t.some(x=>x.includes('Übertragungslücke')));
 assert.ok(t.some(x=>x.includes('Zuletzt bestätigte offene Positionen (1)')));
 assert.ok(t.some(x=>x.includes(s.paper_position_accounting.observed_at)));
 t=texts(ui.paperFinanceSummary(gap,true,purchases,null,200000));
 assert.ok(t.some(x=>x.includes('Veraltet')));
 assert.ok(t.some(x=>x.includes('Letztes bestätigtes Gesamtergebnis')));
 assert.ok(!t.includes('Aktuelles Gesamtergebnis'));
});
test('new verified complete sale overrides cached open position; cache clears on logout or series change',()=>{
 const s=nativeTransport();ui.paperFinanceSummary(s,true,purchases,nativeCache(),10000);
 const sold=nativeTransport(),a=sold.paper_position_accounting.accounting;
 Object.assign(a,{positions:{},open_cost_eur:0,total_buy_cost_eur:0,cash_released_eur:0,realized_net_pnl_eur:0,available_cash_eur:800,spendable_cash_eur:800});
 let t=texts(ui.paperFinanceSummary(sold,true,purchases,null,10000));
 assert.ok(t.includes('Portfolio · Offene Positionen (0)'));
 const gap={...sold,paper_position_accounting:null};
 t=texts(ui.paperFinanceSummary(gap,true,purchases,null,11000));
 assert.ok(t.includes('Portfolio · Zuletzt bestätigte offene Positionen (0)'));
 ui.resetPaperFinanceCache();
 t=texts(ui.paperFinanceSummary(gap,true,purchases,null,11000));
 assert.ok(t.includes('Portfolio · Offene Positionen (nicht belegt)'));
 ui.paperFinanceSummary(s,true,purchases,nativeCache(),10000);
 t=texts(ui.paperFinanceSummary({...gap,series:[{series_id:'PAPER-V3-20000102T000000Z',status:'active'}]},true,purchases,null,11000));
 assert.ok(t.includes('Portfolio · Offene Positionen (nicht belegt)'));
});

test('invalid current envelope cannot be masked as a gap; fresh original data replaces previous values',()=>{
 const s=nativeTransport();ui.paperFinanceSummary(s,true,purchases,nativeCache(),10000);
 const bad=nativeTransport();bad.paper_position_accounting.accounting.cloud_trade_ack_complete=false;
 let t=texts(ui.paperFinanceSummary(bad,true,purchases,null,11000));
 assert.ok(t.includes('Portfolio · Offene Positionen (nicht belegt)'));
 const partial=nativeTransport(),a=partial.paper_position_accounting.accounting,p=a.positions[Object.keys(a.positions)[0]];
 Object.assign(p,{remaining_qty:10,remaining_cost_eur:20.12,cash_released_eur:80.48,realized_net_pnl_eur:0});
 Object.assign(a,{open_cost_eur:20.12,cash_released_eur:80.48,realized_net_pnl_eur:0,available_cash_eur:779.88,spendable_cash_eur:779.88});
 t=texts(ui.paperFinanceSummary(partial,true,purchases,null,10000));
 assert.ok(t.some(x=>x.includes('Restmenge: 10')));
 assert.ok(t.includes('Portfolio · Offene Positionen (1)'));
 const gap={...partial,paper_position_accounting:null};
 t=texts(ui.paperFinanceSummary(gap,true,purchases,null,11000));
 assert.ok(t.some(x=>x.includes('Restmenge: 10')));
});

test('overview tile uses the same verified model and shared open-position rows',()=>{
 const s=nativeTransport(),m=fullFinance(s,nativeCache(),10000,policy);
 const tile=ui.paperFinanceOverview(s,true,nativeCache(),10000);
 const t=texts(tile);
 assert.ok(t.includes('Portfolio')&&t.includes('1 offene Position'));
 assert.ok(t.some(x=>x.includes('59,59'))&&t.some(x=>x.includes('50,30')));
 assert.ok(t.some(x=>x.includes('+9,29'))&&t.some(x=>x.includes('+18,47')));
 assert.equal(m.unrealizedPct,m.result.unrealized/m.result.bound*100);
 assert.ok(flatten(tile).some(n=>n.className.includes('finance-profit')&&n.txt?.includes('+9,29')));
 const detail=flatten(tile).find(n=>n.className==='paper-finance-position-row');
 const full=ui.paperFinanceSummary(s,true,purchases,nativeCache(),10000);
 assert.deepEqual(texts(detail),texts(flatten(full).find(n=>n.className==='paper-finance-position-row')));
 assert.ok(detail.children.some(n=>n.txt?.includes('Teilverkauf')));
});
test('overview tile distinguishes unavailable quotes, missing inventory and verified empty',()=>{
 const s=nativeTransport();
 let t=texts(ui.paperFinanceOverview(s,true,null,10000));
 assert.ok(t.includes('1 offene Position')&&t.some(x=>x.includes('Nettobewertung nicht belegt')));
 assert.ok(t.includes('Nicht belegt'));
 assert.equal(fullFinance(s,null,10000,policy).unrealizedPct,null);
 ui.resetPaperFinanceCache();
 t=texts(ui.paperFinanceOverview({...s,paper_position_accounting:null},true,null,10000));
 assert.ok(t.includes('Bestand nicht belegt')&&!t.includes('0 offene Positionen'));
 const a=s.paper_position_accounting.accounting;
 Object.assign(a,{positions:{},open_cost_eur:0,total_buy_cost_eur:0,cash_released_eur:0,realized_net_pnl_eur:0,available_cash_eur:800,spendable_cash_eur:800});
 t=texts(ui.paperFinanceOverview(s,true,null,10000));
 assert.ok(t.includes('0 offene Positionen')&&t.includes('Bestätigter Bestand: keine offenen Positionen.'));
 assert.equal(fullFinance(s,null,10000,policy).unrealizedPct,null);
});
test('overview tile preserves time and distinguishes gap, stale, invalid and losing positions',()=>{
 const s=nativeTransport(),q=nativeCache();q.rows[0].bid=1.8;
 let tile=ui.paperFinanceOverview(s,true,q,10000);
 assert.ok(flatten(tile).some(n=>n.className.includes('finance-loss')&&n.txt?.startsWith('-')));
 const gap={...s,paper_position_accounting:null};
 let t=texts(ui.paperFinanceOverview(gap,true,null,11000));
 assert.ok(t.some(x=>x.includes('Übertragungslücke'))&&t.some(x=>x.includes(s.paper_position_accounting.observed_at)));
 t=texts(ui.paperFinanceOverview(gap,true,null,200000));
 assert.ok(t.some(x=>x.includes('Veraltet'))&&t.includes('Letzter Netto-Positionswert'));
 const bad=nativeTransport();bad.paper_position_accounting.accounting.cloud_trade_ack_complete=false;
 assert.ok(texts(ui.paperFinanceOverview(bad,true,null,11000)).includes('Bestand nicht belegt'));
});

test('cold start displays retained original without pretending current inventory or quotes',()=>{
 const s=nativeTransport(),e=s.paper_position_accounting,a=e.accounting;
 s.read_at=new Date(231500).toISOString();s.paper_budget.read_at=s.read_at;e.read_at=s.read_at;
 e.host_observed_at=new Date(95000).toISOString();e.freshness='LAST_CONFIRMED';
 s.hosts=[{node_id:'MINI-PC',observed_at:e.host_observed_at}];
 assert.equal(fullFinance(s,nativeCache(),231500),null);
 let t=texts(ui.paperFinanceSummary(s,true,purchases,nativeCache(),231500));
 assert.ok(t.some(x=>x.includes('Veraltet')));assert.ok(t.includes('Portfolio · Zuletzt bestätigte offene Positionen (1)'));assert.ok(t.includes('Unrealisiertes Nettoergebnis: Nicht belegt'));assert.ok(!t.includes('Aktuelles Gesamtergebnis'));
 ui.resetPaperFinanceCache();
 Object.assign(a,{positions:{},open_cost_eur:0,total_buy_cost_eur:0,cash_released_eur:0,realized_net_pnl_eur:0,available_cash_eur:800,spendable_cash_eur:800});
 t=texts(ui.paperFinanceSummary(s,true,purchases,null,231500));
 assert.ok(t.includes('Portfolio · Zuletzt bestätigte offene Positionen (0)'));assert.ok(t.some(x=>x.includes('800,00')));
 ui.resetPaperFinanceCache();e.freshness='UNKNOWN';
 assert.ok(texts(ui.paperFinanceSummary(s,true,purchases,null,231500)).includes('Portfolio · Offene Positionen (nicht belegt)'));
 e.freshness='LAST_CONFIRMED';assert.ok(texts(ui.paperFinanceSummary(s,true,purchases,null,276000)).includes('Portfolio · Offene Positionen (nicht belegt)'));
});


// PR: identical validated position rows in both receipt views; no old hypothetical mark.
const receipt=(id='open',phase='PAPER_FILL',pair='TEST/EUR',at=8000)=>({candidate_id:id,event_id:id+'-'+phase,pair,phase,result:phase==='PAPER_FILL'?'PAPER_FILLED':'CLOSED',source_known_at:new Date(at).toISOString()});
function receiptContext(s=nativeTransport(),cache=nativeCache(),now=10000,current=true){
 const m=fullFinance(s,cache,now,policy);
 return ui.paperReceiptAccountingContext(s,current,{model:m,previous:false});
}
function cardText(d,c){return texts(ui.paperTradeReceiptCard(d,null,true,c));}
function closePosition(s,net){
 const a=s.paper_position_accounting.accounting,p=a.positions.open;
 Object.assign(p,{position_status:'CLOSED',remaining_qty:0,remaining_cost_eur:0,cash_released_eur:p.buy_cost_eur+net,realized_net_pnl_eur:net});
 Object.assign(a,{open_cost_eur:0,cash_released_eur:p.cash_released_eur,realized_net_pnl_eur:net,available_cash_eur:800+net,spendable_cash_eur:800+net});
 return s;
}
test('entry and exit of a closed candidate show actual cumulative net and percentage, never current price',()=>{
 for(const [net,percent,tone] of [[10.06,'+10,00','finance-profit'],[-10.06,'-10,00','finance-loss'],[0,'0,00','']]){
  const c=receiptContext(closePosition(nativeTransport(),net));
  for(const phase of ['PAPER_FILL','PAPER_EXIT']){
   const card=ui.paperTradeReceiptCard(receipt('open',phase),null,true,c),t=texts(card);
   assert.ok(t.some(x=>x.startsWith('Kaufkosten inkl. Kaufgebühren:')&&x.includes('100,60')));
   assert.ok(t.some(x=>x.startsWith('Nettoverkaufserlöse nach Verkaufsgebühren:')));
   assert.ok(flatten(card).some(n=>n.txt?.startsWith('Realisiertes Nettoergebnis:')&&n.txt.includes(percent)&&n.className===tone));
   assert.ok(!t.some(x=>x.includes('Unrealisiertes Nettoergebnis')||x.includes('Aktueller Geldkurs')));
  }
 }
});
test('partial sales distinguish realized return on sold cost and unrealized on remaining quantity',()=>{
 const c=receiptContext(),t=cardText(receipt(),c);
 assert.ok(t.some(x=>x.includes('Restmenge: 25')));
 assert.ok(t.some(x=>x.startsWith('Realisiertes Nettoergebnis:')&&x.includes('-0,60')&&x.includes('-1,19')));
 assert.ok(t.some(x=>x.startsWith('Unrealisiertes Nettoergebnis:')&&x.includes('+9,29')));
 assert.ok(cardText(receipt('open','PAPER_EXIT'),c).some(x=>x.includes('Positionsabrechnung nicht belegt')));
});
test('same pair never substitutes for candidate and mismatched pair or newer receipt are excluded',()=>{
 const c=receiptContext();
 for(const d of [receipt('wrong'),receipt('open','PAPER_FILL','OTHER/EUR'),receipt('open','PAPER_FILL','TEST/EUR',9600)])assert.ok(cardText(d,c).some(x=>x.includes('Positionsabrechnung nicht belegt')));
});
test('missing quotes or delayed evidence preserve actual realized numbers without current valuation',()=>{
 const s=nativeTransport(),noQuote=receiptContext(s,null);
 assert.ok(cardText(receipt(),noQuote).includes('Unrealisiertes Nettoergebnis: Nicht belegt'));
 const m=fullFinance(s,nativeCache(),10000,policy),old=ui.paperReceiptAccountingContext(s,true,{model:m,previous:true});
 const t=cardText(receipt(),old);
 assert.ok(t.includes('Unrealisiertes Nettoergebnis: Nicht belegt'));
 assert.ok(t.some(x=>x.includes('Letzter bestätigter Originalbestand')));
 assert.ok(t.some(x=>x.includes('-0,60')));
 const absent=ui.paperReceiptAccountingContext(s,true,{model:null,previous:false});
 assert.ok(cardText(receipt(),absent).some(x=>x.includes('Positionsabrechnung nicht belegt')));
});
test('multiple historical receipts for one candidate resolve to same position, another candidate with same market resolves separately',()=>{
 const s=closePosition(nativeTransport(),10.06),a=s.paper_position_accounting.accounting;
 a.positions.other={...a.positions.open,buy_cost_eur:20,realized_net_pnl_eur:-2,cash_released_eur:18};
 Object.assign(a,{total_buy_cost_eur:120.6,realized_net_pnl_eur:8.06,cash_released_eur:128.66,available_cash_eur:808.06,spendable_cash_eur:808.06});
 const c=receiptContext(s);
 assert.ok(cardText(receipt(),c).some(x=>x.includes('+10,06')));
 assert.ok(cardText({...receipt(),event_id:'stage2'},c).some(x=>x.includes('+10,06')));
 assert.ok(cardText(receipt('other','PAPER_EXIT'),c).some(x=>x.includes('-2,00')));
});

// The productive browser exposed a missing selector scope on receipt results.
test('receipt result colors use the same specific CSS rules as finance rows',()=>{
 for(const c of ['profit','loss','unavailable'])assert.ok(htmlSource.includes('.paper-finance .finance-'+c+',.paper-receipt-accounting .finance-'+c+'{'));
});
