"""Durable V3 experimental PAPER decision funnel / reason / followup journal.

Every candidate has its OWN immutable event receipts, including first skip
before model HTTP. A missing or censored 6h/24h/72h outcome is UNKNOWN, never
0 P&L. A technical series rotation does not modify predecessor receipts.

Only an EXPLICIT caller-provided directory can be written, with O_EXCL
and exact-payload duplicate check. No default production path, cloud, model,
scheduler, Paper writer or orders are created by importing this module.
"""
from __future__ import annotations
import hashlib
import json
import math
import os
import re
import tempfile
import stat
from collections import Counter
from datetime import datetime,timezone
from pathlib import Path
from typing import Any

KIND="V3_EXPERIMENTAL_PAPER_CANDIDATE_EVENT_V1"
PHASES=frozenset({
    "SCANNER_CAPTURE","P1_CHILD_ENROLLMENT","SOURCE_CATALYST","SOURCE_INPUT","FULL_REVIEW_ELIGIBILITY","MODEL_REQUEST",
    "MODEL_RESPONSE","MODEL_ERROR","P4_VALIDATION","WAIT_WATCH","WAIT_EXPIRY",
    "WAIT_RECHECK","FRESH_SECOND_LEG","PAPER_FILL","PAPER_STAGE2","PAPER_PARTIAL_EXIT","PAPER_STOP_UPDATE","PAPER_EXIT",
    "FOLLOWUP_6H","FOLLOWUP_24H","FOLLOWUP_72H","SERIES_ROTATION",
})
OUTCOME_PHASES={"FOLLOWUP_6H":6,"FOLLOWUP_24H":24,"FOLLOWUP_72H":72}
RESULTS=frozenset({
    "SEEN","PASS","SKIP","UNKNOWN","ERROR","WAIT","REJECT","BUY_SCOUT",
    "PAPER_FILLED","PARTIALLY_CLOSED","CLOSED","MATURE_COMPLETE","CENSORED","PENDING"
})
DATA_FIELDS=frozenset({
    "source_phase","source_status","input_known_at_utc",
    "frame_status_1m","frame_status_5m","frame_status_15m",
    "frame_closed_end_1m","frame_closed_end_5m","frame_closed_end_15m",
    "frame_close_1m_eur","frame_close_5m_eur","frame_close_15m_eur",
    "frame_volume_ratio_1m","frame_volume_ratio_5m","frame_volume_ratio_15m",
    "atr14_15m_eur","structural_low_15m_eur",
    "initial_pit_15m_base",
    "kraken_online_spot_eur","ask_eur","bid_eur","spread_pct",
    "source_pair_metadata_status","source_latency_ms","candidate_latency_ms",
    "review_lane","review_family","review_status","review_checks",
    "standard_status","experimental_status","failed_hard_checks",
    "phase_failure_class","phase_failure_stage",
    "input_fingerprint_sha256","model_response_id","model_name",
    "model_request_at_utc","model_response_at_utc","p4_completed_at_utc",
    "model_http_attempts_reserved","rule_based_primary","model_http_requests",
    "raw_model_decision","raw_setup_lane",
    "raw_reason_codes","raw_missing_triggers","raw_stop_eur",
    "raw_stage2_trigger_eur","raw_wait_ttl_minutes","raw_watch_conditions",
    "normalized_model_decision","normalized_reason_codes",
    "p4_status","p4_decision","p4_reason_codes",
    "proposed_stop_eur","validated_stop_eur","validated_stage2_eur",
    "stage2_ttl_minutes","expected_remaining_move_pct",
    "total_cost_pct","estimated_slippage_pct_each_side",
    "paper_entry_ask_eur","paper_entry_qty","paper_entry_fee_eur",
    "paper_stage2_triggered","paper_stage2_fill_eur","paper_stage2_fee_eur",
    "paper_stage2_qty","position_exit_qty","position_remaining_qty","position_cost_eur",
    "position_released_cost_eur","position_remaining_cost_eur",
    "previous_stop_eur","protection_basis_id","protection_sequence","exit_policy_sha256","exit_policy_migration",
    "paper_exit_bid_eur","paper_exit_fee_eur","paper_exit_reason",
    "position_net_pnl_eur","position_net_return_pct",
    "mfe_pct","mae_pct","close_return_pct","first_stop_hit_at_utc",
    "stop_before_profit_ordering","path_contiguous_1m_verified",
    "followup_source","censor_reason","predecessor_series_id","r7_research_replay",
    "economic_estimate_kind","estimate_scout_eur","estimate_stage2_eur",
    "original_strategy_epoch_id","strategy_fingerprint_sha256",
    "market_regime_known_at","pair_six_hour_episode",
    "candidate_origin","positive_source_name","positive_source_event_id",
    "positive_source_status","positive_source_reason","positive_source_owner",
    "positive_coin_impact_mechanism","independent_source_entry",
    "wait_recheck_at_utc","watch_closed_5m_end_utc","watch_closed_1m_end_utc","watch_evaluated_conditions",
    "watch_conditions_met","watch_snapshot_values","watch_valid_snapshot_count",
    "watch_did_not_prove_no_trigger",
    "reentry_episode_id","reentry_parent_candidate_id",
    "reentry_episode_signal_at_utc","reentry_closed_15m_end_utc",
    "reentry_original_event_time_utc","reentry_parent_event_key",
    "reentry_will_use_separate_fill_time",
    "optional_context_states","market_phase_evidence","smart_money_evidence",
    "polymarket_evidence","news_sentiment_evidence","source_management_evidence",
})
CODE=re.compile(r"^[A-Z][A-Z0-9_]{1,90}$")
HEX=re.compile(r"^[0-9a-f]{64}$")


