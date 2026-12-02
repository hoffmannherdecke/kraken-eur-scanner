"""Optional STRICT technical-only release gate for V3 EXPERIMENTAL PAPER.

Paper is where economics are tested; profitability is NOT a prerequisite to
an exploratory Paper trial. But technical/recording/stop and single-writer
correctness ARE prerequisites. No effects, network, orders or strategy changes.
"""
from __future__ import annotations
import argparse
import ast
import hashlib
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
# Repository unit tests import through tools.*, while the canonical project
# state validator runs tools/strategy_successor_gate.py as a direct script.
# Both invocation contexts must consume the SAME original transition guard.
try:
    from tools.paper_series_transition_guard import assess_v3_cutover_recovery
except ModuleNotFoundError as exc:
    if exc.name != "tools":
        raise
    from paper_series_transition_guard import assess_v3_cutover_recovery


# Source inventory for the existing V3 experimental PAPER release gate.
# This is NOT a release packet, runnable successor, signed build or proof.
# It only computes repeatable digests of source bytes already in this repo,
# so a later independently reviewed paper release can identify exact input.
# Never treat these candidate digests as approved runtime fingerprints.
BUNDLE_SOURCE="research/v3/v3-experimental-paper-all-lessons-bundle-20261011.json"
REQUIRED_SOURCE_ANCHORS=frozenset({
    "paper_evaluator/v3_paper_minipc_one_candidate_v1.py",
    "paper_evaluator/v3_experimental_paper_model_prompt_v1.py",
    "paper_evaluator/v3_experimental_paper_initial_review_v1.py",
    "paper_evaluator/v3_experimental_paper_journal_v1.py",
    "paper_evaluator/v3_experimental_paper_family_router_v1.py",
    "tools/v3_experimental_paper_technical_gate.py",
})
SOURCE_PATTERN=re.compile(
    r"(?:paper_evaluator|tools)/(?:[a-z0-9][a-z0-9_-]*/)*[a-z0-9][a-z0-9_-]*\.py\Z"
)


def assess_v3_experimental_source_inventory(root:Path)->dict[str,Any]:
    """Pure local read-only V3 source identity: never a live release ACK.

    Dynamic module references come from the existing source of truth bundle.
    Includes exact source bytes and errors on missing, unsafe or drifting files.
    No file writes, network, API, model, task, process, DB or activation.
    """
    errors:list[str]=[]
    paths:list[str]=[]
    file_hashes:list[list[str]]=[]
    strategy_hash=None
    inventory_hash=None
    revision=None
    outstanding_live_gates=[]
    try:
        root=root.resolve(strict=True)
        bundle=root/BUNDLE_SOURCE
        if (bundle.is_symlink() or not bundle.is_file()
                or not bundle.resolve(strict=True).is_relative_to(root)):
            raise ValueError("bundle outside source root")
        raw=bundle.read_bytes()
        if len(raw)>128*1024:
            raise ValueError("oversize bundle")
        v=json.loads(raw)
        if not isinstance(v,dict):
            raise ValueError("bundle is not an object")
        revision=v.get("strategy_revision")
        strategy_hash=hashlib.sha256(raw).hexdigest()
        state=v.get("current_verified_state")
        if isinstance(state,dict):
            # Read original, explicit FALSE fields as outstanding, never infer
            # that a missing or TRUE field is a completed host receipt.
            outstanding_live_gates=sorted(
                key for key,val in state.items()
                if isinstance(key,str) and val is False
            )
        if (v.get("kind")!="V3_EXPERIMENTAL_PAPER_ALL_LESSONS_POLICY_BUNDLE_V1"
                or not isinstance(revision,str)
                or not re.fullmatch(r"V3-[A-Za-z0-9_.-]{8,95}",revision)):
            errors.append("V3_SOURCE_BUNDLE_KIND_OR_REVISION_INVALID")
        if (v.get("status")!="CODE_READY_INACTIVE_RUNTIME_NOT_ACTIVATED"
                or v.get("scope")!="ONLY_EXPERIMENTAL_PAPER_NOT_REAL_MONEY"):
            errors.append("V3_BUNDLE_NOT_INACTIVE_PAPER_ONLY")
        rows=v.get("entry_priority")
        modules=v.get("canonical_modules")
        if (not isinstance(rows,list) or len(rows)<6
                or not isinstance(modules,dict) or len(modules)<7):
            errors.append("V3_SOURCE_REFERENCES_INCOMPLETE")
        else:
            source_refs=set(REQUIRED_SOURCE_ANCHORS)
            for item in modules.values():
                if isinstance(item,str) and item.endswith(".py"):
                    source_refs.add(item)
            for item in rows:
                if not isinstance(item,dict):
                    errors.append("V3_INVALID_ENTRY_POLICY_ROW")
                    continue
                if (not isinstance(item.get("module"),str)
                        or not item["module"].endswith(".py")):
                    errors.append("V3_INVALID_ENTRY_MODULE_REFERENCE")
                if item.get("runtime_enabled") is not False:
                    errors.append("V3_SOURCE_MISTAKENLY_RUNTIME_ENABLED")
                for key in ("module","consumer","candidate_generator","model_prompt"):
                    item_path=item.get(key)
                    if isinstance(item_path,str) and item_path.endswith(".py"):
                        source_refs.add(item_path)
            paths=sorted(source_refs)
            if len(paths)<len(REQUIRED_SOURCE_ANCHORS) or len(paths)>64:
                errors.append("V3_UNEXPECTED_SOURCE_SET_SIZE")
            for rel in paths:
                if len(rel)>180 or not SOURCE_PATTERN.fullmatch(rel):
                    errors.append("V3_UNSAFE_SOURCE_PATH")
                    continue
                path=root/rel
                try:
                    if (path.is_symlink() or not path.is_file()
                            or not path.resolve(strict=True).is_relative_to(root)):
                        raise ValueError("source path unsafe")
                    content=path.read_bytes()
                    if not content or len(content)>512*1024:
                        raise ValueError("empty/oversize source")
                    file_hashes.append([rel,hashlib.sha256(content).hexdigest()])
                except (OSError,ValueError):
                    errors.append("V3_MISSING_OR_UNSAFE_REFERENCED_SOURCE")
            if len(file_hashes)!=len(paths):
                errors.append("V3_SOURCE_HASH_SET_INCOMPLETE")
            if not errors:
                payload=json.dumps({
                    "kind":"V3_EXPERIMENTAL_PAPER_SOURCE_INVENTORY_CANDIDATE_V1",
                    "revision":revision,"strategy_bundle_sha256":strategy_hash,
                    "files":file_hashes,
                },sort_keys=True,separators=(",",":"),ensure_ascii=True).encode("utf-8")
                inventory_hash=hashlib.sha256(payload).hexdigest()
    except (OSError,ValueError,TypeError,UnicodeError,json.JSONDecodeError):
        errors.append("V3_SOURCE_BUNDLE_UNAVAILABLE_OR_INVALID")
    # Physical release requirements are ALWAYS separate from these digests.
    return {
        "kind":"V3_EXPERIMENTAL_PAPER_SOURCE_INVENTORY_READONLY_V1",
        "strategy_revision":revision,
        "source_inventory_complete":not errors and inventory_hash is not None,
        "source_inventory_errors":sorted(set(errors)),
        "source_files_count":len(file_hashes),
        "candidate_source_files":paths,
        "original_bundle_unproven_live_gate_names":outstanding_live_gates,
        "candidate_strategy_bundle_source_sha256":strategy_hash,
        "candidate_source_inventory_sha256":inventory_hash,
        "candidate_digests_not_release_fingerprints":True,
        "full_transitive_dependency_closure_proven":False,
        "physical_runtime_loaded_or_started_here":False,
        "real_model_e2e_authenticated_here":False,
        "model_api_budget_approved_here":False,
        "cloud_successor_cas_or_writer_started_here":False,
        "original_writer_stop_rollback_proven_here":False,
        "paper_release_authorized":False,
        "authentic_technical_e2e_proofs_credited":0,
    }


# The existing experimental V3 source-inventory owner also serves the
# original native Windows One-Shot staging acceptance. This is a STATIC
# local-import graph: it does not import/execute candidate code or verify
# the physically loaded module bytes. Never use it as a seventh release gate.
V3_NATIVE_SOURCE_IMPORT_ROOTS=(
    "paper_evaluator/v3_paper_minipc_native_launcher_v1.py",
    "paper_evaluator/v3_paper_minipc_selective_tick_v1.py",
    "paper_evaluator/v3_paper_cloud_receipt_sync_v1.py",
    "tools/v3_experimental_paper_technical_gate.py",
)


def assess_v3_native_source_import_closure(root:Path)->dict[str,Any]:
    """Bounded source-only transitive LOCAL imports for maintenance staging.

    Keeps the existing source manifest authoritative; follows static Python
    imports into this very checkout. Third-party imports and dynamic module
    loading are reported separately, not falsely declared validated.
    """
    errors:list[str]=[]
    dynamic:list[str]=[]
    external:set[str]=set()
    manifest:list[list[str]]=[]
    closure_hash=None
    try:
        if root.is_symlink():
            raise ValueError("source checkout is symlink")
        root=root.resolve(strict=True)
        if not root.is_dir():
            raise ValueError("source checkout missing")
        direct=assess_v3_experimental_source_inventory(root)
        if not direct["source_inventory_complete"]:
            raise ValueError("existing bundle source inventory incomplete")
        seeds=set(direct["candidate_source_files"])|set(V3_NATIVE_SOURCE_IMPORT_ROOTS)
        pending=sorted(seeds)
        seen:set[str]=set()
        while pending:
            rel=pending.pop(0)
            if rel in seen:
                continue
            # Different existing code paths can import a top-level source
            # module or a known package; never accept absolute/dotdot paths.
            if (len(seen)>=512 or len(rel)>180
                    or rel.startswith("/") or "\\" in rel
                    or ".." in Path(rel).parts
                    or not re.fullmatch(r"[a-zA-Z_][a-zA-Z0-9_./-]*\.py",rel)):
                raise ValueError("invalid/bounded transitive source path")
            target=root/rel
            if (target.is_symlink() or target.parent.is_symlink()
                    or not target.is_file()
                    or not target.resolve(strict=True).is_relative_to(root)):
                raise ValueError("missing or unsafe transitive source: "+rel)
            content=target.read_bytes()
            if not content or len(content)>512*1024:
                raise ValueError("oversize or empty transitive source: "+rel)
            parsed=ast.parse(content,filename=rel)
            seen.add(rel)
            manifest.append([rel,hashlib.sha256(content).hexdigest()])
            pkg=rel[:-3].split("/")[:-1]
            for node in ast.walk(parsed):
                modnames:list[str]=[]
                if isinstance(node,ast.Import):
                    modnames=[alias.name for alias in node.names]
                elif isinstance(node,ast.ImportFrom):
                    if node.level:
                        if node.level>len(pkg):
                            raise ValueError("transitive relative import outside package")
                        base=pkg[:len(pkg)-node.level+1]
                        mod=".".join(base+([node.module] if node.module else []))
                    else:
                        mod=node.module or ""
                    if mod:
                        modnames.append(mod)
                    for alias in node.names:
                        if alias.name!="*":
                            modnames.append(mod+"."+alias.name if mod else alias.name)
                elif isinstance(node,ast.Call):
                    call=node.func
                    if (isinstance(call,ast.Name) and call.id=="__import__"
                            or isinstance(call,ast.Attribute) and
                            call.attr=="import_module" and
                            isinstance(call.value,ast.Name) and
                            call.value.id=="importlib"):
                        dynamic.append(rel)
                for dotted in modnames:
                    prefix=dotted.split(".")[0]
                    relname=dotted.replace(".","/")
                    match=None
                    candidates=[relname+".py",relname+"/__init__.py"]
                    # Direct-script fallback imports in the existing tools/
                    # and paper_evaluator/ package must not become fictional
                    # third-party pip dependencies. The runtime uses these
                    # siblings only when the package import is unavailable.
                    if "." not in dotted and pkg and pkg[0] in (
                            "tools","paper_evaluator"):
                        sibling="/".join(pkg+[dotted])
                        candidates.extend((sibling+".py",
                                           sibling+"/__init__.py"))
                    for candidate in candidates:
                        if (root/candidate).is_file() or (root/candidate).is_symlink():
                            match=candidate
                            break
                    if match:
                        if match not in seen and match not in pending:
                            pending.append(match)
                    elif isinstance(node,ast.ImportFrom) and mod and dotted!=mod:
                        # 'from module import symbol' does NOT create an
                        # import of module.symbol. Only actual local
                        # submodules discovered above are traversed; the
                        # already processed parent import is authoritative.
                        # This also applies to direct-script fallback local
                        # modules where the symbol path has no root prefix.
                        continue
                    elif (root/prefix).is_dir() or (root/(prefix+".py")).is_file():
                        # Only an explicit unresolved local Import can prove
                        # a broken module path; symbols cannot be inferred.
                        if isinstance(node,ast.Import):
                            errors.append("UNRESOLVED_LOCAL_MODULE:"+dotted)
                    else:
                        external.add(prefix)
            pending.sort()
        payload=json.dumps(
            {"kind":"V3_NATIVE_SOURCE_STATIC_IMPORT_CLOSURE_CANDIDATE_V1",
             "files":sorted(manifest)},sort_keys=True,separators=(",",":"),
            ensure_ascii=True).encode("utf-8")
        closure_hash=hashlib.sha256(payload).hexdigest()
    except (OSError,ValueError,SyntaxError,TypeError,UnicodeError) as exc:
        errors.append("V3_NATIVE_SOURCE_IMPORT_CLOSURE_INCOMPLETE:"+type(exc).__name__)
    return {
        "kind":"V3_NATIVE_SOURCE_IMPORT_CLOSURE_READONLY_V1",
        "static_local_import_closure_complete":not errors and closure_hash is not None,
        "errors":sorted(set(errors)),
        "candidate_transitive_files":sorted(manifest),
        "candidate_transitive_file_count":len(manifest),
        "candidate_transitive_source_sha256":closure_hash,
        "third_party_or_stdlib_import_prefixes":sorted(external),
        # Static names only; no pip execution or version/installation claim.
        "stdlib_import_prefixes":sorted(external.intersection(
            sys.stdlib_module_names)),
        "external_import_prefixes_requiring_host_review":sorted(
            external.difference(sys.stdlib_module_names)),
        "dynamic_import_source_paths_review_required":sorted(set(dynamic)),
        "dynamic_imports_and_external_package_versions_proven":False,
        "actual_loaded_python_bytecode_independently_verified":False,
        "source_digests_not_final_release_pins":True,
        "physical_mini_pc_or_cloud_release_proven":False,
        "paper_release_authorized":False,
        "real_money_actions":False,
    }


FREE_RULE_ROUTE="FREE_RULE_P4"
PROOFS=frozenset({
    "V3_REAL_MODEL_COIN_PIT_P4_INPUT_E2E",
    "V3_FAIL_CLOSED_STOP_STAGE2_FEE_WAIT_CONTRACT",
    "V3_JOURNAL_REASONS_ERRORS_6H24H_FOLLOWUP_CENSURE",
    "V3_SINGLE_WRITER_FENCE_CLOUD_CAS_DRYRUN",
    "V3_MINIPC_SUPERVISOR_STOP_START_ROLLBACK",
    "V3_GITHUB_WORK_ALERT_DYNAMIC_SERIES_ROUTING",
})
SHA=re.compile(r"[0-9a-f]{64}\Z")

# Actual external evidence cannot be authenticated by a local hash alone.
# This offline schema guard rejects dummy files and forces each approval
# proof to contain original source readbacks that the separate release owner
# must independently compare to Mini-PC/Cloud/GitHub/Work.
PROOF_ORIGINS={
    "V3_REAL_MODEL_COIN_PIT_P4_INPUT_E2E":
        frozenset({"MINIPC_PHYSICAL","SUPABASE_CLOUD","SUPABASE_SANDBOX"}),
    "V3_FAIL_CLOSED_STOP_STAGE2_FEE_WAIT_CONTRACT":frozenset({"MINIPC_PHYSICAL"}),
    "V3_JOURNAL_REASONS_ERRORS_6H24H_FOLLOWUP_CENSURE":
        frozenset({"MINIPC_PHYSICAL","SUPABASE_CLOUD"}),
    "V3_SINGLE_WRITER_FENCE_CLOUD_CAS_DRYRUN":
        frozenset({"MINIPC_PHYSICAL","SUPABASE_CLOUD"}),
    "V3_MINIPC_SUPERVISOR_STOP_START_ROLLBACK":
        frozenset({"MINIPC_PHYSICAL"}),
    "V3_GITHUB_WORK_ALERT_DYNAMIC_SERIES_ROUTING":
        frozenset({"GITHUB","WORK"}),
}
# The already independently verified real-model receipts live in production.
# The OFFLINE synthetic writer cases live only in the revoked/paused test DB.
# Never combine these origins into a fictional single-project Cloud record.
PRODUCTION_ORIGINAL_PROJECT="nlgzjmqgwueojlyqmoru"
ISOLATED_SYNTHETIC_PROJECT="zxyhunwpviafyxyqysne"
ISOLATED_ORIGINAL_16_SHA="a5f9660f96fd714447566607539d1a05ce700fdab0a779cc457b746dc7dd25d1"
PROOF_KIND="V3_PAPER_TECHNICAL_E2E_READBACK_V1"
ORIGINAL_ID=re.compile(r"[A-Za-z0-9_.:/-]{8,160}\Z")


def reconcile_v3_cloud_canary_model_p4_rows(
        rows:list[dict[str,Any]],*,series_id:str,candidate_id:str,
        event_key:str)->dict[str,Any]:
    """Validate a bounded production Cloud *source chronology*, never release.

    Caller independently obtains read-only Supabase original rows; jsonb alone
    cannot reproduce the sender's original byte SHA256. Do NOT claim the row
    digests prove physical host/PID, genuine API billing, or Cloud CAS. The
    actual Cloud received_at sequence is NOT source event time order.
    """
    roles=("SOURCE_INPUT","FULL_REVIEW_ELIGIBILITY",
           "MODEL_REQUEST","MODEL_RESPONSE","P4_VALIDATION")
    if (not isinstance(rows,list) or len(rows)>100 or
            not isinstance(series_id,str)
            or not re.fullmatch(r"PAPER-V3-[A-Za-z0-9-]{8,96}",series_id)
            or not isinstance(candidate_id,str)
            or ORIGINAL_ID.fullmatch(candidate_id) is None
            or not isinstance(event_key,str)
            or not re.fullmatch(r"[A-Z][A-Z0-9_]{1,63}",event_key)):
        raise ValueError("invalid bounded V3 Cloud original input")
    selected={}
    for row in rows:
        if not isinstance(row,dict):
            raise ValueError("Cloud original row not a dictionary")
        if (row.get("series_id")!=series_id or
                row.get("candidate_id")!=candidate_id):
            continue
        payload=row.get("payload")
        if not isinstance(payload,dict):
            raise ValueError("Cloud original payload missing")
        if payload.get("event_key")!=event_key:
            continue
        phase=row.get("phase")
        if phase not in roles:
            continue
        if phase in selected:
            raise ValueError("duplicate V3 original episode phase")
        if (row.get("result") not in
                ({"WAIT","REJECT","UNKNOWN","BUY_SCOUT"} if
                 phase=="P4_VALIDATION" else {"PASS"})
                or payload.get("phase")!=phase
                or payload.get("series_id")!=series_id
                or payload.get("candidate_id")!=candidate_id
                or payload.get("pair")!=row.get("pair")
                or payload.get("result")!=row.get("result")
                or payload.get("orders") is not False
                or payload.get("real_money_actions") is not False
                or not isinstance(row.get("event_id"),str)
                or SHA.fullmatch(row["event_id"]) is None
                or not isinstance(row.get("content_sha256"),str)
                or SHA.fullmatch(row["content_sha256"]) is None):
            raise ValueError("V3 source episode result or identity mismatch")
        expected_event_id=hashlib.sha256(
            "|".join((series_id,candidate_id,phase,event_key)).encode()
        ).hexdigest()
        if row["event_id"]!=expected_event_id:
            raise ValueError("V3 Cloud event ID not canonical")
        try:
            recorded=datetime.fromisoformat(str(row["source_known_at"]).replace(
                "Z","+00:00"))
            claimed=datetime.fromisoformat(
                payload["known_at_utc"].replace("Z","+00:00"))
            received=datetime.fromisoformat(str(row["received_at"]).replace(
                "Z","+00:00"))
            if (recorded.utcoffset() is None or
                    claimed.utcoffset() is None or
                    received.utcoffset() is None or
                    recorded!=claimed or
                    (received-recorded).total_seconds() < -5):
                raise ValueError("source time versus Cloud time invalid")
        except (ValueError,KeyError,TypeError,AttributeError,OverflowError) as exc:
            raise ValueError("invalid V3 original source known-at timestamp") from exc
        selected[phase]=(row,recorded)
    if set(selected)!=set(roles):
        raise ValueError("incomplete original model/P4 Cloud sequence")
    if not all(selected[a][1] <= selected[b][1]
               for a,b in zip(roles,roles[1:])):
        raise ValueError("original model/P4 source chronology reversed")
    pairs={selected[p][0].get("pair") for p in roles}
    if len(pairs)!=1 or not isinstance(next(iter(pairs)),str):
        raise ValueError("V3 original pair mismatch")
    # These are Cloud-origin fields already present in the two original
    # ZRO/TIA canary episodes. Their presence and cross-field consistency
    # strengthen source chronology review, but do NOT authenticate actual
    # paid HTTP, physical host bytes, or an original P4 writer process.
    request=selected["MODEL_REQUEST"][0]["payload"].get("data")
    if (not isinstance(request,dict)
            or type(request.get("model_http_attempts_reserved")) is not int
            or request["model_http_attempts_reserved"]!=1
            or not isinstance(request.get("input_fingerprint_sha256"),str)
            or SHA.fullmatch(request["input_fingerprint_sha256"]) is None):
        raise ValueError("V3 original model request reservation or input identity missing")
    p4_row=selected["P4_VALIDATION"][0]["payload"]
    p4_data=p4_row.get("data")
    if (not isinstance(p4_data,dict)
            or p4_data.get("p4_decision")!=p4_row.get("result")
            or not isinstance(p4_data.get("p4_status"),str)
            or not p4_data["p4_status"].strip()):
        raise ValueError("V3 original P4 decision contradicts Cloud result")
    response=selected["MODEL_RESPONSE"][0]["payload"].get("data")
    if (not isinstance(response,dict) or
            not isinstance(response.get("model_response_id"),str) or
            not 8<=len(response["model_response_id"])<=150 or
            not isinstance(response.get("model_name"),str) or
            not response["model_name"]):
        raise ValueError("original model response identifier absent")
    return {
        "kind":"V3_CLOUD_MODEL_P4_ORIGINAL_CHRONOLOGY_READONLY_V1",
        "status":"CLOUD_SOURCE_SEQUENCE_ONLY_NO_PHYSICAL_OR_RELEASE_PROOF",
        "series_id":series_id,"candidate_id":candidate_id,
        "event_key":event_key,"pair":next(iter(pairs)),
        "p4_decision":selected["P4_VALIDATION"][0]["result"],
        "model_response_id":response["model_response_id"],
        "source_known_at_by_phase":{
            p:selected[p][1].isoformat() for p in roles
        },
        "cloud_event_ids_by_phase":{
            p:selected[p][0]["event_id"] for p in roles
        },
        "cloud_reported_content_sha256_by_phase":{
            p:selected[p][0]["content_sha256"] for p in roles
        },
        "cloud_content_bytes_independently_verified":False,
        "independent_host_model_http_verified":False,
        "single_writer_physical_pid_verified":False,
        "cloud_cas_authorized":False,"paper_release_authorized":False,
        "technical_release_proofs_credited":0,
    }


CONTROLLED_BUY_INPUT = "CONTROLLED_TECHNICAL_BUY_V1"
REAL_SCANNER_INPUT = "ORIGINAL_SCANNER_PIT_V1"


def _free_rule_input_origin_error(case:dict[str,Any])->str|None:
    from paper_evaluator.v3_paper_minipc_one_candidate_v1 import (
        CONTROLLED_BUY_CANDIDATE_ID, ISOLATED_FREE_RULE_SERIES,
    )

    origin=case.get("input_origin")
    controlled=case.get("candidate_id")==CONTROLLED_BUY_CANDIDATE_ID
    if controlled:
        if (origin!=CONTROLLED_BUY_INPUT or case.get("case")!="POSITIVE_BUY_SCOUT"
                or not ISOLATED_FREE_RULE_SERIES.fullmatch(str(case.get("series_id","")))):
            return "controlled BUY fixture identity and isolated provenance required"
    elif origin not in (None, REAL_SCANNER_INPUT):
        return "controlled BUY provenance cannot label another input"
    return None


