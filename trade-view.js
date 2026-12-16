'use strict';
function paperTradeHistory(v){
 const h=v?.paper_trade_receipts,n=x=>Number.isSafeInteger(x)&&x>=0,t=Date.parse(v?.read_at);
 if(!h||h.kind!=="PAPER_TRADE_RECEIPTS_V1"||h.window_days!==180||h.read_at!==v.read_at||v.series?.length!==1||v.series[0].status!=="active"||h.series_id!==v.series[0].series_id||!Number.isFinite(t)||Date.parse(h.window_start)!==t-180*86400000||![h.entry_total,h.exit_total,h.entry_window_count,h.exit_window_count].every(n)||h.entry_window_count>h.entry_total||h.exit_window_count>h.exit_total||!Array.isArray(h.rows)||h.rows.length!==h.entry_window_count+h.exit_window_count||h.rows.length>5000)return null;
 const ids=new Set(),entries=[],exits=[];
 for(const d of h.rows){
  const k=Date.parse(d?.source_known_at),r=Date.parse(d?.received_at);
  if(typeof d?.event_id!=="string"||!d.event_id||ids.has(d.event_id)||typeof d.candidate_id!=="string"||!d.candidate_id||typeof d.pair!=="string"||!Number.isFinite(k)||!Number.isFinite(r)||k<t-180*86400000||k>t||r>t)return null;
  if(d.phase==="PAPER_FILL"&&d.result==="PAPER_FILLED")entries.push(d);else if(d.phase==="PAPER_EXIT"&&d.result==="CLOSED")exits.push(d);else return null;
  ids.add(d.event_id);
 }
 if(entries.length!==h.entry_window_count||exits.length!==h.exit_window_count)return null;
 return {...h,entries,exits};
}
function paperTradeLabel(v){const h=paperTradeHistory(v);return h?"Letzte 180 Tage: "+h.entry_window_count+" Einstiege · "+h.exit_window_count+" Abschlüsse. Seit Beginn der aktiven Serie: "+h.entry_total+" Einstiege · "+h.exit_total+" Abschlüsse.":"Historische Handelsbelege nicht verfügbar; keine Null-Aussage.";}
function tradeViewModel(v,current=true){
 const h=paperTradeHistory(v);
 if(!h)return {available:false};
 return {available:true,current,fillCount:h.entry_window_count,exitCount:h.exit_window_count,entryTotal:h.entry_total,exitTotal:h.exit_total,events:h.rows,readAt:h.read_at,series:h.series_id,windowStart:h.window_start};
}
function paperFinanceModel(v){
 const f=v?.paper_financials,h=paperTradeHistory(v),num=x=>typeof x==='number'&&Number.isFinite(x)&&x>=0;
 if(!f||!h||f.kind!=='PAPER_FINANCIALS_V1'||f.series_id!==h.series_id||f.read_at!==v.read_at||f.entry_count!==h.entry_total||!Array.isArray(f.entries)||f.entries.length!==h.entry_window_count||!['entry_notional_eur','entry_fees_eur','entry_cash_out_eur'].every(k=>num(f[k]))||Math.abs(f.entry_notional_eur+f.entry_fees_eur-f.entry_cash_out_eur)>0.011)return null;
 const byId=new Map(),original=new Map(h.entries.map(x=>[x.event_id,x]));
 let amount=0,fees=0;
 for(const e of f.entries){
  const d=original.get(e?.event_id);
  if(!d||byId.has(e.event_id)||e.candidate_id!==d.candidate_id||e.pair!==d.pair||e.source_known_at!==d.source_known_at||!num(e.qty)||e.qty<=0||!num(e.ask_eur)||e.ask_eur<=0||!num(e.fee_eur)||!Number.isFinite(e.qty*e.ask_eur))return null;
  amount+=e.qty*e.ask_eur;fees+=e.fee_eur;byId.set(e.event_id,e);
 }
 if(amount>f.entry_notional_eur+0.011||fees>f.entry_fees_eur+0.011||h.entry_total===h.entry_window_count&&(Math.abs(amount-f.entry_notional_eur)>0.011||Math.abs(fees-f.entry_fees_eur)>0.011))return null;
 return {entry_count:f.entry_count,entry_notional_eur:f.entry_notional_eur,entry_fees_eur:f.entry_fees_eur,entry_cash_out_eur:f.entry_cash_out_eur,byId};
}
function paperFinanceEur(x,digits=2){return typeof x==='number'&&Number.isFinite(x)?new Intl.NumberFormat('de-DE',{style:'currency',currency:'EUR',maximumFractionDigits:digits}).format(x):'Nicht belegt';}
// Use only the verified original-host transport, with the shared Kraken quote cache.
const paperFinanceSources=new WeakMap();
function paperFinancePositionModel(v,current,cache=typeof quotesLast==='undefined'?null:quotesLast,now=Date.now()){
 return current&&typeof paperFinanceSnapshotModel==='function'?paperFinanceSnapshotModel(v,cache,now):null;
}
// Session memory only. A cached model is display evidence, never a current ledger.
let paperFinanceLastConfirmed=null;
function resetPaperFinanceCache(){paperFinanceLastConfirmed=null;}
function paperFinanceEnvelopeEvidence(e){
 if(!e)return null;
 const {read_at,...original}=e;
 return JSON.stringify(original);
}
function paperFinanceDisplayModel(v,current,cache,now){
 const series=v?.series?.length===1&&v.series[0]?.status==='active'?v.series[0].series_id:null;
 if(!series||paperFinanceLastConfirmed?.series!==series)resetPaperFinanceCache();
 const fresh=paperFinancePositionModel(v,current,cache,now);
 if(fresh&&(!paperFinanceLastConfirmed||Date.parse(fresh.observedAt)>=Date.parse(paperFinanceLastConfirmed.model.observedAt))){
  paperFinanceLastConfirmed={series,model:fresh,evidence:paperFinanceEnvelopeEvidence(v.paper_position_accounting)};
  return {model:fresh,previous:false,expired:false};
 }
 const delayed=current&&typeof paperFinanceLastConfirmedModel==='function'?paperFinanceLastConfirmedModel(v,now):null;
 if(delayed&&(!paperFinanceLastConfirmed||Date.parse(delayed.observedAt)>=Date.parse(paperFinanceLastConfirmed.model.observedAt))){
  // Keep the already confirmed valuation for identical original accounting, if available.
  const prior=paperFinanceLastConfirmed?.model;
  const model=prior&&prior.observedAt===delayed.observedAt&&JSON.stringify(prior.ledger)===JSON.stringify(delayed.ledger)&&prior.budget===delayed.budget?prior:delayed;
  paperFinanceLastConfirmed={series,model,evidence:paperFinanceEnvelopeEvidence(v.paper_position_accounting)};
  return {model,previous:true,expired:now-Date.parse(model.observedAt)>PAPER_FINANCE_LEDGER_AGE_MS||!!model.quoteAt&&now-Date.parse(model.quoteAt)>PAPER_FINANCE_QUOTE_AGE_MS};
 }
 const old=paperFinanceLastConfirmed?.model;
 if(!old||!Number.isFinite(now)||Date.parse(old.observedAt)>now)return {model:null,previous:false,expired:false};
 // Do not substitute old data for a newly supplied but invalid envelope.
 const envelope=v?.paper_position_accounting;
 if(current&&envelope!=null&&!fresh&&paperFinanceEnvelopeEvidence(envelope)!==paperFinanceLastConfirmed.evidence)return {model:null,previous:false,expired:false};
 return {model:old,previous:true,expired:!current||now-Date.parse(old.observedAt)>PAPER_FINANCE_LEDGER_AGE_MS||!!old.quoteAt&&now-Date.parse(old.quoteAt)>PAPER_FINANCE_QUOTE_AGE_MS};
}
function paperFinancePositionView(v,current){
 if(!current)return null;
 return paperFinancePositionModel(v,current)?.result??evaluatePaperFinanceSnapshot(v,{},{});
}
function paperFinanceSigned(cents){
 if(!Number.isSafeInteger(cents))return 'Nicht belegt';
 return (cents>0?'+':'')+paperFinanceEur(cents/100);
}
function paperFinanceTone(cents){return Number.isSafeInteger(cents)?cents>0?' finance-profit':cents<0?' finance-loss':'':' finance-unavailable';}
function paperFinancePercent(n){return typeof n==='number'&&Number.isFinite(n)?new Intl.NumberFormat('de-DE',{minimumFractionDigits:2,maximumFractionDigits:2,signDisplay:'exceptZero'}).format(n)+' %':'Nicht belegt';}
const PAPER_FINANCE_QUOTE_PAIR_LIMIT=50;
function paperFinanceHistoryChart(points,seriesStart){
 const started=Date.parse(seriesStart),partial=!!points&&Number.isFinite(started)&&points[0].at>started;
 const wrap=el('div',undefined,'paper-finance-history');
 wrap.append(el('small',partial?'Kapitalentwicklung · belegter Zeitraum':'Kapitalentwicklung seit Beginn der Paper-Serie'));
 if(!points){wrap.append(el('p','Historische Nettovermögensstände seit Serienstart nicht belegt.','paper-finance-empty-chart'));return wrap;}
 const layout=el('div',undefined,'paper-finance-chart-layout');
 const plot=el('div',undefined,'paper-finance-chart-plot');
 const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');
 svg.setAttribute('viewBox','0 0 600 180');svg.setAttribute('preserveAspectRatio','none');
 svg.setAttribute('role','img');svg.setAttribute('aria-label','Belegte Kapitalentwicklung: grün oberhalb des jeweiligen Budgets, rot darunter.');
 const add=(name,attrs)=>{const n=document.createElementNS('http://www.w3.org/2000/svg',name);for(const [k,v] of Object.entries(attrs))n.setAttribute(k,String(v));svg.append(n);return n;};
 const lo=Math.min(...points.flatMap(p=>[p.equity,p.budget])),hi=Math.max(...points.flatMap(p=>[p.equity,p.budget]));
 const reference=points[0].budget,constantBudget=points.every(p=>p.budget===reference);
 const pad=Math.max((hi-lo)*.08,.01),halfRange=Math.max(hi-reference,reference-lo,0)+pad;
 const ylo=constantBudget?reference-halfRange:lo-pad,yhi=constantBudget?reference+halfRange:hi+pad,t0=points[0].at,t1=points.at(-1).at;
 const x=t=>4+(t-t0)/(t1-t0)*592,y=n=>4+(yhi-n)/(yhi-ylo)*172;
 const ticks=[yhi,constantBudget?reference:(yhi+ylo)/2,ylo],axis=el('div',undefined,'paper-finance-chart-axis');
 for(const amount of ticks){const yy=y(amount);add('line',{x1:4,x2:596,y1:yy,y2:yy,stroke:'#e2e6e9','stroke-width':1,'vector-effect':'non-scaling-stroke'});axis.append(el('span',paperFinanceEur(amount,constantBudget&&amount===reference?Number.isInteger(reference)?0:2:hi-lo>=3?0:2)));}
 const piece=(a,b)=>{const color=(a.equity-a.budget+b.equity-b.budget)>=0?'#168b4e':'#c92d3b';add('polygon',{points:[x(a.at)+','+y(a.budget),x(a.at)+','+y(a.equity),x(b.at)+','+y(b.equity),x(b.at)+','+y(b.budget)].join(' '),fill:color,opacity:.08});add('line',{x1:x(a.at),y1:y(a.equity),x2:x(b.at),y2:y(b.equity),stroke:color,'stroke-width':2.8,'stroke-linecap':'round','vector-effect':'non-scaling-stroke'});};
 add('polyline',{points:points.map(p=>x(p.at)+','+y(p.budget)).join(' '),fill:'none',stroke:'#7d8790','stroke-width':1.4,'stroke-dasharray':'5 5','vector-effect':'non-scaling-stroke'});
 for(let i=1;i<points.length;i++){
  const a=points[i-1],b=points[i],d=a.equity-a.budget,e=b.equity-b.budget;
  if(d*e<0){const f=d/(d-e),c={at:a.at+(b.at-a.at)*f,budget:a.budget+(b.budget-a.budget)*f};c.equity=c.budget;piece(a,c);piece(c,b);}else piece(a,b);
 }
 plot.append(svg);layout.append(plot,axis);wrap.append(layout);
 const dates=el('div',undefined,'paper-finance-chart-dates');
 const day=new Intl.DateTimeFormat('de-DE',{day:'2-digit',month:'2-digit',year:'2-digit',timeZone:'Europe/Berlin'});
 const end=day.format(new Date(t1));dates.append(el('span',partial?day.format(new Date(t0)):'Serienstart'),el('span',end===day.format(new Date())?'Heute':end));
 wrap.append(dates,el('small','Zeitgestempelte Nettovermögensstände · gestrichelt: jeweils belegtes Budget.'));
 if(partial)wrap.append(el('small','Frühere Kapitalstände vor der ersten belegten Beobachtung fehlen. Keine Rückrechnung.','paper-finance-note'));
 return wrap;
}
function paperFinancePositionRow(a,mark,previous=false){
 const item=el('div',undefined,'paper-finance-position-row');
 item.append(el('strong',a.pair+' · '+(a.status==='OPEN'?'Offen':'Geschlossen')+(a.stage2Filled?' · Stage2':'')+(a.partialFilled?' · Teilverkauf':'')),el('small','Kaufkosten inkl. Kaufgebühren: '+paperFinanceEur(a.buyCostEur)),el('small','Restmenge: '+new Intl.NumberFormat('de-DE',{maximumFractionDigits:12}).format(a.remainingQty)+' · gebunden: '+paperFinanceEur(a.remainingCostEur)),el('small','Nettoverkaufserlöse nach Verkaufsgebühren: '+paperFinanceEur(a.cashReleasedEur)));
 const realizedCost=a.buyCostEur-a.remainingCostEur;
 const realizedCents=Math.sign(a.realizedNetEur)*Math.round(Math.abs(a.realizedNetEur)*100);
 const realizedPct=realizedCost>0?a.realizedNetEur/realizedCost*100:null;
 item.append(el('strong','Realisiertes Nettoergebnis: '+paperFinanceSigned(realizedCents)+(realizedPct!==null?' ('+paperFinancePercent(realizedPct)+')':''),paperFinanceTone(realizedCents).trim()));
 if(typeof mark?.bid==='number'&&Number.isFinite(mark.bid))item.append(el('small',(previous?'Letzter belegter Geldkurs: ':'Aktueller Geldkurs beim Abruf: ')+new Intl.NumberFormat('de-DE',{maximumSignificantDigits:9}).format(mark.bid)+' €'));
 else if(a.status==='OPEN')item.append(el('small','Geldkurs: nicht belegt'));
 const net=typeof mark?.netEur==='number'&&Number.isFinite(mark.netEur)?mark.netEur:null;
 item.append(el('small','Netto-Positionswert: '+(a.status==='CLOSED'?paperFinanceEur(0):paperFinanceEur(net))));
 if(a.status==='OPEN'){
  const diff=net!==null&&a.remainingCostEur>0?net-a.remainingCostEur:null;
  const cents=diff===null?null:Math.sign(diff)*Math.round(Math.abs(diff)*100);
  const pct=Number.isSafeInteger(cents)?diff/a.remainingCostEur*100:null;
  item.append(el('strong','Unrealisiertes Nettoergebnis: '+paperFinanceSigned(cents)+(Number.isSafeInteger(cents)?' ('+paperFinancePercent(pct)+')':''),paperFinanceTone(cents).trim()));
 }
 return item;
}
function paperFinancePortfolio(m,current,previous=false,summary=null){
 const positions=el('details',undefined,'paper-finance-details paper-finance-positions paper-finance-portfolio');
 positions.append(summary??el('summary','Portfolio · '+(previous?'Zuletzt bestätigte offene Positionen':'Offene Positionen')+' ('+(m?m.ledger.openCount:'nicht belegt')+')'));
 if(!m){positions.append(el('p',current?'Aktueller Originalbestand noch nicht belegt. Keine Ableitung aus Kauf- oder Verkaufsbelegen.':'Letzter Abruf nicht aktuell. Aktueller Portfolio-Bestand nicht belegt.'));return positions;}
 if(!m.ledger.openCount){positions.append(el('p',previous?'Zum zuletzt bestätigten Zeitpunkt keine offenen Positionen.':'Bestätigter Bestand: keine offenen Positionen.'));return positions;}
 const marks=new Map(m.marks.map(x=>[x.candidateId,x]));
 for(const a of m.ledger.positionRows)if(a.status==='OPEN')positions.append(paperFinancePositionRow(a,marks.get(a.candidateId),previous));
 positions.append(el('small','Originalbestand: '+time(m.observedAt)+(m.quoteAt?' · Kraken-Geldkurse: '+time(m.quoteAt):' · Aktuelle Nettobewertung nicht belegt'),'paper-finance-note'));
 return positions;
}
function paperFinanceDisplaySignature(display,current){
 const m=display.model;
 return JSON.stringify([m?.observedAt,m?.quoteAt,m?.result,m?.netValue,m?.total,current,display.previous,display.expired]);
}
function paperFinanceOverview(v,current,cache=typeof quotesLast==='undefined'?null:quotesLast,now=Date.now(),display=paperFinanceDisplayModel(v,current,cache,now)){
 const m=display.model,r=m?.result,previous=display.previous;
 const summary=el('summary',undefined,'portfolio-tile-summary');
 const heading=el('div',undefined,'portfolio-tile-heading');
 heading.append(el('span','Portfolio','portfolio-tile-title'),el('span',m?String(m.ledger.openCount)+(m.ledger.openCount===1?' offene Position':' offene Positionen'):'Bestand nicht belegt','portfolio-tile-count'),el('span','Details ›','portfolio-tile-chevron'));
 summary.append(heading);
 const state=previous?(display.expired?'Veraltet · letzter bestätigter Bestand':'Übertragungslücke · letzter bestätigter Bestand'):!current?'Letzter Abruf · nicht aktuell':m?'Originalbestand bestätigt':'Originalbestand nicht belegt';
 summary.append(el('small',state,'paper-finance-state '+(current&&m&&!previous?'finance-profit':'finance-unavailable')));
 const money=x=>Number.isSafeInteger(x)?paperFinanceEur(x/100):'Nicht belegt';
 const grid=el('div',undefined,'portfolio-tile-metrics');
 for(const [label,value,tone] of [
  [previous?'Letzter Netto-Positionswert':'Netto-Positionswert',money(m?.netValue),null],
  [previous?'Zuletzt gebundenes Kapital':'Gebundenes Kapital',money(r?.bound),null],
  [previous?'Letztes unrealisiertes Nettoergebnis':'Unrealisiertes Nettoergebnis',paperFinanceSigned(r?.unrealized),r?.unrealized],
  ['Unrealisierte Rendite',paperFinancePercent(m?.unrealizedPct),r?.unrealized]
 ]){
  const cell=el('div',undefined,'paper-finance-kpi');
  cell.append(el('small',label),el('strong',value,'paper-finance-number'+(tone===null?'':paperFinanceTone(tone))));
  grid.append(cell);
 }
 summary.append(grid);
 if(m)summary.append(el('small','Originalbestand: '+time(m.observedAt)+(m.quoteAt?' · Geldkurse: '+time(m.quoteAt):m.ledger.openCount===0?' · Keine offenen Positionen':' · Nettobewertung nicht belegt'),'paper-finance-note'));
 if(previous)summary.append(el('small','Käufe oder Verkäufe seitdem sind möglich.','paper-finance-note'));
 const p=panel(paperFinancePortfolio(m,current,previous,summary));p.className+=' paper-finance dashboard-portfolio';
 paperFinanceSources.set(p,{v,current,overview:true,signature:paperFinanceDisplaySignature(display,current)});
 return p;
}
function paperFinanceSummary(v,current,finance=paperFinanceModel(v),cache=typeof quotesLast==='undefined'?null:quotesLast,now=Date.now(),display=paperFinanceDisplayModel(v,current,cache,now)){
 const m=display.model,r=m?.result,previous=display.previous;
 const budget=previous?m.budget:typeof readPaperBudgetCents==='function'?readPaperBudgetCents(v):null;
 const h=paperTradeHistory(v);
 const eur=x=>Number.isSafeInteger(x)?paperFinanceEur(x/100):'Nicht belegt';
 const head=el('div',undefined,'paper-finance-head'),heading=el('div');
 heading.append(el('small','V3 Paper · aktive Serie','paper-finance-eyebrow'),el('h3','Finanzübersicht'));
 head.append(heading,el('span',previous?(display.expired?'Veraltet · letzter bestätigter Bestand':'Übertragungslücke · letzter bestätigter Bestand'):!current?'Letzter Abruf · nicht aktuell':m?'Originalbestand bestätigt':'Originalbestand nicht belegt',current&&m&&!previous?'paper-finance-state finance-profit':'paper-finance-state finance-unavailable'));
 const p=panel(head);p.className+=' paper-finance';
 const hero=el('div',undefined,'paper-finance-result');
 const uniquePairs=m?new Set(m.ledger.positions.map(a=>a.pair)).size:0;
 let outcomeNote=!current?'Letzter Abruf · nicht aktuell':!m?'Originalbestand noch nicht belegt':uniquePairs>PAPER_FINANCE_QUOTE_PAIR_LIMIT?'Kurskapazität überschritten · Gesamtbewertung nicht belegt':'Vollständige Netto-Kursbewertung nicht belegt';
 if(Number.isSafeInteger(m?.outcome))outcomeNote=typeof r?.returnPct==='number'&&Number.isFinite(r.returnPct)?paperFinancePercent(r.returnPct)+' · '+(m.outcome>0?'Gewinnbereich':m.outcome<0?'Verlustbereich':'Ausgeglichen'):'Gesamtrendite: Budgetabgleich fehlt';
 hero.append(el('small',previous?'Letztes bestätigtes Gesamtergebnis':'Aktuelles Gesamtergebnis'),el('strong',paperFinanceSigned(m?.outcome),'paper-finance-result-number'+paperFinanceTone(m?.outcome)),el('span',outcomeNote,'paper-finance-return'+paperFinanceTone(m?.outcome)));
 p.append(hero);
 if(previous)p.append(el('p','Nicht aktuell bestätigt. Bestand vom '+time(m.observedAt)+(m.quoteAt?' · Bewertung vom '+time(m.quoteAt):'')+'. Käufe oder Verkäufe seitdem sind möglich.','paper-finance-note'));
 const appendRows=(grid,rows)=>{
  for(const [label,value,tone] of rows){
   const cell=el('div',undefined,'paper-finance-unknown-item');
   cell.append(el('small',label),el('strong',value,value==='Nicht belegt'?'finance-unavailable':Number.isSafeInteger(tone)?paperFinanceTone(tone).trim():''));grid.append(cell);
  }
  return grid;
 };
 // Exact primary six-field ordering from the accepted finance design.
 const primary=appendRows(el('div',undefined,'paper-finance-unknown paper-finance-summary-grid'),[
  ['Startkapital',eur(budget),null],[previous?'Letztes Gesamtvermögen':'Aktuelles Gesamtvermögen',eur(m?.total),null],
  ['Realisiertes Nettoergebnis',paperFinanceSigned(r?.realized),r?.realized],
  ['Unrealisiertes Nettoergebnis',paperFinanceSigned(r?.unrealized),r?.unrealized],
  ['Frei verfügbares Kapital',eur(m?.spendable),null],
  [previous?'Letzter Positionswert (netto)':'Aktueller Positionswert (netto)',eur(m?.netValue),null]
 ]);
 p.append(primary,paperFinanceHistoryChart(m?.history,v?.series?.[0]?.started_at),paperFinancePortfolio(m,current,previous));
 const extra=el('div',undefined,'paper-finance-additional');
 extra.append(el('h4','Weitere Finanzkennzahlen'),appendRows(el('div',undefined,'paper-finance-unknown paper-finance-summary-grid'),[
  [previous?'Zuletzt gebundenes Kapital':'Aktuell gebundenes Kapital',eur(r?.bound),null],['Nettoverkaufserlöse',eur(m?.ledger.netProceeds),null],
  ['Offene Positionen',m?String(m.ledger.openCount):'Nicht belegt',null],
  ['Abgeschlossene Positionen',m?String(m.ledger.closedCount):'Nicht belegt',null],
  ['Trefferquote',typeof r?.hitRate==='number'&&Number.isFinite(r.hitRate)?new Intl.NumberFormat('de-DE',{minimumFractionDigits:2,maximumFractionDigits:2}).format(r.hitRate)+' %':'Nicht belegt',null]
 ]));
 if(Number.isSafeInteger(r?.available)&&r.available<0)extra.append(el('small','Kapitalsaldo vor Begrenzung des verfügbaren Handelskapitals: '+paperFinanceSigned(r.available),'paper-finance-note finance-loss'));
 p.append(extra);
 const info=el('div',undefined,'paper-finance-info');
 info.append(el('small',(current?'Cloud-Stand: ':'Letzter Cloud-Stand (nicht aktuell): ')+time(v.read_at)),el('small','Serie: '+(v?.series?.length===1?v.series[0].series_id:'nicht eindeutig belegt')));
 if(m)info.append(el('small','Originalbestand: '+time(m.observedAt)),el('small',m.quoteAt?'Kraken-Geldkurse beim Abruf: '+time(m.quoteAt):m.ledger.openCount===0?'Zum Bestandszeitpunkt keine offenen Positionen':'Vollständige aktuelle Geldkurse fehlen'));
 p.append(info);
 if(m){
  const dateNote=el('small','Positionsbewertung zum Kraken-Geldkurs; Ausstiegsgebühr und Slippage nur aus belegter Paper-Kostenregel. Keine echten Orders.','paper-finance-note');
  const closed=el('details',undefined,'paper-finance-details paper-finance-closed');
  closed.append(el('summary','Abgeschlossene Positionen · Detailnachweise ('+m.ledger.closedCount+')'));
  if(!m.ledger.closedCount)closed.append(el('p','Keine abgeschlossenen Positionen im bestätigten Bestand.'));
  for(const a of m.ledger.positionRows)if(a.status==='CLOSED')closed.append(paperFinancePositionRow(a,null));
  p.append(closed,dateNote);
 }else p.append(el('small','Kauf-/Verkaufsbelege allein belegen keinen vollständigen Originalbestand. Fehlende Werte sind keine Nullwerte.','paper-finance-note'));
 const detailBox=el('details',undefined,'paper-finance-details paper-finance-purchases');detailBox.append(el('summary','Kaufbelege und Budgetgrundlage'));
 if(budget===null)detailBox.append(el('small','Budgetkonfiguration fehlt oder ist ungültig'));
 const balance=typeof paperPurchaseBudgetRemainder==='function'?paperPurchaseBudgetRemainder(budget,finance?.entry_cash_out_eur):null;
 const stats=el('div',undefined,'paper-finance-kpis');
 const items=[['Kaufkosten gesamt',finance?paperFinanceEur(finance.entry_cash_out_eur):null,'Inkl. Kaufgebühren'],['Kaufvolumen',finance?paperFinanceEur(finance.entry_notional_eur):null,'Ohne Gebühren'],['Kaufgebühren',finance?paperFinanceEur(finance.entry_fees_eur):null,'Seit Serienbeginn'],['Einstiegsbelege',finance?String(finance.entry_count):null,'Gesamte aktive Serie']];
 if(!m)items.push(['Rechnerischer Budgetrest',eur(balance),'Nur Budget minus Kaufkosten · ohne Verkäufe; kein verfügbares Kapital']);
 for(const [label,value,note] of items){const tile=el('div',undefined,'paper-finance-kpi');tile.append(el('small',label),el('strong',value??'Nicht belegt','paper-finance-number'),el('small',note));stats.append(tile);}
 detailBox.append(stats,el('small',h?'Abschlussbelege seit Serienbeginn: '+h.exit_total:'Abschlussbelege: nicht belegt'));p.append(detailBox);
 paperFinanceSources.set(p,{v,current,finance,signature:paperFinanceDisplaySignature(display,current)});
 return p;
}
function paperFinanceOpenPairs(){
 if(typeof document==='undefined'||document.hidden)return [];
 const pairs=[];
 for(const n of document.querySelectorAll('.paper-finance')){
  if(n.closest('[hidden]'))continue;
  const s=paperFinanceSources.get(n),m=s&&paperFinancePositionModel(s.v,s.current&&typeof healthConnected!=='undefined'&&healthConnected);
  if(m)for(const p of m.ledger.positions)pairs.push(p.pair);
 }
 return [...new Set(pairs)];
}
function paperFinanceRefreshVisible(){
 if(typeof document==='undefined'||document.hidden)return;
 for(const n of document.querySelectorAll('.paper-finance')){
  if(n.closest('[hidden]'))continue;
  const s=paperFinanceSources.get(n);if(!s)continue;
  const current=s.current&&typeof healthConnected!=='undefined'&&healthConnected,display=paperFinanceDisplayModel(s.v,current,typeof quotesLast==='undefined'?null:quotesLast,Date.now()),m=display.model;
  const signature=paperFinanceDisplaySignature(display,current);
  if(signature===s.signature)continue;
  const replacement=s.overview?paperFinanceOverview(s.v,current,undefined,undefined,display):paperFinanceSummary(s.v,current,s.finance,undefined,undefined,display);replacement.id=n.id;
  const detailKind=d=>d.classList.contains('paper-finance-positions')?'positions':d.classList.contains('paper-finance-closed')?'closed':'purchases';
  const open=new Map([...n.querySelectorAll('.paper-finance-details')].map(d=>[detailKind(d),d.open]));
  for(const d of replacement.querySelectorAll('.paper-finance-details'))d.open=!!open.get(detailKind(d));
  n.replaceWith(replacement);
 }
 refreshPaperReceiptAccounting();
}
// Belege are events; the economic result belongs to the whole position.
const paperReceiptAccountingSources=new WeakMap();
function paperReceiptAccountingContext(v,current,display=paperFinanceDisplayModel(v,current,typeof quotesLast==='undefined'?null:quotesLast,Date.now())){
 const m=display.model,series=v?.series?.length===1&&v.series[0]?.status==='active'?v.series[0].series_id:null;
 const valid=!!series&&m?.ledger.seriesId===series;
 return {v,current,observedAt:valid?m.observedAt:null,quoteAt:valid&&!display.previous&&current?m.quoteAt:null,previous:display.previous||!current,
  positions:new Map(valid?m.ledger.positionRows.map(p=>[p.candidateId,p]):[]),
  marks:new Map(valid&&!display.previous&&current?m.marks.map(p=>[p.candidateId,p]):[])};
}
function paperReceiptAccountingMatch(d,c){
 const a=c?.positions.get(d.candidate_id),observed=Date.parse(c?.observedAt),known=Date.parse(d.source_known_at);
 if(!a||a.pair!==d.pair||!Number.isFinite(observed)||!Number.isFinite(known)||known>observed||d.phase==='PAPER_EXIT'&&a.status!=='CLOSED')return null;
 return a;
}
function paintPaperReceiptAccounting(node,d,c){
 const a=paperReceiptAccountingMatch(d,c),mark=a?.status==='OPEN'?c.marks.get(a.candidateId):null;
 const signature=JSON.stringify([a,mark,c?.observedAt,c?.previous,c?.quoteAt]);
 const source=paperReceiptAccountingSources.get(node);
 if(source.signature===signature)return;
 source.signature=signature;
 const heading=el('h3','Handelsergebnis der gesamten Position');
 if(!a){node.replaceChildren(heading,el('p','Positionsabrechnung nicht belegt. Keine Ergebnisberechnung aus Einzelbelegen.','finance-unavailable'));return;}
 node.replaceChildren(heading,paperFinancePositionRow(a,mark,c.previous),el('small',(c.previous?'Letzter bestätigter Originalbestand: ':'Bestätigter Originalbestand: ')+time(c.observedAt)+(a.status==='OPEN'&&c.quoteAt?' · Geldkurs: '+time(c.quoteAt):''),'paper-receipt-meta'));
 if(a.status==='OPEN')node.append(el('small',c.previous?'Aktueller Bestand und aktuelle Nettowertentwicklung nicht belegt.':'Unrealisiert: Bewertung der Restmenge zum Geldkurs abzüglich geschätzter Verkaufskosten nach bestätigter Kostenregel; kein Verkaufserlös.','paper-receipt-meta'));
 node.append(el('small','Positionsgesamtwerte inklusive aller belegten Käufe und Verkäufe; nicht je Beleg addieren.','paper-receipt-meta'));
}
function refreshPaperReceiptAccounting(){
 const contexts=new Map();
 for(const node of document.querySelectorAll('.paper-receipt-accounting')){
  if(node.closest('[hidden]'))continue;
  const s=paperReceiptAccountingSources.get(node);if(!s)continue;
  const current=s.current&&typeof healthConnected!=='undefined'&&healthConnected;
  if(!contexts.has(s.v))contexts.set(s.v,paperReceiptAccountingContext(s.v,current));
  paintPaperReceiptAccounting(node,s.d,contexts.get(s.v));
 }
}
function paperTradeReceiptCard(d,finance=null,current=true,accounting=null){
 const buy=d.phase==="PAPER_FILL",e=buy?finance?.byId.get(d.event_id):null;
 const p=panel(el('h3',d.pair),el('p',buy?'Paper-Kauf belegt':'Paper-Verkauf belegt',buy?'good':'muted'));
 if(e){p.append(el('p','Kaufbetrag: '+paperFinanceEur(e.qty*e.ask_eur)),el('p','Kaufkurs: '+paperFinanceEur(e.ask_eur,12)),el('p','Kaufmenge: '+new Intl.NumberFormat('de-DE',{maximumFractionDigits:12}).format(e.qty)),el('p','Kaufgebühr: '+paperFinanceEur(e.fee_eur,6)),el('p','Kaufkosten inkl. Gebühr: '+paperFinanceEur(e.qty*e.ask_eur+e.fee_eur)),el('small','Einzelner Einstiegsbeleg','paper-receipt-meta'));}
 else if(buy)p.append(el('p','Kaufbetrag, Kaufkurs, Menge und Gebühr dieses Einzelbelegs: nicht belegt'));
 const outcome=el('div',undefined,'paper-receipt-accounting');
 paperReceiptAccountingSources.set(outcome,{v:accounting?.v,d,current,signature:null});
 paintPaperReceiptAccounting(outcome,d,accounting);p.append(outcome);
 p.append(el('small','Belegt: '+time(d.source_known_at),'paper-receipt-meta'),detail('Originalbeleg',d.phase+' · '+d.result+' · '+d.candidate_id+' · '+d.event_id));
 return p;
}
function renderTrade(v,current=true){
 const m=tradeViewModel(v,current),finance=paperFinanceModel(v);
 const portfolioOpen=!!document.querySelector('#trade-info .paper-finance-positions[open]');
 const display=paperFinanceDisplayModel(v,current,typeof quotesLast==='undefined'?null:quotesLast,Date.now());
 const overviewOpen=!!document.querySelector('#overview-portfolio .paper-finance-positions[open]');
 const overview=paperFinanceOverview(v,current,undefined,undefined,display);
 if(overviewOpen)overview.querySelector('.paper-finance-positions').open=true;
 put('overview-portfolio',overview);
 const summary=paperFinanceSummary(v,current,finance,undefined,undefined,display);
 if(portfolioOpen)summary.querySelector('.paper-finance-positions').open=true;
 if(!m.available){put('trade-info',panel(el('h3','Historische Handelsbelege nicht verfügbar','warn'),el('p','Keine vollständige Datenbasis für 180 Tage und Seriengesamtzahlen. Keine Null-Aussage.')),summary,...economicPanels(v,current),...opportunityPanels(v,current));return;}
 const metrics=el('div',undefined,'metrics');
 metrics.append(metric(m.fillCount,'Paper-Einstiege · 180 Tage'),metric(m.exitCount,'Paper-Abschlüsse · 180 Tage'),metric(m.entryTotal,'Einstiege seit Serienbeginn'),metric(m.exitTotal,'Abschlüsse seit Serienbeginn'));
 const cards=[panel(el('h3',m.current?'Handelsbelege der aktiven Serie':'Letzter erfolgreicher Abruf',m.current?'blue':'warn'),el('p','Zeitraum: letzte 180 Tage · '+time(m.windowStart)+' bis '+time(m.readAt)),el('small','Serie: '+m.series),el('small','Alle Werte betreffen simulierten Handel.')),metrics,summary];
 cards.push(el('h2','Handelsereignisse · letzte 180 Tage'));
 const accounting=paperReceiptAccountingContext(v,current,display);
 if(m.events.length)cards.push(...m.events.map(d=>paperTradeReceiptCard(d,finance,current,accounting)));else cards.push(panel(el('p','Keine entsprechenden Cloud-Belege in den letzten 180 Tagen.','muted')));
 cards.push(panel(el('small','Eigenständige Handelsereignisse der aktiven Serie; nicht auf 30 Kandidaten begrenzt. Noch nicht synchronisierte Vorgänge fehlen.')));
 put('trade-info',...cards,...economicPanels(v,current),...opportunityPanels(v,current));
}

