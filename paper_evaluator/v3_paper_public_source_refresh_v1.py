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
import time
import urllib.parse
import urllib.request
import urllib.error
import xml.etree.ElementTree as ET
from datetime import datetime, timezone, timedelta
from email.utils import parsedate_to_datetime
from pathlib import Path

FEEDS = (
    ("FED", "https://www.federalreserve.gov/feeds/press_monetary.xml"),
    ("BEA", "https://apps.bea.gov/rss/rss.xml"),
    ("SEC", "https://www.sec.gov/news/pressreleases.rss"),
    ("ECB", "https://www.ecb.europa.eu/rss/press.html"),
    ("ECB_STATS", "https://www.ecb.europa.eu/rss/statpress.html"),
    ("KRAKEN_NEWS", "https://blog.kraken.com/feed/"),
    ("COINDESK", "https://www.coindesk.com/arc/outboundfeeds/rss/"),
    ("COINTELEGRAPH", "https://cointelegraph.com/rss"),
    ("DECRYPT", "https://decrypt.co/feed"),
)
# Public API v1 (25 queries/day, no registration). Official schedule fallback:
# https://www.bls.gov/schedule/news_release/cpi.htm
# https://www.bls.gov/schedule/news_release/empsit.htm
# 2027 release days, all 08:30 Eastern. UTC offsets precomputed so the
# Windows runtime needs no additional timezone package.
BLS_API = "https://api.bls.gov/publicAPI/v1/timeseries/data/"
BLS_SERIES = ("CUSR0000SA0", "CES0000000001", "LNS14000000")
BLS_GROUPS = {"BLS_CPI": BLS_SERIES[:1], "BLS_JOBS": BLS_SERIES[1:]}
BLS_2027 = {"BLS_CPI": (13,11,10,13,12,10,14,11,14,14,10,10),
            "BLS_JOBS": (8,5,5,2,7,4,2,6,3,8,5,3)}
GAMMA = "https://gamma-api.polymarket.com/events"
CLOB = "https://clob.polymarket.com/book"
CLOB_BATCH = CLOB + "s"
POLY_BOOK_LIMIT = 16
POLL_SECONDS = 180
PAIR_POLL_SECONDS = 10
DERIVATIVE_POLL_SECONDS = 60
H8_BATCH_SIZE = 12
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


def get_bytes(url, headers=None, *, data=None):
    """Fixed HTTPS endpoints only, short timeout, bounded response, no auth."""
    original = host(url)
    if original not in {"www.federalreserve.gov", "api.bls.gov", "apps.bea.gov", "www.sec.gov",
                        "gamma-api.polymarket.com", "clob.polymarket.com",
                        "futures.kraken.com", "community-api.coinmetrics.io",
                        "www.ecb.europa.eu", "blog.kraken.com", "www.coindesk.com",
                        "cointelegraph.com", "decrypt.co", "api.hyperliquid.xyz", "api.llama.fi"}:
        raise ValueError("unexpected public source")
    if (original == "api.bls.gov" or data is not None) and not (
            data is not None and url in (BLS_API,CLOB_BATCH,"https://api.hyperliquid.xyz/info")):
        raise ValueError("unexpected BLS request")
    req = urllib.request.Request(url, data=data, headers={"User-Agent": UA, **(headers or {})})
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



def get_books(tokens):
    """Existing public CLOB read-only batch endpoint; never an order endpoint."""
    if not 0<len(tokens)<=POLY_BOOK_LIMIT or any(not t.isascii() or not t.isdecimal() for t in tokens):
        raise ValueError("invalid bounded book request")
    raw,_=get_bytes(CLOB_BATCH,{"Content-Type":"application/json"},
                    data=json.dumps([{"token_id":t} for t in tokens]).encode())
    return json.loads(raw)


def bls_query():
    raw, _ = get_bytes(BLS_API, {"Content-Type": "application/json", "Accept": "application/json"},
                       data=json.dumps({"seriesid": BLS_SERIES}).encode())
    return json.loads(raw)


def bls_latest(payload):
    """Validate all three original series; ignore annual aggregates/revisions as triggers."""
    if payload.get("status") != "REQUEST_SUCCEEDED":
        raise ValueError("BLS request not successful")
    latest = {}
    for series in payload["Results"]["series"]:
        sid = series["seriesID"]
        if sid not in BLS_SERIES or sid in latest:
            raise ValueError("unexpected BLS series")
        months = [d for d in series["data"] if re.fullmatch(r"M(?:0[1-9]|1[0-2])",d["period"])]
        d = max(months,key=lambda x:(int(x["year"]),x["period"]))
        value = float(d["value"])
        if not math.isfinite(value) or value < 0:
            raise ValueError("invalid BLS value")
        latest[sid] = {"period":f'{int(d["year"]):04d}-{d["period"][1:]}',"value":value}
    if set(latest) != set(BLS_SERIES):
        raise ValueError("missing BLS series")
    return latest


def eastern_release_time(now):
    # US Eastern DST: second Sunday in March through first Sunday in November.
    first_march = now.replace(month=3,day=1)
    first_nov = now.replace(month=11,day=1)
    start = first_march.date()+timedelta(days=(6-first_march.weekday())%7+7)
    end = first_nov.date()+timedelta(days=(6-first_nov.weekday())%7)
    hour = 12 if start <= now.date() < end else 13
    return now.replace(hour=hour,minute=30,second=0,microsecond=0)


def bls_schedule(now, context):
    """Existing verified H5 calendar takes precedence over published fallback dates."""
    schedule = {}
    if now.year == 2027:
        for family,days in BLS_2027.items():
            schedule[family] = eastern_release_time(now.replace(day=days[now.month-1]))
    h5 = context.get("macro_h5", {})
    if isinstance(h5,dict) and h5.get("source_verified") is True and h5.get("official_confirmation") is True:
        for event in h5.get("events") or []:
            try:
                url = urllib.parse.urlparse(event["source_url"])
                if host(event["source_url"]) != "www.bls.gov":
                    continue
                family = {"cpi.htm":"BLS_CPI","empsit.htm":"BLS_JOBS"}.get(url.path.rsplit("/",1)[-1])
                at = stamp(event["event_time_utc"])
                if family and (at.year,at.month)==(now.year,now.month):
                    schedule[family] = at
            except (TypeError,ValueError,KeyError,AttributeError):
                continue
    return schedule


def refresh_bls(previous, state, now, clock, query):
    """One combined query on bootstrap or release window, with quiet catch-up.
    Persist the last observation in the existing context, not a new archive.
    A calendar, a revision, or the first historical baseline alone never emits a hint.
    """
    state = dict(state) if isinstance(state,dict) else {}
    baseline = state.get("latest",{})
    if not isinstance(baseline,dict) or any(not isinstance(v,dict) for v in baseline.values()):
        baseline = {}
    expected = (now.replace(day=1)-timedelta(days=1)).strftime("%Y-%m")
    schedule = bls_schedule(now,previous)
    pending = {family for family,ids in BLS_GROUPS.items()
               if any(baseline.get(sid,{}).get("period","") < expected for sid in ids)}
    window = {family for family,at in schedule.items()
              if family in pending and 0 <= (now-at).total_seconds() < 1800}
    # If the existing calendar is missing/expired or a scheduled release was
    # delayed, check only the normal weekday publication window. A fresh hint
    # then needs an actual recent API observation of the previous period.
    regular = eastern_release_time(now)
    fallback = {family for family in pending if family not in schedule
                or now.date() > schedule[family].date()}
    fallback_window = (now.weekday()<5 and -300 <= (now-regular).total_seconds() < 1800
                       and bool(fallback))
    try:
        last = stamp(state["last_attempt_at_utc"])
    except (KeyError,ValueError,TypeError,AttributeError):
        last = None
    # One quiet catch-up after the normal release window if still missing.
    catchup = bool(fallback) or bool(pending and not baseline) or any(
        family in pending and now >= at+timedelta(minutes=30) for family,at in schedule.items())
    due = (last is None or ((window or fallback_window) and (now-last).total_seconds() >= POLL_SECONDS)
           or (catchup and now.hour >= 14 and last.date() < now.date()))
    if not due:
        return state, None
    state["last_attempt_at_utc"] = now.isoformat()
    try:
        latest = bls_latest(query())
        seen = clock()
        if any(latest[sid]["period"] < baseline.get(sid,{}).get("period","")
               or latest[sid]["period"] > expected for sid in BLS_SERIES):
            raise ValueError("unexpected BLS reference period")
        prior_success = state.get("last_success_at_utc")
        state.update(latest=latest, last_success_at_utc=seen.isoformat(),status="OK")
        recent_old = bool(prior_success and 0 <= (seen-stamp(prior_success)).total_seconds() <= 1800)
        for family in ("BLS_JOBS","BLS_CPI"):
            ids = BLS_GROUPS[family]
            scheduled = family in window and 0 <= (seen-schedule[family]).total_seconds() < 1800
            observed_new = (family in fallback and fallback_window and recent_old
                            and 0 <= (seen-regular).total_seconds() < 1800)
            if (not (scheduled or observed_new)
                    or not all(sid in baseline and latest[sid]["period"] == expected for sid in ids)
                    or not any(baseline[sid]["period"] < expected for sid in ids)):
                continue
            ident = hashlib.sha256(f"{family}|{expected}".encode()).hexdigest()[:32]
            state["last_release"] = {"family":family,"reference_period":expected,
                "scheduled_at_utc":schedule[family].isoformat() if scheduled else None,"observed_at_utc":seen.isoformat(),
                "values":{sid:latest[sid]["value"] for sid in ids}}
            # Actual first API observation, not an asserted publication timestamp.
            return state, {"source_verified":True,"source_owner":"OFFICIAL_PUBLIC_BLS_API",
                "source_id":ident,"event_id":ident,"event_scope":"market","scope_verified":True,
                "official_confirmation":True,"official_primary_url":BLS_API,"news_category":family,
                "headline_digest":f"{family} {expected}: new official reference month",
                "released_values":{sid:latest[sid]["value"] for sid in ids},"event_type":family,
                "observed_at_utc":seen.isoformat(),"known_at_utc":seen.isoformat()}
    except Exception as error:
        state["status"] = type(error).__name__
    return state, None

