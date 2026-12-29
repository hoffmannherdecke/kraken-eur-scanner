#!/usr/bin/env python3
"""V3 Mini-PC Paper 6/24/72h followup, source-bounded and rotation-safe.

Uses EXISTING captured closed Kraken 1m path snapshots, never fabricates
missing bars. Every mature horizon and censored missingness is a NEW immutable
event; pending original is retained across series closures. No model/HTTP/SQL.
"""
from __future__ import annotations
import argparse,hashlib,json,math
from datetime import timedelta
from pathlib import Path
from typing import Any
from paper_evaluator.v3_experimental_paper_pathwise_economics_v1 import estimate_closed_1m_paper_path
from paper_evaluator.v3_paper_minipc_closed_1m_capture_v1 import require_prospective_assembled_path, conflicts_in_horizon
from paper_evaluator.v3_experimental_paper_journal_v1 import (
    make_receipt,store_receipt_explicitly,clock,
)
from paper_evaluator.v3_paper_minipc_one_candidate_v1 import REVISION


def estimate_actual_fill_path(fill, observed_at_utc, closed_1m_bars, horizon_hours):
    """Same estimate for the live journal and verified offline archive report.

    Callers independently establish prospective candle provenance. This is
    never the realized P&L of the actual position or its Stage2/partial exits.
    """
    f=fill["data"]
    allocation=f.get("market_phase_evidence",{}).get("adaptive_allocation")
    kwargs={"scout_eur":allocation["scout_eur"],"stage2_eur":0.} if allocation else {}
    result=estimate_closed_1m_paper_path(
        candidate_id=fill["candidate_id"],pair=fill["pair"],
        entry_at_utc=fill["known_at_utc"],observed_at_utc=observed_at_utc,
        entry_ask_eur=f["paper_entry_ask_eur"],stop_eur=f["validated_stop_eur"],
        stage2_trigger_eur=f["validated_stage2_eur"],stage2_ttl_minutes=f["stage2_ttl_minutes"],
        closed_1m_bars=closed_1m_bars,horizon_minutes=horizon_hours*60,**kwargs)
    if allocation:
        result.update(economic_estimate_kind="ADAPTIVE_SCOUT_ONLY_NOT_ACTUAL_POSITION_PNL",
                      estimate_scout_eur=allocation["scout_eur"],estimate_stage2_eur=0.)
    return result

