#!/usr/bin/env python3
"""Original V3 Paper native one-shot dispatcher and authenticated Windows entry.

The released entry requires exact independent admission and retained stage
bytes. All three phases retain the existing native lock and Cloud release
checks; the first scanner defaults to the free rule route. Read-only modes
remain inert. Source/CI completion never attests physical activation.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

# The readonly CLI calls this bootstrap BEFORE any project import. A later
# authorized host bootstrap may use the returned native module; this loader
# itself never invokes a worker, reads credentials or installs a Task.
def load_native_runtime_snapshot(*, repo_sha: str, proposed_series_id: str):
    import importlib.abc
    import importlib.util
    import marshal
    from types import MappingProxyType

    if (not isinstance(repo_sha, str) or not re.fullmatch(r"[a-f0-9]{40}", repo_sha)
            or not isinstance(proposed_series_id, str)
            or not re.fullmatch(r"PAPER-V3-[0-9]{8}T[0-9]{6}Z", proposed_series_id)
            or not sys.flags.isolated or not sys.dont_write_bytecode):
        raise ValueError("isolated -I -B interpreter and exact release proposal required")
    datetime.strptime(proposed_series_id, "PAPER-V3-%Y%m%dT%H%M%SZ")
    root = Path(__file__).absolute().parent.parent
    marker = root / "v3-paper-inactive-source-manifest.json"
    if (marker.is_symlink() or not marker.is_file() or marker.stat().st_size > 131072):
        raise ValueError("bounded original stage manifest required")
    manifest_bytes = marker.read_bytes()
    manifest = json.loads(manifest_bytes)
    if (manifest.get("source_git_sha") != repo_sha
            or root.name != "V3Paper-INACTIVE-" + repo_sha[:12]
            or root.parent.name != "Staging"):
        raise ValueError("exact immutable inactive stage required")
    rows = manifest.get("source_manifest")
    if not isinstance(rows, list) or not 20 <= len(rows) <= 350:
        raise ValueError("bounded staged byte inventory required")
    source = {}
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("invalid staged snapshot row")
        rel, digest = row.get("relative_path"), row.get("sha256")
        if (not isinstance(rel, str) or not re.fullmatch(r"[A-Za-z0-9_./-]+", rel)
                or rel.startswith("/") or ".." in Path(rel).parts or "//" in rel
                or rel in source or not isinstance(digest, str)
                or not re.fullmatch(r"[a-f0-9]{64}", digest)):
            raise ValueError("invalid staged snapshot row")
        target = root / rel
        if (not target.is_file() or target.is_symlink()
                or any(p.is_symlink() or getattr(p, "is_junction", lambda: False)()
                       for p in (target.parent, *target.parents))
                or target.stat().st_size > 524288):
            raise ValueError("unsafe staged snapshot path")
        raw = target.read_bytes()
        if hashlib.sha256(raw).hexdigest() != digest:
            raise ValueError("staged snapshot byte drift: " + rel)
        source[rel] = raw
    # Compile the retained bytes, NEVER SourceFileLoader.get_code()/a .pyc.
    # The same code objects are retained by the finder and executed below.
    codes = MappingProxyType({rel: compile(raw, str(root / rel), "exec",
                                         dont_inherit=True, optimize=0)
                              for rel, raw in source.items() if rel.endswith(".py")})
    source = MappingProxyType(source)
    loaded = set()
    class SnapshotFinder(importlib.abc.MetaPathFinder, importlib.abc.Loader):
        def find_spec(self, fullname, path=None, target=None):
            rel = fullname.replace(".", "/")
            candidate = rel + ".py"
            package = rel + "/__init__.py"
            if package in codes:
                return importlib.util.spec_from_loader(fullname, self, is_package=True)
            if candidate in codes:
                return importlib.util.spec_from_loader(fullname, self)
            if any(key.startswith(rel + "/") for key in codes):
                return importlib.util.spec_from_loader(fullname, self, is_package=True)
            if fullname.split(".")[0] in {key.split("/")[0].removesuffix(".py") for key in codes}:
                raise ImportError("local module outside immutable runtime snapshot: " + fullname)
            return None
        def create_module(self, spec):
            return None
        def exec_module(self, module):
            rel = module.__name__.replace(".", "/")
            rel = rel + "/__init__.py" if module.__spec__.submodule_search_locations is not None else rel + ".py"
            if rel not in codes:  # namespace only, no executable bytes
                module.__path__ = [str(root / module.__name__.replace(".", "/"))]
                return
            module.__file__ = str(root / rel)
            module.__spec__.origin = module.__file__
            loaded.add(rel)
            exec(codes[rel], module.__dict__)

    # All project references in the RETURNED module must be freshly imported
    # through this retained snapshot. Never reuse sys.modules from a checkout.
    local_names = {rel[:-3].replace("/", ".").removesuffix(".__init__") for rel in codes}
    prefixes = {name.split(".")[0] for name in local_names}
    for name in list(sys.modules):
        if name.split(".")[0] in prefixes:
            del sys.modules[name]
    finder = SnapshotFinder()
    sys.meta_path.insert(0, finder)
    import importlib
    native = importlib.import_module("paper_evaluator.v3_paper_minipc_native_launcher_v1")
    native._require_staged_v3_source_manifest(repo_sha=repo_sha)
    # Optional economics consumes only bytes retained by the authenticated
    # staged loader. It never imports tools from a mutable working directory.
    native._PAPER_ECONOMICS_SOURCES = MappingProxyType({
        name: raw for name, raw in source.items() if name.startswith("tools/r7_strategy/") or
        name in ("paper_evaluator/v3_paper_position_protection_v1.py",
                 "tools/mistral-transfer.psm1")
    })
    # Import the entire existing static closure, including deferred strategy
    # modules. The readonly CLI prohibits network/process/write effects.
    for rel in manifest["static_transitive_closure_files"]:
        if rel not in codes:
            raise ValueError("static closure outside compiled snapshot")
        name = rel[:-3].replace("/", ".")
        if name.endswith(".__init__"):
            name = name[:-9]
        importlib.import_module(name)
    if not set(manifest["static_transitive_closure_files"]).issubset(loaded):
        raise ValueError("runtime closure not completely loaded from retained bytes")
    def digest(value):
        return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                                         allow_nan=False).encode("utf-8")).hexdigest()
    executable = Path(sys.executable)
    code_identity = {
        "kind": "V3_COMPILED_RUNTIME_BYTE_IDENTITY_V1",
        "repo_sha": repo_sha,
        "source_manifest_sha256": hashlib.sha256(manifest_bytes).hexdigest(),
        "python_version": sys.version,
        "python_executable_sha256": hashlib.sha256(executable.read_bytes()).hexdigest(),
        "cache_tag": sys.implementation.cache_tag,
        "optimize": 0,
        "files": [[rel, hashlib.sha256(source[rel]).hexdigest(),
                   hashlib.sha256(marshal.dumps(codes[rel])).hexdigest()]
                  for rel in sorted(codes)],
    }
    code_sha = digest(code_identity)
    bundle = source["research/v3/v3-experimental-paper-all-lessons-bundle-20261011.json"]
    if json.loads(bundle).get("strategy_revision") != native.REVISION:
        raise ValueError("loaded policy revision differs from worker")
    strategy_identity = {
        "kind": "V3_COMPILED_STRATEGY_BYTE_IDENTITY_V1",
        "strategy_revision": native.REVISION,
        "code_fingerprint_sha256": code_sha,
        "policy_utf8_sha256": hashlib.sha256(bundle).hexdigest(),
    }
    proposal = {
        "kind": "V3_RUNTIME_RELEASE_IDENTITY_PROPOSAL_V1",
        "status": "MEASURED_ISOLATED_RUNTIME_NOT_AUTHORIZED",
        "repo_sha": repo_sha,
        "successor_series_id": proposed_series_id,
        "series_status": "PROPOSED_NOT_ISSUED",
        "release_owner": "https://github.com/hoffmannherdecke/kraken-eur-scanner/issues/99",
        "code_identity": code_identity, "strategy_identity": strategy_identity,
        "code_fingerprint_sha256": code_sha,
        "strategy_fingerprint_sha256": digest(strategy_identity),
        "loaded_snapshot_files": sorted(loaded),
        "measurement_pid": os.getpid(),
        "observed_at_utc": datetime.now(timezone.utc).isoformat(),
        "task_changes": False, "cloud_cas_performed": False,
        "paper_release_authorized": False, "real_money_actions": False,
    }
    # This state is local correlation, never an independent authority receipt.
    native._COMPILED_RUNTIME_POLICY_BYTES = bundle
    native._COMPILED_RUNTIME_BINDING = (code_sha, digest(strategy_identity),
                                       repo_sha, proposed_series_id)
    return native, proposal


def _runtime_identity_readonly_bootstrap() -> int:
    parser = argparse.ArgumentParser(description="Measure inactive V3 executable bytes only")
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--runtime-identity-readonly", action="store_true")
    modes.add_argument("--position-parameter-contract-readonly", action="store_true")
    parser.add_argument("--expected-source-sha", required=True)
    parser.add_argument("--proposed-v3-series", required=True)
    parser.add_argument("--expected-strategy-sha")
    parser.add_argument("--parameter-envelope")
    parser.add_argument("--expected-update-sha")
    parser.add_argument("--parameter-origin-source-sha")
    parser.add_argument("--parameter-origin-strategy-sha")
    args = parser.parse_args()
    parameter_inputs = (args.expected_strategy_sha, args.parameter_envelope, args.expected_update_sha)
    origin_inputs = (args.parameter_origin_source_sha, args.parameter_origin_strategy_sha)
    if (args.position_parameter_contract_readonly and (not all(parameter_inputs) or any(origin_inputs) and not all(origin_inputs))
            or args.runtime_identity_readonly and any(parameter_inputs + origin_inputs)):
        parser.error("exact mode-specific read-only inputs required")
    # Measurement process is deliberately incapable of external side effects.
    # Python audit hooks are not an authorization boundary for production.
    def readonly_audit(event, values):
        if (event.startswith(("socket.", "subprocess.", "os.spawn", "os.exec"))
                or event in {"os.system", "os.remove", "os.rename", "os.mkdir", "os.rmdir"}):
            raise PermissionError("runtime measurement forbids side effects: " + event)
        if event == "open":
            mode, flags = values[1], values[2]
            if (isinstance(mode, str) and any(c in mode for c in "wax+")
                    or isinstance(flags, int) and flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC)):
                raise PermissionError("runtime measurement forbids file writes")
    sys.addaudithook(readonly_audit)
    native, proposal = load_native_runtime_snapshot(
        repo_sha=args.expected_source_sha, proposed_series_id=args.proposed_v3_series)
    if args.position_parameter_contract_readonly:
        if proposal["strategy_fingerprint_sha256"] != args.expected_strategy_sha:
            raise ValueError("parameter validator requires exact compiled strategy identity")
        result = native.validate_parameter_contract_readonly(
            Path(args.parameter_envelope), args.expected_update_sha,
            args.proposed_v3_series, args.parameter_origin_strategy_sha or args.expected_strategy_sha,
            args.parameter_origin_source_sha or args.expected_source_sha,
            runtime_strategy_sha=args.expected_strategy_sha)
        print(json.dumps(result, sort_keys=True))
    else:
        print(json.dumps(proposal, sort_keys=True))
    return 0


if __name__ == "__main__" and any(flag in sys.argv for flag in ("--runtime-identity-readonly", "--position-parameter-contract-readonly")):
    raise SystemExit(_runtime_identity_readonly_bootstrap())


def _released_windows_bootstrap() -> int:
    """Task entry: compile retained stage bytes before importing project code."""
    parser = argparse.ArgumentParser(description="Authorized V3 Paper native one-shot")
    parser.add_argument("--released-one-shot", action="store_true", required=True)
    for flag in ("runtime-spec", "approval-json", "approval-cms", "admission-json",
                 "admission-sha256", "expected-source-sha", "host-receipt", "host-cms"):
        parser.add_argument("--" + flag, required=True)
    args = parser.parse_args()
    if sys.platform != "win32":
        raise ValueError("released one-shot requires original Windows")
    spec = _bounded_release_json(Path(args.runtime_spec))
    native, _ = load_native_runtime_snapshot(
        repo_sha=args.expected_source_sha, proposed_series_id=spec["series_id"])
    return native.run_authenticated_windows_spec(args=args, spec=spec)


def _bounded_release_json(path: Path) -> dict[str, Any]:
    if (not path.is_absolute() or path.is_symlink() or not path.is_file()
            or any(p.is_symlink() or getattr(p, "is_junction", lambda: False)()
                   for p in path.parents)
            or not 1 <= path.stat().st_size <= 65536):
        raise ValueError("bounded local original release JSON required")
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("duplicate release JSON field")
            result[key] = value
        return result
    value = json.loads(path.read_bytes(), object_pairs_hook=unique,
                       parse_constant=lambda _: (_ for _ in ()).throw(ValueError("nonfinite JSON")))
    if not isinstance(value, dict):
        raise ValueError("release JSON object required")
    return value


if __name__ == "__main__" and "--released-one-shot" in sys.argv:
    raise SystemExit(_released_windows_bootstrap())

from tools.v3_experimental_paper_technical_gate import (
    FREE_RULE_ROUTE, assess_v3_native_source_import_closure, validate_experimental_paper_packet,
)
from paper_evaluator.v3_paper_minipc_one_candidate_v1 import REVISION
from paper_evaluator.v3_paper_position_protection_v1 import (
    position_inventory, active_followup_candidates, due_purchase_followups, configure_original_inventory_archive,
    MAX_JOURNAL_FILES,
)
from paper_evaluator.v3_paper_native_scanner_input_v1 import (prepare_next_scanner_input,
                                                             PUBLIC_READ_RESERVE_SECONDS,
                                                             economic_pair_context)
from paper_evaluator.v3_paper_positive_source_entry_v1 import utc
from paper_evaluator.v3_paper_cloud_receipt_sync_v1 import (
    TransientCloudReadUnavailable, TransientCloudReceiptAckUnavailable,
    _post_to_existing_relay, _replace_json, read_active_paper_series,
    cloud_transport_exception_detail,
)
from paper_evaluator.v3_paper_minipc_selective_tick_v1 import (
    CloudReleaseGuardError, CloudReleaseClockDeferred,
    released_paper_first_scanner_rule_once,
    released_paper_first_scanner_model_once,
    released_paper_followup_tick_once,
    released_paper_cloud_ack_once,
    _one_canary_owner,
)

def _originalhost_wall_clock_utc() -> datetime:
    """Use actual UTC for a release readback, never the Paper test clock."""
    return datetime.now(timezone.utc)


PHASES = ("FIRST_SCANNER_MODEL_P4", "FOLLOWUP_6H24H72H", "CLOUD_RECEIPT_ACK")
REPEATED_SPEC = "V3_NATIVE_REPEATED_PAPER_RUNTIME_SPEC_V1"
UNBOUNDED_SPEC = "V3_NATIVE_UNBOUNDED_PAPER_RUNTIME_SPEC_V1"
UNBOUNDED_SCOPE = "V3_PAPER_RUNTIME_UNTIL_REVOKED"


class PaperRuntimeLeaseExpired(ValueError):
    pass


def _check_runtime_deadline(deadline: datetime | None) -> None:
    if deadline is not None and _originalhost_wall_clock_utc() >= deadline:
        raise PaperRuntimeLeaseExpired("signed V3 Paper operating window expired")
SERIES = re.compile(r"PAPER-V3-[0-9]{8}T[0-9]{6}Z")
REPO_SHA = re.compile(r"[0-9a-f]{40}")
FILE_SHA = re.compile(r"[0-9a-f]{64}")


_COMPILED_RUNTIME_BINDING = None


def _require_compiled_runtime_binding(phase_args: dict[str, Any]) -> None:
    expected = (phase_args["bundle_sha256"], phase_args["strategy_sha256"],
                phase_args["repo_sha"], phase_args["series_id"])
    if _COMPILED_RUNTIME_BINDING != expected:
        raise ValueError("native dispatch requires exact retained compiled runtime snapshot")


def validate_successor_series_assignment(assignment: Any, *, series_id: str,
        repo_sha: str, bundle_sha256: str, strategy_sha256: str,
        same_series: bool = False) -> None:
    """Correlate the exact successor identity carried by the Notebook CMS.

    The caller verifies the detached CMS against the already trusted Notebook
    key before validating this assignment. No GitHub comment is an input.
    """
    expected = {
        "successor_series_id": series_id, "repo_sha": repo_sha,
        "code_fingerprint_sha256": bundle_sha256,
        "strategy_fingerprint_sha256": strategy_sha256,
    }
    if not same_series:
        expected.update(release_owner="https://github.com/hoffmannherdecke/kraken-eur-scanner/issues/99",
                        decision="ISSUED_FOR_EXACT_RUNTIME_RELEASE")
    if (not isinstance(assignment, dict)
            or any(assignment.get(k) != v for k, v in expected.items())):
        raise ValueError("CMS-bound exact runtime successor-series identity required")
    datetime.strptime(series_id, "PAPER-V3-%Y%m%dT%H%M%SZ")


def validate_one_owner_contract(*, phase: str, series_id: str,
        repo_sha: str, bundle_sha256: str, strategy_sha256: str,
        journal: Path, capture_dir: Path, model_reservations: Path,
        ack_file: Path, read_active_series: Callable) -> None:
    """Reject incomplete/wrong release inputs BEFORE invoking a worker.

    Strongest actual safety is still held in the ORIGINAL native locks and
    fresh active exact Supabase series readback inside each worker. This pure
    validation is NOT a substitute for physical Windows Task proof.
    """
    if (phase not in PHASES or not isinstance(series_id, str)
            or SERIES.fullmatch(series_id) is None
            or not isinstance(repo_sha, str) or REPO_SHA.fullmatch(repo_sha) is None
            or not isinstance(bundle_sha256, str)
            or FILE_SHA.fullmatch(bundle_sha256) is None
            or not isinstance(strategy_sha256, str)
            or FILE_SHA.fullmatch(strategy_sha256) is None
            or not callable(read_active_series)):
        raise ValueError("exact released non-CANARY single-owner identity required")
    paths = (journal, capture_dir, model_reservations)
    if (any(not isinstance(p, Path) or not p.is_dir() or p.is_symlink()
            for p in paths)
            or len({p.resolve() for p in paths}) != 3
            or not isinstance(ack_file, Path)
            or ack_file.is_symlink() or not ack_file.parent.is_dir()
            or ack_file.parent.is_symlink()
            or ack_file.parent.resolve() in {p.resolve() for p in paths}):
        raise ValueError("isolated preexisting Paper source/journal/budget/ACK roots required")


def dispatch_one_owned_paper_phase(*, phase: str,
        series_id: str, repo_sha: str, bundle_sha256: str,
        strategy_sha256: str, journal: Path, capture_dir: Path,
        model_reservations: Path, ack_file: Path,
        read_active_series: Callable[[str], dict[str, Any]],
        candidate: dict[str, Any] | None = None,
        preflight: dict[str, Any] | None = None,
        approval: dict[str, Any] | None = None,
        model_key: str | None = None,
        relay_token: str | None = None,
        clock_now: Callable | None = None,
        cloud_clock_now: Callable | None = None,
        source_capture: Callable | None = None,
        source_acquire: Callable | None = None,
        model_client: Callable | None = None,
        existing_context: dict[str, Any] | None = None,
        source_fetch: Callable | None = None,
        source_ticker: Callable | None = None,
        cloud_post: Callable | None = None,
        max_scanner_candidates: int | None = None,
        position_sweep: bool = False,
        position_execution_contract: dict | None = None,
        require_shared_paper_budget: bool = False,
        observe_position_quotes: bool = False,
        economic_market_context: Callable | None = None,
        protection_recheck_only: bool = False) -> dict[str, Any]:
    """Dispatch exactly ONE phase to its existing locked release-bound worker.

    The caller must independently verify actual Windows Task/PID ownership,
    the old V2R4 Candidate+WAIT stop fence, preserved Lifecycle/PR332 aftercare,
    and six authentic technical E2E proofs BEFORE invoking this function.
    Callable injection is for real integration/testing, not physical authority.
    No callback in this function can itself prove those host facts.
    """
    validate_one_owner_contract(
        phase=phase, series_id=series_id, repo_sha=repo_sha,
        bundle_sha256=bundle_sha256, strategy_sha256=strategy_sha256,
        journal=journal, capture_dir=capture_dir,
        model_reservations=model_reservations, ack_file=ack_file,
        read_active_series=read_active_series)
    common = dict(
        series_id=series_id, journal=journal,
        expected_repo_sha=repo_sha,
        expected_bundle_sha256=bundle_sha256,
        expected_strategy_sha256=strategy_sha256,
        read_active_series=read_active_series)
    if clock_now is not None:
        if not callable(clock_now):
            raise ValueError("invalid single owner clock")
        common["clock_now"] = clock_now
    if cloud_clock_now is not None:
        if not callable(cloud_clock_now):
            raise ValueError("invalid single owner Cloud clock")
        common["cloud_clock_now"] = cloud_clock_now

    if (type(position_sweep) is not bool or type(require_shared_paper_budget) is not bool or
            type(protection_recheck_only) is not bool or (protection_recheck_only and not position_sweep) or
            (position_sweep and (phase!="FOLLOWUP_6H24H72H" or candidate is not None)) or
            (require_shared_paper_budget and phase not in ("FIRST_SCANNER_MODEL_P4","FOLLOWUP_6H24H72H"))):
        raise ValueError("position-sweep is restricted to the existing native followup owner")
    if phase == "FIRST_SCANNER_MODEL_P4":
        # Preserve the original release-pinned three-phase packet identity.
        # No approval and no model key means free-rule P4 by default, never
        # a silent paid API request or an unreviewed fourth writer phase.
        if (not isinstance(candidate, dict)
                or not isinstance(preflight, dict)
                or relay_token is not None or cloud_post is not None
                or source_fetch is not None or source_ticker is not None):
            raise ValueError("first Scanner must use original PIT/release-bound inputs")
        paid=(approval is not None or model_key is not None or
              model_client is not None)
        if paid and (not isinstance(approval,dict)
                     or not isinstance(model_key,str)):
            raise ValueError("partial paid-model inputs forbidden")
        params = dict(common, preflight=preflight, candidate=candidate,
                      capture_dir=capture_dir, model_reservations=model_reservations)
        if source_capture is not None: params["capture"] = source_capture
        if source_acquire is not None: params["acquire"] = source_acquire
        if existing_context is not None: params["existing_context"] = existing_context
        if position_execution_contract is not None:
            if paid:
                raise ValueError("position contract requires original free-rule intake")
            from paper_evaluator.v3_paper_position_protection_v1 import validate_position_execution_contract
            params["position_budget_contract"]=validate_position_execution_contract(
                position_execution_contract,series_id,strategy_sha256)
            params["position_ack_file"]=ack_file
        if require_shared_paper_budget:
            if paid:
                raise ValueError("shared Paper budget requires original free-rule intake")
            params.update(position_ack_file=ack_file,require_shared_paper_budget=True)
        if not paid:
            if max_scanner_candidates is not None:
                params["max_candidates"] = max_scanner_candidates
            if economic_market_context is not None:
                params["economic_market_context"]=economic_market_context
            return released_paper_first_scanner_rule_once(**params)
        # Delegate to the ORIGINAL separately budgeted native owner. It
        # already validates the complete approval BEFORE source/journal
        # mutation; do not add a second duplicate authorization protocol.
        params.update(approval=approval,model_key=model_key)
        if model_client is not None: params["model_client"] = model_client
        return released_paper_first_scanner_model_once(**params)

    if phase == "FOLLOWUP_6H24H72H":
        if ((not position_sweep and not isinstance(candidate, dict)) or preflight is not None
                or approval is not None or model_key is not None
                or relay_token is not None or cloud_post is not None
                or source_acquire is not None or model_client is not None
                or existing_context is not None):
            raise ValueError("followup cannot spend model or post Cloud")
        params = dict(common, candidate=candidate, capture_dir=capture_dir,
                      model_reservations=model_reservations, ack_file=ack_file)
        if source_capture is not None: params["capture"] = source_capture
        if source_fetch is not None: params["fetch"] = source_fetch
        if source_ticker is not None: params["ticker"] = source_ticker
        if position_sweep: params["position_sweep"] = True
        if protection_recheck_only: params["protection_recheck_only"] = True
        if economic_market_context is not None:
            params["economic_market_context"]=economic_market_context
        if observe_position_quotes and position_sweep:
            params["observe_position_quotes"] = True
        if require_shared_paper_budget: params["require_shared_paper_budget"] = True
        if position_execution_contract is not None:
            if not (position_sweep or require_shared_paper_budget):
                raise ValueError("position contract requires existing budget authority")
            from paper_evaluator.v3_paper_position_protection_v1 import validate_position_execution_contract
            params["execution_contract"]=validate_position_execution_contract(
                position_execution_contract,series_id,strategy_sha256)
        return released_paper_followup_tick_once(**params)

    # The only remaining phase is original locked Cloud ACK.
    if position_execution_contract is not None:
        raise ValueError("position contract cannot authorize Cloud ACK")
    if (candidate is not None or preflight is not None
            or approval is not None or model_key is not None
            or not isinstance(relay_token, str) or len(relay_token) < 24
            or any(x is not None for x in (
                source_capture, source_acquire, model_client,
                existing_context, source_fetch, source_ticker))):
        raise ValueError("Cloud ACK cannot source market or spend model")
    params = dict(common, ack_file=ack_file, token=relay_token)
    if cloud_post is not None: params["cloud_post"] = cloud_post
    return released_paper_cloud_ack_once(**params)



def _select_followup_candidate(eligible, due_purchases, checked, resume, resume_turn, streak, *, due_research=()):
    """Bound trade/WAIT priority; prefer mature economic evidence on the other turn."""
    others = eligible - due_purchases
    selection = (due_purchases if due_purchases and (streak < 3 or not others)
                 else others or eligible)
    if resume_turn and resume in selection:
        cid, resume_turn = resume, False
    else:
        # Without this preference a stream of never-checked new candidates
        # can win by ID forever, even on the intended economic research turn.
        # Keep the existing saved-prefix continuation and checked-time rotation.
        preferred = selection & others & set(due_research)
        cid, resume_turn = min(preferred or selection, key=lambda item: (checked.get(item, 0), item)), True
    return cid, resume_turn, streak + 1 if cid in due_purchases else 0


def _reserve_followup_turn(missed_after_scanner, horizon_backlog, due_live_waits):
    """Scheduling hint only: never an authorization or a candidate validity proof."""
    horizons = horizon_backlog.get("horizons", {}) if isinstance(horizon_backlog, dict) else {}
    overdue = horizons.get("overdue", 0) if isinstance(horizons, dict) else 0
    return bool(missed_after_scanner and
                (due_live_waits or (type(overdue) is int and overdue > 0)))


def _followup_missed_after_scanner(reserved_turn, scanner_activity, window_blocked, dispatched):
    """A reserved turn is followed by a normal scanner turn even if it failed."""
    return bool(not reserved_turn and scanner_activity and window_blocked and not dispatched)


def _reconcile_candidate_exception_inventory(read_inventory, acknowledge, exc):
    """Reuse an exact post-failure fold only if all originals are already ACKed."""
    original = read_inventory()
    if original["conflicts"] or original["acked_without_local"]:
        raise exc
    # An exception may follow a durable write. Pending or incomplete history
    # must still enter the original guarded ACK path before another effect.
    if (original.get("original_history_available") is not True
            or original["pending_event_ids"] or original["pending_trade_event_ids"]):
        acknowledge()
        original = read_inventory()
    if original["conflicts"] or original["acked_without_local"] or original["pending_trade_event_ids"]:
        raise exc
    return original


def _due_live_rule_waits(inventory, checked, retry, now, monotonic_now):
    """Reuse the already verified in-memory inventory; no reads or scheduler."""
    from paper_evaluator.v3_paper_wait_observer_v1 import _wait_setup
    due=set()
    for cid,rows in inventory.get("by",{}).items():
        if (monotonic_now-checked.get(cid, -1e20)<30
                or retry.get(cid,(0,0))[0]>monotonic_now
                or any(r["phase"]=="WAIT_EXPIRY" for r in rows)):
            continue
        if not any(r["phase"]=="P4_VALIDATION" and r["result"]=="WAIT" for r in rows):
            continue
        try:
            _,p4,_,ttl,at=_wait_setup(rows)
            if p4["data"].get("rule_based_primary") is True and at<=now<at+timedelta(minutes=ttl):
                due.add(cid)
        except (ValueError,TypeError,KeyError):
            pass
    return due


def _historical_aftercare_admissible(report, unbounded_packet):
    """Keep the legacy finite contract; V3's continuous authority is independent."""
    if unbounded_packet:
        return True
    return ("historical_aftercare_restart" not in report
            and report.get("old_lifecycle_task_running") is True
            and report.get("old_cloudsync_task_running") is True)


