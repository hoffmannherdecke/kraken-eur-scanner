"""Offline browser checks of exact revised finance view/style/quote-selection snippets.
Synthetic view models only; no production API, app key or simulated live proof.
"""
from pathlib import Path
from playwright.sync_api import sync_playwright

root=Path(__file__).parent
repo=root.parent
if (repo/'trade-view.js').is_file():
    trade=(repo/'trade-view.js').read_text(encoding='utf-8')
    start=trade.index('const PAPER_FINANCE_QUOTE_PAIR_LIMIT=')
    view=trade[start:trade.index('function paperFinanceOpenPairs()',start)]
    html_source=(repo/'index.html').read_text(encoding='utf-8')
    start=html_source.index('/* Exact six primary fields, then actual history; extra metrics below. */')
    css=html_source[start:html_source.index('/* End PR826 finance layout refinement. */',start)]
    quote_source=(repo/'quotes-view.js').read_text(encoding='utf-8')
    start=quote_source.index('// Extend the same bounded ticker request only when the verified finance view')
    quote=quote_source[start:quote_source.index('function renderReceiptQuoteCard',start)]
else:
    view=(root/'finance-view-replacement.js').read_text(encoding='utf-8')
    css=(root/'finance-view-style.css').read_text(encoding='utf-8')
    quote=(root/'finance-quote-selection.js').read_text(encoding='utf-8')
