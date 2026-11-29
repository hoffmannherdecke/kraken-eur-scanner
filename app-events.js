'use strict';
function observeAppEvents(previous,snapshot,current=true){
 const empty={series:null,readAt:null,items:[]};
 if(!current)return previous||empty;
 const series=Array.isArray(snapshot?.series)&&snapshot.series.length===1&&snapshot.series[0]?.status==="active"?snapshot.series[0].series_id:null;
 const now=Date.parse(snapshot?.read_at);
 if(typeof series!=="string"||!series||!Number.isFinite(now)||!Array.isArray(snapshot?.decisions))return empty;
 if(!previous||previous.series!==series||!Number.isFinite(previous.readAt)||now<previous.readAt)return {series,readAt:now,items:[]};
 const items=new Map(previous.items.map(e=>[e.id,e]));
 const h=paperTradeHistory(snapshot);for(const d of [...snapshot.decisions.filter(d=>d.phase!=='PAPER_FILL'&&d.phase!=='PAPER_EXIT'),...(h?h.rows:[])]){
 const received=Date.parse(d?.received_at),known=Date.parse(d?.source_known_at);
 if(typeof d?.candidate_id!=="string"||!d.candidate_id||typeof d.pair!=="string"||!/^[A-Z0-9]{1,20}\/EUR$/.test(d.pair)||!Number.isFinite(received)||!Number.isFinite(known)||known>received||received<=previous.readAt||received>now)continue;
 const label=d.phase==="P4_VALIDATION"&&d.result==="BUY_SCOUT"?"Einstiegsentscheidung – Füllung nicht belegt":d.phase==="PAPER_FILL"&&d.result==="PAPER_FILLED"?"Virtueller Paper-Einstieg belegt":d.phase==="PAPER_EXIT"&&d.result==="CLOSED"?"Paper-Abschluss belegt":null;
 if(!label)continue;
 const id=typeof d.event_id==='string'?'trade:'+d.event_id:JSON.stringify([d.candidate_id,d.phase,d.result,received]);
 items.set(id,{id,pair:d.pair,candidateId:d.candidate_id,kind:d.phase==='PAPER_FILL'?'entry':d.phase==='PAPER_EXIT'?'exit':'decision',label,known:d.source_known_at,received:d.received_at});
 }
 return {series,readAt:now,items:[...items.values()].sort((a,b)=>Date.parse(b.received)-Date.parse(a.received)||a.id.localeCompare(b.id)).slice(0,20)};
}
// Read-only view of existing original data; no Slack calls or new polling.
function messageCenterHistory(v,observed){
 const sid=v?.series?.length===1&&v.series[0]?.status==='active'?v.series[0].series_id:null,at=Date.parse(v?.read_at);
 if(typeof sid!=='string'||!sid||!Number.isFinite(at))return {complete:false,items:[],truncated:false};
 const h=paperTradeHistory(v),items=new Map(),filled=new Set(),recent=x=>Number.isFinite(Date.parse(x))&&Date.parse(x)<=at&&Date.parse(x)>=at-7*86400000;
 for(const d of h?.rows||[]){
  filled.add(d.candidate_id);
  if(!recent(d.source_known_at))continue;
  const entry=d.phase==='PAPER_FILL',id='trade:'+d.event_id;
  items.set(id,{id,pair:d.pair,candidateId:d.candidate_id,kind:entry?'entry':'exit',label:entry?'Paper-Einstieg belegt':'Paper-Abschlussbeleg',known:d.source_known_at});
 }
 const session=observed?.series===sid?observed.items:[];
 for(const e of session)if(e.kind==='entry'||e.kind==='exit')filled.add(e.candidateId);
 for(const e of session)if(recent(e.known)&&!items.has(e.id)&&!(e.kind==='decision'&&filled.has(e.candidateId)))items.set(e.id,e);
 const rows=[...items.values()].sort((a,b)=>Date.parse(b.known)-Date.parse(a.known)||a.id.localeCompare(b.id));
 return {complete:!!h,items:rows.slice(0,20),truncated:rows.length>20};
}
function messageCenterPermission(n){
 return n==='unbounded'?['Unbefristete Paper-Freigabe belegt','good']:n==='expired'||n==='review_due'?['Prüfhinweis zur Betriebsfrist oberhalb der Übersicht beachten','warn']:n==='not_due'?['Zuletzt belegte Frist noch nicht fällig','muted']:['Betriebsberechtigung nicht eindeutig belegt','muted'];
}
let appEventState=null,messageSeen=new Set(),messageSeries=null;
function resetAppEvents(){appEventState=null;messageSeen=new Set();messageSeries=null;put('app-events');}
function paintMessageCenterStatus(){
 const target=$('message-center-status');if(!target||!data||document.hidden)return;
 const elapsed=healthReceiptMs===null?NaN:(Date.now()-healthReceiptMs)/1000,h=healthModel(data,elapsed,healthConnected),age=Date.now()-noticeChecked;
 const n=noticeModel(data,noticeRecord,!!noticeRecord&&age>=0&&age<=NOTICE_MAX_AGE,healthConnected&&noticeCloudCurrent);
 const permission=messageCenterPermission(n.state),key=JSON.stringify([h.label,h.tone,h.hostAt,permission]);
 if(target.dataset.key===key)return;target.dataset.key=key;
 const system=el('div',undefined,'message-center-row'),button=el('button','Systemdetails');button.type='button';button.addEventListener('click',()=>document.querySelector('nav button[data-page="system"]')?.click());
 const text=el('div');text.append(el('strong','Systembetrieb'),el('p',h.label,h.tone==='good'?'good':h.tone==='bad'||h.tone==='warn'?'warn':'muted'),el('small','Originalhost / Supabase · '+time(h.hostAt)));system.append(text,button);
 const p=el('div',undefined,'message-center-row');p.append(el('div'));p.firstChild.append(el('strong','Betriebsberechtigung'),el('p',permission[0],permission[1]),el('small','Quelle: bestehender GitHub-Originalnachweis'));
 target.replaceChildren(system,p);
}
function renderAppEvents(v,current=true){
 appEventState=observeAppEvents(appEventState,v,current);
 const sid=appEventState.series;if(sid!==messageSeries){messageSeries=sid;messageSeen=new Set();}
 const root=$('app-events'),wasOpen=root.querySelector('details[data-message-history]')?.open??false;
 const m=messageCenterHistory(v,appEventState),fresh=new Set(appEventState.items.map(x=>x.id)),unread=m.items.filter(x=>fresh.has(x.id)&&!messageSeen.has(x.id));
 const p=panel(el('h3','Status & Meldungen'),el('small','Originaldaten haben Vorrang. Keine zusätzliche Slack-Abfrage.'));
 const status=el('div');status.id='message-center-status';p.append(status);
 if(!current)p.append(el('p','Keine aktuelle Cloud-Verbindung – zuletzt belegte Ereignisse.','warn'));
 const list=el('details');list.dataset.messageHistory='1';list.open=wasOpen||unread.length>0;
 list.append(el('summary','Paper-Meldungen · '+m.items.length+' sichtbar'+(unread.length?' · '+unread.length+' neu':'')),el('small','Letzte 7 Tage, höchstens 20 Ereignisse. Keine vollständige Meldungs- oder Positionshistorie.'));
 if(!m.complete)list.append(el('p','Handelsbeleg-Historie nicht vollständig verfügbar.','warn'));
 if(!m.items.length)list.append(el('p','Keine entsprechenden Meldungen im vorliegenden Abruf.','muted'));
 if(m.truncated)list.append(el('small','Weitere Ereignisse nicht angezeigt.'));
 for(const e of m.items){const row=el('div',undefined,'message-center-row'),d=el('div');d.append(el('strong',e.pair),el('p',e.label+(fresh.has(e.id)&&!messageSeen.has(e.id)?' · Neu':'')),el('small','Belegt: '+time(e.known)+' · Quelle: '+(e.kind==='decision'?'Entscheidungsbeleg':'Paper-Originalbeleg')));row.append(d);list.append(row);}
 if(unread.length){const b=el('button','Gelesen markieren (diese Sitzung)');b.type='button';b.addEventListener('click',()=>{for(const e of unread)messageSeen.add(e.id);renderAppEvents(v,current);});list.append(b);}
 p.append(list,el('small','Speicher-, separate Watchdog- und ergänzende Slack-Meldungen: noch nicht vollständig angebunden. Fehlende Meldungen sind keine Entwarnung.','message-center-gap'),el('small','Dringende Push-Meldungen bleiben in Slack. Keine Reparatur oder Freigabe durch die App.'));
 put('app-events',p);paintMessageCenterStatus();
}
const renderNoticesBeforeMessageCenter=renderNotices;
renderNotices=function(v,current=true){renderNoticesBeforeMessageCenter(v,current);paintMessageCenterStatus();};