def clock(stamp:str)->datetime:
    if not isinstance(stamp,str):
        raise ValueError("timestamp must be a string")
    x=datetime.fromisoformat(stamp.replace("Z","+00:00"))
    if x.tzinfo is None or x.utcoffset() is None:
        raise ValueError("all clocks must be explicit timezone-aware")
    return x.astimezone(timezone.utc)


def _validate_tree(value:Any)->None:
    if value is None or isinstance(value,(str,bool)):
        return
    if isinstance(value,(int,float)):
        if not math.isfinite(value):
            raise ValueError("nonfinite journal number")
        return
    if isinstance(value,(list,tuple)):
        if len(value)>50: raise ValueError("oversized journal list")
        for item in value:_validate_tree(item)
        return
    if isinstance(value,dict):
        if len(value)>80: raise ValueError("oversized journal dictionary")
        for key,item in value.items():
            if not isinstance(key,str) or len(key)>110:
                raise ValueError("invalid journal field name")
            _validate_tree(item)
        return
    raise ValueError("nonportable journal value")


def make_receipt(*,series_id:str,revision:str,candidate_id:str,pair:str,
                 event_time_utc:str,known_at_utc:str,phase:str,
                 result:str,data:dict[str,Any]|None=None,
                 event_key:str="FIRST")->dict[str,Any]:
    if (not isinstance(series_id,str) or not series_id.startswith("PAPER-V3-")
            or not isinstance(revision,str) or not revision.startswith("V3-")
            or not isinstance(candidate_id,str) or not 1<=len(candidate_id)<=150
            or not isinstance(pair,str) or not pair.endswith("/EUR")):
        raise ValueError("canonical V3 Paper identity required")
    if phase not in PHASES or result not in RESULTS or not CODE.fullmatch(event_key):
        raise ValueError("unsupported phase, result or event key")
    if phase in OUTCOME_PHASES and result not in {"PENDING","CENSORED","MATURE_COMPLETE"}:
        raise ValueError("outcome must be pending/censored/completely mature")
    t=clock(event_time_utc);k=clock(known_at_utc)
    if k<t:
        raise ValueError("future-known data cannot predate actual candidate event")
    if phase in OUTCOME_PHASES and result=="MATURE_COMPLETE":
        if (k-t).total_seconds()<OUTCOME_PHASES[phase]*3600:
            raise ValueError("6h/24h/72h followup is not yet mature")
    if data is None:
        data = {}
    if not isinstance(data,dict) or not set(data).issubset(DATA_FIELDS):
        raise ValueError("only canonical non-secret telemetry fields allowed")
    _validate_tree(data)
    if "r7_research_replay" in data:
        replay = data["r7_research_replay"]
        # Research is descriptive, not an actual trade or a cash entry.
        if (phase not in OUTCOME_PHASES or result != "MATURE_COMPLETE"
                or not isinstance(replay, dict)
                or replay.get("kind") != "R7_RESEARCH_REPLAY_V1"
                or replay.get("simulated_only") is not True
                or not set(replay).issubset({"kind","simulated_only","opportunity_class",
                    "stop_first_net_pct","target_or_stop_net_pct","entry_at_utc","entry_ask_eur",
                    "stop_first","target_or_stop","simple_trend_baseline_eligible","scenario_gross_pct",
                    "original_stop_eur","all_in_cost_pct","qualified_positive_sources","qualified_negative_sources"})
                or data.get("source_status") != "NO_BUY_OPPORTUNITY_LABEL_NOT_EXECUTABLE_TRADED_PNL"
                or data.get("position_net_pnl_eur") is not None
                or data.get("position_net_return_pct") is not None):
            raise ValueError("prospective research cannot book actual Paper PnL")
    estimate_fields = {"economic_estimate_kind","estimate_scout_eur","estimate_stage2_eur"}
    if estimate_fields & data.keys():
        if (phase not in OUTCOME_PHASES or result not in {"MATURE_COMPLETE","CENSORED"}
                or not estimate_fields <= data.keys()
                or data["economic_estimate_kind"] != "ADAPTIVE_SCOUT_ONLY_NOT_ACTUAL_POSITION_PNL"
                or type(data["estimate_scout_eur"]) not in (int,float) or data["estimate_scout_eur"] <= 0
                or type(data["estimate_stage2_eur"]) not in (int,float) or data["estimate_stage2_eur"] != 0):
            raise ValueError("invalid adaptive scout-only followup estimate")
    if "exit_policy_migration" in data and (phase not in {"PAPER_STOP_UPDATE","PAPER_PARTIAL_EXIT","PAPER_EXIT"} or not isinstance(data["exit_policy_migration"],dict) or not HEX.fullmatch(str(data.get("exit_policy_sha256")))):
        raise ValueError("migration must be attached to a strategic protection receipt")
    if phase=="PAPER_STAGE2":
        if result!="PAPER_FILLED" or event_key!="STAGE2" or data.get("paper_stage2_triggered") is not True:
            raise ValueError("canonical Stage2 transition required")
        for field in ("paper_stage2_qty","paper_stage2_fill_eur","position_remaining_qty","position_cost_eur"):
            if type(data.get(field)) not in (int,float) or data[field]<=0:
                raise ValueError("invalid Stage2 quantity/cost")
    if phase=="PAPER_STOP_UPDATE":
        seq=data.get("protection_sequence")
        if (result!="PASS" or type(seq) is not int or not 1<=seq<=999999
                or event_key!=f"STOP_{seq:06d}" or not HEX.fullmatch(str(data.get("protection_basis_id")))
                or not HEX.fullmatch(str(data.get("exit_policy_sha256")))):
            raise ValueError("canonical protection amendment required")
        for field in ("previous_stop_eur","validated_stop_eur","bid_eur","position_remaining_qty","position_cost_eur"):
            if type(data.get(field)) not in (int,float) or data[field]<=0:
                raise ValueError("invalid protection amendment basis")
        if not data["previous_stop_eur"]<data["validated_stop_eur"]<data["bid_eur"]:
            raise ValueError("protection must tighten below observed bid")
    if phase=="PAPER_PARTIAL_EXIT":
        if result!="PARTIALLY_CLOSED" or event_key!="PARTIAL":
            raise ValueError("canonical partial Paper transition required")
        for field in ("position_exit_qty","position_remaining_qty","position_cost_eur","position_released_cost_eur","position_remaining_cost_eur","paper_exit_bid_eur","position_net_pnl_eur"):
            if type(data.get(field)) not in (int,float) or data[field]<=0:
                raise ValueError("invalid partial quantity/cost/profit")
    if phase=="PAPER_EXIT" and "position_exit_qty" in data:
        if (result!="CLOSED" or event_key!="TERMINAL" or data.get("position_remaining_qty")!=0
                or type(data["position_exit_qty"]) not in (int,float) or data["position_exit_qty"]<=0):
            raise ValueError("canonical full terminal Paper transition required")
    if result=="CENSORED" and not data.get("censor_reason"):
        raise ValueError("censored observation must state why it is missing")
    if phase in OUTCOME_PHASES and result=="MATURE_COMPLETE":
        if (data.get("followup_source") is None
                or data.get("path_contiguous_1m_verified") is not True):
            raise ValueError("mature outcome requires independently verified path")
    if phase=="P1_CHILD_ENROLLMENT":
        if (result!="SEEN"
                or data.get("candidate_origin")!="P1_REENTRY_EPISODE"
                or data.get("reentry_episode_id")!=candidate_id
                or data.get("reentry_parent_candidate_id")==candidate_id
                or data.get("reentry_episode_signal_at_utc")!=event_time_utc
                or data.get("reentry_will_use_separate_fill_time") is not True
                or not isinstance(data.get("reentry_parent_candidate_id"),str)
                or not isinstance(data.get("reentry_parent_event_key"),str)):
            raise ValueError("P1 child cannot impersonate scanner or original clock")
    if phase=="FRESH_SECOND_LEG" and result=="PASS":
        # A positive P1 observation belongs to its ORIGINAL candidate.
        # Its child episode gets a different event clock; do not pretend
        # the old scanner clock is the new entry/fill time.
        from paper_evaluator.v3_second_leg_policy_candidate_v1 import (
            canonical_second_leg_episode,
        )
        if data.get("review_family")!="EXTENDED_PROSPECTIVE_15M_BASE_SECOND_LEG":
            raise ValueError("P1 review owner contract missing")
        episode=canonical_second_leg_episode(
            series_id=series_id,
            original_candidate={"candidate_id":candidate_id,"pair":pair,
                                "event_time_utc":event_time_utc},
            closed_15m_end_utc=data.get("reentry_closed_15m_end_utc"),
            signal_known_at_utc=known_at_utc)
        if any(data.get(field)!=value for field,value in episode.items()):
            raise ValueError("P1 episode identity/clock/parent lineage mismatch")
        if event_key!=episode["reentry_parent_event_key"]:
            raise ValueError("P1 event key cannot be reassigned to a new bar")
    if phase=="P4_VALIDATION" and result=="BUY_SCOUT":
        if (data.get("p4_decision")!="BUY_SCOUT"
                or data.get("p4_status")!="FULL_BUY_SCOUT_CONTRACT_VALIDATED_OFFLINE_NOT_RELEASE_EVIDENCE"):
            raise ValueError("model BUY alone never means validated Paper entry")
        ask,stop,trigger=data.get("ask_eur"),data.get("validated_stop_eur"),data.get("validated_stage2_eur")
        if (any(type(v) not in (int,float) for v in (ask,stop,trigger))
                or not 0<stop<ask<trigger
                or type(data.get("total_cost_pct")) not in (int,float)
                or data["total_cost_pct"]<1.2):
            raise ValueError("no risk/fee valid Paper BUY")
    return {
        "kind":KIND,"series_id":series_id,"revision":revision,
        "candidate_id":candidate_id,"pair":pair,"event_time_utc":event_time_utc,
        "known_at_utc":known_at_utc,"phase":phase,"result":result,
        "event_key":event_key,"data":data,
        "real_money_actions":False,"orders":False,
        "unknown_is_not_reject":True,"mfe_is_not_net_profit":True,
    }