# Names, not ambiguous ticker substrings, establish the narrow asset scope.
_COIN_NAMES={"bitcoin":"BTC/EUR","ethereum":"ETH/EUR","solana":"SOL/EUR",
             "xrp":"XRP/EUR","dogecoin":"DOGE/EUR","litecoin":"LTC/EUR",
             "cardano":"ADA/EUR","avalanche":"AVAX/EUR","chainlink":"LINK/EUR",
             "polkadot":"DOT/EUR","stellar lumens":"XLM/EUR","hedera":"HBAR/EUR",
             "bitcoin cash":"BCH/EUR","zcash":"ZEC/EUR","monero":"XMR/EUR",
             "uniswap":"UNI/EUR","filecoin":"FIL/EUR","arbitrum":"ARB/EUR",
             "near protocol":"NEAR/EUR",
             "aptos":"APT/EUR","sui network":"SUI/EUR","injective":"INJ/EUR",
             "aave":"AAVE/EUR","makerdao":"MKR/EUR","shiba inu":"SHIB/EUR",
             "tron":"TRX/EUR","algorand":"ALGO/EUR","tezos":"XTZ/EUR",
             "internet computer":"ICP/EUR","hyperliquid":"HYPE/EUR",
             "aevo":"AEVO/EUR","ondo finance":"ONDO/EUR","starknet":"STRK/EUR"}

def named_coin(text, universe=()):
    """Use explicit cashtags/parenthesized tickers from the live EUR universe.
    Ordinary words and ambiguous bare ticker mentions never identify assets.
    Existing exact project-name aliases are retained, not used as a whitelist.
    """
    live={pair.split("/")[0]:pair for pair in universe
          if isinstance(pair,str) and re.fullmatch(r"[A-Z0-9]{2,20}/EUR",pair)}
    found=set()
    for name,pair in sorted(_COIN_NAMES.items(),key=lambda item:-len(item[0])):
        pattern=r"\b"+re.escape(name)+r"\b"
        if re.search(pattern,text,re.I):
            found.add(pair)
            text=re.sub(pattern," ",text,flags=re.I)
    for match in re.finditer(r"(?<![A-Za-z0-9])\$([A-Z0-9]{2,20})\b|\(([A-Z0-9]{2,20})\)|\b([A-Z0-9]{2,20})/EUR\b",text):
        ticker=next(v for v in match.groups() if v is not None)
        if ticker in live:
            found.add(live[ticker])
        elif live:
            return None
    if live:
        found={"XBT/EUR" if p=="BTC/EUR" and p not in live.values() and "XBT" in live else p
               for p in found}
        if any(p not in live.values() for p in found):
            return None
    return next(iter(found)) if len(found)==1 else None


def fresh_scoped_events(previous, updates, now, *, max_age=1800, priority=()):
    rows={}
    for p,r in previous.items() if isinstance(previous,dict) else ():
        try:
            if (isinstance(r,dict) and r.get("pair")==p and r.get("source_verified") is True
                    and 0<=(now-stamp(r["observed_at_utc"])).total_seconds()<=max_age):
                rows[p]=r
        except (ValueError,TypeError,KeyError,AttributeError,OverflowError):
            continue
    for r in updates:
        p=r.get("pair")
        # A newer unconfirmed press headline cannot erase an independent,
        # still-fresh primary confirmation for the same coin.
        if p and (p not in rows or (r.get("official_confirmation") is True,r["observed_at_utc"])>
                  (rows[p].get("official_confirmation") is True,rows[p]["observed_at_utc"])):
            rows[p]=r
    return dict(sorted(rows.items(),key=lambda x:(x[0] in priority,x[1]["observed_at_utc"]),reverse=True)[:16])


def regulatory_outcome(text, *, question=False):
    """Narrow explicit ETF approval/denial association; no generic sentiment."""
    if not re.search(r"\b(?:ETFs?|exchange.traded funds?)\b",text,re.I):
        return None
    if re.search(r"\b(?:not|no|whether|proposed|proposal|delay|deadline|could|may|might|appeal|withdraw)\b",text,re.I):
        return None
    if question:
        # Only a single unambiguous Yes outcome; an increasing rejection
        # probability must NEVER be treated as positive approval.
        if not re.match(r"^\s*will\b",text,re.I):
            return None
        pos=bool(re.search(r"\b(?:approve|approved|launch|launched)\b",text,re.I))
        neg=bool(re.search(r"\b(?:reject|rejected|deny|denied)\b",text,re.I))
    else:
        pos=bool(re.search(r"\b(?:approves|approved|grants approval|approval of)\b",text,re.I))
        neg=bool(re.search(r"\b(?:rejects|rejected|denies|denied|disapproves|disapproved)\b",text,re.I))
    return ("POSITIVE" if pos else "NEGATIVE") if pos!=neg else None