def _free_rule_receipt_error(case:dict[str,Any])->str|None:
    error=_free_rule_input_origin_error(case)
    if error:
        return error
    pit=case.get("original_pit_sha256")
    request=case.get("rule_request")
    p4=case.get("rule_p4")
    if (not isinstance(pit,str) or not SHA.fullmatch(pit)
            or not isinstance(request,dict) or not isinstance(p4,dict)):
        return "original rule request, PIT and P4 receipts required"
    for row,phase,result,digest in (
            (request,"MODEL_REQUEST","SKIP","rule_request_sha256"),
            (p4,"P4_VALIDATION",case["p4_decision"],"p4_record_sha256")):
        if (row.get("kind")!="V3_EXPERIMENTAL_PAPER_CANDIDATE_EVENT_V1"
                or row.get("phase")!=phase or row.get("result")!=result
                or row.get("series_id")!=case["series_id"]
                or row.get("candidate_id")!=case["candidate_id"]
                or row.get("orders") is not False or row.get("real_money_actions") is not False
                or not isinstance(row.get("data"),dict)):
            return "rule receipt identity or phase mismatch"
        try:
            wire=(json.dumps(row,sort_keys=True,separators=(",",":"),allow_nan=False)+"\n").encode("utf-8")
        except (ValueError,UnicodeError):
            return "invalid canonical rule receipt"
        if hashlib.sha256(wire).hexdigest()!=case.get(digest):
            return "canonical rule receipt digest mismatch"
    request_data=request["data"]
    p4_data=p4["data"]
    if (request_data.get("source_status")!="FREE_RULE_V3_P4_NO_MODEL"
            or type(request_data.get("model_http_attempts_reserved")) is not int
            or request_data["model_http_attempts_reserved"]!=0
            or p4_data.get("rule_based_primary") is not True
            or type(p4_data.get("model_http_requests")) is not int
            or p4_data["model_http_requests"]!=0
            or p4_data.get("p4_decision")!=case["p4_decision"]
            or any("model_response_id" in row["data"] for row in (request,p4))):
        return "rule proof requires zero provider requests and reservations"
    if any(not request.get(key) or request[key]!=p4.get(key)
           for key in ("pair","revision","event_key","event_time_utc")):
        return "rule request and P4 source episode differ"
    if case["p4_decision"]=="BUY_SCOUT":
        stop,ask,trigger,cost=(p4_data.get(key) for key in
            ("validated_stop_eur","ask_eur","validated_stage2_eur","total_cost_pct"))
        if (p4_data.get("p4_status")!="FULL_BUY_SCOUT_CONTRACT_VALIDATED_OFFLINE_NOT_RELEASE_EVIDENCE"
                or any(type(value) not in (int,float) for value in (stop,ask,trigger,cost))
                or not 0<stop<ask<trigger or cost<1.2):
            return "free-rule BUY lacks validated stop, Stage2 and fees"
    try:
        event,at,done=(datetime.fromisoformat(stamp.replace("Z","+00:00"))
                       for stamp in (request["event_time_utc"],request["known_at_utc"],p4["known_at_utc"]))
        if (any(stamp.tzinfo is None for stamp in (event,at,done)) or not event<=at<=done
                or p4["known_at_utc"]!=case["p4_known_at_utc"]):
            return "rule request and P4 chronology mismatch"
    except (KeyError,ValueError,AttributeError,TypeError,OverflowError):
        return "invalid rule receipt timestamps"
    return None


ISOLATED_CUTOVER_MODE = "V3_PRECAS_INDEPENDENT_ISOLATED_AFTERCARE_V1"
ISOLATED_HOST_CASES = (
    "old_followups_retained_on_original_series_tested",
    "old_followup_owner_running_after_cutover_tested",
)
ISOLATED_CLOUD_CASES = (
    "stale_predecessor_cas_rejected_tested",
    "ambiguous_cloud_outcome_quarantines_both_tested",
    "postcommit_no_predecessor_restart_tested",
    "closed_old_series_followup_update_accepted_tested",
    "closed_old_series_trade_exit_update_accepted_tested",
    "closed_old_series_new_intake_rejected_tested",
)


