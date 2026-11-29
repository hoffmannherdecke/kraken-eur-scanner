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
// Optional original-data projection, not a new monitoring or Slack source.
function messageCenterOps(v,now,current){
 const at=Date.parse(v?.read_at),o=v?.ops_notices,valid=o?.kind==='APP_OPS_NOTICES_V1'&&o.read_at===v.read_at&&Number.isFinite(at);
 const validTime=x=>typeof x==='string'&&Number.isFinite(Date.parse(x))&&Date.parse(x)<=at;
 const events=[],missing=[];let disk=null;
 for(const [key,label] of [['mini','Mini-PC-Erreichbarkeit'],['process','Prozessüberwachung']]){
  const r=valid?o[key]:null;
  if(!r||!validTime(r.updated_at)||['last_alert_at','last_recovery_at'].some(k=>r[k]!==null&&(!validTime(r[k])||Date.parse(r[k])>Date.parse(r.updated_at)))){missing.push(label);continue;}
  for(const [k,kind] of [['last_alert_at','Warnung'],['last_recovery_at','Entwarnung']])if(r[k]&&Date.parse(r[k])>=at-7*86400000)events.push({source:label,kind,at:r[k]});
 }
 events.sort((a,b)=>Date.parse(b.at)-Date.parse(a.at));
 const d=valid?o.disk:null;
 if(d&&typeof d.ok==='boolean'&&validTime(d.observed_at)){
  const numeric=typeof d.free_gb==='number'&&typeof d.total_gb==='number'&&Number.isFinite(d.free_gb)&&Number.isFinite(d.total_gb)&&d.free_gb>=0&&d.total_gb>0&&d.free_gb<=d.total_gb;
  disk={at:d.observed_at,ok:d.ok,free:numeric?d.free_gb:null,total:numeric?d.total_gb:null,current:!!current&&Number.isFinite(now)&&now>=Date.parse(d.observed_at)&&now-Date.parse(d.observed_at)<=300000};
 }
 return {events,missing,disk,current:!!current};
}
let appEventState=null,messageSeen=new Set(),messageSeries=null;
function resetAppEvents(){appEventState=null;messageSeen=new Set();messageSeries=null;put('app-events');}
// Presentation only: decorative SVGs, native details/summary keyboard behavior.
function messageCenterIcon(kind){
 const paths={shield:'M12 22s8-4 8-11V5l-8-3-8 3v6c0 7 8 11 8 11z M9 12l2 2 4-4',trade:'M3 7h17 M16 3l4 4-4 4 M21 17H4 M8 13l-4 4 4 4',warning:'M10.3 4a2 2 0 0 1 3.4 0l8 14a2 2 0 0 1-1.7 3H4a2 2 0 0 1-1.7-3z M12 9v4 M12 17h.01',disk:'M3 6c0-4 18-4 18 0s-18 4-18 0z M3 6v12c0 4 18 4 18 0V6 M3 12c0 4 18 4 18 0',chevron:'m9 6 6 6-6 6',entry:'M12 4v16 M5 13l7 7 7-7',exit:'M12 20V4 M5 11l7-7 7 7',decision:'M12 3v18 M3 12h18'};
 const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');
 for(const [k,v] of Object.entries({viewBox:'0 0 24 24',fill:'none',stroke:'currentColor','stroke-width':'1.7','stroke-linecap':'round','stroke-linejoin':'round','aria-hidden':'true',focusable:'false'}))svg.setAttribute(k,v);
 const path=document.createElementNS(svg.namespaceURI,'path');path.setAttribute('d',paths[kind]||paths.decision);svg.append(path);return svg;
}
function messageCenterHeading(kind,title,subtitle,tone='muted',expandable=true){
 const icon=el('span',undefined,'mc-icon mc-'+kind);icon.append(messageCenterIcon(kind));
 const text=el('span',undefined,'mc-text');text.append(el('strong',title),el('small',subtitle,tone));
 const children=[icon,text];
 if(expandable){const arrow=el('span',undefined,'mc-chevron');arrow.append(messageCenterIcon('chevron'));children.push(arrow);}
 return children;
}
function paintMessageCenterStatus(){
 const target=$('message-center-status');if(!target||!data||document.hidden)return;
 const elapsed=healthReceiptMs===null?NaN:(Date.now()-healthReceiptMs)/1000,age=Date.now()-noticeChecked;
 const current=healthConnected&&Number.isFinite(elapsed)&&elapsed>=0&&elapsed<=CLOUD_RESPONSE_STALE_SEC;
 const n=noticeModel(data,noticeRecord,!!noticeRecord&&age>=0&&age<=NOTICE_MAX_AGE,current&&noticeCloudCurrent);
 const permission=messageCenterPermission(n.state),ops=messageCenterOps(data,Date.parse(data.read_at)+elapsed*1000,current),key=JSON.stringify([permission,n.source,ops]);
 if(target.dataset.key===key)return;target.dataset.key=key;
 const p=el('div',undefined,'mc-permission');p.append(...messageCenterHeading('shield','Betriebsberechtigung',permission[0],permission[1],false));
 if(n.source){const link=noticeLink(n.source);link.classList.add('mc-proof');p.append(link);}
 target.replaceChildren(p);
 const warnings=$('message-center-warnings'),storage=$('message-center-storage');
 if(warnings){
  warnings.querySelector('summary').replaceChildren(...messageCenterHeading('warning','Warnungen und Entwarnungen',(ops.events.length?ops.events.length+' gespeicherte Übergänge':'Keine jüngeren Übergänge belegt')+' · Teilabdeckung'+(!ops.current?' · nicht aktuell':'')));
  const body=warnings.querySelector('.message-center-body');body.replaceChildren();
  for(const e of ops.events){body.append(el('p',e.source+' · '+e.kind,e.kind==='Warnung'?'warn':'muted'),el('small',time(e.at)));}
  if(ops.missing.length)body.append(el('small','Daten fehlen: '+ops.missing.join(', ')));
  body.append(el('small','Letzte gespeicherte Alarm- und Recovery-Zeitpunkte je Cloud-Meldeweg, maximal 7 Tage. Keine vollständige Slack-Historie; separater Watchdog nicht angebunden. Aktueller Systemzustand: Statusbalken oben.'));
 }
 if(storage){
  const d=ops.disk,fmt=x=>new Intl.NumberFormat('de-DE',{maximumFractionDigits:1}).format(x)+' GB';
  const label=!d?'C: nicht belegt':(d.free===null?'C: Kapazität nicht belegt':'C: '+fmt(d.free)+' frei von '+fmt(d.total))+(d.ok?'':' · Warnung')+(d.current?'':' · nicht aktuell');
  storage.querySelector('summary').replaceChildren(...messageCenterHeading('disk','Speicherkapazität',label,d&&!d.ok?'warn':d?.current?'good':'muted'));
  const body=storage.querySelector('.message-center-body');body.replaceChildren();
  if(d)body.append(el('p',d.ok?'Letzte Originalprüfung positiv':'Originalprüfung meldet eine Abweichung',d.ok&&d.current?'good':!d.ok?'warn':'muted'),el('small','Mini-PC · '+time(d.at)));
  body.append(el('small','Weitere Laufwerke, GitHub- und Supabase-Kapazitäten noch nicht über die App belegt. Keine neue Kapazitätsüberwachung.'));
 }
}
function messageCenterSection(id,open){
 const d=el('details',undefined,'message-center-section');d.id=id;d.open=open;d.append(el('summary'),el('div',undefined,'message-center-body'));return d;
}
function renderAppEvents(v,current=true){
 appEventState=observeAppEvents(appEventState,v,current);
 const sid=appEventState.series;if(sid!==messageSeries){messageSeries=sid;messageSeen=new Set();}
 const root=$('app-events'),wasOpen=root.querySelector('details[data-message-history]')?.open??false;
 const open=id=>root.querySelector('#'+id)?.open??false;
 const m=messageCenterHistory(v,appEventState),fresh=new Set(appEventState.items.map(x=>x.id)),unread=m.items.filter(x=>fresh.has(x.id)&&!messageSeen.has(x.id));
 const p=panel();p.classList.add('message-center-compact');
 const status=el('div');status.id='message-center-status';p.append(status);
 if(!current)p.append(el('p','Letzter Cloud-Stand · nicht aktuell','warn'));
 const list=el('details',undefined,'message-center-section');list.dataset.messageHistory='1';list.open=wasOpen||unread.length>0;
 const summary=el('summary');summary.append(...messageCenterHeading('trade','Paper-Handelsmeldungen',m.items.length+' sichtbar'+(unread.length?' · '+unread.length+' neu':'')+(m.complete?'':' · Daten unvollständig'),unread.length?'blue':'muted'));list.append(summary);
 if(!m.items.length)list.append(el('p','Keine entsprechenden Meldungen im vorliegenden Abruf.','muted'));
 if(m.truncated)list.append(el('small','Weitere Ereignisse nicht angezeigt.'));
 for(const e of m.items){const row=el('div',undefined,'mc-event');row.append(...messageCenterHeading(e.kind==='entry'?'entry':e.kind==='exit'?'exit':'decision',e.pair,e.label+(fresh.has(e.id)&&!messageSeen.has(e.id)?' · Neu':''),fresh.has(e.id)&&!messageSeen.has(e.id)?'blue':'muted',false),el('small',time(e.known),'mc-date muted'));list.append(row);}
 if(unread.length){const b=el('button','Gelesen markieren (diese Sitzung)');b.type='button';b.addEventListener('click',()=>{for(const e of unread)messageSeen.add(e.id);renderAppEvents(v,current);});list.append(b);}
 p.append(list,messageCenterSection('message-center-warnings',open('message-center-warnings')),messageCenterSection('message-center-storage',open('message-center-storage')));
 const notes=detail('Quellen und Anzeigegrenzen','Originaldaten haben Vorrang. Paper-Meldungen: 7 Tage, höchstens 20 Ereignisse, keine vollständige Positionshistorie. Slack-Push bleibt unverändert. Fehlende Meldungen sind keine Entwarnung. Keine Reparatur oder Freigabe durch die App.');
 notes.id='message-center-notes';notes.open=open(notes.id);p.append(notes);
 put('app-events',p);paintMessageCenterStatus();
}
const renderNoticesBeforeMessageCenter=renderNotices;
renderNotices=function(v,current=true){renderNoticesBeforeMessageCenter(v,current);paintMessageCenterStatus();};