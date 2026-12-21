"""Optional public event refresh; no credentials, orders or trading-cycle calls.

One low-priority lifetime worker maintains the existing V3 latest source
context. Official publication time and two original market observations are
required; neither a headline nor odds alone authorize a Paper BUY.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import tempfile
import urllib.parse
import urllib.request
import urllib.error
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

FEEDS = (
    ("FED", "https://www.federalreserve.gov/feeds/press_monetary.xml"),
    ("BLS_CPI", "https://www.bls.gov/feed/cpi.rss"),
    ("BLS_JOBS", "https://www.bls.gov/feed/empsit.rss"),
    ("BEA", "https://apps.bea.gov/rss/rss.xml"),
)
GAMMA = "https://gamma-api.polymarket.com/events"
CLOB = "https://clob.polymarket.com/book"
POLL_SECONDS = 180
MAX_BYTES = 2_000_000
UA = "kraken-eur-scanner-v3-public-context/1.0"


def utcnow():
    return datetime.now(timezone.utc)


def stamp(value):
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        raise ValueError("naive source time")
    return dt.astimezone(timezone.utc)


def host(url):
    p = urllib.parse.urlparse(url)
    return p.hostname if p.scheme == "https" and not p.username and not p.password and p.port in (None, 443) else None


def get_bytes(url, headers=None):
    """Fixed HTTPS endpoints only, short timeout, bounded response, no auth."""
    original = host(url)
    if original not in {"www.federalreserve.gov", "www.bls.gov", "apps.bea.gov",
                        "gamma-api.polymarket.com", "clob.polymarket.com"}:
        raise ValueError("unexpected public source")
    req = urllib.request.Request(url, headers={"User-Agent": UA, **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=5) as response:
            if host(response.geturl()) != original:
                raise ValueError("unexpected public source redirect")
            raw = response.read(MAX_BYTES + 1)
            if len(raw) > MAX_BYTES:
                raise ValueError("source response too large")
            return raw, {k: response.headers[k] for k in ("ETag", "Last-Modified") if k in response.headers}
    except urllib.error.HTTPError as error:
        if error.code == 304:
            return None, {}
        raise


def get_json(url):
    raw, _ = get_bytes(url)
    return json.loads(raw)


def official_event(raw, family, now):
    if b"<!DOCTYPE" in raw.upper() or b"<!ENTITY" in raw.upper():
        raise ValueError("unexpected XML declarations")
    items = ET.fromstring(raw).findall("./channel/item")
    best = None
    for item in items:
        try:
            title = " ".join((item.findtext("title") or "").split())
            url = (item.findtext("link") or "").strip()
            pub = parsedate_to_datetime(item.findtext("pubDate"))
            if pub.tzinfo is None:
                continue
            pub = pub.astimezone(timezone.utc)
            if not 0 <= (now-pub).total_seconds() <= 1800:
                continue
            allowed = {"FED": {"www.federalreserve.gov"},
                       "BLS_CPI": {"www.bls.gov"}, "BLS_JOBS": {"www.bls.gov"},
                       "BEA": {"www.bea.gov", "bea.gov", "apps.bea.gov"}}[family]
            if host(url) not in allowed or not title:
                continue
            # BEA includes regional/industry releases; only national GDP or PCE.
            if family == "BEA" and not re.search(r"gross domestic product|personal income and outlays", title, re.I):
                continue
            if family == "FED" and not re.search(r"FOMC|federal funds|monetary policy|interest rate|discount rate", title, re.I):
                continue
            ident = hashlib.sha256(f"{family}|{url}|{pub.isoformat()}".encode()).hexdigest()[:32]
            row = {"source_verified": True, "source_owner": "OFFICIAL_PUBLIC_MACRO_RSS",
                   "source_id": ident, "event_id": ident, "event_scope": "market",
                   "scope_verified": True, "official_confirmation": True,
                   "official_primary_url": url, "news_category": family, "headline_digest": title[:180],
                   "observed_at_utc": pub.isoformat(), "known_at_utc": now.isoformat()}
            if best is None or pub > stamp(best["observed_at_utc"]):
                best = row
        except (ValueError, TypeError, KeyError, AttributeError, OverflowError):
            continue
    return best


def binary_market(m):
    """Reuse exact Yes/No association, never rely on array order."""
    try:
        if m["active"] is not True or m["closed"] is not False:
            return None
        mid = str(m["id"])
        outcomes, ids = (json.loads(x) if isinstance(x,str) else x
                         for x in (m["outcomes"],m["clobTokenIds"]))
        outcomes = [str(x).lower() for x in outcomes]
        if (not mid.isascii() or not mid.isdecimal() or len(outcomes)!=2 or set(outcomes)!={"yes","no"}
                or len(ids)!=2 or ids[0]==ids[1] or not all(str(x).isascii() and str(x).isdecimal() for x in ids)):
            return None
        liquidity = float(m.get("liquidityNum",m.get("liquidity")))
        if not math.isfinite(liquidity) or liquidity < 10000:
            return None
        return {"market_id":mid,"yes_token_id":str(ids[outcomes.index("yes")]),
                "no_token_id":str(ids[outcomes.index("no")]),"market_liquidity_usd":liquidity,
                "question":str(m.get("question",""))[:180]}
    except (ValueError, TypeError, KeyError, AttributeError, OverflowError):
        return None


def economic_markets(events):
    """Explicit, narrow macro-event families, not unrelated popular markets."""
    selected = {}
    for event in events if isinstance(events,list) else []:
        if not isinstance(event,dict) or event.get("closed") is not False or event.get("active") is not True:
            continue
        for m in event.get("markets",[]) or []:
            if not isinstance(m,dict):
                continue
            q = str(m.get("question",""))
            if not re.search(r"\b(?:fed(?:eral reserve)?\b.*(?:rate|cut|hike)|fomc|(?:u\.?s\.?|us)\s+(?:inflation|cpi|gdp|unemployment|payroll)|(?:inflation|cpi|gdp|unemployment|payroll).*\b(?:u\.?s\.?|us)\b)",q,re.I):
                continue
            row = binary_market(m)
            if row:
                selected[row["market_id"]] = row
    # Stable liquidity-first ordering, maximum three actual economic markets.
    return sorted(selected.values(),key=lambda x:(-x["market_liquidity_usd"],x["market_id"]))[:3]


def book_sample(m, book, now):
    """Use one real YES book, same midpoint as the existing H11 capture."""
    try:
        if str(book["asset_id"]) != m["yes_token_id"]:
            return None
        book_at = datetime.fromtimestamp(int(book["timestamp"])/1000,timezone.utc)
        if not 0 <= (now-book_at).total_seconds() <= 180:
            return None
        bid=max(float(x["price"]) for x in book["bids"])
        ask=min(float(x["price"]) for x in book["asks"])
        if not 0 < bid <= ask < 1 or ask-bid > .08:
            return None
        return {**m,"midpoint":(bid+ask)/2,"known_at_utc":now.isoformat(),
                "book_at_utc":book_at.isoformat()}
    except (ValueError, TypeError, KeyError, AttributeError, OverflowError, OSError):
        return None


def probability_hint(old, new, now, *, scope="market", pairs=()):
    """Shared H11 qualification, two distinct captures of the same original market."""
    try:
        if scope not in ("market","sector","coin") or (scope=="market" and pairs) or (scope=="coin" and len(pairs)!=1) or (scope=="sector" and not pairs):
            return None
        if any(not re.fullmatch(r"[A-Z0-9]{2,20}/EUR",x) for x in pairs):
            return None
        if any(old[k]!=new[k] or not new[k] for k in ("market_id","yes_token_id","no_token_id")):
            return None
        t0,t1 = (stamp(x["known_at_utc"]) for x in (old,new))
        if not 0 < (t1-t0).total_seconds() <= 1800 or not 0 <= (now-t1).total_seconds() <= 900:
            return None
        v0,v1,liquidity = (old["midpoint"],new["midpoint"],new["market_liquidity_usd"])
        if not all(type(v) in (float,int) and math.isfinite(v) for v in (v0,v1,liquidity)):
            return None
        if not (0<=v0<=1 and 0<=v1<=1 and abs(v1-v0)>=.10 and liquidity>=10000):
            return None
        return {"source_verified":True,"source_owner":"EXISTING_H11_POLYMARKET_TARGETED_CAPTURE",
                "source_id":str(new["market_id"]),"market_id":str(new["market_id"]),
                "question":new.get("question"),"event_scope":scope,"scope_verified":True,
                "affected_pairs":list(pairs),"pair":pairs[0] if scope=="coin" else None,
                "observed_at_utc":t1.isoformat(),"known_at_utc":now.isoformat(),
                "observed_probability_delta":v1-v0,"yes_midpoint":v1,"market_liquidity_usd":liquidity,
                "market_resolved":False,"previous_known_at_utc":t0.isoformat(),"previous_yes_midpoint":v0}
    except (ValueError, TypeError, KeyError, AttributeError, OverflowError):
        return None


def safe_path(path):
    if not path.is_absolute() or any(p.is_symlink() or getattr(p,"is_junction",lambda:False)() for p in (path,*path.parents)):
        raise ValueError("unsafe existing source context path")


def read_context(path):
    safe_path(path)
    if not path.exists():
        return {}
    if not path.is_file() or path.stat().st_size>50000:
        raise ValueError("existing source context invalid")
    rows=json.loads(path.read_bytes())
    if not isinstance(rows,dict):
        raise ValueError("existing source context invalid")
    return rows


def write_context(path, updates):
    # Same existing context cache; preserve unrelated owner rows and atomic replace.
    safe_path(path)
    path.parent.mkdir(parents=True,exist_ok=True)
    rows=read_context(path)
    rows.update(updates)
    raw=json.dumps(rows,sort_keys=True,allow_nan=False).encode()
    if len(raw)>50000:
        raise ValueError("existing source cache too large")
    fd,tmp=tempfile.mkstemp(prefix=path.name+".",suffix=".tmp",dir=path.parent)
    try:
        with os.fdopen(fd,"wb") as stream:
            stream.write(raw)
        os.replace(tmp,path)
    finally:
        Path(tmp).unlink(missing_ok=True)


def refresh_once(path, cache, *, clock=utcnow, fetch=get_bytes, query=get_json):
    """Each provider is isolated. Older observations cannot become fresh again."""
    previous=read_context(path)
    statuses={}
    news=[]
    for family,url in FEEDS:
        try:
            headers=cache.get(url,{})
            raw, response_headers=fetch(url,headers)
            if raw is not None:
                row=official_event(raw,family,clock())
                cache[url]={k:v for k,v in (("If-None-Match",response_headers.get("ETag")),
                                             ("If-Modified-Since",response_headers.get("Last-Modified"))) if v}
                if row:
                    news.append(row)
            statuses[family]="OK" if raw is not None else "NOT_MODIFIED"
        except Exception as error:
            statuses[family]=type(error).__name__
    old=previous.get("news_sentiment",{})
    newest=max(news,key=lambda row:row["observed_at_utc"],default=None)
    if newest and (not isinstance(old,dict) or newest["observed_at_utc"]>old.get("observed_at_utc","")):
        old=newest
    news_row=dict(old) if isinstance(old,dict) else {}
    news_row["public_refresh"]={"checked_at_utc":clock().isoformat(),"providers":statuses}
    # Targeted discovery: two narrow tags, no global market crawl.
    events=[]
    poly_status={}
    for tag in ("fed","economy"):
        try:
            url=GAMMA+"?"+urllib.parse.urlencode({"tag_slug":tag,"active":"true","closed":"false",
                    "limit":20,"order":"liquidity","ascending":"false","liquidity_min":10000})
            result=query(url)
            if not isinstance(result,list):
                raise ValueError("unexpected Gamma response")
            events.extend(result)
            poly_status[tag]="OK"
        except Exception as error:
            poly_status[tag]=type(error).__name__
    old_poly=previous.get("polymarket_h11",{})
    poly_row=dict(old_poly) if isinstance(old_poly,dict) else {}
    prior_refresh=poly_row.get("public_refresh",{})
    last=prior_refresh.get("samples",{}) if isinstance(prior_refresh,dict) else {}
    baselines=prior_refresh.get("baselines",{}) if isinstance(prior_refresh,dict) else {}
    samples={}
    next_baselines={}
    signals=[]
    for market in economic_markets(events):
        mid=market["market_id"]
        try:
            url=CLOB+"?"+urllib.parse.urlencode({"token_id":market["yes_token_id"]})
            sample=book_sample(market,query(url),clock())
            if not sample:
                poly_status[mid]="BOOK_UNQUALIFIED"
                continue
            samples[mid]=sample
            prior=last.get(mid) if isinstance(last,dict) else None
            base=baselines.get(mid) if isinstance(baselines,dict) else None
            if (not isinstance(base,dict) or base.get("yes_token_id")!=sample["yes_token_id"]
                    or not 0<=(clock()-stamp(base["known_at_utc"])).total_seconds()<=900):
                base=prior
            next_baselines[mid]=base if isinstance(base,dict) else sample
            candidates=[probability_hint(p,sample,clock()) for p in (prior,base)
                        if isinstance(p,dict) and p.get("book_at_utc")!=sample["book_at_utc"]]
            hints=[h for h in candidates if h]
            if hints:
                signals.append(max(hints,key=lambda h:abs(h["observed_probability_delta"])))
                next_baselines[mid]=sample
            poly_status[mid]="OK"
        except Exception as error:
            poly_status[mid]=type(error).__name__
    if signals:
        poly_row=max(signals,key=lambda row:abs(row["observed_probability_delta"]))
    poly_row["public_refresh"]={"checked_at_utc":clock().isoformat(),"providers":poly_status,"samples":samples,"baselines":next_baselines}
    write_context(path,{"news_sentiment":news_row,"polymarket_h11":poly_row})


def run_refresh(path, stop, priority=lambda:None):
    """Daemonic, low-priority, independent of scanner/position/ACK cadence."""
    try:
        priority()
    except Exception:
        pass
    cache={}
    while not stop.is_set():
        try:
            refresh_once(path,cache)
        except Exception:
            pass  # Existing time checks expire old hints. No trading failure.
        stop.wait(POLL_SECONDS)