def _isolated_cutover_error(by_origin, original_digests, successor):
    """Check isolated behavior independently of the fresh production binding."""
    host, cloud = (by_origin[k] for k in ("MINIPC_PHYSICAL", "SUPABASE_CLOUD"))
    isolated_host, sandbox, reviewer = (
        by_origin[k] for k in ("MINIPC_ISOLATED", "SUPABASE_SANDBOX", "WORK")
    )
    if (cloud.get("project_ref") != PRODUCTION_ORIGINAL_PROJECT
            or isolated_host.get("computer_name") != "MINI-PC"
            or sandbox.get("project_ref") != ISOLATED_SYNTHETIC_PROJECT
            or sandbox.get("independent_original_receipt_query") is not True
            or reviewer.get("independent_original_receipts_verified") is not True):
        return "independent isolated and production project provenance missing"
    run_id = isolated_host.get("isolated_run_id")
    if (not isinstance(run_id, str) or not re.fullmatch(r"ISOLATED-[a-f0-9]{32}", run_id)
            or any(r.get("isolated_run_id") != run_id for r in (sandbox, reviewer))
            or reviewer.get("verified_receipt_sha256") != {
                k: original_digests[k] for k in ("MINIPC_ISOLATED", "SUPABASE_SANDBOX")
            }):
        return "independent isolated receipt binding differs"
    for record, fields in ((isolated_host, ISOLATED_HOST_CASES),
                           (sandbox, ISOLATED_CLOUD_CASES)):
        if (record.get("executed_end_to_end") is not True
                or record.get("production_mutated") is not False
                or record.get("real_money_actions") is not False
                or any(record.get(k) is not True for k in fields)):
            return "isolated execution or required case not witnessed"
    for key, production in (("old_sender_sha256", host),
                            ("installed_cas_body_sha256", cloud),
                            ("installed_relay_sha256", cloud)):
        digest = production.get(key)
        if (not isinstance(digest, str) or not SHA.fullmatch(digest)
                or any(r.get(key) != digest for r in (isolated_host, sandbox))):
            return "isolated execution artifact differs from production"
    try:
        issued = datetime.strptime(successor[9:], "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
        host_at, cloud_at, isolated_at, sandbox_at, reviewer_at = (
            datetime.fromisoformat(row["observed_at_utc"].replace("Z", "+00:00"))
            for row in (host, cloud, isolated_host, sandbox, reviewer)
        )
        if (not all(0 <= (at - issued).total_seconds() < 600 for at in (host_at, cloud_at))
                or abs((host_at - cloud_at).total_seconds()) > 90
                or not max(isolated_at, sandbox_at) <= reviewer_at <= issued):
            return "isolated review must precede a fresh paired production observation"
    except (ValueError, OverflowError):
        return "invalid isolated cutover chronology"
    return None


def _evidence_content_error(
        name:str,data:bytes,*,expected_code_sha:object,
        expected_strategy_sha:object,free_rule:bool=False)->str|None:
    """Schema/integrity only. Independent live provenance remains mandatory."""
    if len(data)>65536:
        return name+" oversized original E2E proof"
    try:
        proof=json.loads(data)
    except (ValueError,UnicodeError):
        return name+" E2E proof is not JSON"
    if (not isinstance(proof,dict) or proof.get("kind")!=PROOF_KIND
            or proof.get("proof_id")!=name or proof.get("fixture_only") is True
            or proof.get("real_e2e_fixture_only") is True):
        return name+" not a proof-specific real readback envelope"
    sources=proof.get("source_originals")
    required=PROOF_ORIGINS[name]
    if not isinstance(sources,list) or not 1<=len(sources)<=12:
        return name+" original external readbacks absent"
    wait_replay = (name == "V3_JOURNAL_REASONS_ERRORS_6H24H_FOLLOWUP_CENSURE"
                   and free_rule and proof.get("wait_witness_mode") == "V3_PRECAS_ORIGINAL_WAIT_CENSOR_V1")
    if wait_replay:
        required = required | {"SUPABASE_SANDBOX"}
    isolated_cutover = (
        name == "V3_SINGLE_WRITER_FENCE_CLOUD_CAS_DRYRUN"
        and free_rule and proof.get("cutover_witness_mode") == ISOLATED_CUTOVER_MODE
    )
    if "cutover_witness_mode" in proof and not isolated_cutover:
        return name + " unsupported isolated cutover proof scope"
    if isolated_cutover:
        required = required | {"MINIPC_ISOLATED", "SUPABASE_SANDBOX", "WORK"}
    allowed_origins = required if isolated_cutover else {
        "MINIPC_PHYSICAL", "SUPABASE_CLOUD", "SUPABASE_SANDBOX", "GITHUB", "WORK", "SLACK",
    }
    present=set()
    by_origin={}
    original_digests={}
    for item in sources:
        if not isinstance(item,dict):
            return name+" original readback record invalid"
        origin,identity,payload,digest=(item.get(x) for x in
            ("origin","original_id","original_record","original_sha256"))
        if not isinstance(origin, str) or origin not in allowed_origins:
            return name+" unrecognized independent proof source"
        if origin=="SUPABASE_SANDBOX" and name!="V3_REAL_MODEL_COIN_PIT_P4_INPUT_E2E" and not (wait_replay or isolated_cutover):
            return name+" sandbox receipt not a required source for this proof"
        if not isinstance(identity,str) or not ORIGINAL_ID.fullmatch(identity):
            return name+" missing original external receipt ID"
        if not isinstance(digest,str) or not SHA.fullmatch(digest):
            return name+" invalid original readback checksum"
        if not isinstance(payload,dict) or len(payload)<3:
            return name+" empty or implausible external original record"
        if (payload.get("fixture_only") is True
                or payload.get("real_e2e_fixture_only") is True
                or payload.get("source_id")!=identity):
            return name+" test fixture or mismatched original readback"
        stamp=payload.get("observed_at_utc")
        try:
            seen=datetime.fromisoformat(stamp.replace("Z","+00:00"))
            if seen.tzinfo is None or seen.utcoffset() is None:
                raise ValueError("timestamp missing timezone")
            original=json.dumps(payload,sort_keys=True,separators=(",",":"),
                                allow_nan=False).encode("utf-8")
        except (AttributeError,ValueError,TypeError,UnicodeError,OverflowError):
            return name+" original readback timestamp/content invalid"
        if hashlib.sha256(original).hexdigest()!=digest:
            return name+" original readback content SHA mismatch"
        present.add(origin)
        if origin in by_origin:
            return name+" duplicated external readback source role"
        by_origin[origin]=payload
        original_digests[origin]=digest
    if not required.issubset(present):
        return name+" missing required independent Mini-PC/Cloud/Work source role"
    # Technical proof #1 must NOT be a generic "the model and writer work"
    # claim. A real one-shot response MAY be WAIT/REJECT; the TWO physically
    # executed positive/negative Paper writer dry-runs may use *offline* model
    # stubs, but their actual host receipts must be independently inspected.
    # Never demand a profitable natural BUY before experimental Paper start.
    if name=="V3_REAL_MODEL_COIN_PIT_P4_INPUT_E2E":
        host=by_origin["MINIPC_PHYSICAL"]
        cases=host.get("native_paper_writer_dryrun_cases")
        if not isinstance(cases,list) or len(cases)!=2:
            return name+" both Paper writer paths missing"
        if free_rule:
            if (host.get("original_model_p4_readback") is not None
                    or host.get("code_fingerprint_sha256")!=expected_code_sha
                    or host.get("strategy_fingerprint_sha256")!=expected_strategy_sha):
                return name+" free-rule original release pins or route mismatch"
        else:
            original=host.get("original_model_p4_readback")
            cases=host.get("native_paper_writer_dryrun_cases")
            if (not isinstance(original,dict) or
                    not isinstance(cases,list) or len(cases)!=2):
                return name+" original paid-model and both Paper writer paths missing"
            if (original.get("model_http_attempts_reserved")!=1
                    or original.get("model_http_retries")!=0
                    or original.get("p4_decision") not in
                        ("BUY_SCOUT","WAIT","REJECT","UNKNOWN")
                    or original.get("source_pit_complete") is not True
                    or original.get("no_real_orders") is not True
                    or not isinstance(original.get("model_response_id"),str)
                    or not 8<=len(original["model_response_id"])<=150
                    or not isinstance(original.get("original_pit_sha256"),str)
                    or not SHA.fullmatch(original["original_pit_sha256"])
                    or not isinstance(original.get("original_p4_receipt_sha256"),str)
                    or not SHA.fullmatch(original["original_p4_receipt_sha256"])):
                return name+" actual one-shot model/PIT/P4 original not complete"
            # The production real-model/P4 pair must identify ONE original
            # candidate, review episode and source event, not merely two plausible
            # hashes. TIA's original Supabase receipts demonstrated that upload
            # received_at may arrive out of order; use source known_at timestamps.
            model_series=original.get("original_series_id")
            model_candidate=original.get("original_candidate_id")
            model_episode=original.get("original_event_key")
            model_known=original.get("model_response_known_at_utc")
            p4_known=original.get("p4_known_at_utc")
            if (not isinstance(model_series,str)
                    or not re.fullmatch(r"PAPER-V3-[A-Za-z0-9-]{8,96}",model_series)
                    or not isinstance(model_candidate,str)
                    or not ORIGINAL_ID.fullmatch(model_candidate)
                    or not isinstance(model_episode,str)
                    or not re.fullmatch(r"[A-Z][A-Z0-9_]{1,63}",model_episode)):
                return name+" original model/P4 series candidate or event episode missing"
            try:
                model_at=datetime.fromisoformat(model_known.replace("Z","+00:00"))
                p4_at=datetime.fromisoformat(p4_known.replace("Z","+00:00"))
                if (model_at.tzinfo is None or p4_at.tzinfo is None
                        or model_at.utcoffset() is None or p4_at.utcoffset() is None
                        or p4_at<model_at):
                    raise ValueError("not an ordered source chronology")
            except (ValueError,TypeError,AttributeError,OverflowError):
                return name+" original model/P4 source known-at chronology invalid"
            # The physical readback and the independently queried production
            # Cloud original must BOTH be observations made after the actual P4
            # source event. Rehashing a plausible future P4 with an earlier
            # claimed observation timestamp is not an original E2E witness.
            # Ingestion/received_at may arrive out of order; do not use it here.
            try:
                host_observed=datetime.fromisoformat(
                    host["observed_at_utc"].replace("Z","+00:00"))
                cloud_observed=datetime.fromisoformat(
                    by_origin["SUPABASE_CLOUD"]["observed_at_utc"].replace(
                        "Z","+00:00"))
                if (host_observed.tzinfo is None
                        or cloud_observed.tzinfo is None
                        or host_observed.utcoffset() is None
                        or cloud_observed.utcoffset() is None
                        or host_observed<p4_at or cloud_observed<p4_at):
                    raise ValueError("original readback predates P4 source")
            except (KeyError,ValueError,TypeError,AttributeError,OverflowError):
                return name+" model/P4 physical or Cloud original observed before source"
        by_case={x.get("case") if isinstance(x,dict) else None:x for x in cases}
        if (len(by_case)!=2 or set(by_case)!=
                {"POSITIVE_BUY_SCOUT","NEGATIVE_REJECT"}):
            return name+" two distinct positive/negative writer cases required"
        positive=by_case["POSITIVE_BUY_SCOUT"]
        negative=by_case["NEGATIVE_REJECT"]
        if (positive.get("p4_decision")!="BUY_SCOUT"
                or positive.get("paper_fill_result")!="PAPER_FILLED"
                or positive.get("paper_fill_count")!=1
                or positive.get("paper_scout_eur")!=50
                or positive.get("paper_entry_taker_fee_eur")!=0.30
                or negative.get("p4_decision")!="REJECT"
                or negative.get("paper_fill_result")!="NO_PAPER_FILL"
                or negative.get("paper_fill_count")!=0):
            return name+" positive/negative P4 to immutable Paper fill contradiction"
        if (free_rule and positive.get("input_origin")==CONTROLLED_BUY_INPUT
                and negative.get("input_origin")!=REAL_SCANNER_INPUT):
            return name+" controlled BUY requires a real Scanner/PIT REJECT original"
        ids=[]
        for case in cases:
            cid=case.get("candidate_id")
            series=case.get("series_id")
            if (not isinstance(cid,str) or not ORIGINAL_ID.fullmatch(cid)
                    or not isinstance(series,str)
                    or not re.fullmatch(r"PAPER-V3-[A-Za-z0-9-]{8,96}",series)
                    or case.get("execution_kind")!=("PHYSICAL_MINIPC_FREE_RULE" if free_rule else "PHYSICAL_MINIPC_OFFLINE_MODEL_STUB")
                    or case.get("original_native_owner_lock_verified") is not True
                    or case.get("disk_ledger_readback_verified") is not True
                    or case.get("no_real_orders") is not True
                    or case.get("no_provider_model_http_in_dryrun") is not True
                    or case.get("v2r4_runtime_unchanged") is not True
                    or not isinstance(case.get("p4_record_sha256"),str)
                    or not SHA.fullmatch(case["p4_record_sha256"])
                    or not isinstance(case.get("native_journal_record_sha256"),str)
                    or not SHA.fullmatch(case["native_journal_record_sha256"])):
                return name+" original host model/P4/ledger dry-run identity missing"
            if free_rule:
                error=_free_rule_receipt_error(case)
                if error:
                    return name+" "+error
            ids.append((series,cid))
        if len(set(ids))!=2 or ids[0][0]!=ids[1][0]:
            return name+" positive and negative host cases must be separate same-series candidates"
        try:
            p4_time=datetime.fromisoformat(
                positive["p4_known_at_utc"].replace("Z","+00:00"))
            fill_time=datetime.fromisoformat(
                positive["paper_fill_known_at_utc"].replace("Z","+00:00"))
            if (p4_time.tzinfo is None or fill_time.tzinfo is None
                    or fill_time<p4_time):
                raise ValueError("positive original fill timestamp precedes P4")
        except (KeyError,ValueError,AttributeError,TypeError,OverflowError):
            return name+" positive Paper fill/P4 time ordering not witnessed"
        # A healthy Mini-PC and an internal 'Cloud ACK' flag cannot prove
        # the exact Paper fill reached append-only Supabase. Require an
        # independently fetched Cloud original for the SAME two case IDs,
        # with the identical immutable canonical event digests. Negative
        # P4 must have an independently observed ZERO Paper fills.
        cloud=by_origin["SUPABASE_CLOUD"]
        sandbox=by_origin["SUPABASE_SANDBOX"]
        cloud_cases=sandbox.get("paper_writer_dryrun_case_readbacks")
        if (cloud.get("cloud_project_id")!=PRODUCTION_ORIGINAL_PROJECT
                or sandbox.get("cloud_project_id")!=ISOLATED_SYNTHETIC_PROJECT
                or cloud.get("read_only") is not True
                or cloud.get("cloud_cas_performed") is not False
                or cloud.get("active_paper_series_changed") is not False
                or cloud.get("v2r4_live_strategy_modified") is not False
                or cloud.get("independent_original_receipt_query") is not True
                or cloud.get("same_event_id_reread_no_duplicate_verified") is not True
                or cloud.get("paper_writer_dryrun_case_readbacks") is not None
                or sandbox.get("original_model_response_id") is not None
                or sandbox.get("read_only") is not True
                or sandbox.get("cloud_cas_performed") is not False
                or sandbox.get("active_paper_series_changed") is not False
                or sandbox.get("v2r4_live_strategy_modified") is not False
                or sandbox.get("same_event_id_reread_no_duplicate_verified") is not True
                or not isinstance(cloud_cases,list)
                or len(cloud_cases)!=2):
            return name+" missing independent Cloud original model/P4/Paper readback"
        if free_rule:
            if (sandbox.get("independent_original_receipt_query") is not True
                    or sandbox.get("code_fingerprint_sha256")!=expected_code_sha
                    or sandbox.get("strategy_fingerprint_sha256")!=expected_strategy_sha
                    or cloud.get("original_model_response_id") is not None):
                return name+" independent free-rule sandbox original missing"
        elif (sandbox.get("historical_independent_original_query_previously_completed") is not True
                or sandbox.get("fresh_sandbox_network_access") is not False
                or sandbox.get("synthetic_offline_fixtures_only") is not True
                or sandbox.get("original_synthetic_event_count")!=16
                or sandbox.get("original_historical_join_sha256")!=ISOLATED_ORIGINAL_16_SHA
                or cloud.get("original_model_response_id")!=
                    original["model_response_id"]
                or cloud.get("original_model_p4_receipt_sha256")!=
                    original["original_p4_receipt_sha256"]
                or cloud.get("original_model_series_id")!=model_series
                or cloud.get("original_model_candidate_id")!=model_candidate
                or cloud.get("original_model_event_key")!=model_episode
                or cloud.get("original_model_response_known_at_utc")!=model_known
                or cloud.get("original_p4_known_at_utc")!=p4_known):
            return name+" missing historical provider and sandbox originals"
        cloud_by_case={
            item.get("case") if isinstance(item,dict) else None:item
            for item in cloud_cases
        }
        if len(cloud_by_case)!=2 or set(cloud_by_case)!=set(by_case):
            return name+" Cloud case identities incomplete or duplicated"
        for case_name,host_case in by_case.items():
            remote=cloud_by_case[case_name]
            for key in (
                "series_id","candidate_id","p4_decision",
                "p4_record_sha256","native_journal_record_sha256",
                "paper_fill_count","paper_fill_result",
            ):
                if remote.get(key)!=host_case.get(key):
                    return name+" host/Cloud positive or negative original mismatch"
            if free_rule:
                for key in ("rule_request_sha256","original_pit_sha256","input_origin"):
                    if remote.get(key)!=host_case.get(key):
                        return name+" independent free-rule request/PIT digest mismatch or input provenance mismatch"
            if (remote.get("cloud_query_readback_verified") is not True
                    or remote.get("orders") is not False
                    or remote.get("real_money_actions") is not False):
                return name+" unverified independent Cloud append-only Paper row"
        try:
            remote_at=datetime.fromisoformat(
                sandbox["observed_at_utc"].replace("Z","+00:00"))
            if remote_at.tzinfo is None or remote_at<fill_time:
                raise ValueError("Cloud readback before physical Paper fill")
        except (ValueError,AttributeError,TypeError,OverflowError):
            return name+" sandbox original observation precedes positive Paper fill"
    if name=="V3_FAIL_CLOSED_STOP_STAGE2_FEE_WAIT_CONTRACT":
        host=by_origin["MINIPC_PHYSICAL"]
        checks=(
            "stop_below_current_ask_tested",
            "stage2_above_current_ask_and_ttl_tested",
            "taker_fee_roundtrip_spread_slippage_counted_tested",
            "invalid_stop_or_stage2_never_creates_fill_tested",
            "negative_net_edge_never_creates_fill_tested",
            "p4_buy_without_durable_fill_quarantined_tested",
            "duplicate_child_episode_never_bought_twice_tested",
            "no_real_orders_tested",
        ) + ((
            "wait_trigger_no_buy_without_new_full_rule_p4_tested",
            "missing_rule_p4_quarantined_tested",
            "rule_route_rejected_provider_inputs_tested",
        ) if free_rule else (
            "wait_trigger_no_buy_without_new_full_model_p4_tested",
            "missing_response_id_quarantined_tested",
            "interrupted_http_reservation_never_retried_tested",
        ))
        if (any(host.get(key) is not True for key in checks)
                or host.get("paper_scout_eur")!=50
                or host.get("paper_stage2_eur")!=50
                or host.get("taker_fee_pct_each_side")!=0.6
                or host.get("paper_entry_fee_eur")!=0.30):
            return name+" physical Stop/Stage2/fee/WAIT/one-shot safety incomplete"
    # Strengthen the EXISTING journal/WAIT/followup proof, not a seventh gate.
    # A single TIA WAIT_RECHECK followed by UNKNOWN expiry proves fail-closed
    # missingness, NOT a continuously witnessed TTL or 6/24/72h followups.
    # Both source roles must identify the same physical V3 candidate/readback;
    # each asserted fact still needs independent original-host/cloud review.
    if name=="V3_JOURNAL_REASONS_ERRORS_6H24H_FOLLOWUP_CENSURE":
        host=by_origin["MINIPC_PHYSICAL"]
        cloud=by_origin["SUPABASE_CLOUD"]
        host_checks=(
            "original_v3_single_writer_wait_tick_tested",
            "valid_closed_5m_wait_observation_within_ttl_tested",
            "missing_or_late_wait_ticks_become_unknown_tested",
            ("trigger_requires_fresh_full_rule_p4_tested" if wait_replay
             else "trigger_requires_fresh_full_model_and_p4_tested"),
            "no_buy_wait_reject_skip_unknown_followup_routing_tested",
            "prospective_closed_1m_no_historical_backfill_tested",
            "followup_6h24h72h_and_gap_censor_logic_tested",
            "old_v2r4_aftercare_separate_series_preserved_tested",
        )
        cloud_checks=(
            "v3_wait_recheck_expiry_original_readback_verified",
            *(() if wait_replay else ("v3_no_buy_followup_original_journal_readback_verified",)),
            "missingness_never_claimed_as_zero_pnl_verified",
            "old_v2r4_aftercare_remains_original_series_verified",
        )
        if (any(host.get(key) is not True for key in host_checks)
                or any(cloud.get(key) is not True for key in cloud_checks)):
            return name+" physical WAIT/No-BUY/6h24h72h original evidence incomplete"
        series=host.get("witnessed_v3_series_id")
        candidate=host.get("witnessed_v3_candidate_id")
        if (not isinstance(series,str)
                or not re.fullmatch(r"PAPER-V3-[A-Za-z0-9-]{8,96}",series)
                or not isinstance(candidate,str)
                or not ORIGINAL_ID.fullmatch(candidate)
                or cloud.get("witnessed_v3_series_id")!=series
                or cloud.get("witnessed_v3_candidate_id")!=candidate):
            return name+" independent V3 WAIT/No-BUY candidate lineage mismatch"
        if wait_replay:
            from paper_evaluator.v3_paper_precas_wait_witness_v1 import validate_wait_sandbox_rows
            sandbox = by_origin["SUPABASE_SANDBOX"]
            try:
                if (cloud["cloud_project_id"] != PRODUCTION_ORIGINAL_PROJECT
                        or sandbox["cloud_project_id"] != ISOLATED_SYNTHETIC_PROJECT
                        or cloud["read_only"] is not True
                        or sandbox["read_only"] is not True
                        or sandbox["independent_original_receipt_query"] is not True
                        or host["wait_originals"] != cloud["wait_originals"]
                        or host["release_commit"] != sandbox["release_commit"]
                        or not re.fullmatch(r"[0-9a-f]{40}", host["release_commit"])
                        or any(record.get(k) != expected for record in (host, sandbox)
                               for k, expected in (("code_fingerprint_sha256", expected_code_sha),
                                                   ("strategy_fingerprint_sha256", expected_strategy_sha)))):
                    raise ValueError("unmatched WAIT source bindings")
                original = validate_wait_sandbox_rows(
                    host["wait_originals"], host["isolated_followups"], sandbox["isolated_followups"])
                if (original["series_id"], original["candidate_id"]) != (series, candidate):
                    raise ValueError("unmatched WAIT lineage")
                host_at = datetime.fromisoformat(host["observed_at_utc"].replace("Z", "+00:00"))
                sandbox_at = datetime.fromisoformat(sandbox["observed_at_utc"].replace("Z", "+00:00"))
                if host_at > sandbox_at or any(
                        datetime.fromisoformat(r["payload"]["known_at_utc"].replace("Z", "+00:00")) > host_at
                        for r in host["isolated_followups"]):
                    raise ValueError("WAIT sandbox readback precedes isolated execution")
            except (KeyError, ValueError, AttributeError, TypeError, OverflowError):
                return name + " isolated WAIT follow-up or independent original readback differs"
        # Before first experimental Paper, require physical schedule/source
        # wiring + bounded negative tests, NOT natural 72h results from the
        # future. After start, genuine maturing/censored receipts are separate.
    # Extend the EXISTING sixth technical proof, not a new release stage.
    # A healthy task status alone is not a bounded recovery receipt.
    # Independent validation of the physical source remains mandatory.
    if name=="V3_MINIPC_SUPERVISOR_STOP_START_ROLLBACK":
        host=by_origin["MINIPC_PHYSICAL"]
        required_recovery_checks=(
            "original_task_identity_and_source_pins_verified",
            "stop_only_candidates_wait_lifecycle_continues",
            "unknown_python_worker_blocks_unclassified",
            "admin_shell_path_reference_not_worker",
            "interrupted_marker_transition_preserves_armed_backup",
            "atomic_marker_repair_has_verified_backup",
            "partial_restore_keeps_fence_until_actual_worker_ack",
            "both_original_worker_heartbeats_advance_after_restart",
            "supervisor_healthy_after_marker_removed",
            "cloudsync_returns_active_original_no_network_hold_cleared",
            "no_v3_cas_or_real_money_actions",
        )
        if (any(host.get(key) is not True for key in required_recovery_checks)
                or host.get("final_fence_state")!="ABSENT"
                or host.get("restore_boundary")!="PRECOMMIT_ORIGINAL_ONLY"
                or host.get("recovery_ack_kind")!="REAL_MINIPC_POST_RESTORE_READBACK"):
            return name+" physical restart/recovery evidence incomplete"
    # A genuine single-writer dry run is NOT two arbitrary healthy readbacks.
    # It must bind one actual active V2R4 predecessor to the same proposed V3
    # successor on both independently checked physical and Cloud originals.
    # This is a content gate; provenance and CAS atomicity remain separate
    # physically verified obligations for the authorized release owner.
    if name=="V3_SINGLE_WRITER_FENCE_CLOUD_CAS_DRYRUN":
        host=by_origin["MINIPC_PHYSICAL"]
        cloud=by_origin["SUPABASE_CLOUD"]
        predecessor=host.get("expected_predecessor_series_id")
        successor=host.get("proposed_successor_series_id")
        if (not isinstance(predecessor,str)
                or not re.fullmatch(r"PAPER-V2R4-[0-9]{8}T[0-9]{6}Z",predecessor)
                or not isinstance(successor,str)
                or not re.fullmatch(r"PAPER-V3-[A-Za-z0-9-]{8,96}",successor)
                or cloud.get("expected_predecessor_series_id")!=predecessor
                or cloud.get("proposed_successor_series_id")!=successor):
            return name+" physical and cloud expected predecessor/successor mismatch"
        # Both original sources must refer not just to the same Paper IDs
        # but also to the same immutable old/new release and bundled strategy.
        # The V3 bundle and strategy must match the OUTER independently
        # reviewed technical release packet; a coincidentally correct
        # self-hash of a different bundle is insufficient.
        fingerprints=(
            ("expected_old_repo_sha",40,None),
            ("proposed_v3_repo_sha",40,None),
            ("proposed_v3_bundle_sha256",64,expected_code_sha),
            ("proposed_v3_strategy_sha256",64,expected_strategy_sha),
        )
        for key,length,expected in fingerprints:
            original=host.get(key)
            if (not isinstance(original,str)
                    or not re.fullmatch(r"[0-9a-f]{"+str(length)+r"}",original)
                    or cloud.get(key)!=original
                    or expected is not None and original!=expected):
                return name+" host/cloud or outer-packet release fingerprint mismatch"
        if (host.get("physical_writer_fence_dry_run_passed") is not True
                or host.get("new_v3_writer_started") is not False
                or host.get("v2r4_live_strategy_modified") is not False
                or cloud.get("single_active_unique_index_present") is not True
                or cloud.get("expected_predecessor_cas_dry_run_passed") is not True
                or cloud.get("v2r4_only_rotation_not_invoked") is not True
                or cloud.get("active_paper_series_changed") is not False
                or any(payload.get("dry_run_only") is not True
                       for payload in (host,cloud))):
            return name+" false physical fence or cloud CAS dry-run assertion"
        # Precommit backup, restore and no-rearm remain original-host checks.
        if (any(host.get(k) is not True for k in (
                    "precommit_original_backup_verified",
                    "precommit_restore_only_before_cloud_commit_tested",
                    "old_supervisor_intake_rearm_fence_tested"))
                or cloud.get("phase") != "CLOUD_COMMIT_NOT_ATTEMPTED"):
            return name + " V3 pre-CAS rollback safety not witnessed"
        if isolated_cutover:
            if error := _isolated_cutover_error(by_origin, original_digests, successor):
                return name + " " + error
        elif (any(host.get(k) is not True for k in ISOLATED_HOST_CASES)
                or any(cloud.get(k) is not True for k in ISOLATED_CLOUD_CASES)):
            return name + " V3 post-CAS rollback and aftercare safety not witnessed"
        active=cloud.get("active_paper_series")
        recovery=assess_v3_cutover_recovery(
            phase=cloud["phase"],active_series=active,
            expected_old=predecessor,proposed_new=successor)
        if recovery["disposition"]!="PRECOMMIT_DRYRUN_ONLY_NO_CLOUD_MUTATION":
            return name+" invalid real pre-CAS active-series readback"
    # These checks cannot prove who supplied the JSON. The external owner
    # still must perform fresh independent comparisons before release.
    return None


# BEGIN PR692 ORIGINAL PROOF REUSE
# The accepted PR808 packet is an immutable, independently validated
# same-series predecessor, not another PR699/700 historical packet.
# Admit only this measured failed activation and its exact original lineage.
_R7_FAILED_ACTIVATION_PACKET_SHA256 = "dcace4a7c55282cbe3dc92132b48dd440d4e6b98805635d92a4151c99c88c9d6"
_R7_FAILED_ACTIVATION_RUNTIME = {
    "repo_sha": "9e961939b75bc886e6919e747489280dc0f92d68",
    "bundle_sha256": "1d79594077ea4de86bdd28ca60715c9b83bccfd016f23ad82debe45d5f9db0ab",
    "strategy_sha256": "496cb269e98d218709e1faaf22a6843a6e330435298ec72256c2055fe86b0b92",
    "manifest_sha256": "6815fb8639c224b446c0c7aff6a24a5a4e3927b606efb8094eb12e97f37073a7",
}
# PR810 committed ordinal 2 and likewise never published a new heartbeat.
_R7_SECOND_FAILED_ACTIVATION_PACKET_SHA256 = "064cca4adb6b6510bd06e688a7f7dbfb2e34401cab014572690d4d9cbc75a9a1"
_R7_SECOND_FAILED_ACTIVATION_RUNTIME = {
    "repo_sha": "283a544f99eccecc82cf481cdcdbdffe6a03498c",
    "bundle_sha256": "91f4ca460613ac2be076bdd9eaa229c47c7feac0ec9eb209c54dc95aed6f0596",
    "strategy_sha256": "0908ba94440556b1ba00dd3a06d6f595f605b8243d320c5d4a71ca8f08eadd84",
    "manifest_sha256": "491dcd39718589501bb7f887f8d6400fdb681ca14f8932057cc4020196260b44",
}
# PR812 committed ordinal 3 and published a signed-runtime HOLD heartbeat.
_R7_THIRD_FAILED_ACTIVATION_PACKET_SHA256 = "e01ebbbce33d3b7b777e0bb24540649a2b4dea990f8ff1d5556bf024f60f1aaa"
_R7_THIRD_FAILED_ACTIVATION_RUNTIME = {
    "repo_sha": "bc022c6e1c60d1b15bc0059fb8afc3e4d677aa3b",
    "bundle_sha256": "62521078472b32c7eb1c78b7d0b01fdbdff93fcdae209e8bc8efbaf0c3c61071",
    "strategy_sha256": "ea40761bac479f4fd64bba9e401207081ff70228c5d3ba870668d9000b1fd749",
    "manifest_sha256": "69574a52f5f3f5b652c280440347daf64d6eba4df747da7a30dd70558ea87928",
}
# Exact PR813 operator-terminated activation, committed ordinal 4. The
# existing PR814/815 operator changes are already merged, not another
# restart implementation in this repair.
_R7_FOURTH_FAILED_ACTIVATION_PACKET_SHA256 = "8028448c1456ca7d684006e8bea32eb48acc2e8916c91a73fc7de1f2ae6205e0"
_R7_FOURTH_FAILED_ACTIVATION_RUNTIME = {
    "repo_sha": "3e305a63e3d64453674220550a924dd576de89fd",
    "bundle_sha256": "a2b925d1679857f8da11890288fdd9b1df024a15992bc745ba94c3e23325173d",
    "strategy_sha256": "3c8ed4b4591d357f3a4b2de17fd9fef7db75d086f8b16c13687c3eb50970a732",
    "manifest_sha256": "5667455424b7e231840c689d462eb17d3caa8b0bc09aeb6c02b86af2f9d71fa8",
}
# Exact PR816 signed runtime, committed ordinal 5. It passed technical
# startup and later terminated in the shared Cloud release guard.
_R7_FIFTH_FAILED_RUNTIME_PACKET_SHA256 = "9355fa911b0a4010ab1689f5c80786f1b5d5c8355ae42270fcf1a8038b68e0dc"
_R7_FIFTH_FAILED_RUNTIME = {
    "repo_sha": "13f25a0d765381c702c81760d69b66087fec7267",
    "bundle_sha256": "b973200a45fb209e6c1146d8bff1ea9253cda2fa1ef5419c50dfb21fe67b0ea5",
    "strategy_sha256": "8c34368c75597d3af6eb63f0cc582f72c04f8080212653e21a376678f79e913d",
    "manifest_sha256": "a8059e163083cfb4cc1cfbe685493705993e2d212591fd14546a08950e03f769",
}
_R7_FAILED_ACTIVATION_ANCHOR = {
    "repo_sha": "46c5abbd6af16266c1229943db973dc9d6b2fb4f",
    "bundle_sha256": "e8fda73a022859a3f066ad43a2fc26b2711fa9aed25be7760666290ec82dc85d",
    "strategy_sha256": "35059691d501518f7bffd0b357b3f8a401731b02b906d1a76cc6a404f1c95fcd",
    "manifest_sha256": "609258d3f97386b462560e2cfe5eb06d66f20794884e2fa76f1133fc8e7b17b3",
}
_R7_RECOVERY_REQUIRED_DELTA = frozenset({
    "paper_evaluator/v3_paper_minipc_native_launcher_v1.py",
    "tools/v3-one-time-paper-same-series.ps1",
    "tools/v3_experimental_paper_technical_gate.py",
})
_R7_RECOVERY_ALLOWED_DELTA = _R7_RECOVERY_REQUIRED_DELTA | {
    "tests/test_v3_paper_native_owner_launcher_v1.py",
    "tests/test_v3_experimental_paper_technical_gate.py",
    "tests/test_v3_one_time_paper_release.ps1",
}
_R7_SECOND_RECOVERY_REQUIRED_DELTA = frozenset({
    "tools/v3-one-time-paper-release.ps1",
    "tools/v3-one-time-paper-same-series.ps1",
    "tools/v3_experimental_paper_technical_gate.py",
})
_R7_SECOND_RECOVERY_ALLOWED_DELTA = _R7_SECOND_RECOVERY_REQUIRED_DELTA | {
    "tests/test_v3_paper_native_owner_launcher_v1.py",
    "tests/test_v3_experimental_paper_technical_gate.py",
    "tests/test_v3_one_time_paper_release.ps1",
}
_R7_FOURTH_RECOVERY_REQUIRED_DELTA = _R7_SECOND_RECOVERY_REQUIRED_DELTA | {
    "tools/v3-one-time-release.ps1",
}
_R7_FOURTH_RECOVERY_ALLOWED_DELTA = _R7_SECOND_RECOVERY_ALLOWED_DELTA | {
    "tools/v3-one-time-release.ps1",
    "tools/minipc-runtime-supervisor.ps1",
}
_R7_FIFTH_RECOVERY_REQUIRED_DELTA = _R7_RECOVERY_REQUIRED_DELTA | {
    "paper_evaluator/v3_paper_minipc_selective_tick_v1.py",
}
# PR817/818 were already merged on main before the clock repair. Preserve
# their existing signed parameter/restart gates; no new parameter approval.
_R7_FIFTH_RECOVERY_ALLOWED_DELTA = _R7_RECOVERY_ALLOWED_DELTA | _R7_FIFTH_RECOVERY_REQUIRED_DELTA | {
    "paper_evaluator/v3_paper_position_protection_v1.py",
    "tools/v3-one-time-paper-release.ps1",
    "tools/v3-one-time-release.ps1",
    "tests/test_v3_owner_read_resilience_v1.py",
    "tests/test_v3_productive_native_bootstrap.py",
}
_R7_RECOVERY_REGRESSION_MODULES = (
    "tests.test_v3_paper_native_owner_launcher_v1",
    "tests.test_v3_experimental_paper_technical_gate",
)


def _r7_failed_activation_parent(binding, series):
    return (isinstance(binding, dict)
            and series == "PAPER-V3-20261124T140152Z"
            and binding.get("kind") == "V3_SAME_SERIES_RUNTIME_TRANSITION_V1"
            and binding.get("series_id") == series
            and ((binding.get("previous") == _R7_FAILED_ACTIVATION_RUNTIME
                  and binding.get("previous_release_packet_sha256") == _R7_FAILED_ACTIVATION_PACKET_SHA256)
                 or (binding.get("previous") == _R7_SECOND_FAILED_ACTIVATION_RUNTIME
                     and binding.get("previous_release_packet_sha256") == _R7_SECOND_FAILED_ACTIVATION_PACKET_SHA256)
                 or (binding.get("previous") == _R7_THIRD_FAILED_ACTIVATION_RUNTIME
                     and binding.get("previous_release_packet_sha256") == _R7_THIRD_FAILED_ACTIVATION_PACKET_SHA256)
                 or (binding.get("previous") == _R7_FOURTH_FAILED_ACTIVATION_RUNTIME
                     and binding.get("previous_release_packet_sha256") == _R7_FOURTH_FAILED_ACTIVATION_PACKET_SHA256)
                 or (binding.get("previous") == _R7_FIFTH_FAILED_RUNTIME
                     and binding.get("previous_release_packet_sha256") == _R7_FIFTH_FAILED_RUNTIME_PACKET_SHA256)
                 or (binding.get("previous") == _R7_ROUTINE_FIRST_PARENT
                     and binding.get("previous_release_packet_sha256") == _R7_ROUTINE_FIRST_PARENT_PACKET)))


def _retained_same_series_anchor(previous_packet, transition, series):
    """Select the original proof anchor without relabelling a prior packet."""
    actual = hashlib.sha256(json.dumps(previous_packet, sort_keys=True,
        separators=(",", ":"), allow_nan=False).encode("utf-8")).hexdigest()
    if actual != transition.get("previous_release_packet_sha256"):
        return None
    if ("same_series_runtime_transition" not in previous_packet
            and previous_packet.get("historical_proof_reuse") ==
                "PR699_PR700_EXACT_POSTCAS_REUSE_20261124_V1"):
        return transition["previous"]
    if (not _r7_failed_activation_parent(transition, series)
            or "historical_proof_reuse" in previous_packet):
        return None
    prior_transition = previous_packet.get("same_series_runtime_transition")
    if (not isinstance(prior_transition, dict)
            or prior_transition.get("kind") != "V3_SAME_SERIES_RUNTIME_TRANSITION_V1"
            or prior_transition.get("series_id") != series
            or prior_transition.get("next") != transition["previous"]):
        return None
    if actual == _R7_ROUTINE_FIRST_PARENT_PACKET:
        if (prior_transition.get("previous") != _R7_FIFTH_FAILED_RUNTIME
                or prior_transition.get("previous_release_packet_sha256")
                != _R7_FIFTH_FAILED_RUNTIME_PACKET_SHA256):
            return None
    elif actual == _R7_FIFTH_FAILED_RUNTIME_PACKET_SHA256:
        if (prior_transition.get("previous") != _R7_FOURTH_FAILED_ACTIVATION_RUNTIME
                or prior_transition.get("previous_release_packet_sha256")
                != _R7_FOURTH_FAILED_ACTIVATION_PACKET_SHA256):
            return None
    elif actual == _R7_FOURTH_FAILED_ACTIVATION_PACKET_SHA256:
        if (prior_transition.get("previous") != _R7_THIRD_FAILED_ACTIVATION_RUNTIME
                or prior_transition.get("previous_release_packet_sha256")
                != _R7_THIRD_FAILED_ACTIVATION_PACKET_SHA256):
            return None
    elif actual == _R7_THIRD_FAILED_ACTIVATION_PACKET_SHA256:
        if (prior_transition.get("previous") != _R7_SECOND_FAILED_ACTIVATION_RUNTIME
                or prior_transition.get("previous_release_packet_sha256")
                != _R7_SECOND_FAILED_ACTIVATION_PACKET_SHA256):
            return None
    elif actual == _R7_SECOND_FAILED_ACTIVATION_PACKET_SHA256:
        if (prior_transition.get("previous") != _R7_FAILED_ACTIVATION_RUNTIME
                or prior_transition.get("previous_release_packet_sha256")
                != _R7_FAILED_ACTIVATION_PACKET_SHA256):
            return None
    elif (actual != _R7_FAILED_ACTIVATION_PACKET_SHA256
          or prior_transition.get("previous") != _R7_FAILED_ACTIVATION_ANCHOR):
        return None
    return _R7_FAILED_ACTIVATION_ANCHOR


def _same_series_runtime_transition_error(
        name: str, data: bytes, packet: dict[str, Any],
        postcas_runtime_series: str | None) -> str | None:
    """Check a new same-series dry-run witness, never an operating authority.

    Initial V2R4 cutover evidence remains in its original scope. Independent
    owner verification, exact runtime pins and CMS approval still apply.
    """
    prefix = name + " same-series runtime transition: "
    try:
        binding = packet["same_series_runtime_transition"]
        if (not isinstance(binding, dict)
                or set(binding) != {"kind", "series_id", "previous", "next",
                                    "previous_release_packet_sha256", "rollback_bundle_sha256"}
                or binding["kind"] != "V3_SAME_SERIES_RUNTIME_TRANSITION_V1"
                or not isinstance(postcas_runtime_series, str)
                or not re.fullmatch(r"PAPER-V3-[0-9]{8}T[0-9]{6}Z", postcas_runtime_series)
                or binding["series_id"] != postcas_runtime_series):
            return prefix + "explicit current post-CAS series binding required"
        previous, successor = binding["previous"], binding["next"]
        for identity in (previous, successor):
            if (not isinstance(identity, dict)
                    or set(identity) != {"repo_sha", "bundle_sha256", "strategy_sha256",
                                         "manifest_sha256"}
                    or not isinstance(identity["repo_sha"], str)
                    or not re.fullmatch(r"[a-f0-9]{40}", identity["repo_sha"])
                    or any(not isinstance(identity[key], str) or not SHA.fullmatch(identity[key])
                           for key in ("bundle_sha256", "strategy_sha256", "manifest_sha256"))):
                return prefix + "exact old/new runtime pins required"
        if (previous == successor
                or successor["bundle_sha256"] != packet["code_fingerprint_sha256"]
                or successor["strategy_sha256"] != packet["strategy_fingerprint_sha256"]
                or any(not isinstance(binding[key], str) or not SHA.fullmatch(binding[key])
                       for key in ("previous_release_packet_sha256", "rollback_bundle_sha256"))):
            return prefix + "runtime or rollback fingerprint mismatch"
        stage = Path(__file__).absolute().parent.parent
        manifest = stage / "v3-paper-inactive-source-manifest.json"
        if (stage.name != "V3Paper-INACTIVE-" + successor["repo_sha"][:12]
                or stage.parent.name != "Staging" or not manifest.is_file()
                or any(p.is_symlink() or getattr(p, "is_junction", lambda: False)()
                       for p in (manifest, *manifest.parents))
                or not 1 <= manifest.stat().st_size <= 131072):
            return prefix + "exact inactive source stage required"
        raw = manifest.read_bytes()
        if (hashlib.sha256(raw).hexdigest() != successor["manifest_sha256"]
                or json.loads(raw)["source_git_sha"] != successor["repo_sha"]):
            return prefix + "staged successor manifest mismatch"
        if not 1 <= len(data) <= 65536:
            return prefix + "bounded evidence required"
        proof = json.loads(data)
        if (not isinstance(proof, dict) or proof.get("kind") != PROOF_KIND
                or proof.get("proof_id") != name
                or proof.get("cutover_witness_mode") != binding["kind"]
                or proof.get("fixture_only") is not False
                or proof.get("real_e2e_fixture_only") is not False):
            return prefix + "distinct real same-series evidence required"
        sources = proof["source_originals"]
        exempt = packet.get("routine_manual_review_exempt") is True
        if exempt and "affected_component_evidence" not in packet:
            return prefix + "manual-review exemption outside routine scope"
        if not isinstance(sources, list) or len(sources) != (2 if exempt else 3):
            return prefix + "physical, Cloud and independent review originals required"
        records, digests, times = {}, {}, {}
        for item in sources:
            origin, oid, record, digest = (item[k] for k in (
                "origin", "original_id", "original_record", "original_sha256"))
            if (origin not in {"MINIPC_PHYSICAL", "SUPABASE_CLOUD", "WORK"}
                    or origin in records or not isinstance(oid, str)
                    or not ORIGINAL_ID.fullmatch(oid) or not isinstance(record, dict)
                    or record.get("source_id") != oid or record.get("transition") != binding
                    or record.get("fixture_only") is True
                    or record.get("real_e2e_fixture_only") is True
                    or record.get("production_mutated") is not False
                    or record.get("real_money_actions") is not False
                    or record.get("dry_run_only") is not True):
                return prefix + "independent original identity or effect boundary mismatch"
            canonical = json.dumps(record, sort_keys=True, separators=(",", ":"),
                                   allow_nan=False).encode("utf-8")
            if hashlib.sha256(canonical).hexdigest() != digest:
                return prefix + "original receipt digest mismatch"
            stamp = datetime.fromisoformat(record["observed_at_utc"].replace("Z", "+00:00"))
            if stamp.utcoffset() is None:
                return prefix + "original observation timezone missing"
            records[origin], digests[origin], times[origin] = record, digest, stamp
        host, cloud = (records[k] for k in ("MINIPC_PHYSICAL", "SUPABASE_CLOUD"))
        review = None if exempt else records["WORK"]
        if (abs((times["MINIPC_PHYSICAL"] - times["SUPABASE_CLOUD"]).total_seconds()) > 90
                or (not exempt and times["WORK"] < max(times["MINIPC_PHYSICAL"], times["SUPABASE_CLOUD"]))):
            return prefix + "independent observation chronology mismatch"
        host_checks = (
            "original_task_identity_and_source_pins_verified",
            "previous_signed_release_packet_verified",
            "physical_writer_fence_dry_run_passed",
            "single_writer_exclusion_tested",
            "precommit_original_backup_verified",
            "precommit_restore_only_before_cloud_commit_tested",
            "old_supervisor_intake_rearm_fence_tested",
            "unknown_python_worker_blocks_unclassified",
            "partial_restore_keeps_fence_until_actual_worker_ack",
            "original_positions_journal_and_ack_preserved_tested",
        ) + (("failed_activation_forward_only_hold_tested",
              "failed_activation_restore_rejected_before_cloud_commit_tested")
             if ("affected_component_evidence" not in packet
                 and _r7_failed_activation_parent(binding, postcas_runtime_series))
             else ("compatible_rollback_runtime_tested",))
        cloud_checks = (
            "single_active_unique_index_present",
            "expected_runtime_identity_cas_dry_run_passed",
            "stale_runtime_identity_cas_rejected_tested",
            "ambiguous_cloud_outcome_quarantines_both_tested",
            "postcommit_no_predecessor_restart_tested",
        )
        if (host.get("computer_name") != "MINI-PC"
                or host.get("new_v3_writer_started") is not False
                or host.get("production_writer_changed") is not False
                or host.get("observed_active_series_id") != postcas_runtime_series
                or host.get("observed_active_runtime") != previous
                or any(host.get(k) is not True for k in host_checks)):
            return prefix + "physical fence, compatible rollback or position continuity incomplete"
        cloud_identity = {k: previous[k] for k in ("repo_sha", "bundle_sha256", "strategy_sha256")}
        if (cloud.get("project_ref") != PRODUCTION_ORIGINAL_PROJECT
                or cloud.get("read_only") is not True
                or cloud.get("active_series_count") != 1
                or type(cloud.get("active_series_count")) is not int
                or cloud.get("observed_active_series_id") != postcas_runtime_series
                or cloud.get("observed_active_runtime") != cloud_identity
                or cloud.get("active_paper_series_changed") is not False
                or cloud.get("cloud_cas_performed") is not False
                or cloud.get("series_rotation_performed") is not False
                or any(cloud.get(k) is not True for k in cloud_checks)):
            return prefix + "original Cloud runtime CAS or single-series boundary incomplete"
        if "failed_predecessor_recovery" in packet:
            if not _r7_routine_scope_requested(packet, postcas_runtime_series):
                return prefix + "original-bound recovery requires routine independent evidence"
            if exempt and not _r7_review_exempt_readback_failure(
                    host.get("current_native_observation"), packet["failed_predecessor_recovery"], binding):
                return prefix + "failed predecessor requires a verified read-only timeout"
            error = _r7_original_bound_failure_error(
                host.get("current_native_observation"), packet["failed_predecessor_recovery"], binding, review)
            if error:
                return prefix + error
        elif host.get("current_native_observation", {}).get("writer_state") == "Ready":
            return prefix + "failed predecessor cannot use normal transition evidence"
        if not exempt and (review.get("independent_original_receipts_verified") is not True
                or review.get("verified_receipt_sha256") != {
                    k: digests[k] for k in ("MINIPC_PHYSICAL", "SUPABASE_CLOUD")}
                or review.get("same_series_transition_reviewed") is not True):
            return prefix + "independent exact-original review missing"
    except (AttributeError, KeyError, OSError, TypeError, ValueError, OverflowError):
        return prefix + "invalid or incomplete original transition evidence"
    return None


# Original PR699 envelopes remain byte-identical and retain their original
# code/strategy pins. The new transition witness is NOT a historical alias.
_SAME_SERIES_RETAINED_ORIGINALS = {
    "V3_REAL_MODEL_COIN_PIT_P4_INPUT_E2E": "537af1118cfa3090c4760ad346e0454e7c4b624f1236857e832cde708c81d990",
    "V3_JOURNAL_REASONS_ERRORS_6H24H_FOLLOWUP_CENSURE": "6759eb883486ba9fa59f27b35d2616409e06812999f91bb9e17358ec81fa4098",
}
# Routine operator-only successors may retain the five exact original R7
# envelopes. This is a technical evidence path, not an operating authority.
# Native STOP/prepare independently authenticate the predecessor's CMS and
# exact prior packet before accepting this path. No generic failure recovery.
_R7_ROUTINE_REUSE_KIND = "V3_R7_ROUTINE_ORIGINAL_SCOPE_REUSE_V1"
_R7_ROUTINE_FIRST_PARENT_PACKET = "aa51418f4b98773a68abf6273621c1304298569918d814749fbdc03554f7946e"
_R7_ROUTINE_FIRST_PARENT = {
    "repo_sha": "0d50d78bf16bf9b0e44bc2b0996b0bef319a0863",
    "bundle_sha256": "51b868a765ad508e7941f6b88d473027480007ad7e5b7aec57f0148098705d04",
    "strategy_sha256": "3ec3c2fb25d646129ed04391eabfabb0b16ed6a9282876520565d0a372b92e67",
    "manifest_sha256": "05cca4b86e50087161784c530b3ac7e65da86aada49946ad214148a5c8cc9295",
}
_R7_ROUTINE_ORIGINALS = {
    **_SAME_SERIES_RETAINED_ORIGINALS,
    "V3_MINIPC_SUPERVISOR_STOP_START_ROLLBACK":
        "2057ad108ca7614b5fa16be4e45d1a952795afd2b9bbb179b771aba1d9205b5e",
    "V3_GITHUB_WORK_ALERT_DYNAMIC_SERIES_ROUTING":
        "bac7bd3ec6fbbdd834ff05b5e4ac45fdc3290c94ad3b4f133ad0666585418d35",
    "V3_FAIL_CLOSED_STOP_STAGE2_FEE_WAIT_CONTRACT":
        "531c0ae7474bcccf2a2ed7811d8a73c7f7e68aec9efa50a1a978a2b7d12f17e4",
}
_R7_ROUTINE_ALLOWED_DELTA = frozenset({
    "tools/v3-one-time-release.ps1",
    "tools/v3-one-time-release-authorization.psm1",
    "tools/v3-one-time-paper-release.ps1",
    "tools/v3-one-time-paper-same-series.ps1",
    "tools/v3_experimental_paper_technical_gate.py",
})
# PR823 only adds time-bounded, value-free logging to the existing relay.
# Its response, authority, mutation and budget contracts are unchanged.
# Admit that exact byte pair, never arbitrary Cloud changes.
_R7_ROUTINE_RELAY_DIAGNOSTIC = {
    "previous_sha256": "a42de984087eb3f8393b4af6ca0a133f738afc5b050156adf60f95d8f7e00087",
    "next_sha256": "216c514a1466aa29b929bbd873c1f05b24699683ba7428e0d1ad19f90b105f9f",
}
# PR820 failed at the exact original scanner expiry fixed by PR827.
# Carry the existing PR821-825 operators in the same successor. No strategy
# or unrelated Cloud changes may use this retained-proof recovery.
_R7_SCANNER_RECOVERY_REQUIRED_DELTA = _R7_RECOVERY_REQUIRED_DELTA
_R7_SCANNER_RECOVERY_ALLOWED_DELTA = (
    _R7_RECOVERY_ALLOWED_DELTA | _R7_ROUTINE_ALLOWED_DELTA | {
        "tools/stage-minipc-v3-paper-inactive.ps1",
        "tests/test_v3_owner_read_resilience_v1.py",
        "supabase/functions/v3-paper-evidence-relay/index.ts",
    }
)

def _r7_scanner_recovery_delta_allowed(delta):
    relay = "supabase/functions/v3-paper-evidence-relay/index.ts"
    return (_R7_SCANNER_RECOVERY_REQUIRED_DELTA.issubset(delta)
            and set(delta).issubset(_R7_SCANNER_RECOVERY_ALLOWED_DELTA)
            and all(isinstance(v, dict) and v.get("previous_sha256") and v.get("next_sha256")
                    for v in delta.values())
            and (relay not in delta or delta[relay] == _R7_ROUTINE_RELAY_DIAGNOSTIC))

def _r7_routine_delta_allowed(delta):
    relay = "supabase/functions/v3-paper-evidence-relay/index.ts"
    return (bool(delta)
            and all(isinstance(v, dict) and v.get("previous_sha256") and v.get("next_sha256")
                    for v in delta.values())
            and set(delta).issubset(_R7_ROUTINE_ALLOWED_DELTA | {relay})
            and (relay not in delta or delta[relay] == _R7_ROUTINE_RELAY_DIAGNOSTIC))

_R7_ORIGINAL_BOUND_FAILURE_KIND = "V3_ORIGINAL_BOUND_FAILED_PREDECESSOR_V1"


def _r7_original_bound_recovery_delta_allowed(delta):
    """Reuse only existing reviewed operational scopes, never arbitrary new code.

    New/removed source, Cloud contract, economic strategy or security scope
    outside these existing paths requires its own normal proof/release path.
    Every changed byte pair still needs an independent disposition.
    """
    allowed = (_R7_ROUTINE_ALLOWED_DELTA | _R7_RECOVERY_ALLOWED_DELTA | {
        "paper_evaluator/v3_paper_minipc_selective_tick_v1.py",
        "tools/stage-minipc-v3-paper-inactive.ps1",
        "tools/v3-paper-operation.ps1",
        "tests/test_v3_owner_read_resilience_v1.py",
        "tests/test_v3_paper_inactive_stage.ps1",
    })
    return (bool(delta)
            and "paper_evaluator/v3_paper_minipc_native_launcher_v1.py" in delta
            and set(delta).issubset(allowed)
            and all(isinstance(v, dict) and set(v) == {"previous_sha256", "next_sha256"}
                    and all(isinstance(v[k], str) and SHA.fullmatch(v[k])
                            for k in ("previous_sha256", "next_sha256"))
                    and v["previous_sha256"] != v["next_sha256"] for v in delta.values()))


def _r7_original_bound_failure_error(native, failure, transition, review=None):
    """Check exact captured originals and, when supplied, independent verdict.

    No exception-name allowlist and no self-issued recovery authority. A real
    absent failed owner is necessary, never sufficient to authorize a start.
    """
    import base64

    def decode(key, pin, limit):
        raw = base64.b64decode(native[key], validate=True)
        if not 0 < len(raw) <= limit or hashlib.sha256(raw).hexdigest() != pin:
            raise ValueError("failed original bytes differ")
        def unique(pairs):
            obj = {}
            for k, v in pairs:
                if k in obj:
                    raise ValueError("duplicate original field")
                obj[k] = v
            return obj
        return json.loads(raw, object_pairs_hook=unique)

    try:
        if (not isinstance(failure, dict)
                or set(failure) != {"kind", "heartbeat_sha256", "readback_error_sha256",
                                    "last_run_utc", "last_task_result", "observation_sha256"}
                or failure["kind"] != _R7_ORIGINAL_BOUND_FAILURE_KIND
                or type(failure["last_task_result"]) is not int
                or not 1 <= failure["last_task_result"] <= 4294967295
                or any(not isinstance(failure[k], str) or not SHA.fullmatch(failure[k])
                       for k in ("heartbeat_sha256", "observation_sha256"))
                or (failure["readback_error_sha256"] is not None
                    and (not isinstance(failure["readback_error_sha256"], str)
                         or not SHA.fullmatch(failure["readback_error_sha256"])))):
            return "invalid signed failed predecessor binding"
        obs = decode("failed_observation_original_b64", failure["observation_sha256"], 16384)
        hb = decode("failed_heartbeat_original_b64", failure["heartbeat_sha256"], 16384)
        errpin = failure["readback_error_sha256"]
        err = decode("failed_error_original_b64", errpin, 16384) if errpin is not None else None
        if errpin is None and native.get("failed_error_original_b64") is not None:
            return "unexpected original error bytes"
        prev = transition["previous"]
        if (native.get("writer_state") != "Ready" or native.get("writer_pid") != 0
                or native.get("failed_predecessor_recovery") != failure
                or native.get("heartbeat_sha256") != failure["heartbeat_sha256"]
                or obs.get("kind") != "V3_ROUTINE_FAILED_PREDECESSOR_ORIGINAL_OBSERVATION_V1"
                or obs.get("status") != "FAILED_PREDECESSOR_ORIGINALS_READY_NOT_AUTHORIZED"
                or obs.get("proposed_release_commit") != transition["next"]["repo_sha"]
                or obs.get("series_id") != transition["series_id"] or obs.get("previous") != prev
                or obs.get("previous_release_packet_sha256") != transition["previous_release_packet_sha256"]
                or obs.get("task_state") != "Ready" or obs.get("task_enabled") is not True
                or obs.get("native_writer_absent") is not True
                or obs.get("last_heartbeat_status") != "HOLD"
                or obs.get("independent_review_required") is not True
                or obs.get("recovery_authorized") is not False
                or obs.get("production_mutated") is not False or obs.get("real_money_actions") is not False
                or any(obs.get(k) != failure[k] for k in ("last_run_utc", "last_task_result", "heartbeat_sha256"))
                or obs.get("error_sha256") != errpin
                or any(obs.get(k) != native.get(k) for k in ("previous_plan_sha256",
                    "previous_runtime_approval_sha256", "previous_fence_sha256", "previous_writer_action_sha256"))):
            return "failed predecessor original observation mismatch"
        if (hb.get("kind") != "V3_PAPER_SINGLE_WRITER_HEARTBEAT_V1" or hb.get("status") != "HOLD"
                or hb.get("operating_level") != 4
                or not isinstance(hb.get("cycle_status"), str) or not hb["cycle_status"].startswith("HOLD_")
                or hb.get("series_id") != transition["series_id"]
                or hb.get("release_repo_sha") != prev["repo_sha"]
                or hb.get("runtime_bundle_sha256") != prev["bundle_sha256"]
                or hb.get("strategy_sha256") != prev["strategy_sha256"]
                or hb.get("runtime_approval_sha256") != obs["previous_runtime_approval_sha256"]
                or hb.get("runtime_scope") != "V3_PAPER_RUNTIME_UNTIL_REVOKED"
                or "expires_at_utc" not in hb or hb["expires_at_utc"] is not None
                or hb.get("paper_only") is not True or hb.get("orders") is not False
                or hb.get("real_money_actions") is not False
                or type(hb.get("pid")) is not int or hb["pid"] <= 0):
            return "failed heartbeat identity or safety boundary mismatch"
        def stamp(value):
            v = datetime.fromisoformat(value.replace("Z", "+00:00"))
            if v.utcoffset() is None:
                raise ValueError("timezone missing")
            return v
        if (not stamp(failure["last_run_utc"]) <= stamp(hb["checked_at_utc"])
                <= stamp(obs["observed_at_utc"]) <= stamp(native["observed_at_utc"])
                or stamp(obs["heartbeat_at_utc"]) != stamp(hb["checked_at_utc"])
                or stamp(native["heartbeat_at_utc"]) != stamp(hb["checked_at_utc"])
                or (stamp(native["observed_at_utc"]) - stamp(obs["observed_at_utc"])).total_seconds() > 90):
            return "failed original observation chronology mismatch"
        # Stale/absent diagnostics are labelled as such; they never become
        # evidence of the current cause. The independent reviewer must resolve
        # the actual failure, not simply recognize a familiar exception name.
        if obs.get("current_error_correlated") is True:
            if (not isinstance(err, dict) or err.get("kind") != "V3_ORIGINALHOST_LOCAL_ERROR_V2"
                    or err.get("series_id") != hb["series_id"] or err.get("pid") != hb["pid"]
                    or err.get("runtime_bundle_sha256") != hb["runtime_bundle_sha256"]
                    or err.get("runtime_approval_sha256") != hb["runtime_approval_sha256"]
                    or not 0 <= (stamp(err["checked_at_utc"]) - stamp(hb["checked_at_utc"])).total_seconds() <= 5
                    or stamp(err["checked_at_utc"]) > stamp(obs["observed_at_utc"])
                    or ("terminal_heartbeat_sha256" in err
                        and err["terminal_heartbeat_sha256"] != failure["heartbeat_sha256"])):
                return "current failed error original mismatch"
        elif obs.get("current_error_correlated") is not False:
            return "failed error correlation not explicit"
        if review is not None:
            verdict = review.get("failed_predecessor_resolution")
            if (not isinstance(verdict, dict)
                    or verdict.get("observation_sha256") != failure["observation_sha256"]
                    or verdict.get("heartbeat_sha256") != failure["heartbeat_sha256"]
                    or verdict.get("readback_error_sha256") != errpin
                    or verdict.get("successor_repo_sha") != transition["next"]["repo_sha"]
                    or verdict.get("disposition") != "REPAIRED_FORWARD_ONLY"
                    or verdict.get("actual_failure_cause_verified") is not True
                    or verdict.get("no_unresolved_security_or_integrity_violation") is not True
                    or verdict.get("original_positions_journal_ack_continuity_verified") is not True
                    or verdict.get("failed_predecessor_restart_forbidden") is not True
                    or not isinstance(verdict.get("reason"), str)
                    or not 40 <= len(verdict["reason"].strip()) <= 2000):
                return "independent original-bound repair resolution missing"
    except (AttributeError, KeyError, TypeError, ValueError, OverflowError):
        return "invalid failed predecessor original evidence"
    return None


_R7_COMPONENT_EVIDENCE_KIND = "V3_AFFECTED_COMPONENT_EVIDENCE_V1"
_R7_COMPONENT_REVIEW_KIND = "V3_AFFECTED_COMPONENT_SCOPE_REVIEW_V1"
_R7_CAS_PROOF_ID = "V3_SINGLE_WRITER_FENCE_CLOUD_CAS_DRYRUN"


def _r7_manifest_delta_well_formed(delta):
    """Validate identities, not a filename/incident allowlist or permission."""
    if not isinstance(delta, dict) or not 1 <= len(delta) <= 512:
        return False
    seen = set()
    for path, pair in delta.items():
        if (not isinstance(path, str) or not re.fullmatch(r"[A-Za-z0-9_./-]{1,240}", path)
                or any(p in ("", ".", "..") for p in path.split("/"))
                or path.casefold() in seen or not isinstance(pair, dict)
                or set(pair) != {"previous_sha256", "next_sha256"}
                or pair["previous_sha256"] == pair["next_sha256"]
                or any(v is not None and (not isinstance(v, str) or not SHA.fullmatch(v))
                       for v in pair.values())):
            return False
        seen.add(path.casefold())
    return True


def _r7_component_evidence_shape(evidence):
    def pin(value):
        return isinstance(value, str) and SHA.fullmatch(value) is not None
    if (not isinstance(evidence, dict)
            or set(evidence) != {"kind", "source_delta_sha256", "proofs", "transition_scope"}
            or evidence["kind"] != _R7_COMPONENT_EVIDENCE_KIND
            or not pin(evidence["source_delta_sha256"])
            or not isinstance(evidence["proofs"], dict)
            or set(evidence["proofs"]) != PROOFS - {_R7_CAS_PROOF_ID}):
        return False
    for row in evidence["proofs"].values():
        if (not isinstance(row, dict)
                or set(row) != {"mode", "sha256", "code_sha256", "strategy_sha256"}
                or row["mode"] not in ("RETAINED", "CURRENT_ORIGINAL")
                or not all(pin(row[k]) for k in ("sha256", "code_sha256", "strategy_sha256"))):
            return False
    scope = evidence["transition_scope"]
    return (isinstance(scope, dict) and set(scope) == {"mode", "sha256"}
            and scope["mode"] in ("RETAINED_NORMAL_SCOPE", "RETAINED_PRIOR_SCOPE", "CURRENT_ORIGINAL")
            and pin(scope["sha256"]))


def _r7_component_review_error(evidence, delta, review, results, log_sha):
    """One external review covers every actual changed component for all six proofs.

    A retained envelope is permitted only with unchanged physical/Cloud contract
    and concrete current regression where affected. A changed contract requires
    a separately validated current original. A schema never issues authority.
    """
    if not _r7_manifest_delta_well_formed(delta) or not _r7_component_evidence_shape(evidence):
        return "invalid component evidence"
    if evidence["source_delta_sha256"] != _routine_digest(delta):
        return "component delta mismatch"
    try:
        scope = review["affected_component_scope_review"]
        if (not isinstance(scope, dict) or scope.get("kind") != _R7_COMPONENT_REVIEW_KIND
                or scope.get("evidence_sha256") != _routine_digest(evidence)
                or scope.get("source_delta_sha256") != evidence["source_delta_sha256"]
                or scope.get("no_unresolved_security_or_integrity_violation") is not True
                or scope.get("original_positions_journal_ack_continuity_verified") is not True
                or scope.get("single_writer_safety_verified") is not True
                or scope.get("paper_only_safeguards_verified") is not True
                or scope.get("strategy_semantics_unchanged_or_existing_authority_verified") is not True
                or not isinstance(scope.get("strategy_scope_reason"), str)
                or not 8 <= len(scope["strategy_scope_reason"].strip()) <= 2000
                or not isinstance(scope.get("proof_reviews"), dict)
                or set(scope["proof_reviews"]) != PROOFS):
            return "independent complete affected-scope review missing"
        choices = dict(evidence["proofs"], **{_R7_CAS_PROOF_ID: evidence["transition_scope"]})
        for name, choice in choices.items():
            item = scope["proof_reviews"][name]
            fresh = choice["mode"] == "CURRENT_ORIGINAL"
            if (not isinstance(item, dict) or item.get("mode") != choice["mode"]
                    or item.get("verified_evidence_sha256") != choice["sha256"]
                    or item.get("verified_regression_output_sha256") != log_sha
                    or type(item.get("physical_cloud_contract_unchanged")) is not bool
                    or (not fresh and item["physical_cloud_contract_unchanged"] is not True)
                    or not isinstance(item.get("changed_components"), dict)
                    or set(item["changed_components"]) != set(delta)):
                return "incomplete independent proof scope: " + name
            for path, entry in item["changed_components"].items():
                if (not isinstance(entry, dict)
                        or set(entry) != {"disposition", "reason", "test_ids"}
                        or not isinstance(entry["reason"], str)
                        or not 8 <= len(entry["reason"].strip()) <= 500
                        or not isinstance(entry["test_ids"], list)
                        or any(not isinstance(x, str) or x not in results for x in entry["test_ids"])
                        or len(set(entry["test_ids"])) != len(entry["test_ids"])):
                    return "component review lacks exact evidence: " + path
                disposition = entry["disposition"]
                if disposition == "TARGETED_REGRESSION_PASS":
                    if not entry["test_ids"]:
                        return "targeted regression requires actual test IDs: " + path
                elif disposition == "CURRENT_ORIGINAL_PROOF":
                    if not fresh or entry["test_ids"]:
                        return "current original required: " + path
                elif disposition != "UNAFFECTED_CONTRACT" or entry["test_ids"]:
                    return "unresolved component disposition: " + path
            if (fresh and item["physical_cloud_contract_unchanged"] is False
                    and not any(x["disposition"] == "CURRENT_ORIGINAL_PROOF"
                                for x in item["changed_components"].values())):
                return "changed physical/Cloud contract lacks current proof: " + name
    except (AttributeError, KeyError, TypeError, ValueError):
        return "invalid independent component scope review"
    return None


def _r7_component_read(path, base, limit, pin=None):
    path, base = Path(path), Path(base)
    if (not path.is_file() or not path.resolve(strict=True).is_relative_to(base.resolve(strict=True))
            or any(p.is_symlink() or getattr(p, "is_junction", lambda: False)()
                   for p in (path, *path.parents)) or not 1 <= path.stat().st_size <= limit):
        raise ValueError("unsafe component evidence path")
    with path.open("rb") as stream:
        raw = stream.read(limit + 1)
    if not 1 <= len(raw) <= limit or (pin is not None and hashlib.sha256(raw).hexdigest() != pin):
        raise ValueError("component evidence digest mismatch")
    return raw


def _r7_component_inventory(stage, identity):
    stage = Path(stage)
    raw = _r7_component_read(stage / "v3-paper-inactive-source-manifest.json", stage,
                             131072, identity["manifest_sha256"])
    manifest = json.loads(raw)
    rows = manifest["source_manifest"]
    if manifest["source_git_sha"] != identity["repo_sha"] or not 20 <= len(rows) <= 256:
        raise ValueError("component inventory identity mismatch")
    out, seen = {}, set()
    for row in rows:
        rel, pin = row["relative_path"], row["sha256"]
        if (not isinstance(rel, str) or not re.fullmatch(r"[A-Za-z0-9_./-]{1,240}", rel)
                or any(p in ("", ".", "..") for p in rel.split("/"))
                or rel.casefold() in seen or not isinstance(pin, str) or not SHA.fullmatch(pin)):
            raise ValueError("component inventory path mismatch")
        _r7_component_read(stage / rel, stage, 1048576, pin)
        seen.add(rel.casefold())
        out[rel] = pin
    return out


def _r7_component_prior_proof(prior, name, stage):
    """Provenance is carried by the exact prior CMS-bound packet, not filenames.

    Legacy originals keep their exact historical pins. New evidence is carried
    forward by the signed packet's original-proof identity, never relabelled.
    """
    row = next(r for r in prior["experimental_paper_technical_proofs"] if r["id"] == name)
    if row["status"] != "VERIFIED_PHYSICAL_OR_CLOUD_E2E":
        raise ValueError("prior proof not accepted")
    evidence = prior.get("affected_component_evidence")
    if evidence is not None:
        if not _r7_component_evidence_shape(evidence):
            raise ValueError("prior component evidence malformed")
        choice = evidence["proofs"][name]
        if choice["sha256"] != row["sha256"]:
            raise ValueError("prior component original mismatch")
        return dict(choice, mode="RETAINED")
    if row["sha256"] != _R7_ROUTINE_ORIGINALS[name]:
        raise ValueError("legacy original envelope mismatch")
    if name in _SAME_SERIES_RETAINED_ORIGINALS:
        anchor_stage = Path(stage).parent / ("V3Paper-INACTIVE-" + _R7_FAILED_ACTIVATION_ANCHOR["repo_sha"][:12])
        _r7_component_inventory(anchor_stage, _R7_FAILED_ACTIVATION_ANCHOR)
        pins = _pr692_original_proof_pins(pr699=True, postcas_reuse=True, stage_root=anchor_stage)
        if pins is None:
            raise ValueError("legacy original provenance not verified")
    else:
        pins = (_R7_FAILED_ACTIVATION_RUNTIME["bundle_sha256"],
                _R7_FAILED_ACTIVATION_RUNTIME["strategy_sha256"])
    return dict(mode="RETAINED", sha256=row["sha256"], code_sha256=pins[0], strategy_sha256=pins[1])


def _r7_current_component_proof_error(name, raw, successor, prior_sha):
    """A fresh envelope cannot be a historical proof with a new outer label."""
    if hashlib.sha256(raw).hexdigest() == prior_sha:
        return "current proof repeats prior original"
    error = _evidence_content_error(name, raw, expected_code_sha=successor["bundle_sha256"],
                                    expected_strategy_sha=successor["strategy_sha256"], free_rule=True)
    if error:
        return error
    try:
        for source in json.loads(raw)["source_originals"]:
            if source["origin"] not in PROOF_ORIGINS[name] or source["origin"] == "WORK":
                continue
            record = source["original_record"]
            if (record.get("current_runtime_binding") != successor
                    and not (record.get("release_commit") == successor["repo_sha"]
                             and record.get("code_fingerprint_sha256") == successor["bundle_sha256"]
                             and record.get("strategy_fingerprint_sha256") == successor["strategy_sha256"])):
                return "fresh original missing exact current runtime: " + source["origin"]
    except (AttributeError, KeyError, TypeError, ValueError):
        return "invalid current component proof"
    return None


def _r7_component_review_template(request, request_pin, log_sha):
    """Prepare exact review inputs, never a successful review or authorization."""
    evidence = request["affected_component_evidence"]
    delta = request["source_delta"]
    choices = dict(evidence["proofs"], **{_R7_CAS_PROOF_ID: evidence["transition_scope"]})
    scope = dict(kind=_R7_COMPONENT_REVIEW_KIND, evidence_sha256=_routine_digest(evidence),
                 source_delta_sha256=evidence["source_delta_sha256"],
                 no_unresolved_security_or_integrity_violation=None,
                 original_positions_journal_ack_continuity_verified=None,
                 single_writer_safety_verified=None, paper_only_safeguards_verified=None,
                 strategy_semantics_unchanged_or_existing_authority_verified=None,
                 strategy_scope_reason="", proof_reviews={})
    for name, choice in choices.items():
        scope["proof_reviews"][name] = dict(
            mode=choice["mode"], verified_evidence_sha256=choice["sha256"],
            verified_regression_output_sha256=log_sha, physical_cloud_contract_unchanged=None,
            changed_components={p: dict(disposition="PENDING", reason="", test_ids=[]) for p in delta})
    review = dict(kind="V3_ROUTINE_INDEPENDENT_ORIGINAL_REVIEW_V1", review_request_sha256=request_pin,
                  transition=request["transition"], source_id=None, observed_at_utc=None,
                  fixture_only=None, real_e2e_fixture_only=None, production_mutated=None,
                  real_money_actions=None, dry_run_only=None,
                  independent_original_receipts_verified=None, same_series_transition_reviewed=None,
                  retained_scope_reuse_reviewed=None,
                  retained_normal_scope_packet_sha256=request["retained_normal_scope_packet_sha256"],
                  retained_normal_scope_proof_sha256=request["retained_normal_scope_proof_sha256"],
                  verified_receipt_sha256={k: _routine_digest(request[v]) for k, v in (
                      ("MINIPC_PHYSICAL", "host"), ("SUPABASE_CLOUD", "cloud"))},
                  affected_component_scope_review=scope)
    failure = request["host"]["current_native_observation"].get("failed_predecessor_recovery")
    if failure is not None:
        review["failed_predecessor_resolution"] = dict(
            observation_sha256=failure["observation_sha256"], heartbeat_sha256=failure["heartbeat_sha256"],
            readback_error_sha256=failure["readback_error_sha256"],
            successor_repo_sha=request["transition"]["next"]["repo_sha"],
            disposition="PENDING", actual_failure_cause_verified=None,
            no_unresolved_security_or_integrity_violation=None,
            original_positions_journal_ack_continuity_verified=None,
            failed_predecessor_restart_forbidden=None, reason="")
    return review


def _r7_component_transition_originals(stage, root, transition, scope):
    """Read either the accepted original dry run or a fresh real envelope.

    The current actual Host/Cloud observation is still collected separately.
    No generated current physical test or generated independent review.
    """
    if scope["mode"] == "RETAINED_NORMAL_SCOPE":
        if scope["sha256"] != _R7_FAILED_ACTIVATION_PACKET_SHA256:
            raise ValueError("historical normal transition anchor mismatch")
        normal_root = Path(stage).parent / ("V3R7-NACHWEISE-" + _R7_FAILED_ACTIVATION_RUNTIME["repo_sha"][:12])
        raw = _r7_component_read(normal_root / "release-packet.VALIDATED-NOT-SIGNED.json",
                                 normal_root, 65536, scope["sha256"])
        prior = json.loads(raw)
        if prior["same_series_runtime_transition"]["next"] != _R7_FAILED_ACTIVATION_RUNTIME:
            raise ValueError("historical normal scope mismatch")
        row = next(r for r in prior["experimental_paper_technical_proofs"] if r["id"] == _R7_CAS_PROOF_ID)
        rel = row["evidence_path"]
        if (not isinstance(rel, str) or not rel.startswith("research/")
                or any(p in ("", ".", "..") for p in rel.split("/"))
                or row["status"] != "VERIFIED_PHYSICAL_OR_CLOUD_E2E"):
            raise ValueError("historical normal scope path mismatch")
        proof_raw = _r7_component_read(normal_root / rel, normal_root / "research", 65536, row["sha256"])
        source_transition = prior["same_series_runtime_transition"]
        normal_packet_pin = scope["sha256"]
    else:
        proof_raw = _r7_component_read(Path(root) / ("research/routine-transition-original-" + scope["sha256"] + ".json"),
                                       Path(root) / "research", 65536, scope["sha256"])
        if scope["mode"] == "CURRENT_ORIGINAL":
            # Fresh proof is the existing three-original same-series envelope.
            # It is validated as a dry run, never as the current signed start.
            fresh_packet = dict(same_series_runtime_transition=transition,
                                code_fingerprint_sha256=transition["next"]["bundle_sha256"],
                                strategy_fingerprint_sha256=transition["next"]["strategy_sha256"],
                                affected_component_evidence={})
            error = _same_series_runtime_transition_error(_R7_CAS_PROOF_ID, proof_raw, fresh_packet,
                                                           transition["series_id"])
            if error:
                raise ValueError(error)
            source_transition = transition
            normal_packet_pin = None
        else:
            # The exact prior CMS-bound packet must have accepted this same
            # original digest. Keep the actual original transition unchanged.
            prior_raw = _r7_component_read(Path(root) / "research/same-series-previous-release-packet.json",
                                           Path(root) / "research", 65536,
                                           transition["previous_release_packet_sha256"])
            prior = json.loads(prior_raw)
            prior_evidence = prior.get("affected_component_evidence")
            if (not _r7_component_evidence_shape(prior_evidence)
                    or prior_evidence["transition_scope"]["mode"] not in ("CURRENT_ORIGINAL", "RETAINED_PRIOR_SCOPE")
                    or prior_evidence["transition_scope"]["sha256"] != scope["sha256"]
                    or prior["same_series_runtime_transition"]["next"] != transition["previous"]):
                raise ValueError("retained current transition original was not prior approved")
            source_transition = json.loads(proof_raw)["source_originals"][0]["original_record"]["transition"]
            if (not isinstance(source_transition, dict)
                    or source_transition.get("kind") != "V3_SAME_SERIES_RUNTIME_TRANSITION_V1"
                    or source_transition.get("series_id") != transition["series_id"]):
                raise ValueError("retained current transition original scope mismatch")
            normal_packet_pin = transition["previous_release_packet_sha256"]
    proof = json.loads(proof_raw)
    originals = {row["origin"]: row for row in proof["source_originals"]}
    if (proof["kind"] != PROOF_KIND or proof["proof_id"] != _R7_CAS_PROOF_ID
            or proof["fixture_only"] is not False or proof["real_e2e_fixture_only"] is not False
            or len(proof["source_originals"]) != 3
            or set(originals) != {"MINIPC_PHYSICAL", "SUPABASE_CLOUD", "WORK"}):
        raise ValueError("transition source envelope incomplete")
    for row in originals.values():
        if (_routine_digest(row["original_record"]) != row["original_sha256"]
                or row["original_record"]["transition"] != source_transition):
            raise ValueError("transition original digest mismatch")
    old_review = originals["WORK"]["original_record"]
    if (old_review["independent_original_receipts_verified"] is not True
            or old_review["same_series_transition_reviewed"] is not True
            or old_review["verified_receipt_sha256"] != {
                k: originals[k]["original_sha256"] for k in ("MINIPC_PHYSICAL", "SUPABASE_CLOUD")}):
        raise ValueError("transition independent originals incomplete")
    return originals, normal_packet_pin, hashlib.sha256(proof_raw).hexdigest()


def _r7_review_exempt_readback_failure(native, failure, transition):
    """Recognize the existing read-only timeout recovery from exact originals."""
    import base64

    if _r7_original_bound_failure_error(native, failure, transition) is not None:
        return False
    try:
        observation = json.loads(base64.b64decode(native["failed_observation_original_b64"], validate=True))
        heartbeat = json.loads(base64.b64decode(native["failed_heartbeat_original_b64"], validate=True))
        error = json.loads(base64.b64decode(native["failed_error_original_b64"], validate=True))
        details = heartbeat["failure_detail"]
        site = heartbeat["failure_site"]
        return (observation["current_error_correlated"] is True
                and error["terminal_heartbeat_sha256"] == failure["heartbeat_sha256"]
                and error["retry_at_utc"] is None
                and error["paper_only"] is True and error["orders"] is False
                and error["real_money_actions"] is False
                and all(error[key] == heartbeat[key] for key in ("release_repo_sha", "strategy_sha256"))
                and site["file"] == "v3_paper_minipc_native_launcher_v1.py"
                and site["function"] == "authenticated_originalhost_release_provider"
                and re.fullmatch(r"[A-Z0-9_]{1,80}", error["phase"]) is not None
                and heartbeat["cycle_status"] == "HOLD_" + error["phase"] + "_VALUEERROR"
                and details == error["failure"] == {
                    "kind": "ORIGINALHOST_READBACK_FAILURE_V1", "category": "POWERSHELL_TIMEOUT"}
                and error["native"] == {})
    except (AttributeError, KeyError, TypeError, ValueError):
        return False


def _r7_manual_review_exempt(packet, delta, old_stage, stage, native=None):
    """Compare exact staged Python syntax and source positions before reusing scope."""
    transition = packet["same_series_runtime_transition"]
    evidence = packet["affected_component_evidence"]
    if ("failed_predecessor_recovery" in packet
            and not _r7_review_exempt_readback_failure(native, packet["failed_predecessor_recovery"], transition)):
        return False
    if (any(row["mode"] != "RETAINED" for row in evidence["proofs"].values())
            or evidence["transition_scope"]["mode"] not in ("RETAINED_NORMAL_SCOPE", "RETAINED_PRIOR_SCOPE")):
        return False
    if delta and not _r7_manifest_delta_well_formed(delta):
        return False
    # These staged analysis entry points run outside the Paper writer. Verify
    # their absence from both actual native import closures before reuse.
    analysis_paths = delta.keys() & {
        "tools/r7_strategy/R7-Originaldaten-Vergleich-v2.py",
        "tools/r7_strategy/R7-Paper-Wirtschaftsreplay.py",
        "tools/r7_strategy/R7-Paper-Lernvergleich-v3.py",
    }
    if analysis_paths:
        for root in (old_stage, stage):
            closure = assess_v3_native_source_import_closure(root)
            if (closure["static_local_import_closure_complete"] is not True
                    or any(row[0] in analysis_paths for row in closure["candidate_transitive_files"])):
                return False
    for path, pair in delta.items():
        if path in analysis_paths and all(pair.values()):
            continue
        if (not path.endswith(".py")
                or path in {"tools/v3_experimental_paper_technical_gate.py", "tools/paper_series_transition_guard.py"}
                or not all(pair.values())):
            return False
        try:
            before = _r7_component_read(old_stage / path, old_stage, 1048576, pair["previous_sha256"])
            after = _r7_component_read(stage / path, stage, 1048576, pair["next_sha256"])
            left = ast.parse(before, filename=path, type_comments=True)
            right = ast.parse(after, filename=path, type_comments=True)
            if ast.dump(left, include_attributes=True) != ast.dump(right, include_attributes=True):
                return False
        except (OSError, SyntaxError, ValueError):
            return False
    return True


def _r7_component_scope_error(root, packet, series, by_id):
    """Validate the entire new evidence-scoped route, including the CAS proof.

    The existing native preflight authenticates prior CMS, exact external WORK
    comment and current independent reader CMS before any effectful phase.
    """
    try:
        import base64
        root = Path(root)
        research = root / "research"
        evidence = packet["affected_component_evidence"]
        transition = packet["same_series_runtime_transition"]
        previous, successor = transition["previous"], transition["next"]
        if (not _r7_component_evidence_shape(evidence)
                or not _r7_routine_scope_requested(packet, series)
                or packet.get("primary_decision_route") != FREE_RULE_ROUTE
                or "historical_proof_reuse" in packet):
            return "invalid evidence-scoped packet"
        stage = Path(__file__).absolute().parent.parent
        old_stage = stage.parent / ("V3Paper-INACTIVE-" + previous["repo_sha"][:12])
        old_raw = _r7_component_read(research / "same-series-previous-release-packet.json",
                                     research, 65536, transition["previous_release_packet_sha256"])
        prior = json.loads(old_raw)
        if (old_raw != _routine_canonical(prior) or _r7_routine_anchor(prior, transition, series) is None
                or prior.get("primary_decision_route") != FREE_RULE_ROUTE
                or prior.get("code_fingerprint_sha256") != previous["bundle_sha256"]
                or prior.get("strategy_fingerprint_sha256") != previous["strategy_sha256"]
                or prior.get("strategy_revision") != packet.get("strategy_revision")
                or prior.get("paper_only") is not True or prior.get("real_money_actions") is not False):
            return "exact original signed predecessor packet required"
        a, b = _r7_component_inventory(old_stage, previous), _r7_component_inventory(stage, successor)
        delta = {p: {"previous_sha256": a.get(p), "next_sha256": b.get(p)}
                 for p in sorted(set(a) | set(b)) if a.get(p) != b.get(p)}
        exempt = packet.get("routine_manual_review_exempt") is True
        if (not exempt and not _r7_manifest_delta_well_formed(delta)) or _routine_digest(delta) != evidence["source_delta_sha256"]:
            return "actual complete source delta mismatch"
        for name, choice in evidence["proofs"].items():
            if by_id[name]["status"] != "VERIFIED_PHYSICAL_OR_CLOUD_E2E" or by_id[name]["sha256"] != choice["sha256"]:
                return "selected proof row mismatch: " + name
            if choice["mode"] == "RETAINED":
                if choice != _r7_component_prior_proof(prior, name, stage):
                    return "retained original provenance mismatch: " + name
            else:
                if (choice["code_sha256"] != successor["bundle_sha256"]
                        or choice["strategy_sha256"] != successor["strategy_sha256"]):
                    return "current original runtime mismatch: " + name
                prior_row = next(r for r in prior["experimental_paper_technical_proofs"] if r["id"] == name)
                raw = _r7_component_read(root / by_id[name]["evidence_path"], research, 65536, choice["sha256"])
                error = _r7_current_component_proof_error(name, raw, successor, prior_row["sha256"])
                if error:
                    return error
        cas = by_id[_R7_CAS_PROOF_ID]
        cas_raw = _r7_component_read(root / cas["evidence_path"], research, 65536, cas["sha256"])
        error = _same_series_runtime_transition_error(_R7_CAS_PROOF_ID, cas_raw, packet, series)
        if error:
            return error
        rp = packet.get("routine_review_request_sha256")
        if not isinstance(rp, str) or not SHA.fullmatch(rp):
            return "exact component review request pin missing"
        request_raw = _r7_component_read(research / ("routine-current-transition-originals-" + rp + ".json"), research, 65536, rp)
        request = json.loads(request_raw)
        if (request_raw != _routine_canonical(request) or request.get("transition") != transition
                or request.get("source_delta") != delta or request.get("affected_component_evidence") != evidence):
            return "exact transition request binding required"
        if exempt and _routine_canonical(_routine_original_envelope(request, None)) != cas_raw:
            return "exact native and Cloud envelope required"
        if not exempt:
            review_raw = _r7_component_read(research / ("routine-current-review-" + rp + ".json"), research, 65536)
            review = json.loads(review_raw)
            source = json.loads(_r7_component_read(research / ("routine-current-review-" + rp + ".source.json"), research, 4096))
            cid = str(source.get("comment_id", ""))
            if (source.get("kind") != "V3_ROUTINE_INDEPENDENT_REVIEW_SOURCE_V1"
                    or source.get("review_request_sha256") != rp
                    or source.get("review_sha256") != hashlib.sha256(review_raw).hexdigest()
                    or not re.fullmatch(r"[1-9][0-9]{0,18}", cid)
                    or source.get("original_review_url") !=
                        "https://github.com/hoffmannherdecke/kraken-eur-scanner/issues/353#issuecomment-" + cid
                    or _routine_canonical(_routine_original_envelope(request, review)) != cas_raw):
                return "exact external independent component review source incomplete"
        host, cloud = request["host"], request["cloud"]
        observation_pin = request["current_observation_sha256"]
        if not isinstance(observation_pin, str) or not SHA.fullmatch(observation_pin):
            return "current observation digest missing"
        combined = json.loads(_r7_component_read(root / ("current-pretransition-" + observation_pin + ".json"),
                                                 root, 16384, observation_pin))
        for key, prefix, pin, extension, limit in (
            ("current_native_original_b64", "native-pretransition-", host["current_native_observation_sha256"], ".json", 49152),
            ("current_reader_original_b64", "cloud-pretransition-", cloud["current_reader_sha256"], ".json", 4096),
            ("current_reader_cms_original_b64", "cloud-pretransition-", cloud["current_reader_cms_sha256"], ".cms", 32768),
        ):
            if not isinstance(pin, str) or not SHA.fullmatch(pin):
                return "current original digest missing"
            original = _r7_component_read(root / (prefix + pin + extension), root, limit, pin)
            if base64.b64decode(request[key], validate=True) != original:
                return "current original bytes differ"
        native = json.loads(base64.b64decode(request["current_native_original_b64"], validate=True))
        reader = json.loads(base64.b64decode(request["current_reader_original_b64"], validate=True))
        # A valid independent review remains usable when the same scope
        # could also qualify without one.
        if exempt and not _r7_manual_review_exempt(packet, delta, old_stage, stage, native):
            return "manual-review exemption does not match actual staged scope"
        failed = "failed_predecessor_recovery" in packet
        if (combined.get("kind") != "V3_ROUTINE_CURRENT_PRETRANSITION_OBSERVATIONS_V1"
                or combined.get("release_commit") != successor["repo_sha"]
                or combined.get("native_observation_sha256") != host["current_native_observation_sha256"]
                or combined.get("independent_cloud_reader_sha256") != cloud["current_reader_sha256"]
                or combined.get("independent_cloud_cms_sha256") != cloud["current_reader_cms_sha256"]
                or combined.get("independent_cloud_reader_verified") is not True
                or combined.get("current_readonly_identity_verified") is not True
                or combined.get("production_mutated") is not False or combined.get("real_money_actions") is not False
                or native != host["current_native_observation"] or reader != cloud["current_independent_reader"]
                or native.get("kind") != "V3_ROUTINE_CURRENT_NATIVE_PRETRANSITION_READBACK_V1"
                or native.get("computer_name") != "MINI-PC"
                or native.get("proposed_release_commit") != successor["repo_sha"]
                or native.get("series_id") != series or native.get("observed_active_runtime") != previous
                or native.get("prior_signed_packet_sha256") != transition["previous_release_packet_sha256"]
                or native.get("production_mutated") is not False or native.get("real_money_actions") is not False
                or native.get("physical_stop_or_restore_reperformed") is not False
                or (not failed and (native.get("writer_state") != "Running"
                                    or type(native.get("writer_pid")) is not int or native["writer_pid"] <= 0))
                or (failed and (native.get("writer_state") != "Ready" or native.get("writer_pid") != 0))
                or reader.get("kind") != "V3_PAPER_RELEASE_EPOCH_READER_V1"
                or reader.get("state") != "CAS_COMMITTED_EXACT_SUCCESSOR_SINGLE_ACTIVE"
                or reader.get("release_id") != combined.get("release_id")
                or reader.get("successor_series_id") != series
                or reader.get("plan_sha256") != native.get("previous_plan_sha256")
                or any(reader.get(k) != previous[k] for k in ("repo_sha", "bundle_sha256", "strategy_sha256"))):
            return "current original host/Cloud identity incomplete"
        def stamp(value):
            v = datetime.fromisoformat(value.replace("Z", "+00:00"))
            if v.utcoffset() is None:
                raise ValueError("timezone missing")
            return v
        ht, ct = native["observed_at_utc"], reader["observed_at_utc"]
        if (ht != combined["host_observed_at_utc"] or ct != combined["cloud_observed_at_utc"]
                or ht != host["observed_at_utc"] or ct != cloud["observed_at_utc"]
                or abs((stamp(ht) - stamp(ct)).total_seconds()) > 90
                or (not failed and not -30 <= (stamp(ht) - stamp(native["heartbeat_at_utc"])).total_seconds() <= 180)):
            return "current original observation chronology mismatch"
        originals, old_packet_pin, old_proof_pin = _r7_component_transition_originals(
            stage, root, transition, evidence["transition_scope"])
        fresh = evidence["transition_scope"]["mode"] == "CURRENT_ORIGINAL"
        if (request.get("retained_normal_scope_packet_sha256") != old_packet_pin
                or request.get("retained_normal_scope_proof_sha256") != old_proof_pin
                or host.get("historical_tests_reperformed") is not fresh
                or cloud.get("historical_tests_reperformed") is not fresh):
            return "transition evidence scope mismatch"
        # Verify the actual original test flags, not merely the new summary.
        for origin, record, keys in (
            ("MINIPC_PHYSICAL", host, _R7_COMPONENT_HOST_CHECKS),
            ("SUPABASE_CLOUD", cloud, _R7_COMPONENT_CLOUD_CHECKS),
        ):
            original = originals[origin]["original_record"]
            if any(original.get(k) is not True or record.get(k) is not True for k in keys):
                return "transition safety original incomplete"
        lograw = _r7_component_read(research / "routine-current-regression.txt", research, 262144)
        meta = json.loads(_r7_component_read(research / "routine-current-regression-source.json", research, 4096))
        log_sha = hashlib.sha256(lograw).hexdigest()
        log = lograw.decode("utf-8")
        counts = re.findall(r"(?m)^Ran (\d+) tests? in [^\r\n]+$", log)
        results = re.findall(r"(?m)^([^\r\n]+) \.\.\. ok[ \t]*\r?$", log)
        modules = _R7_RECOVERY_REGRESSION_MODULES
        if (meta.get("source_commit") != successor["repo_sha"]
                or meta.get("manifest_sha256") != successor["manifest_sha256"]
                or meta.get("output_sha256") != log_sha
                or meta.get("production_mutated") is not False or meta.get("real_money_actions") is not False
                or request.get("actual_regression_output") != log
                or len(counts) != 1 or type(meta.get("tests_run")) is not int
                or meta["tests_run"] != int(counts[0]) or len(results) != int(counts[0])
                or len(set(results)) != len(results) or not re.search(r"(?m)^OK\s*\Z", log)
                or any(not any(re.search(r"\(" + re.escape(m) + r"\.[^)]+\)$", line)
                               for line in results) for m in modules)):
            return "current actual regression output incomplete"
        return None if exempt else _r7_component_review_error(evidence, delta, review, set(results), log_sha)
    except (AttributeError, KeyError, OSError, StopIteration, TypeError, ValueError, OverflowError):
        return "invalid or incomplete affected-component originals"


_R7_COMPONENT_HOST_CHECKS = (
    "original_task_identity_and_source_pins_verified", "previous_signed_release_packet_verified",
    "physical_writer_fence_dry_run_passed", "single_writer_exclusion_tested",
    "precommit_original_backup_verified", "precommit_restore_only_before_cloud_commit_tested",
    "old_supervisor_intake_rearm_fence_tested", "unknown_python_worker_blocks_unclassified",
    "partial_restore_keeps_fence_until_actual_worker_ack",
    "original_positions_journal_and_ack_preserved_tested", "compatible_rollback_runtime_tested",
)
_R7_COMPONENT_CLOUD_CHECKS = (
    "single_active_unique_index_present", "expected_runtime_identity_cas_dry_run_passed",
    "stale_runtime_identity_cas_rejected_tested", "ambiguous_cloud_outcome_quarantines_both_tested",
    "postcommit_no_predecessor_restart_tested",
)


def _r7_routine_scope_requested(packet, series):
    binding = packet.get("same_series_runtime_transition")
    return (packet.get("routine_original_scope_reuse") == _R7_ROUTINE_REUSE_KIND
            and series == "PAPER-V3-20261124T140152Z"
            and isinstance(binding, dict)
            and binding.get("kind") == "V3_SAME_SERIES_RUNTIME_TRANSITION_V1"
            and binding.get("series_id") == series
            and ("affected_component_evidence" in packet
                 or not _r7_failed_activation_parent(binding, series)))

def _r7_routine_anchor(previous_packet, transition, series):
    # The actual original signed predecessor packet is separately required
    # by native preflight. This pure validator cannot authenticate a CMS.
    raw = json.dumps(previous_packet, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    pin = hashlib.sha256(raw).hexdigest()
    prior = previous_packet.get("same_series_runtime_transition")
    if (series != "PAPER-V3-20261124T140152Z"
            or pin != transition.get("previous_release_packet_sha256")
            or "historical_proof_reuse" in previous_packet
            or not isinstance(prior, dict)
            or prior.get("kind") != "V3_SAME_SERIES_RUNTIME_TRANSITION_V1"
            or prior.get("series_id") != series
            or prior.get("next") != transition.get("previous")):
        return None
    if pin == _R7_ROUTINE_FIRST_PARENT_PACKET:
        if prior["next"] != _R7_ROUTINE_FIRST_PARENT:
            return None
    elif (previous_packet.get("routine_original_scope_reuse") != _R7_ROUTINE_REUSE_KIND
          and not _r7_failed_activation_parent(prior, series)):
        # Previously signed legacy recovery successors have the same five
        # immutable scopes. Native preflight authenticates their actual CMS.
        return None
    rows = previous_packet.get("experimental_paper_technical_proofs")
    if (not isinstance(rows, list) or len(rows) != len(PROOFS)
            or {r["id"] for r in rows} != PROOFS):
        return None
    if "affected_component_evidence" in previous_packet:
        evidence = previous_packet["affected_component_evidence"]
        if (not _r7_component_evidence_shape(evidence)
                or any(r.get("sha256") != evidence["proofs"][r["id"]]["sha256"]
                       or r.get("status") != "VERIFIED_PHYSICAL_OR_CLOUD_E2E"
                       for r in rows if r["id"] != _R7_CAS_PROOF_ID)):
            return None
    elif any(r.get("sha256") != _R7_ROUTINE_ORIGINALS[r["id"]]
             for r in rows if r["id"] in _R7_ROUTINE_ORIGINALS):
        return None
    return _R7_FAILED_ACTIVATION_ANCHOR

_SAME_SERIES_RETAINED_MODULES = {
    "V3_REAL_MODEL_COIN_PIT_P4_INPUT_E2E": (
        "tests.test_v3_paper_minipc_selective_tick_v1",
        "tests.test_v3_paper_minipc_one_candidate_v1",
        "tests.test_v3_paper_native_owner_launcher_v1",
        "tests.test_successor_coin_entry_evidence_v1",
        "tests.test_v3_first_pit_presignal_15m_v1",
    ),
    "V3_JOURNAL_REASONS_ERRORS_6H24H_FOLLOWUP_CENSURE": (
        "tests.test_v3_paper_wait_observer_v1",
        "tests.test_v3_paper_mini_cloud_followup_v1",
        "tests.test_v3_paper_missed_opportunity_followup_v1",
        "tests.test_v3_experimental_paper_journal_v1",
        "tests.test_v3_position_lifecycle_integration",
    ),
}


def _same_series_retained_scope_error(root, name, data, packet, series, by_id):
    """Reuse only an independently re-reviewed scope of an original proof.

    The prior signed packet and its actually accepted source-equivalence
    lineage must still validate. A new physical transition witness, complete
    source delta, current bounded regression and independent review bind the
    old envelope to the new release. No historical byte/pin is rewritten,
    no approval is inferred from this schema check. The native owner/CMS
    still authenticates the complete new packet before any operation.
    """
    prefix = name + " retained same-series scope: "
    try:
        recovery = _r7_failed_activation_parent(packet.get("same_series_runtime_transition"), series)
        routine = _r7_routine_scope_requested(packet, series)
        original_sha = hashlib.sha256(data).hexdigest()
        scanner_recovery = recovery and packet["same_series_runtime_transition"]["previous"] == _R7_ROUTINE_FIRST_PARENT
        if (routine or scanner_recovery) and _R7_ROUTINE_ORIGINALS.get(name) != original_sha:
            return prefix + "exact routine original envelope required"
        if ((name not in _SAME_SERIES_RETAINED_ORIGINALS
                and (not (recovery or routine) or name not in PROOFS or name == "V3_SINGLE_WRITER_FENCE_CLOUD_CAS_DRYRUN"))
                or packet.get("primary_decision_route") != FREE_RULE_ROUTE
                or "historical_proof_reuse" in packet
                or (name in _SAME_SERIES_RETAINED_ORIGINALS
                    and original_sha != _SAME_SERIES_RETAINED_ORIGINALS[name])):
            return prefix + "exact original envelope and separate current transition required"

        def bounded(path, limit, base):
            path = Path(path)
            if (not path.is_file() or not path.resolve(strict=True).is_relative_to(base.resolve(strict=True))
                    or any(p.is_symlink() or getattr(p, "is_junction", lambda: False)()
                           for p in (path, *path.parents))
                    or not 1 <= path.stat().st_size <= limit):
                raise ValueError("unsafe retained evidence path")
            raw = path.read_bytes()
            if not 1 <= len(raw) <= limit:
                raise ValueError("retained evidence size changed")
            return raw

        def digest(obj):
            return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":"),
                                               allow_nan=False).encode("utf-8")).hexdigest()

        research = root / "research"
        cas_id = "V3_SINGLE_WRITER_FENCE_CLOUD_CAS_DRYRUN"
        cas_row = by_id[cas_id]
        cas_path = cas_row["evidence_path"]
        if (cas_row.get("status") != "VERIFIED_PHYSICAL_OR_CLOUD_E2E"
                or not isinstance(cas_path, str) or not cas_path.startswith("research/")
                or Path(cas_path).is_absolute() or ".." in Path(cas_path).parts):
            return prefix + "new transition proof row missing"
        cas_raw = bounded(root / cas_path, 65536, research)
        if (hashlib.sha256(cas_raw).hexdigest() != cas_row["sha256"]
                or _same_series_runtime_transition_error(cas_id, cas_raw, packet, series)):
            return prefix + "new independent transition proof incomplete"
        transition = packet["same_series_runtime_transition"]
        previous, successor = transition["previous"], transition["next"]
        originals = {x["origin"]: x for x in json.loads(cas_raw)["source_originals"]}
        host = originals["MINIPC_PHYSICAL"]["original_record"]
        review = originals["WORK"]["original_record"]
        previous_packet = json.loads(bounded(
            research / "same-series-previous-release-packet.json", 65536, research))
        anchor = (_r7_routine_anchor(previous_packet, transition, series) if routine
                  else _retained_same_series_anchor(previous_packet, transition, series))
        if (anchor is None
                or previous_packet.get("primary_decision_route") != FREE_RULE_ROUTE
                or previous_packet.get("code_fingerprint_sha256") != previous["bundle_sha256"]
                or previous_packet.get("strategy_fingerprint_sha256") != previous["strategy_sha256"]
                or previous_packet.get("strategy_revision") != packet.get("strategy_revision")
                or previous_packet.get("paper_only") is not True
                or previous_packet.get("real_money_actions") is not False):
            return prefix + "exact prior signed release packet not retained"
        prior_rows = previous_packet["experimental_paper_technical_proofs"]
        if (not isinstance(prior_rows, list) or len(prior_rows) != len(PROOFS)
                or {r["id"] for r in prior_rows} != PROOFS):
            return prefix + "prior six-proof packet incomplete"
        prior_row = next(r for r in prior_rows if r["id"] == name)
        if (prior_row.get("status") != "VERIFIED_PHYSICAL_OR_CLOUD_E2E"
                or prior_row.get("sha256") != hashlib.sha256(data).hexdigest()):
            return prefix + "original was not the prior approved envelope"

        stage = Path(__file__).absolute().parent.parent
        old_stage = stage.parent / ("V3Paper-INACTIVE-" + previous["repo_sha"][:12])
        marker = "v3-paper-inactive-source-manifest.json"

        def inventory(source, identity):
            raw = bounded(source / marker, 131072, source)
            manifest = json.loads(raw)
            rows = manifest["source_manifest"]
            if (hashlib.sha256(raw).hexdigest() != identity["manifest_sha256"]
                    or manifest["source_git_sha"] != identity["repo_sha"]
                    or not 1 <= len(rows) <= 256):
                raise ValueError("source inventory identity mismatch")
            result = {}
            for row in rows:
                rel, pin = row["relative_path"], row["sha256"]
                if (not isinstance(rel, str) or not re.fullmatch(r"[A-Za-z0-9_./-]+", rel)
                        or rel.startswith("/") or ".." in Path(rel).parts or "//" in rel
                        or rel in result or not isinstance(pin, str) or not SHA.fullmatch(pin)):
                    raise ValueError("source inventory row invalid")
                result[rel] = pin
            return result

        old_inventory, new_inventory = inventory(old_stage, previous), inventory(stage, successor)
        old_gate = old_stage / "tools/v3_experimental_paper_technical_gate.py"
        if hashlib.sha256(bounded(old_gate, 524288, old_stage)).hexdigest() != old_inventory.get(
                "tools/v3_experimental_paper_technical_gate.py"):
            return prefix + "prior actual validator bytes mismatch"
        if name in _SAME_SERIES_RETAINED_ORIGINALS:
            anchor_stage = stage.parent / ("V3Paper-INACTIVE-" + anchor["repo_sha"][:12])
            if anchor_stage != old_stage:
                anchor_inventory = inventory(anchor_stage, anchor)
                anchor_gate = anchor_stage / "tools/v3_experimental_paper_technical_gate.py"
                if hashlib.sha256(bounded(anchor_gate, 524288, anchor_stage)).hexdigest() != anchor_inventory.get(
                        "tools/v3_experimental_paper_technical_gate.py"):
                    return prefix + "original anchor validator bytes mismatch"
            pins = _pr692_original_proof_pins(pr699=True, postcas_reuse=True, stage_root=anchor_stage)
        else:
            # PR808 already verified this exact envelope against its own runtime.
            # The prior packet hash, original proof row and actual current delta
            # remain mandatory; no source or proof byte is rewritten.
            original_runtime = (_R7_FAILED_ACTIVATION_RUNTIME
                                if routine or scanner_recovery or previous in (_R7_SECOND_FAILED_ACTIVATION_RUNTIME,
                                                _R7_THIRD_FAILED_ACTIVATION_RUNTIME,
                                                _R7_FOURTH_FAILED_ACTIVATION_RUNTIME,
                                                _R7_FIFTH_FAILED_RUNTIME) else previous)
            pins = (original_runtime["bundle_sha256"], original_runtime["strategy_sha256"])
        if pins is None or _evidence_content_error(name, data, expected_code_sha=pins[0],
                                                    expected_strategy_sha=pins[1], free_rule=True):
            return prefix + "original scoped provenance not verified against prior stage"

        delta = {p: {"previous_sha256": old_inventory.get(p), "next_sha256": new_inventory.get(p)}
                 for p in sorted(set(old_inventory) | set(new_inventory))
                 if old_inventory.get(p) != new_inventory.get(p)}
        if not delta:
            return prefix + "runtime transition requires actual source delta"
        if routine:
            allowed = (_r7_original_bound_recovery_delta_allowed(delta)
                       if "failed_predecessor_recovery" in packet else _r7_routine_delta_allowed(delta))
            if not allowed:
                return prefix + "routine proof retention outside reviewed operational source scopes"
        required_delta = (_R7_SECOND_RECOVERY_REQUIRED_DELTA
                          if previous in (_R7_SECOND_FAILED_ACTIVATION_RUNTIME,
                                          _R7_THIRD_FAILED_ACTIVATION_RUNTIME)
                          else _R7_RECOVERY_REQUIRED_DELTA)
        allowed_delta = (_R7_SECOND_RECOVERY_ALLOWED_DELTA
                         if previous in (_R7_SECOND_FAILED_ACTIVATION_RUNTIME,
                                          _R7_THIRD_FAILED_ACTIVATION_RUNTIME)
                         else _R7_RECOVERY_ALLOWED_DELTA)
        if previous == _R7_FOURTH_FAILED_ACTIVATION_RUNTIME:
            required_delta = _R7_FOURTH_RECOVERY_REQUIRED_DELTA
            allowed_delta = _R7_FOURTH_RECOVERY_ALLOWED_DELTA
        if previous == _R7_FIFTH_FAILED_RUNTIME:
            required_delta = _R7_FIFTH_RECOVERY_REQUIRED_DELTA
            allowed_delta = _R7_FIFTH_RECOVERY_ALLOWED_DELTA
        if scanner_recovery:
            required_delta = _R7_SCANNER_RECOVERY_REQUIRED_DELTA
            allowed_delta = _R7_SCANNER_RECOVERY_ALLOWED_DELTA
            if not _r7_scanner_recovery_delta_allowed(delta):
                return prefix + "PR820 scanner recovery source scope mismatch"
        if recovery and (not required_delta.issubset(delta)
                or not set(delta).issubset(allowed_delta)
                or any(not delta[p]["previous_sha256"] or not delta[p]["next_sha256"]
                       for p in required_delta)):
            return prefix + "failed activation recovery is limited to the exact affected source scopes"
        delta_sha = digest(delta)
        if routine:
            # The routine adapter cannot self-certify its independent review.
            # Bind the actual original WORK record and the separate source
            # receipt. Native preflight also rereads that exact comment and
            # mathematically verifies the original reader CMS.
            import base64
            request_raw = bounded(research / "routine-current-transition-originals.json", 65536, research)
            request = json.loads(request_raw)
            review_raw = bounded(research / "routine-current-review.json", 65536, research)
            source = json.loads(bounded(research / "routine-current-review.source.json", 4096, research))
            rp = hashlib.sha256(request_raw).hexdigest()
            cid = str(source.get("comment_id", ""))
            if (request_raw != _routine_canonical(request)
                    or request.get("transition") != transition or request.get("source_delta") != delta
                    or json.loads(review_raw) != review
                    or source.get("kind") != "V3_ROUTINE_INDEPENDENT_REVIEW_SOURCE_V1"
                    or source.get("review_request_sha256") != rp
                    or source.get("review_sha256") != hashlib.sha256(review_raw).hexdigest()
                    or not re.fullmatch(r"[1-9][0-9]{0,18}", cid)
                    or source.get("original_review_url") !=
                        "https://github.com/hoffmannherdecke/kraken-eur-scanner/issues/353#issuecomment-" + cid
                    or _routine_canonical(_routine_original_envelope(request, review)) != cas_raw):
                return prefix + "exact external independent review source incomplete"
            cloud = originals["SUPABASE_CLOUD"]["original_record"]
            observation_pin = request["current_observation_sha256"]
            if not isinstance(observation_pin, str) or not SHA.fullmatch(observation_pin):
                return prefix + "current observation digest missing"
            combined_raw = bounded(root / ("current-pretransition-" + observation_pin + ".json"), 16384, root)
            if hashlib.sha256(combined_raw).hexdigest() != observation_pin:
                return prefix + "current observation original digest mismatch"
            combined = json.loads(combined_raw)
            for record_key, prefix_name, pin, extension, limit in (
                ("current_native_original_b64", "native-pretransition-", host["current_native_observation_sha256"], ".json", 49152),
                ("current_reader_original_b64", "cloud-pretransition-", cloud["current_reader_sha256"], ".json", 4096),
                ("current_reader_cms_original_b64", "cloud-pretransition-", cloud["current_reader_cms_sha256"], ".cms", 32768),
            ):
                if not isinstance(pin, str) or not SHA.fullmatch(pin):
                    return prefix + "current original digest missing"
                original_raw = bounded(root / (prefix_name + pin + extension), limit, root)
                if (hashlib.sha256(original_raw).hexdigest() != pin
                        or base64.b64decode(request[record_key], validate=True) != original_raw):
                    return prefix + "current original bytes differ"
            if (combined.get("native_observation_sha256") != host["current_native_observation_sha256"]
                    or combined.get("independent_cloud_reader_sha256") != cloud["current_reader_sha256"]
                    or combined.get("independent_cloud_cms_sha256") != cloud["current_reader_cms_sha256"]
                    or combined.get("independent_cloud_reader_verified") is not True
                    or combined.get("current_readonly_identity_verified") is not True
                    or json.loads(base64.b64decode(request["current_native_original_b64"], validate=True)) != host["current_native_observation"]
                    or json.loads(base64.b64decode(request["current_reader_original_b64"], validate=True)) != cloud["current_independent_reader"]
                    or request.get("retained_normal_scope_packet_sha256") != _R7_FAILED_ACTIVATION_PACKET_SHA256
                    or host.get("historical_tests_reperformed") is not False
                    or cloud.get("historical_tests_reperformed") is not False):
                return prefix + "current observation or retained normal scope incomplete"
            meta = json.loads(bounded(research / "routine-current-regression-source.json", 4096, research))
            if (meta.get("source_commit") != successor["repo_sha"]
                    or meta.get("manifest_sha256") != successor["manifest_sha256"]
                    or meta.get("output_sha256") != host["retained_scope_regressions"][name]["output_sha256"]
                    or meta.get("tests_run") != host["retained_scope_regressions"][name]["tests_run"]
                    or meta.get("production_mutated") is not False or meta.get("real_money_actions") is not False):
                return prefix + "current regression source binding incomplete"
        regression = host["retained_scope_regressions"][name]
        modules = (_R7_RECOVERY_REGRESSION_MODULES if recovery or routine else _SAME_SERIES_RETAINED_MODULES[name])
        if (regression.get("kind") != "V3_RETAINED_SCOPE_TARGETED_REGRESSION_V1"
                or regression.get("proof_id") != name
                or regression.get("original_envelope_sha256") != original_sha
                or regression.get("next_runtime") != successor
                or regression.get("source_delta_sha256") != delta_sha
                or regression.get("test_modules") != list(modules)
                or type(regression.get("tests_run")) is not int or regression["tests_run"] < len(modules)
                or any(type(regression.get(k)) is not int or regression[k] != 0
                       for k in ("failures", "errors", "skipped"))
                or regression.get("result") != "PASS"
                or not SHA.fullmatch(str(regression.get("output_sha256")))
                or regression.get("production_mutated") is not False
                or regression.get("real_money_actions") is not False
                or regression.get("isolated_current_source_only") is not True):
            return prefix + "current affected-scope regression incomplete"

        output_path = regression["output_evidence_path"]
        if (not isinstance(output_path, str) or not output_path.startswith("research/")
                or Path(output_path).is_absolute() or ".." in Path(output_path).parts):
            return prefix + "bounded actual regression output path required"
        output = bounded(root / output_path, 262144, research)
        if hashlib.sha256(output).hexdigest() != regression["output_sha256"]:
            return prefix + "actual regression output digest mismatch"
        log = output.decode("utf-8")
        counts = re.findall(r"(?m)^Ran (\d+) tests? in [^\r\n]+$", log)
        results = re.findall(r"(?m)^([^\r\n]+) \.\.\. ok[ \t]*\r?$", log)
        if (counts != [str(regression["tests_run"])]
                or len(results) != regression["tests_run"]
                or len(set(results)) != len(results)
                or not re.search(r"(?m)^OK\s*\Z", log)
                or any(not any(re.search(r"\(" + re.escape(module) + r"\.[^)]+\)$", result)
                               for result in results) for module in modules)):
            return prefix + "actual targeted regression result incomplete"

        scoped = review["retained_original_scope_reviews"][name]
        dispositions = scoped["changed_files"]
        if (scoped.get("kind") != "V3_SAME_SERIES_RETAINED_ORIGINAL_SCOPE_V1"
                or scoped.get("proof_id") != name
                or scoped.get("original_envelope_sha256") != original_sha
                or scoped.get("previous_release_packet_sha256") != transition["previous_release_packet_sha256"]
                or scoped.get("next_runtime") != successor
                or scoped.get("source_delta_sha256") != delta_sha
                or scoped.get("verified_scope_regression_sha256") != digest(regression)
                or scoped.get("verified_cloud_original_sha256") != originals["SUPABASE_CLOUD"]["original_sha256"]
                or scoped.get("original_scope_unchanged_or_targeted_delta_verified") is not True
                or scoped.get("physical_cloud_contract_unchanged") is not True
                or not isinstance(dispositions, dict) or set(dispositions) != set(delta)):
            return prefix + "independent exact-scope delta review incomplete"
        for path, entry in dispositions.items():
            if (not isinstance(entry, dict)
                    or set(entry) != {"previous_sha256", "next_sha256", "disposition", "reason"}
                    or any(entry[k] != delta[path][k] for k in ("previous_sha256", "next_sha256"))
                    or entry["disposition"] not in ("UNAFFECTED_CONTRACT", "TARGETED_REGRESSION_PASS")
                    or not isinstance(entry["reason"], str) or not 1 <= len(entry["reason"].strip()) <= 500):
                return prefix + "changed dependency not independently dispositioned"
        # A changed physical Cloud contract requires a new original proof,
        # not an inherited scope. Current owner/CMS verifies the actual
        # independent review and complete packet separately.
    except (AttributeError, KeyError, OSError, StopIteration, TypeError, ValueError, OverflowError):
        return prefix + "invalid or incomplete retained scope originals"
    return None


