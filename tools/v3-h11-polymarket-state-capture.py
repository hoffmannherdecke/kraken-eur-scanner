#!/usr/bin/env python3
from __future__ import annotations
import argparse,json,urllib.request,urllib.parse,math,os,tempfile,re
from datetime import datetime,timezone
from pathlib import Path
from typing import Any
UA="kraken-eur-scanner-v3-h11-state-capture/1.0"
DISCOVERY="https://gamma-api.polymarket.com/markets/keyset?closed=false&limit=5"

def now()->str:return datetime.now(timezone.utc).isoformat().replace("+00:00","Z")
def get(url:str,timeout:float=20.0)->Any:
    req=urllib.request.Request(url,headers={"User-Agent":UA,"Accept":"application/json"})
    with urllib.request.urlopen(req,timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))
def toks(m:dict[str,Any])->list[str]:
    raw=m.get("clobTokenIds")
    if isinstance(raw,str):
        try: raw=json.loads(raw)
        except Exception:return []
    return [str(x) for x in raw] if isinstance(raw,list) else []
def best(levels:list[dict[str,Any]],side:str)->float|None:
    vals=[]
    for x in levels:
        try: vals.append(float(x["price"]))
        except Exception: pass
    if not vals:return None
    return max(vals) if side=="bid" else min(vals)

def publish_context(*,path,previous,current,scope,pairs):
    """Explicitly selected original market, two real captures, review hint only."""
    try:
        if not path.parent.is_dir() or any(p.is_symlink() or getattr(p,"is_junction",lambda:False)() for p in (path,*path.parents)):
            return False
        if scope not in ("market","sector","coin") or (scope=="market" and pairs) or (scope=="coin" and len(pairs)!=1) or (scope=="sector" and not pairs):
            return False
        if any(not re.fullmatch(r"[A-Z0-9]{2,20}/EUR",x) for x in pairs): return False
        if any(x.get("status")!="PASS" or x.get("selection_rule")!="EXPLICIT_OPERATOR_SELECTED_MARKET_IDS" or len(x.get("rows",[]))!=1 for x in (previous,current)):
            return False
        old,new=(x["rows"][0] for x in (previous,current))
        if any(old.get(k)!=new.get(k) or not new.get(k) for k in ("market_id","yes_token_id","no_token_id")):
            return False
        def yes(row): return next(x for x in row["tokens"] if x["token_id"]==row["yes_token_id"] and x["status"]=="CAPTURED")
        a,b=yes(old),yes(new)
        t0,t1=(datetime.fromisoformat(x["known_at_utc"].replace("Z","+00:00")) for x in (a,b))
        if not 0<(t1-t0).total_seconds()<=1800: return False
        vals=[a["midpoint"],b["midpoint"],new.get("market_liquidity_usd")]
        if not all(type(v) in (float,int) and math.isfinite(v) for v in vals): return False
        v0,v1,liquidity=vals
        if not (0<=v0<=1 and 0<=v1<=1 and abs(v1-v0)>=.10 and liquidity>=10000): return False
        prior=json.loads(path.read_text("utf-8")) if path.is_file() and path.stat().st_size<=50000 else {} if not path.exists() else None
        if not isinstance(prior,dict): return False
        prior["polymarket_h11"]={"source_verified":True,"source_owner":"EXISTING_H11_POLYMARKET_TARGETED_CAPTURE",
            "source_id":str(new["market_id"]),"market_id":str(new["market_id"]),"event_scope":scope,
            "scope_verified":True,"affected_pairs":pairs,"pair":pairs[0] if scope=="coin" else None,
            "observed_at_utc":t1.isoformat(),"known_at_utc":now(),"observed_probability_delta":v1-v0,
            "yes_midpoint":v1,"market_liquidity_usd":liquidity,"market_resolved":False,
            "previous_known_at_utc":t0.isoformat(),"previous_yes_midpoint":v0}
        fd,tmp=tempfile.mkstemp(prefix=path.name+".",suffix=".tmp",dir=path.parent)
        try:
            with os.fdopen(fd,"w",encoding="utf-8") as out: json.dump(prior,out,sort_keys=True,allow_nan=False)
            os.replace(tmp,path)
        finally:
            Path(tmp).unlink(missing_ok=True)
        return True
    except (OSError,ValueError,TypeError,KeyError,AttributeError,StopIteration,OverflowError):
        return False