def publish_immutable_bytes(path: Path, data: bytes, *, conflict_message: str) -> bool:
    """Flush before publishing a final name; never overwrite existing bytes.

    Abandoned unique .tmp files after a process crash are not journal/capture
    originals. Windows same-directory rename does not replace a destination;
    POSIX hard-link publication provides the same exclusive atomic contract.
    """
    if path.exists():
        if path.read_bytes() == data:
            return False
        raise ValueError(conflict_message)
    fd, temp_name = tempfile.mkstemp(prefix=".v3-original-", suffix=".tmp", dir=path.parent)
    temp = Path(temp_name)
    try:
        with os.fdopen(fd, "wb") as out:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
        try:
            if os.name == "nt":
                os.rename(temp, path)
            else:
                os.link(temp, path)
        except FileExistsError:
            if path.read_bytes() == data:
                return False
            raise ValueError(conflict_message)
        if path.read_bytes() != data:
            raise OSError("immutable original durability validation failed")
        return True
    finally:
        try:
            temp.unlink(missing_ok=True)
        except OSError:
            pass  # The final original, if any, remains immutable and verifiable.


def store_receipt_explicitly(directory:Path,receipt:dict[str,Any])->tuple[str,Path]:
    """Durable exclusive local receipt. Never mutates an existing row or series."""
    if receipt.get("kind")!=KIND or receipt.get("orders") is not False:
        raise ValueError("unverified journal receipt")
    directory=Path(directory)
    # Do not silently create the runtime root or a new arbitrary daemon:
    if not directory.is_dir() or directory.is_symlink():
        raise ValueError("caller must prepare a regular standalone journal directory")
    data=(json.dumps(receipt,sort_keys=True,separators=(",",":"),allow_nan=False)+"\n").encode("utf-8")
    key="|".join(str(receipt[x]) for x in
                 ("series_id","candidate_id","phase","event_key"))
    label=hashlib.sha256(key.encode("utf-8")).hexdigest()
    path=directory/(label+".json")
    created = publish_immutable_bytes(path, data, conflict_message=
        "conflicting event identity; never overwrite historical paper evidence")
    return ("IMMUTABLE_NEW_RECEIPT" if created else "IDEMPOTENT_IDENTICAL"), path