def _pr692_original_proof_pins(*, pr699: bool = False,
                               postcas_reuse: bool = False,
                               stage_root: Path | None = None) -> tuple[str, str] | None:
    """Keep historical proof bytes only on the observed equivalent stage.

    This is a bounded provenance mapping, not a cutover or signer approval.
    The native launcher still requires the current compiled runtime pins and
    the independent signature over the complete current proof packet.
    """
    gate = (Path(__file__).absolute() if stage_root is None else
            stage_root / "tools/v3_experimental_paper_technical_gate.py")
    stage = gate.parent.parent
    try:
        manifest = json.loads((stage / "v3-paper-inactive-source-manifest.json").read_bytes())
        commit = manifest["source_git_sha"]
        if (not re.fullmatch(r"[a-f0-9]{40}", commit)
                or stage.name != "V3Paper-INACTIVE-" + commit[:12]
                or stage.parent.name != "Staging"):
            return None
        rows = manifest["source_manifest"]
        inventory = {r["relative_path"]: r["sha256"] for r in rows}
        if len(rows) != len(inventory):
            return None
        raw_gate = gate.read_bytes()
        if inventory.pop("tools/v3_experimental_paper_technical_gate.py") != hashlib.sha256(raw_gate).hexdigest():
            return None
        # 24/25 Nov: exact PackageRoot + venv reader repair and this narrow
        # proof adapter. Both deltas must match; all other source hashes still
        # have to normalize to the original approved PR693 inventory.
        # This branch never applies to a pre-CAS packet or another series.
        # Proposed post-CAS repair lineage: exact all-or-nothing source delta.
        # Prior proof files retain their original scope; new CMS and active
        # runtime identity remain mandatory. No pre-CAS or mixed-stage reuse.
        followup_repair_delta = {
            "paper_evaluator/v3_paper_minipc_native_launcher_v1.py": ("021097daa7b2f159c61d86b914a6acd7af85179f96ea95a0402795ac597cd306", "51b7eff1c8b2289321991f00cb380e9c5f6b0febb36f2d8323b86c7b3edf15e4"),
            "paper_evaluator/v3_paper_minipc_followup_v1.py": ("9116a9db0f69106a69d99bb5378b74b923c5c0d9518843e2ce6ecb19a285216e", "b35fc84a7ec10fd6fe2237e3e0e137125e2a5229822e5c7d7eed6dd0de2212f0"),
            "tools/v3-one-time-release-authorization.psm1": ("a234a5e8110b1368b1358ce384ad94602d6299d405bf1243fdcdcfa732451a55", "831f4f2db83e99e42f268cb1d310b22030b66539a240029a442abbc777080fc5"),
            "tools/v3-one-time-paper-release.ps1": ("e40a508e03135382af141fa25be138d74f5cb0bbc7fc6b30c8dade0c6773ea54", "afb4b5e9abec2eeb8f3567a9a7f7abe6058b34900ef601996b99e2cbd8802452"),
        }
        # PR784/785: exact post-CAS owner-read resilience successor only.
        # Original proof bytes, existing stage lineage and native pins remain mandatory.
        owner_read_resilience_delta = {
            "paper_evaluator/v3_paper_minipc_native_launcher_v1.py": (
                "51b7eff1c8b2289321991f00cb380e9c5f6b0febb36f2d8323b86c7b3edf15e4",
                "253a4f6a3f493be5d0a8d711cc99cc656217d44aad41c9ed37300538674457aa"),
            "tools/v3-one-time-release-authorization.psm1": (
                "831f4f2db83e99e42f268cb1d310b22030b66539a240029a442abbc777080fc5",
                "03729fbe7b431ee45fa2598cee8578f6ef3ff0be954579054146153388953c40"),
        }
        # PR793: exact three-file native guard successor of the accepted
        # PR784-787 installation. Only full post-CAS lineage may normalize.
        native_guard_delta = {
            "tools/check-minipc-v3-physical-writer-readiness.ps1": (
                "bacc25ec08b4d743f9920cd646e34362959d067c03095e5c8c281763870ab32e",
                "596306defa076402aaad1a9e52c0af5b9420185ce3a0bcecdfc9e038229c9260"),
            "tools/v3-one-time-paper-release.ps1": (
                "afb4b5e9abec2eeb8f3567a9a7f7abe6058b34900ef601996b99e2cbd8802452",
                "1f52c33454fa7b2ae484be2993a54adc6423f2070dad15a8c78cf9e5dc5dda4c"),
            "paper_evaluator/v3_paper_minipc_native_launcher_v1.py": (
                "253a4f6a3f493be5d0a8d711cc99cc656217d44aad41c9ed37300538674457aa",
                "048b1e048f113dfac4016f8c6b0895b58e28dfd0a160f7b755fdc260920364ca"),
        }
        if postcas_reuse and all(inventory.get(path) == new
                for path, (_, new) in native_guard_delta.items()):
            for path, (old, _) in native_guard_delta.items():
                inventory[path] = old
        if postcas_reuse and all(inventory.get(path) == new
                for path, (_, new) in owner_read_resilience_delta.items()):
            for path, (old, _) in owner_read_resilience_delta.items():
                inventory[path] = old
        if postcas_reuse and all(inventory.get(path) == new
                for path, (_, new) in followup_repair_delta.items()):
            for path, (old, _) in followup_repair_delta.items():
                inventory[path] = old
        unbounded_delta = {
                "paper_evaluator/v3_paper_minipc_native_launcher_v1.py": ("0e1e558ea8c18a8eda7ef52bdd91e44ee4606644c90f3b5a80713dac25b34366", "021097daa7b2f159c61d86b914a6acd7af85179f96ea95a0402795ac597cd306"),
                "tools/v3-one-time-paper-release.ps1": ("d53be76e6b687e47670091ecbf931383f827b6c6de7f890d3a67f84de5f24200", "e40a508e03135382af141fa25be138d74f5cb0bbc7fc6b30c8dade0c6773ea54"),
                "tools/v3-one-time-release-authorization.psm1": ("9e4fa94f44548f7625dae442d82a7cea04181f66640b9e9f03f57f5cdc0c6a2c", "a234a5e8110b1368b1358ce384ad94602d6299d405bf1243fdcdcfa732451a55"),
        }
        unbounded_stage = postcas_reuse and all(
            inventory.get(path) == new for path, (_, new) in unbounded_delta.items())
        if unbounded_stage:
            for path, (old, _) in unbounded_delta.items():
                inventory[path] = old
        if postcas_reuse:
            # 27 Nov: exact reviewed spread-only SKIP successor of the
            # installed unbounded stage. Preserve original proof lineage only;
            # all existing inventory, interpreter and CMS checks remain required.
            spread_tick = "paper_evaluator/v3_paper_minipc_selective_tick_v1.py"
            if unbounded_stage and inventory.get(spread_tick) == "9d5d277d0cfa5b5b6c7a3d11e7e3a08cb9100ba493e52eefd049728863ba75a0":
                inventory[spread_tick] = "acb4bdda629dc7617d7f54750c107d665f840c70e36674df05fa427ded25b9ea"
            # 26 Nov: exact installed resilience/readback delta. Normalize only
            # the full reviewed four-file successor to the prior approved inventory.
            # Original proof files, scope, interpreter, CMS and live identity remain required.
            readback_resilience_delta = {
                "paper_evaluator/v3_paper_cloud_receipt_sync_v1.py": (
                    "178939f69cd3682d3d6400308e4f0970dc72f1c3d16f1183c675ab3e4e56463f",
                    "416ad4667f92d2d519f093b82fd4652caf6ca78fd0471ebc4e8cdfb4610fcac3"),
                "paper_evaluator/v3_paper_minipc_native_launcher_v1.py": (
                    "fcfd6080cce997e39894b74f24e45450487f452285a178fcca3ba4fcbccf60f6",
                    "0e1e558ea8c18a8eda7ef52bdd91e44ee4606644c90f3b5a80713dac25b34366"),
                "tools/v3-one-time-release.ps1": (
                    "f806d51c7c16fb55390cf03b27659d93ca33ad7431c97e4c7caa75f010dc0d35",
                    "55fd1e9a47fb91c9b30e564b43c82c48055471e03a00bf3ca99f3784b4f5dd11"),
                "tools/v3-one-time-release-authorization.psm1": (
                    "02ad00ab3880246f5aeea5d9d23165051f77a891e72b18c34b6042ab419096c2",
                    "9e4fa94f44548f7625dae442d82a7cea04181f66640b9e9f03f57f5cdc0c6a2c"),
            }
            if all(inventory.get(path) == new
                   for path, (_, new) in readback_resilience_delta.items()):
                for path, (old, _) in readback_resilience_delta.items():
                    inventory[path] = old
            # 25 Nov: isolated/native-tested public OHLC resilience delta.
            # This is a narrowly pinned historical provenance mapping only.
            # It does not grant runtime authorization, or alter evidence.
            resilience_delta = {
                "paper_evaluator/v3_paper_intake_receipt_stage_v1.py": (
                    "197c9c800f0c6149cd3e8b8e37e37d67ef53d335d85c1567831fa13f13c62ce2",
                    "78c77605a00b8eb0605fc1ceefafbfbdfe155a6876d90fb7927013bca7228595"),
                "paper_evaluator/v3_paper_minipc_closed_1m_capture_v1.py": (
                    "ad89e1714e9026ba75cd991986deec07ac2134c1a01831f63f8302bf29217010",
                    "a395ab04e3295c3f04354bb4afabf94f3017f4ee172e7bf7d40c2d899d32cc55"),
                "paper_evaluator/v3_paper_minipc_selective_tick_v1.py": (
                    "3feb4d049241eba5cc4f12e311b56e5a63aa11973a87a6aec9ae2a463838871f",
                    "acb4bdda629dc7617d7f54750c107d665f840c70e36674df05fa427ded25b9ea"),
                "paper_evaluator/v3_paper_minipc_native_launcher_v1.py": (
                    "da396b3628996dd986da505311536d4bcd9bb64131f2314b2172fab3a751b53b",
                    "fcfd6080cce997e39894b74f24e45450487f452285a178fcca3ba4fcbccf60f6"),
            }
            if not all(inventory.get(path) == new
                   for path, (_, new) in resilience_delta.items()):
                return None
            for path, (old, _) in resilience_delta.items():
                inventory[path] = old
            if (not pr699 or commit != "46c5abbd6af16266c1229943db973dc9d6b2fb4f"
                    or inventory.get("paper_evaluator/v3_paper_minipc_native_launcher_v1.py") !=
                       "da396b3628996dd986da505311536d4bcd9bb64131f2314b2172fab3a751b53b"
                    or inventory.get("tools/check-minipc-v3-physical-writer-readiness.ps1") !=
                       "bacc25ec08b4d743f9920cd646e34362959d067c03095e5c8c281763870ab32e"):
                return None
            inventory["paper_evaluator/v3_paper_minipc_native_launcher_v1.py"] = (
                "8be20e3d64495046906f78a86fccdb473ea87f28cc404f114aaf31e1eb35e24c")
            inventory["tools/check-minipc-v3-physical-writer-readiness.ps1"] = (
                "69638dd6fc0f07823f5dda4a280b88d756f2b53b7476241feb02fc8c720d4462")
        # The PR693 original-host inventory covers every other staged file,
        # including the CAS SQL in its exact installed CRLF representation.
        # The bounded runtime repair changes scheduling, signatures and the
        # candidate-count ceiling, while retaining the original Free-Rule,
        # WAIT and Cloud data contracts. Only the exact complete byte delta
        # may inherit these two original proof envelopes.
        bounded_runtime_delta = {
            "paper_evaluator/v3_paper_cloud_receipt_sync_v1.py": (
                "c737d8d59a76cfda231137610796c5a7178e45b2f905667c6902aaf93c84050b",
                "178939f69cd3682d3d6400308e4f0970dc72f1c3d16f1183c675ab3e4e56463f",
            ),
            "paper_evaluator/v3_paper_minipc_native_launcher_v1.py": (
                "6b0fad901f9da34dcdcbfd4f3585ee777fa6021395ea864dd490f8826ec6fc27",
                "c3d600ae8d5baf20b475a6d085281dd002ba03bddc7538440f4234c2ff042e88",
            ),
            "paper_evaluator/v3_paper_minipc_selective_tick_v1.py": (
                "41e86bad604f4cfd263fae1fa9ca4333c5e091f62862d42d02fd4305cc89406f",
                "3feb4d049241eba5cc4f12e311b56e5a63aa11973a87a6aec9ae2a463838871f",
            ),
            "tools/v3-one-time-paper-release.ps1": (
                "f1b22cb88c9982b6fe64976ada55464d521c71973adfdb42a5bf6b2f8b43f489",
                "b69fb898762d7ff26729ef0eaae3469d63ca9a27e2f9d45be1e08f6bc9dece01",
            ),
            "tools/v3-one-time-release-authorization.psm1": (
                "0be0d9ee7ee6794943f00c3ceb6b03a3e7d6eb564f9bb0d504c03d5d1b938860",
                "02ad00ab3880246f5aeea5d9d23165051f77a891e72b18c34b6042ab419096c2",
            ),
        }
        # The Scanner input repair changes the repeated Task's intake seam.
        # Original isolated Free-Rule and WAIT workers and their data
        # contracts are unchanged. Normalize only this exact staged delta
        # before applying the already reviewed PR695 inventory mapping.
        scanner_input_delta = {
            "paper_evaluator/v3_paper_minipc_native_launcher_v1.py": (
                "c3d600ae8d5baf20b475a6d085281dd002ba03bddc7538440f4234c2ff042e88",
                "bf8feb1703b1fb6f11b0e6d14467762663e0ac861c18372520d43c089a8f36e3",
            ),
            "tools/v3-one-time-paper-release.ps1": (
                "b69fb898762d7ff26729ef0eaae3469d63ca9a27e2f9d45be1e08f6bc9dece01",
                "d59641a1dd402ec0c7ee7775bf8a568516cc9d72b0e1260969918e5bf227182d",
            ),
        }
        scanner_input = "paper_evaluator/v3_paper_native_scanner_input_v1.py"
        scanner_variants = (
            "e162a74bb41944eeb3bab60b79ae4285a6d4d097bacb71971cc49f05ca635f59",
            "79c1526e70c4e600c7056e7c79d46106acdeae340a610c299fe7365016f0a685",
        )
        # Activation ordering changes only the native start and authority
        # handoff. Preserve historical Free-Rule and WAIT evidence for this
        # exact PR697 successor inventory, never for a mixed source snapshot.
        activation_order_delta = {
            "paper_evaluator/v3_paper_minipc_native_launcher_v1.py": (
                scanner_input_delta["paper_evaluator/v3_paper_minipc_native_launcher_v1.py"][1],
                "8be20e3d64495046906f78a86fccdb473ea87f28cc404f114aaf31e1eb35e24c",
            ),
            "tools/v3-one-time-paper-release.ps1": (
                scanner_input_delta["tools/v3-one-time-paper-release.ps1"][1],
                "18d6d6344b10ec3a5d46fb27338b5485300c2097097ff2761df0d3b73114ac10",
            ),
            "tools/v3-one-time-release.ps1": (
                "69b197e2e6ec9bb17e76c74b2461980b47b5c406f71dd464f0db0417b17cd32f",
                "f806d51c7c16fb55390cf03b27659d93ca33ad7431c97e4c7caa75f010dc0d35",
            ),
        }
        # The separately signed post-STOP archive adds no strategy or writer
        # effect. Only the complete reviewed host-archive byte delta may
        # retain the existing strategy proof provenance.
        poststop_archive_delta = {
            "tools/v3-one-time-release.ps1": (
                "f806d51c7c16fb55390cf03b27659d93ca33ad7431c97e4c7caa75f010dc0d35",
                "81a9899023b4af4ad105c595caef19c21e7349e33a3f4b5ffeca809703987aba",
            ),
            "tools/v3-one-time-release-authorization.psm1": (
                "02ad00ab3880246f5aeea5d9d23165051f77a891e72b18c34b6042ab419096c2",
                "c7ea9b294fafcd257ed25ef1cc2f8c18f75151fc33bfe132c49025f7160b67af",
            ),
            "tools/v3-one-time-paper-release.ps1": (
                "f3c118b273fa0d1e070c1bc268092ce9e4471df975e0b4895ee48b3f527c73fe",
                "fa0c679a31d4a489df9387ab3401d53350b277d1f2ac263e49520f479755b16b",
            ),
            "tools/v3-one-time-originalhost-release.psm1": (
                "011480507001212cf9e3e2ee4405886b72f9150a7cf3eedf20d6d93a1dc3c7f0",
                "0617fc2497ad25fa1ff70d8541808b92f2b144643b2384631695ccace004c2c4",
            ),
        }
        archive_operator = "tools/v3-one-time-paper-release.ps1"
        archive_only_revisions = (
            "1b9b5d781884bdecabc520d4083f7dcd5dadb63a0626c8167732b12af6c7f2c9",
            "4e2f817a2d1166cb3b11f61b0bb6b361269dc91178ab9ab002ef00e21f8e50ef",
        )
        postarchive_restore_revision = {
            "tools/v3-one-time-release.ps1": "b89c460a7f81f2f0267c203b8c15d987789bfad5f39453b599c500cac8453130",
            "tools/v3-one-time-release-authorization.psm1": "e062a1cb68c888f6ac87ee1ae550acc937db741b269cf3dc460e8aeacbf46596",
            "tools/v3-one-time-paper-release.ps1": "cbdd5e8ddaa103eedb6c94650cae918ed3c5f8ae4a6b86b32888950bab2e2eab",
        }
        # The current-epoch recovery changes only the separately signed
        # archive and restore branches. Admit this exact operator revision
        # only alongside the previously reviewed entry point and authority.
        recovery_operator = "tools/v3-one-time-paper-release.ps1"
        current_epoch_recovery_revision = {
            **postarchive_restore_revision,
            recovery_operator: "ff87d03c3f67155a6e2354f32eaed6978f0ab9a2d3fb37bd621b280b773be3ef",
        }
        # This exact pair adds a separately signed install and an
        # epoch-specific terminal receipt route. Neither changes strategy,
        # STOP, CAS, native writer or the previously reviewed proof inputs.
        expiry_abort_install_delta = {
            "tools/v3-one-time-release.ps1": (
                current_epoch_recovery_revision["tools/v3-one-time-release.ps1"],
                "d90f1b0c7995c33053b8f1d6dbe7beb56d2531cef83d1cf28754866709d60725",
            ),
            "supabase/v3-cas-audit-stage4-followup-release.sql": (
                "848a3f1086c9ed214cf1e28cfdb9a5a72082b5676fd7117b43f97c1a0327350e",
                "d5c21aabbef470f942f0053f5356ab18b702ae5ea48f41e0beee226ddd6d8a63",
            ),
        }
        if all(inventory.get(path) == after for path, (_, after) in expiry_abort_install_delta.items()):
            for path, (before, _) in expiry_abort_install_delta.items():
                inventory[path] = before
        if all(inventory.get(path) == digest for path, digest in current_epoch_recovery_revision.items()):
            inventory[recovery_operator] = postarchive_restore_revision[recovery_operator]
        if all(inventory.get(path) == digest for path, digest in postarchive_restore_revision.items()):
            for path in postarchive_restore_revision:
                inventory[path] = poststop_archive_delta[path][1]
        if all(
            inventory.get(path) == reviewed
            or (path == archive_operator and inventory.get(path) in archive_only_revisions)
            for path, (_, reviewed) in poststop_archive_delta.items()
        ):
            for path, (original, _) in poststop_archive_delta.items():
                inventory[path] = original
        # Disabled-task preparation binds future Post-CAS paths. Its exact
        # recovery-only successor also accepts the already enabled writer
        # for Resume or safe Hold. Other operator changes cannot inherit.
        prepare_operator = "tools/v3-one-time-paper-release.ps1"
        # Exact reviewed post-CAS completion-delay isolation (PR766).
        # Never normalize an arbitrary changed operator or a pre-CAS packet.
        if postcas_reuse and inventory.get(prepare_operator) == "d53be76e6b687e47670091ecbf931383f827b6c6de7f890d3a67f84de5f24200":
            inventory[prepare_operator] = "f3c118b273fa0d1e070c1bc268092ce9e4471df975e0b4895ee48b3f527c73fe"
        prepare_delta = inventory.get(prepare_operator) in (
            "731cde2166d0e3e26b99808129492a28e6aa6910b12def9558d9f55b3e23adb1",
            "f3c118b273fa0d1e070c1bc268092ce9e4471df975e0b4895ee48b3f527c73fe",
        )
        if pr699 and not prepare_delta:
            return None
        if prepare_delta:
            inventory[prepare_operator] = activation_order_delta[prepare_operator][1]
        if (inventory.get(scanner_input) == scanner_variants[1]
                and all(inventory.get(path) == new
                        for path, (_, new) in activation_order_delta.items())):
            for path, (old, _) in activation_order_delta.items():
                inventory[path] = old
        if (inventory.get(scanner_input) in scanner_variants
                and all(inventory.get(path) == new
                        for path, (_, new) in scanner_input_delta.items())):
            del inventory[scanner_input]
            for path, (old, _) in scanner_input_delta.items():
                inventory[path] = old
        if all(inventory.get(path) == new
               for path, (_, new) in bounded_runtime_delta.items()):
            for path, (old, _) in bounded_runtime_delta.items():
                inventory[path] = old
        encoded = json.dumps(inventory, sort_keys=True, separators=(",", ":")).encode()
        if hashlib.sha256(encoded).hexdigest() != "60230cbf8fd6b4babdb9d26cf3fea56aa80ee1ee39babbc3b065e35b51f776a8":
            return None
        # Only this proof adapter may differ in the gate itself. This also
        # prevents a later strategy or gate edit from silently inheriting it.
        label = b"PR692 ORIGINAL PROOF REUSE"
        lines = raw_gate.splitlines(keepends=True)
        for indent in (b"", b"    ", b"        "):
            begin = indent + b"# BEGIN " + label + b"\n"
            end = indent + b"# END " + label + b"\n"
            if lines.count(begin) != 1 or lines.count(end) != 1:
                return None
            first, last = lines.index(begin), lines.index(end)
            if first >= last:
                return None
            del lines[first:last+1]
        stripped = b"".join(lines)
        # Only the new optional keyword is allowed outside the existing
        # marked proof adapter. Normalize its exact signature, not arbitrary code.
        revised_signature = (b"def validate_experimental_paper_packet(root: Path, revision: str,\n"
                             b"                                       packet: dict[str, Any], *,\n"
                             b"                                       postcas_runtime_series: str | None = None) -> list[str]:")
        original_signature = (b"def validate_experimental_paper_packet(root: Path, revision: str,\n"
                              b"                                       packet: dict[str, Any]) -> list[str]:")
        if stripped.count(revised_signature) != 1:
            return None
        stripped = stripped.replace(revised_signature, original_signature, 1)
        if unbounded_stage:
            scope_delta = b'        elif (free_rule and k in ("max_candidates", "max_observation_days")\n              and all(field in scope and scope[field] is None\n                      for field in ("max_candidates", "max_observation_days"))):\n            continue\n'
            if stripped.count(scope_delta) != 1:
                return None
            stripped = stripped.replace(scope_delta, b"", 1)
        if hashlib.sha256(stripped).hexdigest() != "ff8426778f4dacc22de77c0bbed41c54a44b082a6e5eac2ea65eb2c7463de8f9":
            return None
        if (sys.flags.optimize != 0 or hashlib.sha256(Path(sys.executable).read_bytes()).hexdigest()
                != "72b29481593c5da37c99248c82777fbfb56217ea7809b771bc760d0a9ecb179b"):
            return None
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if pr699:
        return ("edf23b4553d3a6a7221dc64d55e9bffc64215a554b5de0d3978b68e4782e7d37",
                "891658b679e20b9fc17a2f7c949f65ee73ebb808b352b8e8a134ca9189166721")
    return ("94667a46e8399ea5b6fa69d865beda1b96b8f7bb24429fa2001095df1c52bfe6",
            "691ed3fcc37abfea9d5ebfce21ee681f7730405d09c73f3e9e9faa6974b9f9f8")