def main()->int:
    ap=argparse.ArgumentParser();ap.add_argument("--output",type=Path)
    ap.add_argument("--market-id",action="append",default=[],
                    help="Explicit reviewed relevant Gamma market ID; repeat for additional markets")
    ap.add_argument("--context",type=Path,help="Existing V3 latest-verified-sources.json (optional)")
    ap.add_argument("--scope",choices=("market","sector","coin"))
    ap.add_argument("--affected-pair",action="append",default=[])
    a=ap.parse_args()
    if a.context and (not a.output or len(set(a.market_id))!=1 or not a.scope or a.context.resolve()==a.output.resolve()):
        raise SystemExit("source context requires distinct existing output, one reviewed market ID and explicit scope")
    previous={}
    if a.context and a.output.is_file() and not a.output.is_symlink() and a.output.stat().st_size<=50000:
        try: previous=json.loads(a.output.read_text("utf-8"))
        except (OSError,ValueError): pass
    t=now()
    if a.market_id:
        if any(not mid.isascii() or not mid.isdecimal() for mid in a.market_id):
            raise SystemExit("exact numeric market IDs required")
        # No discovery request or arbitrary markets in the targeted operator.
        ms=[{"id":mid} for mid in dict.fromkeys(a.market_id)]
        selection="EXPLICIT_OPERATOR_SELECTED_MARKET_IDS"
    else:
        page=get(DISCOVERY)
        ms=(page.get("markets") if isinstance(page,dict) else None) or (page.get("items") if isinstance(page,dict) else None)
        if not isinstance(ms,list) or not ms:raise SystemExit("market discovery empty/unexpected")
        ms=ms[:5]
        selection="FIRST_5_ACTIVE_GAMMA_KEYSET_RESPONSE_ORDER"
    out_rows=[]
    for x in ms:
        if not isinstance(x,dict):continue
        mid=str(x.get("id") or "")
        if not mid:continue
        try:m=get("https://gamma-api.polymarket.com/markets/"+urllib.parse.quote(mid,safe=""))
        except Exception as e:
            out_rows.append({"market_id":mid,"retrieved_at_utc":t,"status":"MARKET_DETAIL_ERROR","missing_reason":type(e).__name__});continue
        if a.market_id and (not isinstance(m,dict) or str(m.get("id"))!=mid
                            or m.get("closed") is not False or m.get("active") is not True):
            out_rows.append({"market_id":mid,"retrieved_at_utc":now(),"status":"TARGET_MARKET_NOT_VERIFIED_OPEN"})
            continue
        ids=toks(m)
        row={"market_id":mid,"market_slug":m.get("slug"),"question":m.get("question"),"condition_id":m.get("conditionId"),
             "retrieved_at_utc":now(),"yes_token_id":ids[0] if len(ids)>0 else None,"no_token_id":ids[1] if len(ids)>1 else None,
             "tokens":[]}
        if a.market_id:
            try:
                liquidity=float(m.get("liquidityNum",m.get("liquidity")))
                if math.isfinite(liquidity) and liquidity>=0: row["market_liquidity_usd"]=liquidity
            except (TypeError,ValueError,OverflowError): pass
            outcomes=m.get("outcomes")
            if isinstance(outcomes,str):
                try: outcomes=json.loads(outcomes)
                except (ValueError,TypeError): outcomes=None
            if (not isinstance(outcomes,list) or len(outcomes)!=2 or len(ids)!=2
                    or set(str(v).lower() for v in outcomes)!={"yes","no"} or ids[0]==ids[1]):
                row.update(status="TARGET_BINARY_OUTCOMES_UNVERIFIED",yes_token_id=None,no_token_id=None)
                out_rows.append(row);continue
            row["yes_token_id"]=ids[[str(v).lower() for v in outcomes].index("yes")]
            row["no_token_id"]=ids[[str(v).lower() for v in outcomes].index("no")]
        for token in ids[:2]:
            q=urllib.parse.urlencode({"token_id":token})
            tr={"token_id":token}
            try:
                b=get("https://clob.polymarket.com/book?"+q);mp=get("https://clob.polymarket.com/midpoint?"+q);sp=get("https://clob.polymarket.com/spread?"+q)
                bids=b.get("bids") if isinstance(b,dict) else None;asks=b.get("asks") if isinstance(b,dict) else None
                if not isinstance(bids,list) or not isinstance(asks,list):raise RuntimeError("book_shape")
                tr.update({"status":"CAPTURED","known_at_utc":now(),"book_timestamp":b.get("timestamp"),"book_hash":b.get("hash"),
                    "best_bid":best(bids,"bid"),"best_ask":best(asks,"ask"),
                    "midpoint":float(mp.get("mid") if "mid" in mp else mp.get("midpoint") if "midpoint" in mp else mp.get("price")),
                    "spread":float(sp["spread"]),"bid_level_count":len(bids),"ask_level_count":len(asks),"missing_reason":None})
            except Exception as e:
                tr.update({"status":"MISSING_OR_ERROR","missing_reason":type(e).__name__})
            row["tokens"].append(tr)
        if not ids:row["missing_reason"]="NO_CLOB_TOKEN_IDS"
        out_rows.append(row)
    captured=sum(1 for r in out_rows for tkn in r.get("tokens",[]) if tkn.get("status")=="CAPTURED")
    out={"schema_version":1,"kind":"V3_H11_POLYMARKET_PROSPECTIVE_STATE_CAPTURE_V1","status":"PASS" if (captured==2*len(ms) if a.market_id else bool(out_rows)) else "FAIL",
         "retrieval_started_at_utc":t,"retrieved_at_utc":now(),"selection_rule":selection,"market_count":len(out_rows),
         "captured_token_states":captured,"rows":out_rows,
         "interpretation":{"source_data_quality_only":True,"outcome_joined":False,"surprise_score_created":False,"predictive_conclusion_allowed":False},
         "guardrails":{"public_read_only":True,"authentication_used":False,"wallet_used":False,"orders":False,"automatic_schedule_enabled":False,
                       "active_v2r3_changed":False,"v2r4_changed":False,"real_money_actions":False}}
    raw=json.dumps(out,indent=2,sort_keys=True)+"\n"
    if a.output:a.output.write_text(raw,"utf-8")
    if a.context: print("V3_H11_CONTEXT_REVIEW_HINT "+str(publish_context(path=a.context,previous=previous,current=out,scope=a.scope,pairs=list(dict.fromkeys(a.affected_pair)))))
    print("V3_H11_STATE_CAPTURE "+json.dumps({"status":out["status"],"market_count":out["market_count"],"captured_token_states":captured},sort_keys=True))
    fingerprints=[]
    for row in out_rows:
        for tr in row.get("tokens",[]):
            if tr.get("status")=="CAPTURED":
                fingerprints.append({
                    "market_id":row.get("market_id"),
                    "token_id":tr.get("token_id"),
                    "book_timestamp":tr.get("book_timestamp"),
                    "book_hash":tr.get("book_hash"),
                    "midpoint":tr.get("midpoint"),
                    "spread":tr.get("spread")
                })
    print("V3_H11_STATE_FINGERPRINT "+json.dumps({"retrieved_at_utc":out["retrieved_at_utc"],"states":fingerprints},sort_keys=True))
    return 0 if out["status"]=="PASS" else 2
if __name__=="__main__":raise SystemExit(main())
