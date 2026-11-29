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
// Integration seam: only the canonical strategy contract may supply adapters.
// Until it is agreed, do not read speculative fields or execute test adapters.
function paperFinancePositionView(v,current){
 if(typeof evaluatePaperFinanceSnapshot!=='function'||!current)return null;
 return evaluatePaperFinanceSnapshot(v,{},{}); 
}
function paperFinanceSummary(v,current,finance=paperFinanceModel(v)){
 const head=el('div',undefined,'paper-finance-head');
 const heading=el('div');
 heading.append(el('small','PAPER · AKTIVE SERIE','paper-finance-eyebrow'),el('h3','Finanzübersicht'));
 head.append(heading,el('span',current?(finance?'Kaufdaten belegt':'Finanzdaten fehlen'):'Letzter Abruf · nicht aktuell',current&&finance?'paper-finance-state good':'paper-finance-state warn'));
 const p=panel(head);p.className+=' paper-finance';
 const budget=typeof readPaperBudgetCents==='function'?readPaperBudgetCents(v):null;
 const balance=typeof paperPurchaseBudgetRemainder==='function'?paperPurchaseBudgetRemainder(budget,finance?.entry_cash_out_eur):null;
 const capital=el('div',undefined,'paper-finance-kpis paper-finance-budget');
 for(const [label,value,note] of [['Paper-Startbudget',budget!==null?paperFinanceEur(budget/100):null,budget!==null?'Fiktiv · zentral änderbar':'Budgetkonfiguration fehlt oder ist ungültig'],['Rechnerischer Budgetrest',balance!==null?paperFinanceEur(balance/100):null,'Budget minus Kaufkosten · ohne Verkäufe']]){
  const tile=el('div',undefined,'paper-finance-kpi');
  tile.append(el('small',label),el('strong',value??'Nicht belegt','paper-finance-number'+(value===null?' paper-finance-missing':'')),el('small',note));capital.append(tile);
 }
 p.append(capital);
 const stats=el('div',undefined,'paper-finance-kpis');
 const items=[['Kaufkosten gesamt',finance?paperFinanceEur(finance.entry_cash_out_eur):null,'Inkl. Kaufgebühren'],['Kaufvolumen',finance?paperFinanceEur(finance.entry_notional_eur):null,'Ohne Gebühren'],['Kaufgebühren',finance?paperFinanceEur(finance.entry_fees_eur):null,'Seit Serienbeginn'],['Einstiegsbelege',finance?String(finance.entry_count):null,'Gesamte aktive Serie']];
 for(const [i,[label,value,note]] of items.entries()){
  const tile=el('div',undefined,'paper-finance-kpi'+(i===0?' paper-finance-primary':''));
  tile.append(el('small',label),el('strong',value??'Nicht belegt','paper-finance-number'+(value===null?' paper-finance-missing':'')),el('small',note));
  stats.append(tile);
 }
 p.append(stats);
 const info=el('div',undefined,'paper-finance-info');
 const h=paperTradeHistory(v);
 info.append(el('small',(current?'Cloud-Stand: ':'Letzter Cloud-Stand (nicht aktuell): ')+time(v.read_at)),el('small','Serie: '+(h?h.series_id:'nicht eindeutig belegt')),el('small',h?'Abschlussbelege seit Serienbeginn: '+h.exit_total:'Abschlussbelege: nicht belegt'));
 p.append(info);
 const secondary=el('div',undefined,'paper-finance-secondary');
 secondary.append(el('h4','Positions- und Ergebnisdaten'),el('small','Positionsvertrag und Kursbewertung noch nicht angebunden.','paper-finance-note'));
 const grid=el('div',undefined,'paper-finance-unknown');
 const calculated=paperFinancePositionView(v,current);
 const eurCents=x=>Number.isSafeInteger(x)?paperFinanceEur(x/100):'Nicht belegt';
 const percent=x=>typeof x==='number'&&Number.isFinite(x)?new Intl.NumberFormat('de-DE',{maximumFractionDigits:2}).format(x)+' %':'Nicht belegt';
 const positionRows=[
  ['Frei verfügbares Kapital',eurCents(calculated?.available)],
  ['Aktuell gebundenes Kapital',eurCents(calculated?.bound)],
  ['Aktueller Positionswert',eurCents(calculated?.value)],
  ['Verkaufserlöse','Nicht belegt'],
  ['Offene Positionen und Restmengen','Nicht belegt'],
  ['Abgeschlossene Positionen','Nicht belegt'],
  ['Realisierter Nettogewinn / -verlust',eurCents(calculated?.realized)],
  ['Unrealisierter Nettogewinn / -verlust',eurCents(calculated?.unrealized)],
  ['Gesamtrendite',percent(calculated?.returnPct)],
  ['Trefferquote',percent(calculated?.hitRate)]
 ];
 for(const [label,value] of positionRows){
  const cell=el('div',undefined,'paper-finance-unknown-item');
  cell.append(el('span',label),el('small',value));grid.append(cell);
 }
 secondary.append(grid);p.append(secondary);
 p.append(el('small','Der rechnerische Budgetrest ist kein belegtes verfügbares Kapital. Restmengen, Positionswerte und Nettoergebnisse benötigen einen bestätigten Positionsbestand.','paper-finance-note'));
 return p;
}
function paperTradeReceiptCard(d,finance=null,current=true){
 const buy=d.phase==="PAPER_FILL",e=buy?finance?.byId.get(d.event_id):null;
 const p=panel(el('h3',d.pair),el('p',buy?'Paper-Kauf belegt':'Paper-Verkauf belegt',buy?'good':'muted'));
 if(e){p.append(el('p','Kaufbetrag: '+paperFinanceEur(e.qty*e.ask_eur)),el('p','Kaufkurs: '+paperFinanceEur(e.ask_eur,12)),el('p','Kaufmenge: '+new Intl.NumberFormat('de-DE',{maximumFractionDigits:12}).format(e.qty)),el('p','Kaufgebühr: '+paperFinanceEur(e.fee_eur,6)),el('p','Kaufkosten inkl. Gebühr: '+paperFinanceEur(e.qty*e.ask_eur+e.fee_eur)),el('small','Aktuelle Restmenge: nicht belegt','paper-receipt-meta'));}
 else p.append(el('p',buy?'Kaufbetrag: nicht belegt':'Verkaufserlös: nicht belegt'),el('small',buy?'Kaufkurs, Menge und Gebühr: nicht belegt':'Verkaufskurs, Gebühr und Restmenge: nicht belegt','paper-receipt-meta'));
 if(e&&typeof makeReceiptQuoteCard==='function')p.append(makeReceiptQuoteCard(e,current));
 p.append(el('small','Belegt: '+time(d.source_known_at),'paper-receipt-meta'),detail('Originalbeleg',d.phase+' · '+d.result+' · '+d.candidate_id+' · '+d.event_id));
 return p;
}
function renderTrade(v,current=true){
 const m=tradeViewModel(v,current),finance=paperFinanceModel(v);
 if(!m.available){put('trade-info',panel(el('h3','Historische Handelsbelege nicht verfügbar','warn'),el('p','Keine vollständige Datenbasis für 180 Tage und Seriengesamtzahlen. Keine Null-Aussage.')),paperFinanceSummary(v,current,finance),...economicPanels(v,current),...opportunityPanels(v,current));return;}
 const metrics=el('div',undefined,'metrics');
 metrics.append(metric(m.fillCount,'Paper-Einstiege · 180 Tage'),metric(m.exitCount,'Paper-Abschlüsse · 180 Tage'),metric(m.entryTotal,'Einstiege seit Serienbeginn'),metric(m.exitTotal,'Abschlüsse seit Serienbeginn'));
 const cards=[panel(el('h3',m.current?'Handelsbelege der aktiven Serie':'Letzter erfolgreicher Abruf',m.current?'blue':'warn'),el('p','Zeitraum: letzte 180 Tage · '+time(m.windowStart)+' bis '+time(m.readAt)),el('small','Serie: '+m.series),el('small','Alle Werte betreffen simulierten Handel.')),metrics,paperFinanceSummary(v,current,finance)];
 cards.push(el('h2','Handelsereignisse · letzte 180 Tage'));
 if(m.events.length)cards.push(...m.events.map(d=>paperTradeReceiptCard(d,finance,current)));else cards.push(panel(el('p','Keine entsprechenden Cloud-Belege in den letzten 180 Tagen.','muted')));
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