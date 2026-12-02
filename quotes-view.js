'use strict';
function quotePairs(v,receiptPairs=[]){
 if(!Array.isArray(v?.series)||v.series.length!==1||v.series[0].status!=="active"||!Array.isArray(v.decisions))return [];
 if(receiptPairs.length)return [...new Set(receiptPairs.filter(p=>typeof p==='string'&&/^[A-Z0-9]{1,20}\/EUR$/.test(p)))].slice(0,15);
 return [...new Set(["BTC/EUR","ETH/EUR","SOL/EUR",...v.decisions.map(d=>d?.pair).filter(p=>typeof p==="string"&&/^[A-Z0-9]{1,20}\/EUR$/.test(p))])].slice(0,15);
}
function pairCatalog(json){
 if(!Array.isArray(json?.error)||json.error.length||!json.result||Array.isArray(json.result)||typeof json.result!=="object")throw Error("Kraken-Paarliste nicht verfügbar");
 const map=new Map(),amb=new Set();
 for(const [key,p] of Object.entries(json.result)){
 if(!/^[A-Za-z0-9.]{1,40}$/.test(key)||typeof p?.wsname!=="string"||!p.wsname.endsWith("/EUR"))continue;
 const pair=p.wsname==="XBT/EUR"?"BTC/EUR":p.wsname;
 if(!/^[A-Z0-9]{1,20}\/EUR$/.test(pair))continue;
 if(map.has(pair)&&map.get(pair)!==key)amb.add(pair);
 map.set(pair,key);
 }for(const p of amb)map.delete(p);return map;
}
function quoteRows(json,pairs,catalog){
 if(!Array.isArray(json?.error)||json.error.length||!json.result||typeof json.result!=="object"||Array.isArray(json.result))throw Error("Kraken-Kurse nicht verfügbar");
 const n=x=>typeof x==="string"&&x.trim()!==""&&Number.isFinite(Number(x))&&Number(x)>0?Number(x):null;
 return pairs.map(pair=>{
 const key=catalog.get(pair),r=key&&Object.hasOwn(json.result,key)?json.result[key]:null;
 const last=n(r?.c?.[0]),bid=n(r?.b?.[0]),ask=n(r?.a?.[0]),open=n(r?.o);
 if(!last||!bid||!ask||ask<bid)return {pair,available:false};
 return {pair,available:true,last,bid,ask,change:open?(last/open-1)*100:null};
 });
}
function candleRows(json,key,now){
 if(!Array.isArray(json?.error)||json.error.length||!json.result||!Object.hasOwn(json.result,key)||!Array.isArray(json.result[key]))throw Error("Kraken-Kerzen nicht verfügbar");
 const a=json.result[key].slice(0,-1).filter(r=>Array.isArray(r)&&Number.isSafeInteger(r[0])&&r[0]*1000+900000<=now&&r[0]*1000>=now-86400000).map(r=>({t:r[0]*1000,p:typeof r[4]==="string"?Number(r[4]):NaN}));
 if(a.length<2||a.some((r,i)=>!Number.isFinite(r.p)||r.p<=0||i>0&&r.t<=a[i-1].t))throw Error("Kein belastbarer Kursverlauf");
 return a;
}
let quotesGeneration=0,quotesBusy=false,quotesAttempt=0,quotesCatalog=null,quotesCatalogAt=0,quotesSelection='',quotesLast=null,chartGeneration=0,chartBusy=false;
// Share the existing bounded public quote cache; never request a second feed.
const receiptQuoteSources=new WeakMap();
function receiptQuotePairs(){
 return [...new Set([...document.querySelectorAll('.paper-entry-mark')].filter(n=>!n.closest('[hidden]')&&receiptQuoteSources.get(n)?.current).map(n=>receiptQuoteSources.get(n).entry.pair))].slice(0,15);
}
// Extend the same bounded ticker request only when the verified finance view
// needs more pairs. Never silently truncate a claimed complete valuation.
function financeQuoteSelection(v,financePairs,receiptPairs,marketVisible){
 if(marketVisible)return quotePairs(v,[]);
 const baseline=quotePairs(v,receiptPairs);
 if(!Array.isArray(v?.series)||v.series.length!==1||v.series[0].status!=='active'||!Array.isArray(v.decisions)||!Array.isArray(financePairs)||!financePairs.length)return baseline;
 const finance=[...new Set(financePairs)];
 if(finance.some(p=>typeof p!=='string'||!/^[A-Z0-9]{1,20}\/EUR$/.test(p))||finance.length>PAPER_FINANCE_QUOTE_PAIR_LIMIT)return baseline;
 return [...new Set([...finance,...baseline])].slice(0,PAPER_FINANCE_QUOTE_PAIR_LIMIT);
}
function activeQuotePairs(){const finance=typeof paperFinanceOpenPairs==='function'?paperFinanceOpenPairs():[];return financeQuoteSelection(data,finance,receiptQuotePairs(),!$('market').hidden);}
function renderReceiptQuoteCard(node){
 const s=receiptQuoteSources.get(node),cache=quotesLast;
 const q=cache?.rows.find(r=>r.pair===s?.entry.pair);
 const m=s?.current&&healthConnected&&cache&&!cache.stale&&typeof paperEntryMark==='function'?paperEntryMark(s.entry,q,cache.at,Date.now()):null;
 const key=m?JSON.stringify(m):'unknown';
 if(node.dataset.markKey===key)return;
 node.dataset.markKey=key;
 const money=x=>paperFinanceEur(Math.round(x*100)/100);
 const signed=x=>(Math.round(x*100)>0?'+':'')+money(x);
 const tone=x=>Math.round(x*100)>0?'good':Math.round(x*100)<0?'warn':'muted';
 const title=el('h3','Wertentwicklung seit Kauf');
 const note=el('small','Nur ursprüngliche Kaufmenge, ohne Teilverkäufe; kein bestätigter Positionswert.','paper-receipt-meta');
 if(!m){node.replaceChildren(title,el('p','Aktueller Geldkurs / Gegenwert: nicht verfügbar oder veraltet','muted'),note);return;}
 const pct=new Intl.NumberFormat('de-DE',{minimumFractionDigits:2,maximumFractionDigits:2,signDisplay:'exceptZero'}).format(m.percent);
 node.replaceChildren(title,el('small','Gegenwert der ursprünglichen Kaufmenge'),el('div',money(m.value),'num'),el('p',signed(m.delta)+' ('+pct+' %) · vor Gebühren',tone(m.delta)),el('p','Aktueller Geldkurs: '+quotePrice(m.bid)),el('p','Nach Kaufgebühr, vor Verkauf: '+signed(m.net),tone(m.net)));
 if(m.estimatedExitFee!==null)node.append(el('small','Verkaufsgebühr geschätzt (gleicher Satz wie Kauf): '+money(m.estimatedExitFee),'paper-receipt-meta'),el('p','Nach geschätzten Gebühren: '+signed(m.estimatedNet),tone(m.estimatedNet)));
 node.append(el('small','Kraken-Geldkurs beim Abruf: '+time(m.at),'paper-receipt-meta'),note);
}
function makeReceiptQuoteCard(entry,current){
 const node=el('div',undefined,'paper-entry-mark');receiptQuoteSources.set(node,{entry,current});renderReceiptQuoteCard(node);return node;
}
function paintReceiptQuoteCards(){
 if(document.hidden)return;
 if(typeof paperFinanceRefreshVisible==='function')paperFinanceRefreshVisible();
 for(const node of document.querySelectorAll('.paper-entry-mark'))if(!node.closest('[hidden]'))renderReceiptQuoteCard(node);
}
const quotePrice=x=>new Intl.NumberFormat('de-DE',{maximumSignificantDigits:9}).format(x)+' €';
async function krakenPublic(path,params={}){
 const url=new URL('https://api.kraken.com/0/public/'+path);for(const [k,v] of Object.entries(params))url.searchParams.set(k,v);
 const ctrl=new AbortController(),timer=setTimeout(()=>ctrl.abort(),12000);
 try{const r=await fetch(url,{method:'GET',credentials:'omit',referrerPolicy:'no-referrer',cache:'no-store',signal:ctrl.signal});if(!r.ok)throw Error('Kraken nicht erreichbar');return await r.json();}finally{clearTimeout(timer);}
}
function resetQuotes(){
 quotesGeneration++;chartGeneration++;quotesBusy=false;chartBusy=false;quotesAttempt=0;quotesSelection='';quotesLast=null;
 $('quote-note').textContent='Abruf bei sichtbarer Marktansicht.';$('quote-list').replaceChildren();$('quote-chart').replaceChildren();$('quote-pair').replaceChildren();$('quote-chart-btn').disabled=true;
}
function quoteVisible(){return !!data&&healthConnected&&!document.hidden&&(!$('market').hidden||receiptQuotePairs().length>0||(typeof paperFinanceOpenPairs==='function'&&paperFinanceOpenPairs().length>0));}
function quoteRender(rows,at,stale=false){
 const items=rows.map(r=>{
 const p=panel(el('h3',r.pair));
 if(!r.available){p.append(el('p','Kurs nicht verfügbar','warn'));return p;}
 p.append(el('p',quotePrice(r.last),'quote-number'),el('p','Geld '+quotePrice(r.bid)+' · Brief '+quotePrice(r.ask),'sub'));
 if(r.change!==null)p.append(el('small',(r.change>=0?'+':'')+r.change.toFixed(2).replace('.',',')+' % seit 00:00 UTC'));
 return p;});
 put('quote-list',...items);
 $('quote-note').textContent=(stale?'Letzter erfolgreicher Abruf – nicht aktuell: ':'Kraken-Abruf: ')+time(at)+' · Zeitpunkt des letzten einzelnen Handels nicht belegt.';
}
async function refreshQuotes(force=false){
 paintReceiptQuoteCards();
 if(!quoteVisible()||quotesBusy)return;
 const pairs=activeQuotePairs(),selection=pairs.join(',');
 if(!pairs.length){resetQuotes();return;}
 if(!force&&(Date.now()-quotesAttempt<10000||selection===quotesSelection&&Date.now()-quotesAttempt<60000))return;
 const g=quotesGeneration;quotesBusy=true;quotesAttempt=Date.now();
 if(selection!==quotesSelection){chartGeneration++;chartBusy=false;quotesLast=null;put('quote-list');put('quote-chart');$('quote-pair').replaceChildren();$('quote-chart-btn').disabled=true;quotesSelection=selection;}
 $('quote-note').textContent='Öffentliche Kraken-Kurse werden abgerufen …';
 try{
 if(!quotesCatalog||Date.now()-quotesCatalogAt>3600000){const cat=pairCatalog(await krakenPublic('AssetPairs'));if(g!==quotesGeneration)return;quotesCatalog=cat;quotesCatalogAt=Date.now();}
 const keys=pairs.map(p=>quotesCatalog.get(p)).filter(Boolean);
 if(!keys.length)throw Error('Keine eindeutigen EUR-Paare');
 const rows=quoteRows(await krakenPublic('Ticker',{pair:keys.join(',')}),pairs,quotesCatalog);
 if(g!==quotesGeneration)return;
 if(activeQuotePairs().join(',')!==selection){quotesAttempt=0;return;}
 const at=new Date().toISOString();quotesLast={rows,at};quoteRender(rows,at);paintReceiptQuoteCards();
 const old=$('quote-pair').value;$('quote-pair').replaceChildren();for(const p of pairs.filter(p=>quotesCatalog.has(p))){const o=el('option',p);o.value=p;$('quote-pair').append(o);}if([...$('quote-pair').options].some(o=>o.value===old))$('quote-pair').value=old;$('quote-chart-btn').disabled=!$('quote-pair').value;
 }catch{if(g!==quotesGeneration)return;if(quotesLast){quotesLast.stale=true;quoteRender(quotesLast.rows,quotesLast.at,true);}paintReceiptQuoteCards();if(!quotesLast){$('quote-note').textContent='Kraken-Abruf fehlgeschlagen (Netz, Browser oder API). Keine Ersatzkurse.';put('quote-list');}}finally{if(g===quotesGeneration)quotesBusy=false;}
}
function showQuoteChart(pair,rows){
 const lo=Math.min(...rows.map(r=>r.p)),hi=Math.max(...rows.map(r=>r.p)),span=hi-lo||lo*0.01,start=rows[0].t,end=rows.at(-1).t;
 const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');svg.setAttribute('viewBox','0 0 320 116');svg.setAttribute('role','img');svg.setAttribute('aria-label',pair+' Schlusskurse der abgeschlossenen 15-Minuten-Intervalle');svg.classList.add('quote-chart-svg');
 const x=r=>10+300*(r.t-start)/(end-start),y=r=>106-96*(r.p-lo)/span;let segment=[];
 const flush=()=>{if(segment.length){const path=document.createElementNS(svg.namespaceURI,'polyline');path.setAttribute('points',segment.map(r=>x(r)+','+y(r)).join(' '));path.setAttribute('fill','none');path.setAttribute('stroke','currentColor');path.setAttribute('stroke-width','2');svg.append(path);segment=[];}};
 for(let i=0;i<rows.length;i++){if(i&&rows[i].t-rows[i-1].t!==900000)flush();segment.push(rows[i]);}flush();
 const p=panel(el('h3',pair+' · bis zu 24 Stunden'),svg,el('p','Minimum '+quotePrice(lo)+' · Maximum '+quotePrice(hi),'sub'),el('small','Erste bis letzte abgeschlossene 15-Minuten-Kerze: '+time(new Date(start+900000).toISOString())+' – '+time(new Date(end+900000).toISOString())),el('p','Kursverlauf beim Abruf. Lücken werden nicht verbunden. Keine historischen Einstiegspreise aus diesen Kursen ableiten.','sub'));
 const events=(data?.decisions||[]).filter(d=>d.pair===pair);if(events.length){p.append(el('h3','Letzte belegte Entscheidungen (separat)'));for(const d of events)p.append(el('p',time(d.source_known_at)+' · '+(statuses[d.result]?.[0]||d.result),'sub'));}
 put('quote-chart',p);
}
async function loadQuoteChart(){
 if(!quoteVisible()||chartBusy||!quotesCatalog)return;
 const pair=$('quote-pair').value,key=quotesCatalog.get(pair);if(!key)return;
 const g=++chartGeneration;chartBusy=true;put('quote-chart',panel(el('p','Kursverlauf wird geladen …')));
 try{const json=await krakenPublic('OHLC',{pair:key,interval:'15',since:String(Math.floor(Date.now()/1000)-86400)});if(g!==chartGeneration)return;showQuoteChart(pair,candleRows(json,key,Date.now()));}catch{if(g===chartGeneration)put('quote-chart',panel(el('p','Kein gültiger Kursverlauf verfügbar.','warn')));}finally{if(g===chartGeneration)chartBusy=false;}
}
$('quote-chart-btn').addEventListener('click',loadQuoteChart);
$('quote-pair').addEventListener('change',()=>{chartGeneration++;chartBusy=false;put('quote-chart');});

function markQuotesStale(){quotesGeneration++;quotesBusy=false;quotesAttempt=0;if(quotesLast){quotesLast.stale=true;quoteRender(quotesLast.rows,quotesLast.at,true);}paintReceiptQuoteCards();if(!quotesLast)$('quote-note').textContent='Kein aktueller Cloud-Abruf – automatische Kursaktualisierung pausiert.';}