def official_event(raw, family, now, *, all_scoped=False, universe=()):
    if b"<!DOCTYPE" in raw.upper() or b"<!ENTITY" in raw.upper():
        raise ValueError("unexpected XML declarations")
    root=ET.fromstring(raw)
    # Official RSS 1.0 uses namespaced items and Dublin Core dates.
    items=[x for x in root.iter() if x.tag.rsplit("}",1)[-1]=="item"]
    def field(item,name):
        return next((x.text for x in item if x.tag.rsplit("}",1)[-1]==name),None)
    best = None
    scoped={}
    for item in items:
        try:
            title = " ".join((field(item,"title") or "").split())
            url = (field(item,"link") or "").strip()
            date=field(item,"pubDate") or field(item,"date")
            try:
                pub=parsedate_to_datetime(date)
            except (ValueError,TypeError):
                pub=stamp(date)
            if pub.tzinfo is None:
                continue
            pub = pub.astimezone(timezone.utc)
            if not 0 <= (now-pub).total_seconds() <= 21600:
                continue
            allowed = {"FED": {"www.federalreserve.gov"},
                       "BEA": {"www.bea.gov", "bea.gov", "apps.bea.gov"},
                       "SEC":{"www.sec.gov"},
                       "ECB":{"www.ecb.europa.eu"},"ECB_STATS":{"www.ecb.europa.eu"},
                       "KRAKEN_NEWS":{"blog.kraken.com"},"COINDESK":{"www.coindesk.com"},
                       "COINTELEGRAPH":{"cointelegraph.com"}, "DECRYPT":{"decrypt.co"}}[family]
            if host(url) not in allowed or not title:
                continue
            # BEA includes regional/industry releases; only national GDP or PCE.
            if family == "BEA" and not re.search(r"gross domestic product|personal income and outlays", title, re.I):
                continue
            if family == "FED" and not re.search(r"FOMC|federal funds|monetary policy|interest rate|discount rate", title, re.I):
                continue
            if family in ("ECB","ECB_STATS") and not re.search(
                    r"monetary policy|interest rates?|inflation|consumer prices|economic growth|gross domestic product|financial stability",title,re.I):
                continue
            pair=None
            if family in ("KRAKEN_NEWS","COINDESK","COINTELEGRAPH","DECRYPT"):
                # Publisher provenance is not primary confirmation. Keep only
                # explicit event headlines; no price forecasts, price recaps,
                # advertising, or unscoped unrelated reporting.
                pair=named_coin(title,universe)
                if not pair and not re.search(r"\b(?:crypto(?:currency)?|digital assets?|stablecoins?)\b",title,re.I):
                    continue
                if not re.search(r"\b(?:approval|approves?|rejects?|denies|regulat\w*|hack\w*|exploit\w*|upgrade\w*|delist\w*|listing|available for trading|trading is live|live for trading|now trading|launch\w*|outage|suspend\w*|lawsuit|settlement|sanction\w*|partnership|institutional|acquisition|investment|integration|funding round|rate cut|rate hike)\b",title,re.I):
                    continue
                if re.search(r"\b(?:price prediction|price target|could|might|opinion|sponsored)\b",title,re.I):
                    continue
            if family=="SEC":
                if not named_coin(title,universe) and not re.search(r"crypto|digital assets?",title,re.I):
                    continue
                pair=named_coin(title,universe)
            ident = hashlib.sha256(f"{family}|{url}|{pub.isoformat()}".encode()).hexdigest()[:32]
            row = {"source_verified": True, "source_owner": "OFFICIAL_PUBLIC_MACRO_RSS",
                   "source_id": ident, "event_id": ident, "event_scope": "market",
                   "scope_verified": True, "official_confirmation": True,
                   "official_primary_url": url, "news_category": family, "headline_digest": title[:180],
                   "observed_at_utc": pub.isoformat(), "known_at_utc": now.isoformat()}
            if family in ("KRAKEN_NEWS","COINDESK","COINTELEGRAPH","DECRYPT"):
                row.update(source_owner="PUBLIC_PUBLISHER_EVENT_RSS",official_confirmation=False)
                if pair:
                    row.update(event_scope="coin",pair=pair,affected_pairs=[pair])
                    # Only exchange-authored, completed availability/suspension
                    # announcements, never an opinion, forecast or rumour.
                    if family=="KRAKEN_NEWS":
                        negative=bool(re.search(r"\b(?:delist(?:s|ed|ing)?|trading (?:is )?suspended|suspends trading)\b",title,re.I))
                        positive=bool(re.search(r"\b(?:now available for trading|trading is live|now live for trading|now trading)\b",title,re.I))
                        ambiguous=bool(re.search(r"\b(?:not|will|may|soon|later|if|when|planned|futures|margin|perpetuals?)\b",title,re.I))
                        if positive!=negative and not ambiguous:
                            row.update(source_owner="OFFICIAL_PUBLIC_KRAKEN_EVENT_RSS",
                                official_confirmation=True,coin_relevance_verified=True,
                                direct_pair_beneficiary=positive,
                                sentiment="POSITIVE" if positive else "NEGATIVE",
                                impact_mechanism="KRAKEN_SPOT_AVAILABILITY_EVENT")
            if family=="SEC":
                row["source_owner"]="OFFICIAL_PUBLIC_SEC_RSS"
                if pair:
                    row.update(event_scope="coin",pair=pair,affected_pairs=[pair])
                    outcome=regulatory_outcome(title)
                    if outcome:
                        row.update(sentiment=outcome,coin_relevance_verified=True,
                            direct_pair_beneficiary=outcome=="POSITIVE",
                            impact_mechanism="OFFICIAL_COIN_ETF_REGULATORY_OUTCOME")
            if pair and (pair not in scoped or pub>stamp(scoped[pair]["observed_at_utc"])):
                scoped[pair]=row
            if (not all_scoped or not pair) and (best is None or pub > stamp(best["observed_at_utc"])):
                best = row
        except (ValueError, TypeError, KeyError, AttributeError, OverflowError):
            continue
    return ([best] if best else [])+list(scoped.values()) if all_scoped else best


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
        if not math.isfinite(liquidity) or liquidity <= 0:
            return None
        return {"market_id":mid,"yes_token_id":str(ids[outcomes.index("yes")]),
                "no_token_id":str(ids[outcomes.index("no")]),"market_liquidity_usd":liquidity,
                "question":str(m.get("question",""))[:180]}
    except (ValueError, TypeError, KeyError, AttributeError, OverflowError):
        return None


def economic_markets(events, *, limit=8):
    """Explicit, narrow macro-event families, not unrelated popular markets."""
    selected = {}
    for event in events if isinstance(events,list) else []:
        if not isinstance(event,dict) or event.get("closed") is not False or event.get("active") is not True:
            continue
        for m in event.get("markets",[]) or []:
            if not isinstance(m,dict):
                continue
            q = str(m.get("question",""))
            if not re.search(r"\b(?:fed(?:eral reserve)?\b.*(?:rate|cut|hike)|fomc|(?:u\.?s\.?|us)\s+(?:inflation|cpi|gdp|unemployment|payroll)|(?:inflation|cpi|gdp|unemployment|payroll).*\b(?:u\.?s\.?|us)\b|ecb\b.*(?:rate|cut|hike)|euro\s*(?:area|zone).*?(?:inflation|gdp|rates?)|(?:us|u\.s\.)\s+(?:recession|tariffs?|government shutdown|debt ceiling))",q,re.I):
                continue
            row = binary_market(m)
            if row:
                selected[row["market_id"]] = row
    # Stable liquidity-first bounded macro selection.
    return sorted(selected.values(),key=lambda x:(-x["market_liquidity_usd"],x["market_id"]))[:limit]


def coin_event_markets(events, *, limit=8, priority=(), universe=()):
    # Only explicit named-coin regulatory/ETF events: no price-target wagers,
    # no assumed positive direction, no arbitrary popular market association.
    selected={}
    for event in events if isinstance(events,list) else []:
        if not isinstance(event,dict) or event.get("closed") is not False or event.get("active") is not True:
            continue
        for market in event.get("markets",[]) or []:
            if not isinstance(market,dict):
                continue
            question=str(market.get("question",""))
            pair=named_coin(question,universe)
            if not pair or not re.search(r"\b(?:ETFs?|exchange.traded funds?|regulation|ban|upgrade|mainnet|hard fork|listing|delisting|partnership|approval)\b",question,re.I):
                continue
            if not re.search(r"\b(?:will|approve\w*|launch\w*|reject\w*|denied)\b",question,re.I):
                continue
            row=binary_market(market)
            if row:
                row["pair"]=pair
                row["yes_economic_direction"]=regulatory_outcome(question,question=True)
                if pair not in selected or row["market_liquidity_usd"]>selected[pair]["market_liquidity_usd"]:
                    selected[pair]=row
    return sorted(selected.values(),key=lambda x:(x["pair"] not in priority,-x["market_liquidity_usd"],x["market_id"]))[:limit]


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
        return {**m,"midpoint":(bid+ask)/2,"yes_bid":bid,"yes_ask":ask,"known_at_utc":now.isoformat(),
                "book_at_utc":book_at.isoformat()}
    except (ValueError, TypeError, KeyError, AttributeError, OverflowError, OSError):
        return None


