"""Real-time V3 PAPER WAIT observer with zero model calls or order authority.

A WAIT is not a BUY. Only observations ACTUALLY collected and known during
the model-specified TTL can match conditions. An absent/late observation is
UNKNOWN, never reconstructed as an early real purchase. Tick is intended for
the ONE existing Mini-PC supervisor, not a new scheduled task.
"""
from __future__ import annotations
import hashlib,json,math,os,stat
from datetime import timedelta
from pathlib import Path
from typing import Any
from paper_evaluator.v3_experimental_paper_journal_v1 import (
    make_receipt,store_receipt_explicitly,clock,
)
from paper_evaluator.v3_paper_minipc_one_candidate_v1 import REVISION

FIELDS={
    "last_eur","bid_eur","ask_eur","spread_pct",
    "closed_1m_close_eur","closed_1m_volume_ratio_5",
    "closed_5m_close_eur","closed_5m_volume_ratio_5",
    "closed_15m_close_eur","closed_15m_volume_ratio_4",
}
NONNEGATIVE={"spread_pct","closed_1m_volume_ratio_5",
             "closed_5m_volume_ratio_5","closed_15m_volume_ratio_4"}
OPS={">":lambda a,b:a>b,">=":lambda a,b:a>=b,
     "<":lambda a,b:a<b,"<=":lambda a,b:a<=b}

# Only an in-process filename/identity hint; every returned candidate
# receipt is freshly read. The authoritative position inventory is unchanged.
_candidate_index_root = None
_candidate_index = {}

def candidate_receipts(journal:Path,series_id:str,candidate_id:str)->list[dict]:
    global _candidate_index_root, _candidate_index
    if not journal.is_dir() or journal.is_symlink():
        raise ValueError("isolated existing V3 journal required")
    root=journal.resolve()
    previous=_candidate_index if root==_candidate_index_root else {}
    current={}
    rows=[]
    with os.scandir(root) as items:
        for item in items:
            if not item.name.endswith(".json"):
                continue
            st=item.stat(follow_symlinks=False)
            if not stat.S_ISREG(st.st_mode):
                raise ValueError("nonregular original journal receipt")
            stamp=(st.st_ino,st.st_size,st.st_mtime_ns,st.st_ctime_ns)
            hint=previous.get(item.name)
            row=None
            if hint is not None and hint[0]==stamp:
                identity=hint[1]
            else:
                row=json.loads(Path(item.path).read_text("utf-8"))
                identity=(row.get("series_id"),row.get("candidate_id"))
            if identity==(series_id,candidate_id):
                if row is None:
                    row=json.loads(Path(item.path).read_text("utf-8"))
                if (row.get("series_id"),row.get("candidate_id"))!=identity:
                    raise ValueError("journal candidate identity changed")
                if row.get("revision")!=REVISION:
                    raise ValueError("mixed revision")
                rows.append(row)
            current[item.name]=(stamp,identity)
    _candidate_index_root,_candidate_index=root,current
    return rows