def post_actual_exit_observation(fill,rows,bars,horizon_hours,observed):
    """No new price fetch: use only the already verified full horizon path.

    The reported close and excursions are descriptive from the actual exit
    bid, not hypothetical position P&L. Never inspect a partial exit minute.
    """
    try:
        exits=[r for r in rows if r["phase"]=="PAPER_EXIT" and r["result"]=="CLOSED"]
        if len(exits)!=1:
            return None
        row=exits[0]; at=clock(row["known_at_utc"]); entry=clock(fill["known_at_utc"])
        if row["pair"]!=fill["pair"] or row["candidate_id"]!=fill["candidate_id"] or not entry<=at<=clock(observed):
            return None
        start=at.replace(second=0,microsecond=0)
        if start<at: start+=timedelta(minutes=1)
        first=entry.replace(second=0,microsecond=0)
        if first<entry: first+=timedelta(minutes=1)
        end=first+timedelta(hours=horizon_hours)
        expected=int((end-start).total_seconds()//60)
        if expected<=0 or end>clock(observed):
            return None
        seq=[b for b in bars if start<=clock(b["start_at_utc"])<end]
        if len(seq)!=expected or any(clock(b["start_at_utc"])!=start+timedelta(minutes=i) for i,b in enumerate(seq)):
            return None
        bid=float(row["data"]["paper_exit_bid_eur"])
        values=[tuple(float(b[k]) for k in ("open","high","low","close")) for b in seq]
        if not math.isfinite(bid) or bid<=0 or any(not all(math.isfinite(x) for x in v) or not 0<v[2]<=min(v[0],v[3])<=max(v[0],v[3])<=v[1] for v in values):
            return None
        return {"exit_at_utc":row["known_at_utc"],"path_contiguous_1m_verified":True,
                "close_return_pct":round(100*(values[-1][3]/bid-1),6),
                "mfe_pct":round(max(0.,100*(max(v[1] for v in values)/bid-1)),6),
                "mae_pct":round(min(0.,100*(min(v[2] for v in values)/bid-1)),6)}
    except (ValueError,TypeError,KeyError,OverflowError):
        return None


def record_horizon(*,journal:Path,series_id:str,candidate_id:str,
                   captured_1m:dict[str,Any],horizon_hours:int)->dict:
    if horizon_hours not in (6,24,72):
        raise ValueError("known horizon only")
    rows=[]
    for p in journal.glob("*.json"):
        obj=json.loads(p.read_text("utf-8"))
        if obj.get("series_id")==series_id and obj.get("candidate_id")==candidate_id:
            rows.append(obj)
    return _record_horizon_from_rows(journal=journal,series_id=series_id,
        candidate_id=candidate_id,captured_1m=captured_1m,horizon_hours=horizon_hours,rows=rows)

def _record_horizon_from_rows(*,journal:Path,series_id:str,candidate_id:str,
        captured_1m:dict[str,Any],horizon_hours:int,rows:list[dict])->dict:
    """Reuse originals already read under the existing native owner lock."""
    if horizon_hours not in (6,24,72):
        raise ValueError("known horizon only")
    if not rows:raise ValueError("original immutable candidate receipt missing")
    initial=next((r for r in rows if r["phase"] in (
        "SCANNER_CAPTURE","P1_CHILD_ENROLLMENT")),None)
    fill=next((r for r in rows if r["phase"]=="PAPER_FILL"),None)
    if initial is None:raise ValueError("no original V3 scanner or P1 episode enrollment")
    phase=f"FOLLOWUP_{horizon_hours}H"
    # A corrected old result cannot be silently rewritten. Manual source
    # amendments must use a separately audited lineage, never this endpoint.
    if any(r["phase"]==phase and r["result"] in ("MATURE_COMPLETE","CENSORED") for r in rows):
        return {"status":"FOLLOWUP_ALREADY_FINAL_IMMUTABLE","horizon_hours":horizon_hours}
    now_at=captured_1m.get("captured_at_utc")
    if now_at is None or clock(now_at)<clock(initial["event_time_utc"]):
        raise ValueError("no prospective capture time")
    if fill is None:
        raise ValueError("no economic buy; use separate no-BUY opportunity observer")
    require_prospective_assembled_path(assembled=captured_1m,pair=fill["pair"],allow_excluded_conflicts=True)
    if (captured_1m.get("kind")!="KRAKEN_CLOSED_1M_PATH_CAPTURE_V1"
            or captured_1m.get("pair")!=fill["pair"]
            or captured_1m.get("source")!="KRAKEN_SPOT_EUR_PUBLIC"
            or not isinstance(captured_1m.get("closed_bars"),list)):
        raise ValueError("no actual Kraken closed 1m provenance")
    # The archive starts at the original signal, not necessarily at the
    # durable Paper fill. The economics validator intentionally refuses
    # any pre-fill candle (including the partial entry minute). Filter the
    # already provenance-validated archive at the actual fill boundary;
    # never create a candle, skip a missing post-fill minute or move the fill.
    entry=clock(fill["known_at_utc"])
    post_fill_bars=[bar for bar in captured_1m["closed_bars"]
                    if clock(bar["start_at_utc"]) >= entry]
    allocation=fill["data"].get("market_phase_evidence",{}).get("adaptive_allocation")
    data=estimate_actual_fill_path(fill,now_at,post_fill_bars,horizon_hours)
    status=data["status"]
    if status=="CENSORED_HORIZON_NOT_YET_MATURE":
        return {"status":"HORIZON_NOT_MATURE_NO_PREMATURE_FINAL",
                "horizon_hours":horizon_hours}
    if conflicts_in_horizon(captured_1m,entry,horizon_hours):
        status="CENSORED_ORIGINAL_CLOSED_1M_CONFLICT"
        data={"net_pnl_eur":None,"net_return_pct":None}
    mature=status=="MATURE_ESTIMATED_PAPER_NET_NOT_VERIFIED_FILL"
    # Allow normal source recovery time before final CENSORED: a temporary
    # missing scan cannot become an irreversible data-loss verdict.
    deadline=clock(fill["known_at_utc"])+timedelta(hours=horizon_hours,minutes=60)
    if not mature and clock(now_at)<deadline:
        return {"status":"FOLLOWUP_DATA_GAP_PENDING_BOUNDED_RECOVERY",
                "horizon_hours":horizon_hours,
                "source_status":status}
    outcome_data={
        "followup_source":"KRAKEN_CLOSED_1M_PATH_CAPTURE_V1",
        "path_contiguous_1m_verified":mature,
        "position_net_pnl_eur":data["net_pnl_eur"],
        "position_net_return_pct":data["net_return_pct"],
        "mfe_pct":data.get("gross_mfe_from_entry_ask_pct"),
        "mae_pct":data.get("gross_mae_from_entry_ask_pct"),
        "paper_exit_reason":data.get("exit_reason"),
        "paper_exit_bid_eur":data.get("exit_synthetic_bid_eur"),
        "stop_before_profit_ordering":(
            "STOP_FIRST_IF_AMBIGUOUS" if data.get("stop_first_when_bar_ambiguous")
            else "CONSERVATIVE_1M_PATH_NO_INTRABAR_ORDER_PROVEN"),
    }
    if mature:
        post=post_actual_exit_observation(fill,rows,post_fill_bars,horizon_hours,now_at)
        if post is not None:
            outcome_data["post_actual_exit"]=post
    if allocation:
        outcome_data.update(economic_estimate_kind="ADAPTIVE_SCOUT_ONLY_NOT_ACTUAL_POSITION_PNL",
                            estimate_scout_eur=allocation["scout_eur"],estimate_stage2_eur=0.)
    if not mature:
        outcome_data["censor_reason"]=status
    receipt=make_receipt(
        series_id=series_id,revision=REVISION,candidate_id=candidate_id,
        pair=fill["pair"],event_time_utc=initial["event_time_utc"],
        known_at_utc=now_at,phase=phase,
        result="MATURE_COMPLETE" if mature else "CENSORED",
        data=outcome_data,event_key=f"FINAL{horizon_hours}H")
    state,p=store_receipt_explicitly(journal,receipt)
    return {"status":state,"horizon_hours":horizon_hours,
            "economic_estimate_status":status,
            "net_estimate_eur":data["net_pnl_eur"],
            "source_is_true_exchange_fill":False,
            "receipt":p.name}

def main()->int:
    p=argparse.ArgumentParser()
    p.add_argument("--journal",required=True,type=Path)
    p.add_argument("--series",required=True)
    p.add_argument("--candidate-id",required=True)
    p.add_argument("--captured-closed-1m",required=True,type=Path)
    p.add_argument("--hours",required=True,type=int,choices=(6,24,72))
    a=p.parse_args()
    cap=json.loads(a.captured_closed_1m.read_text("utf-8"))
    print(json.dumps(record_horizon(journal=a.journal,series_id=a.series,
                                    candidate_id=a.candidate_id,captured_1m=cap,
                                    horizon_hours=a.hours),sort_keys=True))
    return 0

if __name__=="__main__":raise SystemExit(main())