def dispatch_after_native_release_readback(*,
        originalhost_readback: Callable[[], dict[str, Any]] | None = None,
        release_root: Path | None = None,
        release_packet: dict[str, Any] | None = None,
        **phase_args: Any) -> dict[str, Any]:
    """Source-only native-owner integration seam; NOT a Windows/Cloud release.

    The future separately authorized ORIGINALHOST operator must supply the
    trusted, freshly collected Windows Task/worker/fence/supervisor proof.
    A caller-created dictionary, CI mock or Cloud flag is NOT physical
    attestation. Six independently collected evidence envelopes must also pass
    the original strict release schema, but even that does not authenticate
    their physical origin without a separate actual release-owner readback. This function neither installs nor starts a Windows Task.
    The CLI below intentionally has NO live argument or execution path.

    On a complete external readback this delegates ONE phase to the exact
    existing locked native writer. That worker independently re-reads the
    active Cloud series while holding its original OS-native owner lock.
    """
    required = (
        "phase", "series_id", "repo_sha", "bundle_sha256",
        "strategy_sha256", "journal", "capture_dir",
        "model_reservations", "ack_file", "read_active_series",
    )
    if not callable(originalhost_readback) or any(
            key not in phase_args for key in required):
        raise ValueError("independent native owner and release inputs required")
    # Testing/replay clocks remain available to source-only phase unit tests,
    # but a RELEASED native host boundary may not accept an injected time.
    # Otherwise an old physical host readback could be made to look fresh.
    if "clock_now" in phase_args:
        raise ValueError("native originalhost boundary forbids injected clock override")
    if any(k in phase_args for k in ("position_execution_contract","require_shared_paper_budget")):
        raise ValueError("native originalhost boundary forbids injected position contract or budget mode")
    wait_review_permitted=phase_args.pop("_wait_review_permitted",False)
    if type(wait_review_permitted) is not bool or (wait_review_permitted and (
            phase_args.get("phase")!="FOLLOWUP_6H24H72H" or phase_args.get("position_sweep") is True)):
        raise ValueError("WAIT intake requires the existing protected followup cycle")
    validate_one_owner_contract(
        **{key: phase_args[key] for key in required})
    # Never turn a caller-provided six_proofs=True (or a Cloud config flag)
    # into release authority. Parse all six immutable, source-specific proof
    # envelopes with the EXISTING shared technical gate first. Their original
    # host/Cloud provenance must also be corroborated by the separate actual
    # release owner; successful schema/hashes are NOT physical attestation.
    if (not isinstance(release_root, Path) or release_root.is_symlink()
            or not release_root.is_dir()
            or not isinstance(release_packet, dict)
            or release_packet.get("strategy_revision") != REVISION
            or release_packet.get("strategy_fingerprint_sha256") !=
                phase_args["strategy_sha256"]):
        raise ValueError("pinned original technical release evidence missing")
    if (release_packet.get("primary_decision_route")==FREE_RULE_ROUTE
            and any(phase_args.get(key) is not None
                    for key in ("approval","model_key","model_client"))):
        raise ValueError("free-rule release forbids paid-model inputs")
    # Historical pre-CAS evidence remains evidence of its original run.
    # Only the exact already committed successor may reuse it, and only
    # the authenticated current repeated-runtime authority below can run it.
    postcas_reuse = (release_packet.get("historical_proof_reuse") ==
                     "PR699_PR700_EXACT_POSTCAS_REUSE_20261124_V1")
    same_series_transition = "same_series_runtime_transition" in release_packet
    if same_series_transition and "historical_proof_reuse" in release_packet:
        raise ValueError("same-series runtime evidence cannot relabel historical proof reuse")
    if postcas_reuse or same_series_transition:
        proof_errors = validate_experimental_paper_packet(
            release_root, REVISION, release_packet,
            postcas_runtime_series=phase_args["series_id"])
    else:
        proof_errors = validate_experimental_paper_packet(
            release_root, REVISION, release_packet)
    if proof_errors:
        raise ValueError("six independent release proof envelopes incomplete: "
                         + proof_errors[0])
    # Proof-file integrity is insufficient when that valid packet describes
    # a different bundle from the exact runtime about to execute. The
    # external host approval and real Cloud series must pin this SAME code.
    if release_packet.get("code_fingerprint_sha256") != phase_args["bundle_sha256"]:
        raise ValueError("six-proof release packet code fingerprint differs from worker bundle")
    # The independently authenticated originalhost release owner MUST have
    # reviewed the exact same six-proof packet, not a different packet for
    # the same series/repository. The packet's individual files/hashes were
    # verified above by the ONE existing technical gate. This is identity
    # correlation only; its self-hash does not authenticate physical origin.
    try:
        packet_bytes = json.dumps(
            release_packet, sort_keys=True, separators=(",", ":"),
            allow_nan=False).encode("utf-8")
    except (TypeError, ValueError, UnicodeError) as exc:
        raise ValueError("native release packet cannot be canonically hashed") from exc
    if not 0 < len(packet_bytes) <= 65536:
        raise ValueError("native release packet size invalid")
    expected_release_packet_sha256 = hashlib.sha256(packet_bytes).hexdigest()
    # The independent originalhost task/process/fence and Cloud readbacks are
    # checked separately below and again under the existing native writer lock.
    phase = phase_args["phase"]
    series_id = phase_args["series_id"]
    pin = phase_args["repo_sha"]
    _require_compiled_runtime_binding(phase_args)
    report = originalhost_readback()
    if not isinstance(report, dict):
        raise ValueError("original native host readback missing")
    research = release_packet.get("bounded_research_scope")
    unbounded_packet = (isinstance(research, dict) and "max_observation_days" in research
                        and research["max_observation_days"] is None)
    runtime_lease = report.get("runtime_lease", {})
    if unbounded_packet != (runtime_lease.get("scope") == UNBOUNDED_SCOPE):
        raise ValueError("Paper packet and authenticated runtime scope disagree")
    # Enforce the SAME native Python process correlation even if callers use
    # this lower-level source-only release seam rather than the higher-level
    # Windows one-shot wrapper. A host callback's good-looking approval flags
    # are not proof that it observed the ACTUAL invoking OS process.
    # This is a necessary identity-consistency check, NOT independent source
    # authentication, signer-role trust or authorization of a Paper release.
    parent_pid, parent_birth = _observed_originalhost_parent_identity(report)
    if parent_pid != os.getpid():
        raise ValueError("originalhost release parent PID differs from invoking writer")
    for digest_field in ("native_task_action_sha256",
                         "native_task_launcher_file_sha256"):
        digest = report.get(digest_field)
        if not isinstance(digest, str) or FILE_SHA.fullmatch(digest) is None:
            raise ValueError("originalhost release original Task/source digest missing")
    # Parse only process chronology here: do NOT consume the actual-wall-
    # clock read used by the EXISTING 90-second native release and post-relay
    # freshness gates. Duplicate clock reads could skip the latter guard.
    try:
        stamp = report["observed_at_utc"]
        if not isinstance(stamp, str) or len(stamp) > 40:
            raise ValueError("invalid timestamp")
        parent_observed = datetime.fromisoformat(
            stamp.replace("Z", "+00:00"))
        if parent_observed.tzinfo is None or parent_observed.utcoffset() is None:
            raise ValueError("missing timezone")
    except (KeyError, AttributeError, ValueError, OverflowError) as exc:
        raise ValueError("originalhost release parent observation invalid") from exc
    if parent_birth > parent_observed:
        raise ValueError("originalhost release parent born after observation")
    if report.get("runtime_release_packet_file_sha256",
                  report.get("approved_six_proof_release_packet_sha256")) != expected_release_packet_sha256:
        raise ValueError("independent originalhost bound a different release packet" if same_series_transition
                         else "independent originalhost approved different six-proof release packet")
    validate_successor_series_assignment(report.get("successor_series_assignment"),
        series_id=series_id, repo_sha=pin,
        bundle_sha256=phase_args["bundle_sha256"],
        strategy_sha256=phase_args["strategy_sha256"], same_series=same_series_transition)
    expected = {
        "kind": "V3_NATIVE_ONE_OWNER_POST_CAS_ORIGINALHOST_READBACK_V1",
        "source": "ORIGINAL_MINIPC_WINDOWS_TASK_PROCESS_AND_FENCE",
        "task_name": "CryptoMiniPC-V3PaperSingleWriter",
        "task_state": "Running",
        "series_id": series_id,
        "release_repo_sha": pin,
        # A matching Git commit alone cannot prove this Windows process
        # actually runs the same pinned source bundle and strategy reviewed
        # in the independent external six-proof release packet. These must
        # come from independent ORIGINALHOST bytes/source observations.
        "release_bundle_sha256": phase_args["bundle_sha256"],
        "release_strategy_sha256": phase_args["strategy_sha256"],
        "old_candidates_task_state": "Disabled",
        "old_wait_task_state": "Disabled",
        "old_candidates_workers_absent": True,
        "old_wait_workers_absent": True,
        "v3_task_one_original_action_verified": True,
        "v3_worker_pinned_source_verified": True,
        "native_writer_owner_singleton_verified": True,
        "original_no_rearm_fence": "CLOUD_COMMITTED",
        "original_supervisor_no_rearm_ack": True,
        "independent_cloud_cas_committed": True,
        "paper_only": True,
        "real_money_actions": False,
    }
    if (any(report.get(key) != value or type(report.get(key)) is not type(value)
            for key, value in expected.items())
            or not _historical_aftercare_admissible(report, unbounded_packet)):
        raise ValueError("native V3 Paper task, fence, aftercare or release gate unverified")
    if not same_series_transition:
        if report.get("six_external_original_e2e_proofs_approved") is not True:
            raise ValueError("historical cutover proof unverified")
        maintenance_fields = (
            "maintenance_cpu_bios_boot_thermal_originalhost_pass",
            "maintenance_windows_drivers_reboots_originalhost_pass",
            "maintenance_scripts_originalhost_source_ack_pass",
            "maintenance_v2r4_restart_and_aftercare_originalhost_pass",
        )
        if (any(report.get(key) is not True or type(report.get(key)) is not bool
                for key in maintenance_fields)
                or report.get("maintenance_release_repo_sha") != pin
                or report.get("maintenance_receipt_kind") !=
                    "V3_EXISTING_MINIPC_MAINTENANCE_ORIGINALHOST_ACK_V1"
                or not isinstance(report.get("maintenance_receipt_sha256"), str)
                or not FILE_SHA.fullmatch(report["maintenance_receipt_sha256"])):
            raise ValueError("final V3 Paper activation blocked until physical maintenance and script acceptance")
        # Both observations use real clock; maintenance may precede the runtime
        # report but cannot claim to occur after it. An already edited SHA is not
        # a current executable source acknowledgement.
        try:
            maintained = datetime.fromisoformat(
                report["maintenance_completed_at_utc"].replace("Z", "+00:00"))
            observed = datetime.fromisoformat(
                report["observed_at_utc"].replace("Z", "+00:00"))
            if (maintained.tzinfo is None or maintained.utcoffset() is None
                    or observed.tzinfo is None or observed.utcoffset() is None
                    or maintained > observed):
                raise ValueError("maintenance receipt time missing or after originalhost readback")
        except (KeyError, AttributeError, TypeError, OverflowError) as exc:
            raise ValueError("originalhost maintenance time invalid") from exc

    # No stale host assertion may authorize even the first public Kraken GET.
    try:
        seen = datetime.fromisoformat(
            report["observed_at_utc"].replace("Z", "+00:00"))
        current = _originalhost_wall_clock_utc()
        if (seen.tzinfo is None or seen.utcoffset() is None
                or current.tzinfo is None or current.utcoffset() is None
                or not 0 <= (current-seen).total_seconds() <= 90):
            raise ValueError("native originalhost release readback stale or future")
    except (KeyError, AttributeError, TypeError, OverflowError) as exc:
        raise ValueError("native originalhost readback timestamp invalid") from exc
    if postcas_reuse or same_series_transition or unbounded_packet:
        # The signed originalhost provider has already checked the live
        # committed CAS receipt, activation binding and exact runtime spec.
        # A historical proof must never authorize a one-shot/pre-CAS path.
        lease = report.get("runtime_lease")
        spec = lease.get("runtime_spec") if isinstance(lease, dict) else None
        if (not isinstance(lease, dict)
                or lease.get("scope") != (UNBOUNDED_SCOPE if unbounded_packet else "V3_PAPER_RUNTIME_REPEATED")
                or not isinstance(lease.get("approval_sha256"), str)
                or FILE_SHA.fullmatch(lease["approval_sha256"]) is None
                or not isinstance(spec, dict)
                or spec.get("kind") != (UNBOUNDED_SPEC if unbounded_packet else REPEATED_SPEC)
                or spec.get("phase") != "REPEATED_PAPER"
                or spec.get("candidate") is not None or spec.get("preflight") is not None
                or any(spec.get(k) != phase_args[k] for k in
                       ("series_id", "repo_sha", "bundle_sha256", "strategy_sha256"))
                or any(spec.get(k) != str(phase_args[k]) for k in
                       ("journal", "capture_dir", "model_reservations", "ack_file"))
                or spec.get("release_root") != str(release_root)):
            raise ValueError("historical post-CAS proof reuse requires exact current repeated runtime authority")
        try:
            lease_start = datetime.fromisoformat(lease["not_before_utc"])
            current = _originalhost_wall_clock_utc()
            if lease_start.utcoffset() is None or lease_start > current:
                raise ValueError("outside current signed operating scope")
            expiry = lease["expires_at_utc"]
            if unbounded_packet:
                if expiry is not None:
                    raise ValueError("unbounded Paper authorization must have null expiry")
            else:
                lease_end = datetime.fromisoformat(expiry)
                if (lease_end.utcoffset() is None or current >= lease_end
                        or not 0 < (lease_end-lease_start).total_seconds() <=
                               release_packet["bounded_research_scope"]["max_observation_days"] * 86400):
                    raise ValueError("outside current signed operating scope")
        except (KeyError, TypeError, ValueError, OverflowError) as exc:
            raise ValueError("historical post-CAS proof reuse requires current runtime lease") from exc
    # No additional run loop, schedule, model call, Paper authority or Cloud
    # writer is introduced here; the existing worker locks and guards own it.
    if "runtime_lease" in report:
        lease = report["runtime_lease"]
        expiry = lease["expires_at_utc"]
        deadline = (None if lease.get("scope") == UNBOUNDED_SCOPE and expiry is None
                    else datetime.fromisoformat(expiry))
        original_cloud_readback = phase_args["read_active_series"]
        original_cloud_clock = phase_args.get("cloud_clock_now")

        def guarded_cloud(series_id):
            _check_runtime_deadline(deadline)
            reply = original_cloud_readback(series_id)
            _check_runtime_deadline(deadline)
            return reply

        def guarded_clock():
            _check_runtime_deadline(deadline)
            return _originalhost_wall_clock_utc().isoformat()

        def guarded_cloud_clock():
            _check_runtime_deadline(deadline)
            return (original_cloud_clock() if original_cloud_clock is not None
                    else guarded_clock())

        def guarded_post(url, token, payload):
            _check_runtime_deadline(deadline)
            return _post_to_existing_relay(url, token, payload)

        phase_args.update(read_active_series=guarded_cloud, clock_now=guarded_clock,
                          cloud_clock_now=guarded_cloud_clock,
                          max_scanner_candidates=release_packet["bounded_research_scope"]["max_candidates"])
        if phase == "CLOUD_RECEIPT_ACK":
            phase_args["cloud_post"] = guarded_post
    # Only the already authenticated and exact SHA-bound release packet may
    # carry the separate Owner-approved budget and strategy decision.
    contract=release_packet.get("position_execution_contract")
    parameter_selection = report.get("position_parameter_selection")
    parameter_hold = False
    if "position_parameter_channel" in report or parameter_selection is not None:
        if runtime_lease.get("scope") != UNBOUNDED_SCOPE or release_packet.get("primary_decision_route") != FREE_RULE_ROUTE:
            raise ValueError("parameter update requires existing exact unbounded free-rule authority")
        if phase != "CLOUD_RECEIPT_ACK":
            if not isinstance(parameter_selection, dict) or set(parameter_selection) != {
                    "status", "contract", "hold_intake", "version", "update_sha256"}:
                contract, parameter_hold = None, True
            else:
                contract = parameter_selection["contract"]
                parameter_hold = parameter_selection["hold_intake"] is not False
            if parameter_hold and phase == "FIRST_SCANNER_MODEL_P4":
                return {"status": "FIRST_SCANNER_POSITION_BUDGET_HOLD",
                        "position_parameter_status": "HOLD_NEW_INTAKE",
                        "model_http_calls": 0, "orders": False, "paper_writer_active": False,
                        "real_money_actions": False}
    if runtime_lease and release_packet.get("primary_decision_route")==FREE_RULE_ROUTE:
        # The authenticated, exact SHA-bound release uses the same adjustable
        # owner-configured Paper budget as the App, read within the native lock.
        # This does NOT activate new exit/Stage2 parameters or grant real money.
        if phase=="FIRST_SCANNER_MODEL_P4" or (
                phase=="FOLLOWUP_6H24H72H" and (phase_args.get("position_sweep") is True
                or (runtime_lease.get("scope")==UNBOUNDED_SCOPE and wait_review_permitted
                    and not parameter_hold and isinstance(phase_args.get("candidate"),dict)
                    and phase_args["candidate"].get("entry_origin") in ("SCANNER","WAIT_RECHECK")))):
            phase_args["require_shared_paper_budget"]=True
    elif contract is None and runtime_lease and phase=="FIRST_SCANNER_MODEL_P4":
        return {"status":"FIRST_SCANNER_POSITION_BUDGET_HOLD",
                "model_http_calls":0,"orders":False,"paper_writer_active":False,
                "real_money_actions":False}
    if contract is not None:
        if not runtime_lease or release_packet.get("primary_decision_route") != FREE_RULE_ROUTE:
            raise ValueError("position contract requires authenticated free-rule runtime lease")
        from paper_evaluator.v3_paper_position_protection_v1 import validate_position_execution_contract
        contract=validate_position_execution_contract(
            contract,phase_args["series_id"],phase_args["strategy_sha256"])
        if phase=="FIRST_SCANNER_MODEL_P4" or (
                phase=="FOLLOWUP_6H24H72H" and (phase_args.get("position_sweep") is True
                or (runtime_lease.get("scope")==UNBOUNDED_SCOPE and wait_review_permitted
                    and not parameter_hold and isinstance(phase_args.get("candidate"),dict)
                    and phase_args["candidate"].get("entry_origin") in ("SCANNER","WAIT_RECHECK")))):
            phase_args["position_execution_contract"]=contract
    result = dispatch_one_owned_paper_phase(**phase_args)
    if parameter_hold and phase == "FOLLOWUP_6H24H72H" and phase_args.get("position_sweep") is True:
        result = {**result, "new_intake_allowed_before_recheck": False,
                  "new_intake_requires_ack_recheck": False,
                  "intake_block_reason": "POSITION_STRATEGY_AUTHORIZATION_HOLD",
                  "position_parameter_status": "HOLD_NEW_INTAKE"}
    return result


def dispatch_after_originalhost_and_cloud_readback(*,
        originalhost_readback: Callable[[], dict[str, Any]] | None = None,
        release_root: Path | None = None,
        release_packet: dict[str, Any] | None = None,
        original_cloud_relay_token: str | None = None,
        **phase_args: Any) -> dict[str, Any]:
    """Use the ORIGINAL authenticated relay for the native locked phase.

    This is an integration function, NOT a separately installed CLI or an
    original Windows proof provider. The caller must independently establish
    the actual Windows Task/PID/fence and approved original six-proof packet.
    The existing phase worker re-reads Cloud *inside its native owner lock*.
    No caller-supplied Cloud readback or transport can become release authority.
    """
    if (not isinstance(original_cloud_relay_token, str)
            or not 24 <= len(original_cloud_relay_token) <= 512
            or any(ch.isspace() for ch in original_cloud_relay_token)):
        raise ValueError("original authenticated V3 Cloud relay token missing")
    # No cloud_callback, alternate relay URL or fake transport can be supplied
    # to this future production-bound entry. Stubs belong to isolated tests.
    prohibited = ("read_active_series", "cloud_post", "relay_token",
                  "clock_now", "cloud_clock_now", "model_client", "source_capture",
                  "source_acquire", "source_fetch", "source_ticker", "position_execution_contract",
                  "require_shared_paper_budget")
    if any(name in phase_args for name in prohibited):
        raise ValueError("caller-injected V3 owner, clock or Cloud transport forbidden")
    phase = phase_args.get("phase")
    if phase not in PHASES:
        raise ValueError("exact original V3 Paper phase required")

    # The released entry obtains ONE externally verified originalhost report
    # before the actual worker acquires its native OS lock. That same report
    # must still be fresh AFTER the authenticated Cloud relay returns under
    # that lock. The separate read-only PR468/469 diagnostic cannot confer
    # this authority or protect the execution path on its own.
    observed_host_stamp: datetime | None = None

    def captured_originalhost_readback() -> dict[str, Any]:
        nonlocal observed_host_stamp
        if observed_host_stamp is not None:
            raise ValueError("originalhost release readback repeated")
        if not callable(originalhost_readback):
            raise ValueError("independent originalhost release provider absent")
        report = originalhost_readback()
        if not isinstance(report, dict):
            raise ValueError("native release originalhost report missing")
        try:
            seen = datetime.fromisoformat(
                report["observed_at_utc"].replace("Z", "+00:00"))
        except (KeyError, AttributeError, TypeError, ValueError, OverflowError) as exc:
            raise ValueError("native release originalhost clock invalid") from exc
        if seen.tzinfo is None or seen.utcoffset() is None:
            raise ValueError("native release originalhost clock lacks timezone")
        observed_host_stamp = seen
        return report

    def original_cloud_readback(series_id: str) -> dict[str, Any]:
        # The pre-existing Edge relay authenticates its request and reads
        # the actual active Paper series. Its config is independently checked
        # by _require_released_paper_cloud inside the original worker lock.
        if observed_host_stamp is None:
            raise ValueError("originalhost release missing before locked Cloud read")
        reply = read_active_paper_series(
            series_id=series_id, token=original_cloud_relay_token)
        # No second relay call or standalone timer. PR468's real post-relay
        # clock principle is applied at the *actual* native phase boundary,
        # where a slow response could otherwise outlive the prior 90s host
        # approval while leaving the worker Cloud sample fresh.
        now = _originalhost_wall_clock_utc()
        if now.tzinfo is None or now.utcoffset() is None:
            raise CloudReleaseGuardError("ORIGINALHOST_TIMESTAMP_INVALID")
        age = (now - observed_host_stamp).total_seconds()
        if age < 0:
            raise CloudReleaseGuardError("ORIGINALHOST_TIMESTAMP_FUTURE")
        if age > 90:
            raise CloudReleaseClockDeferred("ORIGINALHOST_TIMESTAMP_STALE_RECHECK_REQUIRED")
        return reply

    def original_cloud_clock() -> str:
        # The shared Cloud guard may wait for a small future timestamp.
        # Revalidate the actual host observation on every recheck; do not
        # extend its 90-second freshness or the signed runtime authority.
        now = _originalhost_wall_clock_utc()
        if (observed_host_stamp is None or now.tzinfo is None
                or now.utcoffset() is None):
            raise CloudReleaseGuardError("ORIGINALHOST_TIMESTAMP_INVALID")
        age = (now - observed_host_stamp).total_seconds()
        if age < 0:
            raise CloudReleaseGuardError("ORIGINALHOST_TIMESTAMP_FUTURE")
        if age > 90:
            raise CloudReleaseClockDeferred("ORIGINALHOST_TIMESTAMP_STALE_RECHECK_REQUIRED")
        return now.isoformat()

    phase_args["cloud_clock_now"] = original_cloud_clock
    # Only the original Cloud ACK worker receives its existing relay token.
    # The other phases are never allowed to perform a Cloud POST here.
    if phase == "CLOUD_RECEIPT_ACK":
        phase_args["relay_token"] = original_cloud_relay_token
    return dispatch_after_native_release_readback(
        originalhost_readback=captured_originalhost_readback,
        release_root=release_root,
        release_packet=release_packet,
        read_active_series=original_cloud_readback,
        **phase_args)