base_css='''*{box-sizing:border-box}body{margin:0;padding:16px;background:#0b1019;font:16px/1.4 system-ui,sans-serif}main{max-width:780px;margin:auto;min-width:0}.panel{padding:18px;border:1px solid #dce1e5;border-radius:16px}.paper-finance.panel{background:#fbfcfd;color:#19232c;border:1px solid #dce1e5;padding:clamp(14px,2.4vw,25px)}.paper-finance small{display:block;color:#58636e}.paper-finance-head{display:flex;align-items:flex-start;justify-content:space-between;gap:12px;flex-wrap:wrap;margin-bottom:4px}.paper-finance-head h3{margin:4px 0 0;font-size:1.15rem;color:#19232c}.paper-finance-eyebrow{letter-spacing:.08em;font-size:.7rem;font-weight:650}.paper-finance-state{display:inline-block;font-size:.72rem;font-weight:650;padding:5px 9px;border:1px solid currentColor;border-radius:20px;max-width:100%;overflow-wrap:anywhere}.paper-finance-result{text-align:center;padding:20px 4px 24px;border-bottom:1px solid #dce1e5;margin-bottom:12px;display:flex;flex-direction:column;align-items:center;gap:7px}.paper-finance-result-number{font-variant-numeric:tabular-nums;font-size:clamp(1.7rem,5vw,2.6rem);font-weight:760;letter-spacing:-.025em;line-height:1.15;overflow-wrap:anywhere;max-width:100%}.paper-finance-return{font-weight:650;font-size:.9rem}.paper-finance .finance-profit{color:#087542!important}.paper-finance .finance-loss{color:#b92e40!important}.paper-finance .finance-unavailable{color:#68737e!important}.paper-finance-result-number.finance-unavailable{font-size:clamp(1.1rem,3vw,1.5rem)}.paper-finance-unknown{display:grid}.paper-finance-unknown-item{min-width:0;display:flex;flex-direction:column;overflow-wrap:anywhere}.paper-finance-empty-chart{min-height:64px;display:grid;place-items:center;text-align:center;color:#68737e;border-bottom:1px dashed #dce1e5;font-size:.88rem}.paper-finance-info{display:flex;flex-wrap:wrap;gap:5px 15px;margin-top:12px;padding:10px 0;border-bottom:1px solid #dce1e5;overflow-wrap:anywhere}.paper-finance-info small{min-width:0}.paper-finance-details{margin-top:12px;border-top:1px solid #dce1e5;padding-top:10px}.paper-finance-details summary{cursor:pointer;min-height:34px;font-weight:650;color:#25313a}.paper-finance-kpis{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}.paper-finance-kpi{min-width:0;padding:10px;border:1px solid #dce1e5;border-radius:12px;background:#f1f4f6;display:flex;flex-direction:column;gap:6px;overflow-wrap:anywhere}.paper-finance-note{display:block;margin-top:12px;line-height:1.45}.paper-finance-position-row{display:flex;flex-direction:column;gap:5px;padding:12px 0;border-bottom:1px solid #dce1e5;overflow-wrap:anywhere}@media(max-width:480px){body{padding:8px}.paper-finance.panel{padding:14px}.paper-finance-result{padding:18px 0}}'''
harness='''const el=(tag,txt,cls)=>{const e=document.createElement(tag);if(txt!==undefined)e.textContent=txt;if(cls)e.className=cls;return e};const panel=(...x)=>{const e=el('div',undefined,'panel');e.append(...x);return e};const time=x=>x??'Nicht belegt';const paperFinanceSources=new WeakMap();function paperFinanceEur(x,digits=2){return typeof x==='number'&&Number.isFinite(x)?new Intl.NumberFormat('de-DE',{style:'currency',currency:'EUR',maximumFractionDigits:digits}).format(x):'Nicht belegt';}function paperFinanceSigned(x){return Number.isSafeInteger(x)?(x>0?'+':'')+paperFinanceEur(x/100):'Nicht belegt'}function paperFinanceTone(x){return Number.isSafeInteger(x)?x>0?' finance-profit':x<0?' finance-loss':'':' finance-unavailable'}function paperFinancePercent(n){return typeof n==='number'&&Number.isFinite(n)?new Intl.NumberFormat('de-DE',{minimumFractionDigits:2,maximumFractionDigits:2,signDisplay:'exceptZero'}).format(n)+' %':'Nicht belegt'}const paperFinanceModel=()=>({entry_cash_out_eur:302.4,entry_notional_eur:300,entry_fees_eur:2.4,entry_count:6});const paperTradeHistory=()=>({exit_total:3});const readPaperBudgetCents=v=>v.budget;const paperPurchaseBudgetRemainder=(b,p)=>Number.isSafeInteger(b)?b-Math.round(p*100):null;let fixtureModel;const paperFinancePositionModel=(v,current)=>current?fixtureModel:null;
function quotePairs(v,receiptPairs=[]){if(!Array.isArray(v?.series)||v.series.length!==1||v.series[0].status!=='active'||!Array.isArray(v.decisions))return [];if(receiptPairs.length)return [...new Set(receiptPairs.filter(p=>typeof p==='string'&&/^[A-Z0-9]{1,20}\\/EUR$/.test(p)))].slice(0,15);return [...new Set(['BTC/EUR','ETH/EUR','SOL/EUR',...v.decisions.map(d=>d.pair)])].slice(0,15);}
const snap={series:[{series_id:'PAPER-V3-20000101T000000Z',status:'active'}],budget:80000,read_at:'2000-01-02T00:00:00Z',decisions:[]};
function fixture(kind){const start=Date.UTC(2000,0,1),history=[800,797,792,796,786,792,790,800,805,801,809,805,812,808,817,811,815,812.48].map((equity,i)=>({at:start+i*86400000,equity,budget:800}));const row={candidateId:'x',pair:'TEST/EUR',status:'OPEN',remainingQty:25,remainingCostEur:295.78,buyCostEur:300,realizedNetEur:8.26,cashReleasedEur:12.48,partialFilled:true,stage2Filled:true};let m={result:{realized:826,unrealized:422,returnPct:1.56,bound:29578,available:51248,hitRate:66.67},outcome:1248,total:81248,spendable:51248,netValue:30000,ledger:{positions:[row],positionRows:[row],netProceeds:1248,openCount:1,closedCount:3},marks:[{candidateId:'x',bid:12.1,netEur:300}],history,observedAt:'2000-01-02T00:00:00Z',quoteAt:'2000-01-02T00:00:00Z'};if(kind==='loss'){m.outcome=-1248;m.total=78752;m.result.returnPct=-1.56;m.result.realized=-826;m.result.unrealized=-422}if(kind==='nohistory')m.history=null;if(kind==='budget'){m.result.returnPct=null;m.total=null;m.spendable=null;}if(kind==='noquotes'){m.result.unrealized=null;m.result.returnPct=null;m.outcome=m.total=m.netValue=null;m.marks=[];m.quoteAt=null;}if(kind==='capacity'){m.ledger.positions=Array.from({length:51},(_,i)=>({pair:'C'+i+'/EUR'}));m.outcome=m.total=m.netValue=null;m.result.unrealized=m.result.returnPct=null;}if(kind==='missing')m=null;fixtureModel=m;document.querySelector('main').replaceChildren(paperFinanceSummary(snap,kind!=='stale'));}
'''
html='<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><style>'+base_css+'\n'+css+'</style><main></main><script>'+harness+'\n'+view+'\n'+quote+'\nfixture("gain");</script>'
# The optional local preview artifacts are never used as production evidence.
preview_dir=root if not (repo/'trade-view.js').is_file() else None
if preview_dir:(preview_dir/'fixture.html').write_text(html,encoding='utf-8')
checks=[]
def check(name,condition):
    if not condition:raise AssertionError(name)
    checks.append(name)