def _wait_setup(rows:list[dict])->tuple[dict,dict,dict,int,Any]:
    origin=next((r for r in rows if r["phase"] in (
        "SCANNER_CAPTURE","P1_CHILD_ENROLLMENT")),None)
    p4=next((r for r in rows if r["phase"]=="P4_VALIDATION"),None)
    watch=next((r for r in rows if r["phase"]=="WAIT_WATCH" and r["result"]=="WAIT"),None)
    model=next((r for r in rows if r["phase"]=="MODEL_RESPONSE"),None)
    if not origin or not p4 or p4["result"]!="WAIT" or not watch:
        raise ValueError("P4 WAIT + original watch required; no source-only BUY")
    if p4["data"].get("rule_based_primary") is True:
        request=next((r for r in rows if r["phase"]=="MODEL_REQUEST"),None)
        if (model or not request or request["result"]!="SKIP"
                or request["data"].get("source_status")!="FREE_RULE_V3_P4_NO_MODEL"
                or request["data"].get("model_http_attempts_reserved")!=0
                or p4["data"].get("model_http_requests")!=0
                or request["event_key"]!=p4["event_key"]
                or watch["event_key"]!=p4["event_key"]):
            raise ValueError("free-rule WAIT original lineage required")
        decision=clock(p4["data"]["p4_completed_at_utc"])
    else:
        if not model or model["data"].get("raw_model_decision")!="WAIT":
            raise ValueError("model P4 WAIT + original watch required; no source-only BUY")
        decision=clock(model["data"]["model_response_at_utc"])
    ttl=watch["data"].get("raw_wait_ttl_minutes")
    if type(ttl) is not int or not 1<=ttl<=60:raise ValueError("invalid model watch TTL")
    conditions=watch["data"].get("raw_watch_conditions")
    if not isinstance(conditions,list) or not 1<=len(conditions)<=6:
        raise ValueError("missing validated watch conditions")
    for c in conditions:
        if (not isinstance(c,dict) or c.get("metric") not in FIELDS
                or c.get("op") not in OPS
                or type(c.get("value")) not in (int,float)
                or not math.isfinite(c["value"])):
            raise ValueError("untrusted model WATCH comparison")
    if abs((decision-clock(watch["known_at_utc"])).total_seconds())>10:
        raise ValueError("mismatched model-watch lineage")
    return origin,p4,watch,ttl,decision