# Reuse the ONE existing reviewed original Mini-PC inspection script. Its
# output is intentionally NOT a release proof: it cannot attest Cloud CAS,
# actual loaded module identity or the absence of other writer processes.
ORIGINALHOST_READONLY_SCRIPT = "tools/check-minipc-v3-physical-writer-readiness.ps1"
ORIGINALHOST_POWERSHELL = Path(r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe")
ORIGINALHOST_TRADING_ROOT = r"C:\Users\ADMIN\Trading"


def summarize_originalhost_readonly(report: dict[str, Any]) -> dict[str, Any]:
    """Expose a small, safe factual inventory; never mint release authority."""
    if not isinstance(report, dict) or report.get("kind") != (
            "V3_MINIPC_SINGLE_WRITER_PHYSICAL_READONLY_PREFLIGHT_V1"):
        raise ValueError("originalhost physical readonly report kind missing")
    local = report.get("physical_v3_postcas_local_inventory")
    if (not isinstance(local, dict) or local.get("kind") !=
            "V3_NATIVE_POSTCAS_LOCAL_INSPECTION_ONLY_V1"
            or local.get("status") != "NOT_INDEPENDENT_RELEASE_EVIDENCE"
            or local.get("live_paper_activation_authorized") is not False
            or local.get("tasks_changed") != 0
            or local.get("cloud_writes") != 0
            or local.get("model_calls") != 0
            or report.get("new_v3_writer_started") is not False
            or report.get("filesystem_writes") is not False
            or report.get("v2r4_changed") is not False
            or report.get("experimental_paper_release_authorized_by_this_check") is not False):
        raise ValueError("readonly host report claims unsupported authority or effects")
    state = local.get("native_task_state")
    if state not in ("Disabled", "Ready", "Running", "ABSENT", "UNKNOWN"):
        raise ValueError("unrecognized V3 native Task observation")
    return {
        "kind": "V3_NATIVE_ORIGINALHOST_DIAGNOSTIC_HANDOFF_V1",
        "status": "ORIGINALHOST_INVENTORY_ONLY_NO_RELEASE",
        "observed_at_utc": report.get("checked_at_utc"),
        "native_task_state": state,
        # Observed exact native Windows bytes are only a future pin comparison
        # input. A file SHA neither proves the loaded Python process nor CAS.
        "native_task_action_sha256":
            local.get("native_task_action_sha256")
            if isinstance(local.get("native_task_action_sha256"), str)
            and FILE_SHA.fullmatch(local["native_task_action_sha256"])
            else None,
        "native_task_launcher_file_sha256":
            local.get("native_task_launcher_file_sha256")
            if isinstance(local.get("native_task_launcher_file_sha256"), str)
            and FILE_SHA.fullmatch(local["native_task_launcher_file_sha256"])
            else None,
        "native_task_loaded_module_independently_verified": False,
        "native_python_parent_process_observed":
            local.get("native_python_parent_process_observed") is True,
        "native_python_parent_matches_task_action_hint":
            local.get("native_python_parent_matches_task_action_hint") is True,
        "native_python_parent_pid":
            local.get("native_python_parent_pid")
            if type(local.get("native_python_parent_pid")) is int
            and 0 < local["native_python_parent_pid"] < 2147483648 else None,
        "native_python_parent_started_at_utc":
            local.get("native_python_parent_started_at_utc")
            if isinstance(local.get("native_python_parent_started_at_utc"), str)
            and len(local["native_python_parent_started_at_utc"]) <= 40 else None,
        "native_powershell_process_token_is_system":
            local.get("native_powershell_process_token_is_system") is True,
        "native_runtime_identity_independently_verified": False,
        "native_task_uses_old_readonly_launcher":
            local.get("native_task_uses_old_readonly_launcher") is True,
        "old_intake_disabled_observed":
            local.get("old_intake_tasks_disabled") is True,
        "old_aftercare_running_observed":
            local.get("protected_old_aftercare_running") is True,
        "independent_cloud_cas_verified": False,
        "six_original_e2e_proofs_verified": False,
        "source_process_and_fence_authenticated": False,
        "runtime_bootstrap_executable": False,
        "paper_activated": False,
        "model_http_calls": 0,
        "orders": False,
        "windows_task_changes": False,
    }


def read_originalhost_readonly() -> dict[str, Any]:
    """Actual *read-only* Windows inventory, source-only until host deployment.

    No executable V3 writer or CAS/Task/Model side effect. The trusted future
    operator must still collect INDEPENDENT originalhost and Cloud proofs.
    """
    if sys.platform != "win32":
        raise ValueError("originalhost inspection requires the physical Windows host")
    source_root = Path(__file__).absolute().parent.parent
    script = source_root / ORIGINALHOST_READONLY_SCRIPT
    if (not script.is_file() or script.is_symlink()
            or not ORIGINALHOST_POWERSHELL.is_file()
            or ORIGINALHOST_POWERSHELL.is_symlink()):
        raise ValueError("fixed reviewed originalhost PowerShell source absent")
    try:
        result = subprocess.run([
            str(ORIGINALHOST_POWERSHELL), "-NoProfile", "-NonInteractive",
            # Windows host policy denies ordinary .ps1 execution. A single
            # child-process-only override permits this exact reviewed
            # original read-only inspection without changing system/user
            # policy or touching Windows Task configuration.
            "-ExecutionPolicy", "Bypass",
            "-File", str(script), "-TradingRoot", ORIGINALHOST_TRADING_ROOT,
        ], capture_output=True, text=True, timeout=90, check=False)
    except subprocess.TimeoutExpired as exc:
        raise _OriginalhostReadbackHold("POWERSHELL_TIMEOUT") from exc
    except OSError as exc:
        raise ValueError("originalhost readonly inventory unavailable") from exc
    if (result.returncode != 0 or len(result.stdout) > 262144
            or not result.stdout.strip()):
        raise ValueError("originalhost readonly inventory failed or oversized")
    try:
        parsed = json.loads(result.stdout)
    except (ValueError, TypeError) as exc:
        raise ValueError("originalhost readonly inventory invalid JSON") from exc
    return summarize_originalhost_readonly(parsed)




def _read_only_snapshot_time(value: Any, *, source: str,
                             now: datetime) -> datetime:
    """Require real, bounded timestamps without granting release authority.

    Diagnostics have a wider 180s read window than the hard 90s actual
    native release gate: two sequential physical host+relay calls can take
    time. A 10s future tolerance is clock-skew diagnostics ONLY.
    """
    if not isinstance(value, str) or len(value) > 40:
        raise ValueError(source + " read-only snapshot timestamp invalid")
    try:
        stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (ValueError, OverflowError) as exc:
        raise ValueError(source + " read-only snapshot timestamp invalid") from exc
    if stamp.tzinfo is None or stamp.utcoffset() is None:
        raise ValueError(source + " read-only snapshot timestamp lacks timezone")
    age = (now - stamp).total_seconds()
    if not -10 <= age <= 180:
        raise ValueError(source + " read-only snapshot stale or future")
    return stamp


def _require_one_loaded_release_module_root() -> None:
    """Reject imported V3 core modules from another directory BEFORE Paper.

    This is local runtime SOURCE-CONSISTENCY only, not independent proof of
    executed Python bytecode, external Windows Task identity or physical CAS.
    The authoritative originalhost release owner must still attest those.
    """
    source = Path(__file__).absolute()
    root = source.parent.parent
    if (not source.is_file() or source.is_symlink()
            or not root.is_dir() or root.is_symlink()
            or source.parent.is_symlink()):
        raise ValueError("native V3 launcher staged source not regular")
    modules = (
        ("paper_evaluator.v3_paper_minipc_one_candidate_v1",
         "paper_evaluator/v3_paper_minipc_one_candidate_v1.py"),
        ("paper_evaluator.v3_paper_minipc_selective_tick_v1",
         "paper_evaluator/v3_paper_minipc_selective_tick_v1.py"),
        ("paper_evaluator.v3_paper_cloud_receipt_sync_v1",
         "paper_evaluator/v3_paper_cloud_receipt_sync_v1.py"),
        ("tools.v3_experimental_paper_technical_gate",
         "tools/v3_experimental_paper_technical_gate.py"),
    )
    for name, relative in modules:
        module = sys.modules.get(name)
        target = root / relative
        origin = getattr(getattr(module, "__spec__", None), "origin", None)
        path = getattr(module, "__file__", None)
        if (module is None or not isinstance(origin, str)
                or not isinstance(path, str)
                or not target.is_file() or target.is_symlink()
                or target.parent.is_symlink()):
            raise ValueError("native V3 core module source unavailable: " + name)
        # Original import path AND Python import-spec origin must both be the
        # exact existing file within this launcher's single staged root.
        # Never derive a release path from argv, env, user JSON or sys.path.
        if (Path(path).absolute() != target.absolute()
                or Path(origin).absolute() != target.absolute()):
            raise ValueError("native V3 mixed-vintage core module origin: " + name)


def _require_staged_v3_source_manifest(*, repo_sha: str, stage_root: Path | None = None) -> None:
    """Recheck the ONE original pinned inactive stage before a released phase.

    Exact staged file bytes, plus the existing native static import closure,
    must match the original stage manifest and externally approved repo SHA.
    This is a local *source* consistency check, not evidence of loaded Python
    bytecode, independent host provenance, six E2Es, CAS, or Paper authority.
    A caller cannot pass a stage root through the production native entry.
    """
    if not isinstance(repo_sha, str) or REPO_SHA.fullmatch(repo_sha) is None:
        raise ValueError("native staged source requires exact approved repo SHA")
    root = stage_root if stage_root is not None else Path(__file__).absolute().parent.parent
    if (not isinstance(root, Path) or root.is_symlink()
            or getattr(root, "is_junction", lambda: False)()
            or not root.is_dir()
            or root.name != "V3Paper-INACTIVE-" + repo_sha[:12]
            or root.parent.name != "Staging"
            or root.parent.is_symlink()
            or getattr(root.parent, "is_junction", lambda: False)()):
        raise ValueError("native source not in exact original inactive stage")
    marker = root / "v3-paper-inactive-source-manifest.json"
    if marker.is_symlink() or not marker.is_file() or marker.stat().st_size > 131072:
        raise ValueError("native source stage manifest missing or unsafe")
    try:
        manifest = json.loads(marker.read_text(encoding="utf-8"))
    except (ValueError, UnicodeError, OSError) as exc:
        raise ValueError("native source stage manifest invalid") from exc
    if (not isinstance(manifest, dict)
            or manifest.get("kind") != "V3_PAPER_INACTIVE_ISOLATED_SOURCE_STAGE_V1"
            or manifest.get("status") != "STAGED_INACTIVE_CODE_ONLY_NOT_INSTALLED"
            or manifest.get("source_git_sha") != repo_sha
            or manifest.get("v3_paper_activated") is not False
            or manifest.get("task_changes") is not False
            or manifest.get("source_closure_is_only_candidate_not_loaded_code_ack") is not True):
        raise ValueError("native staged source identity or inactivity assertion drift")
    rows = manifest.get("source_manifest")
    if (not isinstance(rows, list) or not 20 <= len(rows) <= 350
            or type(manifest.get("tracked_code_files")) is not int
            or manifest["tracked_code_files"] != len(rows)):
        raise ValueError("native stage source file inventory invalid")
    seen: set[str] = set()
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("native staged source row invalid")
        rel, digest = row.get("relative_path"), row.get("sha256")
        if (not isinstance(rel, str) or len(rel) > 180
                or re.fullmatch(r"[A-Za-z0-9_./-]+", rel) is None
                or rel.startswith("/") or "//" in rel
                or ".." in Path(rel).parts or rel in seen
                or not isinstance(digest, str) or FILE_SHA.fullmatch(digest) is None):
            raise ValueError("native staged source path/digest unsafe or duplicated")
        seen.add(rel)
        target = root / rel
        if not target.is_file() or target.is_symlink():
            raise ValueError("native staged source file absent or linked: " + rel)
        parent = target.parent
        while parent != root:
            if (parent == parent.parent or not parent.is_dir()
                    or parent.is_symlink()
                    or getattr(parent, "is_junction", lambda: False)()):
                raise ValueError("native staged source parent linked or outside")
            parent = parent.parent
        try:
            if target.stat().st_size > 524288 or (
                    hashlib.sha256(target.read_bytes()).hexdigest() != digest):
                raise ValueError("native staged source byte drift: " + rel)
        except OSError as exc:
            raise ValueError("native staged source unreadable: " + rel) from exc
    required = {
        "paper_evaluator/v3_paper_minipc_native_launcher_v1.py",
        "paper_evaluator/v3_paper_minipc_one_candidate_v1.py",
        "paper_evaluator/v3_paper_minipc_selective_tick_v1.py",
        "paper_evaluator/v3_paper_cloud_receipt_sync_v1.py",
        "tools/v3_experimental_paper_technical_gate.py",
        "tools/paper_series_transition_guard.py",
        "research/v3/v3-experimental-paper-all-lessons-bundle-20261011.json",
    }
    closure_files = manifest.get("static_transitive_closure_files")
    if (not required.issubset(seen) or not isinstance(closure_files, list)
            or not 20 <= len(closure_files) <= 512
            or not all(isinstance(rel, str) for rel in closure_files)
            or len(closure_files) != len(set(closure_files))
            or not set(closure_files).issubset(seen)
            or type(manifest.get("static_transitive_closure_file_count")) is not int
            or manifest["static_transitive_closure_file_count"] != len(closure_files)
            or not isinstance(manifest.get("static_transitive_closure_sha256"), str)
            or FILE_SHA.fullmatch(manifest["static_transitive_closure_sha256"]) is None):
        raise ValueError("native staged transitive closure inventory incomplete")
    # Reuse the original AST transitive-import checker, not a second source
    # dependency engine or a self-attesting release signature.
    closure = assess_v3_native_source_import_closure(root)
    if (closure.get("static_local_import_closure_complete") is not True
            or closure.get("candidate_transitive_source_sha256")
                != manifest["static_transitive_closure_sha256"]
            or closure.get("candidate_transitive_file_count") != len(closure_files)
            or {item[0] for item in closure.get("candidate_transitive_files", [])}
                != set(closure_files)):
        raise ValueError("native staged source closure changed after staging")


def _observed_originalhost_parent_identity(report: dict[str, Any]) -> tuple[int, datetime]:
    """OS PID and birth observed separately; does NOT attest loaded modules."""
    if not isinstance(report, dict):
        raise ValueError("originalhost Task/PID/source parent report missing")
    pid = report.get("native_python_parent_pid")
    born = report.get("native_python_parent_started_at_utc")
    if (type(pid) is not int or not 0 < pid < 2147483648
            or not isinstance(born, str) or not 10 <= len(born) <= 40):
        raise ValueError("originalhost Task/PID/source parent identity missing")
    try:
        started = datetime.fromisoformat(born.replace("Z", "+00:00"))
    except (ValueError, OverflowError) as exc:
        raise ValueError("originalhost Task/PID/source parent birth invalid") from exc
    if started.tzinfo is None or started.utcoffset() is None:
        raise ValueError("originalhost Task/PID/source parent birth without timezone")
    return pid, started.astimezone(timezone.utc)


def _require_running_originalhost_source_hint(report: dict[str, Any]) -> None:
    """Correlate *read-only hints* to this launched source; never grant a release.

    The original Windows inspector collects Task action / parent PID / SYSTEM
    observations independently of Python's caller. A matching file digest
    means only that the current launcher bytes equal the inspected Task file:
    it cannot attest the loaded Python module, prevent other native writers,
    prove Cloud CAS, or replace the signed external release-owner gate.
    """
    if not isinstance(report, dict) or report.get("status") != (
            "ORIGINALHOST_INVENTORY_ONLY_NO_RELEASE"):
        raise ValueError("originalhost Task/PID/source diagnostic missing")
    source_file = Path(__file__).absolute()
    try:
        if not source_file.is_file() or source_file.is_symlink():
            raise ValueError("originalhost running launcher is not a regular file")
        local_sha = hashlib.sha256(source_file.read_bytes()).hexdigest()
    except OSError as exc:
        raise ValueError("originalhost running launcher bytes unavailable") from exc
    conditions = (
        report.get("native_task_state") == "Running",
        report.get("native_task_uses_old_readonly_launcher") is False,
        report.get("native_python_parent_process_observed") is True,
        report.get("native_python_parent_matches_task_action_hint") is True,
        report.get("native_powershell_process_token_is_system") is True,
        isinstance(report.get("native_task_action_sha256"), str)
        and FILE_SHA.fullmatch(report["native_task_action_sha256"]) is not None,
        report.get("native_task_launcher_file_sha256") == local_sha,
    )
    if not all(conditions):
        raise ValueError("originalhost Task/PID/source read-only correlation failed")
    _observed_originalhost_parent_identity(report)


class _CycleOriginalhostReadback:
    """Reuse only actual host observations within one unbounded writer cycle.

    The timestamps are never renewed. The per-phase stage, release contract,
    journal fence and fresh locked Cloud authority remain mandatory.
    """
    def __init__(self):
        self._physical = None
        self._authority = None
        self.native_reads = 0
        self.authority_reads = 0

    @staticmethod
    def fresh(report):
        if not isinstance(report, dict):
            return False
        try:
            now = _originalhost_wall_clock_utc()
            stamp = _read_only_snapshot_time(report.get("observed_at_utc"),
                                             source="cycle originalhost", now=now)
            return 0 <= (now - stamp).total_seconds() <= 60
        except (ValueError, TypeError, OverflowError):
            return False

    def observe(self):
        if not self.fresh(self._physical):
            self._physical = read_originalhost_readonly()
            self.native_reads += 1
        return self._physical

    def invalidate(self):
        self._physical = self._authority = None


def dispatch_from_original_windows_one_shot(*,
        originalhost_release_readback: Callable[[], dict[str, Any]] | None = None,
        release_root: Path | None = None,
        release_packet: dict[str, Any] | None = None,
        original_cloud_relay_token: str | None = None,
        _cycle_originalhost: _CycleOriginalhostReadback | None = None,
        **phase_args: Any) -> dict[str, Any]:
    """Windows-only handoff to the ONE existing native V3 Paper dispatcher.

    First observe the running original Task, SYSTEM/Python parent and exact
    on-disk launcher bytes with the already reviewed originalhost PowerShell
    script. These are independent OBSERVATIONS, not proof of release or of
    the loaded module. A separate physical release owner MUST supply the
    authenticated post-CAS Task/fence/maintenance/six-proof readback callback;
    its provenance cannot be manufactured by this Python adapter.

    The isolated released CLI binds the authenticated original operator
    provider. Independent signed evidence and actual Windows observations
    remain mandatory; a caller-made JSON or Task hint is not authority.
    This function registers no Tasks and performs no CAS, model or order itself.
    """
    # Never permit the local Windows diagnostic to stand in for external
    # release authority. On the current originalhost that provider does NOT
    # exist, so calls without it fail before even starting the PowerShell
    # read-only inspection.
    if sys.platform != "win32":
        raise ValueError("native V3 one-shot requires original Windows host")
    if not callable(originalhost_release_readback):
        raise ValueError("independent native originalhost release owner unavailable")
    # Exact source-only native phase parameters still must be screened before
    # any Windows process probe or potential Cloud work. The only actual
    # Cloud callback is installed by dispatch_after_originalhost_and_cloud_readback.
    if (phase_args.get("phase") not in PHASES
            or not isinstance(phase_args.get("series_id"), str)
            or SERIES.fullmatch(phase_args["series_id"]) is None
            or any(key in phase_args for key in (
                "read_active_series", "cloud_post", "relay_token",
                "clock_now", "model_client", "source_capture",
                "source_acquire", "source_fetch", "source_ticker"))):
        raise ValueError("native one-shot phase or injected source invalid")
    # A valid Task Action and on-disk launcher are insufficient if Python has
    # imported core modules from a different checkout or stale stage.
    _require_one_loaded_release_module_root()
    if _cycle_originalhost is not None and (
            type(_cycle_originalhost) is not _CycleOriginalhostReadback
            or not isinstance(release_packet, dict)
            or not isinstance(release_packet.get("bounded_research_scope"), dict)
            or any(key not in release_packet["bounded_research_scope"]
                   or release_packet["bounded_research_scope"][key] is not None
                   for key in ("max_observation_days", "max_candidates"))):
        raise ValueError("cycle host readback requires unbounded writer")
    observed = (_cycle_originalhost.observe() if _cycle_originalhost is not None
                else read_originalhost_readonly())
    _require_running_originalhost_source_hint(observed)
    observed_parent = _observed_originalhost_parent_identity(observed)
    # The existing originalhost PowerShell inspector is a CHILD of the
    # current native launcher Python process. A separate Python process
    # can observe a genuine running V3 Task and reproduce the same source
    # hashes, but MUST NOT borrow that Task's PID/release identity. Bind
    # the independently re-read Windows parent PID to our actual OS PID
    # before requesting any external release approval, Cloud or Paper work.
    # This is process correlation ONLY, not the independent physical
    # release owner, actual loaded-byte proof or six real E2Es.
    if (type(observed_parent[0]) is not int
            or observed_parent[0] != os.getpid()):
        raise ValueError("native originalhost inspector parent is not invoking Python")
    # A local Task/source observation and a valid external release receipt
    # must refer to the SAME Task action and pinned on-disk launcher bytes.
    # Treating them as independent unrelated "green" checks would allow
    # two different source vintages to be combined for one release attempt.
    observed_now = _originalhost_wall_clock_utc()
    observed_stamp = _read_only_snapshot_time(
        observed.get("observed_at_utc"), source="original Windows Task",
        now=observed_now)
    if not 0 <= (observed_now - observed_stamp).total_seconds() <= 90:
        raise ValueError("native original Windows Task observation stale or future")

    def same_originalhost_release_readback() -> dict[str, Any]:
        independent = originalhost_release_readback()
        if not isinstance(independent, dict):
            raise ValueError("independent originalhost release readback missing")
        # Both fingerprints are supplied by the external release owner,
        # NOT copied into its dictionary from the local diagnostic.
        # The native release gate separately checks that owner's physical
        # authenticity, Task state, six proofs, maintenance and Cloud CAS.
        for key in ("native_task_action_sha256",
                    "native_task_launcher_file_sha256"):
            if (not isinstance(independent.get(key), str)
                    or FILE_SHA.fullmatch(independent[key]) is None
                    or independent[key] != observed.get(key)):
                raise ValueError("independent originalhost Task/source fingerprint mismatch")
        # A Task action and on-disk launcher can outlive a restarted Python
        # process. The external owner must independently observe the same
        # OS parent PID AND OS creation time (a PID by itself may be reused).
        if _observed_originalhost_parent_identity(independent) != observed_parent:
            raise ValueError("independent originalhost PID/creation identity mismatch")
        release_stamp = _read_only_snapshot_time(
            independent.get("observed_at_utc"), source="independent release",
            now=_originalhost_wall_clock_utc())
        if abs((release_stamp - observed_stamp).total_seconds()) > 90:
            raise ValueError("originalhost Task and release observations do not overlap")
        # Mandatory local stage-version byte check immediately before the
        # separately authenticated actual phase, not a new release owner.
        _require_staged_v3_source_manifest(repo_sha=phase_args["repo_sha"])
        return independent

    # The actual native release path independently enforces the stricter
    # current 90-second originalhost report at the worker boundary, including
    # after the single locked authenticated Cloud read (PR470). This wrapper
    # compares observations; it does NOT certify loaded PID/module identity
    # or mint an external release authority from local host flags.
    return dispatch_after_originalhost_and_cloud_readback(
        originalhost_readback=same_originalhost_release_readback,
        release_root=release_root, release_packet=release_packet,
        original_cloud_relay_token=original_cloud_relay_token,
        **phase_args)


def preflight_native_windows_one_shot(*,
        proposed_v3_series: str | None = None,
        expected_repo_sha: str | None = None) -> dict[str, Any]:
    """Join original Windows inventory and original Cloud relay read-only.

    The authenticated relay is queried ONLY when a specific exact future
    non-CANARY V3 series was supplied. Its token is read from an existing
    environment secret, NEVER a command-line argument or JSON report.
    Neither observation proves maintenance, loaded PID, committed CAS,
    six genuine E2E release proofs, or user approval. No worker is invoked.
    """
    if proposed_v3_series is not None and (
            not isinstance(proposed_v3_series, str)
            or SERIES.fullmatch(proposed_v3_series) is None):
        raise ValueError("exact non-CANARY proposed V3 Paper series required")
    # Bounded original source-only acceptance: same ONE manifest verifier as
    # the future released native phase. No CLI-supplied path or untrusted pin
    # is ever allowed to substitute for independently approved release SHA.
    if expected_repo_sha is not None:
        _require_staged_v3_source_manifest(repo_sha=expected_repo_sha)
    physical = read_originalhost_readonly()
    cloud = None
    if proposed_v3_series is not None:
        # Verify independently observed time BEFORE spending a relay call.
        # The existing real release owner still requires its stricter 90s
        # originalhost readback INSIDE the native phase boundary.
        physical_stamp = _read_only_snapshot_time(
            physical.get("observed_at_utc"), source="originalhost",
            now=_originalhost_wall_clock_utc())
        # Only the original installed running Task and its observed SYSTEM
        # parent/Action/current launcher SHA may participate in a paired
        # Cloud diagnostic. Caller-controlled reports and stale disabled
        # --read-only staging must not resemble a running native owner.
        _require_running_originalhost_source_hint(physical)
        token = os.environ.get("V3_PAPER_RELAY_TOKEN")
        if (not isinstance(token, str) or not 24 <= len(token) <= 512
                or any(ch.isspace() for ch in token)):
            raise ValueError("original V3 Cloud readback credential unavailable")
        # Reuse the ONE existing authenticated read-only relay; it requires
        # an active exact series. A denied/unknown Cloud state fails closed.
        # This is a POST transport but only its read_active_paper_series action.
        # Do not include the returned config, relay token or raw URL in output.
        reply = read_active_paper_series(series_id=proposed_v3_series,
                                         token=token)
        if (not isinstance(reply, dict)
                or reply.get("series_id") != proposed_v3_series
                or reply.get("status") != "active"
                or reply.get("strategy_revision") != REVISION
                or not isinstance(reply.get("observed_at_utc"), str)):
            raise ValueError("exact authenticated original Cloud series not accepted")
        # A slow relay may outlive a once-fresh originalhost sample.
        # Recheck BOTH observations against the SAME real post-relay UTC
        # instant, not just their mutual timestamps or pre-relay freshness.
        # This remains diagnostic only; real release still requires the
        # separate stricter 90-second native originalhost gate.
        relay_finished_at = _originalhost_wall_clock_utc()
        _read_only_snapshot_time(
            physical["observed_at_utc"], source="originalhost post-relay",
            now=relay_finished_at)
        cloud_stamp = _read_only_snapshot_time(
            reply["observed_at_utc"], source="authenticated Cloud",
            now=relay_finished_at)
        if abs((cloud_stamp - physical_stamp).total_seconds()) > 180:
            raise ValueError("originalhost and Cloud observations do not correlate")
        cloud = {
            "kind": "V3_ORIGINAL_RELAY_ACTIVE_SERIES_READONLY_OBSERVATION_V1",
            "series_id": proposed_v3_series,
            "strategy_revision": REVISION,
            "observed_at_utc": reply["observed_at_utc"],
            "authenticated_cloud_read_only_observed": True,
            "temporal_pair_checked_read_only": True,
            "cloud_cas_independently_proven": False,
            "physical_release_proofs_credited": 0,
        }
    # read_originalhost_readonly already rejects incorrectly shaped/unsafe
    # reports. Its factual hints cannot mint independent release authority.
    return {
        "kind": "V3_NATIVE_WINDOWS_ONE_SHOT_PREFLIGHT_V1",
        "status": "BLOCKED_PENDING_MAINTENANCE_AND_ORIGINAL_RELEASE",
        "diagnostic": physical,
        "cloud_readonly_observation": cloud,
        "cloud_readback_requested": proposed_v3_series is not None,
        "staged_source_manifest_sha256_rechecked_read_only":
            expected_repo_sha is not None,
        "staged_source_sha_is_only_local_source_identity": True,
        "actual_loaded_python_bytecode_independently_verified": False,
        "originalhost_task_process_source_correlated_read_only":
            proposed_v3_series is not None,
        "phase_names": list(PHASES),
        "existing_native_release_entrypoint":
            "dispatch_after_originalhost_and_cloud_readback",
        "premaintenance_activation_allowed": False,
        "independent_task_pid_and_source_ack": False,
        "six_real_technical_e2e_proofs_accepted": False,
        "physical_maintenance_and_script_ack_accepted": False,
        "actual_v3_cloud_cas_committed": False,
        "one_shot_worker_invoked": False,
        "model_http_calls": 0,
        "cloud_writes": 0,
        "windows_task_changes": False,
        "v2r4_changed": False,
        "v3_paper_activated": False,
        "orders": False,
        "real_money_actions": False,
    }



# Diagnostics only: exact static codes from the existing PowerShell operator and
# its helpers. Never publish stderr/stdout, exception arguments or input values.
_ORIGINALHOST_PS_CODES = frozenset("""
V3_ARMED_TWO_CYCLE_AFTERCARE_NOT_RUNNING
V3_ARMED_TWO_CYCLE_BACKUP_OR_PR515_MISMATCH
V3_ARMED_TWO_CYCLE_FENCE_CHANGED
V3_ARMED_TWO_CYCLE_FENCE_UNSAFE
V3_ARMED_TWO_CYCLE_FINAL_FENCE_CHANGED
V3_ARMED_TWO_CYCLE_FINAL_PR515_SOURCE_CHANGED
V3_ARMED_TWO_CYCLE_FOREIGN_FENCE
V3_ARMED_TWO_CYCLE_FUTURE_READBACK
V3_ARMED_TWO_CYCLE_OLD_INTAKE_REARMED
V3_ARMED_TWO_CYCLE_ORIGINALHOST_OR_PINS_INVALID
V3_ARMED_TWO_CYCLE_ORIGINAL_WINDOWS_REQUIRED
V3_ARMED_TWO_CYCLE_SEMANTICS_FAIL
V3_ARMED_TWO_CYCLE_TIMEOUT_HOLD
V3_ARMED_TWO_CYCLE_TIMESTAMP_INVALID
V3_EXCLUSIVE_ARCHIVE_ACL_NOT_PROTECTED
V3_EXCLUSIVE_ARCHIVE_FOREIGN_WRITER
V3_EXCLUSIVE_ARCHIVE_PATH_SCOPE_HOLD
V3_EXCLUSIVE_ARCHIVE_TARGET_EXISTS
V3_EXCLUSIVE_ARCHIVE_UNSAFE_SOURCE
V3_EXCLUSIVE_ARCHIVE_WRONG_HOST_OR_HASH
V3_FORWARD_T0_DUPLICATE_FIELD
V3_FORWARD_T0_NONZERO_OR_WRONG_TYPE
V3_FORWARD_T0_OLD_ONLY_DRIFT
V3_FORWARD_T0_SCHEMA_DRIFT
V3_FORWARD_T0_STALE_OR_ACTOR_DRIFT
V3_FORWARD_T0_UNSAFE_AUTHORITY_FLAG
V3_FORWARD_T0_UTC_FORMAT
V3_FORWARD_T0_UTC_INVALID
V3_GATEB_COORDINATED_ARCHIVE_HOLD
V3_GATEB_COORDINATED_ARCHIVE_TIME_HOLD
V3_GATEB_COORDINATED_ENVELOPE_CMS_HOLD
V3_GATEB_COORDINATED_ENVELOPE_ENCODING_HOLD
V3_GATEB_COORDINATED_ENVELOPE_IDENTITY_HOLD
V3_GATEB_COORDINATED_ENVELOPE_SIZE_HOLD
V3_GATEB_COORDINATED_ENVELOPE_STALE_HOLD
V3_GATEB_COORDINATED_PARTIAL_INPUT_HOLD
V3_GATEB_COORDINATED_REQUEST_EXISTS_HOLD
V3_GATEB_COORDINATED_SCOPE_HOLD
V3_GATE_A_BINDINGS_HOLD
V3_GATE_A_EXISTING_ISSUER_SECRET_HOLD
V3_GATE_A_FRESH_ISSUER_READER_HOLD
V3_GATE_A_HASH_BINDING_HOLD
V3_GATE_A_INDEPENDENT_NOTEBOOK_REQUIRED
V3_GATE_A_INDEPENDENT_READBACK_HOLD_NO_RETRY
V3_GATE_A_ORIGINAL_RECEIPT_HOLD
V3_GATE_A_SQL_EPOCH_HOLD
V3_GATE_A_SQL_HASH_HOLD
V3_INTAKE_LEASE_PAIR_EXACT_TWO_DISTINCT_REQUIRED
V3_INTAKE_LEASE_PAIR_HANDLE_CLOSED
V3_INTAKE_LEASE_PAIR_ORIGINAL_SCOPE_HOLD
V3_INTAKE_LEASE_PAIR_SANDBOX_SCOPE_HOLD
V3_ISSUER_BOUND_NATIVE_RESTORE_ARMED_FENCE_OR_V3_STATE_HOLD
V3_ISSUER_BOUND_NATIVE_RESTORE_HELD_PAIR_HOLD
V3_ISSUER_BOUND_NATIVE_RESTORE_PRODUCTION_RELEASE_HOLD
V3_ISSUER_BOUND_NATIVE_RESTORE_PROTECTED_AFTERCARE_HOLD
V3_ISSUER_BOUND_NATIVE_RESTORE_TASK_NOT_DISABLED
V3_ISSUER_BOUND_NATIVE_RESTORE_TERMINAL_ABORT_HOLD
V3_ISSUER_BOUND_NATIVE_STOP_CURRENT_TASK_IDENTITY_HOLD
V3_ISSUER_BOUND_NATIVE_STOP_FENCE_OR_V3_STATE_HOLD
V3_ISSUER_BOUND_NATIVE_STOP_PRODUCTION_RELEASE_HOLD
V3_ISSUER_BOUND_NATIVE_STOP_PROTECTED_SCOPE_HOLD
V3_ISSUER_BOUND_NATIVE_STOP_SIGNATURE_OR_PIN_HOLD
V3_MARKER_CANCEL_ARCHIVE_EXISTS_OR_FENCE_DRIFT
V3_MARKER_CANCEL_ATOMIC_RENAME_PHYSICAL_ANTIRACE_GATE_NOT_WIRED
V3_MARKER_CANCEL_BAD_HOST_OR_RELEASE_PINS
V3_MARKER_CANCEL_FENCE_CHANGED
V3_MARKER_CANCEL_FOREIGN_MAINTENANCE
V3_MARKER_CANCEL_INDEPENDENT_CLOUD_OR_UNKNOWN_CUSTODY_HOLD
V3_MARKER_CANCEL_INVALID_FENCE_FILE
V3_MARKER_CANCEL_NOT_EXACT_PRESTOP_ARMED
V3_MARKER_CANCEL_ORIGINALHOST_ADMIN_REQUIRED
V3_MARKER_CANCEL_ORIGINALHOST_WINDOWS_REQUIRED
V3_MARKER_CANCEL_POST_EPOCH_CANNOT_USE_PRE_EPOCH_SNAPSHOT
V3_MARKER_CANCEL_POST_EPOCH_ID_INVALID
V3_MARKER_CANCEL_POST_RENAME_READBACK_HOLD_PRESERVE_ARCHIVE
V3_MARKER_CANCEL_PRE_EPOCH_CANNOT_USE_POST_EPOCH_ABORT
V3_MARKER_CANCEL_PRE_EPOCH_EPOCH_ID_FORBIDDEN
V3_MARKER_CANCEL_PRE_EPOCH_INDEPENDENT_CUSTODY_AND_ANTIRACE_HOLD
V3_MARKER_CANCEL_PRE_EPOCH_PHYSICAL_ARCHIVE_NOT_RELEASED
V3_MARKER_CANCEL_PRE_EPOCH_SIGNED_T0_OR_CLOUD_MISMATCH
V3_MARKER_CANCEL_SIGNED_TERMINAL_ABORT_MISMATCH
V3_MARKER_CANCEL_V2R4_ORIGINAL_TASK_STATE_CHANGED
V3_MARKER_CANCEL_V3_TASK_NOT_DISABLED
V3_NATIVE_SOURCE_ONLY_ORIGINAL_WINDOWS_REQUIRED
V3_NOTEBOOK_READER_AUTHENTICATED_INVENTORY_MISMATCH
V3_NOTEBOOK_READER_EXTRA_FIELDS
V3_NOTEBOOK_READER_MISSING_OR_DUPLICATE_FIELD
V3_NOTEBOOK_READER_TIMESTAMP_INVALID
V3_NOTEBOOK_READER_TIMESTAMP_UNPARSEABLE
V3_PAPER_ABANDONED_OPERATOR_HOLD
V3_PAPER_ACTIVATION_REPEATED_RUNTIME_REQUIRED
V3_PAPER_ACTIVATION_REQUEST_DRIFT
V3_PAPER_ACTIVATION_RUNTIME_BINDING_HOLD
V3_PAPER_ACTIVATION_RUNTIME_START_BYTES_HOLD
V3_PAPER_ACTUAL_NATIVE_TASK_PROCESS_SOURCE_HOLD
V3_PAPER_AFTERCARE_MUST_REMAIN_RUNNING
V3_PAPER_AUTHORIZATION_EXPIRED_FENCE_PRESERVED
V3_PAPER_BOOTSTRAP_ARGUMENT_HOLD
V3_PAPER_BOOTSTRAP_DESTINATION_HOLD
V3_PAPER_BOOTSTRAP_LOCAL_TRADING_PATH_REQUIRED
V3_PAPER_CAS_AUDIT_ID_HOLD
V3_PAPER_CAS_AUDIT_PIN_HOLD
V3_PAPER_CAS_DEADLINE_HOLD
V3_PAPER_CAS_EXACT_16_ARGUMENTS_REQUIRED
V3_PAPER_CAS_INDEPENDENT_REQUEST_DRIFT
V3_PAPER_CAS_INSTALL_READER_HOLD
V3_PAPER_CAS_ORIGINAL_INSTALL_SEAM_DRIFT
V3_PAPER_CAS_RESULT_UNKNOWN_NO_RETRY
V3_PAPER_CAS_RUNTIME_BINDING_HOLD
V3_PAPER_COMMITTED_INDEPENDENT_READER_REQUIRED
V3_PAPER_COMPETING_NATIVE_WRITER_HOLD
V3_PAPER_CONCURRENT_OPERATOR_HOLD
V3_PAPER_CURRENT_SUPERVISOR_NO_REARM_ACK_REQUIRED
V3_PAPER_EXACT_EXISTING_TASK_SET_REQUIRED
V3_PAPER_EXISTING_ADMIN_CREDENTIAL_REQUIRED
V3_PAPER_EXISTING_EXECUTOR_CREDENTIAL_REQUIRED
V3_PAPER_FENCE_ACL_HOLD
V3_PAPER_FENCE_FOREIGN_WRITER_HOLD
V3_PAPER_FOLLOWUP_PLAN_EPOCH_PINS_HOLD
V3_PAPER_FOLLOWUP_PREPARED_FENCE_DRIFT
V3_PAPER_FOLLOWUP_READER_EPOCH_DRIFT
V3_PAPER_FOLLOWUP_READER_KIND_HOLD
V3_PAPER_FOLLOWUP_SEAL_ORIGINAL_STOP_DRIFT
V3_PAPER_FOLLOWUP_SEAL_READER_OR_FENCE_HOLD
V3_PAPER_HOST_RECEIPT_KIND_HOLD
V3_PAPER_INDEPENDENT_CURRENT_RECEIPT_HOLD
V3_PAPER_INDEPENDENT_READER_PIN_REQUIRED
V3_PAPER_INDEPENDENT_RECEIPT_BYTES_DRIFT
V3_PAPER_NATIVE_SYSTEM_TASK_REQUIRED
V3_PAPER_NATIVE_TASK_SCOPE_HOLD
V3_PAPER_OLD_INTAKE_NOT_DISABLED
V3_PAPER_OLD_PROCESS_REMAINS
V3_PAPER_OPEN_EPOCH_EXISTING_FENCE_ATTEMPT_OR_WRITER_HOLD
V3_PAPER_ORIGINALHOST_REQUIRED
V3_PAPER_ORIGINAL_FENCE_IDENTITY_HOLD
V3_PAPER_ORIGINAL_PROCESS_SET_REQUIRED
V3_PAPER_ORIGINAL_TASK_XML_DRIFT
V3_PAPER_PINNED_BYTES_HOLD
V3_PAPER_PINNED_STAGE_REQUIRED
V3_PAPER_PLAN_IDENTITY_HOLD
V3_PAPER_POST_START_HEALTH_READBACK_HOLD_NO_RETRY
V3_PAPER_PRECAS_INDEPENDENT_READER_HOLD
V3_PAPER_PRECAS_ROLLBACK_V3_WRITER_NOT_DISABLED
V3_PAPER_PREPARE_DISABLED_ACK_REQUIRED
V3_PAPER_PREPARE_EXISTING_FENCE_OR_UNSAFE_READER_HOLD
V3_PAPER_PREPARE_WRITER_MUST_BE_DISABLED
V3_PAPER_PRESTOP_FENCE_EPOCH_DRIFT
V3_PAPER_PRESTOP_INDEPENDENT_INHIBIT_REQUIRED
V3_PAPER_PRESTOP_ROLLBACK_FENCE_DRIFT
V3_PAPER_PRESTOP_ROLLBACK_ORIGINAL_INTAKE_NOT_RUNNING
V3_PAPER_PRESTOP_ROLLBACK_V3_WRITER_NOT_DISABLED
V3_PAPER_PROCESS_ACTION_AMBIGUOUS
V3_PAPER_PROCESS_BIRTH_OR_COMMAND_DRIFT
V3_PAPER_PROCESS_IDENTITY_HOLD
V3_PAPER_RELEASE_COMMIT_REQUIRED
V3_PAPER_REPLACEMENT_INTAKE_PROCESS_HOLD
V3_PAPER_RESTORE_ARCHIVE_COLLISION_PRESERVE_FENCE
V3_PAPER_RESTORE_ARMED_FENCE_DRIFT
V3_PAPER_RESTORE_HEARTBEATS_MISSING_PRESERVE_FENCE
V3_PAPER_REVIEWED_DISABLED_NATIVE_ACTION_REQUIRED
V3_PAPER_ROLLBACK_INDEPENDENT_TERMINAL_ABORT_REQUIRED
V3_PAPER_RUNTIME_ACTIVATION_BINDING_HOLD
V3_PAPER_RUNTIME_SCOPE_DRIFT
V3_PAPER_RUNTIME_SPEC_BINDING_HOLD
V3_PAPER_RUNTIME_START_CAS_BINDING_HOLD
V3_PAPER_RUNTIME_START_CLOUD_RECEIPT_HOLD
V3_PAPER_RUNTIME_START_MAINTENANCE_HOLD
V3_PAPER_RUNTIME_START_OBSERVATION_WINDOW_HOLD
V3_PAPER_RUNTIME_START_ORIGINAL_PROOF_HOLD
V3_PAPER_RUNTIME_START_PROOF_BINDING_HOLD
V3_PAPER_SEAL_PARAMETER_HOLD
V3_PAPER_SEAL_PINS_HOLD
V3_PAPER_SEAL_SIGNED_REQUEST_DRIFT
V3_PAPER_SEAL_SOURCE_LOCK_DRIFT
V3_PAPER_STARTED_TASK_ACTION_DRIFT
V3_PAPER_SUCCESSOR_SERIES_OUTSIDE_CAS_WINDOW
V3_PAPER_SUPERSESSION_DIGEST_HOLD
V3_PAPER_SUPERSESSION_PINS_REQUIRED
V3_PAPER_TASK_BACKUP_HASH_HOLD
V3_PAPER_UNKNOWN_MODE
V3_PR515_ARMED_ONLY_FENCE_ACL_HOLD
V3_PR515_ARMED_ONLY_FENCE_FILE_OR_SHA_HOLD
V3_PR515_ARMED_ONLY_FOREIGN_FENCE_HOLD
V3_PR515_ARMED_ONLY_FOREIGN_FENCE_WRITER_HOLD
V3_PR515_ARMED_ONLY_FOREIGN_MAINTENANCE_HOLD
V3_PR515_ARMED_ONLY_RECOVERY_HOST_OR_PIN_HOLD
V3_PR515_ARMED_TO_QUIESCED_SOURCE_UNCONDITIONALLY_LOCKED
V3_PR515_MARKER_ONLY_CANCEL_SOURCE_LOCKED_INDEPENDENT_ABORT_CUSTODY_NOT_WIRED
V3_PR515_NATIVE_PHASE_CONFLICT
V3_PR515_NATIVE_STOP_SOURCE_UNCONDITIONALLY_LOCKED
V3_PR515_PHASE_B_EXACT_SIGNED_ISSUER_COMMIT_HOLD
V3_PR515_PHASE_B_EXTERNAL_SCHEDULER_CUSTODY_RELEASE_NOT_AUTHORIZED
V3_PR515_PRECOMMIT_RESTORE_SOURCE_UNCONDITIONALLY_LOCKED
V3_PR515_QUIESCED_EXTERNAL_PID_AND_CAS_CUSTODY_NOT_WIRED
V3_PR661_ABANDONED_MUTEX_HOLD
V3_PR661_ABANDONED_OPERATOR_MUTEX_HOLD
V3_PR661_COMPLETE_SESSION_PRODUCTION_RELEASE_LOCKED
V3_PR661_CONCURRENT_OPERATOR_HOLD
V3_PR661_CURRENT_INTAKE_PROCESS_FAMILIES_MISSING
V3_PR661_EXACT_ARMED_FENCE_HOLD
V3_PR661_FENCE_ACL_UNPROTECTED
V3_PR661_FENCE_ARCHIVE_PRODUCTION_RELEASE_LOCKED
V3_PR661_FENCE_CHANGED_BEFORE_STOP
V3_PR661_FENCE_FOREIGN_WRITER_HOLD
V3_PR661_FENCE_OR_FOREIGN_MAINTENANCE_HOLD
V3_PR661_INDEPENDENT_ISSUER_ACK_REQUIRED
V3_PR661_INTAKE_ACTION_DRIFT
V3_PR661_INTAKE_ACTION_NOT_DISJOINT_FROM_PROTECTED
V3_PR661_INTAKE_ARGUMENT_AMBIGUOUS
V3_PR661_MARKER_PHASE_OR_REPO_HOLD
V3_PR661_NATIVE_ADMIN_HOLD
V3_PR661_NATIVE_HELPER_BLOB_HOLD
V3_PR661_NATIVE_HELPER_PATH_HOLD
V3_PR661_NATIVE_HELPER_READONLY_HOLD
V3_PR661_NATIVE_SIGNED_T0_OR_DRIFT_HOLD
V3_PR661_NATIVE_STOP_ORIGINAL_BACKUP_OR_SOURCE_HOLD
V3_PR661_NATIVE_STOP_UNRELEASED_EFFECTFUL_SOURCE_HARDLOCK
V3_PR661_NATIVE_TASK_OR_PID_NOT_QUIESCENT_LEAVE_FENCE
V3_PR661_NATIVE_WINDOWS_OR_SOURCE_PIN_HOLD
V3_PR661_ORIGINAL_TASK_IDENTITY_OR_STATE_HOLD
V3_PR661_POSTSTOP_FENCE_DRIFT_LEAVE_FENCE
V3_PR661_PROTECTED_ACTION_DRIFT
V3_PR661_RESUME_SESSION_SCOPE_HOLD
V3_PR661_SCHEDULER_PID_EXCLUSIVE_GATE_NOT_YET_PROVEN
V3_PR661_SCOPED_TASK_SET_HOLD
V3_PR661_SESSION_ABORT_FILE_SCOPE_HOLD
V3_PR661_SESSION_NATIVE_NOT_QUIET
V3_PR661_SESSION_NEW_INTAKE_PROCESS_SURVIVED
V3_PR661_SESSION_PRIOR_PROCESS_SURVIVED
V3_PR661_SESSION_REAL_PAIR_REQUIRED
V3_PR661_SESSION_TASK_SCOPE_DRIFT
V3_PR661_SIGNED_ISSUER_PRESTOP_HOLD
V3_PR661_V3_WRITER_NOT_DISABLED
V3_PRECAS_ADMINISTRATOR_REQUIRED
V3_PRECAS_ARMED_FENCE_ACL_DRIFT_LEAVE_FENCE
V3_PRECAS_ARMED_FENCE_CONTENT_DRIFT_LEAVE_FENCE
V3_PRECAS_ARMED_FENCE_FILE_DRIFT_LEAVE_FENCE
V3_PRECAS_ARMED_FENCE_FOREIGN_WRITER_LEAVE_FENCE
V3_PRECAS_ARMED_NOT_ACKED_LEAVE_FENCE
V3_PRECAS_BAD_PROCESS_INVENTORY
V3_PRECAS_CONFLICTING_OR_EXISTING_FENCE
V3_PRECAS_FENCE_RACE
V3_PRECAS_FRESH_XML_OR_PR515_PREVIEW_MISSING
V3_PRECAS_INTAKE_IDENTITY_CHANGED
V3_PRECAS_NATIVE_ARGUMENTS_AMBIGUOUS
V3_PRECAS_NATIVE_PROCESS_OWNER_NOT_UNIQUE
V3_PRECAS_NATIVE_PROCESS_ROOTS_UNVERIFIED
V3_PRECAS_NATIVE_QUIESCENCE_UNKNOWN_LEAVE_ARMED_FENCE
V3_PRECAS_NOT_EXACT_READY_V2R4
V3_PRECAS_PROTECTED_AFTERCARE_MUST_KEEP_RUNNING
V3_PRECAS_SOURCE_OR_REVIEWED_PINS_INVALID
V3_PRECAS_SUPERVISOR_SCHEDULE_OR_OWNER_DRIFT
V3_PRECAS_UNEXPECTED_NATIVE_INTAKE_STATE_LEAVE_FENCE
V3_PRECOMMIT_ARCHIVE_COLLISION_PRESERVE_PAIR_AND_FENCE
V3_PRECOMMIT_ARMED_FENCE_CHANGED_BEFORE_MANUAL_RECOVERY
V3_PRECOMMIT_CURRENT_TWO_XML_AND_PR515_RECOVERY_RECHECK_FAILED
V3_PRECOMMIT_FENCE_CHANGED_DURING_RECOVERY
V3_PRECOMMIT_FOREIGN_MAINTENANCE_MARKER
V3_PRECOMMIT_FOREIGN_OR_NON_QUIESCED_MARKER
V3_PRECOMMIT_INDEPENDENT_CLOUD_CAS_AUTHORITY_NOT_WIRED
V3_PRECOMMIT_MARKER_CHANGED_BEFORE_ATOMIC_REPLACE
V3_PRECOMMIT_NATIVE_RESTORE_NOT_REQUESTED_PRESERVE_FENCE
V3_PRECOMMIT_ORIGINAL_FENCE_SHA_CHANGED
V3_PRECOMMIT_PROTECTED_AFTERCARE_NOT_RUNNING
V3_PRECOMMIT_RECEIPT_ORIGINAL_FENCE_PHASE_MISMATCH
V3_PRECOMMIT_RESTORE_ADMIN_REQUIRED
V3_PRECOMMIT_RESTORE_AFTERCARE_UNKNOWN_MANUAL_REVIEW_REQUIRED
V3_PRECOMMIT_RESTORE_ARCHIVE_NOT_CONFIRMED
V3_PRECOMMIT_RESTORE_HOST_OR_EXTERNAL_PINS_INVALID
V3_PRECOMMIT_RESTORE_NOT_HEALTHY_PRESERVE_ARMED_FENCE
V3_PRECOMMIT_RESTORE_NOT_MANUAL_REVIEW_ELIGIBLE
V3_PRECOMMIT_RESTORE_ORIGINAL_WINDOWS_REQUIRED
V3_PRECOMMIT_RESTORE_REAL_HELD_PAIR_REQUIRED
V3_PREPARED_FENCE_BAD_PINS
V3_PREPARED_FENCE_MISSING
V3_PREPARED_FENCE_PIN_MISMATCH_BEFORE_WRITE
V3_QUIESCED_ADMIN_REQUIRED
V3_QUIESCED_AFTERCARE_NOT_RUNNING
V3_QUIESCED_ARMED_FENCE_ACL_DRIFT
V3_QUIESCED_FENCE_UNTRUSTED_WRITER
V3_QUIESCED_MARKER_SCOPE_NOT_ARMED
V3_QUIESCED_NATIVE_INTAKE_REARMED
V3_QUIESCED_ORIGINAL_FENCE_RACE
V3_QUIESCED_ORIGINAL_SOURCE_OR_FENCE_PIN_INVALID
V3_QUIESCED_ORIGINAL_WINDOWS_ONLY
V3_QUIESCED_PHASE_READBACK_HOLD_LEAVE_FENCE
V3_QUIESCED_TEMP_COLLISION
V3_QUIESCED_TWO_CYCLE_OR_PR515_ACK_INCOMPLETE
V3_QUIESCED_UNTRUSTED_ARMED_FENCE
V3_RECONCILE_ABANDONED_MUTEX_HOLD
V3_RECONCILE_ADMIN_REQUIRED
V3_RECONCILE_AFTERCARE_NOT_ORIGINAL
V3_RECONCILE_ALREADY_COMPLETED_NO_REPLAY
V3_RECONCILE_ARCHIVE_OR_FOREIGN_MAINTENANCE_HOLD
V3_RECONCILE_ARCHIVE_UNKNOWN_NO_RETRY
V3_RECONCILE_ATTEMPT_DRIFT
V3_RECONCILE_AWAITING_RECEIPT_DRIFT
V3_RECONCILE_BACKUP_DRIFT
V3_RECONCILE_BACKUP_SCOPE_HOLD
V3_RECONCILE_BACKUP_XML_DRIFT
V3_RECONCILE_CONCURRENT_OPERATOR_HOLD
V3_RECONCILE_CONTINUATION_AUTHORITY_DRIFT
V3_RECONCILE_CONTINUATION_BINDING_DRIFT
V3_RECONCILE_CONTINUATION_PIN_WITHOUT_ATTEMPT_HOLD
V3_RECONCILE_DISABLED_DEFINITION_DRIFT
V3_RECONCILE_ENABLED_DEFINITION_DRIFT
V3_RECONCILE_ENABLED_XML_HOLD
V3_RECONCILE_EVIDENCE_TASK_SCOPE_HOLD
V3_RECONCILE_FINAL_READBACK_UNKNOWN_NO_RETRY
V3_RECONCILE_FOREIGN_MAINTENANCE_HOLD
V3_RECONCILE_HASH_BINDINGS_HOLD
V3_RECONCILE_HEALTH_UNKNOWN_NO_RETRY
V3_RECONCILE_HEARTBEAT_STALE_HOLD
V3_RECONCILE_HEARTBEAT_TIME_HOLD
V3_RECONCILE_HEARTBEAT_UNHEALTHY
V3_RECONCILE_IDENTITY_OR_BINDINGS_HOLD
V3_RECONCILE_INSTANCE_IDENTITY_UNKNOWN
V3_RECONCILE_INTERACTIVE_ORIGINALHOST_ONLY
V3_RECONCILE_LIVE_TASK_STATE_DRIFT
V3_RECONCILE_NOT_CONTINUING_ORIGINAL_TASKS
V3_RECONCILE_ORIGINAL_ARTIFACT_DRIFT
V3_RECONCILE_ORIGINAL_BINDING_DRIFT
V3_RECONCILE_ORIGINAL_BYTES_CHANGED
V3_RECONCILE_ORIGINAL_EVIDENCE_HOLD
V3_RECONCILE_ORIGINAL_LEASE_RACE
V3_RECONCILE_ORIGINAL_PROCESS_IDENTITY_DRIFT
V3_RECONCILE_ORIGINAL_SCOPE_DRIFT
V3_RECONCILE_POST_ARCHIVE_ATTEMPT_DRIFT
V3_RECONCILE_POST_ARCHIVE_CHECKPOINT_DRIFT
V3_RECONCILE_POST_ARCHIVE_FENCE_HOLD
V3_RECONCILE_POST_ARCHIVE_READER_UNKNOWN_NO_RETRY
V3_RECONCILE_POST_ARCHIVE_SCOPE_OR_EXPIRY_HOLD
V3_RECONCILE_PRE_ARCHIVE_ARCHIVE_CONFLICT_HOLD
V3_RECONCILE_PRE_ARCHIVE_ARTIFACTS_HOLD
V3_RECONCILE_PRE_ARCHIVE_ARTIFACT_DRIFT
V3_RECONCILE_PRE_ARCHIVE_ATTEMPT_AUTHORITY_HOLD
V3_RECONCILE_PRE_ARCHIVE_AWAITING_CONFLICT_HOLD
V3_RECONCILE_PRE_ARCHIVE_BINDINGS_HOLD
V3_RECONCILE_PRE_ARCHIVE_CHECKPOINT_HOLD
V3_RECONCILE_PRE_ARCHIVE_HISTORICAL_PROOF_DRIFT
V3_RECONCILE_PRE_ARCHIVE_IDENTITY_HOLD
V3_RECONCILE_PRE_ARCHIVE_INSTANCE_REPLACED
V3_RECONCILE_PRE_ARCHIVE_INTERRUPTED_PROOF_DRIFT
V3_RECONCILE_PRE_ARCHIVE_LATCH_HOLD
V3_RECONCILE_PRE_ARCHIVE_NO_REPAIR_HOLD
V3_RECONCILE_PRE_ARCHIVE_STATE_CONFLICT_HOLD
V3_RECONCILE_PROCESS_ACTION_HOLD
V3_RECONCILE_PROCESS_COUNT_DRIFT
V3_RECONCILE_PROCESS_NOT_OLDER_THAN_ORIGINAL_WINDOW
V3_RECONCILE_PROCESS_SCOPE_HOLD
V3_RECONCILE_REAL_PAIR_REQUIRED
V3_RECONCILE_RUNNING_INSTANCE_REPLACED
V3_RECONCILE_SESSION_EXPIRED_NO_RETRY
V3_RECONCILE_STOP_FORBIDDEN
V3_RECONCILE_TASK_MULTIPLE_INSTANCE_POLICY_HOLD
V3_RECONCILE_UNKNOWN_BINDING_HOLD
V3_RELEASE_APPROVAL_EXPIRED_OR_FUTURE_HOLD
V3_RELEASE_APPROVAL_FIELDS_HOLD
V3_RELEASE_APPROVAL_TIME_FORMAT_HOLD
V3_RELEASE_ARMED_FENCE_DRIFT
V3_RELEASE_ARTIFACT_HASH_HOLD
V3_RELEASE_ARTIFACT_SET_HOLD
V3_RELEASE_AUTHORITY_ADMISSION_CHANGED
V3_RELEASE_AUTHORITY_PIN_OR_CMS_HOLD
V3_RELEASE_BACKUP_MANIFEST_PIN_HOLD
V3_RELEASE_BINDINGS_HOLD
V3_RELEASE_DUPLICATE_KEY_HOLD
V3_RELEASE_ENABLE_TASK_SCOPE_HOLD
V3_RELEASE_EXISTING_ADMIN_OPERATOR_REQUIRED
V3_RELEASE_FILE_SIZE_HOLD
V3_RELEASE_FRESH_TERMINAL_ABORT_REQUIRED_NO_REARM
V3_RELEASE_FUNCTION_ACL_COUNT_HOLD
V3_RELEASE_FUNCTION_ACL_DRIFT
V3_RELEASE_FUNCTION_SET_HOLD
V3_RELEASE_HOST_BINDINGS_HOLD
V3_RELEASE_HOST_HASH_BINDINGS_HOLD
V3_RELEASE_INDEPENDENT_ADMISSION_HASH_HOLD
V3_RELEASE_INDEPENDENT_AUTHORITY_NOT_ADMITTED
V3_RELEASE_INDEPENDENT_PRESTOP_HOLD
V3_RELEASE_INSTALL_COMMIT_BINDING_READBACK_HOLD
V3_RELEASE_INSTALL_READBACK_DRIFT
V3_RELEASE_INSTALL_SOURCE_BINDING_HOLD
V3_RELEASE_INTERACTIVE_ORIGINALHOST_ONLY
V3_RELEASE_ISSUER_EXPIRED_AFTER_LEASE
V3_RELEASE_JSON_KEY_HOLD
V3_RELEASE_JSON_OBJECT_HOLD
V3_RELEASE_JSON_SIZE_HOLD
V3_RELEASE_LOCAL_PATH_REQUIRED
V3_RELEASE_ORIGINALHOST_AUTHORIZATION_NOT_LIVE
V3_RELEASE_ORIGINALHOST_FINAL_ACK_NOT_CONFIRMED
V3_RELEASE_ORIGINAL_FUNCTION_BODY_DRIFT
V3_RELEASE_ORIGINAL_INSTALL_READBACK_REQUIRED
V3_RELEASE_ORIGINAL_INTERACTIVE_MINIPC_REQUIRED
V3_RELEASE_ORIGINAL_OWNER_ADMISSION_NOT_MATCHED
V3_RELEASE_ORIGINAL_OWNER_IDENTITY_HOLD
V3_RELEASE_ORIGINAL_POLICY_COUNT_HOLD
V3_RELEASE_ORIGINAL_POLICY_DRIFT
V3_RELEASE_ORIGINAL_READBACK_WIRE_HOLD
V3_RELEASE_PACKAGE_CHANGED_BEFORE_READ_LEASE
V3_RELEASE_PG_FAILED_OUTCOME_UNCONFIRMED_READBACK_REQUIRED_NO_RETRY
V3_RELEASE_PG_START_FAILED
V3_RELEASE_PG_TIMEOUT_OUTCOME_UNKNOWN_NO_RETRY
V3_RELEASE_PROTECTED_TASK_DRIFT
V3_RELEASE_REPARSE_PATH_HOLD
V3_RELEASE_SCOPE_OR_IDENTITY_HOLD
V3_RELEASE_SESSION_ALREADY_OWNED
V3_RELEASE_SESSION_EXPIRED_FENCE_PRESERVED
V3_RELEASE_SESSION_HANDLES_CLOSED_RECONCILIATION_REQUIRED
V3_RELEASE_SIGNER_OR_VALIDITY_HOLD
V3_RELEASE_SINGLE_DETACHED_SIGNER_REQUIRED
V3_RELEASE_STOP_ALREADY_ATTEMPTED
V3_RESTORE_HEARTBEAT_FILE_HOLD
V3_RESTORE_HEARTBEAT_STALE_OR_FUTURE
V3_RESTORE_HEARTBEAT_UTC_LITERAL_HOLD
V3_STAGE4_EPOCH_COMMIT_READBACK_HOLD_NO_RETRY
V3_STAGE4_EPOCH_INDEPENDENT_BINDINGS_HOLD
V3_TASK_DEFINITION_LEASE_DISABLED_STATE_DRIFT
V3_TASK_DEFINITION_LEASE_ORIGINAL_SCOPE_HOLD
V3_TASK_DEFINITION_LEASE_REQUIRES_ALREADY_DISABLED
V3_TASK_DEFINITION_LEASE_SANDBOX_NAME_HOLD
V3_TASK_DEFINITION_LEASE_UNSAFE_FILE
V3_TASK_DEFINITION_LEASE_WINDOWS_ONLY
""".split())


class _OriginalhostReadbackHold(ValueError):
    def __init__(self, category, *, reported_code=None, returncode=None):
        self.detail = {"kind": "ORIGINALHOST_READBACK_FAILURE_V1", "category": category}
        if reported_code in _ORIGINALHOST_PS_CODES:
            self.detail["reported_code"] = reported_code
        if type(returncode) is int and -(2**31) <= returncode <= 2**32-1:
            self.detail["returncode"] = returncode
        super().__init__(category + (": " + self.detail["reported_code"]
                                     if "reported_code" in self.detail else ""))


def _originalhost_stderr_code(stderr):
    if not isinstance(stderr, str) or len(stderr) > 65536:
        return "POWERSHELL_ERROR_OUTPUT_UNAVAILABLE", None
    found = set()
    for line in stderr.splitlines():
        line = re.sub(r"\x1b\[[0-9;]*m", "", line).strip()
        match = re.fullmatch(r"(?:\+?\s*FullyQualifiedErrorId\s*:\s*)?(V3_[A-Z0-9_]+)(?:,[A-Za-z0-9_.-]+)?", line)
        if not match:
            match = re.fullmatch(r"[A-Za-z]:\\[^\r\n]+?\.ps1\s*:\s*(V3_[A-Z0-9_]+)", line, flags=re.IGNORECASE)
        if match and match.group(1) in _ORIGINALHOST_PS_CODES:
            found.add(match.group(1))
    if len(found) == 1:
        return "POWERSHELL_REPORTED_FIXED_CODE", next(iter(found))
    if found:
        return "POWERSHELL_MULTIPLE_FIXED_CODES", None
    return "POWERSHELL_UNCLASSIFIED_ERROR", None


# Native structured error markers are diagnostic only. They are never authority.
_NATIVE_ERROR_FILES = frozenset((
    "v3-one-time-release.ps1", "v3-one-time-paper-release.ps1",
    "v3-one-time-release-authorization.psm1", "v3-one-time-originalhost-release.psm1",
    "check-minipc-v3-physical-writer-readiness.ps1",
))
_NATIVE_ERROR_TYPES = frozenset((
    "WebException", "HttpRequestException", "CimException", "IOException",
    "UnauthorizedAccessException", "FileNotFoundException", "DirectoryNotFoundException",
    "TimeoutException", "CryptographicException", "RuntimeException", "InvalidOperationException",
    "ArgumentException", "InvalidCastException", "MethodInvocationException", "ParameterBindingException",
    "OTHER",
))
_NATIVE_ERROR_COMMANDS = frozenset((
    "Invoke-RestMethod", "Get-CimInstance", "Get-ScheduledTask", "Get-ScheduledTaskInfo",
    "Get-Content", "Get-Item", "ConvertFrom-Json", "Import-Module",
    "Assert-V3ReleaseAuthorityAdmission", "Assert-V3PaperProcesses", "Assert-V3PaperTaskPins",
    "Read-V3ReleaseLocalBytes", "Invoke-V3OneTimePaperRelease", "OTHER",
))
_NATIVE_ERROR_CATEGORIES = frozenset((
    "NotSpecified", "OpenError", "CloseError", "DeviceError", "DeadlockDetected", "InvalidArgument",
    "InvalidData", "InvalidOperation", "InvalidResult", "InvalidType", "MetadataError", "NotImplemented",
    "NotInstalled", "ObjectNotFound", "OperationStopped", "OperationTimeout", "SyntaxError", "ParserError",
    "PermissionDenied", "ResourceBusy", "ResourceExists", "ResourceUnavailable", "ReadError", "WriteError",
    "FromStdErr", "SecurityError", "ProtocolError", "ConnectionError", "AuthenticationError", "LimitsExceeded",
    "QuotaExceeded", "NotEnabled", "OTHER",
))
_NATIVE_WEB_STATUS = frozenset((
    "Success", "NameResolutionFailure", "ConnectFailure", "ReceiveFailure", "SendFailure",
    "PipelineFailure", "RequestCanceled", "ProtocolError", "ConnectionClosed", "TrustFailure",
    "SecureChannelFailure", "ServerProtocolViolation", "KeepAliveFailure", "Pending", "Timeout",
    "ProxyNameResolutionFailure", "UnknownError", "MessageLengthLimitExceeded", "CacheEntryNotFound",
    "RequestProhibitedByCachePolicy", "RequestProhibitedByProxy", "OTHER",
))


def _originalhost_native_diagnostics(stderr):
    """Strictly project bounded structured markers; never retain raw stderr."""
    if not isinstance(stderr, str) or len(stderr) > 65536:
        return {}
    result = {}
    def int_between(x, lo, hi):
        return type(x) is int and lo <= x <= hi
    def no_duplicates(pairs):
        d = {}
        for k, v in pairs:
            if k in d:
                raise ValueError("duplicate marker field")
            d[k] = v
        return d
    schemas = {
        "V3_NATIVE_ERROR_V2 ": "native_error",
        "V3_OWNER_HTTP_FAILURE_V1 ": "owner_http_failure",
        "V3_NATIVE_GUARD_FAILURE_V1 ": "native_guard_failure",
        "V3_NATIVE_AFTERCARE_DIAGNOSTIC_V1 ": "aftercare_diagnostic",
    }
    for prefix, key in schemas.items():
        lines = [line[len(prefix):] for line in stderr.splitlines() if line.startswith(prefix)]
        if len(lines) != 1 or len(lines[0]) > 2048:
            continue
        try:
            obj = json.loads(lines[0], object_pairs_hook=no_duplicates)
        except (ValueError, RecursionError):
            continue
        if not isinstance(obj, dict):
            continue
        if key == "native_error":
            if (set(obj) != {"type", "category", "hresult", "script", "line", "command"}
                    or not isinstance(obj["type"], str) or obj["type"] not in _NATIVE_ERROR_TYPES
                    or not isinstance(obj["category"], str) or obj["category"] not in _NATIVE_ERROR_CATEGORIES
                    or not int_between(obj["hresult"], -(2**31), 2**31-1)
                    or not isinstance(obj["script"], str) or obj["script"] not in _NATIVE_ERROR_FILES | {"OTHER"}
                    or not int_between(obj["line"], 0, 100000)
                    or not isinstance(obj["command"], str) or obj["command"] not in _NATIVE_ERROR_COMMANDS):
                continue
        elif key == "native_guard_failure":
            allowed = {"TASK_RUNNING", "TASK_ACTION_COUNT", "TASK_SYSTEM", "PARENT_PROCESS",
                       "SYSTEM_TOKEN", "OLD_INTAKE_DISABLED", "AFTERCARE_READY",
                       "TASK_ACTION_PIN", "LAUNCHER_PIN"}
            if set(obj) != {"failed_checks", "read_failure", "inventory_status"}:
                continue
            failed = obj["failed_checks"]
            if (not isinstance(failed, list) or not 1 <= len(failed) <= len(allowed)
                    or not all(isinstance(x, str) and x in allowed for x in failed)
                    or len(set(failed)) != len(failed)
                    or obj["read_failure"] not in (None, "CIM_TIMEOUT", "CIM_RPC_BUSY", "CIM_OTHER")
                    or obj["inventory_status"] not in ("COMPLETE", "UNREADABLE")):
                continue
        elif key == "aftercare_diagnostic":
            allowed = {"READY", "RESTART_WAIT", "HISTORICAL_DELAY", "UNKNOWN",
                       "IDENTITY_HOLD", "TASK_STATE_HOLD", "HEARTBEAT_HOLD",
                       "TIME_HOLD", "RESTART_EVIDENCE_EXPIRED", "HEARTBEAT_WAIT"}
            if (set(obj) != {"lifecycle", "cloudsync"}
                    or not all(isinstance(v, str) and v in allowed for v in obj.values())):
                continue
        else:
            if (set(obj) != {"status", "remaining", "reset_epoch", "retry_after_sec", "web_status"}
                    or not all(obj[k] is None or int_between(obj[k], lo, hi) for k,lo,hi in (
                        ("status",100,599), ("remaining",0,10000000),
                        ("reset_epoch",0,4102444800), ("retry_after_sec",0,86400)))
                    or not isinstance(obj["web_status"], str) or obj["web_status"] not in _NATIVE_WEB_STATUS):
                continue
        result[key] = obj
    return result


def _owner_http_retry_at(exc, now, attempt=0, *, jitter_seconds=0.0):
    """Retry only typed temporary failures at the read-only owner GET boundary."""
    if (type(exc) is not _OriginalhostReadbackHold
            or exc.detail.get("category") != "POWERSHELL_UNCLASSIFIED_ERROR"
            or exc.detail.get("returncode") != 1):
        return None
    http = getattr(exc, "native_diagnostics", {}).get("owner_http_failure")
    if not isinstance(http, dict):
        return None
    status = http["status"]
    web_status = http["web_status"]
    rate_limited = status == 429 or (status == 403 and http["remaining"] == 0)
    if rate_limited and web_status == "ProtocolError":
        retry_at = now + timedelta(seconds=max(60, (http["retry_after_sec"] or 0) + 1))
        if http["reset_epoch"] is not None:
            retry_at = max(retry_at, datetime.fromtimestamp(http["reset_epoch"], timezone.utc)
                           + timedelta(seconds=1))
        return retry_at
    temporary_server = web_status == "ProtocolError" and status in (500, 502, 503, 504)
    temporary_network = status is None and web_status in (
        "NameResolutionFailure", "ConnectFailure", "ReceiveFailure", "SendFailure",
        "ConnectionClosed", "KeepAliveFailure", "Timeout", "ProxyNameResolutionFailure",
    )
    if not (temporary_server or temporary_network):
        return None
    # Preserve the old lower bound, maximum backoff and explicit server floor.
    delay = min(300, 30 * (2 ** min(max(attempt, 0), 4)) + min(5.0, max(0.0, jitter_seconds)))
    return now + timedelta(seconds=max(delay, (http["retry_after_sec"] or 0) + 1))


def _native_guard_retry_at(exc, now, attempt):
    """An incomplete original inventory permits a fresh read, never an effect."""
    if (type(exc) is not _OriginalhostReadbackHold
            or exc.detail.get("category") != "POWERSHELL_REPORTED_FIXED_CODE"
            or exc.detail.get("reported_code") != "V3_PAPER_ACTUAL_NATIVE_TASK_PROCESS_SOURCE_HOLD"
            or exc.detail.get("returncode") != 1 or type(attempt) is not int
            or attempt < 0):
        return None
    native = getattr(exc, "native_diagnostics", {})
    diag = native.get("native_guard_failure")
    if ("owner_http_failure" in native or not isinstance(diag, dict)
            or not diag.get("failed_checks")
            or not (diag.get("inventory_status") == "UNREADABLE"
                    or (diag.get("inventory_status") == "COMPLETE"
                        and diag.get("read_failure") in ("CIM_TIMEOUT", "CIM_RPC_BUSY", "CIM_OTHER")))):
        return None
    return now + timedelta(seconds=(5, 10, 20, 60, 120)[min(attempt, 4)])


def _aftercare_guard_retry_at(exc, now, attempt):
    """Retry only isolated, evidenced aftercare recovery; never authorize a phase."""
    if (type(exc) is not _OriginalhostReadbackHold
            or exc.detail.get("category") != "POWERSHELL_REPORTED_FIXED_CODE"
            or exc.detail.get("reported_code") != "V3_PAPER_ACTUAL_NATIVE_TASK_PROCESS_SOURCE_HOLD"
            or exc.detail.get("returncode") != 1 or type(attempt) is not int
            or attempt < 0):
        return None
    native = getattr(exc, "native_diagnostics", {})
    guard = native.get("native_guard_failure")
    diag = native.get("aftercare_diagnostic")
    if ("owner_http_failure" in native or not isinstance(guard, dict)
            or guard.get("inventory_status") != "COMPLETE"
            or guard.get("failed_checks") != ["AFTERCARE_READY"]
            or guard.get("read_failure") is not None
            or not isinstance(diag, dict) or set(diag) != {"lifecycle", "cloudsync"}
            or not all(v in ("READY", "HISTORICAL_DELAY", "RESTART_WAIT", "HEARTBEAT_WAIT", "RESTART_EVIDENCE_EXPIRED", "HEARTBEAT_HOLD") for v in diag.values())
            or not any(v in ("HISTORICAL_DELAY", "RESTART_WAIT", "HEARTBEAT_WAIT", "RESTART_EVIDENCE_EXPIRED", "HEARTBEAT_HOLD") for v in diag.values())):
        return None
    return now + timedelta(seconds=(5, 15, 30, 60, 120)[min(attempt, 4)])


def _combined_aftercare_read_retry_at(exc, now, attempt):
    """Reuse the existing retry classifiers without relaxing the strict fresh-aftercare requirement."""
    if type(exc) is not _OriginalhostReadbackHold or type(attempt) is not int or attempt < 0:
        return None
    native = getattr(exc, "native_diagnostics", {})
    if not isinstance(native, dict):
        return None
    keys = set(native)
    # No mixed/unknown diagnostic can be converted into a transient condition.
    if exc.detail == {"kind": "ORIGINALHOST_READBACK_FAILURE_V1",
                      "category": "POWERSHELL_TIMEOUT"} and not keys:
        return now + timedelta(seconds=(5, 15, 30, 60, 120)[min(attempt, 4)])
    if "native_guard_failure" in keys and keys <= {"native_guard_failure", "native_error"}:
        return _native_guard_retry_at(exc, now, min(4, attempt))
    if "owner_http_failure" in keys and keys <= {"owner_http_failure", "native_error"}:
        return _owner_http_retry_at(exc, now, attempt)
    return None


def authenticated_originalhost_release_provider(*, args, repeated=False, bootstrap=False,
                                                require_fresh_aftercare=False,
                                                recovery_timeout=None) -> dict[str, Any]:
    """Authenticate the signed operating scope and independent Cloud receipt.

    Bootstrap returns a lease without claiming a running Task. The live mode
    also observes the invoking process and fences before any Paper phase.
    """
    command = [str(ORIGINALHOST_POWERSHELL), "-NoProfile", "-NonInteractive",
               "-ExecutionPolicy", "Bypass", "-File",
               str(Path(__file__).absolute().parents[1] / "tools/v3-one-time-release.ps1"),
               "-Mode", "PaperRuntimeBootstrap" if bootstrap else "PaperHostReadback",
               "-PackageRoot", str(Path(__file__).absolute().parents[1]),
               "-RuntimeSpecJson", args.runtime_spec,
               "-ApprovalJson", args.approval_json, "-ApprovalCms", args.approval_cms,
               "-AuthorityAdmissionJson", args.admission_json,
               "-ExpectedAuthorityAdmissionSha256", args.admission_sha256,
               "-ExpectedReleaseCommit", args.expected_source_sha,
               "-HostReceiptJson", args.host_receipt, "-HostReceiptCms", args.host_cms]
    timeout = 145 if repeated else 60
    if require_fresh_aftercare:
        if not repeated or bootstrap:
            raise ValueError("strict aftercare recheck is only for repeated host readback")
        command.append("-RequireFreshAftercare")
    if recovery_timeout is not None:
        if not require_fresh_aftercare or not 0 < recovery_timeout <= 180:
            raise ValueError("invalid bounded aftercare readback timeout")
        timeout = min(timeout, recovery_timeout)
    try:
        result = subprocess.run(command, capture_output=True, text=True,
                                timeout=timeout, check=False)
    except subprocess.TimeoutExpired:
        raise _OriginalhostReadbackHold("POWERSHELL_TIMEOUT") from None
    except OSError:
        raise _OriginalhostReadbackHold("POWERSHELL_EXECUTION_ERROR") from None
    except UnicodeError:
        raise _OriginalhostReadbackHold("POWERSHELL_OUTPUT_DECODING_ERROR") from None
    if result.returncode:
        category, code = _originalhost_stderr_code(result.stderr)
        failure = _OriginalhostReadbackHold(category, reported_code=code,
                                            returncode=result.returncode)
        failure.native_diagnostics = _originalhost_native_diagnostics(result.stderr)
        raise failure
    if not 1 <= len(result.stdout) <= 65536:
        raise _OriginalhostReadbackHold("POWERSHELL_REPORT_SIZE_HOLD", returncode=0)
    try:
        report = json.loads(result.stdout)
    except (ValueError, RecursionError):
        raise _OriginalhostReadbackHold("POWERSHELL_REPORT_JSON_HOLD", returncode=0) from None
    if not isinstance(report, dict):
        raise _OriginalhostReadbackHold("POWERSHELL_REPORT_OBJECT_HOLD", returncode=0)
    return report


def run_authenticated_windows_spec(*, args, spec: dict[str, Any]) -> int:
    required = {"kind", "series_id", "repo_sha", "bundle_sha256", "strategy_sha256",
                "phase", "journal", "capture_dir", "model_reservations", "ack_file",
                "release_root", "release_packet", "candidate", "preflight", "paper_plan"}
    repeated = spec.get("kind") in (REPEATED_SPEC, UNBOUNDED_SPEC)
    if (set(spec) != required or spec["repo_sha"] != args.expected_source_sha
            or ((spec["phase"] != "REPEATED_PAPER" or spec["candidate"] is not None
                 or spec["preflight"] is not None)
                if repeated else (spec["kind"] != "V3_NATIVE_RELEASE_RUNTIME_SPEC_V1"
                                  or spec["phase"] not in PHASES))):
        raise ValueError("exact native runtime spec required")
    params = {k: spec[k] for k in ("series_id", "repo_sha", "bundle_sha256", "strategy_sha256", "phase")}
    for key in ("journal", "capture_dir", "model_reservations", "ack_file"):
        params[key] = Path(spec[key])
    packet = _bounded_release_json(Path(spec["release_packet"]))
    # Existing dedicated relay secret; no environment/argv token, paid model
    # key, caller transport or arbitrary module/function selection.
    secret = Path(ORIGINALHOST_TRADING_ROOT) / "Secrets" / "v3-paper-relay-token.txt"
    if secret.is_symlink() or not 24 <= secret.stat().st_size <= 514:
        raise ValueError("existing dedicated V3 relay credential unavailable")
    token = secret.read_text(encoding="utf-8").strip()
    if repeated:
        _run_repeated_paper(args=args, spec=spec, params=params, packet=packet, token=token)
        return 0
    params["candidate"] = _bounded_release_json(Path(spec["candidate"])) if spec["candidate"] else None
    params["preflight"] = _bounded_release_json(Path(spec["preflight"])) if spec["preflight"] else None
    result = dispatch_from_original_windows_one_shot(
        originalhost_release_readback=lambda: authenticated_originalhost_release_provider(args=args),
        release_root=Path(spec["release_root"]), release_packet=packet,
        original_cloud_relay_token=token, **params)
    print(json.dumps(result, sort_keys=True))
    return 0


def _scanner_journal_progress(journal: Path, series_id: str):
    seen = set()
    pending = set()
    completed = {}
    for path in journal.glob("*.json"):
        row = _bounded_release_json(path)
        if row.get("series_id") != series_id:
            continue
        cid, phase = row["candidate_id"], row["phase"]
        if phase == "SCANNER_CAPTURE":
            seen.add(cid)
            if row["event_key"] == "FIRST" and row["result"] == "SEEN":
                pending.add(cid)
        elif (phase in ("FOLLOWUP_6H", "FOLLOWUP_24H", "FOLLOWUP_72H")
              and row["result"] in ("MATURE_COMPLETE", "CENSORED")):
            completed.setdefault(cid, set()).add(phase)
    return seen, {cid for cid in pending if len(completed.get(cid, ())) < 3}


def _scanner_candidate_capture(directory: Path, series_id: str, candidate_id: str) -> Path:
    identity = hashlib.sha256((series_id + "|" + candidate_id).encode()).hexdigest()
    # Closed-1m assembly owns *.json in this existing capture directory.
    return directory / (identity + ".scanner")



def _parameter_utc(value):
    if not isinstance(value, str) or len(value) > 40:
        raise ValueError("parameter time")
    stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if stamp.utcoffset() != timedelta(0):
        raise ValueError("parameter UTC required")
    return stamp


def _decode_parameter_payload(encoded, digest, *, series_id, strategy_sha, repo_sha,
                              release_id=None, approval_sha=None, version=None):
    """Parse bytes whose CMS is authenticated by the existing native provider.

    This parser does not grant signature authority. The notebook signs the
    exact economic contract; the native PowerShell operator independently
    verifies that CMS against the current admitted release certificate.
    """
    from paper_evaluator.v3_paper_position_protection_v1 import validate_position_execution_contract
    if (not isinstance(encoded, str) or len(encoded) > 24000
            or not isinstance(digest, str) or FILE_SHA.fullmatch(digest) is None):
        raise ValueError("parameter payload bounds")
    raw = base64.b64decode(encoded, validate=True)
    if not 0 < len(raw) <= 18000 or hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError("parameter payload hash")
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("duplicate parameter field")
            result[key] = value
        return result
    payload = json.loads(raw, object_pairs_hook=unique,
                         parse_constant=lambda _: (_ for _ in ()).throw(ValueError("nonfinite parameter")))
    fields = {"contract", "kind", "previous_update_sha256", "release_commit", "release_id",
              "runtime_approval_sha256", "series_id", "strategy_fingerprint_sha256", "version"}
    if (not isinstance(payload, dict) or set(payload) != fields
            or payload["kind"] != "V3_PAPER_POSITION_PARAMETER_UPDATE_V1"
            or payload["series_id"] != series_id or payload["strategy_fingerprint_sha256"] != strategy_sha
            or payload["release_commit"] != repo_sha
            or not isinstance(payload["release_id"], str)
            or re.fullmatch(r"V3-ONETIME-[a-f0-9]{32}", payload["release_id"]) is None
            or not isinstance(payload["runtime_approval_sha256"], str)
            or FILE_SHA.fullmatch(payload["runtime_approval_sha256"]) is None
            or release_id is not None and payload["release_id"] != release_id
            or approval_sha is not None and payload["runtime_approval_sha256"] != approval_sha
            or type(payload["version"]) is not int or not 1 <= payload["version"] <= 99999999
            or version is not None and payload["version"] != version
            or payload["version"] == 1 and payload["previous_update_sha256"] is not None
            or payload["version"] > 1 and (not isinstance(payload["previous_update_sha256"], str)
                                         or FILE_SHA.fullmatch(payload["previous_update_sha256"]) is None)):
        raise ValueError("parameter release/version binding")
    contract = validate_position_execution_contract(payload["contract"], series_id, strategy_sha)
    if contract is not None:
        _parameter_utc(contract["effective_from_utc"])
    return payload, contract


def validate_parameter_contract_readonly(path, digest, series_id, strategy_sha, repo_sha, *, runtime_strategy_sha=None):
    """Existing isolated snapshot/contract validation; no signature or trade authority."""
    envelope = _bounded_release_json(path)
    if set(envelope) != {"kind", "payload_base64", "cms_base64"} or envelope["kind"] != "V3_PAPER_POSITION_PARAMETER_CMS_V1":
        raise ValueError("parameter envelope schema")
    payload, contract = _decode_parameter_payload(envelope["payload_base64"], digest,
        series_id=series_id, strategy_sha=strategy_sha, repo_sha=repo_sha)
    if contract is not None and runtime_strategy_sha is not None:
        from paper_evaluator.v3_paper_position_protection_v1 import validate_position_execution_contract
        projected = dict(contract, strategy_fingerprint_sha256=runtime_strategy_sha)
        validate_position_execution_contract(projected, series_id, runtime_strategy_sha)
    return {"kind": "V3_PAPER_POSITION_PARAMETER_CONTRACT_READONLY_PASS_V1",
            "update_sha256": digest, "version": payload["version"], "paper_authorized": False}


def _resolved_parameter_contract(contract, accepted_at, migrations, series_id, strategy_sha):
    """Actual cutover is never earlier than the signed requested cutover.

    Existing positions/raised stops remain original journal facts. Only the
    technical migration map is derived from those facts, never a new value,
    candidate, budget, or strategy decision.
    """
    from paper_evaluator.v3_paper_position_protection_v1 import validate_position_execution_contract
    if not isinstance(migrations, dict) or len(migrations) > 100 or any(
            not isinstance(cid, str) or re.fullmatch(r"[A-Za-z0-9_./-]{1,150}", cid) is None
            or not isinstance(digest, str) or FILE_SHA.fullmatch(digest) is None
            for cid, digest in migrations.items()):
        raise ValueError("parameter migration map")
    if contract is None:
        if migrations:
            raise ValueError("protection-only cannot have migrations")
        return None
    if accepted_at < _parameter_utc(contract["effective_from_utc"]):
        raise ValueError("parameter effective time precedes signed request")
    resolved = dict(contract)
    # The immutable signed bytes were validated against the channel's
    # strategy identity. Only the runtime-side technical fingerprint is
    # projected to the current executable; policy values and cutover stay.
    resolved["strategy_fingerprint_sha256"] = strategy_sha
    resolved["effective_from_utc"] = accepted_at.isoformat()
    signed = resolved.pop("existing_policy_migrations", {})
    if any(cid in signed and signed[cid] != old for cid, old in migrations.items()):
        raise ValueError("derived migration contradicts exact signed map")
    if migrations:
        resolved["existing_policy_migrations"] = migrations
    return validate_position_execution_contract(resolved, series_id, strategy_sha)


def _parameter_migrations(contract, inventory, accepted_at):
    if inventory["conflicts"] or inventory["acked_without_local"] or inventory["pending_trade_event_ids"]:
        raise ValueError("parameter cutover requires reconciled original position inventory")
    migrations = {}
    for cid, pos in inventory["positions"].items():
        if (_parameter_utc(pos["fill"]["known_at_utc"]) > accepted_at
                or pos["last_transition_at"] > accepted_at):
            raise ValueError("parameter cutover would backdate existing position")
        if contract is None or contract["existing_positions_policy"] != "APPROVED_EXIT_RULES_FROM_CUTOVER":
            continue
        old = pos.get("protection_policy_sha256")
        new = hashlib.sha256(json.dumps({**contract["exit_policy"], "candidate_id": cid},
            sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()
        if old is not None and old != new:
            migrations[cid] = old
    return migrations


def _runtime_position_parameter_selection(channel, *, spec, params, packet, approval_sha,
                                          state, accept_pending, now):
    """Called exclusively by the original repeated writer under its lifetime lock.

    No optional decision or new exposure when the parameter channel is
    unverified/pending. Hard stops and ACKs still use the existing paths.
    Only a protection-sweep boundary may commit a newer signed version.
    """
    def hold(status="HOLD_PARAMETER_EVIDENCE"):
        return {"status": status, "contract": None, "hold_intake": True, "version": None, "update_sha256": None}
    try:
        if (not isinstance(channel, dict) or channel.get("kind") != "V3_PAPER_POSITION_PARAMETER_READBACK_V1"
                or channel.get("status") != "READY"):
            return hold()
        release_id = channel["release_id"]
        version = channel["version"]
        digest = channel["update_sha256"]
        if (not isinstance(release_id, str) or re.fullmatch(r"V3-ONETIME-[a-f0-9]{32}", release_id) is None
                or type(version) is not int or not 0 <= version <= 99999999
                or FILE_SHA.fullmatch(str(channel["head_sha256"])) is None
                or FILE_SHA.fullmatch(str(approval_sha)) is None):
            return hold()
        binding = dict(series_id=spec["series_id"], strategy_sha=spec["strategy_sha256"],
                       repo_sha=spec["repo_sha"], release_id=release_id, approval_sha=approval_sha)
        origin = channel.get("channel_binding")
        if origin is not None:
            # Only the existing authenticated native provider may emit this
            # binding, obtained from the exact signed Runtime authorization.
            if (not isinstance(origin, dict) or set(origin) != {"release_id", "release_commit",
                    "runtime_approval_sha256", "series_id", "strategy_fingerprint_sha256"}
                    or origin["release_id"] != release_id or origin["series_id"] != spec["series_id"]
                    or re.fullmatch(r"[a-f0-9]{40}", str(origin["release_commit"])) is None
                    or FILE_SHA.fullmatch(str(origin["runtime_approval_sha256"])) is None
                    or FILE_SHA.fullmatch(str(origin["strategy_fingerprint_sha256"])) is None):
                return hold()
            binding.update(repo_sha=origin["release_commit"], approval_sha=origin["runtime_approval_sha256"],
                           strategy_sha=origin["strategy_fingerprint_sha256"])
        if version == 0:
            if (digest is not None or channel["accepted_at_utc"] is not None
                    or channel["active_payload_base64"] is not None or channel["existing_policy_migrations"] != {}):
                return hold()
            contract = packet.get("position_execution_contract")
        else:
            _, signed = _decode_parameter_payload(channel["active_payload_base64"], digest,
                                                   version=version, **binding)
            at = _parameter_utc(channel["accepted_at_utc"])
            if at > now:
                return hold()
            contract = _resolved_parameter_contract(signed, at, channel["existing_policy_migrations"],
                                                    spec["series_id"], spec["strategy_sha256"])
        pending = channel["pending_payload_base64"]
        if pending is None:
            if channel["pending_update_sha256"] is not None:
                return hold()
            return {"status": "BASELINE" if version == 0 else ("ACTIVE_PROTECTION_ONLY" if contract is None else "ACTIVE"),
                    "contract": contract, "hold_intake": version > 0 and contract is None,
                    "version": version, "update_sha256": digest}
        if not accept_pending:
            return hold("HOLD_PARAMETER_PENDING_SWEEP")
        pending_sha = channel["pending_update_sha256"]
        payload, proposed = _decode_parameter_payload(pending, pending_sha, **binding)
        if payload["version"] <= version or payload["version"] - version > 16:
            return hold()
        if payload["version"] == version + 1 and payload["previous_update_sha256"] != digest:
            return hold()
        if proposed is not None and _parameter_utc(proposed["effective_from_utc"]) > now:
            return hold("HOLD_PARAMETER_NOT_BEFORE")
        inventory = position_inventory(params["journal"], spec["series_id"], params["ack_file"])
        migrations = _parameter_migrations(proposed, inventory, now)
        contract = _resolved_parameter_contract(proposed, now, migrations, spec["series_id"], spec["strategy_sha256"])
        directory = state / (release_id + ".position-parameters")
        head = directory / "head.json"
        # Verify exact original head and staged immutable bytes immediately
        # before the one atomic pointer update. Only this lifetime-lock
        # owner writes head.json; the admin transport can only append inputs.
        _bounded_release_json(head)
        if hashlib.sha256(head.read_bytes()).hexdigest() != channel["head_sha256"]:
            return hold()
        staged = directory / f'{payload["version"]:08d}.json'
        wire = _bounded_release_json(staged)
        if wire.get("kind") != "V3_PAPER_POSITION_PARAMETER_CMS_V1" or wire.get("payload_base64") != pending:
            return hold()
        if (directory / f'{payload["version"]+1:08d}.json').exists():
            return hold("HOLD_PARAMETER_PENDING_SWEEP")
        head_value = {"kind": "V3_PAPER_POSITION_PARAMETER_HEAD_V1",
                      "runtime_approval_sha256": binding["approval_sha"], "version": payload["version"],
                      "update_sha256": pending_sha, "accepted_at_utc": now.isoformat(),
                      "existing_policy_migrations": migrations}
        if len(json.dumps(head_value, allow_nan=False).encode()) > 16384:
            return hold()
        _replace_json(head, head_value)
        return {"status": "ACTIVE_PROTECTION_ONLY" if contract is None else "ACTIVE",
                "contract": contract, "hold_intake": contract is None,
                "version": payload["version"], "update_sha256": pending_sha}
    except (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError, RuntimeError):
        return hold()


def _scanner_expiry_is_durable(scan, candidate, series_id, journal):
    """Only the witnessed age-expiry branch is a normal candidate outcome.

    The locked free-rule worker already checked the staged lineage before
    storing its immutable SOURCE_INPUT. Verify that exact receipt, not a
    generic UNKNOWN or the similarly named future-clock failure.
    """
    try:
        if (scan.get("status") != "FIRST_SCANNER_RULE_OR_SOURCE_INCOMPLETE_HOLD"
                or scan.get("series_id") != series_id
                or scan.get("candidate_id") != candidate["candidate_id"]
                or scan.get("paper_entry_receipt_verified_local") is not False
                or scan.get("paper_entry_receipt_sha256") is not None
                or scan.get("independent_cloud_paper_fill_ack") is not False
                or scan.get("model_http_calls") != 0
                or scan.get("model_http_attempts_reserved") != 0
                or scan.get("orders") is not False
                or scan.get("real_money_actions") is not False):
            return False
        if scan.get("rule_result") != {
                "status": "STAGED_ORIGINAL_EXPIRED_JOURNALED_NO_KRAKEN_NO_MODEL",
                "paper_only": True, "model_called": False, "orders": False}:
            return False
        cid = candidate["candidate_id"]
        key = "|".join((series_id, cid, "SOURCE_INPUT", "FRESHRECHECK"))
        path = journal / (hashlib.sha256(key.encode("utf-8")).hexdigest() + ".json")
        if path.is_symlink() or getattr(path, "is_junction", lambda: False)():
            return False
        row = _bounded_release_json(path)
        if (row.get("kind") != "V3_EXPERIMENTAL_PAPER_CANDIDATE_EVENT_V1"
                or row.get("series_id") != series_id
                or row.get("candidate_id") != cid
                or row.get("pair") != candidate["pair"]
                or row.get("event_time_utc") != candidate["event_time_utc"]
                or row.get("phase") != "SOURCE_INPUT"
                or row.get("event_key") != "FRESHRECHECK"
                or row.get("result") != "UNKNOWN"
                or row.get("orders") is not False
                or row.get("real_money_actions") is not False
                or row.get("data") != {
                    "phase_failure_stage": "STAGED_ORIGINAL_10M_WINDOW_EXPIRED",
                    "source_status": "ORIGINAL_TOO_OLD_FOR_LIVE_REVIEW"}):
            return False
        original = datetime.fromisoformat(row["event_time_utc"].replace("Z", "+00:00"))
        known = datetime.fromisoformat(row["known_at_utc"].replace("Z", "+00:00"))
        return (original.utcoffset() == timedelta(0)
                and known.utcoffset() == timedelta(0)
                and (known - original).total_seconds() > 600
                and known <= _originalhost_wall_clock_utc())
    except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError):
        return False


def _scanner_no_entry_disposition(scan, candidate, series_id, journal):
    """Continue only for explicit, durably proven candidate-local no-entry outcomes.

    No new decision, fill, retry, receipt or authority is created here. Runtime
    identity/clock errors, ambiguous journal state and unknown return contracts
    must still use the existing fail-closed reconciliation path.
    """
    from paper_evaluator.v3_experimental_paper_journal_v1 import make_receipt
    try:
        cid = candidate["candidate_id"]
        if (candidate.get("entry_origin") != "SCANNER"
                or scan.get("status") != "FIRST_SCANNER_RULE_OR_SOURCE_INCOMPLETE_HOLD"
                or scan.get("series_id") != series_id or scan.get("candidate_id") != cid
                or scan.get("paper_entry_receipt_verified_local") is not False
                or scan.get("paper_entry_receipt_sha256") is not None
                or scan.get("paper_entry_status") != "NO_VERIFIED_FINAL_P4_HOLD"
                or scan.get("independent_cloud_paper_fill_ack") is not False
                or scan.get("paper_writer_active") is not False
                or scan.get("orders") is not False or scan.get("real_money_actions") is not False
                or type(scan.get("model_http_calls")) is not int or scan["model_http_calls"] != 0
                or type(scan.get("model_http_attempts_reserved")) is not int
                or scan["model_http_attempts_reserved"] != 0):
            return None
        rule = scan["rule_result"]
        if not isinstance(rule, dict) or rule.get("paper_only") is not True:
            return None
        now = _originalhost_wall_clock_utc()
        original = datetime.fromisoformat(candidate["event_time_utc"].replace("Z", "+00:00"))
        if original.utcoffset() != timedelta(0) or not original <= now:
            return None

        def receipt_path(phase, event_key):
            key = "|".join((series_id, cid, phase, event_key))
            return journal / (hashlib.sha256(key.encode("utf-8")).hexdigest() + ".json")

        def receipt(phase, event_key, results):
            row = _bounded_release_json(receipt_path(phase, event_key))
            if (row.get("revision") != REVISION or row.get("result") not in results
                    or row != make_receipt(
                        series_id=series_id, revision=REVISION, candidate_id=cid,
                        pair=candidate["pair"], event_time_utc=candidate["event_time_utc"],
                        known_at_utc=row["known_at_utc"], phase=phase, event_key=event_key,
                        result=row["result"], data=row["data"])):
                raise ValueError("noncanonical scanner disposition receipt")
            known = datetime.fromisoformat(row["known_at_utc"].replace("Z", "+00:00"))
            if known.utcoffset() != timedelta(0) or not original <= known <= now:
                raise ValueError("scanner disposition receipt chronology")
            return row, known

        capture, captured = receipt("SCANNER_CAPTURE", "FIRST", {"SEEN"})
        enrolled, admitted = receipt("FULL_REVIEW_ELIGIBILITY", "FIRST", {"PASS", "UNKNOWN"})
        if (capture["data"].get("candidate_origin") != "SCANNER"
                or capture["data"].get("source_status") != "ORIGINAL_SELECTED_FOR_PRE_MODEL_REVIEW_ONLY"
                or captured > admitted):
            return None
        # These are the only candidate-local no-entry paths before any P4 or fill.
        # A conflicting later-phase receipt is never normalized as an ordinary skip.
        for phase in ("MODEL_REQUEST", "MODEL_RESPONSE", "MODEL_ERROR", "P4_VALIDATION",
                      "PAPER_FILL", "PAPER_STAGE2", "PAPER_PARTIAL_EXIT", "PAPER_EXIT"):
            for key in ("FIRST", "FRESHRECHECK", "STAGE2", "PARTIAL", "TERMINAL"):
                p = receipt_path(phase, key)
                if p.exists() or p.is_symlink() or getattr(p, "is_junction", lambda: False)():
                    return None

        if rule.get("status") == "NO_ELIGIBLE_INITIAL_V3_MODEL_REVIEW":
            if set(rule) != {"status", "review_status", "paper_only"}:
                return None
            source, source_at = receipt("SOURCE_INPUT", "FRESHRECHECK", {"PASS", "UNKNOWN"})
            review, review_at = receipt("FULL_REVIEW_ELIGIBILITY", "FRESHRECHECK", {"SKIP"})
            data = review["data"]
            status = rule["review_status"]
            if (not admitted <= source_at <= review_at
                    or data.get("review_status") != status
                    or data.get("review_family") != "FIRST_SCANNER_EARLY_REVIEW"
                    or data.get("candidate_origin") != "SCANNER"):
                return None
            if status == "CORE_ENTRY_OR_TRADABILITY_NOT_READY":
                from paper_evaluator.v3_experimental_paper_initial_review_v1 import CHECKS
                checks = data.get("review_checks")
                if (not isinstance(checks, dict) or set(checks) != CHECKS
                        or any(type(v) is not bool for v in checks.values()) or all(checks.values())):
                    return None
                return "SCANNER_INELIGIBLE_NO_REPLAY"
            if status == "STALE_OR_FUTURE_ORIGINAL_CANDIDATE":
                return ("SCANNER_ORIGINAL_EXPIRED_NO_REPLAY"
                        if (review_at - original).total_seconds() > 900 else None)
            if status in {"UNKNOWN_COIN_ATR_LOW_OR_VOLUME",
                          "UNKNOWN_STALE_EXECUTION_OR_METADATA",
                          "UNKNOWN_INVERTED_OR_INVALID_EXECUTION_QUOTE"}:
                return "SCANNER_CANDIDATE_DATA_UNAVAILABLE_NO_REPLAY"
            if (status == "UNKNOWN_REQUIRED_INITIAL_PIT_OR_QUOTE"
                    and data.get("phase_failure_stage") in
                    {"CLOSED_1M_5M_15M_COIN", "KRAKEN_EXECUTION_METADATA"}):
                return "SCANNER_CANDIDATE_DATA_UNAVAILABLE_NO_REPLAY"
            return None

        if rule == {"status": "UNKNOWN_SOURCE_INPUT_FAILED", "paper_only": True}:
            source, source_at = receipt("SOURCE_INPUT", "FRESHRECHECK", {"ERROR"})
            data = source["data"]
            if (admitted > source_at or set(data) != {"phase_failure_class", "phase_failure_stage"}
                    or data["phase_failure_stage"] != "KRAKEN_COIN_TICKER_ASSETPAIRS"
                    or data["phase_failure_class"] not in
                    {"TimeoutError", "ConnectionResetError", "ConnectionAbortedError",
                     "ConnectionRefusedError", "BrokenPipeError", "ConnectTimeout", "ReadTimeout"}):
                return None
            p = receipt_path("FULL_REVIEW_ELIGIBILITY", "FRESHRECHECK")
            if p.exists() or p.is_symlink() or getattr(p, "is_junction", lambda: False)():
                return None
            return "SCANNER_CANDIDATE_TRANSPORT_UNAVAILABLE_NO_REPLAY"
        return None
    except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError):
        return None



def _paper_economics_mistral(sources):
    """Reuse the existing Mini-PC path contract without a local fallback."""
    module = base64.b64encode(sources["tools/mistral-transfer.psm1"]).decode("ascii")
    script = (
        "$ErrorActionPreference='Stop'; "
        "$source=[Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('" + module + "')); "
        "$module=New-Module -ScriptBlock ([ScriptBlock]::Create($source)); "
        "Import-Module -ModuleInfo $module; "
        "Assert-MistralTransferAccess -Role MiniPc -RelativeDirectory 'R7-Wirtschaft'"
    )
    command = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    windows = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    result = subprocess.run([str(windows), "-NoProfile", "-NonInteractive", "-EncodedCommand", command],
                            capture_output=True, text=True, timeout=15, check=True)
    target = Path(result.stdout.strip())
    if not target.is_absolute() or not target.is_dir() or any(
            part.is_symlink() or getattr(part, "is_junction", lambda: False)()
            for part in (target, *target.parents)):
        raise ValueError("Invalid Mistral economics target")
    return target


def _paper_original_inventory_archive(sources, state):
    """Resolve the already approved Mistral economics share and retain its path across outages."""
    marker = state / "r7-original-inventory-retention.json"
    remembered = None
    try:
        if marker.is_symlink() or marker.stat().st_size > 4096:
            raise ValueError("invalid local original retention marker")
        value = json.loads(marker.read_bytes())
        if value.get("kind") == "R7_ORIGINAL_INVENTORY_RETENTION_V1":
            expected = Path("D:/R7-Wirtschaft/R7-Originalbestand").resolve(strict=False)
            candidate = Path(value["archive_directory"]).resolve(strict=False)
            if candidate != expected:
                raise ValueError("retention marker points outside existing Mini-PC Mistral path")
            remembered = candidate
    except (OSError, ValueError, KeyError, TypeError):
        pass
    try:
        directory = _paper_economics_mistral(sources) / "R7-Originalbestand"
        directory.mkdir(exist_ok=True)
        if directory.is_symlink() or not directory.is_dir():
            raise ValueError("unsafe Mistral original inventory directory")
        return directory.resolve(strict=True), marker
    except (OSError, ValueError, subprocess.SubprocessError):
        if remembered is not None:
            return remembered, marker
        raise


_PAPER_ORIGINAL_INVENTORY_API = None


class _BackgroundResourceDeferred(OSError):
    pass


class _BackgroundRetentionRequested(_BackgroundResourceDeferred):
    """Yield the existing worker to urgent original-inventory maintenance."""


def _background_windows_priority():
    """Existing worker only: Windows background mode lowers CPU, I/O and memory priority."""
    if os.name == "nt":
        import ctypes
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.GetCurrentThread.restype = ctypes.c_void_p
        kernel.SetThreadPriority.argtypes = (ctypes.c_void_p, ctypes.c_int)
        if not kernel.SetThreadPriority(kernel.GetCurrentThread(), 0x00010000):
            raise OSError("Windows background scheduling unavailable")


def _background_memory_available():
    if os.name != "nt":
        return True
    import ctypes
    class MemoryStatus(ctypes.Structure):
        _fields_ = [("length", ctypes.c_uint32), ("load", ctypes.c_uint32)] + [
            (name, ctypes.c_uint64) for name in ("total_phys", "avail_phys", "total_page",
                "avail_page", "total_virtual", "avail_virtual", "avail_extended")]
    info = MemoryStatus()
    info.length = ctypes.sizeof(info)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(info)):
        return False
    return info.avail_phys >= 1024**3 and info.load < 90