with sync_playwright() as p:
    import os,shutil
    executable=os.environ.get('CHROMIUM_EXECUTABLE') or shutil.which('chromium')
    browser=p.chromium.launch(**({'executable_path':executable} if executable else {}),headless=True,args=['--no-sandbox','--disable-dev-shm-usage'])
    for width,height,name in [(900,1000,'desktop'),(390,844,'iphone'),(320,800,'narrow')]:
        page=browser.new_page(viewport={'width':width,'height':height},device_scale_factor=1)
        errors=[];page.on('pageerror',lambda e: errors.append(str(e)))
        page.set_content(html)
        check(name+' primary fields ordered before history',page.locator('.paper-finance-summary-grid').first.locator('small').all_text_contents()==['Startkapital','Aktuelles Gesamtvermögen','Realisiertes Nettoergebnis','Unrealisiertes Nettoergebnis','Frei verfügbares Kapital','Aktueller Positionswert (netto)'])
        check(name+' primary grid two columns',len(page.locator('.paper-finance-summary-grid').first.evaluate('e=>getComputedStyle(e).gridTemplateColumns.split(" ")'))==2)
        check(name+' gain and return', '+12,48' in page.locator('.paper-finance-result-number').inner_text() and '+1,56' in page.locator('.paper-finance-return').inner_text())
        check(name+' no horizontal overflow',page.evaluate('document.documentElement.scrollWidth <= window.innerWidth') and page.locator('.paper-finance').evaluate('e=>e.scrollWidth<=e.clientWidth+1'))
        check(name+' actual readable HTML axis labels',page.locator('.paper-finance-chart-axis span').count()==3 and float(page.locator('.paper-finance-chart-axis').evaluate('e=>parseFloat(getComputedStyle(e).fontSize)'))>=12)
        check(name+' neutral valid amounts are not styled unavailable',page.locator('.paper-finance-summary-grid').first.locator('strong').nth(0).evaluate('e=>!e.classList.contains("finance-unavailable")') and page.locator('.paper-finance-summary-grid').first.locator('strong').nth(1).evaluate('e=>!e.classList.contains("finance-unavailable")'))
        check(name+' fixed budget labelled exactly at dashed baseline','800' in page.locator('.paper-finance-chart-axis span').nth(1).inner_text())
        check(name+' profit/loss curve and dashed budget',page.locator('svg line[stroke="#168b4e"]').count()>0 and page.locator('svg line[stroke="#c92d3b"]').count()>0 and page.locator('svg polyline[stroke-dasharray]').count()==1)
        page.locator('.paper-finance-positions summary').click();check(name+' usable positions detail',page.locator('.paper-finance-positions').evaluate('e=>e.open') and 'Teilverkauf' in page.locator('.paper-finance-position-row').inner_text() and 'Aktueller Geldkurs' in page.locator('.paper-finance-position-row').inner_text())
        check(name+' no overflow with expanded details',page.evaluate('document.documentElement.scrollWidth <= window.innerWidth'))
        page.locator('.paper-finance-positions summary').click()
        if preview_dir and name in ('desktop','iphone'):page.screenshot(path=str(preview_dir/(name+'.png')),full_page=True)
        page.evaluate('fixture("loss")');check(name+' loss styling',page.locator('.paper-finance-result-number').evaluate('e=>e.classList.contains("finance-loss")') and 'Verlustbereich' in page.locator('.paper-finance-return').inner_text())
        page.evaluate('fixture("nohistory")');check(name+' no invented history',page.locator('.paper-finance-history svg').count()==0 and 'nicht belegt' in page.locator('.paper-finance-empty-chart').inner_text())
        page.evaluate('fixture("budget")');check(name+' distinguishes budget mismatch','Budgetabgleich fehlt' in page.locator('.paper-finance-return').inner_text() and '+12,48' in page.locator('.paper-finance-result-number').inner_text())
        page.evaluate('fixture("missing")');check(name+' missing native source remains unavailable','Nicht belegt' in page.locator('.paper-finance-result-number').inner_text() and 'Originalbestand noch nicht belegt' in page.locator('.paper-finance-return').inner_text())
        page.evaluate('fixture("stale")');check(name+' stale source explicit','nicht aktuell' in page.locator('.paper-finance-return').inner_text())
        page.evaluate('fixture("noquotes")');check(name+' missing quotes preserves realized result','Nicht belegt' in page.locator('.paper-finance-result-number').inner_text() and '+8,26' in page.locator('.paper-finance-summary-grid').first.inner_text())
        page.evaluate('fixture("capacity")');check(name+' bounded valuation is explicit','Kurskapazität überschritten' in page.locator('.paper-finance-return').inner_text())
        check(name+' no JS errors',not errors)
        page.close()
    page=browser.new_page();page.set_content(html)
    for n in (1,20,50):
        check(f'{n} finance pairs covered in one bounded selection',page.evaluate(f'()=>{{const f=Array.from({{length:{n}}},(_,i)=>"C"+i+"/EUR"),q=financeQuoteSelection(snap,f,["OLD/EUR"],false);return q.length<=50&&f.every(x=>q.includes(x))}}'))
    check('over-capacity does not displace existing receipt quote path',page.evaluate('()=>financeQuoteSelection(snap,Array.from({length:51},(_,i)=>"C"+i+"/EUR"),["OLD/EUR"],false).join() === "OLD/EUR"'))
    check('market selection unchanged',page.evaluate('()=>financeQuoteSelection(snap,["C1/EUR"],["OLD/EUR"],true).join()===quotePairs(snap,[]).join()'))
    browser.close()
print(f'{len(checks)} browser/selection assertions passed (synthetic view models; not production app).')