# Shared, process-local original index. No persisted second ledger. An exact
# byte read seeds each entry; identity/size/change metadata is only a reuse hint.
_JOURNAL_INDEX_STATE = (None, {})
_JOURNAL_AUDIT_TURN = 0


def journal_original_index(directory, *, refresh, checkpoint=lambda: None, audit_history=False, retain_index=True):
    """Return current original names, bytes and routing identities.

    Callers decide which rows must be read every time. Previously ACKed,
    inactive research may be reused; rotate exact-byte audits of that history
    within the existing fold, and reread any unknown or changed file. No
    metadata-only cache admission, no symlink/reparse traversal.
    """
    global _JOURNAL_INDEX_STATE, _JOURNAL_AUDIT_TURN
    directory = Path(directory)
    if not directory.is_dir() or directory.is_symlink() or getattr(directory, "is_junction", lambda: False)():
        raise ValueError("isolated original journal required")
    root = directory.resolve()
    indexed_root, indexed = _JOURNAL_INDEX_STATE
    previous = indexed if retain_index and root == indexed_root else {}
    result = {}
    if audit_history:
        _JOURNAL_AUDIT_TURN = (_JOURNAL_AUDIT_TURN + 1) % 32
    def fingerprint(st):
        if not stat.S_ISREG(st.st_mode) or getattr(st, "st_file_attributes", 0) & 0x400:
            raise ValueError("nonregular original journal receipt")
        return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns, st.st_nlink)
    with os.scandir(root) as items:
        for item in items:
            if not item.name.endswith(".json"):
                continue
            checkpoint()
            st = item.stat(follow_symlinks=False)
            # On Windows DirEntry.stat may omit file identity. Obtain actual
            # volume/file ID before any reuse; if unavailable reread the bytes.
            if not st.st_ino:
                st = os.stat(item.path, follow_symlinks=False)
            stamp = fingerprint(st)
            if not 0 < stamp[2] <= 16000:
                raise ValueError("bounded original journal receipt size")
            old = previous.get(item.name)
            audit_due = False
            if audit_history:
                try:
                    audit_due = int(item.name[:2], 16) % 32 == _JOURNAL_AUDIT_TURN
                except ValueError:
                    audit_due = True
            if (old is not None and stamp[1] and old[0] == stamp and not audit_due
                    and not refresh(item.name, old[2])):
                result[item.name] = old
                continue
            path = Path(item.path)
            raw = path.read_bytes()
            if fingerprint(os.stat(path, follow_symlinks=False)) != stamp or len(raw) != stamp[2]:
                raise ValueError("original journal changed during read")
            if old is not None and old[1] == raw:
                raw, identity = old[1], old[2]
            else:
                row = json.loads(raw)
                if not isinstance(row, dict):
                    raise ValueError("canonical JSON object required")
                identity = (row.get("series_id"), row.get("candidate_id"), row.get("phase"))
            result[item.name] = (stamp, raw, identity)
    if retain_index:
        _JOURNAL_INDEX_STATE = (root, result)
    return result