def _routine_canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def _routine_digest(value):
    return hashlib.sha256(_routine_canonical(value)).hexdigest()


def _routine_original_envelope(request, review):
    """Combine exact independently supplied originals, never issue a review.

    The WORK record is a separate input from the established independent
    reviewer. It must explicitly acknowledge the exact request and retained
    scope. No local generation of a WORK success record is permitted.
    """
    if review is None:
        if (request.get("kind") != "V3_ROUTINE_INDEPENDENT_REVIEW_REQUEST_V1"
                or request.get("independent_review_present") is not False
                or not isinstance(request.get("source_delta"), dict)):
            raise ValueError("V3_ROUTINE_INDEPENDENT_REVIEW_REQUIRED")
        return dict(kind=PROOF_KIND, proof_id=_R7_CAS_PROOF_ID,
                    cutover_witness_mode=request["transition"]["kind"], fixture_only=False,
                    real_e2e_fixture_only=False,
                    source_originals=[dict(origin=origin, original_id=record["source_id"],
                                           original_record=record, original_sha256=_routine_digest(record))
                                      for origin, record in (("MINIPC_PHYSICAL", request["host"]),
                                                             ("SUPABASE_CLOUD", request["cloud"]))])
    if (request.get("kind") != "V3_ROUTINE_INDEPENDENT_REVIEW_REQUEST_V1"
            or request.get("independent_review_present") is not False
            or review.get("kind") != "V3_ROUTINE_INDEPENDENT_ORIGINAL_REVIEW_V1"
            or review.get("review_request_sha256") != _routine_digest(request)
            or review.get("retained_normal_scope_packet_sha256") != request.get("retained_normal_scope_packet_sha256")
            or review.get("retained_normal_scope_proof_sha256") != request.get("retained_normal_scope_proof_sha256")
            or review.get("independent_original_receipts_verified") is not True
            or review.get("same_series_transition_reviewed") is not True
            or review.get("retained_scope_reuse_reviewed") is not True):
        raise ValueError("V3_ROUTINE_INDEPENDENT_REVIEW_REQUIRED")
    host, cloud = request["host"], request["cloud"]
    if (review.get("verified_receipt_sha256") != {
            "MINIPC_PHYSICAL": _routine_digest(host), "SUPABASE_CLOUD": _routine_digest(cloud)}
            or review.get("transition") != request["transition"]
            or review.get("source_id") in {host["source_id"], cloud["source_id"]}):
        raise ValueError("V3_ROUTINE_INDEPENDENT_REVIEW_BINDING_HOLD")
    return dict(kind=PROOF_KIND, proof_id="V3_SINGLE_WRITER_FENCE_CLOUD_CAS_DRYRUN",
                cutover_witness_mode=request["transition"]["kind"], fixture_only=False,
                real_e2e_fixture_only=False,
                source_originals=[dict(origin=origin, original_id=record["source_id"],
                                       original_record=record, original_sha256=_routine_digest(record))
                                  for origin, record in (("MINIPC_PHYSICAL", host),
                                                         ("SUPABASE_CLOUD", cloud), ("WORK", review))])