def probability_hint(old, new, now, *, scope="market", pairs=(), long_context=False):
    """Shared H11 qualification, two distinct captures of the same original market."""
    try:
        if scope not in ("market","sector","coin") or (scope=="market" and pairs) or (scope=="coin" and len(pairs)!=1) or (scope=="sector" and not pairs):
            return None
        if any(not re.fullmatch(r"[A-Z0-9]{2,20}/EUR",x) for x in pairs):
            return None
        if any(old[k]!=new[k] or not new[k] for k in ("market_id","yes_token_id","no_token_id")):
            return None
        t0,t1 = (stamp(x["known_at_utc"]) for x in (old,new))
        if not 0 < (t1-t0).total_seconds() <= (7200 if long_context else 1800) or not 0 <= (now-t1).total_seconds() <= 900:
            return None
        v0,v1,liquidity = (old["midpoint"],new["midpoint"],new["market_liquidity_usd"])
        if not all(type(v) in (float,int) and math.isfinite(v) for v in (v0,v1,liquidity)):
            return None
        if not (0<=v0<=1 and 0<=v1<=1 and liquidity>=10000):
            return None
        # The old 10 percentage-point threshold discarded smaller, real
        # changes. Accept them only when two distinct verified books do not
        # overlap; an inside-spread midpoint move is not new information.
        book_fields={}
        try:
            ob,oa,nb,na=(float(old["yes_bid"]),float(old["yes_ask"]),float(new["yes_bid"]),float(new["yes_ask"]))
            if 0<ob<=v0<=oa<1 and 0<nb<=v1<=na<1 and old["book_at_utc"]!=new["book_at_utc"]:
                if max(nb-oa,ob-na)>=.01:
                    book_fields={"previous_yes_bid":ob,"previous_yes_ask":oa,"yes_bid":nb,"yes_ask":na}
        except (KeyError,ValueError,TypeError):
            pass
        if (long_context and not book_fields) or (abs(v1-v0)<.10 and not book_fields):
            return None
        direction=new.get("yes_economic_direction")
        if (scope=="coin" and direction in ("POSITIVE","NEGATIVE")
                and old.get("yes_economic_direction")==direction
                and old.get("question")==new.get("question")
                and named_coin(new.get("question",""))==pairs[0]
                and regulatory_outcome(new.get("question",""),question=True)==direction):
            association={"direct_positive_outcome_for_pair":direction=="POSITIVE",
                         "direct_negative_outcome_for_pair":direction=="NEGATIVE",
                         "coin_relevance_verified":True,"impact_mechanism":"COIN_ETF_REGULATORY_EVENT_PROBABILITY"}
        else:
            association={}
        return {**association,**book_fields,**({"persistent_context_only":True} if long_context else {}),"source_verified":True,"source_owner":"EXISTING_H11_POLYMARKET_TARGETED_CAPTURE",
                "source_id":str(new["market_id"]),"market_id":str(new["market_id"]),
                "event_id":hashlib.sha256(f'{new["market_id"]}|{t1.isoformat()}'.encode()).hexdigest()[:32],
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
    if all(rows.get(k)==v for k,v in updates.items()):
        return False
    rows.update(updates)
    raw=json.dumps(rows,sort_keys=True,allow_nan=False,separators=(",",":")).encode()
    if len(raw)>50000:
        h10=rows.get("smart_money_h10",{})
        refresh=h10.get("public_refresh",{}) if isinstance(h10,dict) else {}
        local=refresh.get("latest_coin_events",{}) if isinstance(refresh,dict) else {}
        # Local optional coverage must never displace the established owners.
        if isinstance(local,dict):
            while local and len(raw)>50000:
                local.pop(next(reversed(local)))
                raw=json.dumps(rows,sort_keys=True,allow_nan=False,separators=(",",":")).encode()
        if len(raw)>50000:
            raise ValueError("existing source cache too large")
    fd,tmp=tempfile.mkstemp(prefix=path.name+".",suffix=".tmp",dir=path.parent)
    try:
        with os.fdopen(fd,"wb") as stream:
            stream.write(raw)
        os.replace(tmp,path)
    finally:
        Path(tmp).unlink(missing_ok=True)
    return True


def refresh_once(path, cache, *, clock=utcnow, fetch=get_bytes, query=get_json, bls_fetch=bls_query, books_fetch=get_books, lane=None, publish=True):
    """Each provider is isolated. Older observations cannot become fresh again."""
    previous=read_context(path)
    if lane=="news":
        updates=refresh_news(previous,cache,clock=clock,fetch=fetch,bls_fetch=bls_fetch)
    elif lane=="polymarket":
        updates=refresh_polymarket(previous,cache,clock=clock,query=query,books_fetch=books_fetch)
    elif lane is None:
        updates={**refresh_news(previous,cache,clock=clock,fetch=fetch,bls_fetch=bls_fetch),
                 **refresh_polymarket(previous,cache,clock=clock,query=query,books_fetch=books_fetch)}
    else: raise ValueError("unknown source lane")
    if publish:
        write_context(path,updates)
    return updates


def refresh_news(previous,cache,*,clock=utcnow,fetch=get_bytes,bls_fetch=bls_query):
    statuses={}
    news=[]
    old=previous.get("news_sentiment",{})
    prior_refresh=old.get("public_refresh",{}) if isinstance(old,dict) else {}
    bls=prior_refresh.get("bls",{}) if isinstance(prior_refresh,dict) else {}
    try:
        bls,bls_event=refresh_bls(previous,bls,clock(),clock,bls_fetch)
        statuses["BLS_API"]=bls.get("status","NOT_YET_RUN")
        if bls_event:
            news.append(bls_event)
    except Exception as error:
        statuses["BLS_API"]=type(error).__name__
    # Independent free feeds can be slow. Reuse this background worker and
    # bounded per-request timeouts, parallelize only the independent reads.
    # Cache and verified-source publication remain serial; no extra polling.
    from concurrent.futures import ThreadPoolExecutor
    def read_feed(family,url,headers):
        try:
            raw,response_headers=fetch(url,headers)
            rows=official_event(raw,family,clock(),all_scoped=True,universe=cache.get("source_universe",())) if raw is not None else []
            return rows,response_headers,"OK" if raw is not None else "NOT_MODIFIED"
        except Exception as error:
            return [],{},type(error).__name__
    with ThreadPoolExecutor(max_workers=4) as pool:
        futures=[(family,url,pool.submit(read_feed,family,url,cache.get(url,{}))) for family,url in FEEDS]
        for family,url,future in futures:
            rows,headers,status=future.result()
            if status=="OK":
                cache[url]={k:v for k,v in (("If-None-Match",headers.get("ETag")),
                                             ("If-Modified-Since",headers.get("Last-Modified"))) if v}
                news.extend(rows)
            statuses[family]=status
    old=previous.get("news_sentiment",{})
    macro_families={"FED","BEA","ECB","ECB_STATS","BLS_CPI","BLS_JOBS"}
    newest_macro=max((r for r in news if r.get("news_category") in macro_families),key=lambda row:row["observed_at_utc"],default=None)
    newest=max((r for r in news if r.get("event_scope")=="market" and r.get("news_category") not in macro_families),key=lambda row:row["observed_at_utc"],default=None)
    latest_macro=prior_refresh.get("latest_macro_event")
    if newest_macro and (not isinstance(latest_macro,dict) or newest_macro["observed_at_utc"]>latest_macro.get("observed_at_utc","")):
        latest_macro=newest_macro
    news_scoped=fresh_scoped_events(prior_refresh.get("latest_coin_events",{}),
        [r for r in news if r.get("event_scope")=="coin"],clock(),max_age=21600,priority=cache.get("priority_pairs",()))
    previous_market=prior_refresh.get("latest_market_event")
    if newest and (not isinstance(previous_market,dict) or newest["observed_at_utc"]>previous_market.get("observed_at_utc","")):
        previous_market=newest
    # Public macro news and a verified coin-news owner are different scopes.
    # A macro refresh must not erase a coin-specific announcement.
    top=newest or newest_macro
    if top and (not isinstance(old,dict) or (old.get("event_scope") not in ("coin","sector")
            and top["observed_at_utc"]>old.get("observed_at_utc",""))):
        old=top
    news_row=dict(old) if isinstance(old,dict) else {}
    news_row["public_refresh"]={"checked_at_utc":clock().isoformat(),"providers":statuses,"bls":bls,
                               "latest_market_event":previous_market,"latest_macro_event":latest_macro,"latest_coin_events":news_scoped}
    return {"news_sentiment":news_row}


def refresh_polymarket(previous,cache,*,clock=utcnow,query=get_json,books_fetch=get_books):
    # Targeted discovery: two narrow tags, no global market crawl.
    events=[]
    poly_status={}
    for tag in ("fed","economy","crypto","finance"):
        # Keep a rolling catalog rather than repeatedly seeing only the top
        # liquidity page. Previously witnessed markets retain their baseline.
        offset=cache.setdefault("poly_offsets",{}).get(tag,0)
        try:
            url=GAMMA+"?"+urllib.parse.urlencode({"tag_slug":tag,"active":"true","closed":"false",
                    "limit":20,"offset":offset,"related_tags":"true","order":"liquidity","ascending":"false","liquidity_min":1000})
            result=query(url)
            if not isinstance(result,list):
                raise ValueError("unexpected Gamma response")
            catalog=cache.setdefault("poly_catalog",{})
            catalog[(tag,offset)]=result
            cache["poly_offsets"][tag]=(offset+20 if len(result)==20 and offset<40 else 0)
            poly_status[tag]="OK" if result else "EMPTY_RESULT"
        except Exception as error:
            poly_status[tag]=type(error).__name__
            cache.get("poly_catalog",{}).pop((tag,offset),None)
    events=[event for page in cache.get("poly_catalog",{}).values() for event in page]
    old_poly=previous.get("polymarket_h11",{})
    poly_row=dict(old_poly) if isinstance(old_poly,dict) else {}
    prior_refresh=poly_row.get("public_refresh",{})
    last=prior_refresh.get("samples",{}) if isinstance(prior_refresh,dict) else {}
    baselines=prior_refresh.get("baselines",{}) if isinstance(prior_refresh,dict) else {}
    samples={}
    next_baselines={}
    signals=[]
    long_baselines=cache.setdefault("poly_long_baselines",{})
    for mid,base in list(long_baselines.items()):
        if (clock()-stamp(base["known_at_utc"])).total_seconds()>7200:long_baselines.pop(mid,None)
    macro=economic_markets(events,limit=120)
    coins=coin_event_markets(events,limit=120,priority=cache.get("priority_pairs",()),universe=cache.get("source_universe",()))
    def rotating(rows, key, fixed):
        head=rows[:fixed]; tail=rows[fixed:]
        count=cache.get(key,0)
        cache[key]=count+1
        n=8-fixed
        if len(tail)<=n:return head+tail
        start=(count//2*n)%len(tail)
        return head+(tail+tail)[start:start+n]
    selected=rotating(macro,"poly_macro_turn",2)+rotating(coins,"poly_coin_turn",2)
    selected=list({m["market_id"]:m for m in selected}.values())[:POLY_BOOK_LIMIT]
    books={}
    if selected:
        try:
            result=books_fetch([m["yes_token_id"] for m in selected])
            if not isinstance(result,list):
                raise ValueError("unexpected batch book response")
            for book in result:
                token=str(book["asset_id"])
                books[token]=book if token not in books else None
        except Exception as error:
            poly_status["books"]=type(error).__name__
    for market in selected:
        mid=market["market_id"]
        try:
            sample=book_sample(market,books.get(market["yes_token_id"]),clock())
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
            pair=market.get("pair")
            candidates=[probability_hint(p,sample,clock(),scope="coin" if pair else "market",pairs=(pair,) if pair else ()) for p in (prior,base)
                        if isinstance(p,dict) and p.get("book_at_utc")!=sample["book_at_utc"]]
            hints=[h for h in candidates if h]
            persistent=long_baselines.get(mid)
            if persistent and not hints and stamp(sample["known_at_utc"])-stamp(persistent["known_at_utc"])>timedelta(minutes=30):
                contextual_hint=probability_hint(persistent,sample,clock(),scope="coin" if pair else "market",
                    pairs=(pair,) if pair else (),long_context=True)
                if contextual_hint:hints.append(contextual_hint)
            if not persistent or hints:
                long_baselines[mid]=sample
            if len(long_baselines)>128:
                long_baselines.pop(min(long_baselines,key=lambda key:long_baselines[key]["known_at_utc"]),None)
            if hints:
                signals.append(max(hints,key=lambda h:abs(h["observed_probability_delta"])))
                next_baselines[mid]=sample
            poly_status[mid]="OK"
        except Exception as error:
            poly_status[mid]=type(error).__name__
    market_signal=prior_refresh.get("latest_market_event") if isinstance(prior_refresh,dict) else None
    macro_signals=[r for r in signals if r.get("event_scope")=="market"]
    coin_signals=[r for r in signals if r.get("event_scope")=="coin"]
    if macro_signals:
        market_signal=max(macro_signals,key=lambda row:abs(row["observed_probability_delta"]))
        if poly_row.get("event_scope") not in ("coin","sector"):
            poly_row=market_signal.copy()
    contextual=[]
    for sample in samples.values():
        pair=sample.get("pair")
        contextual.append({"source_verified":True,"source_owner":"EXISTING_H11_POLYMARKET_TARGETED_CAPTURE",
            "source_id":str(sample["market_id"]),"market_id":str(sample["market_id"]),
            "event_scope":"coin" if pair else "market","scope_verified":True,"pair":pair,
            "question":sample.get("question"),"yes_midpoint":sample["midpoint"],
            "market_liquidity_usd":sample["market_liquidity_usd"],"market_resolved":False,
            "observed_at_utc":sample["book_at_utc"],"known_at_utc":sample["known_at_utc"]})
    # A neutral current observation must not overwrite a still-relevant
    # directional observation for the same market.
    prior_coins=fresh_scoped_events(prior_refresh.get("latest_coin_events",{}) if isinstance(prior_refresh,dict) else {},
                                    coin_signals,clock(),max_age=7200,priority=cache.get("priority_pairs",()))
    for row in contextual:
        if row.get("pair") and (row["pair"] not in prior_coins or
                "observed_probability_delta" not in prior_coins[row["pair"]]):
            prior_coins[row["pair"]]=row
        elif not row.get("pair") and (not isinstance(market_signal,dict) or "observed_probability_delta" not in market_signal or
                (clock()-stamp(market_signal["observed_at_utc"])).total_seconds()>7200):
            market_signal=row
    poly_row["public_refresh"]={"checked_at_utc":clock().isoformat(),"providers":poly_status,"selected_markets":len(selected),"samples":samples,"baselines":next_baselines,
                               "latest_market_event":market_signal,
                               "latest_coin_events":prior_coins}
    return {"polymarket_h11":poly_row}


# Explicit canonical Coin Metrics identities. Exchange listings alone do not
# prove cross-provider ticker identity. Unsupported assets remain unknown.
_H8_ASSETS = {a+"/EUR": a.lower() for a in (
    "BTC","ETH","SOL","XRP","ADA","DOGE","LTC","BCH","DOT","AVAX","LINK",
    "ATOM","XLM","TRX","ETC","XMR","ZEC","DASH","NEAR","ALGO","FIL","XTZ",
    "EOS","AAVE","UNI","MKR","COMP","SNX","CRV","SUSHI","GRT","BAT","ZRX",
    "MANA","SAND","APE","OP","ARB","SUI","APT","STRK","INJ","BNB","HBAR",
    "ICP","KSM","VET","FLOW","EGLD","RUNE","IMX","LDO","ENS","DYDX","CHZ",
    "STX","KAVA","LRC","YFI","1INCH","FET","WIF","BONK","PEPE","SHIB",
)}
_H8_ASSETS.update({"XBT/EUR":"btc","XDG/EUR":"doge","POL/EUR":"pol","TIA/EUR":"tia","SEI/EUR":"sei","TON/EUR":"ton","JUP/EUR":"jup","ONDO/EUR":"ondo","HYPE/EUR":"hype"})
_KRAKEN_TICKERS = "https://futures.kraken.com/derivatives/api/v3/tickers?contractType=flexible_futures"


def source_pair_batch(open_pairs, candidate_pairs, attempted, now, *, limit=2,
                      open_interval=300, candidate_interval=900):
    """First due slot belongs to an open position; reserve one for candidates.
    Oldest attempted first prevents a busy coin starving any other due coin.
    """
    opened=set(open_pairs)
    held=sorted((p for p in opened if now-attempted.get(p,-1e12)>=open_interval),
                key=lambda p:(attempted.get(p,-1e12),p))
    candidates=sorted((p for p in set(candidate_pairs)-opened
                       if now-attempted.get(p,-1e12)>=candidate_interval),
                      key=lambda p:(attempted.get(p,-1e12),p))
    if limit<=0:
        return []
    head=held[:max(1,limit-1)] if candidates else held[:limit]
    return (head+candidates+held[len(head):])[:limit]


def _base(pair):
    if not isinstance(pair,str) or not re.fullmatch(r"[A-Z0-9]{1,14}/EUR",pair):
        return None
    return {"BTC":"XBT","XDG":"DOGE"}.get(pair[:-4],pair[:-4])


def refresh_derivative_batch(pairs, cache, *, clock=utcnow, query=get_json, hyper_query=None):
    """One same-venue snapshot for every matched live EUR pair. Two actual
    observations of the identical linear USD perpetual are required for OI.
    """
    pairs=set(pairs)
    # The existing writer supplies all live/held/candidate EUR pairs here;
    # pass this same bounded universe to the news/odds discovery, no HTTP.
    cache["source_universe"]=tuple(sorted(pairs))
    now=clock()
    if cache.get("derivative_attempt") is not None and (now-cache["derivative_attempt"]).total_seconds()<DERIVATIVE_POLL_SECONDS:
        return {}
    cache["derivative_attempt"]=now
    cache["derivative_status"]={"requested":len(set(pairs)),"eligible":0,"qualified":0,"checked_at_utc":now.isoformat()}
    out={}
    try:
        payload=query(_KRAKEN_TICKERS)
        known=clock()
        observed=stamp(payload["serverTime"])
        if payload["result"]!="success" or not 0<=(known-observed).total_seconds()<=120:
            raise ValueError("unusable Kraken derivative snapshot")
        tickers={}
        for row in payload["tickers"]:
            try:
                base,quote=row["pair"].upper().split(":")
                base={"BTC":"XBT","XDG":"DOGE"}.get(base,base)
                symbol=row["symbol"].upper()
                # Exact same venue pair and vanilla, non-multiplier linear
                # perpetual; reject ambiguity and suspended contracts.
                expected={"PF_"+base+"USD"}
                if base=="XBT":expected.add("PF_BTCUSD")
                if (quote!="USD" or row["tag"]!="perpetual" or symbol not in expected
                        or row.get("suspended") is not False):
                    continue
                if base in tickers:
                    tickers[base]=None
                else:
                    tickers[base]=row
            except (ValueError,TypeError,KeyError,AttributeError):
                continue
        previous=cache.setdefault("derivative_previous",{})
        for pair in set(pairs):
            row=tickers.get(_base(pair))
            if not row:
                continue
            try:
                symbol=row["symbol"].upper()
                mark,index,quantity=(float(row[k]) for k in ("markPrice","indexPrice","openInterest"))
                if not all(math.isfinite(v) and v>0 for v in (mark,index,quantity)):
                    continue
                old=previous.get(pair)
                previous[pair]=(symbol,observed,quantity)
                if old and old[0]==symbol and 0<(observed-old[1]).total_seconds()<=3600:
                    out[pair]={"derivatives_h2":{"pair":pair,"source_verified":True,
                        "source_owner":"EXISTING_H2_KRAKEN_PUBLIC_DERIVATIVES",
                        "source_id":hashlib.sha256(f"{symbol}|{observed}|{quantity}|{mark}|{index}".encode()).hexdigest(),
                        "observed_at_utc":observed.isoformat(),"known_at_utc":known.isoformat(),
                        "basis_venue":"KRAKEN_LINEAR_PERPETUAL_MARK_INDEX",
                        "basis_pct":100*(mark/index-1),"open_interest_delta_pct":100*(quantity/old[2]-1)}}
                    # Kraken supplies an absolute rate; do not present it as
                    # the original relative funding percentage. A current-index
                    # approximation is explicitly identified and used only if finite.
                    try:
                        funding=float(row["fundingRate"])
                        if math.isfinite(funding):
                            out[pair]["derivatives_h2"].update(funding_rate_pct=100*funding/index,
                                funding_venue="KRAKEN_LINEAR_HOURLY_CURRENT_INDEX_APPROX")
                    except (ValueError,TypeError,KeyError,OverflowError):
                        pass
            except (ValueError,TypeError,KeyError,OverflowError,AttributeError):
                continue
        cache["derivative_previous"]={p:v for p,v in previous.items() if p in set(pairs)}
    except (ValueError,TypeError,KeyError,OSError,OverflowError,AttributeError):
        pass
    kraken_count=len(out)
    # Explicit public source fallback; do not make real HTTP calls inside
    # injected Kraken-only regression or replay fixtures.
    hyper_count=0
    if hyper_query is not None or query is get_json:
        extra=refresh_hyperliquid_derivatives(pairs,cache,clock=clock,
                                              query=hyper_query or hyperliquid_public)
        hyper_count=len(extra)
        out={**extra,**out}
        for pair, row in extra.items():
            if "funding_rate_pct" not in out[pair]["derivatives_h2"]:
                out[pair]=row
    cache["derivative_status"]={"requested":len(set(pairs)),"eligible":len(tickers) if "tickers" in locals() else 0,
                                "qualified":len(out),"kraken_qualified":kraken_count,
                                "hyperliquid_qualified":hyper_count,"checked_at_utc":now.isoformat()}
    return out


def refresh_hyperliquid_derivatives(pairs, cache, *, clock=utcnow, query=None):
    """Public mark/oracle and OI from the identical exact-name perpetual.
    No multiplier symbol guesses, no comparison of OI across venues."""
    out={}
    try:
        meta,contexts=(query or hyperliquid_public)({"type":"metaAndAssetCtxs"})
        observed=clock()
        universe=meta["universe"]
        if not isinstance(universe,list) or not isinstance(contexts,list) or len(universe)!=len(contexts):
            return out
        counts={}
        for market,row in zip(universe,contexts):
            name=market.get("name")
            if isinstance(name,str):
                counts[name]=counts.get(name,0)+1
        previous=cache.setdefault("hyper_derivative_previous",{})
        for market,row in zip(universe,contexts):
            name=market.get("name")
            if not isinstance(name,str) or not re.fullmatch(r"[A-Z0-9]{2,12}",name) or counts.get(name)!=1 or market.get("isDelisted") is True:
                continue
            aliases={"BTC":("BTC/EUR","XBT/EUR"),"DOGE":("DOGE/EUR","XDG/EUR")}
            matches=set(aliases.get(name,(name+"/EUR",)))&set(pairs)
            if len(matches)!=1:continue
            pair=next(iter(matches))
            try:
                mark,index,oi,funding=(float(row[k]) for k in ("markPx","oraclePx","openInterest","funding"))
                if not all(math.isfinite(x) for x in (mark,index,oi,funding)) or min(mark,index,oi)<=0:
                    continue
                old=previous.get(pair)
                previous[pair]=(name,observed,oi)
                if old and old[0]==name and 0<(observed-old[1]).total_seconds()<=3600:
                    out[pair]={"derivatives_h2":{"pair":pair,"source_verified":True,
                        "source_owner":"EXISTING_H2_HYPERLIQUID_PUBLIC_DERIVATIVES",
                        "source_id":hashlib.sha256(f"{name}|{observed}|{oi}|{mark}|{index}".encode()).hexdigest(),
                        "observed_at_utc":observed.isoformat(),"known_at_utc":observed.isoformat(),
                        "basis_venue":"HYPERLIQUID_PERP_MARK_ORACLE",
                        "funding_venue":"HYPERLIQUID_HOURLY_FUNDING",
                        "funding_rate_pct":100*funding,"basis_pct":100*(mark/index-1),
                        "open_interest_delta_pct":100*(oi/old[2]-1)}}
            except (KeyError,ValueError,TypeError,OverflowError,AttributeError):continue
        cache["hyper_derivative_previous"]={p:v for p,v in previous.items() if p in pairs}
    except (ValueError,TypeError,KeyError,OSError,OverflowError,AttributeError):
        pass
    return out


# A native chain is not a generic token/protocol. TVL is USD valuation,
# not net exchange flow or evidence of token accumulation.
_H8_CHAIN_TVL={"ETH/EUR":"Ethereum","SOL/EUR":"Solana","AVAX/EUR":"Avalanche",
    "TRX/EUR":"Tron","SUI/EUR":"Sui","APT/EUR":"Aptos","NEAR/EUR":"Near",
    "ADA/EUR":"Cardano","HBAR/EUR":"Hedera","ALGO/EUR":"Algorand",
    "BNB/EUR":"BSC","INJ/EUR":"Injective","ATOM/EUR":"CosmosHub"}


def refresh_chain_tvl(held,candidates,universe,cache,*,clock=utcnow,query=get_json):
    """One bounded free native-chain observation on a separate due clock.
    No deletion or substitution for original Coin Metrics exchange flows."""
    now=clock()
    attempts=cache.setdefault("chain_tvl_attempts",{})
    pairs=source_pair_batch(set(held)&_H8_CHAIN_TVL.keys(),
        (set(candidates)|set(universe))&_H8_CHAIN_TVL.keys(),attempts,now.timestamp(),
        limit=1,open_interval=21600,candidate_interval=21600)
    if not pairs:return {}
    pair=pairs[0]
    attempts[pair]=now.timestamp()
    try:
        chain=_H8_CHAIN_TVL[pair]
        rows=query("https://api.llama.fi/v2/historicalChainTvl/"+urllib.parse.quote(chain,safe=""))
        known=clock()
        # Exclude incomplete UTC day and provider rows whose date is future.
        values={}
        for row in rows:
            at=datetime.fromtimestamp(int(row["date"]),timezone.utc)+timedelta(days=1)
            tvl=float(row["tvl"])
            if 0<=(known-at).total_seconds()<=259200 and math.isfinite(tvl) and tvl>0:
                values[at]=tvl
        end=max(values)
        prior=values[end-timedelta(days=1)]
        if (known-end).total_seconds()>129600:raise ValueError("stale closed chain observation")
        return {pair:{"onchain_tvl_context":{"pair":pair,"source_verified":True,
            "source_owner":"EXISTING_H8_DEFILLAMA_PUBLIC_CHAIN_TVL",
            "source_id":hashlib.sha256(f"{chain}|{end}|{values[end]}|{prior}".encode()).hexdigest(),
            "observed_at_utc":end.isoformat(),"known_at_utc":known.isoformat(),
            "chain":chain,"chain_tvl_change_pct":100*(values[end]/prior-1),
            "observed_interval_minutes":1440}}}
    except (KeyError,ValueError,TypeError,OSError,OverflowError,AttributeError):
        attempts[pair]=now.timestamp()-21600+3600
        return {}


def refresh_onchain_batch(open_pairs, candidate_pairs, cache, *, universe=(), clock=utcnow, query=get_json):
    """One bounded multi-asset daily request. Missing coverage remains missing."""
    now=clock()
    opened=set(open_pairs)
    attempts=cache.setdefault("h8_attempts",{})
    pairs=source_pair_batch(opened & _H8_ASSETS.keys(),set(candidate_pairs)&_H8_ASSETS.keys(),
        attempts,now.timestamp(),limit=H8_BATCH_SIZE,open_interval=21600,candidate_interval=21600)
    if len(pairs)<H8_BATCH_SIZE:
        background=set(universe)-opened-set(candidate_pairs)
        pairs+=source_pair_batch((),background&_H8_ASSETS.keys(),attempts,now.timestamp(),
            limit=H8_BATCH_SIZE-len(pairs),candidate_interval=21600)
    tvl=refresh_chain_tvl(open_pairs,candidate_pairs,universe,cache,clock=clock) if query is get_json else {}
    if not pairs:
        return tvl
    activity_retry=cache.setdefault("h8_activity_retry",set())
    # One request per pass: a failed/missing combined response is retried
    # with only the free activity/completion fields, not another same-pass
    # HTTP call. Do not mix assets with different retry needs.
    activity_only=pairs[0] in activity_retry
    pairs=[p for p in pairs if (p in activity_retry)==activity_only]
    for pair in pairs:
        attempts[pair]=now.timestamp()
    assets={_H8_ASSETS[p] for p in pairs}
    out={}
    try:
        q=urllib.parse.urlencode({"assets":",".join(sorted(assets)),"metrics":("AdrActCnt,AssetEODCompletionTime" if activity_only else
                       "FlowInExUSD,FlowOutExUSD,AdrActCnt,AssetEODCompletionTime"),
            "frequency":"1d","limit_per_asset":"3","paging_from":"end","sort":"time",
            "ignore_unsupported_errors":"true","ignore_forbidden_errors":"true"})
        response=query("https://community-api.coinmetrics.io/v4/timeseries/asset-metrics?"+q)
        known=clock()
        daily={}
        for row in response["data"]:
            try:
                asset=row["asset"]
                if asset not in assets:continue
                end=stamp(row["time"])+timedelta(days=1)
                completion=datetime.fromtimestamp(float(row["AssetEODCompletionTime"]),timezone.utc)
                if not end<=completion<=known or (known-end).total_seconds()>3*86400:
                    continue
                def supported(key):
                    try:
                        value=float(row[key])
                        return value if math.isfinite(value) and value>=0 else None
                    except (ValueError,TypeError,KeyError,OverflowError):
                        return None
                daily.setdefault(asset,{})[end]=(row,supported("FlowInExUSD"),
                    supported("FlowOutExUSD"),supported("AdrActCnt"))
            except (ValueError,TypeError,KeyError,OverflowError,AttributeError):
                continue
        for pair in pairs:
            asset=_H8_ASSETS[pair]
            rows=daily.get(asset,{})
            if not rows:continue
            end=max(rows)
            if (known-end).total_seconds()>129600:continue
            row,incoming,outgoing,active=rows[end]
            values={}
            if incoming is not None and outgoing is not None:
                values["netflow_direction"]="EXCHANGE_NET_INFLOW" if incoming>outgoing else "EXCHANGE_NET_OUTFLOW" if outgoing>incoming else "NEUTRAL"
            prior=rows.get(end-timedelta(days=1))
            if active is not None and prior and prior[3] is not None and prior[3]>0:
                values["active_addresses_change_pct"]=100*(active/prior[3]-1)
            if not values:
                # A missing free metric is not a neutral flow observation.
                continue
            out[pair]={"onchain_h8":{"pair":pair,"source_verified":True,
                "source_owner":"EXISTING_H8_COINMETRICS_COMMUNITY",
                "source_id":hashlib.sha256(json.dumps([row,prior[0] if prior else None],sort_keys=True).encode()).hexdigest(),
                "observed_at_utc":end.isoformat(),"known_at_utc":known.isoformat(),
                "chain":asset.upper(),"observed_interval_minutes":1440,**values}}

    except (ValueError,TypeError,KeyError,OSError,OverflowError,AttributeError):
        # Provider outage: retry after 15 min, not on every fast tick.
        for pair in pairs:
            attempts[pair]=now.timestamp()-21600+900
    cache["onchain_status"]={"requested":len(pairs),"qualified":len(out),"checked_at_utc":now.isoformat(),
                             "activity_only_retry":activity_only}
    missing=set(pairs)-out.keys()
    if activity_only:
        activity_retry.difference_update(pairs)
    else:
        activity_retry.update(missing)
    # A missing partial asset response is not a six-hour successful refresh.
    # Bounded hourly retry for unresolved assets; transport failure retains 15m retry.
    for pair in set(pairs)-out.keys():
        attempts[pair]=min(attempts[pair],now.timestamp()-21600+3600)
    for pair,row in tvl.items():
        out.setdefault(pair,{}).update(row)
    return out


# Frozen primary group from research/v3/h10-trader-cohort-v1.json.
# Same public owner and selection; no secrets, new scheduler or copy-trading.
H10_COHORT_ID = 'V3-H10-COHORT-001'
H10_PRIMARY_COHORT = ('0x33a9bfecf63e33a4c3b7e84a8f7536bd51f04b6d', '0x53069d0367e125510745b6c6af03cd2d428f878a', '0xc68eed4ed5e3edd8781633b5080c21f1fcbf750c', '0x3bc9826c55531ed736b1a6ceeb39e2b6669e4fc2', '0x1413f58a2a83ad5aee4cdb3862ae432b291c6b66', '0x78c305976508a97adb6775044d962e56af617a7c', '0xf00eabc409c51cf884ec7861cb839524af6afe3d', '0x36c097864a03c7f0215c0d43165a734152a12e0b', '0xc324f6282a0190386505faa74de5d14cf2cd1b7f', '0x987163b6b482c30c2f5f3aa2760109668eb0091d', '0x57f2819c959abbcf22623d5ec1d3164b213e9711', '0xe912cac1a6641004a8803687ee7699227fdb0550', '0x86a8c6ad0e90d3a3c25fcadcbf20ab9e89013137', '0xf9faba57a81d1575d3e506dd3eafe7db6f2a3275', '0xfd6a531508649697c6e133adcb82efcd0c737737', '0x71038a3e5fd46ba4ca5edc81339a4d1e9e493104', '0x7eb9026d0183942458bd4660371c3cc0a2df3beb', '0xb0026ca48937bd18c5941c05decab68b0fcced8a', '0x8d134fe41651db874e73cc019a0f572294b0d55d', '0xb72591e6dffc4432f5d475a53511f8a83c4eb75f')
HYPERLIQUID_INFO="https://api.hyperliquid.xyz/info"


def hyperliquid_public(payload):
    raw,_=get_bytes(HYPERLIQUID_INFO,{"Content-Type":"application/json"},
                    data=json.dumps(payload,separators=(",",":")).encode())
    return json.loads(raw)


def refresh_h10_local(cache, *, clock=utcnow, query=hyperliquid_public):
    """Incremental bounded public H10 reads. A successful empty delta extends
    capture coverage, not the age of an observed trade. Reuse typed fills and
    aggregate only wallet changes/expiry; publish a changed snapshot only."""
    from concurrent.futures import ThreadPoolExecutor
    now=clock()
    cutoff=now-timedelta(minutes=30)
    states=cache.setdefault("h10_local_states",{})
    priority=cache.get("priority_pairs",())
    universe=frozenset(cache.get("source_universe",()))
    attempts=cache.setdefault("h10_local_attempts",{})
    next_due=cache.setdefault("h10_local_due",{})
    due=sorted((w for w in H10_PRIMARY_COHORT if now>=next_due.get(w,datetime.min.replace(tzinfo=timezone.utc))),
               key=lambda w:attempts.get(w,datetime.min.replace(tzinfo=timezone.utc)))[:2]
    def read(wallet):
        try:
            state=states.get(wallet,{})
            cursor=state.get("through",cutoff)
            # Millisecond overlap catches equal timestamps; stable tid dedup.
            begin=max(cutoff,cursor-timedelta(seconds=2))
            rows=query({"type":"userFillsByTime","user":wallet,
                "startTime":int(begin.timestamp()*1000),"endTime":int(now.timestamp()*1000)})
            if not isinstance(rows,list) or len(rows)>=2000:
                return None,False
            return rows,False
        except urllib.error.HTTPError as error:
            return None,error.code in (429,418)
        except Exception:
            return None,False
    if due:
        with ThreadPoolExecutor(max_workers=2) as pool:
            received=list(pool.map(read,due))
        for wallet,(rows,limited) in zip(due,received):
            attempts[wallet]=now
            state=states.setdefault(wallet,{"fills":{},"aggregates":{},"revision":0,"errors":0})
            if rows is None:
                state["errors"]=min(5,state["errors"]+1)
                # Retain known fills until their real expiry but never
                # claim coverage for a failed or overfull delta.
                state["healthy"]=False
                delay=min(900,(120 if limited else 30)*2**(state["errors"]-1))
                next_due[wallet]=now+timedelta(seconds=delay)
                continue
            state["healthy"]=True
            state["errors"]=0
            next_due[wallet]=now+timedelta(seconds=180 if priority else 240)
            state["through"]=now
            state["seen"]=clock()
            fills=state["fills"]
            changed=False
            for row in rows:
                try:
                    coin=row["coin"]; ident=(coin,row["tid"])
                    if ident in fills:continue
                    if not re.fullmatch(r"[A-Z0-9]{2,12}",coin):continue
                    when=datetime.fromtimestamp(int(row["time"])/1000,timezone.utc)
                    gross=float(row["px"])*float(row["sz"])
                    sign={"Open Long":1,"Close Short":1,"Open Short":-1,"Close Long":-1}.get(row["dir"])
                    if not cutoff<=when<=now or sign is None or not math.isfinite(gross) or gross<=0:continue
                    fills[ident]=(coin,when,sign*gross,gross)
                    changed=True
                except (KeyError,ValueError,TypeError,OverflowError,OSError):continue
            if len(fills)>12000:
                fills.clear()
                state["healthy"]=False
                state.pop("through",None)
                next_due[wallet]=now+timedelta(seconds=300)
                changed=True
            state["dirty"]=state.get("dirty",False) or changed
    for state in states.values():
        fills=state["fills"]
        # Fast path: no reparsing or re-aggregation on an unchanged wallet.
        expiry=state.get("expiry")
        if expiry is not None and expiry<now:
            for ident,value in list(fills.items()):
                if value[1]<cutoff:
                    del fills[ident];state["dirty"]=True
        if state.get("dirty") or state.get("universe")!=universe:
            agg={}
            for coin,when,net,gross in fills.values():
                pair=("XBT" if coin=="BTC" and "XBT/EUR" in universe else coin)+"/EUR"
                if pair not in universe:continue
                old=agg.get(pair,(0.,0.,when))
                agg[pair]=(old[0]+net,old[1]+gross,max(when,old[2]))
            state["aggregates"]=agg;state["universe"]=universe
            state["expiry"]=min((x[1]+timedelta(minutes=30) for x in fills.values()),default=None)
            state["dirty"]=False;state["revision"]+=1
    checked=clock()
    fresh={w:s for w,s in states.items() if s.get("healthy") and
           s.get("seen") and 0<=(checked-s["seen"]).total_seconds()<=300}
    fingerprint=(tuple(sorted((w,s["revision"]) for w,s in fresh.items())),tuple(sorted(priority)))
    previous=cache.get("h10_local_result",{})
    old_refresh=previous.get("public_refresh",{})
    if cache.get("h10_local_fingerprint")==fingerprint:
        # Keep original known_at and avoid repeated writes. A successful
        # coverage heartbeat is useful, but at most once per minute.
        if not due or old_refresh and (checked-stamp(old_refresh["checked_at_utc"])).total_seconds()<60:
            return previous
        result={"public_refresh":{**old_refresh,"checked_at_utc":checked.isoformat()}}
        cache["h10_local_result"]=result
        return result
    cache["h10_local_fingerprint"]=fingerprint
    observations={}
    if len(fresh)>=math.ceil(len(H10_PRIMARY_COHORT)*.8):
        for wallet,state in fresh.items():
            for pair,value in state["aggregates"].items():
                observations.setdefault(pair,{})[wallet]=value
    contexts={}
    for pair,wallets in observations.items():
        net=math.fsum(x[0] for x in wallets.values());gross=math.fsum(x[1] for x in wallets.values())
        bulls=sum(x[0]>0 for x in wallets.values());bears=sum(x[0]<0 for x in wallets.values())
        observed=max(x[2] for x in wallets.values())
        direction="LONG" if bulls>bears and net>0 else "SHORT" if bears>bulls and net<0 else "MIXED"
        ident=hashlib.sha256(f"{H10_COHORT_ID}|{pair}|{observed}|{net}|{gross}|{len(wallets)}".encode()).hexdigest()
        prior=old_refresh.get("latest_coin_events",{}).get(pair,{})
        known=prior.get("known_at_utc") if prior.get("source_id")==ident and prior.get("capture_success_count")==len(fresh) else checked.isoformat()
        contexts[pair]={"pair":pair,"source_verified":True,"source_owner":"EXISTING_H10_HYPERLIQUID_PUBLIC_COHORT",
            "source_id":ident,"observed_at_utc":observed.isoformat(),"known_at_utc":known,
            "cohort_id":H10_COHORT_ID,"independent_wallet_count":len(wallets),
            "capture_wallet_count":len(H10_PRIMARY_COHORT),"capture_success_count":len(fresh),
            "source_fill_seen_at_utc":observed.isoformat(),"consensus_direction":direction,
            "approximate_net_exposure_change_quote":net,"approximate_gross_fill_notional_quote":gross,
            "research_consensus_not_buy_authority":True}
    pairs=sorted(contexts,key=lambda pair:(pair not in priority,-abs(contexts[pair]["approximate_net_exposure_change_quote"])))[:12]
    result={"public_refresh":{"checked_at_utc":checked.isoformat(),"requested":len(H10_PRIMARY_COHORT),
            "qualified_wallets":len(fresh),"qualified_pairs":len(contexts),
            "latest_coin_events":{pair:contexts[pair] for pair in pairs}}}
    cache["h10_local_result"]=result
    return result


def run_refresh(path, stop, priority=lambda:None, pair_refresh=None):
    """Existing optional worker coordinates bounded, isolated provider lanes.
    A slow source occupies only its own single in-flight slot. No market,
    protection or writer caller awaits a provider or its future."""
    from concurrent.futures import ThreadPoolExecutor
    def low():
        try:priority()
        except Exception:pass
    low()
    lanes=("news","polymarket","h10","derivatives","onchain","h10_cloud") if pair_refresh else ("news","polymarket")
    caches={lane:{} for lane in lanes};due={lane:0. for lane in lanes}
    failures={lane:0 for lane in lanes};active={}
    pool=ThreadPoolExecutor(max_workers=len(lanes),initializer=low,thread_name_prefix="r7-source")
    interests={}
    def work(lane,cache):
        if lane in ("news","polymarket"):
            return refresh_once(path,cache,lane=lane,publish=False)
        if lane=="h10":
            return {"smart_money_h10":refresh_h10_local(cache)}
        return pair_refresh(cache,lane)
    def interval(lane):
        demand=bool(interests.get("priority_pairs"))
        return {"news":120 if demand else 300,"polymarket":90 if demand else 240,
                "h10":10 if demand else 15,"derivatives":60 if demand else 120,
                "onchain":10 if demand else 30,"h10_cloud":30 if demand else 60}[lane]
    try:
        while not stop.is_set():
            now=time.monotonic()
            if pair_refresh:
                try:interests=pair_refresh({},"prepare") or {}
                except Exception:pass
            for lane,future in list(active.items()):
                if not future.done():continue
                del active[lane]
                try:
                    result=future.result()
                    if stop.is_set():break
                    provider_failed=False
                    if callable(result):result()
                    elif isinstance(result,dict):
                        if result:write_context(path,result)
                        for row in result.values():
                            refresh=row.get("public_refresh",{}) if isinstance(row,dict) else {}
                            statuses=refresh.get("providers",{})
                            if statuses and not any(v in ("OK","NOT_MODIFIED","BOOK_UNQUALIFIED","EMPTY_RESULT") for v in statuses.values()):
                                provider_failed=True
                    failures[lane]=min(4,failures[lane]+1) if provider_failed else 0
                except Exception:failures[lane]=min(4,failures[lane]+1)
                # Due clock from completion: never queue a catch-up storm.
                due[lane]=now+max(interval(lane),min(900,interval(lane)*2**failures[lane]))
            for lane in lanes:
                if stop.is_set():break
                if lane in active or now<due[lane]:continue
                if lane not in ("news","polymarket") and not interests.get("source_universe"):continue
                caches[lane].update(interests)
                active[lane]=pool.submit(work,lane,caches[lane])
            stop.wait(1.)
    finally:
        # Never wait on provider completion from the Paper writer. Existing
        # HTTP timeouts remain bounded; no future can publish after STOP.
        pool.shutdown(wait=False,cancel_futures=True)