def funnel_summary(receipts:list[dict[str,Any]])->dict[str,Any]:
    """Unique candidates by phase, all gaps reported; no ex-post profit claim."""
    seen=set();counts=Counter();statuses=Counter();missing=set()
    reasons=Counter();per_episode=set();horizons=Counter()
    for r in receipts:
        if r.get("kind")!=KIND:
            raise ValueError("unknown journal item")
        pair=r["pair"];sid=r["series_id"];cid=r["candidate_id"]
        key=(sid,cid,r["phase"],r["event_key"])
        if key in seen: raise ValueError("duplicate paper event receipt")
        seen.add(key)
        counts[(sid,cid)]=1
        statuses[(r["phase"],r["result"])]+=1
        if r["result"] in {"SKIP","UNKNOWN","ERROR","CENSORED"}:
            missing.add((sid,cid,r["phase"],r["result"]))
        if r["phase"] in OUTCOME_PHASES:
            horizons[(r["phase"],r["result"])]+=1
        for code in set(r["data"].get("raw_reason_codes") or []):
            if isinstance(code,str) and CODE.fullmatch(code):
                reasons[code]+=1
        episode=r["data"].get("pair_six_hour_episode")
        if isinstance(episode,str) and episode:
            per_episode.add((pair,episode))
    return {
        "kind":"V3_EXPERIMENTAL_PAPER_FUNNEL_SUMMARY_V1",
        "unique_series_candidate_count":len(counts),
        "observed_event_count":len(seen),
        "phase_result_counts":{f"{p}:{status}":n for (p,status),n in sorted(statuses.items())},
        "reason_mentions_not_exclusive_causes":dict(reasons.most_common()),
        "technical_missing_unknown_or_censored_events":len(missing),
        "horizon_maturity":{f"{h}:{result}":n for (h,result),n in sorted(horizons.items())},
        "distinct_pair_six_hour_episodes":len(per_episode),
        "realized_net_pnl_sum_eur":None,
        "warning":"Raw MFE and subjective multi-reason model codes never become realizable net PnL",
    }