def _background_checkpoint(*, disk_paths=(), memory_available=_background_memory_available, delay=0.02,
                           source_ready=lambda: True, core_busy=lambda: False,
                           retention_requested=lambda: False, progress=lambda: None):
    """Bound the optional worker's demand; resume the same traversal after a short pause."""
    import shutil
    checks = 0
    def checkpoint():
        nonlocal checks
        checks += 1
        if checks != 1 and checks % 32:
            return
        # Always yield between bounded file/record batches, including when
        # the machine is healthy. Do not hold any writer lock over this wait.
        time.sleep(delay)
        # Continuous core work must not starve this already low-priority
        # worker. Yield at most half a second per bounded batch, then let Windows
        # background CPU/I/O priority arbitrate (conservative cooperative
        # pacing when Windows priority is unavailable).
        for _ in range(2):
            if retention_requested():
                raise _BackgroundRetentionRequested("urgent original inventory work requested")
            if not core_busy():
                break
            time.sleep(0.25)
        if retention_requested():
            raise _BackgroundRetentionRequested("urgent original inventory work requested")
        if not memory_available():
            for _ in range(10):
                if retention_requested():
                    raise _BackgroundRetentionRequested("urgent original inventory work requested")
                time.sleep(1)
                if memory_available():
                    break
            else:
                raise _BackgroundResourceDeferred("optional work deferred for available RAM")
        if checks == 1 or checks % 256 == 0:
            if not source_ready():
                raise _BackgroundResourceDeferred("optional work deferred while original scanner input unavailable")
            for path in disk_paths:
                if shutil.disk_usage(path).free < 1024**3:
                    raise _BackgroundResourceDeferred("optional work deferred for free disk space")
        progress()
    return checkpoint


