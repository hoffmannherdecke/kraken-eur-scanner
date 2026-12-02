// Focused tests for the owner-approved handling of future observed intervals.
// No new historical data is generated; all fixtures are synthetic.
import {test} from 'node:test';
import assert from 'node:assert/strict';
import calc from '../paper-finance-calculator.js';
import {appNativePositionAccounting as reader} from './paper-position-accounting-reader.mjs';
import fs from 'node:fs';
const sid='PAPER-V3-20000101T000000Z',started='2000-01-01T00:00:00.000Z',first='2000-01-01T00:00:10.000Z',last='2000-01-01T00:00:20.000Z',obs='2000-01-01T00:00:30.000Z',at='2000-01-01T00:00:40.000Z';
const series=[{series_id:sid,status:'active',started_at:started}];
const history=()=>({verified:true,complete:true,series_id:sid,coverage:'OBSERVED_INTERVAL',observed_from:first,observed_through:last,points:[{observed_at:first,equity_eur:800,budget_eur:800},{observed_at:last,equity_eur:795,budget_eur:800}]});
const host=h=>[{node_id:'MINI-PC',observed_at:obs,position_accounting:{verified:true,source:'LOCAL_ORIGINAL_JOURNAL',series_id:sid,observed_at:obs,accounting:{kind:'V3_PAPER_POSITION_ACCOUNTING_V1',complete:true,paper_only:true,real_money_actions:false,ledger_scope:'LOCAL_ORIGINAL_JOURNAL',cloud_inventory_verified:false,cloud_trade_ack_complete:true,initial_budget_eur:800,available_cash_eur:800,spendable_cash_eur:800,open_cost_eur:0,realized_net_pnl_eur:0,cash_released_eur:0,total_buy_cost_eur:0,positions:{}},history:h}}];
const points=h=>calc.paperFinanceHistoryPoints({series,read_at:at},{history:h,observed_at:obs},Date.parse(at));
test('actual verified future interval passes both reader and app, without synthetic start',()=>{
 const h=history(),p=reader(host(h),series,at).history;
 assert.deepEqual(p,h);assert.equal(points(p).length,2);assert.equal(points(p)[0].at,Date.parse(first));
});
test('unproven or mismatched interval fails closed in reader and app',()=>{
 for(const patch of [{coverage:undefined},{coverage:'UNKNOWN'},{observed_from:started},{observed_through:obs},{complete:false},{verified:false},{series_id:'OTHER'}]){
  const h={...history(),...patch};assert.equal(reader(host(h),series,at).history,null);assert.equal(points(h),null);
 }
});
test('future or out-of-order observations fail closed',()=>{
 for(const bad of [{observed_at:at,equity_eur:800,budget_eur:800},{observed_at:first,equity_eur:800,budget_eur:800},{observed_at:last,equity_eur:null,budget_eur:800}]){
  const h=history();h.points[1]=bad;h.observed_through=bad.observed_at;
  assert.equal(reader(host(h),series,at).history,null);assert.equal(points(h),null);
 }
});
test('verified series-start history remains supported',()=>{
 const h=history();delete h.coverage;delete h.observed_from;delete h.observed_through;h.points[0].observed_at=started;
 assert.deepEqual(reader(host(h),series,at).history,h);assert.equal(points(h)[0].at,Date.parse(started));
});
test('capital curve labels partial dates and explicitly marks earlier missing observations',()=>{
 const source=fs.readFileSync(new URL('../trade-view.js',import.meta.url),'utf8');
 const node=(tag,txt,cls)=>({tag,txt,cls,children:[],append(...xs){this.children.push(...xs)},setAttribute(){}});
 const chart=new Function('el','document',source.slice(source.indexOf('function paperFinanceEur('),source.indexOf('function paperFinanceSummary('))+';return paperFinanceHistoryChart;')(node,{createElementNS:(_,tag)=>node(tag)});
 const texts=n=>[n.txt,...n.children.flatMap(texts)].filter(Boolean);
 const p=texts(chart(points(history()),started));assert.ok(p.includes('Kapitalentwicklung · belegter Zeitraum'));assert.ok(p.some(t=>t.includes('Frühere Kapitalstände')));assert.ok(!p.includes('Serienstart'));
 const empty=texts(chart(null,started));assert.ok(empty.some(t=>t.includes('nicht belegt')));
});