def prepare_r7_routine_release_evidence(stage: Path, prior_packet_path: Path,
                                        prior_sha: str, identity: dict,
                                        observation_path: Path | None = None,
                                        observation_sha: str | None = None) -> dict:
    """Prepare exact retained bytes, never invent a current original witness.

    Caller is the native read-only preparation operator, which authenticates
    the predecessor CMS and packet first. An independent current physical /
    Cloud / review envelope and its actual regression output are still needed.
    Files are create-new or byte-identical; no old proof or stage is rewritten.
    """
    import copy

    def need(condition, reason):
        if not condition:
            raise ValueError("V3_ROUTINE_PREPARATION_HOLD: " + reason)

    def canonical(value):
        return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")

    def digest(raw):
        return hashlib.sha256(raw).hexdigest()

    def safe(path):
        path = Path(path)
        need(not any(p.is_symlink() or getattr(p, "is_junction", lambda: False)()
                     for p in (path, *path.parents)), "unsafe path")
        return path

    def read(path, limit, pin=None):
        path = safe(path)
        need(path.is_file() and 0 < path.stat().st_size <= limit, "missing or unbounded evidence: " + path.name)
        raw = path.read_bytes()
        need(0 < len(raw) <= limit and (pin is None or digest(raw) == pin), "evidence digest: " + path.name)
        return raw

    def once(path, raw):
        path = safe(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists():
            need(read(path, 1048576) == raw, "immutable file differs: " + path.name)
        else:
            with path.open("xb") as stream:
                stream.write(raw)

    def manifest(root, expected):
        raw = read(root / "v3-paper-inactive-source-manifest.json", 131072, expected["manifest_sha256"])
        data = json.loads(raw)
        rows = data["source_manifest"]
        need(data["source_git_sha"] == expected["repo_sha"] and 20 <= len(rows) <= 256, "stage inventory")
        out = {}
        for row in rows:
            rel, pin = row["relative_path"], row["sha256"]
            need(isinstance(rel, str) and re.fullmatch(r"[A-Za-z0-9_./-]+", rel)
                 and not rel.startswith("/") and ".." not in rel.split("/") and "//" not in rel
                 and rel not in out and SHA.fullmatch(pin), "stage path")
            read(root / rel, 1048576, pin)
            out[rel] = pin
        return out

    stage = safe(stage).absolute()
    commit, series = identity["repo_sha"], identity["successor_series_id"]
    need(re.fullmatch(r"[a-f0-9]{40}", commit) is not None
         and stage.name == "V3Paper-INACTIVE-" + commit[:12]
         and stage.parent.name == "Staging"
         and series == "PAPER-V3-20261124T140152Z", "stage or series")
    need(identity.get("paper_release_authorized") is False
         and identity.get("cloud_cas_performed") is False, "readonly identity")
    need(digest(canonical(identity["code_identity"])) == identity["code_fingerprint_sha256"]
         and digest(canonical(identity["strategy_identity"])) == identity["strategy_fingerprint_sha256"],
         "native identity digests")
    nxt = dict(repo_sha=commit, bundle_sha256=identity["code_fingerprint_sha256"],
               strategy_sha256=identity["strategy_fingerprint_sha256"],
               manifest_sha256=identity["code_identity"]["source_manifest_sha256"])
    old_raw = read(prior_packet_path, 65536, prior_sha)
    prior = json.loads(old_raw)
    need(old_raw == canonical(prior), "canonical signed predecessor packet")
    prev = prior["same_series_runtime_transition"]["next"]
    transition = dict(kind="V3_SAME_SERIES_RUNTIME_TRANSITION_V1", series_id=series,
                      previous=prev, next=nxt, previous_release_packet_sha256=prior_sha,
                      rollback_bundle_sha256=prev["bundle_sha256"])
    need(_r7_routine_anchor(prior, transition, series) is not None, "original predecessor proof lineage")
    old_stage = stage.parent / ("V3Paper-INACTIVE-" + prev["repo_sha"][:12])
    a, b = manifest(old_stage, prev), manifest(stage, nxt)
    delta = {p: {"previous_sha256": a.get(p), "next_sha256": b.get(p)}
             for p in sorted(set(a) | set(b)) if a.get(p) != b.get(p)}
    # Failed recovery uses the same independent witness, with the exact
    # failed original additionally bound to the packet and later signed plan.
    failure = None
    if observation_path is not None:
        candidate_combined = json.loads(read(observation_path, 16384, observation_sha))
        candidate_native_pin = candidate_combined["native_observation_sha256"]
        need(isinstance(candidate_native_pin, str) and SHA.fullmatch(candidate_native_pin), "native observation pin")
        candidate_native = json.loads(read(stage.parent / ("V3R7-NACHWEISE-" + commit[:12])
            / ("native-pretransition-" + candidate_native_pin + ".json"), 49152, candidate_native_pin))
        failure = candidate_native.get("failed_predecessor_recovery")
        if candidate_native.get("writer_state") == "Ready":
            need(failure is not None, "failed predecessor requires exact originals")
            error = _r7_original_bound_failure_error(candidate_native, failure, transition)
            need(error is None, error or "failed original")
        else:
            need(failure is None, "running predecessor cannot use failed originals")
    need(delta == {} or _r7_manifest_delta_well_formed(delta), "actual manifest source delta")
    prior_root = safe(Path(prior_packet_path).absolute().parent)
    need(prior_root.parent == stage.parent, "original evidence root")
    root = safe(stage.parent / ("V3R7-NACHWEISE-" + commit[:12]))
    need(root != prior_root, "separate successor evidence root")
    cas_id = "V3_SINGLE_WRITER_FENCE_CLOUD_CAS_DRYRUN"
    retained, choices = [], {}
    for row in prior["experimental_paper_technical_proofs"]:
        name = row["id"]
        if name == cas_id:
            continue
        fresh_path = root / ("research/routine-fresh-" + name + ".json")
        if fresh_path.exists():
            raw = read(fresh_path, 65536)
            choice = dict(mode="CURRENT_ORIGINAL", sha256=digest(raw),
                          code_sha256=nxt["bundle_sha256"], strategy_sha256=nxt["strategy_sha256"])
            error = _r7_current_component_proof_error(name, raw, nxt, row["sha256"])
            need(error is None, error or "actual current original")
        else:
            rel = Path(row["evidence_path"])
            need(not rel.is_absolute() and rel.parts[0] == "research" and ".." not in rel.parts,
                 "original proof row")
            choice = _r7_component_prior_proof(prior, name, stage)
            raw = read(prior_root / rel, 65536, choice["sha256"])
        error = _evidence_content_error(name, raw, expected_code_sha=choice["code_sha256"],
                                        expected_strategy_sha=choice["strategy_sha256"], free_rule=True)
        need(error is None, error or "actual proof scope")
        rel = "research/routine-proof-" + name + "-" + choice["sha256"] + ".json"
        once(root / rel, raw)
        retained.append(dict(row, evidence_path=rel, sha256=choice["sha256"]))
        choices[name] = choice
    need(len(retained) == 5, "five independently assessed original scopes")
    fresh_cas = root / "research/routine-fresh-transition.json"
    if fresh_cas.exists():
        raw = read(fresh_cas, 65536)
        transition_scope = dict(mode="CURRENT_ORIGINAL", sha256=digest(raw))
        once(root / ("research/routine-transition-original-" + transition_scope["sha256"] + ".json"), raw)
    else:
        prior_evidence = prior.get("affected_component_evidence")
        if (_r7_component_evidence_shape(prior_evidence)
                and prior_evidence["transition_scope"]["mode"] in ("CURRENT_ORIGINAL", "RETAINED_PRIOR_SCOPE")):
            pin = prior_evidence["transition_scope"]["sha256"]
            rel = "research/routine-transition-original-" + pin + ".json"
            once(root / rel, read(prior_root / rel, 65536, pin))
            transition_scope = dict(mode="RETAINED_PRIOR_SCOPE", sha256=pin)
        else:
            transition_scope = dict(mode="RETAINED_NORMAL_SCOPE", sha256=_R7_FAILED_ACTIVATION_PACKET_SHA256)
    evidence = dict(kind=_R7_COMPONENT_EVIDENCE_KIND, source_delta_sha256=digest(canonical(delta)),
                    proofs=choices, transition_scope=transition_scope)
    need(_r7_component_evidence_shape(evidence), "component evidence shape")
    once(root / "research/same-series-previous-release-packet.json", old_raw)
    transition_bytes = canonical(transition)
    transition_path = root / ("transition.DRAFT-NOT-AUTHORIZED-" + digest(transition_bytes)[:24] + ".json")
    once(transition_path, transition_bytes)
    packet = copy.deepcopy(prior)
    packet.pop("historical_proof_reuse", None)
    packet.pop("failed_predecessor_recovery", None)
    packet.pop("routine_review_request_sha256", None)
    packet.pop("routine_manual_review_exempt", None)
    packet["affected_component_evidence"] = evidence
    # Carry the selected exact original paths and pins into the final packet.
    # Only the transition row is replaced by the independent current witness.
    packet["experimental_paper_technical_proofs"] = [dict(row) for row in retained] + [
        dict(row) for row in prior["experimental_paper_technical_proofs"] if row["id"] == cas_id]
    if failure is not None:
        packet["failed_predecessor_recovery"] = failure
    packet.update(routine_original_scope_reuse=_R7_ROUTINE_REUSE_KIND,
                  same_series_runtime_transition=transition,
                  code_fingerprint_sha256=nxt["bundle_sha256"],
                  strategy_fingerprint_sha256=nxt["strategy_sha256"],
                  physical_single_writer_cutover_ack_obtained=False)
    draft = copy.deepcopy(packet)
    draft.update(status="HOLD_CURRENT_TRANSITION_WITNESS_REQUIRED",
                 explicit_human_release_decision="PENDING_EXACT_PACKAGE_APPROVAL",
                 physical_single_writer_cutover_dry_run_passed=False,
                 experimental_paper_technical_proofs=retained)
    draft_raw = canonical(draft)
    once(root / ("release-packet.DRAFT-NOT-VALIDATED-" + digest(draft_raw)[:24] + ".json"), draft_raw)
    result = dict(kind="V3_R7_ROUTINE_EVIDENCE_PREPARATION_V1",
                  status="HOLD_CURRENT_TRANSITION_WITNESS_REQUIRED",
                  transition=transition, transition_path=str(transition_path),
                  transition_sha256=digest(transition_bytes),
                  source_delta=delta, source_delta_sha256=digest(canonical(delta)),
                  retained_original_proofs=sum(c["mode"] == "RETAINED" for c in choices.values()),
                  affected_component_evidence=evidence, evidence_directory=str(root),
                  production_mutated=False, cloud_changed=False,
                  writer_started=False, start_authorized=False)
    # Retain exact previously accepted *normal-transition* evidence. The
    # failed predecessor recovery proof is not a normal rollback proof.
    # Record current host/Cloud observations separately; previous tests
    # remain historical. The independent WORK review decides whether the
    # retained normal scope plus current regression is sufficient.
    witness = None
    if observation_path is not None:
        need(isinstance(observation_sha, str) and SHA.fullmatch(observation_sha), "native observation pin")
        combined = json.loads(read(observation_path, 16384, observation_sha))
        need(Path(observation_path).parent == root
             and combined["kind"] == "V3_ROUTINE_CURRENT_PRETRANSITION_OBSERVATIONS_V1"
             and combined["release_commit"] == commit
             and combined["independent_cloud_reader_verified"] is True
             and combined["current_readonly_identity_verified"] is True
             and combined["production_mutated"] is False
             and combined["real_money_actions"] is False, "actual native/Cloud observation")
        npin = combined["native_observation_sha256"]
        cpin = combined["independent_cloud_reader_sha256"]
        cspin = combined["independent_cloud_cms_sha256"]
        need(all(isinstance(x, str) and SHA.fullmatch(x) for x in (npin, cpin, cspin)), "observation digests")
        native = json.loads(read(root / ("native-pretransition-" + npin + ".json"), 49152, npin))
        reader = json.loads(read(root / ("cloud-pretransition-" + cpin + ".json"), 4096, cpin))
        read(root / ("cloud-pretransition-" + cspin + ".cms"), 32768, cspin)
        need(native["kind"] == "V3_ROUTINE_CURRENT_NATIVE_PRETRANSITION_READBACK_V1"
             and native["computer_name"] == "MINI-PC"
             and native["proposed_release_commit"] == commit
             and native["series_id"] == series
             and native["observed_active_runtime"] == prev
             and native["prior_signed_packet_sha256"] == prior_sha
             and ((failure is None and native["writer_state"] == "Running"
                   and type(native["writer_pid"]) is int and native["writer_pid"] > 0)
                  or (failure is not None and native["writer_state"] == "Ready"
                      and native["writer_pid"] == 0))
             and native["production_mutated"] is False and native["real_money_actions"] is False
             and native["physical_stop_or_restore_reperformed"] is False
             and reader["kind"] == "V3_PAPER_RELEASE_EPOCH_READER_V1"
             and reader["state"] == "CAS_COMMITTED_EXACT_SUCCESSOR_SINGLE_ACTIVE"
             and reader["release_id"] == combined["release_id"]
             and reader["successor_series_id"] == series
             and reader["plan_sha256"] == native["previous_plan_sha256"]
             and all(reader[k] == prev[k] for k in ("repo_sha", "bundle_sha256", "strategy_sha256")),
             "actual predecessor identity")
        def stamp(value):
            moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
            need(moment.utcoffset() is not None, "observation timezone")
            return moment
        host_time, cloud_time = native["observed_at_utc"], reader["observed_at_utc"]
        need(host_time == combined["host_observed_at_utc"] and cloud_time == combined["cloud_observed_at_utc"]
             and abs((stamp(host_time) - stamp(cloud_time)).total_seconds()) <= 90
             and (failure is not None or -30 <= (stamp(host_time) - stamp(native["heartbeat_at_utc"])).total_seconds() <= 180),
             "actual observation chronology")

        originals, normal_packet_pin, normal_proof_pin = _r7_component_transition_originals(
            stage, root, transition, transition_scope)
        fresh_transition = transition_scope["mode"] == "CURRENT_ORIGINAL"
        host_keys, cloud_keys = _R7_COMPONENT_HOST_CHECKS, _R7_COMPONENT_CLOUD_CHECKS
        def inherited(origin, keys):
            source = originals[origin]["original_record"]
            need(all(source.get(key) is True for key in keys), "historical normal scope incomplete")
            return {key: source[key] for key in keys}

        logrel = "research/routine-current-regression.txt"
        lograw = read(root / logrel, 262144)
        logmeta = json.loads(read(root / "research/routine-current-regression-source.json", 4096))
        need(logmeta.get("source_commit") == commit and logmeta.get("manifest_sha256") == nxt["manifest_sha256"]
             and logmeta.get("output_sha256") == digest(lograw)
             and logmeta.get("production_mutated") is False
             and logmeta.get("real_money_actions") is False, "actual regression source binding")
        log = lograw.decode("utf-8")
        counts = re.findall(r"(?m)^Ran (\d+) tests? in [^\r\n]+$", log)
        results = re.findall(r"(?m)^([^\r\n]+) \.\.\. ok[ \t]*\r?$", log)
        modules = _R7_RECOVERY_REGRESSION_MODULES
        need(len(counts) == 1 and int(counts[0]) >= len(modules)
             and type(logmeta.get("tests_run")) is int and logmeta["tests_run"] == int(counts[0])
             and len(results) == int(counts[0]) and len(set(results)) == len(results)
             and re.search(r"(?m)^OK\s*\Z", log)
             and all(any(re.search(r"\(" + re.escape(m) + r"\.[^)]+\)$", line)
                         for line in results) for m in modules), "actual targeted regression result")
        common = dict(transition=transition, fixture_only=False, real_e2e_fixture_only=False,
                      production_mutated=False, real_money_actions=False, dry_run_only=True,
                      retained_normal_scope_packet_sha256=normal_packet_pin,
                      retained_normal_scope_proof_sha256=normal_proof_pin,
                      historical_tests_reperformed=fresh_transition,
                      current_observation_sha256=observation_sha)
        host = dict(common, **inherited("MINIPC_PHYSICAL", host_keys),
                    source_id=combined["release_id"]+"-MINIPC", computer_name="MINI-PC",
                    observed_at_utc=host_time, new_v3_writer_started=False,
                    production_writer_changed=False, observed_active_series_id=series,
                    observed_active_runtime=prev, current_native_observation=native,
                    current_native_observation_sha256=npin, retained_scope_regressions={})
        cloud = dict(common, **inherited("SUPABASE_CLOUD", cloud_keys),
                     source_id=combined["release_id"]+"-CLOUD", project_ref=PRODUCTION_ORIGINAL_PROJECT,
                     observed_at_utc=cloud_time, read_only=True, active_series_count=1,
                     observed_active_series_id=series,
                     observed_active_runtime={k:prev[k] for k in ("repo_sha","bundle_sha256","strategy_sha256")},
                     active_paper_series_changed=False, cloud_cas_performed=False, series_rotation_performed=False,
                     current_independent_reader=reader, current_reader_sha256=cpin,
                     current_reader_cms_sha256=cspin)
        for row in retained:
            name = row["id"]
            host["retained_scope_regressions"][name] = dict(
                kind="V3_RETAINED_SCOPE_TARGETED_REGRESSION_V1", proof_id=name,
                original_envelope_sha256=row["sha256"], next_runtime=nxt,
                source_delta_sha256=digest(canonical(delta)), test_modules=list(modules),
                tests_run=int(counts[0]), failures=0, errors=0, skipped=0, result="PASS",
                output_sha256=digest(lograw), output_evidence_path=logrel,
                production_mutated=False, real_money_actions=False, isolated_current_source_only=True)
        import base64
        request = dict(kind="V3_ROUTINE_INDEPENDENT_REVIEW_REQUEST_V1", transition=transition,
                       current_reader_original_b64=base64.b64encode(read(root / ("cloud-pretransition-" + cpin + ".json"), 4096, cpin)).decode("ascii"),
                       current_reader_cms_original_b64=base64.b64encode(read(root / ("cloud-pretransition-" + cspin + ".cms"), 32768, cspin)).decode("ascii"),
                       current_native_original_b64=base64.b64encode(read(root / ("native-pretransition-" + npin + ".json"), 49152, npin)).decode("ascii"),
                       actual_regression_output=log,
                       source_delta=delta, source_delta_sha256=digest(canonical(delta)),
                       retained_normal_scope_packet_sha256=normal_packet_pin,
                       retained_normal_scope_proof_sha256=normal_proof_pin,
                       affected_component_evidence=evidence,
                       current_observation_sha256=observation_sha, host=host, cloud=cloud,
                       independent_review_present=False)
        request_raw = canonical(request)
        need(len(request_raw) <= 65536, "bounded independent review request")
        request_pin = digest(request_raw)
        request_path = safe(root / ("research/routine-current-transition-originals-" + request_pin + ".json"))
        review_path = safe(root / ("research/routine-current-review-" + request_pin + ".json"))
        once(request_path, request_raw)
        exempt = _r7_manual_review_exempt(packet, delta, old_stage, stage, native)
        if not exempt:
            template_path = root / ("research/routine-current-review-template-" + request_pin + ".json")
            once(template_path, canonical(_r7_component_review_template(request, request_pin, digest(lograw))))
            result["independent_review_template_path"] = str(template_path)
        packet["routine_review_request_sha256"] = request_pin
        request = json.loads(read(request_path, 65536))
        need(request["transition"] == transition and request["source_delta"] == delta
             and request.get("affected_component_evidence") == evidence,
             "existing independent review request identity")
        if exempt:
            packet["routine_manual_review_exempt"] = True
            review = None
        else:
            result["independent_review_request_path"] = str(request_path)
            result["independent_review_request_sha256"] = _routine_digest(request)
            if not review_path.exists():
                result["status"] = "HOLD_INDEPENDENT_ORIGINAL_REVIEW_REQUIRED"
                return result
            review = json.loads(read(review_path, 65536))
        assembled = canonical(_routine_original_envelope(request, review))
        witness_rel = "research/routine-current-transition-" + digest(assembled)[:24] + ".json"
        witness = safe(root / witness_rel)
        # The unchanged six-proof gate below checks chronology, exact scope
        # review, actual regression output, retained originals and all flags.
        error = _same_series_runtime_transition_error(cas_id, assembled, packet, series)
        need(error is None, error or "assembled transition")
        for row in packet["experimental_paper_technical_proofs"]:
            if row["id"] == cas_id:
                row.update(status="VERIFIED_PHYSICAL_OR_CLOUD_E2E", evidence_path=witness_rel,
                           sha256=digest(assembled))
        packet["physical_single_writer_cutover_dry_run_passed"] = True
        # The full validator reads the witness from this exact path. Preserve
        # the actual independent bytes; no overwrite, no generated review.
        once(witness, assembled)
    if witness is None or not witness.exists():
        return result
    # No cached normal witness may authorize a failed predecessor. The
    # independent envelope validator verifies the exact failure on every use.
    raw = read(witness, 65536)
    error = _same_series_runtime_transition_error(cas_id, raw, packet, series)
    need(error is None, error or "current transition")
    for row in packet["experimental_paper_technical_proofs"]:
        if row["id"] == cas_id:
            row.update(status="VERIFIED_PHYSICAL_OR_CLOUD_E2E", evidence_path=witness_rel,
                       sha256=digest(raw))
    packet["physical_single_writer_cutover_dry_run_passed"] = True
    errors = validate_experimental_paper_packet(root, prior["strategy_revision"], packet,
                                                postcas_runtime_series=series)
    if errors:
        result.update(status="HOLD_EXISTING_SIX_PROOF_VALIDATOR", validator_errors=errors)
        return result
    packet_raw = canonical(packet)
    packet_path = root / ("release-packet.VALIDATED-NOT-SIGNED-" + digest(packet_raw)[:24] + ".json")
    once(packet_path, packet_raw)
    result.update(status="VALIDATED_UNSIGNED_COMBINED_RELEASE_READY",
                  packet_path=str(packet_path), packet_sha256=digest(packet_raw), validator_errors=[])
    return result


# END PR692 ORIGINAL PROOF REUSE
def validate_experimental_paper_packet(root: Path, revision: str,
                                       packet: dict[str, Any], *,
                                       postcas_runtime_series: str | None = None) -> list[str]:
    """Return blockers. No approval from a CI fixture or old V3 model budget."""
    errors: list[str]=[]
    def block(why: str)->None:
        errors.append("EXPERIMENTAL_PAPER_BLOCKED: "+why)

    if not revision.startswith("V3-") or packet.get("strategy_revision")!=revision:
        block("exact V3 revision not pinned")
    if (packet.get("kind")!="SUCCESSOR_STRATEGY_CAUSAL_RELEASE_EVIDENCE_V1"
            or packet.get("paper_phase")!="EXPERIMENTAL_PAPER_ONLY"
            or packet.get("status")!="READY_WITH_EXPLICIT_EXPERIMENTAL_PAPER_APPROVAL"):
        block("wrong experimental Paper release packet")
    if (packet.get("explicit_human_release_decision")!="APPROVED_EXPERIMENTAL_PAPER"
            or packet.get("real_money_actions") is not False
            or packet.get("paper_only") is not True
            or packet.get("automatic_activation") is not False):
        block("human-authorized Paper-only and no-auto-start required")
    for k in ("code_fingerprint_sha256","strategy_fingerprint_sha256"):
        v=packet.get(k)
        if not isinstance(v,str) or not SHA.fullmatch(v):
            block("invalid pinned "+k)
    route=packet.get("primary_decision_route","PROVIDER_MODEL_P4")
    if route not in ("PROVIDER_MODEL_P4",FREE_RULE_ROUTE):
        block("unknown primary decision route")
    free_rule=route==FREE_RULE_ROUTE
    scope=packet.get("bounded_research_scope")
    if not isinstance(scope,dict):
        scope={}
    for k,maximum in (("max_candidates",500),("max_model_http_attempts_including_retries",1000),
                      ("max_observation_days",21)):
        v=scope.get(k)
        if free_rule and k=="max_model_http_attempts_including_retries":
            if type(v) is not int or v!=0:
                block("free-rule max_model_http_attempts_including_retries must be zero")
        elif (free_rule and k in ("max_candidates", "max_observation_days")
              and all(field in scope and scope[field] is None
                      for field in ("max_candidates", "max_observation_days"))):
            continue
        elif type(v) is not int or not 1<=v<=maximum:
            block("missing/invalid finite "+k)
    for k in ("deduplicate_pair_clock","mandatory_real_6h_24h_and_censored_followups",
              "stop_when_budget_exhausted"):
        if scope.get(k) is not True:
            block("missing "+k)
    risk=packet.get("frozen_execution_risk")
    if not isinstance(risk,dict):
        risk={}
    for k,want in (("taker_pct_each_side",0.6),("scout_eur",50),("stage2_eur",50)):
        if risk.get(k)!=want: block("altered "+k)
    for k in ("kraken_online_spot_eur","true_pit_1m5m15m_atr_stop",
              ("full_rule_p4_decision_before_any_paper_buy" if free_rule else "full_model_decision_before_any_paper_buy"),
              "stop_stage2_spread_slippage_required","no_real_orders",
              "no_h3_h6_auto_activation"):
        if risk.get(k) is not True: block("missing risk "+k)
    if packet.get("economic_alpha_claimed") is not False:
        block("Paper experiment cannot claim economic alpha")
    if packet.get("post_experiment_promotion_requires_economic_gate") is not True:
        block("later economic promotion gate missing")
    if packet.get("fixed_api_cost_limit_user_authorized") is not (not free_rule):
        block("explicit zero provider budget required" if free_rule else "new fixed-cost budget authorization missing")
    # Pre-cutover requirement is a physically verified dry run, not a
    # POST-cutover ACK (requiring post ACK to authorize cutover is circular).
    # Post-cutover ACK is checked later by the existing cloud+Mini-PC monitors.
    if packet.get("physical_single_writer_cutover_dry_run_passed") is not True:
        block("physical single-writer transition dry run missing")
    if packet.get("physical_single_writer_cutover_ack_obtained") is True:
        block("release packet falsely claims post-cutover ACK before activation")
    rows=packet.get("experimental_paper_technical_proofs")
    if not isinstance(rows,list) or len(rows)!=len(PROOFS) or any(not isinstance(x,dict) for x in rows):
        block("six actual technical evidence rows required")
        return errors
    by_id={x.get("id"):x for x in rows}
    if len(by_id)!=len(rows) or set(by_id)!=PROOFS:
        block("technical proof IDs mismatch or duplicated")
    # BEGIN PR692 ORIGINAL PROOF REUSE
    retained_pins = None
    pr699_pins = None
    postcas_pins = None
    retained = {
        "V3_REAL_MODEL_COIN_PIT_P4_INPUT_E2E": "81562fc742be9d3d348a4d3d7de652c67657976ed0afebf2936df751c40a4922",
        "V3_JOURNAL_REASONS_ERRORS_6H24H_FOLLOWUP_CENSURE": "97df702b53314a03a671e878c36f2fb3bc0eed735db27d5048825097c20fa56c",
    }
    retained_pr699 = {
        "V3_REAL_MODEL_COIN_PIT_P4_INPUT_E2E": "537af1118cfa3090c4760ad346e0454e7c4b624f1236857e832cde708c81d990",
        "V3_JOURNAL_REASONS_ERRORS_6H24H_FOLLOWUP_CENSURE": "6759eb883486ba9fa59f27b35d2616409e06812999f91bb9e17358ec81fa4098",
    }
    if "historical_proof_reuse" in packet:
        if "same_series_runtime_transition" in packet:
            block("same-series runtime evidence cannot relabel historical proof reuse")
        if free_rule and packet["historical_proof_reuse"] == "PR692_ORIGINALS_EXACT_STAGE_EQUIVALENCE_V1":
            retained_pins = _pr692_original_proof_pins()
            pr699_pins = _pr692_original_proof_pins(pr699=True)
        elif (free_rule and packet["historical_proof_reuse"] ==
              "PR699_PR700_EXACT_POSTCAS_REUSE_20261124_V1"
              and postcas_runtime_series == "PAPER-V3-20261124T140152Z"):
            pr699_pins = _pr692_original_proof_pins(pr699=True, postcas_reuse=True)
            if pr699_pins is not None:
                # Historical dry-run envelope stays bound to 23 Nov and its
                # original runtime. It is NOT a current CAS receipt.
                postcas_pins = (
                    "f85ed0274b476523760d873425b001563c356f5093b175c68a3b28c332a5d317",
                    "79847897c37276f3c572d1bc509a367ae96a956dc30d91b880c167ad489b49c2")
        if retained_pins is None and postcas_pins is None:
            block("historical proof reuse stage or scope not verified")
    component_scoped = "affected_component_evidence" in packet
    if component_scoped:
        error = _r7_component_scope_error(root, packet, postcas_runtime_series, by_id)
        if error:
            block("affected-component evidence: " + error)
    # END PR692 ORIGINAL PROOF REUSE
    for name in PROOFS:
        x=by_id.get(name)
        if not isinstance(x,dict):
            continue
        if x.get("status")!="VERIFIED_PHYSICAL_OR_CLOUD_E2E":
            block(name+" not physically verified")
        path=x.get("evidence_path")
        digest=x.get("sha256")
        if (not isinstance(path,str) or not path.startswith("research/")
                or Path(path).is_absolute() or ".." in Path(path).parts):
            block(name+" invalid path")
            continue
        try:
            target=(root/path)
            research=(root/"research").resolve(strict=True)
            resolved=target.resolve(strict=True)
            if (target.is_symlink() or not resolved.is_relative_to(research)
                    or not target.is_file()):
                raise ValueError("evidence path escapes guarded research")
            data=target.read_bytes()
        except (OSError,ValueError):
            block(name+" evidence file absent or unsafe path")
            continue
        if not isinstance(digest,str) or not SHA.fullmatch(digest) or hashlib.sha256(data).hexdigest()!=digest:
            block(name+" evidence SHA mismatch")
            continue
        content_error=_evidence_content_error(
            name,data,expected_code_sha=packet.get("code_fingerprint_sha256"),
            expected_strategy_sha=packet.get("strategy_fingerprint_sha256"),free_rule=free_rule)
        # BEGIN PR692 ORIGINAL PROOF REUSE
        if component_scoped and name != _R7_CAS_PROOF_ID:
            evidence = packet.get("affected_component_evidence")
            if _r7_component_evidence_shape(evidence):
                choice = evidence["proofs"][name]
                content_error = _evidence_content_error(
                    name, data, expected_code_sha=choice["code_sha256"],
                    expected_strategy_sha=choice["strategy_sha256"], free_rule=free_rule)
            else:
                content_error = name + " invalid affected-component evidence"
        elif (name == "V3_SINGLE_WRITER_FENCE_CLOUD_CAS_DRYRUN"
                and "same_series_runtime_transition" in packet):
            content_error = _same_series_runtime_transition_error(
                name, data, packet, postcas_runtime_series)
        elif (content_error and "same_series_runtime_transition" in packet
                and ((name in _SAME_SERIES_RETAINED_ORIGINALS
                      and digest == _SAME_SERIES_RETAINED_ORIGINALS[name])
                     or _r7_failed_activation_parent(packet["same_series_runtime_transition"], postcas_runtime_series)
                     or (_r7_routine_scope_requested(packet, postcas_runtime_series)
                         and name in _R7_ROUTINE_ORIGINALS))):
            content_error = _same_series_retained_scope_error(
                root, name, data, packet, postcas_runtime_series, by_id)
        elif content_error and retained_pins and retained.get(name) == digest:
            content_error = _evidence_content_error(
                name,data,expected_code_sha=retained_pins[0],
                expected_strategy_sha=retained_pins[1],free_rule=True)
        elif content_error and pr699_pins and retained_pr699.get(name) == digest:
            content_error = _evidence_content_error(
                name,data,expected_code_sha=pr699_pins[0],
                expected_strategy_sha=pr699_pins[1],free_rule=True)
        elif (content_error and postcas_pins
                and name == "V3_SINGLE_WRITER_FENCE_CLOUD_CAS_DRYRUN"
                and digest == "191e08058ca1ac2f2075618fb93c8ab6ba1fdc00bce132ea671cb90d859bfc20"):
            content_error = _evidence_content_error(
                name,data,expected_code_sha=postcas_pins[0],
                expected_strategy_sha=postcas_pins[1],free_rule=True)
        # END PR692 ORIGINAL PROOF REUSE
        if content_error:
            block(content_error)
    return errors


def native_source_closure_readonly_main(argv:list[str]|None=None)->int:
    """Emit source-stage observations without touching Windows/Cloud/runtime."""
    parser=argparse.ArgumentParser(
        description="V3 experimental Paper stage: static source/dependency readback ONLY")
    parser.add_argument("--source-closure-readonly",action="store_true",required=True)
    parser.add_argument("--source-root",type=Path,
                        default=Path(__file__).absolute().parent.parent)
    args=parser.parse_args(argv)
    report=assess_v3_native_source_import_closure(args.source_root)
    # No output file, pip install, runtime imports, git pull or activation.
    report["inspection_authority"]="SOURCE_ONLY_NO_ORIGINALHOST_OR_CLOUD_ACK"
    report["runtime_dependency_versions_verified"]=False
    report["candidate_checkout_path"]=str(args.source_root.absolute())
    print(json.dumps(report,sort_keys=True,ensure_ascii=True,indent=2))
    return 0 if report["static_local_import_closure_complete"] else 2


if __name__=="__main__":
    raise SystemExit(native_source_closure_readonly_main())