def _paper_original_inventory_maintenance(*, sources, params, state, native, series_id, checkpoint=lambda: None):
    """Use existing verified archive/restore hooks; every failure leaves originals in place."""
    import runpy
    global _PAPER_ORIGINAL_INVENTORY_API
    archive_dir, marker = _paper_original_inventory_archive(sources, state)
    configure_original_inventory_archive(archive_dir, defer_cache_miss=True)
    if _PAPER_ORIGINAL_INVENTORY_API is None:
        path = Path(__file__).resolve().parents[1] / "tools/r7_strategy/R7-Paper-Nachbetrachtung.py"
        _PAPER_ORIGINAL_INVENTORY_API = runpy.run_path(str(path))
    _PAPER_ORIGINAL_INVENTORY_API["configure_background_checkpoint"](checkpoint)
    inventory_limits = _PAPER_ORIGINAL_INVENTORY_API["retention_window_for_inventory"](
        params["journal"], params["capture_dir"], native)
    from paper_evaluator.v3_paper_minipc_selective_tick_v1 import _one_canary_owner
    result = _PAPER_ORIGINAL_INVENTORY_API["maintain_original_inventory"](
        native, params["journal"], params["ack_file"], params["capture_dir"], archive_dir,
        retention_days=inventory_limits["retention_days"],
        capture_retention_hours=inventory_limits["capture_retention_hours"],
        journal_target_files=inventory_limits["journal_target_files"],
        retirement_guard=lambda: _one_canary_owner(params["journal"]))
    _replace_json(marker, {"kind": "R7_ORIGINAL_INVENTORY_RETENTION_V1",
                           "archive_directory": str(archive_dir),
                           "manifest": Path(result["manifest"]).name,
                           "inventory_limits": inventory_limits,
                           "verified_at_utc": _originalhost_wall_clock_utc().isoformat()})
    return {**result, "inventory_limits": inventory_limits}


def _original_legacy_scanner_ready(state):
    try:
        scanner = _bounded_release_json(state / "v2r4-ws-shadow-heartbeat.json")
        return (scanner.get("kind") == "V2R4_WS_SHADOW_HEARTBEAT_V1"
                and scanner.get("status") in ("HEALTHY", "DUPLICATE_SKIPPED")
                and scanner.get("paper_only") is True
                and scanner.get("real_money_actions") is False
                and 0 <= (_originalhost_wall_clock_utc()
                          - utc(scanner["checked_at_utc"])).total_seconds() <= 45)
    except Exception:
        return False


def _original_ticker_ready(state):
    """Independent original public feed; the full fresh native P4 still follows."""
    try:
        path=state / "kraken-eur-ticker-latest.json"
        if not path.is_file() or any(p.is_symlink() or getattr(p,"is_junction",lambda:False)()
                                     for p in (path,*path.parents)):
            return False
        heartbeat=_bounded_release_json(state / "kraken-eur-universe-heartbeat.json")
        return (heartbeat.get("kind")=="MINIPC_KRAKEN_EUR_UNIVERSE_V1"
                and heartbeat.get("status")=="HEALTHY"
                and type(heartbeat.get("pair_count")) is int and heartbeat["pair_count"]>0
                and 0<=(_originalhost_wall_clock_utc()-utc(heartbeat["checked_at_utc"])).total_seconds()<=15)
    except (OSError,ValueError,TypeError,KeyError,AttributeError):
        return False


def _original_scanner_ready(state):
    return _original_legacy_scanner_ready(state) or _original_ticker_ready(state)


def _optional_h10_probe(*,pair,token,cache):
    """One read of existing provider, on the optional worker only, not trading thread."""
    try:
        from paper_evaluator.v3_paper_h10_context_read_v1 import fetch_h10
        result=fetch_h10(pair=pair,token=token)
        row=result.get("sources",{}).get("smart_money_h10")
        if isinstance(row,dict): cache["h10_hint"]=row
    except Exception:
        pass  # source failure never affects protection, intake or ACK