function economicViewModel(v,current=true){
 const l=v?.economic_ledger,invalid=()=>null,n=x=>Number.isSafeInteger(x)&&x>=0,num=x=>typeof x==="number"&&Number.isFinite(x);
 if(!l||l.kind!=="KRYPTO_ECONOMIC_LEDGER_V1"||l.status!=="COMPLETE_CLOUD_RECEIPTS_ONLY"||v.series?.length!==1||v.series[0]?.status!=="active"||l.series_id!==v.series[0].series_id||l.read_at!==v.read_at||!Number.isFinite(Date.parse(v.read_at))||l.real_money!==false||l.live_positions_verified!==false||!n(l.receipt_count)||l.receipt_count>5000)return invalid();
 const s=l.stats,hs=l.horizons,cs=l.candidates,keys=["candidate_count","entry_count","entry_without_exit_count","exit_count","unclear_candidates","closed_with_net_count"],dec=["WAIT","REJECT","BUY_SCOUT","UNKNOWN"],cats=["no_buy_mature","estimated_paper_mature","censored","not_due","missing_or_unresolved","conflict"];
 if(!s||!keys.every(k=>n(s[k]))||!s.initial||!dec.every(k=>n(s.initial[k]))||dec.reduce((a,k)=>a+s.initial[k],0)!==s.candidate_count||s.candidate_count>l.receipt_count||s.entry_without_exit_count+s.exit_count!==s.entry_count||s.entry_count+s.unclear_candidates>s.candidate_count||s.closed_with_net_count>s.exit_count)return invalid();
 if(s.net_eur!==null&&(!num(s.net_eur)||!s.exit_count||s.unclear_candidates||s.closed_with_net_count!==s.exit_count))return invalid();
 if(!Array.isArray(hs)||hs.length!==3||!hs.every((h,i)=>h?.hours===[6,24,72][i]&&cats.every(k=>n(h[k]))&&cats.reduce((a,k)=>a+h[k],0)===s.candidate_count))return invalid();
 if(l.candidate_list_limit!==30||!Array.isArray(cs)||cs.length!==Math.min(30,s.candidate_count)||new Set(cs.map(c=>c?.candidate_id)).size!==cs.length)return invalid();
 for(const c of cs){
 if(typeof c?.candidate_id!=="string"||typeof c.pair!=="string"||!c.pair.endsWith("/EUR")||!dec.includes(c.initial_decision)||!["UNCLEAR","EXIT_RECORDED","ENTRY_WITHOUT_EXIT_RECEIPT","NO_ENTRY_RECEIPT"].includes(c.status)||!Array.isArray(c.followups)||c.followups.length!==3)return invalid();
 if(!["entry_ask_eur","entry_qty","entry_fee_eur","exit_bid_eur","exit_net_eur"].every(k=>c[k]===null||num(c[k])))return invalid();
 const hasEntry=["EXIT_RECORDED","ENTRY_WITHOUT_EXIT_RECEIPT"].includes(c.status),hasExit=c.status==="EXIT_RECORDED";
 if(hasEntry?(!Number.isFinite(Date.parse(c.entry_at))||!num(c.entry_ask_eur)||c.entry_ask_eur<=0||!num(c.entry_qty)||c.entry_qty<=0||!num(c.entry_fee_eur)||c.entry_fee_eur<0):c.entry_at!==null||c.entry_ask_eur!==null||c.entry_qty!==null||c.entry_fee_eur!==null)return invalid();
 if(hasExit?(!Number.isFinite(Date.parse(c.exit_at))||Date.parse(c.exit_at)<Date.parse(c.entry_at)):c.exit_at!==null||c.exit_bid_eur!==null||c.exit_net_eur!==null)return invalid();
 for(let i=0;i<3;i++){const h=c.followups[i];if(!h||h.hours!==[6,24,72][i]||!cats.includes(h.status))return invalid();
 if(h.status==="no_buy_mature"&&(hasEntry||c.status==="UNCLEAR"||![h.mfe_pct,h.mae_pct,h.close_return_pct].every(num)||h.estimated_net_eur!=null||h.estimated_return_pct!=null))return invalid();
 if(h.status==="estimated_paper_mature"&&(!hasEntry||![h.estimated_net_eur,h.estimated_return_pct].every(num)))return invalid();
 if(!["no_buy_mature","estimated_paper_mature"].includes(h.status)&&[h.estimated_net_eur,h.estimated_return_pct,h.mfe_pct,h.mae_pct,h.close_return_pct].some(x=>x!=null))return invalid();}
 }
 return {current,ledger:l};
}
function economicPanels(v,current=true){
 const m=economicViewModel(v,current);
 if(!m)return [panel(el('h3','Wirtschaftsauswertung der gesamten Serie','warn'),el('p','Der vorhandene Cloud-Zugang liefert noch keinen bestätigten vollständigen Serienexport. Die historischen Handelsbelege werden getrennt oben ausgewiesen.'))];
 const l=m.ledger,s=l.stats,eur=x=>typeof x==='number'?new Intl.NumberFormat('de-DE',{style:'currency',currency:'EUR',maximumFractionDigits:6}).format(x):'Nicht belegt',pct=x=>typeof x==='number'?new Intl.NumberFormat('de-DE',{maximumFractionDigits:3}).format(x)+' %':'Nicht belegt';
 const cards=[panel(el('h3',m.current?'Wirtschaftliche Belege der gesamten aktiven Serie':'Letzter erfolgreicher Wirtschaftsdatenabruf',m.current?'blue':'warn'),el('small','Stand: '+time(l.read_at)),el('p',l.receipt_count+' Cloud-Journalbelege · '+s.candidate_count+' Kandidaten'),el('p','Erstentscheidungen: '+s.initial.WAIT+' WAIT · '+s.initial.REJECT+' REJECT · '+s.initial.BUY_SCOUT+' BUY · '+s.initial.UNKNOWN+' unklar'),el('small','Nicht synchronisierte lokale Belege fehlen.')),panel(el('h3','Virtuelle Handelsbelege'),el('p','Einstiege: '+s.entry_count+' · Abschlüsse: '+s.exit_count),el('p','Einstiegsbelege ohne Abschlussbeleg: '+s.entry_without_exit_count),el('p','Aktuell offene Positionen: nicht nachgewiesen','warn'),el('p','Belegtes Netto aus Abschlüssen: '+eur(s.net_eur)),el('small','Unklare Kandidaten: '+s.unclear_candidates+'. Keine realen Börsenausführungen.'))];
 for(const h of l.horizons)cards.push(panel(el('h3',h.hours+'-Stunden-Nachbetrachtung'),el('p','Gereifte virtuelle Schätzungen: '+h.estimated_paper_mature+' · Kursbeobachtungen ohne Einstieg: '+h.no_buy_mature),el('p','Noch nicht fällig: '+h.not_due+' · fehlend/ungeklärt: '+h.missing_or_unresolved+' · Datenlücken: '+h.censored+' · widersprüchlich: '+h.conflict),el('small','Keine Addition verschiedener Zeitfenster zu einem Gewinn.')));
 const list=el('details');list.append(el('summary','Einzelne Kandidaten (maximal 30)'));
 for(const c of l.candidates){const box=panel(el('h3',c.pair),el('small','Erstentscheidung: '+c.initial_decision));if(c.entry_at)box.append(el('p','Virtueller Einstieg: '+eur(c.entry_ask_eur)+' · Menge '+c.entry_qty+' · Gebühr '+eur(c.entry_fee_eur)));if(c.exit_at)box.append(el('p','Abschlussbeleg: '+eur(c.exit_net_eur)));for(const h of c.followups){let label={no_buy_mature:'Kursentwicklung ohne Einstieg',estimated_paper_mature:'Geschätztes Paper-Netto',not_due:'Noch nicht fällig',censored:'Datenlücke',conflict:'Widersprüchlich',missing_or_unresolved:'Fehlend oder ungeklärt'}[h.status];if(h.status==='no_buy_mature')label+=' · Hoch '+pct(h.mfe_pct)+' · Tief '+pct(h.mae_pct)+' · Ende '+pct(h.close_return_pct);if(h.status==='estimated_paper_mature')label+=' · '+eur(h.estimated_net_eur)+' ('+pct(h.estimated_return_pct)+')';box.append(el('p',h.hours+'h: '+label));}list.append(box);}
 cards.push(panel(list));return cards;
}