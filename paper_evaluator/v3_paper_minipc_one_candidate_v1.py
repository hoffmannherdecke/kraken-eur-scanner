#!/usr/bin/env python3
"""V3 experimental Paper MINI-PC canary worker, NEVER trading/order endpoints.

This is a callable component of the FUTURE single-writer runtime, not a
scheduled process. One real Kraken EUR + full V3 model + P4 + immutable audit
path per candidate. Model HTTP forbidden without an independent positive,
numeric, one-shot, user-approved budget file. No V2R4 state touched.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import os
import re
from datetime import datetime,timezone
from pathlib import Path
from typing import Any,Callable

from paper_evaluator import evaluate
from paper_evaluator.successor_coin_entry_evidence_v1 import fetch_public_entry_evidence, NativeScannerPreflight
from paper_evaluator.v3_p3_ab_five_bounded_research import verified_spot_metadata
from paper_evaluator.v3_experimental_paper_initial_review_v1 import propose_initial_full_review,ELIGIBLE
from paper_evaluator.v3_experimental_paper_model_prompt_v1 import build_v3_paper_full_model_prompt
from paper_evaluator.v3_full_entry_decision_candidate_v1 import validate_full_entry_decision
from paper_evaluator.v3_second_leg_policy_candidate_v1 import (
    prepare_original_owner_reentry_child, witnessed_15m_from_existing_1m_path,
    propose_second_leg_review,
)
from paper_evaluator.v3_experimental_paper_journal_v1 import make_receipt,store_receipt_explicitly,clock as receipt_clock
from paper_evaluator.v3_paper_context_bridge_v1 import fuse_existing_sources
from paper_evaluator.v3_paper_positive_source_entry_v1 import (
    ELIGIBLE as POSITIVE_SOURCE_ELIGIBLE,
    assess_positive_source, make_source_candidate,
)

REVISION="V3-EXPERIMENTAL-PAPER-20261011-ALL-LESSONS-001"
# Internal accidental-misuse barrier, NOT authority or a credential. Only
# one OS-locked, Cloud-pinned caller may use a post-CAS production series.
_RELEASED_MODEL_NATIVE_OWNER=object()
_ISOLATED_FREE_RULE_WITNESS=object()
ISOLATED_FREE_RULE_SERIES=re.compile(r"PAPER-V3-CANARY-PRECAS-FREE-[0-9A-F]{12}")
CONTROLLED_BUY_CANDIDATE_ID="V3-TECHNICAL-BUY-FIXTURE-V1"
MODEL_URL="https://api.openai.com/v1/responses"
MAX_ONE_SHOT_HTTP=1
APPROVED_MODEL="gpt-5.6-terra"
MAX_PROMPT_UTF8_BYTES=25000
MAX_OUTPUT_TOKENS=3000
MAX_ESTIMATED_COST_USD=0.15
# Official standard non-cached pricing, not an account-level charge stop.
# Even 1 UTF-8 byte per input token + 10% premium remains under $0.15.
PRICE_INPUT_PER_MILLION_USD=2.00
PRICE_OUTPUT_PER_MILLION_USD=12.00
MAX_ESTIMATED_USD=((MAX_PROMPT_UTF8_BYTES*PRICE_INPUT_PER_MILLION_USD+
                    MAX_OUTPUT_TOKENS*PRICE_OUTPUT_PER_MILLION_USD)/1_000_000)*1.10
assert MAX_ESTIMATED_USD<MAX_ESTIMATED_COST_USD

def now()->str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00","Z")

def read(path:Path)->dict:
    out=json.loads(Path(path).read_text("utf-8"))
    if not isinstance(out,dict):raise ValueError("canonical JSON object required")
    return out

def preflight_budget(approval:dict,series_id:str)->None:
    if (approval.get("kind")!="V3_MINIPC_SINGLE_CANDIDATE_MODEL_HTTP_USER_APPROVAL_V1"
            or approval.get("strategy_revision")!=REVISION
            or approval.get("series_id")!=series_id
            or approval.get("paper_only") is not True
            or approval.get("real_money_actions") is not False
            or type(approval.get("max_model_http_attempts_including_retries")) is not int
            or approval.get("max_model_http_attempts_including_retries")!=1
            or type(approval.get("max_candidates")) is not int
            or approval.get("max_candidates")!=1
            or not isinstance(approval.get("unique_approval_id"),str)
            or not 16<=len(approval["unique_approval_id"])<=128
            or approval.get("explicit_user_new_budget_approval") is not True
            or approval.get("consumed_pr186_budget") is not False
            or approval.get("model")!=APPROVED_MODEL
            or type(approval.get("max_input_utf8_bytes")) is not int
            or approval.get("max_input_utf8_bytes")!=MAX_PROMPT_UTF8_BYTES
            or type(approval.get("max_output_tokens")) is not int
            or approval.get("max_output_tokens")!=MAX_OUTPUT_TOKENS
            or type(approval.get("estimated_usd_ceiling")) not in (int,float)
            or approval.get("estimated_usd_ceiling")!=MAX_ESTIMATED_COST_USD):
        raise ValueError("NEW_USER_APPROVED_FIXED_BUDGET_NOT_PRESENT")
    try:
        expiry=datetime.fromisoformat(approval["expires_at_utc"].replace("Z","+00:00"))
        if expiry.tzinfo is None or expiry <= datetime.now(timezone.utc):
            raise ValueError("expired or naive approval")
    except (KeyError,ValueError,TypeError,AttributeError):
        raise ValueError("EXPIRED_ONE_SHOT_API_BUDGET")

def reserve_before_http(d:Path,approval:dict,series_id:str,candidate_id:str,known_at:str)->Path:
    preflight_budget(approval,series_id)
    d=Path(d)
    if not d.is_dir() or d.is_symlink():raise ValueError("budget directory not created")
    # Independent one-off approval ID: no reuse for 5/10 calls or retries.
    serial=approval.get("unique_approval_id")
    if not isinstance(serial,str) or len(serial)<16:raise ValueError("approval ID required")
    # O_EXCL is atomic even after crash. A prior failed request is STILL spent.
    # The same approved budget can NEVER be retried automatically.
    label=hashlib.sha256((serial+"|"+series_id).encode()).hexdigest()
    path=d/(label+".reserved.json")
    body={"kind":"V3_PAPER_MODEL_HTTP_RESERVED_BEFORE_NETWORK_V1",
          "unique_approval_id":serial,"series_id":series_id,
          "candidate_id":candidate_id,"known_at_utc":known_at,
          "reserved_at_utc":now(),"maximum":1,
          "may_have_spent":True,"no_automatic_retry":True,
          "model":APPROVED_MODEL,"max_input_utf8_bytes":MAX_PROMPT_UTF8_BYTES,
          "max_output_tokens":MAX_OUTPUT_TOKENS,
          "estimated_usd_ceiling":MAX_ESTIMATED_COST_USD,
          "real_money_actions":False}
    fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
    with os.fdopen(fd,"w",encoding="utf-8") as out:
        json.dump(body,out,sort_keys=True);out.flush();os.fsync(out.fileno())
    return path

def one_candidate(*,candidate:dict[str,Any],series_id:str,
                  local_receipts:Path,model_reservations:Path,
                  approval:dict|None=None,model_key:str|None=None,
                  existing_context:dict|None=None,allow_model:bool=False,
                  admit_staged_scanner_no_model:bool=False,
                  admit_staged_scanner_one_free_rule:bool=False,
                  admit_wait_child_free_rule:bool=False,
                  wait_parent:dict|None=None,
                  admit_staged_scanner_one_approved_model:bool=False,
                  admit_reentry_child_one_approved_model:bool=False,
                  reentry_original_candidate:dict|None=None,
                  reentry_captured_1m:dict|None=None,
                  acquire:Callable[[dict],tuple[dict,dict,dict]]|None=None,
                  model_client:Callable[[str,str],tuple[dict,dict]]|None=None,
                  clock:Callable[[],str]=now,
                  _released_model_capability:object=None,
                  _native_preflight:NativeScannerPreflight|None=None,
                  _economic_context:dict|None=None,_economic_market_context=None)->dict:
    if _native_preflight is not None and (
            type(_native_preflight) is not NativeScannerPreflight
            or _released_model_capability is not _RELEASED_MODEL_NATIVE_OWNER
            or not admit_staged_scanner_one_free_rule or acquire is not None):
        raise ValueError("original native Scanner OHLC reuse only")
    if candidate.get("candidate_id") == CONTROLLED_BUY_CANDIDATE_ID and not (
            admit_staged_scanner_one_free_rule
            and _released_model_capability is _ISOLATED_FREE_RULE_WITNESS
            and ISOLATED_FREE_RULE_SERIES.fullmatch(series_id)):
        raise ValueError("controlled BUY fixture requires the isolated technical witness")
    if not series_id.startswith("PAPER-V3-") or candidate.get("pair","").endswith("/EUR") is False:
        raise ValueError("isolated V3 EUR PAPER series only")
    if (re.fullmatch(r"PAPER-V3-[0-9]{8}T[0-9]{6}Z",series_id)
            and _released_model_capability is not _RELEASED_MODEL_NATIVE_OWNER):
        raise ValueError("post-CAS non-CANARY model requires original OS owner and active Cloud release check")
    cid=candidate.get("candidate_id")
    if not isinstance(cid,str) or not cid:
        raise ValueError("real canonical candidate required")
    # The native lock and current V3 release check are held by the existing
    # selective_tick owner. This token is an accidental-call fence, NOT
    # authentication, as with the original Scanner model capability.
    reentry=candidate.get("entry_origin")=="P1_REENTRY_EPISODE"
    if admit_reentry_child_one_approved_model and not reentry:
        raise ValueError("P1 continuation requires a real reentry child")
    if reentry and not admit_reentry_child_one_approved_model:
        return {"status":"P1_CHILD_NEEDS_GATED_NATIVE_MODEL_WRITER_CONTINUATION",
                "candidate_id":cid,"series_id":series_id,
                "model_called":False,"model_http_attempts_reserved":0,
                "paper_only":True,"paper_writer_started":False,
                "orders":False,"real_money_actions":False}
    if reentry:
        if (_released_model_capability is not _RELEASED_MODEL_NATIVE_OWNER
                or admit_staged_scanner_no_model or admit_staged_scanner_one_approved_model
                or not allow_model or not isinstance(approval,dict)
                or not isinstance(model_key,str) or len(model_key)<20
                or not isinstance(reentry_original_candidate,dict)
                or not isinstance(reentry_captured_1m,dict)):
            raise ValueError("P1 child requires original OS owner, source, unique budget")
        # This budget is for exactly one separate child, never reused from
        # the original parent even if its earlier P4 result was WAIT/REJECT.
        preflight_budget(approval,series_id)
        if reentry_original_candidate.get("candidate_id")!=candidate.get(
                "reentry_parent_candidate_id"):
            raise ValueError("P1 child parent identity conflict")
    stamp=candidate["event_time_utc"]
    if not local_receipts.is_dir() or local_receipts.is_symlink():
        raise ValueError("independent V3 Paper journal directory must already exist")
    # The original intake journal precedes physical Kraken P0. The existing
    # zero-model continuation remains distinct from an explicitly authorized
    # ONE MODEL continuation; both require the same immutable staged Scanner
    # receipts and may never substitute an owner-source identity.
    if sum(bool(x) for x in (
            admit_staged_scanner_no_model,
            admit_staged_scanner_one_approved_model,
            admit_staged_scanner_one_free_rule,admit_wait_child_free_rule))>1:
        raise ValueError("staged V3 continuation modes are mutually exclusive")
    if admit_staged_scanner_one_free_rule and (
            allow_model or approval is not None or model_key is not None
            or model_client is not None
            or not (_released_model_capability is _RELEASED_MODEL_NATIVE_OWNER
                    or (_released_model_capability is _ISOLATED_FREE_RULE_WITNESS
                        and ISOLATED_FREE_RULE_SERIES.fullmatch(series_id)
                        and acquire is not None))
            or candidate.get("entry_origin")!="SCANNER"):
        raise ValueError("free Paper rule requires the existing released OS owner and zero model inputs")
    if admit_wait_child_free_rule:
        from paper_evaluator.v3_paper_wait_observer_v1 import prepare_wait_child
        if (_released_model_capability is not _RELEASED_MODEL_NATIVE_OWNER
                or allow_model or approval is not None or model_key is not None
                or model_client is not None or not isinstance(wait_parent,dict)
                or prepare_wait_child(journal=local_receipts,series_id=series_id,
                     parent=wait_parent,now_at_utc=clock())!=candidate):
            raise ValueError("WAIT child requires one live original match and the existing owner")
    elif candidate.get("entry_origin")=="WAIT_RECHECK":
        raise ValueError("WAIT child requires native free-rule admission")
    staged=(admit_staged_scanner_no_model or
            admit_staged_scanner_one_approved_model or
            admit_staged_scanner_one_free_rule)
    if admit_staged_scanner_no_model and (
            allow_model or approval is not None or model_key is not None
            or candidate.get("entry_origin")!="SCANNER"):
        raise ValueError("staged no-model continuation forbids HTTP and owner promotion")
    if admit_staged_scanner_one_approved_model:
        if (not allow_model or not isinstance(model_key,str)
                or len(model_key)<20 or not isinstance(approval,dict)
                or candidate.get("entry_origin")!="SCANNER"):
            raise ValueError("staged model continuation requires explicit unique budget and Scanner")
        # Before even reading source, verify the existing exact one-shot
        # human/budget contract. Actual spend is separately reserved with
        # O_EXCL immediately before a single authorized model HTTP attempt.
        preflight_budget(approval,series_id)
    prior=[]
    if _released_model_capability is _RELEASED_MODEL_NATIVE_OWNER:
        # Same verified live journal index used by position and WAIT phases.
        from paper_evaluator.v3_paper_wait_observer_v1 import candidate_receipts
        try:
            prior = candidate_receipts(local_receipts, series_id, cid)
        except (OSError, ValueError):
            raise ValueError("corrupt immutable V3 journal; human recovery required")
    else:
        for old in local_receipts.glob("*.json"):
            try:
                row=read(old)
            except (OSError,ValueError):
                raise ValueError("corrupt immutable V3 journal; human recovery required")
            if row.get("series_id")==series_id and row.get("candidate_id")==cid:
                prior.append(row)
    if reentry:
        if prior:
            return {"status":"P1_CHILD_ALREADY_JOURNALED_NO_MODEL_RETRY",
                    "candidate_id":cid,"model_called":False,
                    "model_http_attempts_reserved":0,"orders":False}
        # A parent P1 PASS is necessary, not sufficient: P1 is recomputed
        # using fresh Kraken inputs below. Do not write an enrollment until
        # the exactly matching durable parent is verified.
        parent_check=prepare_original_owner_reentry_child(
            journal=local_receipts,series_id=series_id,
            original_candidate=reentry_original_candidate,
            parent_event_key=candidate["reentry_parent_event_key"],
            now_at_utc=clock())
        if (parent_check.get("status")!="P1_CHILD_PREPARED_MODEL_AND_PAPER_STILL_GATED"
                or parent_check.get("child_candidate")!=candidate):
            raise ValueError("foreign, stale, or already used reentry episode")
    if staged:
        if any(row.get("pair")!=candidate["pair"]
               or row.get("event_time_utc")!=stamp
               or row.get("revision")!=REVISION for row in prior):
            raise ValueError("staged original candidate identity conflicts with immutable evidence")
        by_event={(row.get("phase"),row.get("event_key")):row for row in prior}
        recheck=candidate.get("deferred_recheck") is True
        wanted_key="DEFERREDRECHECK" if recheck else "FIRST"
        scanner=by_event.get(("SCANNER_CAPTURE",wanted_key),{})
        review=by_event.get(("FULL_REVIEW_ELIGIBILITY",wanted_key),{})
        regular=(len(prior)==2 and not recheck and len(by_event)==2)
        deferred_original=by_event.get(("SCANNER_CAPTURE","FIRST"),{})
        retry=(recheck and len(prior)==3 and len(by_event)==3
               and deferred_original.get("result")=="SKIP"
               and deferred_original.get("data",{}).get("candidate_origin")=="SCANNER"
               and deferred_original.get("data",{}).get("source_status")==
               "CAPACITY_DEFERRED_NOT_A_NEGATIVE_MARKET_DECISION")
        exact_staged=((regular or retry)
            and scanner.get("result")=="SEEN"
            and scanner.get("data",{}).get("candidate_origin")=="SCANNER"
            and scanner.get("data",{}).get("source_status")==
                "ORIGINAL_SELECTED_FOR_PRE_MODEL_REVIEW_ONLY"
            and review.get("result") in ("PASS","UNKNOWN"))
        if not exact_staged:
            return {"status":"NO_UNIQUE_UNPROCESSED_STAGED_SCANNER_NO_RECHECK",
                    "paper_only":True,"model_called":False,"orders":False}
        current=receipt_clock(clock())
        age=(current-receipt_clock(stamp)).total_seconds()
        if not 0<=age<=600:
            # No backdating an expired missed opportunity into a live review.
            expired=make_receipt(series_id=series_id,revision=REVISION,
                candidate_id=cid,pair=candidate["pair"],event_time_utc=stamp,
                known_at_utc=current.isoformat(),phase="SOURCE_INPUT",
                result="UNKNOWN",event_key="FRESHRECHECK",
                data={"phase_failure_stage":"STAGED_ORIGINAL_10M_WINDOW_EXPIRED",
                      "source_status":"ORIGINAL_TOO_OLD_FOR_LIVE_REVIEW"})
            store_receipt_explicitly(local_receipts,expired)
            return {"status":"STAGED_ORIGINAL_EXPIRED_JOURNALED_NO_KRAKEN_NO_MODEL",
                    "paper_only":True,"model_called":False,"orders":False}
    elif prior:
        return {"status":"V3_CANDIDATE_ALREADY_JOURNALED_NO_REPROCESS",
                "paper_only":True,"model_called":False}
    def receipt(phase:str,status:str,info:dict|None=None)->None:
        event=make_receipt(series_id=series_id,revision=REVISION,
            candidate_id=cid,pair=candidate["pair"],event_time_utc=stamp,
            known_at_utc=clock(),phase=phase,result=status,
            data=info or {},
            event_key="FRESHRECHECK" if staged else "FIRST")
        store_receipt_explicitly(local_receipts,event)
    # The original capture is already fsynced in the staged path. Never
    # overwrite its immutable FIRST event with a second incompatible payload.
    if reentry:
        receipt("P1_CHILD_ENROLLMENT","SEEN",{
            "candidate_origin":"P1_REENTRY_EPISODE",
            "reentry_episode_id":cid,
            "reentry_parent_candidate_id":candidate["reentry_parent_candidate_id"],
            "reentry_original_event_time_utc":candidate["reentry_original_event_time_utc"],
            "reentry_episode_signal_at_utc":stamp,
            "reentry_closed_15m_end_utc":candidate["reentry_closed_15m_end_utc"],
            "reentry_parent_event_key":candidate["reentry_parent_event_key"],
            "reentry_will_use_separate_fill_time":True})
    elif admit_wait_child_free_rule:
        # The existing capture envelope indexes the new native review, not a
        # fabricated Scanner signal. Its explicit origin and parent are immutable.
        receipt("SCANNER_CAPTURE","SEEN",{
            "candidate_origin":"WAIT_RECHECK",
            "source_status":"NATIVE_WAIT_MATCH_FRESH_REVIEW",
            "reentry_parent_candidate_id":candidate["reentry_parent_candidate_id"],
            "reentry_original_event_time_utc":candidate["reentry_original_event_time_utc"],
            "reentry_parent_event_key":candidate["reentry_parent_event_key"],
            "input_fingerprint_sha256":candidate["wait_parent_match_sha256"]})
    elif not staged:
        receipt("SCANNER_CAPTURE","SEEN",{
            "candidate_origin":candidate.get("entry_origin","SCANNER"),
            "positive_source_name":candidate.get("positive_source_name"),
            "positive_source_event_id":candidate.get("positive_source_event_id")
        })
    positive_source=None
    if candidate.get("entry_origin")=="VERIFIED_POSITIVE_SOURCE_CATALYST":
        name=candidate.get("positive_source_name")
        sources=existing_context or {}
        snap=sources.get(name)
        positive_source=assess_positive_source(
            pair=candidate["pair"],source_name=name,snapshot=snap,
            decision_at_utc=clock(),market_move=sources.get("dynamic_move_radar"))
        if positive_source["status"]==POSITIVE_SOURCE_ELIGIBLE:
            try:
                canonical=make_source_candidate(
                    pair=candidate["pair"],kraken_altname=candidate["altname"],
                    source_name=name,snapshot=snap,decision_at_utc=clock(),
                    market_move=sources.get("dynamic_move_radar"))
                if any(canonical[k]!=candidate.get(k) for k in
                       ("candidate_id","event_time_utc","positive_source_event_id")):
                    raise ValueError("forged catalyst event identity")
            except (ValueError,KeyError,TypeError):
                positive_source={**positive_source,"status":"INVALID_SOURCE_CANDIDATE_IDENTITY"}
        ppass=positive_source["status"]==POSITIVE_SOURCE_ELIGIBLE
        receipt("SOURCE_CATALYST","PASS" if ppass else "SKIP",{
            "positive_source_name":name,
            "positive_source_event_id":candidate.get("positive_source_event_id"),
            "positive_source_status":positive_source["status"],
            "positive_source_reason":positive_source.get("positive_reason"),
            "positive_source_owner":positive_source.get("source_owner"),
            "positive_coin_impact_mechanism":positive_source.get("impact_mechanism"),
            "independent_source_entry":True,
        })
        if not ppass:
            return {"status":"SOURCE_CATALYST_NOT_VERIFIED_NO_MODEL",
                    "source_reason":positive_source["status"],
                    "model_called":False,"paper_only":True}
    elif candidate.get("entry_origin") not in (
            None,"SCANNER","P1_REENTRY_EPISODE","WAIT_RECHECK"):
        receipt("SOURCE_CATALYST","SKIP",
                {"positive_source_status":"UNSUPPORTED_CANDIDATE_ORIGIN"})
        return {"status":"UNSUPPORTED_ORIGIN_NO_MODEL",
                "model_called":False,"paper_only":True}
    try:
        if acquire is None:
            altname=candidate["altname"]
            if not isinstance(altname,str) or not altname.isalnum():
                raise ValueError("verified Kraken altname required")
            coin=(_native_preflight.closed_evidence(candidate,series_id,clock())
                  if _native_preflight is not None else None)
            reused=coin is not None
            if not reused:
                coin=fetch_public_entry_evidence(altname,candidate["pair"])
            quote=evaluate.kraken_ticker(altname)
            quote["pair"]=candidate["pair"];quote["observed_at_utc"]=clock()
            meta=verified_spot_metadata(altname,candidate["pair"],quote,
                **(_native_preflight.original_asset_pairs(candidate,series_id,clock())
                   if _native_preflight is not None else {}))
            # If a new candle closed during fresh quote/metadata retrieval,
            # return to the original full fresh acquisition path.
            if reused and _native_preflight.closed_evidence(candidate,series_id,clock()) is None:
                coin=fetch_public_entry_evidence(altname,candidate["pair"])
                quote=evaluate.kraken_ticker(altname)
                quote["pair"]=candidate["pair"];quote["observed_at_utc"]=clock()
                meta=verified_spot_metadata(altname,candidate["pair"],quote,
                    **(_native_preflight.original_asset_pairs(candidate,series_id,clock())
                       if _native_preflight is not None else {}))
                reused=False
        else:
            coin,quote,meta=acquire(candidate)
        evidence_status=coin.get("status","UNKNOWN")
        frames=coin.get("frames") or {}
        src={"source_status":evidence_status,
             "input_known_at_utc":coin.get("known_at_utc"),
             "ask_eur":quote.get("ask"),"bid_eur":quote.get("bid"),
             "spread_pct":quote.get("spread_pct"),
             "kraken_online_spot_eur":meta.get("status")=="online",
             "source_pair_metadata_status":meta.get("status")}
        if _native_preflight is not None:
            src["source_phase"]="NATIVE_PREFLIGHT_CLOSED_OHLC_REUSED" if reused else "NATIVE_FRESH_CLOSED_OHLC"
        for label,key in (("1m","1"),("5m","5"),("15m","15")):
            v=frames.get(key) or {}
            src["frame_status_"+label]=v.get("status")
            src["frame_closed_end_"+label]=v.get("last_closed_bar_end_utc")
            src["frame_close_"+label+"_eur"]=v.get("closed_close_eur")
            # P4/WAIT consumes the 15m ratio against FOUR prior closed
            # candles. Logging the five-candle version would make a
            # decision impossible to reproduce from its own journal.
            src["frame_volume_ratio_"+label]=v.get(
                "volume_ratio_prior_4" if label=="15m" else "volume_ratio_prior_5")
        src["atr14_15m_eur"]=(frames.get("15") or {}).get("atr14_eur")
        src["structural_low_15m_eur"]=(frames.get("15") or {}).get("recent_8bar_low_eur")
        # No new poll or writer: preserve only two complete pre-signal 15m
        # candles from the original P0 Kraken response, at the true P0 clock.
        # Missing/late source stays absent and cannot silently permit Early5m.
        if not staged or not candidate.get("deferred_recheck"):
            from paper_evaluator.v3_first_pit_presignal_15m_v1 import (
                capture_first_pit_base,
            )
            first_base=capture_first_pit_base(
                candidate,coin,written_at_utc=clock())
            if first_base is not None:
                src["initial_pit_15m_base"]=first_base
        if admit_staged_scanner_one_free_rule or admit_wait_child_free_rule:
            src["market_phase_evidence"]={"economic_horizons":(frames.get("15") or {}).get("economic_horizons",{}),
                "closed_short_returns_pct":(frames.get("1") or {}).get("closed_short_returns_pct",{}),
                "closed_1m_volume_base":(frames.get("1") or {}).get("closed_volume_base"),
                "closed_1m_volume_status":(frames.get("1") or {}).get("volume_ratio_status"),
                "closed_5m_high_eur":(frames.get("5") or {}).get("closed_high_eur"),
                "closed_5m_low_eur":(frames.get("5") or {}).get("closed_low_eur"),
                "closed_15m_volume_ratio_prior_5":(frames.get("15") or {}).get("volume_ratio_prior_5"),
                "observed_at_utc":coin.get("observed_at_utc")}
        receipt("SOURCE_INPUT","PASS" if evidence_status=="COMPLETE" else "UNKNOWN",src)
    except Exception as exc:
        receipt("SOURCE_INPUT","ERROR",
                {"phase_failure_class":type(exc).__name__,
                 "phase_failure_stage":"KRAKEN_COIN_TICKER_ASSETPAIRS"})
        return {"status":"UNKNOWN_SOURCE_INPUT_FAILED","paper_only":True}
    # Refresh the existing RAM/compact ticker context at the actual P4 clock,
    # after any public OHLC and metadata acquisition. No new HTTP calls.
    renewed={}
    if (admit_staged_scanner_one_free_rule or admit_wait_child_free_rule) and _economic_market_context is not None:
        try:
            renewed=_economic_market_context(candidate["pair"]) or {}
            if not isinstance(renewed,dict): renewed={}
        except (OSError,ValueError,TypeError,KeyError,OverflowError,AttributeError):
            renewed={}
    requested_at=clock()
    native_context = (_native_preflight.optional_context(candidate,series_id,requested_at)
                      if _native_preflight is not None else {})
    # Only the existing released native preflight or an immutable WAIT parent
    # may supply this optional P4 hypothesis. Generic model context cannot.
    economic_context = {**native_context, **renewed, **(_economic_context or {})}
    # For WAIT the earlier context was captured before the final metadata
    # read; fresh current source observations win, never account authority.
    economic_context.update({k:v for k,v in renewed.items() if k!="economic_history"})
    source_assisted_entry = economic_context.get("source_assisted_entry")
    if admit_wait_child_free_rule:
        source_assisted_entry=economic_context.get("source_assisted_entry",source_assisted_entry)
        try:
            parent_rows=candidate_receipts(local_receipts,series_id,candidate["reentry_parent_candidate_id"])
            # A staged Scanner has FIRST and FRESHRECHECK review receipts.
            # Reuse the review belonging to the actual parent's P4, never an
            # arbitrary first file in directory order.
            parent_p4=next((r for r in parent_rows if r["phase"]=="P4_VALIDATION"),None)
            review=next((r for r in parent_rows if parent_p4 is not None
                         and r["phase"]=="FULL_REVIEW_ELIGIBILITY"
                         and r["event_key"]==parent_p4["event_key"]),None)
            if review and not source_assisted_entry:
                source_assisted_entry=review["data"].get("market_phase_evidence",{}).get("source_assisted_entry")
        except (ValueError,KeyError,TypeError,OSError):
            pass
    existing_context = {**native_context, **(existing_context or {}), **{k:v for k,v in renewed.items() if k!="economic_history"}}
    context=fuse_existing_sources(existing_context,decision_at_utc=requested_at,
                                  pair=candidate["pair"])
    # The native economic cache already qualifies scoped source snapshots.
    # Record the same availability consumed by P4 instead of re-fusing a
    # dictionary that contains the bridge result only under research_context.
    # This changes the audit projection, not source authority or decisions.
    qualified=economic_context.get("research_context",{})
    if isinstance(qualified,dict) and isinstance(qualified.get("sources"),dict):
        context["sources"].update({name:row for name,row in qualified["sources"].items()
            if name in context["sources"] and isinstance(row,dict)
            and name in ("macro_h5","news_sentiment","smart_money_h10","polymarket_h11",
                         "derivatives_h2","onchain_h8","onchain_tvl_context","market_phase_radar")})
    decision_candidate=candidate
    if reentry:
        # The OLD scanner candidate is an identity for the P1 research
        # contract, NOT a newly timestamped scanner BUY. The actual child
        # signal/fill clocks are separately journalled.
        decision_candidate=reentry_original_candidate
        try:
            from paper_evaluator.v3_entry_handoff_probe import utc
            now_at=utc(requested_at)
            signal_at=utc(stamp)
            if not 0<=(now_at-signal_at).total_seconds()<=120:
                raise ValueError("expired new P1 episode after source acquisition")
            if utc(coin["frames"]["15"]["last_closed_bar_end_utc"])!=utc(
                    candidate["reentry_closed_15m_end_utc"]):
                raise ValueError("P1 base closed at a different timestamp")
            bars=witnessed_15m_from_existing_1m_path(
                reentry_captured_1m,pair=candidate["pair"],
                observed_at_utc=requested_at)
            eligibility=propose_second_leg_review(
                decision_candidate,{"setup_lane":"EXTENDED","decision":"REJECT"},
                coin,quote,bars,decision_at_utc=requested_at)
            if eligibility.get("status")!=(
                    "SECOND_LEG_STRUCTURE_SUPPORTS_NEW_FULL_REVIEW_ONLY"):
                raise ValueError("no current independently confirmed P1 review")
        except (KeyError,ValueError,TypeError,OverflowError):
            receipt("FULL_REVIEW_ELIGIBILITY","UNKNOWN",{
                "review_status":"P1_FRESH_SOURCE_OR_IDENTITY_UNVERIFIED",
                "review_family":"EXTENDED_PROSPECTIVE_15M_BASE_SECOND_LEG"})
            return {"status":"P1_NEW_MARKET_SOURCE_NOT_VERIFIED_NO_MODEL",
                    "model_called":False,"orders":False,"real_money_actions":False}
    else:
        eligibility=propose_initial_full_review(candidate,coin,quote,meta,
                                                 decision_at_utc=requested_at)
    if positive_source and positive_source["status"]==POSITIVE_SOURCE_ELIGIBLE:
        eligibility["source_catalyst_qualified"]=True
        eligibility["source_catalyst_event_id"]=positive_source["source_event_id"]
    receipt("FULL_REVIEW_ELIGIBILITY",
            "PASS" if eligibility["status"] in (
                ELIGIBLE,"SECOND_LEG_STRUCTURE_SUPPORTS_NEW_FULL_REVIEW_ONLY") else "SKIP",
            {"review_status":eligibility["status"],"review_family":(
                 "SOURCE_CATALYST_INDEPENDENT" if positive_source else
                 "EXTENDED_PROSPECTIVE_15M_BASE_SECOND_LEG" if reentry else
                 "WAIT_FRESH_REVIEW" if admit_wait_child_free_rule else
                 "FIRST_SCANNER_EARLY_REVIEW"),
             "candidate_origin":candidate.get("entry_origin","SCANNER"),
             "positive_source_name":candidate.get("positive_source_name"),
             "positive_source_event_id":candidate.get("positive_source_event_id"),
             "positive_source_status":positive_source["status"] if positive_source else None,
             "positive_source_reason":positive_source.get("positive_reason") if positive_source else None,
             "review_checks":eligibility.get("checks") or {},
             "optional_context_states":{k:v["state"] for k,v in context["sources"].items()},
             "market_phase_evidence":{**context["sources"]["market_phase_radar"],
                  "closed_short_returns_pct":(coin.get("frames",{}).get("1") or {}).get("closed_short_returns_pct"),
                  **({"local_market_crosscheck":context["sources"]["global_market_crosscheck"]}
                     if _native_preflight is not None else {}),
                  **({"source_assisted_entry":source_assisted_entry} if source_assisted_entry else {}),
                  **({"source_acquisition_status":economic_context["source_acquisition_status"]}
                     if isinstance(economic_context.get("source_acquisition_status"),dict) else {})},
             "smart_money_evidence":context["sources"]["smart_money_h10"],
             "polymarket_evidence":context["sources"]["polymarket_h11"],
             "news_sentiment_evidence":context["sources"]["news_sentiment"],
             "source_management_evidence":context["sources"]["source_stewardship"],
             # Four PR251 streams are already included in the existing
             # optional_context_states journal field. No SHA-pinned journal
             # schema changes; source values enter only the P-I-T model prompt.
             "phase_failure_stage":eligibility.get("validation_stage")})
    if eligibility["status"] not in (
            ELIGIBLE,"SECOND_LEG_STRUCTURE_SUPPORTS_NEW_FULL_REVIEW_ONLY"):
        return {"status":"NO_ELIGIBLE_INITIAL_V3_MODEL_REVIEW",
                "review_status":eligibility["status"],"paper_only":True}
    # Preflight is NON-WRITING except audit receipts, no charge and no model.
    if admit_staged_scanner_one_free_rule or admit_wait_child_free_rule:
        from paper_evaluator.v3_full_entry_decision_candidate_v1 import (
            validate_free_rule_based_entry,p4_comparison_witness)
        validated = validate_free_rule_based_entry(
            eligibility, decision_candidate, coin, quote, meta,
            decision_at_utc=requested_at, slippage_pct_each_side=0.08,
            source_assisted_entry=source_assisted_entry,
            economic_context=economic_context)
        wait_comparison_gate=None
        if admit_wait_child_free_rule:
            from paper_evaluator.v3_paper_wait_observer_v1 import verify_wait_child
            _,matched_at,deadline=verify_wait_child(journal=local_receipts,series_id=series_id,child=candidate)
            now=receipt_clock(clock())
            wait_comparison_gate={"matched_at_utc":matched_at.isoformat(),"deadline_utc":deadline.isoformat(),
                "checked_at_utc":now.isoformat()}
            if not matched_at<=now<deadline or (now-matched_at).total_seconds()>120:
                validated={**validated,"decision":"REJECT","status":"WAIT_FRESH_REVIEW_EXPIRED",
                           "reason_codes":["WAIT_FRESH_REVIEW_EXPIRED"]}
        # This explicit no-paid branch is confined to the original native
        # lock + active Cloud release owner. It cannot mint a fill on source
        # errors, or create a new model budget reservation.
        receipt("MODEL_REQUEST","SKIP",{
            "source_status":"FREE_RULE_V3_P4_NO_MODEL",
            "model_http_attempts_reserved":0,
            "input_known_at_utc":coin.get("known_at_utc")})
        receipt("P4_VALIDATION",
            validated["decision"] if validated["decision"] in
            ("BUY_SCOUT","WAIT","REJECT") else "UNKNOWN",{
            "p4_status":validated["status"],
            "p4_decision":validated["decision"],
            "p4_completed_at_utc":clock(),
            "rule_based_primary":True,
            "model_http_requests":0,
            "p4_reason_codes":(validated.get("reason_codes") or [])[:8],
            "ask_eur":quote["ask"],
            "validated_stop_eur":validated.get("stop_eur"),
            "validated_stage2_eur":validated.get("stage2_trigger_eur"),
            "total_cost_pct":validated.get("total_round_trip_cost_pct"),
            "expected_remaining_move_pct":validated.get("expected_remaining_move_pct"),
            "market_phase_evidence":{**validated.get("economic_evidence",{}),
                "comparison_input":p4_comparison_witness(eligibility,decision_candidate,coin,quote,meta,
                    decision_at_utc=requested_at,source_assisted_entry=source_assisted_entry,
                    economic_context=economic_context,wait_gate=wait_comparison_gate)},
        })
        if validated["decision"]=="WAIT":
            # Derive the only WAIT grammar from the same validated free P4
            # payload, never a model request or string description.
            receipt("WAIT_WATCH","WAIT",{
                "raw_wait_ttl_minutes":validated.get("ttl_minutes"),
                "raw_watch_conditions":validated.get("watch_conditions")})
        if validated["decision"]=="BUY_SCOUT":
            from paper_evaluator.v3_paper_position_protection_v1 import scout_quantity
            amount=validated.get("scout_eur",50.)
            allocation=validated.get("economic_evidence",{}).get("adaptive_allocation")
            receipt("PAPER_FILL","PAPER_FILLED",{
                "paper_entry_ask_eur":validated["execution_ask_eur"],
                "paper_entry_qty":scout_quantity(amount,validated["execution_ask_eur"],adaptive=allocation is not None),
                "paper_entry_fee_eur":round(amount*0.006,6),
                "validated_stop_eur":validated["stop_eur"],
                "validated_stage2_eur":validated["stage2_trigger_eur"],
                "stage2_ttl_minutes":validated["stage2_ttl_minutes"],
                "total_cost_pct":validated["total_round_trip_cost_pct"],
                "source_status":"ASSUMED_VIRTUAL_PAPER_ASK_NOT_REAL_EXCHANGE_FILL",
                "market_phase_evidence":validated.get("economic_evidence",{})})
            for h in (6,24,72):
                receipt(f"FOLLOWUP_{h}H","PENDING",{
                    "followup_source":"KRAKEN_1M_PENDING"})
        return {"status":"V3_FREE_RULE_P4_RECORDED_NO_PAPER_ACTIVATION",
                "p4_status":validated["status"],"p4_decision":validated["decision"],
                "candidate_id":cid,"series_id":series_id,
                "model_http_attempts_reserved":0,"model_called":False,
                "model_http_requests":0,"paper_only":True,
                "orders":False,"real_money_actions":False,
                "has_actual_trade_writer":False}
    if not allow_model:
        # Existing V3 preflight remains non-writing except its original
        # receipts, but now evaluates the cost-free primary/P4 in memory.
        # No Paper fill, CAS, model permit or new journal phase is implied.
        from paper_evaluator.v3_full_entry_decision_candidate_v1 import (
            validate_free_rule_based_entry)
        rule_preview = validate_free_rule_based_entry(
            eligibility, decision_candidate, coin, quote, meta,
            decision_at_utc=requested_at, slippage_pct_each_side=0.08)
        receipt("MODEL_REQUEST","SKIP",{"source_status":"PREFLIGHT_NO_MODEL"})
        return {"status":"V3_PAPER_REAL_KRAKEN_PIT_PREFLIGHT_PASS_MODEL_NOT_CALLED",
                "paper_only":True,"model_called":False,
                "rule_based_primary":True,
                "rule_based_decision":rule_preview.get("decision"),
                "rule_based_p4_status":rule_preview.get("status"),
                "model_http_requests":0,
                "paper_writer_started":False,
                "orders":False,"real_money_actions":False}
    if approval is None or not model_key or len(model_key)<20:
        receipt("MODEL_REQUEST","UNKNOWN",
                {"phase_failure_stage":"NEW_USER_APPROVED_API_BUDGET_OR_KEY_MISSING"})
        return {"status":"MODEL_SPEND_BLOCKED","paper_only":True}
    prompt=build_v3_paper_full_model_prompt(
        candidate=decision_candidate,eligibility=eligibility,entry_evidence=coin,
        ticker=quote,pair_metadata=meta,decision_at_utc=requested_at,
        optional_context={"kind":"V3_PAPER_EXISTING_RESEARCH_CONTEXT_BRIDGE_V1",
                          "raw_snapshots":existing_context or {}})
    # Price bound must be checked BEFORE irreversible one-time API reservation.
    # Input size is an intentionally pessimistic proxy for token upper bound,
    # not a real-time billing estimate; no tools, retries, or batch jobs.
    prompt_bytes=len(prompt.encode("utf-8"))
    if prompt_bytes>MAX_PROMPT_UTF8_BYTES:
        receipt("MODEL_REQUEST","UNKNOWN",{
            "phase_failure_stage":"PROMPT_TOO_LARGE_NO_API_SPEND"})
        return {"status":"MODEL_PROMPT_SIZE_GATE_NO_SPEND","paper_only":True,
                "model_called":False}
    # An original that was fresh BEFORE slow public Kraken input acquisition
    # can expire by the time we are about to reserve a paid model attempt.
    # Recheck the real original event clock at the irreversible spend boundary.
    if staged or reentry:
        age_at_spend=(receipt_clock(clock())-receipt_clock(stamp)).total_seconds()
        maximum_age=120 if reentry else 600
        if not 0<=age_at_spend<=maximum_age:
            receipt("MODEL_REQUEST","UNKNOWN",{
                "phase_failure_stage":"ORIGINAL_EXPIRED_AFTER_KRAKEN_NO_API_SPEND"})
            return {"status":"ORIGINAL_EXPIRED_BEFORE_MODEL_HTTP_NO_SPEND",
                    "paper_only":True,"model_called":False,"orders":False}
    try:
        reservation=reserve_before_http(model_reservations,approval,series_id,cid,
                                        coin["known_at_utc"])
    except (ValueError,FileExistsError,OSError):
        receipt("MODEL_REQUEST","UNKNOWN",
                {"phase_failure_stage":"HTTP_ALREADY_RESERVED_OR_BUDGET_DENIED"})
        return {"status":"MODEL_HTTP_NOT_AUTHORIZED_OR_ALREADY_RESERVED","paper_only":True}
    receipt("MODEL_REQUEST","PASS",{
        "input_fingerprint_sha256":hashlib.sha256(prompt.encode()).hexdigest(),
        "model_http_attempts_reserved":1,
        "model_request_at_utc":clock()})
    try:
        if model_client is None:
            result=evaluate.http_json(
                MODEL_URL,"POST",
                {"Authorization":"Bearer "+model_key,
                 "Content-Type":"application/json",
                 "User-Agent":"v3-paper-prospective-canary/1"},
                json.dumps({
                    "model":APPROVED_MODEL,
                    "input":prompt,
                    "max_output_tokens":MAX_OUTPUT_TOKENS,
                    "reasoning":{"effort":"low"},
                    "text":{"format":{"type":"json_object"}},
                    "store":False,
                }).encode(),70)
            if result.get("status")!="completed":
                raise ValueError("one-shot API response incomplete")
            raw=evaluate.parse_json_text(evaluate.extract_text(result))
            metadata={"response_id":result.get("id"),"model":result.get("model")}
        else:
            raw,metadata=model_client(prompt,model_key)
        returned_at=clock()
        if not isinstance(raw,dict):raise ValueError("model JSON object required")
        receipt("MODEL_RESPONSE","PASS",{
            "model_response_at_utc":returned_at,
            "model_response_id":str(metadata.get("response_id") or "")[:150],
            "model_name":str(metadata.get("model") or "")[:80],
            "raw_model_decision":raw.get("decision"),
            "raw_setup_lane":raw.get("setup_lane"),
            "raw_reason_codes":[str(c)[:90] for c in (raw.get("reason_codes") or [])[:8]],
            "raw_missing_triggers":[str(c)[:90] for c in
                                    (raw.get("missing_triggers") or [])[:8]]
                if isinstance(raw.get("missing_triggers"),list) else [],
            "raw_stop_eur":raw.get("stop_eur"),"raw_stage2_trigger_eur":raw.get("stage2_trigger_eur"),
            "raw_watch_conditions":raw.get("watch_conditions")})
    except Exception as exc:
        receipt("MODEL_ERROR","ERROR",{
            "phase_failure_class":type(exc).__name__,
            "phase_failure_stage":"ONE_MODEL_HTTP_NO_RETRY"})
        return {"status":"MODEL_FAILED_HTTP_ATTEMPT_BUDGET_CONSUMED",
                "paper_only":True,"model_retries":0}
    # Never trust model's own clock, candidate identity or execution authority.
    model=dict(raw,candidate_id=decision_candidate["candidate_id"],
               pair=candidate["pair"],decision_at_utc=returned_at)
    validated=validate_full_entry_decision(
        eligibility,decision_candidate,coin,quote,meta,model,
        decision_at_utc=returned_at,slippage_pct_each_side=0.08)
    receipt("P4_VALIDATION",
        "BUY_SCOUT" if validated["decision"]=="BUY_SCOUT" else
        ("WAIT" if validated["decision"]=="WAIT" else "REJECT" if
         validated["decision"]=="REJECT" else "UNKNOWN"),
        {"p4_status":validated["status"],"p4_decision":validated["decision"],
         "p4_completed_at_utc":clock(),
         "normalized_model_decision":validated["decision"],
         "normalized_reason_codes":[str(c)[:90] for c in
             (validated.get("reason_codes") or [])[:8]],
         "p4_reason_codes":[str(c)[:90] for c in
             (validated.get("reason_codes") or [])[:8]],
         "candidate_origin":candidate.get("entry_origin","SCANNER"),
         "positive_source_name":candidate.get("positive_source_name"),
         "positive_source_event_id":candidate.get("positive_source_event_id"),
         "positive_source_status":positive_source["status"] if positive_source else None,
         "raw_reason_codes":[str(c)[:90] for c in (raw.get("reason_codes") or [])[:8]],
         "ask_eur":quote["ask"],"validated_stop_eur":validated.get("stop_eur"),
         "validated_stage2_eur":validated.get("stage2_trigger_eur"),
         "total_cost_pct":validated.get("total_round_trip_cost_pct")})
    if validated["decision"]=="WAIT":
        receipt("WAIT_WATCH","WAIT",{
            "raw_wait_ttl_minutes":model.get("ttl_minutes"),
            "raw_watch_conditions":model.get("watch_conditions")})
    if validated["decision"]=="BUY_SCOUT":
        receipt("PAPER_FILL","PAPER_FILLED",{
            "paper_entry_ask_eur":validated["execution_ask_eur"],
            "paper_entry_qty":round(50/validated["execution_ask_eur"],10),
            "paper_entry_fee_eur":round(50*0.006,6),
            "validated_stop_eur":validated["stop_eur"],
            "validated_stage2_eur":validated["stage2_trigger_eur"],
            "stage2_ttl_minutes":validated["stage2_ttl_minutes"],
            "total_cost_pct":validated["total_round_trip_cost_pct"],
            "source_status":"ASSUMED_VIRTUAL_PAPER_ASK_NOT_REAL_EXCHANGE_FILL"})
        for h in (6,24,72):
            receipt(f"FOLLOWUP_{h}H","PENDING",{"followup_source":"KRAKEN_1M_PENDING"})
    return {"status":"V3_CANARY_MODEL_P4_RECORDED_NO_PAPER_ACTIVATION",
            "p4_status":validated["status"],"p4_decision":validated["decision"],
            "candidate_id":cid,"series_id":series_id,
            "model_http_attempts_reserved":1,"paper_only":True,
            "model_retries":0,"orders":False,"real_money_actions":False,
            "has_actual_trade_writer":False}

def main()->int:
    p=argparse.ArgumentParser()
    p.add_argument("--candidate",type=Path,required=True)
    p.add_argument("--series",required=True)
    p.add_argument("--journal",type=Path,required=True)
    p.add_argument("--budget-directory",type=Path,required=True)
    p.add_argument("--optional-sources",type=Path)
    p.add_argument("--approved-one-model-call",type=Path)
    p.add_argument("--admit-staged-scanner-no-model",action="store_true")
    p.add_argument("--admit-staged-scanner-one-approved-model",action="store_true")
    p.add_argument("--model-key-file",type=Path)
    a=p.parse_args()
    # The manual CLI may consume ONLY an original, filename-bound V2R4 Scanner
    # handoff. The future H5/H10/H11 positive-source route must first verify
    # its signed owner packet and immutable OWNERAUTH receipt in the single
    # writer. A caller-controlled origin label or optional context JSON does
    # not authenticate a source and must never unlock a paid model call here.
    candidate=read(a.candidate)
    if candidate.get("entry_origin") not in (None,"SCANNER"):
        raise ValueError("V3_CLI_SOURCE_OWNER_AUTH_NOT_PROVEN_NO_MODEL")
    if candidate.get("kind")!="CANONICAL_CANDIDATE_HANDOFF_V1":
        raise ValueError("V3_CLI_ORIGINAL_SCANNER_HANDOFF_REQUIRED")
    evaluate.validate_candidate(candidate,a.candidate)
    sources=read(a.optional_sources) if a.optional_sources else {}
    approval=read(a.approved_one_model_call) if a.approved_one_model_call else None
    key=a.model_key_file.read_text("utf-8").strip() if a.model_key_file else None
    res=one_candidate(candidate=candidate,series_id=a.series,
                      local_receipts=a.journal,model_reservations=a.budget_directory,
                      approval=approval,model_key=key,existing_context=sources,
                      allow_model=bool(a.approved_one_model_call),
                      admit_staged_scanner_no_model=a.admit_staged_scanner_no_model,
                      admit_staged_scanner_one_approved_model=
                          a.admit_staged_scanner_one_approved_model)
    print(json.dumps(res,sort_keys=True))
    return 0 if not res["status"].startswith("MODEL_FAILED") else 1

if __name__=="__main__":
    raise SystemExit(main())