def _paper_economics_aftercare(*, sources, spec, params, state=None, runtime_identity=None,
                               status=None, run_retention=False, run_economics=True,
                               retention_status=None, core_busy=lambda: False, source_probe=None,
                               retention_priority=False, retention_requested=lambda: False):
    """Run offline research on retained release bytes, outside trade decisions."""
    global _PAPER_ORIGINAL_INVENTORY_API
    # Accounting reuses the already verified historical originals. Warm that
    # cache before retirement and replay, without changing catalog ordering.
    # This never retires an original or authorizes a trade.
    priority_error = None
    try:
        _background_windows_priority()
    except Exception as error:
        priority_error = error
        # A platform limitation is not a permanent veto: fall back to more
        # conservative cooperative pacing and publish the scheduling mode.
    if status is not None:
        status["background_priority"] = "COOPERATIVE" if priority_error else "BACKGROUND"
    import tempfile
    delay = 0.02 if priority_error else 0.001
    if source_probe is not None and not core_busy():
        _optional_h10_probe(**source_probe)
    disk_paths = [tempfile.gettempdir()]
    # The catalog and original archive warmup are core-enabling readers.
    # Record real completed checkpoints, not merely a live Python thread.
    phase = "PREPARATION"
    last_progress = -float("inf")
    def progress(force=False):
        nonlocal last_progress
        now = time.monotonic()
        if force or now-last_progress >= 30:
            last_progress = now
            at = _originalhost_wall_clock_utc().isoformat()
            if run_economics and status is not None and status.get("status") == "RUNNING":
                status.update(phase=phase, last_progress_at_utc=at)
            if run_retention and retention_status is not None and phase in {"ARCHIVE_WARMUP","RETENTION"}:
                retention_status.update(phase=phase, last_progress_at_utc=at)
    def enter(next_phase):
        nonlocal phase
        phase = next_phase
        progress(force=True)

    warm_checkpoint = _background_checkpoint(delay=delay, retention_requested=retention_requested,
                                              progress=progress)
    checkpoint = _background_checkpoint(disk_paths=disk_paths, delay=delay,
        source_ready=lambda: state is None or _original_scanner_ready(state), core_busy=core_busy,
        retention_requested=retention_requested, progress=progress)
    # Cold archive verification is a prerequisite for authoritative accounting
    # and intake, not optional retirement or replay. Every core cycle resets
    # bulk_allowed, so using core_busy here delays each bounded batch while the
    # very same core is waiting for the verified snapshot. Keep the existing
    # low-priority worker, bounded yield and RAM/disk checks, but no additional
    # core-demand sleeps or self-preemption during this enabling read.
    archive_warmup_checkpoint = _background_checkpoint(disk_paths=disk_paths, delay=delay,
                                                      progress=progress)
    # Retention is local/offline recovery, not dependent on a fresh market feed.
    # Never preempt an already running retention job for its own priority request.
    retention_checkpoint = _background_checkpoint(disk_paths=disk_paths, delay=delay,
        core_busy=(lambda: False) if retention_priority else core_busy, progress=progress)

    def defer_remaining_bulk(error):
        # Resource pressure applies to the whole worker, not just its current
        # component. Preserve the existing retry cadence and completed work.
        if not isinstance(error, (_BackgroundResourceDeferred, MemoryError)):
            return False
        if isinstance(error, _BackgroundRetentionRequested):
            if run_economics and status is not None:
                status.update(status="DEFERRED", failure_class=type(error).__name__)
            if run_retention and retention_status is not None and phase != "REPORT":
                retention_status.update(status="DEFERRED", next_due_monotonic=time.monotonic())
            return True
        if run_economics and status is not None and status.get("status") != "COMPLETE":
            status.update(status="UNAVAILABLE", failure_class=type(error).__name__)
        if run_retention and retention_status is not None and phase != "REPORT":
            native_module = sys.modules.get("paper_evaluator.v3_paper_position_protection_v1")
            if native_module is not None:
                retention_status.update(native_module.original_inventory_cache_usage())
            retention_status.update(status="UNAVAILABLE", failure_class=type(error).__name__,
                                    next_due_monotonic=time.monotonic() + 300)
        return True

    if (run_retention or run_economics) and "capture_dir" in params and not retention_priority:
        try:
            # The position evidence catalog must not depend on Mistral
            # archival/analytics completing. Build it on the existing worker
            # before optional remote work; no partial catalog is published.
            from paper_evaluator.v3_paper_minipc_closed_1m_capture_v1 import (
                original_capture_catalog, enable_original_capture_catalog,
                MIN_LOCAL_CAPTURE_RETENTION_HOURS)
            catalog = original_capture_catalog(params["capture_dir"])
            if catalog is None:
                catalog = enable_original_capture_catalog(params["capture_dir"])
            enter("CAPTURE_CATALOG")
            catalog.build(checkpoint=warm_checkpoint, recent_since=_originalhost_wall_clock_utc()
                          -timedelta(hours=MIN_LOCAL_CAPTURE_RETENTION_HOURS))
        except Exception as error:
            if run_economics and status is not None:
                status.update(status="UNAVAILABLE", failure_class=type(error).__name__)
            # The catalog and economics are independent readers. Only an
            # actual resource gate should defer another bulk job immediately.
            if defer_remaining_bulk(error):
                return
    prefix = "tools/r7_strategy/"
    loaded = {}

    def component(name):
        if name not in loaded:
            path = prefix + name
            namespace = {"__name__": "_v3_paper_economics", "__file__": path}
            exec(compile(sources[path], path, "exec", dont_inherit=True), namespace)
            namespace["components"] = component
            loaded[name] = namespace
        return loaded[name]


    if run_retention:
        try:
            native_module = sys.modules.get("paper_evaluator.v3_paper_position_protection_v1")
            if native_module is None:
                raise RuntimeError("Native position inventory unavailable")
            enter("ARCHIVE_WARMUP")
            archive_dir, _ = _paper_original_inventory_archive(sources, state)
            disk_paths.append(archive_dir)
            if any(archive_dir.glob("R7-Originalbestand-*.json")):
                native_module.prepare_original_inventory_archive(archive_dir, checkpoint=archive_warmup_checkpoint)
                if retention_status is not None:
                    retention_status.update(native_module.original_inventory_cache_usage())
        except Exception as error:
            if defer_remaining_bulk(error):
                return
            if retention_status is not None:
                retention_status.update(status="UNAVAILABLE", failure_class=type(error).__name__)
    if run_retention:
        try:
            native_module = sys.modules.get("paper_evaluator.v3_paper_position_protection_v1")
            if native_module is None:
                raise RuntimeError("Native position inventory unavailable")
            enter("RETENTION")
            if _PAPER_ORIGINAL_INVENTORY_API is None and prefix+"R7-Paper-Nachbetrachtung.py" in sources:
                _PAPER_ORIGINAL_INVENTORY_API = component("R7-Paper-Nachbetrachtung.py")
            result = _paper_original_inventory_maintenance(
                sources=sources, params=params, state=state, native=native_module,
                series_id=spec["series_id"], checkpoint=retention_checkpoint)
            if retention_status is not None:
                retention_status.update(native_module.original_inventory_cache_usage())
                deferred = result.get("retirement_deferred", False)
                pressure_unresolved = (retention_priority
                    and result.get("active_journal_files", 0) >= MAX_JOURNAL_FILES * 0.7)
                retention_status.update(status="CHECKPOINT_VERIFIED_RETIREMENT_DEFERRED" if deferred else "COMPLETE", last_success_at_utc=
                    _originalhost_wall_clock_utc().isoformat(),
                    last_retired_files=result.get("retired_files", 0),
                    next_due_monotonic=time.monotonic() + (30 if deferred and retention_priority else 300 if deferred or pressure_unresolved else 3600), failure_class=None, failure_site=None)
        except Exception as error:
            if defer_remaining_bulk(error):
                return
            if retention_status is not None:
                # A temporary Mistral/IO failure must not hold the next
                # historical accounting warmup for the entire hourly cadence.
                # Keep the existing five-minute bounded retry; integrity
                # failures remain fail-closed on the ordinary maintenance cadence.
                retry_seconds = 300 if isinstance(error, (OSError, subprocess.SubprocessError)) else 3600
                retention_status.update(status="UNAVAILABLE",
                    next_due_monotonic=time.monotonic() + retry_seconds,
                    failure_class=type(error).__name__, failure_site=_writer_exception_identity(error)[1])
    if run_economics:
        try:
            if status is not None:
                status.update(status="RUNNING",failure_class=None,failure_site=None,retryable_io=False)
            enter("REPORT")
            if retention_requested():
                raise _BackgroundRetentionRequested("urgent original inventory work requested")
            output = _paper_economics_mistral(sources)
            if output not in disk_paths:
                disk_paths.append(output)
            # Retention maintenance and replay share the already loaded verifier
            # namespace so immutable partition cache entries survive worker runs.
            if _PAPER_ORIGINAL_INVENTORY_API is None:
                _PAPER_ORIGINAL_INVENTORY_API = component("R7-Paper-Nachbetrachtung.py")
            api = _PAPER_ORIGINAL_INVENTORY_API
            api["configure_background_checkpoint"](checkpoint)
            trial = json.loads(sources[prefix + "R7-Parametervergleich-P1-P2-v1.json"])
            native = sys.modules.get("paper_evaluator.v3_paper_position_protection_v1")
            if native is None:
                raise RuntimeError("Native economics source unavailable")
            trial["source_commit"] = spec["repo_sha"]
            trial.setdefault("observation_retention", {"minimum_hours": 12, "maximum_incomplete_hours": 24, "maximum_case_reports": 2048})
            # The staged bootstrap already verified the full source bytes.
            raw = sources["paper_evaluator/v3_paper_position_protection_v1.py"]
            trial["native_position_module_git_blob"] = hashlib.sha1(f"blob {len(raw)}\0".encode()+raw).hexdigest()
            original_inventory = output / "R7-Originalbestand"
            api["evaluate_native_aftercare"](native, trial,
                runtime_identity or {"repo_sha":spec["repo_sha"],"series_id":spec["series_id"]},
                params["journal"],params["ack_file"],params["capture_dir"],
                params["capture_dir"],output,120,latest_only=True,
                original_inventory=original_inventory if original_inventory.is_dir() else None)
        except Exception as error:
            if status is not None:
                _, site = _writer_exception_identity(error)
                status.update(status="UNAVAILABLE", failure_class=type(error).__name__, failure_site=site,
                              retryable_io=isinstance(error, (OSError, subprocess.SubprocessError)))
            if defer_remaining_bulk(error):
                return
        else:
            if status is not None:
                status.update(status="COMPLETE", phase="COMPLETE", last_success_at_utc=_originalhost_wall_clock_utc().isoformat(), failure_class=None, failure_site=None)


def _publish_optional_position_report(state, sweep, replace_json):
    """Reporting is not the immutable position ledger or execution authority.

    Projection failure is reported separately from the native protection
    and ACK sequence. Never publish an invented report.
    """
    # Invalid protection data is not a mere failure of optional reporting.
    wire = json.dumps(sweep, allow_nan=False).encode()
    if len(wire) > 1_000_000:
        return False
    try:
        replace_json(state / "v3-paper-position-protection.json", sweep)
    except (ValueError, TypeError):
        raise
    except Exception:
        return False
    return True


def _writer_exception_identity(exc):
    """Bounded diagnostic of an ordinary exception, without raw text."""
    failure_class = ("VALUEERROR" if type(exc) is _OriginalhostReadbackHold
                     or isinstance(exc, CloudReleaseGuardError) else
                     re.sub(r"[^A-Z0-9_]", "_", type(exc).__name__.upper())[:60])
    tb = exc.__traceback__
    site = None
    while tb is not None:
        code = tb.tb_frame.f_code
        basename = re.split(r"[/\\]", code.co_filename)[-1]
        if re.fullmatch(r"[A-Za-z0-9_-]{1,120}\.py", basename):
            site = {"file": basename,
                    "function": re.sub(r"[^A-Za-z0-9_]", "_", code.co_name)[:100],
                    "line": tb.tb_lineno}
        tb = tb.tb_next
    return failure_class, site


def _restore_maintenance_events(previous, series_id, release_sha):
    """Restore bounded diagnostic counters, never authorization or progress."""
    restored = {}
    if (not isinstance(previous, dict) or previous.get("series_id") != series_id
            or previous.get("release_repo_sha") != release_sha):
        return restored
    rows = previous.get("maintenance_events", [])
    if not isinstance(rows, list):
        return restored
    required = {"code", "category", "observations"}
    for row in rows[:16]:
        if (not isinstance(row, dict) or not required <= set(row) <= required | {"failure_site"}
                or not all(isinstance(row[k], str) and re.fullmatch(r"[A-Z0-9_]{1,100}", row[k])
                           for k in ("code", "category"))
                or type(row["observations"]) is not int or not 0 <= row["observations"] <= 1_000_000):
            continue
        item = {key: row[key] for key in required}
        site = row.get("failure_site")
        if (isinstance(site, dict) and set(site) == {"file", "function", "line"}
                and isinstance(site["file"], str) and re.fullmatch(r"[A-Za-z0-9_-]{1,120}\.py", site["file"])
                and isinstance(site["function"], str) and re.fullmatch(r"[A-Za-z0-9_]{1,100}", site["function"])
                and type(site["line"]) is int and 1 <= site["line"] <= 1_000_000):
            item["failure_site"] = dict(site)
        restored[(item["code"], item["category"])] = item
    return restored


def _terminal_writer_failure_detail(exc, phase, site, failure_class):
    """Bounded diagnostic, never recovery authorization or raw exception text."""
    detail = {
        "kind": "V3_WRITER_TERMINAL_FAILURE_V1",
        "category": "UNCLASSIFIED_TERMINAL_FAILURE",
        "phase": phase,
        "failure_class": failure_class,
        "failure_site": site,
        "recovery_authorized": False,
        "automatic_replay": False,
    }
    if site and site.get("file") == "v3_paper_cloud_receipt_sync_v1.py":
        transport = cloud_transport_exception_detail(exc)
        if transport is not None:
            detail["transport_exception"] = transport
    return detail


def _routine_stop_request_matches(request, *, pid, series_id, commit, approval_sha, started, now):
    if (request.get("kind") != "V3_PAPER_ROUTINE_STOP_REQUEST_V1"
            or type(request.get("pid")) is not int or request["pid"] != pid
            or request.get("series_id") != series_id or request.get("release_commit") != commit
            or request.get("runtime_approval_sha256") != approval_sha):
        return False
    try:
        return started <= utc(request["requested_at_utc"]) <= now
    except (KeyError, TypeError, ValueError):
        return False


class _PositionPriorityDeferred(Exception):
    """Optional read not started because existing position freshness takes priority."""