def wait_child_identity(*,series_id, parent, rows, altname):
    """Derive a single independent candidate from an immutable native WAIT match.

    No backdating, no Scanner fabrication, no trade permission. The child
    records the actual match clock and retains the original candidate lineage.
    This identity can also be verified after restart without reusing its quote.
    """
    origin,p4,watch,ttl,decision=_wait_setup(rows)
    matches=[r for r in rows if r["phase"]=="WAIT_RECHECK" and r["result"]=="PASS"]
    if (p4["data"].get("rule_based_primary") is not True
            or origin["phase"]!="SCANNER_CAPTURE"
            or origin["data"].get("candidate_origin") not in ("SCANNER","WAIT_RECHECK")
            or origin["result"]!="SEEN"
            or origin["candidate_id"]!=parent["candidate_id"]
            or origin["pair"]!=parent["pair"]
            or clock(origin["event_time_utc"])!=clock(parent["event_time_utc"])
            or len(matches)!=1 or any(r["phase"]=="PAPER_FILL" for r in rows)):
        raise ValueError("unverified original free-rule WAIT match")
    match=matches[0]
    d=match["data"]
    at=clock(match["known_at_utc"])
    minute_watch = any(c["metric"] == "closed_1m_close_eur" for c in watch["data"]["raw_watch_conditions"])
    end=clock(d["watch_closed_1m_end_utc"] if minute_watch else d["watch_closed_5m_end_utc"])
    values=d["watch_snapshot_values"]
    conditions=watch["data"]["raw_watch_conditions"]
    if (match["series_id"]!=series_id or match["pair"]!=origin["pair"]
            or match["candidate_id"]!=origin["candidate_id"]
            or clock(match["event_time_utc"])!=clock(origin["event_time_utc"])
            or not decision<end<=at<=decision+timedelta(minutes=ttl)
            or (at-end).total_seconds()>(210 if minute_watch else 570)
            or match["event_key"] not in ("C"+end.strftime("%Y%m%dT%H%M%SZ"),
                                           "C"+end.strftime("%Y%m%dT%H%M%SZ")+"_MATCH")
            or clock(d["wait_recheck_at_utc"])!=at
            or match.get("real_money_actions") is not False or match.get("orders") is not False
            or d.get("source_status")!="PROSPECTIVELY_OBSERVED_NO_TRADE_AUTHORITY"
            or d.get("watch_conditions_met") is not True
            or d.get("watch_evaluated_conditions")!=len(conditions)
            or not all(type(values.get(c["metric"])) in (float,int)
                       and math.isfinite(values[c["metric"]])
                       and OPS[c["op"]](values[c["metric"]],c["value"])
                       for c in conditions)):
        raise ValueError("invalid native WAIT match or original TTL")
    child_id="WAIT-"+hashlib.sha256((series_id+"|"+origin["candidate_id"]).encode()).hexdigest()
    child={"kind":"CANONICAL_CANDIDATE_HANDOFF_V1","action":"REVIEW_ONLY_NOT_ORDER",
           "entry_origin":"WAIT_RECHECK","candidate_id":child_id,
           "pair":origin["pair"],"altname":altname,"event_time_utc":match["known_at_utc"],
           "reentry_parent_candidate_id":origin["candidate_id"],
           "reentry_original_event_time_utc":origin["event_time_utc"],
           "reentry_parent_event_key":match["event_key"],
           "wait_parent_match_sha256":hashlib.sha256(json.dumps(
               match,sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest()}
    return child,at,decision+timedelta(minutes=ttl)

def prepare_wait_child(*,journal,series_id,parent,now_at_utc):
    """Only live matched WAIT; original owner must separately check cash and P4."""
    if parent.get("entry_origin") not in ("SCANNER","WAIT_RECHECK"):
        return None
    rows=candidate_receipts(journal,series_id,parent["candidate_id"])
    if any(r["phase"]=="WAIT_EXPIRY" for r in rows):
        return None
    try:
        child,at,deadline=wait_child_identity(series_id=series_id,parent=parent,
                                             rows=rows,altname=parent["altname"])
    except (KeyError,ValueError,TypeError,OverflowError):
        return None
    now=clock(now_at_utc)
    if not at<=now<deadline or (now-at).total_seconds()>120:
        return None
    if candidate_receipts(journal,series_id,child["candidate_id"]):
        return None
    return child

def verify_wait_child(*,journal,series_id,child):
    parent={"candidate_id":child["reentry_parent_candidate_id"],"pair":child["pair"],
            "event_time_utc":child["reentry_original_event_time_utc"]}
    rows=candidate_receipts(journal,series_id,parent["candidate_id"])
    expected,at,deadline=wait_child_identity(series_id=series_id,parent=parent,
        rows=rows,altname=child["altname"])
    if expected!=child:
        raise ValueError("WAIT child identity is not bound to the original live match")
    origin=next(r for r in rows if r["phase"]=="SCANNER_CAPTURE")
    parent["entry_origin"]=origin["data"]["candidate_origin"]
    if parent["entry_origin"]=="WAIT_RECHECK":
        parent.update(kind="CANONICAL_CANDIDATE_HANDOFF_V1",action="REVIEW_ONLY_NOT_ORDER",
            altname=child["altname"],**{k:origin["data"][k] for k in (
                "reentry_parent_candidate_id","reentry_original_event_time_utc","reentry_parent_event_key")},
            wait_parent_match_sha256=origin["data"]["input_fingerprint_sha256"])
    return parent,at,deadline



def observe_wait(*,journal:Path,series_id:str,candidate_id:str,
                 snapshot:dict[str,Any],now_at_utc:str,
                 native_review_enabled:bool=False)->dict[str,Any]:
    """Examine ONE current 5m closed candle/ask; never authorize more AI calls.

    snapshot must come from a live/known source and never be backfilled.
    """
    rows=candidate_receipts(journal,series_id,candidate_id)
    origin,p4,watch,ttl,decision=_wait_setup(rows)
    free_rule=p4["data"].get("rule_based_primary") is True
    deadline=decision+timedelta(minutes=ttl)
    now=clock(now_at_utc)
    if now>deadline:
        return finish_wait(journal=journal,series_id=series_id,
                           candidate_id=candidate_id,now_at_utc=now_at_utc)
    if any(r["phase"]=="WAIT_EXPIRY" for r in rows):
        return {"status":"WAIT_ALREADY_EXPIRED","authorized_buy":False}
    if any(r["phase"]=="WAIT_RECHECK" and r["result"]=="PASS" for r in rows):
        return {"status":("WAIT_TRIGGER_ALREADY_RECORDED_REQUIRES_NEW_RULE_P4" if free_rule
                          else "WAIT_TRIGGER_ALREADY_RECORDED_REQUIRES_NEW_MODEL_AUTH"),
                "authorized_buy":False}
    if not isinstance(snapshot,dict) or snapshot.get("pair")!=origin["pair"]:
        return {"status":"WAIT_NO_SAME_PAIR_SOURCE","authorized_buy":False}
    try:
        observed=clock(snapshot["observed_at_utc"])
        known=clock(snapshot["known_at_utc"])
        minute_watch = free_rule and any(c["metric"] == "closed_1m_close_eur" for c in watch["data"]["raw_watch_conditions"])
        candle_end=clock(snapshot["closed_1m_end_utc"] if minute_watch else snapshot["closed_5m_end_utc"])
        values=snapshot["values"]
        if (not isinstance(values,dict) or not (decision<=observed<=known<=now<=deadline)
                or not decision<candle_end<=observed
                or (observed-candle_end).total_seconds()>(90 if minute_watch else 450)
                or (known-observed).total_seconds()>120):
            return {"status":"WAIT_NO_VALID_PIT_SOURCE_IN_TTL","authorized_buy":False}
        checks=[]
        for condition in watch["data"]["raw_watch_conditions"]:
            metric=condition["metric"]
            v=values.get(metric)
            if (type(v) not in (int,float) or not math.isfinite(v)
                    or (v<0 if metric in NONNEGATIVE else v<=0)):
                return {"status":"WAIT_SOURCE_METRIC_UNKNOWN","authorized_buy":False}
            checks.append(OPS[condition["op"]](v,condition["value"]))
        key="C"+candle_end.strftime("%Y%m%dT%H%M%SZ")
        previous=any(r["phase"]=="WAIT_RECHECK" and r["event_key"]==key for r in rows)
        if previous:
            if (free_rule and native_review_enabled and all(checks)
                    and any(c["metric"]=="spread_pct" for c in watch["data"]["raw_watch_conditions"])):
                key+="_MATCH"
            else:
                return {"status":"WAIT_SAME_CLOSED_5M_ALREADY_EVALUATED","authorized_buy":False}
    except (KeyError,ValueError,TypeError,OverflowError):
        return {"status":"WAIT_SOURCE_INVALID_NO_ACTION","authorized_buy":False}
    matched=all(checks)
    receipt=make_receipt(
        series_id=series_id,revision=REVISION,
        candidate_id=candidate_id,pair=origin["pair"],
        event_time_utc=origin["event_time_utc"],
        known_at_utc=snapshot["known_at_utc"],
        phase="WAIT_RECHECK",result="PASS" if matched else "WAIT",
        event_key=key,
        data={
            "review_family":p4["data"].get("review_family") or "INITIAL_WAIT",
            "wait_recheck_at_utc":snapshot["known_at_utc"],
            "watch_closed_5m_end_utc":snapshot["closed_5m_end_utc"],
            **({"watch_closed_1m_end_utc":snapshot["closed_1m_end_utc"]} if minute_watch else {}),
            "watch_evaluated_conditions":len(checks),
            "watch_conditions_met":matched,
            "watch_snapshot_values":{k:round(float(v),8) for k,v in values.items() if k in FIELDS and type(v) in (int,float) and math.isfinite(v)},
            "source_status":"PROSPECTIVELY_OBSERVED_NO_TRADE_AUTHORITY",
            "phase_failure_stage":(("FRESH_RULE_P4_PENDING" if free_rule and native_review_enabled
                                     else "FRESH_RULE_P4_REQUIRED_NO_AUTO_REVIEW" if free_rule
                                     else "MODEL_BUDGET_EXHAUSTED_NO_AUTO_REVIEW") if matched
                                   else "WAIT_CONDITIONS_NOT_YET_ALL_MET"),
        })
    store_receipt_explicitly(journal,receipt)
    return {"status":(("WAIT_CONDITIONS_MATCHED_REQUIRES_NEW_RULE_P4" if free_rule
                       else "WAIT_CONDITIONS_MATCHED_REQUIRES_NEW_MODEL_P4_AUTH")
                      if matched else "WAIT_VALID_5M_TICK_NOT_YET_MATCHED"),
            "authorized_buy":False,"model_calls":0,
            "condition_count":len(checks),"observed_at_utc":snapshot["known_at_utc"]}

def finish_wait(*,journal:Path,series_id:str,candidate_id:str,
                now_at_utc:str)->dict[str,Any]:
    rows=candidate_receipts(journal,series_id,candidate_id)
    origin,p4,watch,ttl,decision=_wait_setup(rows)
    free_rule=p4["data"].get("rule_based_primary") is True
    now=clock(now_at_utc)
    if any(r["phase"]=="WAIT_EXPIRY" for r in rows):
        return {"status":"WAIT_EXPIRY_ALREADY_FINAL","authorized_buy":False}
    matched=any(r["phase"]=="WAIT_RECHECK" and r["result"]=="PASS" for r in rows)
    fresh_p4=None
    if matched and free_rule and origin["data"].get("candidate_origin") in ("SCANNER","WAIT_RECHECK"):
        child_id="WAIT-"+hashlib.sha256((series_id+"|"+candidate_id).encode()).hexdigest()
        fresh_p4=next((r for r in candidate_receipts(journal,series_id,child_id)
                       if r["phase"]=="P4_VALIDATION"),None)
    if now<decision+timedelta(minutes=ttl) and fresh_p4 is None:
        return {"status":"WAIT_TTL_NOT_EXPIRED","authorized_buy":False}
    # A recorded independent P4 completes the original watch at the actual
    # decision clock; not a fabricated elapsed 30-minute observation.
    # Critical honesty: no complete sequence of tick observations -> UNKNOWN
    # about what happened in real time. An observed trigger is still NOT BUY.
    receipt=make_receipt(
        series_id=series_id,revision=REVISION,
        candidate_id=candidate_id,pair=origin["pair"],
        event_time_utc=origin["event_time_utc"],
        known_at_utc=now_at_utc,
        phase="WAIT_EXPIRY",result="CLOSED" if matched else "UNKNOWN",
        data={
            "raw_wait_ttl_minutes":ttl,
            "watch_conditions_met":matched,
            "watch_valid_snapshot_count":sum(
                1 for x in rows if x["phase"]=="WAIT_RECHECK"),
            "source_status":"FRESH_RULE_P4_RECORDED" if fresh_p4 else "MATCHED_WITHIN_TTL_BUT_NO_NEW_BUY_AUTHORITY" if matched
                else "UNKNOWN_DID_NOT_CAPTURE_COMPLETE_TTL_NO_NEGATIVE_INFERENCE",
            "watch_did_not_prove_no_trigger":not matched,
            "phase_failure_stage":(("FRESH_RULE_P4_RECORDED" if fresh_p4 else "FRESH_RULE_P4_REQUIRED_NO_AUTO_REVIEW" if free_rule
                                      else "MODEL_REVIEW_AUTHORITY_EXHAUSTED") if matched
                                    else "HISTORICAL_WAIT_TTL_OBSERVATION_INCOMPLETE"),
        })
    store_receipt_explicitly(journal,receipt)
    return {"status":"WAIT_EXPIRED_AFTER_FRESH_RULE_REVIEW" if fresh_p4 else "WAIT_EXPIRED_AFTER_MATCH_NO_BUY" if matched
                    else "WAIT_EXPIRED_UNKNOWN_WITH_UNPROVEN_MISSED_OPPORTUNITY",
            "authorized_buy":False,"model_calls":0,"historical_trigger_proven":matched}