def _run_repeated_paper(*, args, spec, params, packet, token) -> None:
    """One existing Windows Task process, repeatedly using its locked phases."""
    if packet.get("primary_decision_route") != FREE_RULE_ROUTE:
        raise ValueError("repeated V3 Paper requires the free-rule route")
    state = Path(ORIGINALHOST_TRADING_ROOT) / "State"
    if state.resolve() == params["journal"].resolve():
        raise ValueError("separate existing V3 journal and Originalhost state required")
    research = packet.get("bounded_research_scope", {})
    max_days, max_candidates = research.get("max_observation_days"), research.get("max_candidates")
    unbounded = spec.get("kind") == UNBOUNDED_SPEC
    if unbounded:
        if any(key not in research or research[key] is not None
               for key in ("max_observation_days", "max_candidates")):
            raise ValueError("unbounded Paper requires signed null observation limits")
    elif type(max_candidates) is not int or not 1 <= max_candidates <= 500:
        raise ValueError("signed V3 Paper candidate ceiling required")
    capture_dir = params["capture_dir"]
    if (not capture_dir.is_dir() or any(p.is_symlink() or getattr(p, "is_junction", lambda: False)()
                                       for p in (capture_dir, *capture_dir.parents))):
        raise ValueError("original independent Paper capture directory required")
    series_id = spec["series_id"]
    series_started = datetime.strptime(series_id, "PAPER-V3-%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
    checked = {}
    followup_retry = {}
    followup_resume = None
    followup_resume_turn = False
    followup_missed_after_scanner = False
    priority_followup_streak = 0
    followup_queue = {}
    intake_retry = {}
    asset_pairs_cache = {}
    scanner_progress = {}
    last_h10_probe_window = None
    bulk_allowed = False
    attempted = set()
    next_retry = None
    economics_worker = None
    worker_retention_priority = False
    worker_runs_economics = False
    worker_runs_retention = False
    retention_requested = False
    journal_pressure = False
    next_pressure_check = 0.0
    economics_due = time.monotonic()  # a new signed release needs its first report
    economics_last_closed = None
    original_retention_status = {"status":"NOT_YET_RUN", "next_due_monotonic":0.0}
    economics_status = {"status":"NOT_YET_RUN"}
    if not unbounded and (type(max_days) is not int or not 1 <= max_days <= 21):
        raise ValueError("repeated V3 Paper requires a signed finite observation scope")
    heartbeat = state / "v3-paper-single-writer-heartbeat.json"
    deadline = None
    approval_sha = None
    observed_approval_sha = None
    current_phase = "BOOTSTRAP"
    reconcile_attempt = 0
    owner_retry_at = None
    owner_retry_attempt = 0
    readback_timeout_attempt = 0
    native_guard_retry_attempt = 0
    aftercare_retry_attempt = 0
    aftercare_recheck_pending = False
    owner_wait_cycle = "WAITING_FOR_OWNER_RATE_LIMIT_RESET"
    owner_wait_detail = None
    parameter_selection = None
    work_progress = {}
    maintenance_events = {}
    cycle_originalhost = None
    phase_seconds = {}
    cycle_timing = {}
    ack_progress = 0
    full_ack_batch = False

    def note_maintenance(code, category):
        # A bounded summary in the existing heartbeat, not a new log stream.
        key = tuple(re.sub(r"[^A-Z0-9_]", "_", str(x).upper())[:100] for x in (code, category))
        if key not in maintenance_events and len(maintenance_events) >= 16:
            maintenance_events.pop(next(iter(maintenance_events)))
        row = maintenance_events.setdefault(key, {"code": key[0], "category": key[1],
                                                   "observations": 0})
        row["observations"] = min(1_000_000, row["observations"] + 1)

    def unverified_read_retry_at(exc, now, attempt):
        # An unsuccessful READ cannot authorize any phase, but another complete
        # read is safe. Unknown/invalid transport output is not positive proof
        # of an identity or authorization conflict. Keep explicit negatives HOLD.
        if not unbounded:
            return None
        native = getattr(exc, "native_diagnostics", {})
        http = native.get("owner_http_failure", {})
        if http.get("status") in (401, 403):
            return None  # explicit authorization denial (rate limits handled above)
        if exc.detail.get("category") == "POWERSHELL_REPORTED_FIXED_CODE":
            guard = native.get("native_guard_failure", {})
            aftercare = native.get("aftercare_diagnostic", {})
            if not (guard.get("failed_checks") == ["AFTERCARE_READY"]
                    and "UNKNOWN" in aftercare.values()
                    and all(v in ("READY", "UNKNOWN", "RESTART_WAIT", "HEARTBEAT_WAIT",
                                  "RESTART_EVIDENCE_EXPIRED", "HEARTBEAT_HOLD") for v in aftercare.values())):
                return None  # an actual failed guard, not merely an unknown exception
        return now + timedelta(seconds=(5, 15, 30, 60, 120)[min(attempt, 4)])

    def authorize(*, bootstrap=False):
        nonlocal deadline, approval_sha, aftercare_recheck_pending, aftercare_retry_attempt
        options = {}
        if aftercare_recheck_pending and not bootstrap:
            # Each individual child call remains bounded; no overall expiry
            # of the safe read-only retry episode.
            options["require_fresh_aftercare"] = True
        reuse = cycle_originalhost is not None and not bootstrap
        if reuse and options:
            cycle_originalhost.invalidate()
        if reuse and cycle_originalhost.fresh(cycle_originalhost._authority):
            report = cycle_originalhost._authority
        else:
            report = authenticated_originalhost_release_provider(
                args=args, repeated=True, bootstrap=bootstrap, **options)
            if reuse:
                cycle_originalhost.authority_reads += 1
        if bootstrap and report.get("kind") != "V3_PAPER_RUNTIME_BOOTSTRAP_V1":
            raise CloudReleaseGuardError("BOOTSTRAP_AUTHORITY_REPORT_INVALID")
        lease = report.get("runtime_lease")
        if (not isinstance(lease, dict)
                or lease.get("scope") != (UNBOUNDED_SCOPE if unbounded else "V3_PAPER_RUNTIME_REPEATED")
                or lease.get("runtime_spec") != spec
                or not FILE_SHA.fullmatch(str(lease.get("approval_sha256", "")))):
            raise CloudReleaseGuardError("BOOTSTRAP_LEASE_IDENTITY_INVALID")
        try:
            start = datetime.fromisoformat(lease["not_before_utc"])
            expiry = lease["expires_at_utc"]
            parsed_expiry = None if expiry is None else datetime.fromisoformat(expiry)
        except (KeyError, ValueError, TypeError) as exc:
            raise CloudReleaseGuardError("BOOTSTRAP_LEASE_TIME_INVALID") from exc
        if unbounded and expiry is not None:
            raise CloudReleaseGuardError("BOOTSTRAP_LEASE_EXPIRY_INVALID")
        deadline = None if unbounded else parsed_expiry
        if not unbounded and deadline is None:
            raise CloudReleaseGuardError("BOOTSTRAP_LEASE_EXPIRY_INVALID")
        if (start.utcoffset() is None or start > _originalhost_wall_clock_utc()
                or (deadline is not None and (deadline.utcoffset() is None
                    or not 0 < (deadline-start).total_seconds() <= max_days*86400))):
            raise CloudReleaseGuardError("BOOTSTRAP_LEASE_WINDOW_INVALID")
        _check_runtime_deadline(deadline)
        if unbounded and approval_sha is not None and approval_sha != lease["approval_sha256"]:
            raise CloudReleaseGuardError("RUNTIME_APPROVAL_CHANGED")
        approval_sha = lease["approval_sha256"]
        if reuse:
            cycle_originalhost._authority = report
        # Recovery is complete when its own fresh signed read succeeds.
        # An unrelated candidate or report must not keep this mode latched.
        aftercare_recheck_pending = False
        aftercare_retry_attempt = 0
        return report

    def pause(until=None, *, interruptible=False):
        limits = [30]
        now = _originalhost_wall_clock_utc()
        for bound in (deadline, until):
            if bound is not None:
                limits.append((bound - now).total_seconds())
        seconds = max(0, min(limits))
        if interruptible and unbounded:
            # Idle pacing is interruptible; genuine remote/error backoff is not.
            end = time.monotonic() + seconds
            end_wall = now + timedelta(seconds=seconds)
            while not stop_requested():
                remaining = min(end-time.monotonic(), (end_wall-_originalhost_wall_clock_utc()).total_seconds())
                if remaining <= 0:
                    break
                time.sleep(min(1.0, remaining))
        else:
            time.sleep(seconds)

    def stop_requested():
        if not unbounded:
            return False
        path = state / f"v3-paper-routine-stop-{os.getpid()}.json"
        if not path.exists():
            return False
        try:
            return _routine_stop_request_matches(
                _bounded_release_json(path), pid=os.getpid(), series_id=series_id,
                commit=spec["repo_sha"], approval_sha=approval_sha,
                started=writer_started_at, now=_originalhost_wall_clock_utc())
        except FileNotFoundError:
            return False
        except Exception:
            # A present but unreadable STOP cannot authorize new intake.
            return True

    def scanner_clock():
        _check_runtime_deadline(deadline)
        return _originalhost_wall_clock_utc()

    def sweep_quotes_fresh(sweep, reserve_seconds=0):
        if sweep is None:
            return True
        moment = _originalhost_wall_clock_utc()
        return all(
            r["remaining_qty"] == 0 or (r.get("last_valid_quote_at_utc") is not None
                and 0 <= (moment - utc(r["last_valid_quote_at_utc"])).total_seconds() <= 60 - reserve_seconds)
            for r in sweep["positions"])

    def intake_after_ack(sweep, inventory):
        if sweep is None or sweep.get("position_checks_complete") is not True:
            return False
        if (inventory["conflicts"] or inventory["acked_without_local"]
                or inventory["pending_trade_event_ids"]
                or inventory.get("original_history_available", True) is not True):
            return False
        return (sweep.get("new_intake_allowed_before_recheck") is True
                or sweep.get("new_intake_requires_ack_recheck") is True)

    def record_work_progress(phase, report, position_sweep=False):
        # Evidence of returned work, not permission and not a heartbeat clock.
        if not isinstance(report, dict):
            return
        if position_sweep and report.get("protection_recheck_only") is not True:
            if type(report.get("strategy_checks_complete")) is bool:
                cycle_timing["strategy_checks_complete"] = report["strategy_checks_complete"]
                cycle_timing["strategy_optional_pending_count"] = report.get("strategy_optional_pending_count", 0)
                if report["strategy_checks_complete"] and report.get("position_checks_complete") is True:
                    work_progress["strategy_sweep_completed_at_utc"] = _originalhost_wall_clock_utc().isoformat()
        if position_sweep and report.get("position_checks_complete") is True:
            work_progress["position_sweep_completed_at_utc"] = _originalhost_wall_clock_utc().isoformat()
            optional = (report.get("research") or {}).get("optional_horizons", {})
            if optional:
                followup_queue["horizon_backlog"] = optional
                count = optional.get("new_local_final_horizons", 0)
                if count:
                    followup_queue["new_local_final_horizons"] = followup_queue.get("new_local_final_horizons", 0) + count
                    followup_queue["last_local_final_at_utc"] = _originalhost_wall_clock_utc().isoformat()
        elif phase == "CLOUD_RECEIPT_ACK":
            status = report.get("status")
            count = report.get("count")
            if status == "NO_UNSYNCED_V3_RECEIPTS" and type(count) is int and count == 0:
                work_progress["ack_cycle_completed_at_utc"] = _originalhost_wall_clock_utc().isoformat()
            elif status == "V3_RECEIPTS_CLOUD_ACK_VERIFIED" and type(count) is int and 0 < count <= 30:
                stamp = _originalhost_wall_clock_utc().isoformat()
                work_progress["ack_cycle_completed_at_utc"] = stamp
                work_progress["ack_batch_verified_at_utc"] = stamp

    def publish(status, cycle_status=None, failure_site=None, failure_detail=None, *, retry_not_before=None):
        operating_level = {
            "HEALTHY": 1,
            "STARTING_UNVERIFIED": 3,
            "STOPPED_BY_OPERATOR": 0,
            "DEGRADED_SCANNER_INPUT": 3,
            "DEGRADED_FOLLOWUP_SOURCE": 3,
            "DEGRADED_CLOUD_READ": 3,
            "DEGRADED_CLOUD_ACK": 3,
            "DEGRADED_AUTHORITY_READ": 3,
            "HOLD": 4,
            "EXPIRED": 4,
        }.get(status)
        if operating_level == 1 and (cycle_timing.get("strategy_checks_complete") is False or cycle_status in (
                "FOLLOWUP_DEFERRED_MODEL_NOT_FINAL", "POSITION_CAPITAL_EXHAUSTED",
                "POSITION_STRATEGY_EVIDENCE_PENDING", "SCANNER_CANDIDATE_DEFERRED",
                "SCANNER_CANDIDATE_DATA_UNAVAILABLE_NO_REPLAY",
                "SCANNER_CANDIDATE_TRANSPORT_UNAVAILABLE_NO_REPLAY",
                "FOLLOWUP_CANDIDATE_DEFERRED", "FOLLOWUP_SELECTION_UNAVAILABLE",
                "FOLLOWUP_PUBLIC_OHLC_TEMPORARILY_UNAVAILABLE",
                "FOLLOWUP_RECENT_CAPTURE_CAPACITY_DEFERRED", "POSITION_REPORT_UNAVAILABLE",
                "STOP_DRAINING_ACKS")):
            operating_level = 2
        if unbounded and failure_detail is not None and status in (
                "STARTING_UNVERIFIED", "DEGRADED_SCANNER_INPUT", "DEGRADED_FOLLOWUP_SOURCE",
                "DEGRADED_CLOUD_READ", "DEGRADED_CLOUD_ACK", "DEGRADED_AUTHORITY_READ"):
            note_maintenance(cycle_status, failure_detail.get("reported_code",
                             failure_detail.get("failure_class", failure_detail.get("category", "UNVERIFIED"))))
        wait = retry_not_before or (owner_retry_at if status == "DEGRADED_AUTHORITY_READ" else None)
        payload = {
            "operating_level": operating_level,
            **({"maintenance_events": list(maintenance_events.values())} if maintenance_events else {}),
            # A bounded, actively refreshed retry wait is not core health.
            **({"recovery_retry_at_utc": wait.isoformat()} if wait is not None else {}),
            **({"work_progress": dict(work_progress)} if work_progress else {}),
            **({"followup_queue": dict(followup_queue)} if followup_queue else {}),
            **({"cycle_timing": dict(cycle_timing)} if cycle_timing else {}),
            **({"failure_site": failure_site} if failure_site is not None else {}),
            **({"failure_detail": failure_detail} if failure_detail is not None else {}),
            "kind": "V3_PAPER_SINGLE_WRITER_HEARTBEAT_V1", "status": status,
            "cycle_status": cycle_status,
            "checked_at_utc": _originalhost_wall_clock_utc().isoformat(),
            "series_id": spec["series_id"], "release_repo_sha": spec["repo_sha"],
            "runtime_bundle_sha256": spec["bundle_sha256"],
            "strategy_sha256": spec["strategy_sha256"],
            "runtime_approval_sha256": approval_sha or observed_approval_sha, "pid": os.getpid(),
            "authority_verified": approval_sha is not None,
            "expires_at_utc": deadline.isoformat() if deadline else None,
            **({"runtime_scope": UNBOUNDED_SCOPE} if unbounded else {}),
            **({"position_parameter_status": parameter_selection["status"],
                "position_parameter_version": parameter_selection["version"],
                "position_parameter_update_sha256": parameter_selection["update_sha256"]}
               if parameter_selection is not None else {}),
            "paper_economics": dict(economics_status),
            "original_inventory_retention": {key: value for key, value in original_retention_status.items()
                                             if key != "next_due_monotonic"},
            "paper_only": True, "orders": False, "real_money_actions": False,
        }
        try:
            _replace_json(heartbeat, payload)
        except Exception as exc:
            if not unbounded or status in ("STOPPED_BY_OPERATOR", "HOLD", "EXPIRED"):
                raise
            # Status publication is not execution authority. Preserve the
            # supervisor's independent stale-heartbeat/recovery checks.
            note_maintenance("HEARTBEAT_PUBLICATION", _writer_exception_identity(exc)[0])

    def persist_readback_failure(exc, retry_at=None, *, terminal_detail=None, recovery_detail=None):
        # Bounded local evidence, never authority or an input to a later phase.
        try:
            terminal_pins = {}
            if terminal_detail is not None:
                # Read only the freshly written heartbeat of this lifetime-lock
                # owner. Bind evidence to its exact bytes, never to inferred health.
                with heartbeat.open("rb") as stream:
                    original = stream.read(65537)
                if not original or len(original) > 65536:
                    return
                terminal_pins = {
                    "terminal_heartbeat_sha256": hashlib.sha256(original).hexdigest(),
                    "release_repo_sha": spec["repo_sha"],
                    "strategy_sha256": spec["strategy_sha256"],
                    "paper_only": True, "orders": False, "real_money_actions": False,
                }
            _replace_json(state / "v3-paper-originalhost-readback-error.json", {
                **terminal_pins,
                "kind": "V3_ORIGINALHOST_LOCAL_ERROR_V2",
                "checked_at_utc": _originalhost_wall_clock_utc().isoformat(),
                "series_id": series_id, "runtime_bundle_sha256": spec["bundle_sha256"],
                "runtime_approval_sha256": approval_sha, "pid": os.getpid(),
                "phase": current_phase, "failure": (
                    terminal_detail if terminal_detail is not None else
                    recovery_detail if recovery_detail is not None else exc.detail),
                "native": (getattr(exc, "native_diagnostics", {})
                           if type(exc) is _OriginalhostReadbackHold else {}),
                "retry_at_utc": retry_at.isoformat() if retry_at is not None else None,
            })
        except Exception:
            pass  # Diagnostics must not turn a recoverable read failure terminal.

    def recovery_observation(exc, category):
        failure_class, site = _writer_exception_identity(exc)
        detail = _terminal_writer_failure_detail(exc, current_phase, site, failure_class)
        detail.pop("recovery_authorized", None)
        detail.update(kind="V3_WRITER_RECOVERY_OBSERVATION_V1", category=category,
                      automatic_replay=False, reconciliation_pending=True)
        return site, detail

    source_interest={}
    source_open_pairs=frozenset()

    def current_economic_context(pair):
        universe=asset_pairs_cache.get("universe") or ()
        source_interest[pair]=time.monotonic()
        if len(source_interest)>256:
            source_interest.pop(min(source_interest,key=source_interest.get),None)
        return economic_pair_context(source=state/"v2r4-ws-shadow-events",pair=pair,
            clock=_originalhost_wall_clock_utc,read_json=_bounded_release_json,
            cache=scanner_progress.setdefault("market_context_cache",{}),universe_size=len(universe))

    def refresh_requested_source_pairs(worker_cache, lane):
        from paper_evaluator.v3_paper_public_source_refresh_v1 import (
            refresh_derivative_batch, refresh_onchain_batch, source_pair_batch)
        now=time.monotonic()
        if lane=="prepare":
            held=source_open_pairs
            candidates={p for p,at in source_interest.copy().items() if now-at<=1800}
            shared=scanner_progress.setdefault("market_context_cache",{})
            candidates.update(shared.get("early_pending",{}).copy())
            universe={row["symbol"] for row in asset_pairs_cache.get("universe",())
                      if isinstance(row,dict) and isinstance(row.get("symbol"),str)}
            universe.update(shared.get("quotes",{}).copy())
            current=held|candidates|universe
            for key in ("pair_research","h10_read_status"):
                rows=shared.get(key,{})
                if any(p not in current for p in rows):
                    shared[key]={p:r for p,r in rows.items() if p in current}
            return {"held":frozenset(held),"candidates":frozenset(candidates),
                    "source_universe":tuple(sorted(current)),
                    "priority_pairs":frozenset(held|candidates)}
        held=worker_cache["held"]; candidates=worker_cache["candidates"]
        pairs=set(worker_cache["source_universe"])
        updates={}; statuses={}; clear=set()
        if lane=="derivatives":
            updates=refresh_derivative_batch(pairs,worker_cache)
            status=worker_cache.get("derivative_status")
        elif lane=="onchain":
            updates=refresh_onchain_batch(held,candidates,worker_cache,universe=pairs)
            status=worker_cache.get("onchain_status")
        elif lane=="h10_cloud":
            status=None
            attempts=worker_cache.setdefault("h10_attempts",{})
            for pair in source_pair_batch(held,candidates,attempts,now,
                    open_interval=300,candidate_interval=900):
                attempts[pair]=time.monotonic()
                try:
                    from paper_evaluator.v3_paper_h10_context_read_v1 import fetch_h10
                    result=fetch_h10(pair=pair,token=token)
                    row=result.get("sources",{}).get("smart_money_h10")
                    if isinstance(row,dict):
                        updates[pair]={"smart_money_h10":row}
                        outcome="VERIFIED_SOURCE_RETURNED"
                    else:
                        clear.add(pair);outcome="ACK_NO_QUALIFIED_SOURCE"
                except Exception:
                    outcome="OPTIONAL_SOURCE_READ_FAILED"
                statuses[pair]={"checked_at_utc":_originalhost_wall_clock_utc().isoformat(),"status":outcome}
            worker_cache["h10_attempts"]={p:at for p,at in attempts.items() if p in pairs}
        else: raise ValueError("invalid optional source lane")
        # Provider threads return immutable effects, never update writer/shared
        # dictionaries. One background coordinator serializes publication, so
        # independent results cannot overwrite each other's coin observations.
        def publish():
            shared=scanner_progress.setdefault("market_context_cache",{})
            if updates or clear:
                rows=dict(shared.get("pair_research",{}))
                for pair,values in updates.items():
                    rows[pair]={**rows.get(pair,{}),**values}
                for pair in clear:
                    if pair in rows:
                        rows[pair]={k:v for k,v in rows[pair].items() if k!="smart_money_h10"}
                shared["pair_research"]=rows
            if status is not None:
                key="derivatives_h2" if lane=="derivatives" else "onchain_h8"
                shared["pair_provider_status"]={**shared.get("pair_provider_status",{}),key:status}
            if statuses:
                old={**shared.get("h10_read_status",{}),**statuses}
                shared["h10_read_status"]=old
        return publish


    def run_phase(phase, candidate=None, preflight=None, readback=authorize, *, position_sweep=False,
                  wait_review_permitted=False, protection_recheck_only=False):
        nonlocal current_phase, parameter_selection, ack_progress, full_ack_batch
        current_phase = phase
        if deadline is not None:
            _check_runtime_deadline(deadline)

        def phase_readback():
            nonlocal parameter_selection
            report = readback()
            if unbounded and phase != "CLOUD_RECEIPT_ACK":
                parameter_selection = _runtime_position_parameter_selection(
                    report.get("position_parameter_channel"), spec=spec, params=params,
                    packet=packet, approval_sha=report["runtime_lease"]["approval_sha256"],
                    state=state, accept_pending=position_sweep,
                    now=_originalhost_wall_clock_utc())
                report = {**report, "position_parameter_selection": parameter_selection}
            return report

        started = time.monotonic()
        try:
            result = dispatch_from_original_windows_one_shot(
                originalhost_release_readback=phase_readback,
                release_root=Path(spec["release_root"]), release_packet=packet,
                original_cloud_relay_token=token, candidate=candidate,
                preflight=preflight, **{**params, "phase": phase,
                    **({"_cycle_originalhost": cycle_originalhost} if cycle_originalhost is not None else {}),
                    **({"position_sweep": True, "observe_position_quotes": unbounded} if position_sweep else {}),
                    **({"protection_recheck_only": True} if protection_recheck_only else {}),
                    **({"_wait_review_permitted":True} if wait_review_permitted else {}),
                    **({"economic_market_context":current_economic_context} if unbounded and
                        (phase=="FIRST_SCANNER_MODEL_P4" or position_sweep or wait_review_permitted) else {})})
        except Exception:
            if cycle_originalhost is not None:
                cycle_originalhost.invalidate()
            raise
        finally:
            label = "POSITION_RECHECK" if protection_recheck_only else "POSITION_SWEEP" if position_sweep else phase
            phase_seconds[label] = round(phase_seconds.get(label, 0) + time.monotonic() - started, 3)
        if phase == "CLOUD_RECEIPT_ACK":
            if not isinstance(result, dict):
                raise ValueError("Paper ACK result missing")
            count = result.get("count")
            status = result.get("status")
            if not (type(count) is int and (
                    status == "NO_UNSYNCED_V3_RECEIPTS" and count == 0
                    or status == "V3_RECEIPTS_CLOUD_ACK_VERIFIED" and 0 < count <= 30)):
                raise ValueError("Paper ACK outcome not verified")
            ack_progress += count
            full_ack_batch = count == 30
        record_work_progress(phase, result, position_sweep)
        return result

    def note_candidate_failure(code, exc):
        category, site = _writer_exception_identity(exc)
        note_maintenance(code, category)
        if site:
            maintenance_events[(code, category)]["failure_site"] = site

    def defer_candidate_error(exc, cid, retry, *, intake=False):
        if not unbounded or isinstance(exc, (PaperRuntimeLeaseExpired, CloudReleaseGuardError,
                _OriginalhostReadbackHold, TransientCloudReadUnavailable, TransientCloudReceiptAckUnavailable)):
            raise exc
        def read_original_inventory():
            started = time.monotonic()
            try:
                return position_inventory(params["journal"], series_id, params["ack_file"])
            finally:
                phase_seconds["ERROR_JOURNAL_RECONCILIATION"] = round(
                    phase_seconds.get("ERROR_JOURNAL_RECONCILIATION", 0) + time.monotonic() - started, 3)
        original = _reconcile_candidate_exception_inventory(
            read_original_inventory, lambda: run_phase("CLOUD_RECEIPT_ACK"), exc)
        now = time.monotonic()
        failures = min(retry.get(cid, (0, 0))[1]+1, 5)
        retry[cid] = (now + (min(120, 10 * 2**(failures-1)) if intake
                            else min(3600, 300 * 2**(failures-1))), failures)
        note_candidate_failure("SCANNER_CANDIDATE_DEFERRED" if intake else "FOLLOWUP_CANDIDATE_DEFERRED", exc)
        return original

    def publish_position_projection(sweep):
        try:
            return _publish_optional_position_report(state, sweep, _replace_json)
        except Exception as exc:
            note_maintenance("POSITION_REPORT_UNAVAILABLE", _writer_exception_identity(exc)[0])
            return False

    def dispatch_background(run_retention, run_economics=False, probe=False, *,
                            closed_cases=None, source_probe=None, hint_window=None,
                            retention_priority=False):
        nonlocal economics_worker, economics_due, economics_last_closed, last_h10_probe_window
        nonlocal worker_retention_priority, worker_runs_economics, worker_runs_retention, retention_requested
        sources = globals().get("_PAPER_ECONOMICS_SOURCES", {})
        if not unbounded or not sources or stop_requested():
            return
        now_monotonic = time.monotonic()
        if economics_worker is not None:
            if economics_worker.is_alive():
                if retention_priority and not worker_retention_priority:
                    retention_requested = True
                    original_retention_status["next_due_monotonic"] = now_monotonic
                return
            economics_worker = None
            if worker_runs_retention and original_retention_status.get("status") == "RUNNING":
                original_retention_status.update(status="UNAVAILABLE",failure_class="BACKGROUND_WORKER_EXITED",
                                                 next_due_monotonic=now_monotonic+300)
            if worker_runs_economics:
                if economics_status.get("status") == "RUNNING":
                    economics_status.update(status="UNAVAILABLE",failure_class="BACKGROUND_WORKER_EXITED")
                if (economics_status.get("status") == "DEFERRED"
                        or economics_status.get("retryable_io") is True
                        or economics_status.get("failure_class") in {
                            "_BackgroundResourceDeferred", "MemoryError", "BACKGROUND_WORKER_EXITED"}):
                    economics_due = min(economics_due, now_monotonic + 300)
        if retention_requested:
            run_retention, run_economics, probe, retention_priority = True, False, False, True
        if not (run_retention or run_economics or probe):
            return
        worker_retention_priority, worker_runs_economics, worker_runs_retention = retention_priority, run_economics, run_retention
        retention_requested = False
        if run_economics:
            economics_due = now_monotonic + 6*3600
            economics_last_closed = closed_cases
        if run_retention:
            original_retention_status.update(status="RUNNING",phase="PREPARATION",
                last_attempt_at_utc=_originalhost_wall_clock_utc().isoformat(),last_progress_at_utc=None,
                next_due_monotonic=now_monotonic+3600,failure_class=None,failure_site=None)
        try:
            from threading import Thread
            if run_economics:
                economics_status.update(status="RUNNING",phase="PREPARATION",
                    last_attempt_at_utc=_originalhost_wall_clock_utc().isoformat(),
                    last_progress_at_utc=None,failure_class=None,failure_site=None,retryable_io=False)
            identity = ({"repo_sha":spec["repo_sha"],"series_id":spec["series_id"],
                         "strategy_sha256":spec["strategy_sha256"],
                         "sampled_at_utc":economics_status["last_attempt_at_utc"],
                         "parameter_selection":parameter_selection} if run_economics else None)
            if probe:
                last_h10_probe_window = hint_window
            economics_worker = Thread(target=_paper_economics_aftercare,
                kwargs={"sources":sources,"spec":spec,"params":params,"state":state,
                        "runtime_identity":identity,"status":economics_status,
                        "run_retention":run_retention, "run_economics":run_economics,
                        "retention_status":original_retention_status,
                        "core_busy":lambda: not bulk_allowed and not journal_pressure,
                        "retention_priority":retention_priority,
                        "retention_requested":lambda: journal_pressure or retention_requested,
                        **({"source_probe":source_probe} if source_probe else {})},
                name="v3-paper-economics",daemon=True)
            economics_worker.start()
        except Exception as error:
            if run_economics:
                economics_status.update(status="UNAVAILABLE",failure_class=type(error).__name__)
                economics_due = now_monotonic + 300
            if run_retention:
                original_retention_status.update(status="UNAVAILABLE",failure_class=type(error).__name__,
                                                 next_due_monotonic=now_monotonic + 300)
            economics_worker = None

    def pressure_maintenance():
        # A metadata-only scan at most once per 30s. The same worker can
        # checkpoint before the first full reconstruction, never a new writer.
        nonlocal journal_pressure, next_pressure_check
        now_monotonic = time.monotonic()
        if now_monotonic >= next_pressure_check:
            next_pressure_check = now_monotonic + 30
            try:
                with os.scandir(params["journal"]) as entries:
                    count = sum(item.name.endswith(".json") for item in entries)
            except OSError:
                return
            previous = journal_pressure
            journal_pressure = count >= MAX_JOURNAL_FILES * 0.7
            if journal_pressure and not previous:
                original_retention_status["next_due_monotonic"] = min(
                    original_retention_status["next_due_monotonic"], now_monotonic)
        if journal_pressure and now_monotonic >= original_retention_status["next_due_monotonic"]:
            dispatch_background(True, retention_priority=True)

    # The fixed State lock excludes a second Task process for its whole
    # lifetime. Each phase additionally keeps its original journal lock and
    # re-reads the exact active Cloud successor inside that lock.
    with _one_canary_owner(state):
        writer_started_at = _originalhost_wall_clock_utc()
        # Only the lifetime-lock owner publishes. Before authority is verified
        # this is explicitly a restricted diagnostic, never an operating lease.
        if unbounded:
            try:
                approval_path = Path(args.approval_json)
                if approval_path.is_file() and 0 < approval_path.stat().st_size <= 65536:
                    observed_approval_sha = hashlib.sha256(approval_path.read_bytes()).hexdigest()
            except Exception:
                pass
        if unbounded:
            try:
                previous = _bounded_release_json(heartbeat)
                maintenance_events.update(_restore_maintenance_events(previous, series_id, spec["repo_sha"]))
            except Exception:
                pass  # Existing diagnostic data is not a startup dependency.
        bootstrap_attempt = 0
        while True:
            try:
                if unbounded:
                    publish("STARTING_UNVERIFIED", "CHECKING_BOOTSTRAP_AUTHORITY")
                authorize(bootstrap=True)
                break
            except Exception as exc:
                if not unbounded:
                    raise
                now = _originalhost_wall_clock_utc()
                retry_at = None
                if isinstance(exc, _OriginalhostReadbackHold):
                    retry_at = (_owner_http_retry_at(exc, now, bootstrap_attempt)
                                or _native_guard_retry_at(exc, now, bootstrap_attempt)
                                or unverified_read_retry_at(exc, now, bootstrap_attempt))
                elif not isinstance(exc, (PaperRuntimeLeaseExpired, CloudReleaseGuardError)):
                    # Unexpected technical exception: no effects; retry the
                    # entire original authenticated read, never cached authority.
                    retry_at = now + timedelta(seconds=(5, 15, 30, 60, 120)[bootstrap_attempt])
                if retry_at is None:
                    failure_class, site = _writer_exception_identity(exc)
                    terminal = (exc.detail if hasattr(exc, "detail") else
                                _terminal_writer_failure_detail(exc, current_phase, site, failure_class))
                    publish("HOLD", "HOLD_BOOTSTRAP_AUTHORITY", site, terminal)
                    persist_readback_failure(exc, terminal_detail=terminal)
                    raise
                site, detail = recovery_observation(exc, "BOOTSTRAP_AUTHORITY_UNAVAILABLE")
                try:
                    publish("STARTING_UNVERIFIED", "WAITING_FOR_BOOTSTRAP_AUTHORITY", site, detail,
                            retry_not_before=retry_at)
                    persist_readback_failure(exc, retry_at, recovery_detail=detail)
                except Exception:
                    pass  # Supervisor independently detects missing/stale evidence.
                while _originalhost_wall_clock_utc() < retry_at:
                    pause(retry_at)
                    if _originalhost_wall_clock_utc() < retry_at:
                        try:
                            publish("STARTING_UNVERIFIED", "WAITING_FOR_BOOTSTRAP_AUTHORITY", site, detail,
                            retry_not_before=retry_at)
                        except Exception:
                            pass
                bootstrap_attempt = min(bootstrap_attempt + 1, 4)
        # Only authenticated native repeated operation enables the catalog.
        # Offline fixtures without the signed economics source retain the
        # independent original-directory reader.
        if unbounded and globals().get("_PAPER_ECONOMICS_SOURCES"):
            # Capture catalog construction is optional and retried by the
            # existing economics worker, not a prerequisite for operation.
            # Mistral may be unavailable exactly when the writer restarts
            # after an interrupted retention. Never assume that all historical
            # originals are local; use the existing optional verifier to warm
            # the expected archive, while protecting locally retained positions.
            from paper_evaluator.v3_paper_minipc_closed_1m_capture_v1 import enable_original_capture_catalog
            enable_original_capture_catalog(params["capture_dir"])
            configure_original_inventory_archive(
                Path("D:/R7-Wirtschaft/R7-Originalbestand"), defer_cache_miss=True)
        publish("STARTING")
        public_source_stop = None
        # The authenticated lifetime owner starts one independent public-data
        # worker. No call, await, or cadence dependency in the trading loop.
        if unbounded and globals().get("_PAPER_ECONOMICS_SOURCES"):
            try:
                from threading import Event, Thread
                from paper_evaluator.v3_paper_public_source_refresh_v1 import run_refresh
                public_source_stop = Event()
                context_path = state.parent / "Research" / "V3Paper" / "context" / "latest-verified-sources.json"
                Thread(target=run_refresh,args=(context_path,public_source_stop,_background_windows_priority,refresh_requested_source_pairs),
                       name="v3-paper-public-sources",daemon=True).start()
            except Exception:
                pass  # Optional public source collection never holds trading.
        try:
            while True:
                _check_runtime_deadline(deadline)
                moment = _originalhost_wall_clock_utc()
                if owner_retry_at is not None:
                    # Refresh before the bounded wait and before a potentially slow
                    # readback. No phase or authority request during the backoff.
                    publish("DEGRADED_AUTHORITY_READ",
                            "STOP_PENDING_AUTHORITY_READ" if stop_requested() else owner_wait_cycle,
                            failure_detail=owner_wait_detail)
                    if moment < owner_retry_at:
                        pause(owner_retry_at)
                        continue
                owner_retry_at = None
                cycle_started = time.monotonic()
                ack_progress = 0
                full_ack_batch = False
                bulk_allowed = False
                cycle_originalhost = _CycleOriginalhostReadback() if unbounded else None
                phase_seconds = {}
                cycle_timing = {}
                try:
                    if aftercare_recheck_pending:
                        # No phase, candidate capture or journal operation before
                        # a new full signed readback with both aftercare roles fresh.
                        authorize()
                    # Protection inventory is independent of 6/24/72h finals.
                    # No trade write is made by this read-only lifetime-lock fold;
                    # the real sweep below still enters the original native and
                    # freshly authenticated Cloud/journal lock boundary.
                    current_phase = "JOURNAL_RECONCILIATION"
                    if unbounded:
                        pressure_maintenance()
                    inventory_started = time.monotonic()
                    inventory = position_inventory(params["journal"], series_id, params["ack_file"])
                    phase_seconds["INITIAL_POSITION_INVENTORY"] = round(time.monotonic() - inventory_started, 3)
                    # Reuse the authoritative journal fold even if optional
                    # position analysis is deferred or no scanner signals arrive.
                    if unbounded:
                        source_positions=inventory.get("positions")
                        source_open_pairs=frozenset(p["fill"]["pair"] for p in
                            (source_positions.values() if isinstance(source_positions,dict) else ())
                            if isinstance(p,dict) and isinstance(p.get("fill"),dict)
                            and isinstance(p["fill"].get("pair"),str)
                            and type(p.get("qty")) in (int,float) and p["qty"]>0)
                    seen = inventory["seen"]
                    protection_ok = True
                    intake_ok = True
                    sweep = None
                    position_report_ok = True
                    if (inventory["positions"] or inventory["conflicts"] or inventory["pending_trade_event_ids"]
                            or inventory["acked_without_local"] or packet.get("position_execution_contract") is not None
                            or packet.get("primary_decision_route")==FREE_RULE_ROUTE):
                        try:
                            sweep = run_phase("FOLLOWUP_6H24H72H", position_sweep=True)
                            protection_ok = sweep.get("position_checks_complete") is True
                            intake_ok = protection_ok and sweep.get("new_intake_allowed_before_recheck") is True
                        except (PaperRuntimeLeaseExpired, CloudReleaseGuardError, _OriginalhostReadbackHold,
                                TransientCloudReadUnavailable):
                            # A new authority read is necessary, never reuse a
                            # failed guard for an independent effect.
                            raise
                        except Exception as exc:
                            if not unbounded:
                                raise
                            # An interrupted position phase may already have
                            # durably published an original. Re-fold the exact
                            # ledger before ACK; no new entry or blind replay.
                            inventory = position_inventory(params["journal"], series_id, params["ack_file"])
                            if inventory["conflicts"] or inventory["acked_without_local"]:
                                raise
                            sweep = None
                            protection_ok = intake_ok = False
                            site, detail = recovery_observation(exc, "POSITION_SWEEP_UNCONFIRMED")
                            publish("DEGRADED_FOLLOWUP_SOURCE", "POSITION_SWEEP_UNCONFIRMED", site, detail)
                            persist_readback_failure(exc, recovery_detail=detail)
                        if sweep is not None:
                            # Projection errors are not an ACK veto. An invalid
                            # projection cannot certify fresh position checks.
                            position_report_ok = publish_position_projection(sweep)
                    # ACK AFTER protective decisions: a POST outage cannot
                    # erase a durable close or make the next cycle close twice.
                    # All existing authority and relay guards remain mandatory.
                    ack = run_phase("CLOUD_RECEIPT_ACK")
                    if unbounded and sweep is not None:
                        # Only changed journal/ACK originals need a new fold. A verified
                        # trade ACK releases admission now, not one full sweep later.
                        if (ack.get("count", 0) or sweep.get("new_receipts", 0)
                                or sweep.get("new_intake_requires_ack_recheck") is True):
                            inventory = position_inventory(params["journal"], series_id, params["ack_file"])
                            seen = inventory["seen"]
                        intake_ok = intake_after_ack(sweep, inventory)
                    if protection_ok:
                        work_progress["authorized_cycle_completed_at_utc"] = _originalhost_wall_clock_utc().isoformat()
                    sources = globals().get("_PAPER_ECONOMICS_SOURCES", {})
                    # A batch may leave backlog. Reconcile it on the next
                    # protected cycle, not by repeating authorization/ACK
                    # solely because research is pending. New journal writes
                    # below still require a subsequent ACK phase.
                    ack_required_after_phase = False
                    # An original-bound cooperative STOP has priority over all
                    # new optional journal work. Retain the request until the
                    # entire journal (not only trade receipts) is acknowledged.
                    if stop_requested():
                        stop_path = state / f"v3-paper-routine-stop-{os.getpid()}.json"
                        try:
                            matching = _routine_stop_request_matches(
                                _bounded_release_json(stop_path), pid=os.getpid(),
                                series_id=series_id, commit=spec["repo_sha"], approval_sha=approval_sha,
                                started=writer_started_at, now=_originalhost_wall_clock_utc())
                        except (OSError, ValueError, TypeError, KeyError, AttributeError):
                            matching = False
                        position_state = position_inventory(params["journal"], series_id, params["ack_file"])
                        if matching and not any(position_state[key] for key in
                                               ("conflicts", "pending_event_ids", "acked_without_local")):
                            publish("STOPPED_BY_OPERATOR", "ROUTINE_STOP_JOURNAL_ACK_DRAINED")
                            try:
                                stop_path.unlink()
                            except OSError:
                                pass  # The clean STOP heartbeat remains authoritative.
                            return
                        draining = (matching and ack_progress and position_state.get("pending_event_ids")
                                    and not position_state["conflicts"] and not position_state["acked_without_local"])
                        # A verified advancing STOP drain is expected, not a
                        # Cloud outage. Unknown protection remains restricted.
                        if draining:
                            publish("HEALTHY" if protection_ok else "DEGRADED_FOLLOWUP_SOURCE",
                                    "STOP_DRAINING_ACKS")
                        else:
                            publish("DEGRADED_CLOUD_ACK", "WAITING_TO_RECONCILE_PAPER_RECEIPTS")
                            pause()  # A genuinely stalled/unverified drain.
                        continue
                    new_pending = set()
                    now_monotonic = time.monotonic()
                    intake_retry = {cid: value for cid, value in intake_retry.items() if value[0] > now_monotonic}
                    # If the completed strategy/ACK cycle uses the quote
                    # window, do not restart all optional analysis merely to
                    # obtain fresh protection for current candidate work.
                    # At most one existing locked hard-stop recheck, no new
                    # exposure until its exact accounting/ACK gates pass.
                    intake_rechecked = False
                    recheckable_stale = (sweep is not None
                        and sweep.get("position_checks_at_decision_complete") is True
                        and sweep.get("strategy_authority_verified") is True
                        and not sweep_quotes_fresh(sweep, PUBLIC_READ_RESERVE_SECONDS))
                    if (unbounded and sweep is not None
                            and type(sweep.get("strategy_checks_complete")) is bool
                            and (recheckable_stale or (protection_ok and (intake_ok
                                 or sweep.get("intake_block_reason") == "POSITION_BUDGET_UNVERIFIED")))
                            and not any(inventory[k] for k in ("conflicts", "acked_without_local", "pending_trade_event_ids"))
                            and inventory.get("original_history_available", True) is True
                            and _original_scanner_ready(state)
                            and (not sweep_quotes_fresh(sweep, PUBLIC_READ_RESERVE_SECONDS)
                                 or sweep.get("intake_block_reason") == "POSITION_BUDGET_UNVERIFIED")
                            and not stop_requested()):
                        sweep = run_phase("FOLLOWUP_6H24H72H", position_sweep=True,
                                          protection_recheck_only=True)
                        position_report_ok = publish_position_projection(sweep) and position_report_ok
                        protection_ok = sweep.get("position_checks_complete") is True
                        if sweep.get("new_receipts", 0) or sweep.get("new_intake_requires_ack_recheck") is True:
                            run_phase("CLOUD_RECEIPT_ACK")
                            inventory = position_inventory(params["journal"], series_id, params["ack_file"])
                            seen = inventory["seen"]
                        intake_ok = protection_ok and intake_after_ack(sweep, inventory)
                        intake_rechecked = True
                    quotes_expired = protection_ok and not sweep_quotes_fresh(sweep)
                    protection_ok = protection_ok and not quotes_expired
                    intake_ok = intake_ok and protection_ok
                    cycle_status = ("POSITION_STRATEGY_EVIDENCE_PENDING"
                                    if cycle_timing.get("strategy_checks_complete") is False
                                    else "WAITING_FOR_FRESH_ELIGIBLE_SCANNER_INPUT")
                    legacy_scanner_ready = _original_legacy_scanner_ready(state)
                    scanner_ready = legacy_scanner_ready or _original_ticker_ready(state)
                    if legacy_scanner_ready and not (state / "v2r4-ws-shadow-events").is_dir() and _original_ticker_ready(state):
                        legacy_scanner_ready = False
                    progress_started = cycle_started
                    # A slow but genuinely completed protection/ACK phase may
                    # already have consumed the heartbeat window. Publish that
                    # verified progress before preparing signals; otherwise a
                    # consistently slow empty-position core could starve intake.
                    if unbounded and intake_ok and scanner_ready and not stop_requested():
                        ticker_reserve = PUBLIC_READ_RESERVE_SECONDS
                        if ((intake_rechecked or time.monotonic()-cycle_started + ticker_reserve >= 70)
                                and sweep_quotes_fresh(sweep, ticker_reserve)):
                            publish("HEALTHY", cycle_status)
                            progress_started = time.monotonic()

                    prepared = None
                    optional_deferred = False
                    position_restricted = not intake_ok
                    scanner_demand = False
                    scanner_queue_pending = False
                    scanner_dispatches = 0
                    critical_new = set()
                    next_preparation_state_check = 0.0
                    due_live_waits = (_due_live_rule_waits(inventory, checked, followup_retry,
                        _originalhost_wall_clock_utc(), time.monotonic()) if unbounded and intake_ok else set())
                    # One serial writer. Each next candidate requires the same
                    # fresh protection, exact ACK and original locked capital check.
                    # If the scanner repeatedly consumes the protection window,
                    # give a genuinely due followup the next fresh window. The
                    # subsequent cycle returns to scanner-first even on failure.
                    # No extra sweep, timer, source read or new writer is needed.
                    optional_reserve = PUBLIC_READ_RESERVE_SECONDS
                    followup_priority_turn = (unbounded and intake_ok and scanner_ready
                        and not stop_requested() and sweep_quotes_fresh(sweep, optional_reserve)
                        and _reserve_followup_turn(followup_missed_after_scanner,
                            followup_queue.get("horizon_backlog"), due_live_waits))
                    if followup_priority_turn:
                        cycle_status = "DUE_FOLLOWUP_PRIORITY_TURN"
                    while not followup_priority_turn:
                        prepared = None
                        scan = None
                        intake_started = time.monotonic()
                        # Admission reserve for a single public read, not a phase deadline.
                        # Preparation also checks each actual request (including the longer ticker).
                        def before_preparation_work(reserve=0):
                            nonlocal next_preparation_state_check
                            moment = time.monotonic()
                            if unbounded and moment-progress_started + reserve >= 70:
                                raise _PositionPriorityDeferred()
                            # Cheap clock checks for every directory entry; actual
                            # STOP/position freshness reads at short intervals and
                            # unconditionally before each public request.
                            if reserve or moment >= next_preparation_state_check:
                                next_preparation_state_check = moment + 0.25
                                if stop_requested() or not sweep_quotes_fresh(sweep, reserve):
                                    raise _PositionPriorityDeferred()

                        def before_public_read(seconds):
                            before_preparation_work(seconds)
                        if not intake_ok:
                            cycle_status = ("POSITION_QUOTES_STALE_RECHECK_REQUIRED" if quotes_expired
                                            else "POSITION_PROTECTION_NOT_COMPLETE_INTAKE_HELD" if not protection_ok
                                            else (sweep or {}).get("intake_block_reason") or "POSITION_INTAKE_HELD_BUDGET_STRATEGY_OR_ACK")
                        elif not scanner_ready:
                            cycle_status = "HOLD_ORIGINAL_SCANNER_HEARTBEAT"
                        elif max_candidates is not None and len(seen) >= max_candidates:
                            cycle_status = "SIGNED_CANDIDATE_LIMIT_FOLLOWUP_ONLY"
                        elif not sweep_quotes_fresh(sweep, optional_reserve):
                            scanner_queue_pending = True
                            optional_deferred = True
                            cycle_status = "POSITION_PRIORITY_CANDIDATE_DEFERRED"
                        else:
                            moment = scanner_clock()
                            if next_retry is None or moment >= next_retry:
                                attempted.clear()
                                attempted.update(intake_retry)
                                next_retry = moment + timedelta(seconds=30)
                            try:
                                attempts_before = len(attempted)
                                prepared = prepare_next_scanner_input(
                                    source=state / "v2r4-ws-shadow-events", series_id=series_id,
                                    series_started=series_started, seen=seen, attempted=attempted,
                                    clock=scanner_clock, read_json=_bounded_release_json,
                                    before_public_read=before_public_read,
                                    asset_pairs_cache=asset_pairs_cache,
                                    scan_progress=scanner_progress,
                                    before_work=before_preparation_work,
                                    allow_legacy=legacy_scanner_ready,
                                    on_candidate_error=lambda cid, exc: note_candidate_failure(
                                        "SCANNER_CANDIDATE_DEFERRED", exc))
                                scanner_demand = scanner_demand or len(attempted) > attempts_before or prepared is not None
                                scanner_queue_pending = prepared is not None
                            except _PositionPriorityDeferred:
                                # No admitted original: the next fresh protection
                                # window may continue without a synthetic retry delay.
                                scanner_demand = scanner_queue_pending = True
                                optional_deferred = True
                                cycle_status = "POSITION_PRIORITY_CANDIDATE_DEFERRED"
                            except PaperRuntimeLeaseExpired:
                                raise
                            except Exception:
                                cycle_status = "HOLD_ORIGINAL_SCANNER_INPUT"
                                scanner_ready = False

                        if prepared is not None and not sweep_quotes_fresh(sweep, optional_reserve):
                            # No phase was dispatched. The existing attempted/retry
                            # window controls a later retry; never mark it seen/expired.
                            attempted.discard(prepared[0]["candidate_id"])
                            prepared = None
                            optional_deferred = True
                            cycle_status = "POSITION_PRIORITY_CANDIDATE_DEFERRED"
                        if prepared is not None and stop_requested():
                            prepared = None
                            optional_deferred = True
                            cycle_status = "STOP_PENDING"
                        if prepared is not None:
                            # Capturing an original candidate does not write a trade.
                            # Reject an inconsistent or unavailable candidate locally.
                            try:
                                candidate, preflight = prepared
                                cid = candidate["candidate_id"]
                                if cid in seen:
                                    # A stale/prepared duplicate is never dispatched again.
                                    prepared = None
                                    break
                                path = _scanner_candidate_capture(capture_dir, series_id, cid)
                                _check_runtime_deadline(deadline)
                                if path.exists():
                                    if _bounded_release_json(path) != candidate:
                                        raise ValueError("immutable Paper scanner capture identity drift")
                                else:
                                    _replace_json(path, candidate)
                            except PaperRuntimeLeaseExpired:
                                raise
                            except Exception as exc:
                                prepared = None
                                if unbounded:
                                    note_candidate_failure("SCANNER_CANDIDATE_DEFERRED", exc)
                                    cycle_status = "SCANNER_CANDIDATE_DEFERRED"
                                    continue
                                else:
                                    scanner_ready = False
                                    cycle_status = "HOLD_ORIGINAL_SCANNER_CAPTURE"
                        if prepared is not None and not stop_requested():
                            try:
                                if unbounded:
                                    try:
                                        stamp = datetime.fromisoformat(candidate["event_time_utc"].replace("Z", "+00:00"))
                                        cycle_timing["scanner_source_age_seconds"] = round(
                                            (_originalhost_wall_clock_utc() - stamp).total_seconds(), 3)
                                    except (KeyError, ValueError, TypeError, AttributeError):
                                        pass
                                scanner_dispatches += 1
                                scan = run_phase("FIRST_SCANNER_MODEL_P4", candidate, preflight)
                                if not isinstance(scan, dict):
                                    raise ValueError("unverified scanner result")
                            except Exception as exc:
                                inventory = defer_candidate_error(exc, cid, intake_retry, intake=True)
                                # Re-sweep next cycle before further candidate effects.
                                prepared = None
                                optional_deferred = True
                                cycle_status = "SCANNER_CANDIDATE_DEFERRED"
                                scan = None
                            ack_required_after_phase = scan is not None
                            if scan is None:
                                pass  # ACK was already reconciled; no replay.
                            elif scan.get("status") == "FIRST_SCANNER_POSITION_BUDGET_HOLD":
                                cycle_status = "POSITION_BUDGET_HOLD"
                                position_restricted = True
                                ack_required_after_phase = False  # locked guard returned before journal mutation
                            elif scan.get("status") == "FIRST_SCANNER_ALREADY_JOURNALED_NO_RULE_REPLAY" and unbounded:
                                cycle_status = "SCANNER_ALREADY_JOURNALED_NO_REPLAY"
                                ack_required_after_phase = False  # explicit locked original, no new effect
                            elif _scanner_expiry_is_durable(scan, candidate, series_id, params["journal"]):
                                # The original is durably seen and expired: never
                                # replay it, never invent a P4 decision or trade.
                                # The existing ACK/followup path and next sweep remain active.
                                cycle_status = "SCANNER_ORIGINAL_EXPIRED_NO_REPLAY"
                            elif scan.get("status") == "FIRST_SCANNER_RULE_OR_SOURCE_INCOMPLETE_HOLD":
                                disposition = _scanner_no_entry_disposition(
                                    scan, candidate, series_id, params["journal"])
                                if disposition is None:
                                    raise ValueError("V3 Paper Scanner phase requires reconciliation")
                                cycle_status = disposition
                                if disposition in {"SCANNER_CANDIDATE_DATA_UNAVAILABLE_NO_REPLAY",
                                                   "SCANNER_CANDIDATE_TRANSPORT_UNAVAILABLE_NO_REPLAY"}:
                                    if unbounded:
                                        note_maintenance(disposition, "CANDIDATE_ONLY")
                                    else:
                                        scanner_ready = False
                            else:
                                if scan.get("status") != "FIRST_SCANNER_FREE_RULE_P4_DURABLE_WAIT_FOR_FOLLOWUP":
                                    raise ValueError("V3 Paper Scanner phase requires reconciliation")
                                new_pending.add(cid)
                                if scan.get("p4_decision") == "WAIT":
                                    critical_new.add(cid)
                                cycle_status = "SCANNER_FREE_RULE_P4_COMPLETE"
                                if scan.get("paper_entry_receipt_verified_local") is True:
                                    # Immediately protect the new fill (and recheck existing
                                    # positions) before optional followup or another intake.
                                    sweep = run_phase("FOLLOWUP_6H24H72H", position_sweep=True)
                                    position_report_ok = publish_position_projection(sweep)
                                    protection_ok = sweep.get("position_checks_complete") is True
                                    if not protection_ok:
                                        position_restricted = True
                                        cycle_status = "NEW_FILL_PROTECTION_INCOMPLETE"
                                    run_phase("CLOUD_RECEIPT_ACK")
                                    ack_required_after_phase = False
                                    if unbounded:
                                        inventory = position_inventory(params["journal"], series_id, params["ack_file"])
                                        seen = inventory["seen"]
                                        intake_ok = protection_ok and intake_after_ack(sweep, inventory)
                                        position_restricted = not intake_ok
                                        if position_restricted:
                                            cycle_status = (sweep.get("intake_block_reason")
                                                            or "NEW_FILL_PROTECTION_INCOMPLETE")

                        if (not unbounded or scan is None or not scanner_ready
                                or position_restricted or optional_deferred or not protection_ok
                                or not intake_ok or stop_requested()
                                or sweep is None):
                            break
                        # A returned durable decision (including a candidate-only
                        # disposition) can be followed by another serial decision.
                        # Unknown effects still take the reconciliation path above.
                        no_buy = (scan.get("status") == "FIRST_SCANNER_FREE_RULE_P4_DURABLE_WAIT_FOR_FOLLOWUP"
                                  and scan.get("paper_entry_status") == "NO_BUY_NO_PAPER_FILL_AS_EXPECTED"
                                  and scan.get("paper_entry_receipt_verified_local") is False
                                  and scan.get("p4_decision") in ("REJECT", "UNKNOWN", "WAIT"))
                        protected_fill = (scan.get("status") == "FIRST_SCANNER_FREE_RULE_P4_DURABLE_WAIT_FOR_FOLLOWUP"
                                          and scan.get("paper_entry_receipt_verified_local") is True)
                        candidate_final = cycle_status in ("SCANNER_ORIGINAL_EXPIRED_NO_REPLAY",
                            "SCANNER_INELIGIBLE_NO_REPLAY", "SCANNER_ALREADY_JOURNALED_NO_REPLAY",
                            "SCANNER_CANDIDATE_DATA_UNAVAILABLE_NO_REPLAY",
                            "SCANNER_CANDIDATE_TRANSPORT_UNAVAILABLE_NO_REPLAY")
                        if not (no_buy or protected_fill or candidate_final):
                            break
                        # Do not let a burst of scanner signals consume the
                        # entire protection window before a live WAIT gets a turn.
                        if (due_live_waits or critical_new or _due_live_rule_waits(
                                inventory, checked, followup_retry, _originalhost_wall_clock_utc(), time.monotonic())):
                            break
                        # Preserve the progress/heartbeat window, but no fixed
                        # one-candidate/open-position prohibition. Quote freshness
                        # and each phase's existing guards remain the hard bounds.
                        if time.monotonic()-progress_started + max(10, time.monotonic()-intake_started) >= 70:
                            break
                        if ack_required_after_phase:
                            run_phase("CLOUD_RECEIPT_ACK")
                            ack_required_after_phase = False
                        seen.add(cid)
                        if (stop_requested() or not _original_scanner_ready(state)
                                or not sweep_quotes_fresh(sweep, PUBLIC_READ_RESERVE_SECONDS)):
                            break
                    # Follow-up selection is read-only research. Its failure
                    # cannot delay the protection sweep, ACK or current scanner intake.
                    followup_selection_started = time.monotonic()
                    followup_selection_failed = False
                    followup_admitted = (protection_ok and not optional_deferred
                        and not stop_requested() and sweep_quotes_fresh(sweep, optional_reserve))
                    pending = set()
                    if not followup_admitted:
                        # Keep a visible deferral when the scanner found no
                        # candidate but used the remaining quote reserve.
                        # Do not overwrite an earlier scanner or protection hold.
                        if (protection_ok and scanner_ready and not position_restricted
                                and not optional_deferred and not stop_requested()
                                and inventory.get("research_pending")):
                            cycle_status = "POSITION_PRIORITY_FOLLOWUP_DEFERRED"
                        followup_queue.update(status="PROTECTION_PRIORITY_DEFERRED",
                                              sampled_at_utc=_originalhost_wall_clock_utc().isoformat(),
                                              active_candidates=None, eligible_candidates=None)
                        optional_deferred = True
                    try:
                        if followup_admitted:
                            pending = active_followup_candidates(
                                inventory, series_id, params["model_reservations"],
                                _originalhost_wall_clock_utc().isoformat())
                            followup_queue.update(status="SELECTED", sampled_at_utc=_originalhost_wall_clock_utc().isoformat(),
                                                  research_pending_candidates=len(inventory["research_pending"]),
                                                  active_candidates=len(pending))
                    except Exception as exc:
                        pending = set()
                        followup_queue.update(status="SELECTION_UNAVAILABLE", sampled_at_utc=_originalhost_wall_clock_utc().isoformat(),
                                              research_pending_candidates=None,active_candidates=None)
                        note_maintenance("FOLLOWUP_SELECTION_UNAVAILABLE",_writer_exception_identity(exc)[0])
                        followup_selection_failed = True
                    if followup_admitted and not followup_selection_failed:
                        pending.update(new_pending)
                        followup_retry = {cid: value for cid, value in followup_retry.items() if cid in pending}
                        if followup_resume not in pending:followup_resume = None
                    # Bound work to one follow-up per cycle, rotating even across
                    # WAIT candidates. The captured original survives task restart.
                    # A slow scanner or ACK must not start more optional work
                    # after the existing position quote-freshness ceiling.
                    # Preserve the first actual intake restriction before optional
                    # follow-up progress replaces the cycle's display status.
                    expected_capital_limit = (position_restricted and protection_ok
                                              and cycle_status == "POSITION_CAPITAL_EXHAUSTED")
                    first_cycle_failure = cycle_status if not scanner_ready or (position_restricted and not expected_capital_limit) else None
                    if pending and protection_ok and not optional_deferred and not sweep_quotes_fresh(sweep, optional_reserve):
                        optional_deferred = True
                        if scanner_ready and not position_restricted:
                            cycle_status = "POSITION_PRIORITY_FOLLOWUP_DEFERRED"
                    eligible_pending = {cid for cid in pending if followup_retry.get(cid, (0, 0))[0] <= time.monotonic()}
                    followup_queue["eligible_candidates"] = len(eligible_pending) if followup_admitted and not followup_selection_failed else None
                    followup_now = _originalhost_wall_clock_utc()
                    due_purchases = due_purchase_followups(inventory, eligible_pending, followup_now)
                    # Reserve eligible mature virtual research in the same
                    # existing follow-up rotation. A continuous candidate
                    # queue or live WAIT stream must not censor all learning.
                    from paper_evaluator.v3_paper_position_protection_v1 import preserve_economic_6h_sample
                    due_research=set()
                    for research_id in eligible_pending-due_purchases:
                        rrows=inventory.get("by",{}).get(research_id,())
                        if not preserve_economic_6h_sample(rrows,followup_now):
                            continue
                        origin=next((r for r in rrows if r["phase"] in ("SCANNER_CAPTURE","P1_CHILD_ENROLLMENT")),None)
                        if origin is None: continue
                        base=utc(origin["event_time_utc"])
                        base=base.replace(second=0,microsecond=0)+(timedelta(minutes=1) if base.second or base.microsecond else timedelta())
                        finals={r["phase"] for r in rrows if r["result"] in ("MATURE_COMPLETE","CENSORED")}
                        if any(f"FOLLOWUP_{h}H" not in finals and followup_now>=base+timedelta(hours=h) for h in (6,24,72)):
                            due_research.add(research_id)
                    live_waits=set()
                    due_live=set()
                    scanner_contended = scanner_queue_pending or followup_priority_turn
                    if followup_admitted and unbounded and (scanner_contended or not position_restricted):
                        # One existing in-memory selection pass. Keep live
                        # WAIT/P1 and purchased followups ahead of bulk history.
                        from paper_evaluator.v3_extended_reentry_review_v1 import MAX_ORIGINAL_TO_LATER_REVIEW_SECONDS
                        from paper_evaluator.v3_paper_wait_observer_v1 import _wait_setup
                        critical = due_purchases | critical_new
                        if not position_restricted:
                            live_waits=eligible_pending & critical_new
                        for pending_id in eligible_pending:
                            rows = inventory.get("by", {}).get(pending_id, ())
                            watch_pending=(any(r["phase"]=="P4_VALIDATION" and r["result"]=="WAIT" for r in rows)
                                           and not any(r["phase"]=="WAIT_EXPIRY" for r in rows))
                            if watch_pending and not position_restricted and pending_id not in live_waits:
                                try:
                                    _,p4,_,ttl,at=_wait_setup(rows)
                                    if (p4["data"].get("rule_based_primary") is True
                                            and at<=followup_now<at+timedelta(minutes=ttl)):
                                        live_waits.add(pending_id)
                                except (ValueError,TypeError,KeyError):
                                    pass  # Existing followup handles malformed originals.
                            if scanner_contended and (
                                    any(r["phase"]=="PAPER_FILL" for r in rows) or watch_pending
                                    or any(r["phase"]=="MODEL_RESPONSE" and r["result"]=="PASS"
                                           and r["data"].get("raw_setup_lane")=="EXTENDED"
                                           and 0 <= (followup_now-utc(r["event_time_utc"])).total_seconds()
                                           <= MAX_ORIGINAL_TO_LATER_REVIEW_SECONDS for r in rows)):
                                critical.add(pending_id)
                        if scanner_contended:
                            eligible_pending &= critical | due_research
                        if live_waits:
                            eligible_pending &= live_waits | due_purchases | due_research
                            due_live = eligible_pending & live_waits & _due_live_rule_waits(
                                inventory, checked, followup_retry, followup_now, time.monotonic())
                            if due_live:
                                # Preserve existing fair purchased-followup rotation;
                                # neither actual purchases nor live WAIT monopolize it.
                                eligible_pending = due_live | (eligible_pending & (due_purchases | due_research))
                    phase_seconds["FOLLOWUP_SELECTION"] = round(time.monotonic() - followup_selection_started, 3)
                    followup_dispatched = bool(eligible_pending and protection_ok and not optional_deferred
                                               and not stop_requested() and sweep_quotes_fresh(sweep, optional_reserve))
                    if followup_dispatched:
                        # Alternate a bounded saved-prefix continuation with normal
                        # rotation. A slow candidate cannot monopolize followup.
                        cid, followup_resume_turn, priority_followup_streak = _select_followup_candidate(
                            eligible_pending, due_purchases | due_live, checked, followup_resume,
                            followup_resume_turn, priority_followup_streak, due_research=due_research)
                        try:
                            path = _scanner_candidate_capture(capture_dir, series_id, cid)
                            candidate = _bounded_release_json(path)
                            if candidate.get("candidate_id") != cid:
                                raise ValueError("V3 Paper follow-up original identity mismatch")
                        except Exception as exc:
                            failures = min(followup_retry.get(cid, (0, 0))[1]+1, 5)
                            followup_retry[cid] = (time.monotonic()+min(3600,300*2**(failures-1)), failures)
                            note_maintenance("FOLLOWUP_SELECTION_UNAVAILABLE", _writer_exception_identity(exc)[0])
                            candidate = None
                            followup_selection_failed = True
                        if candidate is None:
                            followup_dispatched = False
                    if followup_dispatched and (stop_requested() or not sweep_quotes_fresh(sweep, optional_reserve)):
                        followup_dispatched = False
                        optional_deferred = True
                    if followup_dispatched:
                        checked[cid] = time.monotonic()
                        try:
                            followup = run_phase("FOLLOWUP_6H24H72H", candidate,
                                                 wait_review_permitted=cid in live_waits and not position_restricted)
                            if not isinstance(followup, dict) or not isinstance(followup.get("status"), str):
                                raise ValueError("unverified followup result")
                        except Exception as exc:
                            inventory = defer_candidate_error(exc, cid, followup_retry)
                            followup_selection_failed = True
                            first_cycle_failure = first_cycle_failure or "FOLLOWUP_CANDIDATE_DEFERRED"
                            followup = None
                            ack_required_after_phase = False
                        else:
                            if followup.get("paper_entry_receipt_verified_local") is True:
                                sweep = run_phase("FOLLOWUP_6H24H72H", position_sweep=True)
                                position_report_ok = publish_position_projection(sweep)
                                protection_ok = sweep.get("position_checks_complete") is True
                                if not protection_ok:
                                    position_restricted = True
                                    first_cycle_failure = "NEW_FILL_PROTECTION_INCOMPLETE"
                                run_phase("CLOUD_RECEIPT_ACK")
                                # The sweep and ACK already consumed the new fill.
                                ack_required_after_phase=False
                                followup = {**followup, "new_receipts_observed":False}
                            if followup.get("capture_resume_pending") is True:
                                if followup_resume is None:followup_resume = cid
                                followup_retry.pop(cid, None)
                            elif followup["status"] in ("FOLLOWUP_PUBLIC_OHLC_TEMPORARILY_UNAVAILABLE", "FOLLOWUP_RECENT_CAPTURE_CAPACITY_DEFERRED"):
                                failures = min(followup_retry.get(cid, (0, 0))[1]+1, 5)
                                followup_retry[cid] = (time.monotonic()+min(900,60*2**(failures-1)), failures)
                                if followup_resume == cid:followup_resume = None
                            else:
                                followup_retry.pop(cid, None)
                                if followup_resume == cid:followup_resume = None
                            if followup.get("source_capture") == "FOLLOWUP_FUTURE_CAPTURE_DEFERRED":
                                note_maintenance("FOLLOWUP_FUTURE_CAPTURE_DEFERRED",
                                                 followup.get("source_capture_failure_class", "UNKNOWN"))
                            completed_horizons = sum(value == "IMMUTABLE_NEW_RECEIPT" for value in (followup.get("horizons") or {}).values())
                            if completed_horizons:
                                followup_queue["new_local_final_horizons"] = followup_queue.get("new_local_final_horizons",0)+completed_horizons
                                followup_queue["last_local_final_at_utc"] = _originalhost_wall_clock_utc().isoformat()
                            ack_required_after_phase = (ack_required_after_phase or
                                                        followup.get("new_receipts_observed") is not False)
                        status = str(followup.get("status", "")) if followup is not None else "FOLLOWUP_CANDIDATE_DEFERRED"
                        deferred = status == (
                            "NONCANARY_FOLLOWUP_HOLD_MODEL_NOT_FINAL_NO_AUTOMATIC_SPEND_OR_FOLLOWUP"
                        )
                        if (status.startswith("NONCANARY_FOLLOWUP_HOLD_") and not deferred
                                and status != "NONCANARY_FOLLOWUP_HOLD_ALL_FOLLOWUPS_FINAL_NO_NEW_SOURCE"):
                            raise ValueError("V3 Paper followup requires reconciliation")
                        # Rotate past an unfinished candidate without replaying its
                        # model or changing its immutable journal.
                        checked[cid] = time.monotonic()
                        if status in ("FOLLOWUP_PUBLIC_OHLC_TEMPORARILY_UNAVAILABLE", "FOLLOWUP_RECENT_CAPTURE_CAPACITY_DEFERRED"):
                            first_cycle_failure = first_cycle_failure or status
                            cycle_status = status
                        elif deferred:
                            cycle_status = "FOLLOWUP_DEFERRED_MODEL_NOT_FINAL"
                        elif followup is not None and prepared is None and scanner_ready and not position_restricted:
                            cycle_status = "FOLLOWUP_CYCLE_COMPLETE"
                    # Remember only actual contention, before a final hard
                    # recheck can make an already missed window look fresh.
                    followup_missed_after_scanner = _followup_missed_after_scanner(
                        followup_priority_turn, scanner_demand or scanner_queue_pending or scanner_dispatches,
                        optional_deferred or not sweep_quotes_fresh(sweep, optional_reserve),
                        followup_dispatched)
                    # Only a phase that could have written after the last
                    # ACK warrants a second authorization/ACK round.
                    if ack_required_after_phase:
                        run_phase("CLOUD_RECEIPT_ACK")
                    _check_runtime_deadline(deadline)
                    # A returned sweep may have expired during an original
                    # candidate or its required ACK. Reuse the same signed hard
                    # protection recheck once, not the full strategic sweep.
                    if (unbounded and protection_ok and sweep is not None
                            and sweep.get("position_checks_at_decision_complete") is True
                            and sweep.get("strategy_authority_verified") is True
                            and not sweep_quotes_fresh(sweep) and not stop_requested()):
                        sweep = run_phase("FOLLOWUP_6H24H72H", position_sweep=True,
                                          protection_recheck_only=True)
                        position_report_ok = publish_position_projection(sweep) and position_report_ok
                        protection_ok = sweep.get("position_checks_complete") is True
                        if sweep.get("new_receipts", 0) or sweep.get("new_intake_requires_ack_recheck") is True:
                            run_phase("CLOUD_RECEIPT_ACK")
                            inventory = position_inventory(params["journal"], series_id, params["ack_file"])
                            seen = inventory["seen"]
                        if not protection_ok:
                            position_restricted = True
                            expected_capital_limit = False
                            first_cycle_failure = first_cycle_failure or "POSITION_PROTECTION_NOT_COMPLETE_INTAKE_HELD"
                            cycle_status = "POSITION_PROTECTION_NOT_COMPLETE_INTAKE_HELD"
                    # Launch existing optional background work only after core work and ACK.
                    now_monotonic = time.monotonic()
                    retention_due = (unbounded and bool(sources)
                        and now_monotonic >= original_retention_status["next_due_monotonic"])
                    urgent_retention = False
                    if retention_due and scanner_queue_pending:
                        try:
                            import shutil
                            urgent_retention = shutil.disk_usage(params["capture_dir"]).free < 10*1024**3
                        except OSError:
                            pass
                    core_safe = (protection_ok and scanner_ready and not stop_requested()
                                 and sweep_quotes_fresh(sweep))
                    # Existing background checkpoints already yield on core
                    # demand. A continuously nonempty scanner queue must not
                    # prevent the existing low-priority worker from starting.
                    bulk_allowed = core_safe and (not scanner_contended or urgent_retention)
                    # The verified historical inventory is operationally needed,
                    # unlike optional replay. Its existing warmup may unblock core
                    # accounting even when optional bulk work has to wait.
                    run_retention = retention_due and (journal_pressure or core_safe or
                        inventory.get("original_history_available", True) is False)
                    run_economics = (unbounded and bool(sources) and not journal_pressure and core_safe
                        and now_monotonic >= economics_due)
                    closed_cases = frozenset(inventory.get("closed", ())) if run_economics else None
                    dispatch_background(run_retention, run_economics, False,
                                        closed_cases=closed_cases if run_economics else None,
                                        retention_priority=journal_pressure)
                    # Classify freshness once after the last possible work/ACK,
                    # including cycles without a pending follow-up. Admission checks
                    # above never authorize work with expired quotes.
                    if protection_ok and not sweep_quotes_fresh(sweep):
                        quotes_expired = True
                        protection_ok = False
                        position_restricted = True
                        expected_capital_limit = False
                        cycle_status = "POSITION_QUOTES_STALE_RECHECK_REQUIRED"
                        first_cycle_failure = first_cycle_failure or cycle_status
                    if not position_report_ok or followup_selection_failed:
                        first_cycle_failure = first_cycle_failure or (
                            "POSITION_REPORT_UNAVAILABLE" if not position_report_ok
                            else "FOLLOWUP_SELECTION_UNAVAILABLE")
                        if protection_ok and not position_restricted:
                            cycle_status = first_cycle_failure
                    if protection_ok:
                        work_progress["authorized_cycle_completed_at_utc"] = _originalhost_wall_clock_utc().isoformat()
                    if cycle_originalhost is not None:
                        cycle_timing.update(
                            seconds=round(time.monotonic() - cycle_started, 3),
                            scanner_dispatches=scanner_dispatches, scanner_demand=scanner_demand,
                            scanner_queue_pending=scanner_queue_pending,
                            followup_priority_turn=followup_priority_turn,
                            followup_dispatched=followup_dispatched,
                            phase_seconds=dict(phase_seconds),
                            native_host_reads=cycle_originalhost.native_reads,
                            authenticated_host_reads=cycle_originalhost.authority_reads)
                    # Keep the existing operating levels: a position/followup
                    # restriction is not evidence of a broken scanner.
                    publish("DEGRADED_FOLLOWUP_SOURCE" if (position_restricted and not expected_capital_limit) else
                            "HEALTHY" if scanner_ready else "DEGRADED_SCANNER_INPUT", cycle_status,
                            failure_detail={"kind": "V3_CYCLE_RESTRICTION_V1",
                                            "reported_code": first_cycle_failure or cycle_status}
                            if first_cycle_failure is not None or not scanner_ready or (position_restricted and not expected_capital_limit) else None)
                    # Only a successfully completed, freshly authorized cycle
                    # resets the consecutive temporary-failure backoff.
                    owner_retry_attempt = 0
                    readback_timeout_attempt = 0
                    native_guard_retry_attempt = 0
                    aftercare_retry_attempt = 0
                    reconcile_attempt = 0
                    aftercare_recheck_pending = False
                    owner_wait_detail = None
                    # A long cycle has already consumed the ordinary 30s
                    # pacing interval. Do not add another idle wait when
                    # protection is due; every new sweep is reauthorized.
                    if unbounded and (stop_requested() or (ack_progress and
                            (full_ack_batch or inventory.get("pending_event_ids")))):
                        continue
                    if sweep is not None and any(r.get("remaining_qty", 0) > 0 for r in sweep.get("positions", [])):
                        # The 30s period is measured from cycle start, not
                        # added after a slow protection/ACK cycle.
                        remaining = max(0, (10 if scanner_demand or scanner_dispatches else 30) - (time.monotonic() - cycle_started))
                        if remaining:
                            pause(_originalhost_wall_clock_utc() + timedelta(seconds=remaining), interruptible=True)
                        continue
                    if unbounded:
                        # Keep idle pacing, but do not add a 30s sleep after
                        # useful intake work or a slow already completed cycle.
                        period = 10 if scanner_demand or scanner_dispatches or followup_dispatched else 30
                        remaining = max(0, period - (time.monotonic() - cycle_started))
                        if remaining:
                            pause(_originalhost_wall_clock_utc() + timedelta(seconds=remaining), interruptible=True)
                        continue
                    if (quotes_expired or optional_deferred) and time.monotonic() - cycle_started >= 30:
                        continue
                except TransientCloudReadUnavailable as exc:
                    _check_runtime_deadline(deadline)
                    if isinstance(exc, CloudReleaseClockDeferred):
                        publish("DEGRADED_CLOUD_READ", "WAITING_FOR_FRESH_ACTIVE_PAPER_SERIES",
                                failure_detail=exc.detail, retry_not_before=_originalhost_wall_clock_utc() + timedelta(seconds=30))
                    else:
                        transport = cloud_transport_exception_detail(exc)
                        publish("DEGRADED_CLOUD_READ", "WAITING_FOR_FRESH_ACTIVE_PAPER_SERIES",
                                failure_detail=({"transport_exception": transport}
                                                if transport is not None else None),
                                retry_not_before=_originalhost_wall_clock_utc() + timedelta(seconds=30))
                except TransientCloudReceiptAckUnavailable as exc:
                    _check_runtime_deadline(deadline)
                    original = exc.__cause__ or exc
                    site, detail = recovery_observation(original, "ACK_OUTCOME_UNCONFIRMED")
                    publish("DEGRADED_CLOUD_ACK", "WAITING_TO_RECONCILE_PAPER_RECEIPTS",
                            site, detail, retry_not_before=_originalhost_wall_clock_utc() + timedelta(seconds=30))
                    persist_readback_failure(exc, recovery_detail=detail)
                except _OriginalhostReadbackHold as exc:
                    _check_runtime_deadline(deadline)
                    now = _originalhost_wall_clock_utc()
                    aftercare_retry_at = _aftercare_guard_retry_at(exc, now, aftercare_retry_attempt)
                    if aftercare_retry_at is None and aftercare_recheck_pending:
                        # Keep the SAME strict fresh-aftercare readback.
                        aftercare_retry_at = (_combined_aftercare_read_retry_at(
                            exc, now, aftercare_retry_attempt)
                            or unverified_read_retry_at(exc, now, aftercare_retry_attempt))
                    if (aftercare_retry_at is None and unbounded
                            and getattr(exc, "native_diagnostics", {}).get("native_guard_failure", {})
                                .get("failed_checks") == ["AFTERCARE_READY"]):
                        aftercare_retry_at = unverified_read_retry_at(exc, now, aftercare_retry_attempt)
                    if aftercare_retry_at is not None:
                        aftercare_retry_attempt += 1
                        aftercare_recheck_pending = True
                        owner_retry_at = aftercare_retry_at
                        owner_wait_cycle = "WAITING_FOR_AFTERCARE_RESTART_RECOVERY"
                        owner_wait_detail = exc.detail
                        persist_readback_failure(exc, owner_retry_at)
                        publish("DEGRADED_AUTHORITY_READ", owner_wait_cycle,
                                failure_detail=owner_wait_detail)
                        continue
                    if aftercare_recheck_pending:
                        # A new security/identity/authority/unknown failure must
                        # never switch to a less restrictive recovery path.
                        raise
                    native_retry_at = _native_guard_retry_at(
                        exc, _originalhost_wall_clock_utc(), native_guard_retry_attempt)
                    if native_retry_at is not None:
                        native_guard_retry_attempt = min(4, native_guard_retry_attempt + 1)
                        owner_retry_at = native_retry_at
                        owner_wait_cycle = "WAITING_FOR_NATIVE_GUARD_READ_RECOVERY"
                        owner_wait_detail = exc.detail
                        persist_readback_failure(exc, owner_retry_at)
                        publish("DEGRADED_AUTHORITY_READ", owner_wait_cycle,
                                failure_detail=owner_wait_detail)
                        # Re-enter the existing full authenticated phase path only
                        # after backoff; no cached authority or phase dispatch here.
                        continue
                    if exc.detail["category"] in ("POWERSHELL_TIMEOUT", "POWERSHELL_EXECUTION_ERROR",
                                                  "POWERSHELL_OUTPUT_DECODING_ERROR"):
                        # subprocess.run has terminated the timed-out READ-ONLY
                        # child. Each new attempt repeats full signed authority,
                        # host and Cloud checks. Bound consecutive failures, not
                        # the lifetime of an until-revoked authorization.
                        delay = (5, 15, 30, 60, 120)[min(readback_timeout_attempt, 4)]
                        readback_timeout_attempt += 1
                        owner_retry_at = now + timedelta(seconds=delay)
                        owner_wait_cycle = "WAITING_TO_RECHECK_HOST_READBACK"
                        owner_wait_detail = exc.detail
                        persist_readback_failure(exc, owner_retry_at)
                        publish("DEGRADED_AUTHORITY_READ", owner_wait_cycle,
                                failure_detail=owner_wait_detail)
                        continue
                    # Small process/time-specific jitter, no extra attempt or sleep.
                    # Do not jitter the separate strict Aftercare recovery window.
                    jitter = 5.0 * int.from_bytes(hashlib.sha256(
                        f"{os.getpid()}:{now.isoformat()}:{owner_retry_attempt}".encode()).digest()[:2], "big") / 65535
                    owner_retry_at = _owner_http_retry_at(
                        exc, _originalhost_wall_clock_utc(), owner_retry_attempt, jitter_seconds=jitter)
                    if owner_retry_at is None:
                        owner_retry_at = unverified_read_retry_at(exc, now, owner_retry_attempt)
                        if owner_retry_at is None:
                            raise
                        owner_wait_cycle = "WAITING_TO_RECHECK_HOST_READBACK"
                    else:
                        http = exc.native_diagnostics["owner_http_failure"]
                        owner_wait_cycle = (
                            "WAITING_FOR_OWNER_RATE_LIMIT_RESET"
                            if http["status"] in (403, 429) else "WAITING_FOR_OWNER_READ_RECOVERY")
                    owner_retry_attempt = min(4, owner_retry_attempt + 1)
                    owner_wait_detail = exc.detail
                    persist_readback_failure(exc, owner_retry_at)
                    publish("DEGRADED_AUTHORITY_READ", owner_wait_cycle,
                            failure_detail=owner_wait_detail)
                except (PaperRuntimeLeaseExpired, CloudReleaseGuardError):
                    # An expired or explicitly failed authority check must
                    # never be bypassed in this running session.
                    raise
                except Exception as exc:
                    if not unbounded:
                        raise
                    # No phase replay here. Discard its unconfirmed result;
                    # the next cycle folds immutable original journal/ACK
                    # again and re-enters the existing signed/Cloud guards
                    # before every effect. A persistent integrity conflict
                    # therefore remains blocked, but monitoring/rechecks live.
                    if (current_phase == "JOURNAL_RECONCILIATION"
                            and time.monotonic() >= original_retention_status["next_due_monotonic"]):
                        dispatch_background(True, retention_priority=True)
                    site, detail = recovery_observation(exc, "RECHECK_ORIGINAL_STATE")
                    now = _originalhost_wall_clock_utc()
                    retry_at = now + timedelta(seconds=(5, 15, 30)[min(reconcile_attempt, 2)])
                    reconcile_attempt = min(2, reconcile_attempt + 1)
                    publish("DEGRADED_FOLLOWUP_SOURCE", "WAITING_FOR_ORIGINAL_STATE_RECONCILIATION",
                            site, detail, retry_not_before=retry_at)
                    persist_readback_failure(exc, retry_at, recovery_detail=detail)
                    pause(retry_at)
                    continue
                pause()
        except PaperRuntimeLeaseExpired:
            publish("EXPIRED")
        except Exception as exc:
            failure_class, site = _writer_exception_identity(exc)
            # Keep the existing detailed authority diagnostics. For other
            # terminal phases retain a bounded typed original even when the
            # exception has no .detail (do not expose secrets in exception text).
            terminal_detail = (exc.detail if (type(exc) is _OriginalhostReadbackHold
                                              or isinstance(exc, CloudReleaseGuardError))
                               else _terminal_writer_failure_detail(
                                   exc, current_phase, site, failure_class))
            publish("HOLD", "HOLD_" + current_phase + "_" + failure_class, site,
                    terminal_detail)
            # Bind every terminal failure to the final original heartbeat,
            # including typed read-only errors and their structured diagnostics.
            persist_readback_failure(exc, terminal_detail=terminal_detail)
            raise
        finally:
            if public_source_stop is not None:
                public_source_stop.set()  # No join or delay to the protected STOP.

def main() -> int:
    parser = argparse.ArgumentParser(
        description="Inactive V3 Paper native-owner source -- no live execution")
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--read-only", action="store_true")
    modes.add_argument("--originalhost-readonly", action="store_true")
    # This is executable on the original Windows host but NEVER live Paper.
    # The only released phase entry remains separately owner-authenticated.
    modes.add_argument("--one-shot-preflight", action="store_true")
    parser.add_argument("--proposed-v3-series", default=None)
    parser.add_argument("--expected-source-sha", default=None)
    args = parser.parse_args()
    if ((args.proposed_v3_series is not None or
         args.expected_source_sha is not None) and not args.one_shot_preflight):
        parser.error("--proposed-v3-series and --expected-source-sha require --one-shot-preflight")
    if args.one_shot_preflight:
        print(json.dumps(preflight_native_windows_one_shot(
            proposed_v3_series=args.proposed_v3_series,
            expected_repo_sha=args.expected_source_sha), sort_keys=True))
        return 0
    if args.originalhost_readonly:
        print(json.dumps(read_originalhost_readonly(), sort_keys=True))
        return 0
    print(json.dumps({
        "kind": "V3_PAPER_NATIVE_OWNER_ONE_SHOT_SOURCE_PLAN_V1",
        "status": "SOURCE_DISPATCH_READY_RUNTIME_NOT_AUTHORIZED",
        "revision": REVISION, "phases": list(PHASES),
        "native_windows_task_installed": False,
        "originalhost_source_pins_verified": False,
        "independent_six_e2e_proofs_verified": False,
        "cloud_cas_performed": False, "v3_paper_activated": False,
        "model_http_calls": 0, "task_changes": False,
        "orders": False, "real_money_actions": False,
    }, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
