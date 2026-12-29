#!/usr/bin/env python3
"""One-shot PRE-CAS originalhost offline BUY/REJECT witness; never a Paper release.

This is a narrowly scoped proof adapter for the EXISTING V3 one_candidate,
native owner lock, immutable journal, and existing Cloud relay. It is neither
a second writer nor a task/runner/daemon. Model, Kraken and HTTP are all stubs.
The output is a *test fixture*, NOT a genuine market entry or six-gate proof.
An independent authenticated relay sync + readback remains a separate step.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import math
import os
from pathlib import Path
from datetime import datetime, timezone
import re
import socket
import subprocess
import sys
from unittest import mock
from urllib import request

HEX40 = re.compile(r"[0-9a-f]{40}\Z")
REVISION = "V3-EXPERIMENTAL-PAPER-20261011-ALL-LESSONS-001"


def _git(source: Path, *args: str) -> str:
    proc = subprocess.run(["git", "-C", str(source), *args],
                          capture_output=True, text=True, timeout=20, check=True)
    return proc.stdout.strip()


def _historical_git_bytes(source: Path, sha: str, relative: str) -> bytes:
    """Read exact historical Git *blob*, not the newer checked-out source.

    The clean source HEAD must independently contain this original ancestor.
    Git content retrieval is read-only and does not run, checkout or stage code.
    """
    result = subprocess.run(
        ["git", "-C", str(source), "cat-file", "blob", f"{sha}:{relative}"],
        capture_output=True, timeout=20, check=True)
    return result.stdout


def _regular_tree(path: Path) -> Path:
    path = Path(path).absolute()
    if not path.is_dir() or any(part.is_symlink()
                                for part in (path, *path.parents)):
        raise ValueError("originalhost regular directory required (no links)")
    return path.resolve(strict=True)


def inspect(*, source: Path, stage: Path, stage_sha: str) -> dict:
    """Read-only: bind the old physical stage to unchanged committed source.

    The source checkout may advance safely. Compare immutable staged bytes
    with their actual historical ancestor Git blobs, never the later worktree
    bytes. No checkout, synthetic writer replay, Cloud write or new release.
    """
    if not HEX40.fullmatch(stage_sha):
        raise ValueError("exact lowercase stage SHA required")
    src = _regular_tree(source)
    staged = _regular_tree(stage)
    if staged.name != "V3Paper-INACTIVE-" + stage_sha[:12]:
        raise ValueError("unexpected inactive source stage")
    trading = staged.parent.parent
    if staged.parent.name != "Staging" or src.is_relative_to(trading):
        raise ValueError("source must be separate from protected Trading root")
    if _git(src, "status", "--porcelain", "--untracked-files=normal"):
        raise ValueError("source tree dirty; no original source attribution")
    head = _git(src, "rev-parse", "HEAD")
    if not HEX40.fullmatch(head):
        raise ValueError("unrecognized independent Git source")
    if subprocess.run(["git", "-C", str(src), "merge-base", "--is-ancestor",
                       stage_sha, head], timeout=20).returncode != 0:
        raise ValueError("stage SHA not ancestor of independent source HEAD")
    manifest_path = staged / "v3-paper-inactive-source-manifest.json"
    if (manifest_path.is_symlink() or not manifest_path.is_file()
            or manifest_path.stat().st_size > 131072):
        raise ValueError("source-only staging manifest missing or oversized")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    rows = manifest.get("source_manifest")
    if (manifest.get("kind") != "V3_PAPER_INACTIVE_ISOLATED_SOURCE_STAGE_V1"
            or manifest.get("status") != "STAGED_INACTIVE_CODE_ONLY_NOT_INSTALLED"
            or manifest.get("source_git_sha") != stage_sha
            or manifest.get("v3_paper_activated") is not False
            or manifest.get("task_changes") is not False
            or not isinstance(rows, list) or len(rows) < 20 or len(rows) > 350):
        raise ValueError("inactive source manifest not trustworthy")
    verified = set()
    windows_crlf_source_files = 0
    for row in rows:
        rel, expected = row.get("relative_path"), row.get("sha256")
        if (not isinstance(rel, str) or
                not re.fullmatch(r"[A-Za-z0-9_./-]{4,180}", rel) or
                ".." in Path(rel).parts or rel.startswith("/") or
                not isinstance(expected, str) or
                re.fullmatch(r"[0-9a-f]{64}", expected) is None or rel in verified):
            raise ValueError("unsafe or duplicate source manifest entry")
        here = staged / rel
        if (here.is_symlink() or not here.is_file()
                or any(parent.is_symlink() for parent in here.parents
                       if parent == staged or staged in parent.parents)):
            raise ValueError("pinned stage file absent or linked")
        staged_bytes = here.read_bytes()
        if len(staged_bytes) > 2_000_000:
            raise ValueError("oversized original stage source file")
        try:
            git_bytes = _historical_git_bytes(src, stage_sha, rel)
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
            raise ValueError("historical original Git blob missing") from exc
        # The original Windows stage manifest is a SHA256 of worktree
        # bytes, created BEFORE Copy-Item, not a hash of Git's LF blob.
        # First verify the unmodified staged bytes against that original
        # SHA. Accept only the specific Git text checkout conversion
        # proven on the original host (CRLF -> LF); do NOT rewrite bytes,
        # rehash a normalized stage, or accept arbitrary text differences.
        if hashlib.sha256(staged_bytes).hexdigest() != expected:
            raise ValueError("original Windows stage manifest SHA256 mismatch")
        if staged_bytes != git_bytes:
            if (b"\r\n" not in staged_bytes
                    or b"\r\n" in git_bytes
                    or staged_bytes.replace(b"\r\n", b"\n") != git_bytes):
                raise ValueError("stage and original historical Git bytes differ")
            windows_crlf_source_files += 1
        verified.add(rel)
    # These five original runtime/journal modules were genuinely STAGED by
    # tools/stage-minipc-v3-paper-inactive.ps1 at the pinned historical SHA.
    # The same original stager selected Python only under paper_evaluator/
    # and market_data/, plus three named PowerShell operators. Top-level
    # tools/*.py are NOT part of its 67-file Windows manifest and must not
    # be falsely required as copied stage members. Git+manifest integrity
    # above still applies to every file that actually belongs to the stage.
    must = {"paper_evaluator/v3_paper_minipc_one_candidate_v1.py",
            "paper_evaluator/v3_paper_minipc_selective_tick_v1.py",
            "paper_evaluator/v3_experimental_paper_journal_v1.py",
            "paper_evaluator/v3_paper_cloud_receipt_sync_v1.py",
            "paper_evaluator/v3_paper_minipc_native_launcher_v1.py"}
    if not must.issubset(verified):
        raise ValueError("physical writer/lock/journal/Cloud module not in stage")
    # The physically inspected PR514 stage contains 40 transitive Python
    # sources plus its strategy bundle (41 rows), not the earlier 67-file
    # source-only stager inventory. Never accept a short self-authored list
    # on its own: reuse the already shipped native AST closure checker and
    # require its exact independently recalculated digest and file set.
    # Historical 60+ row stages retain their original Git-blob checks.
    if len(rows) < 60:
        closure_files = manifest.get("static_transitive_closure_files")
        closure_sha = manifest.get("static_transitive_closure_sha256")
        required = {
            "tools/v3_experimental_paper_technical_gate.py",
            "tools/paper_series_transition_guard.py",
            "research/v3/v3-experimental-paper-all-lessons-bundle-20261011.json",
        }
        if (manifest.get("source_closure_is_only_candidate_not_loaded_code_ack")
                is not True
                or type(manifest.get("tracked_code_files")) is not int
                or manifest["tracked_code_files"] != len(rows)
                or not isinstance(closure_files, list)
                or not 20 <= len(closure_files) <= 512
                or any(not isinstance(x, str) for x in closure_files)
                or len(closure_files) != len(set(closure_files))
                or not set(closure_files).issubset(verified)
                or not required.issubset(verified)
                or type(manifest.get("static_transitive_closure_file_count")) is not int
                or manifest["static_transitive_closure_file_count"] != len(closure_files)
                or not isinstance(closure_sha, str)
                or re.fullmatch(r"[0-9a-f]{64}", closure_sha) is None):
            raise ValueError("compact physical stage needs complete native closure")
        verifier = src / "tools/v3_experimental_paper_technical_gate.py"
        if not verifier.is_file() or verifier.is_symlink():
            raise ValueError("native historical closure verifier not available")
        try:
            # Python -I deliberately removes script/CWD from sys.path.
            # The original gate imports tools.paper_series_transition_guard,
            # so direct "-I path/to/gate.py" fails at module import with
            # exit 1 on the actual Windows host (the CI stub did not import
            # siblings). Keep -I/-B/-S and grant precisely the independently
            # validated, clean Git source root, never a user PYTHONPATH,
            # working directory, deployed Trading root or staged code.
            isolated_gate = (
                "import runpy,sys;"
                "sys.path.insert(0,sys.argv[1]);"
                "sys.argv=sys.argv[2:];"
                "runpy.run_path(sys.argv[0],run_name='__main__')"
            )
            check = subprocess.run(
                [sys.executable, "-I", "-B", "-S", "-c", isolated_gate,
                 str(src), str(verifier), "--source-closure-readonly",
                 "--source-root", str(staged)],
                capture_output=True, text=True, timeout=60, check=True)
            actual = json.loads(check.stdout)
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired,
                ValueError, OSError) as exc:
            raise ValueError("independent native closure readback failed") from exc
        actual_files = actual.get("candidate_transitive_files")
        if (actual.get("kind") != "V3_NATIVE_SOURCE_IMPORT_CLOSURE_READONLY_V1"
                or actual.get("inspection_authority")
                    != "SOURCE_ONLY_NO_ORIGINALHOST_OR_CLOUD_ACK"
                or actual.get("static_local_import_closure_complete") is not True
                or actual.get("paper_release_authorized") is not False
                or actual.get("actual_loaded_python_bytecode_independently_verified")
                    is not False
                or actual.get("candidate_transitive_source_sha256") != closure_sha
                or actual.get("candidate_transitive_file_count") != len(closure_files)
                or not isinstance(actual_files, list)
                or any(not isinstance(row, list) or len(row) < 2
                       or not isinstance(row[0], str) for row in actual_files)
                or {row[0] for row in actual_files} != set(closure_files)):
            raise ValueError("compact native stage transitive closure disagrees")
    parent = trading / "Research" / "V3Paper"
    if not parent.is_dir() or parent.is_symlink():
        raise ValueError("pre-existing separate V3 Research parent required")
    target = parent / ("PRECAS-OFFLINE-ORIGINALHOST-" + stage_sha[:12])
    return {"source": src, "stage": staged, "stage_sha": stage_sha,
            "source_head": head, "target": target, "verified_files": len(verified),
            "windows_crlf_checkout_files": windows_crlf_source_files,
            "source_manifest_sha256_checked_for_every_file": True,
            "series_id": "PAPER-V3-CANARY-PRECAS-OFFLINE-" + stage_sha[:12].upper()}


def _receipt_files(journal: Path, series: str, candidate_id: str) -> list:
    records = []
    for f in sorted(journal.glob("*.json")):
        if f.is_symlink() or not f.is_file():
            raise ValueError("linked or missing original receipt forbidden")
        raw = f.read_bytes()
        row = json.loads(raw)
        if row.get("series_id") == series and row.get("candidate_id") == candidate_id:
            event_key = "|".join(str(row[k]) for k in
                                 ("series_id", "candidate_id", "phase", "event_key"))
            eid = hashlib.sha256(event_key.encode("utf-8")).hexdigest()
            if (f.name != eid + ".json" or row.get("orders") is not False
                    or row.get("real_money_actions") is not False):
                raise ValueError("incorrect immutable native receipt identity")
            records.append({"phase": row["phase"], "result": row["result"],
                            "event_key": row["event_key"], "event_id": eid,
                            "known_at_utc": row["known_at_utc"],
                            "content_sha256": hashlib.sha256(raw).hexdigest()})
    return records


def _original_case_receipt(journal: Path, indexed: dict, *,
                           series_id: str, candidate_id: str) -> dict:
    """Re-read the actual immutable bytes; no projected fixture may impersonate disk.

    Only data from these files may become economic or chronological dry-run
    evidence. True host and independent Cloud authentication remain EXTERNAL.
    """
    f = journal / (indexed["event_id"] + ".json")
    if f.is_symlink() or not f.is_file():
        raise ValueError("original receipt missing or symlink")
    raw = f.read_bytes()
    if hashlib.sha256(raw).hexdigest() != indexed["content_sha256"]:
        raise ValueError("original receipt changed since journal indexing")
    row = json.loads(raw)
    if (row.get("series_id") != series_id or row.get("candidate_id") != candidate_id
            or row.get("phase") != indexed["phase"]
            or row.get("result") != indexed["result"]
            or row.get("orders") is not False
            or row.get("real_money_actions") is not False
            or not isinstance(row.get("data"), dict)):
        raise ValueError("original disk receipt identity changed")
    stamp = row.get("known_at_utc")
    try:
        moment = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
        if moment.utcoffset() is None:
            raise ValueError("naive original clock")
    except (TypeError, AttributeError, ValueError) as exc:
        raise ValueError("original journal lacks known-at clock") from exc
    return row


def _case_economic_proof(journal: Path, series_id: str, candidate_id: str,
                         p4: dict, fill: dict | None) -> dict:
    """Read positive economics and P4/fill timing, not a Release PASS flag."""
    original_p4 = _original_case_receipt(
        journal, p4, series_id=series_id, candidate_id=candidate_id)
    answer = {"p4_known_at_utc": original_p4["known_at_utc"],
              "paper_fill_known_at_utc": None,
              "native_journal_record_sha256": p4["content_sha256"],
              "paper_scout_eur": None,
              "paper_entry_taker_fee_eur": None}
    if fill is None:
        return answer
    original_fill = _original_case_receipt(
        journal, fill, series_id=series_id, candidate_id=candidate_id)
    p = original_p4["data"]
    f = original_fill["data"]
    ask, qty, fee = (f.get(k) for k in (
        "paper_entry_ask_eur", "paper_entry_qty", "paper_entry_fee_eur"))
    if (any(type(v) not in (int, float) or not math.isfinite(v)
            for v in (ask, qty, fee, p.get("ask_eur"),
                      p.get("validated_stop_eur"), p.get("validated_stage2_eur")))
            or not 0 < p["validated_stop_eur"] < ask < p["validated_stage2_eur"]
            or not math.isclose(ask, p["ask_eur"], rel_tol=1e-7)
            or not math.isclose(qty*ask, 50.0, rel_tol=1e-6, abs_tol=1e-5)
            or not math.isclose(fee, 0.3, rel_tol=0, abs_tol=1e-8)
            or f.get("validated_stop_eur") != p["validated_stop_eur"]
            or f.get("validated_stage2_eur") != p["validated_stage2_eur"]):
        raise ValueError("original Paper fill/P4 ask-stop-stage2-fee inconsistent")
    p4_at = datetime.fromisoformat(
        original_p4["known_at_utc"].replace("Z", "+00:00"))
    fill_at = datetime.fromisoformat(
        original_fill["known_at_utc"].replace("Z", "+00:00"))
    if fill_at < p4_at:
        raise ValueError("Paper fill chronologically before original P4")
    answer.update(paper_fill_known_at_utc=original_fill["known_at_utc"],
                  native_journal_record_sha256=fill["content_sha256"],
                  paper_scout_eur=round(ask*qty, 2),
                  paper_entry_taker_fee_eur=fee)
    return answer


def run_offline_cases(root: Path, series_id: str, *, stage: Path | None = None,
                      source: Path | None = None) -> dict:
    """Exactly two actual disk-writer calls under the EXISTING native OS lock.

    Test imports are from the clean reviewed Git checkout, and runtime imports
    from the 67-file original host stage. No real model/key or Kraken calls.
    """
    if not series_id.startswith("PAPER-V3-CANARY-PRECAS-OFFLINE-"):
        raise ValueError("strict synthetic CANARY namespace required")
    if stage is not None and source is not None:
        # -I excludes the user site and CWD; explicit verified paths only.
        sys.path.insert(0, str(stage))
        sys.path.insert(1, str(source))
    from paper_evaluator.v3_paper_minipc_one_candidate_v1 import one_candidate
    from paper_evaluator.v3_paper_minipc_selective_tick_v1 import _one_canary_owner
    from tests.test_v3_experimental_paper_initial_review_v1 import fixture
    from tests.test_v3_full_entry_decision_candidate_v1 import fixture as model_fixture
    from tests.test_v2r4_v3_entry_handoff_probe import dt
    from tests.test_v3_paper_minipc_one_candidate_v1 import valid_approval

    journal = root / "journal"
    budgets = root / "model-stub-reservations"
    for path in (journal, budgets):
        path.mkdir(mode=0o700)
    evidence = []
    # Throw on any accidental network fallback; all callbacks MUST be stubbed.
    def blocked(*_args, **_kwargs):
        raise AssertionError("OFFLINE_ONLY_NO_NETWORK_API_KRAKEN")
    with (_one_canary_owner(journal),
          mock.patch.object(socket, "create_connection", side_effect=blocked),
          mock.patch.object(socket.socket, "connect", side_effect=blocked),
          mock.patch.object(request, "urlopen", side_effect=blocked),
          mock.patch("paper_evaluator.evaluate.http_json", side_effect=blocked)):
        for label in ("POSITIVE_BUY_SCOUT", "NEGATIVE_REJECT"):
            candidate, coin, quote, metadata = fixture()
            cid = "V3-OFFLINE-HOST-" + ("BUY" if label.startswith("POSITIVE") else "REJECT")
            candidate = dict(candidate, candidate_id=cid)
            coin, quote, metadata = (copy.deepcopy(x) for x in (coin, quote, metadata))
            assessment = copy.deepcopy(model_fixture()[-1])
            assessment.update(candidate_id=cid, decision_at_utc=dt(12),
                              setup_lane="IGNITION")
            if label == "NEGATIVE_REJECT":
                assessment["stop_eur"] = 999.0  # P4 fail-closed, never fill
            approval = valid_approval()
            approval.update(series_id=series_id,
                            unique_approval_id="OFFLINE_STUB_NOT_USER_APPROVAL_" + label)
            def acquire(_candidate):
                return coin, quote, metadata
            def fake_model(_prompt, _key):
                return assessment, {"response_id": "STUB_NO_PROVIDER_HTTP_" + label,
                                    "model": "LOCAL_OFFLINE_MODEL_STUB"}
            result = one_candidate(
                candidate=candidate, series_id=series_id,
                local_receipts=journal, model_reservations=budgets,
                approval=approval, model_key="NOT_A_REAL_API_KEY_OFFLINE_STUB",
                allow_model=True, acquire=acquire, model_client=fake_model,
                clock=lambda: dt(12))
            expected = "BUY_SCOUT" if label == "POSITIVE_BUY_SCOUT" else "REJECT"
            if (result.get("p4_decision") != expected
                    or result.get("orders") is not False
                    or result.get("model_http_attempts_reserved") != 1):
                raise ValueError("model-stub P4 outcome not fail-closed")
            rows = _receipt_files(journal, series_id, cid)
            p4s = [x for x in rows if x["phase"] == "P4_VALIDATION"]
            fills = [x for x in rows if x["phase"] == "PAPER_FILL"]
            if (len(p4s) != 1 or p4s[0]["result"] != expected
                    or len(fills) != (1 if expected == "BUY_SCOUT" else 0)
                    or any(f["result"] != "PAPER_FILLED" for f in fills)):
                raise ValueError("native immutable Paper ledger P4/fill disagreement")
            # This is LOCAL synthetic model-stub disk evidence, never itself
            # an independent physical host/Cloud proof or trading permit.
            observed = _case_economic_proof(
                journal, series_id, cid, p4s[0], fills[0] if fills else None)
            evidence.append({"case": label, "series_id": series_id,
                             "candidate_id": cid,
                             "p4_decision": expected,
                             "paper_fill_count": len(fills),
                             "paper_fill_result": "PAPER_FILLED" if fills else "NO_PAPER_FILL",
                             "p4_record_sha256": p4s[0]["content_sha256"],
                             "paper_fill_record_sha256": fills[0]["content_sha256"] if fills else None,
                             **observed,
                             "physical_host_attested": False,
                             "cloud_originals_independently_verified": False,
                             "receipts": rows})
    if len(list(budgets.glob("*.reserved.json"))) != 2:
        raise ValueError("each stub candidate needs a separate single-use reservation")
    return {"kind": "V3_PRECAS_PHYSICAL_OFFLINE_DUAL_CASE_WITNESS_V1",
            "status": "HOST_LOCAL_OFFLINE_MODEL_STUB_ONLY",
            "series_id": series_id, "source_fixture": "SYNTHETIC_20261009_NOT_LIVE_KRAKEN",
            "physical_host_readback_independently_verified": False,
            "cloud_receipts_independently_verified": False,
            "native_owner_lock_used": True, "no_real_model_http": True,
            "simulated_model_approval_not_user_approval": True,
            "real_money_actions": False, "orders": False,
            "paper_release_authorized": False, "technical_release_proofs_credited": 0,
            "cases": evidence}



FREE_CASES = {"POSITIVE_BUY_SCOUT": ("BUY_SCOUT", 1),
              "NEGATIVE_REJECT": ("REJECT", 0)}
FREE_KIND = "V3_PRECAS_ORIGINALHOST_FREE_RULE_WITNESS_V1"
CONTROLLED_INPUT_KIND = "V3_PRECAS_CONTROLLED_BUY_REAL_REJECT_V1"
FREE_PHASES = {"SOURCE_INPUT", "MODEL_REQUEST", "P4_VALIDATION", "PAPER_FILL"}


def _controlled_buy_case(series: str) -> dict:
    """Pinned regression inputs. The production rule, P4 and ledger decide the outcome."""
    from paper_evaluator.v3_paper_minipc_one_candidate_v1 import CONTROLLED_BUY_CANDIDATE_ID
    from paper_evaluator.v3_paper_positive_source_entry_v1 import STREAMS
    from paper_evaluator.v3_paper_single_writer_preflight_v1 import plan_writer_preflight
    from tests.test_rule_based_paper_decision_v1 import fixture, iso

    candidate, ticker, context, _, _ = fixture(volume=2.0, atr=2.2)
    pair = "TST/EUR"
    candidate.update(candidate_id=CONTROLLED_BUY_CANDIDATE_ID, pair=pair,
                     altname="TSTEUR", kind="CANONICAL_CANDIDATE_HANDOFF_V1",
                     entry_origin="SCANNER")
    snapshot = {
        "entry_evidence": dict(context["candidate_entry_evidence"], pair=pair),
        "ticker": dict(ticker, pair=pair, observed_at_utc=iso(-2)),
        "pair_metadata": dict(context["kraken_pair_metadata"], pair=pair, altname="TSTEUR",
                              spot=True, quote="EUR", minimum_order_passed=True,
                              observed_at_utc=iso(-3)),
    }
    preflight = plan_writer_preflight(
        scanner_events=[candidate], owner_event_packets=[], h10_context=None,
        h11_market_capture=None, h5_macro_calendar=None,
        authenticated_owner_ids={name: [] for name in STREAMS}, journal_receipts=[],
        known_pairs={pair: snapshot["pair_metadata"]}, market_observations={pair: snapshot},
        series_id=series, decision_at_utc=iso(0))
    return dict(snapshot, candidate=candidate, preflight=preflight, decision_at_utc=iso(0))


def _validate_captured_reject(case: dict, original: dict) -> None:
    from paper_evaluator.evaluate import validate_candidate
    from paper_evaluator.v3_paper_minipc_one_candidate_v1 import CONTROLLED_BUY_CANDIDATE_ID

    raw = original["raw_scanner_handoff"].encode("utf-8")
    candidate = case["candidate"]
    if (len(raw) > 65536 or hashlib.sha256(raw).hexdigest() != original["sha256"]
            or not HEX40.fullmatch(original["capture_commit"])
            or candidate.get("candidate_id") == CONTROLLED_BUY_CANDIDATE_ID
            or dict(json.loads(raw.decode("utf-8-sig")), entry_origin="SCANNER") != candidate):
        raise ValueError("independent REJECT Scanner original does not match the input")
    validate_candidate(candidate, candidate["candidate_id"] + ".json")


def free_rule_cases(root: Path, series: str, inputs: dict) -> list[dict]:
    """Replay independently pinned Scanner and point-in-time inputs on the real rule worker."""
    from paper_evaluator.v3_paper_minipc_one_candidate_v1 import (
        _ISOLATED_FREE_RULE_WITNESS, ISOLATED_FREE_RULE_SERIES, one_candidate,
    )
    from paper_evaluator.v3_paper_minipc_selective_tick_v1 import _one_canary_owner
    from paper_evaluator.v3_paper_intake_receipt_stage_v1 import prepare_receipts
    from paper_evaluator.v3_experimental_paper_journal_v1 import store_receipt_explicitly
    from tools.v3_experimental_paper_technical_gate import (
        CONTROLLED_BUY_INPUT, REAL_SCANNER_INPUT, _free_rule_receipt_error,
    )

    controlled = inputs.get("kind") == CONTROLLED_INPUT_KIND
    expected_inputs = {"NEGATIVE_REJECT"} if controlled else FREE_CASES.keys()
    if (not ISOLATED_FREE_RULE_SERIES.fullmatch(series)
            or inputs.get("kind") not in (CONTROLLED_INPUT_KIND, "V3_PRECAS_PINNED_SCANNER_PIT_CASES_V1")
            or not isinstance(inputs.get("cases"), dict)
            or set(inputs["cases"]) != expected_inputs):
        raise ValueError("exact isolated free-rule proof bundle required")
    input_cases = inputs["cases"]
    if controlled:
        _validate_captured_reject(input_cases["NEGATIVE_REJECT"], inputs["negative_original"])
        input_cases = {"POSITIVE_BUY_SCOUT": _controlled_buy_case(series), **input_cases}
    prepared = []
    for label, case in input_cases.items():
        candidate = case["candidate"]
        snapshot = tuple(case[k] for k in ("entry_evidence", "ticker", "pair_metadata"))
        if (candidate.get("kind") != "CANONICAL_CANDIDATE_HANDOFF_V1"
                or candidate.get("action") != "REVIEW_ONLY_NOT_ORDER"
                or candidate.get("entry_origin") != "SCANNER"
                or candidate.get("deferred_recheck") is True
                or any(row.get("pair") != candidate["pair"] for row in snapshot)):
            raise ValueError("original Scanner and same-pair PIT sources required")
        preflight = dict(case["preflight"], series_id=series)
        if preflight.get("selected_candidates") != [candidate]:
            raise ValueError("preflight does not identify one original Scanner candidate")
        rows, _ = prepare_receipts(preflight)
        if (len(rows) != 2
                or {row["phase"] for row in rows} != {"SCANNER_CAPTURE", "FULL_REVIEW_ELIGIBILITY"}):
            raise ValueError("bounded Scanner replay requires two canonical intake receipts")
        clock = case["decision_at_utc"]
        if any(datetime.fromisoformat(row["known_at_utc"]) > datetime.fromisoformat(clock)
               for row in rows):
            raise ValueError("replay decision precedes original intake")
        prepared.append((label, candidate, snapshot, rows, clock))
    if len({case[1]["candidate_id"] for case in prepared}) != 2:
        raise ValueError("separate original candidate identities required")

    root.mkdir(mode=0o700)
    journal, budgets = root / "journal", root / "model-reservations"
    journal.mkdir(mode=0o700)
    budgets.mkdir(mode=0o700)
    cases = []
    with _one_canary_owner(journal):
        for label, candidate, snapshot, rows, clock in prepared:
            for row in rows:
                store_receipt_explicitly(journal, row)
            result = one_candidate(
                candidate=candidate, series_id=series, local_receipts=journal,
                model_reservations=budgets, admit_staged_scanner_one_free_rule=True,
                acquire=lambda _: snapshot, clock=lambda: clock,
                _released_model_capability=_ISOLATED_FREE_RULE_WITNESS)
            expected, fill_count = FREE_CASES[label]
            cid = candidate["candidate_id"]
            receipts = _receipt_files(journal, series, cid)
            originals = {r["phase"]: r for r in receipts if r["phase"] in FREE_PHASES}
            phases = FREE_PHASES if fill_count else FREE_PHASES - {"PAPER_FILL"}
            if (result.get("p4_decision") != expected
                    or result.get("model_http_requests") != 0
                    or result.get("model_http_attempts_reserved") != 0
                    or result.get("model_called") is not False
                    or set(originals) != phases
                    or sum(r["phase"] in FREE_PHASES for r in receipts) != len(phases)
                    or any(r["phase"] == "MODEL_RESPONSE" for r in receipts)):
                raise ValueError("observed replay does not satisfy requested free-rule case")
            request, p4, pit = (originals[key] for key in
                                ("MODEL_REQUEST", "P4_VALIDATION", "SOURCE_INPUT"))
            fill = originals.get("PAPER_FILL")
            case = {
                "case": label, "series_id": series, "candidate_id": cid,
                "p4_decision": expected, "paper_fill_count": fill_count,
                "paper_fill_result": "PAPER_FILLED" if fill else "NO_PAPER_FILL",
                "original_pit_sha256": pit["content_sha256"],
                "p4_record_sha256": p4["content_sha256"],
                "rule_request_sha256": request["content_sha256"],
                "rule_request": _original_case_receipt(journal, request, series_id=series, candidate_id=cid),
                "rule_p4": _original_case_receipt(journal, p4, series_id=series, candidate_id=cid),
                "receipts": list(originals.values()),
                **_case_economic_proof(journal, series, cid, p4, fill),
            }
            if controlled:
                case["input_origin"] = CONTROLLED_BUY_INPUT if fill_count else REAL_SCANNER_INPUT
            error = _free_rule_receipt_error(case)
            if error:
                raise ValueError(error)
            cases.append(case)
        if any(budgets.iterdir()):
            raise ValueError("isolated rule run reserved provider budget")
    return cases


def run_free_rule_witness(p: dict, input_path: Path, expected_digest: str) -> dict:
    if (os.name != "nt" or os.environ.get("COMPUTERNAME", "").upper() != "MINI-PC"
            or not sys.flags.isolated or not sys.dont_write_bytecode
            or p["source_head"] != p["stage_sha"]):
        raise ValueError("physical Mini-PC isolated -I -B and exact source required")
    if input_path.is_symlink() or not input_path.is_file() or input_path.stat().st_size > 262144:
        raise ValueError("bounded original Scanner/PIT bundle required")
    raw = input_path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != expected_digest:
        raise ValueError("original Scanner/PIT bundle digest mismatch")
    inputs = json.loads(raw)
    if inputs.get("release_commit") != p["stage_sha"]:
        raise ValueError("Scanner/PIT bundle not bound to this release")
    stage, source, sha = p["stage"], p["source"], p["stage_sha"]
    measurement = subprocess.run(
        [sys.executable, "-I", "-B", str(stage / "paper_evaluator/v3_paper_minipc_native_launcher_v1.py"),
         "--runtime-identity-readonly", "--expected-source-sha", sha,
         "--proposed-v3-series", "PAPER-V3-20000101T000000Z"],
        capture_output=True, text=True, timeout=60, check=True)
    identity = json.loads(measurement.stdout)
    if (identity.get("repo_sha") != sha
            or identity.get("status") != "MEASURED_ISOLATED_RUNTIME_NOT_AUTHORIZED"
            or identity.get("paper_release_authorized") is not False):
        raise ValueError("original runtime fingerprint measurement failed")
    sys.path[:0] = [str(stage), str(source)]
    def reject_network(event, _args):
        if event.startswith(("socket.", "subprocess.")):
            raise PermissionError("isolated rule witness forbids network and child processes")
    sys.addaudithook(reject_network)
    series = "PAPER-V3-CANARY-PRECAS-FREE-" + sha[:12].upper()
    target = p["target"].with_name("PRECAS-FREE-RULE-" + sha[:12])
    cases = free_rule_cases(target, series, inputs)
    report = {
        "kind": FREE_KIND, "series_id": series, "release_commit": sha,
        "input_sha256": expected_digest, "runtime_identity": identity, "cases": cases,
        "host_observed_at_utc": datetime.now().astimezone().isoformat(),
        "independent_host_verified": False, "independent_cloud_verified": False,
        "paper_release_authorized": False, "technical_release_proofs_credited": 0,
    }
    with (target / "free-rule-witness.json").open("x", encoding="utf-8") as out:
        json.dump(report, out, sort_keys=True)
        out.flush()
        os.fsync(out.fileno())
    return {"status": "ISOLATED_RULE_RECEIPTS_WRITTEN_AWAITING_INDEPENDENT_READBACK",
            "target": str(target), "series_id": series, "release_commit": sha,
            "technical_release_proofs_credited": 0}


def inspect_existing_offline_originals(root: Path, series_id: str,
                                       expected_cloud_digest: str | None = None,
                                       *, stage_sha: str | None = None) -> dict:
    """Read ONLY the one earlier isolated BUY/REJECT Host journal.

    No second writer run, test scenario, Task, Cloud POST, or release ACK.
    The historical Cloud digest, if provided, is only a previously observed
    external reference -- this method cannot independently query Cloud.
    """
    from tools.v3_paper_precas_synthetic_cloud_sandbox_v1 import (
        STAGE_SHA as KNOWN_STAGE, audit_offline_witness,
    )
    actual_sha = KNOWN_STAGE if stage_sha is None else stage_sha
    if (not isinstance(actual_sha, str) or HEX40.fullmatch(actual_sha) is None
            or series_id !=
            "PAPER-V3-CANARY-PRECAS-OFFLINE-" + actual_sha[:12].upper()
            or root.name != "PRECAS-OFFLINE-ORIGINALHOST-" + actual_sha[:12]):
        raise ValueError("unknown originalhost synthetic witness series")
    if root.is_symlink() or not root.is_dir():
        raise ValueError("original physical research journal unavailable")
    checked = audit_offline_witness(root, stage_sha=actual_sha)
    journal = checked["journal"]
    report_path = root / "offline-model-stub-witness.json"
    if report_path.is_symlink() or not report_path.is_file():
        raise ValueError("original witness file unavailable")
    report = json.loads(report_path.read_text("utf-8"))
    if report.get("series_id") != series_id or len(report.get("cases", [])) != 2:
        raise ValueError("original host witness identity invalid")
    cases = []
    for case in report["cases"]:
        cid = case["candidate_id"]
        rows = _receipt_files(journal, series_id, cid)
        if (len(rows) != len(case["receipts"])
                or {x["event_id"]: x["content_sha256"] for x in rows} !=
                {x["event_id"]: x["content_sha256"] for x in case["receipts"]}):
            raise ValueError("original witness receipts mismatch existing files")
        p4 = [r for r in rows if r["phase"] == "P4_VALIDATION"]
        fill = [r for r in rows if r["phase"] == "PAPER_FILL"]
        if (len(p4) != 1 or len(fill) != case["paper_fill_count"]
                or case["p4_decision"] != p4[0]["result"]
                or (case["case"] == "POSITIVE_BUY_SCOUT" and
                    (len(fill) != 1 or fill[0]["result"] != "PAPER_FILLED"))
                or (case["case"] == "NEGATIVE_REJECT" and
                    (len(fill) != 0 or p4[0]["result"] != "REJECT"))):
            raise ValueError("original host BUY/REJECT evidence disagreement")
        economics = _case_economic_proof(
            journal, series_id, cid, p4[0], fill[0] if fill else None)
        cases.append({"case": case["case"], "series_id": series_id,
                      "candidate_id": cid, "p4_decision": p4[0]["result"],
                      "paper_fill_count": len(fill),
                      "p4_record_sha256": p4[0]["content_sha256"],
                      "paper_fill_record_sha256": (
                          fill[0]["content_sha256"] if fill else None),
                      **economics})
    if set(x["case"] for x in cases) != {
            "POSITIVE_BUY_SCOUT", "NEGATIVE_REJECT"}:
        raise ValueError("two distinct synthetic test cases required")
    historical_match = None
    if expected_cloud_digest is not None:
        if re.fullmatch(r"[0-9a-f]{64}", expected_cloud_digest) is None:
            raise ValueError("historical Cloud reference must be exact sha256")
        if checked["joined_sha256"] != expected_cloud_digest:
            raise ValueError("historical sandbox Cloud digest reference differs")
        historical_match = True
    return {
        "status": "EXISTING_HOST_ORIGINALS_REANALYZED_READ_ONLY",
        "series_id": series_id,
        "event_count": checked["count"],
        "event_digest_join_sha256": checked["joined_sha256"],
        "prior_independent_cloud_digest_reference_matched": historical_match,
        "fresh_independent_cloud_readback_performed": False,
        "native_writer_reexecuted": False,
        "physical_host_attestation_automatically_granted": False,
        "real_model_or_market_evidence": False,
        "v3_paper_release_authorized": False,
        "technical_release_proofs_credited": 0,
        "orders": False,
        "cases": cases,
    }


def main() -> int:
    cli = argparse.ArgumentParser()
    cli.add_argument("--source", type=Path, required=True)
    cli.add_argument("--stage", type=Path, required=True)
    cli.add_argument("--expected-stage-sha", required=True)
    cli.add_argument("--execute-host-offline", action="store_true")
    cli.add_argument("--readback-existing", action="store_true")
    cli.add_argument("--expected-isolated-cloud-digest", default=None)
    cli.add_argument("--free-rule-input", type=Path)
    cli.add_argument("--expected-input-sha256")
    cli.add_argument("--wait-originals", type=Path)
    cli.add_argument("--wait-originals-sha256")
    cli.add_argument("--wait-capture-archive", type=Path)
    cli.add_argument("--wait-journal", type=Path)
    cli.add_argument("--wait-without-capture", action="store_true")
    a = cli.parse_args()
    if any(v is not None for v in (a.wait_originals, a.wait_originals_sha256, a.wait_capture_archive, a.wait_journal)) or a.wait_without_capture:
        if (a.wait_originals is None or a.wait_journal is None
                or (a.wait_capture_archive is None) != a.wait_without_capture
                or not a.wait_originals_sha256 or a.execute_host_offline or a.readback_existing
                or a.expected_isolated_cloud_digest or a.free_rule_input or a.expected_input_sha256):
            cli.error("WAIT witness requires exact originals, archive and digest only")
        p = inspect(source=a.source, stage=a.stage, stage_sha=a.expected_stage_sha)
        if (os.name != "nt" or os.environ.get("COMPUTERNAME") != "MINI-PC"
                or not sys.flags.isolated or not sys.dont_write_bytecode):
            raise ValueError("original isolated Mini-PC interpreter required")
        if (a.wait_originals.is_symlink() or not 1 <= a.wait_originals.stat().st_size <= 65536):
            raise ValueError("bounded original WAIT input required")
        raw = a.wait_originals.read_bytes()
        if hashlib.sha256(raw).hexdigest() != a.wait_originals_sha256:
            raise ValueError("WAIT input SHA differs")
        sys.path[:0] = [str(p["stage"]), str(p["source"])]
        from paper_evaluator.v3_paper_precas_wait_witness_v1 import (
            WAIT_REPLAY, run_isolated_wait_witness, validate_wait_originals,
        )
        originals = json.loads(raw)
        validate_wait_originals(originals)
        journal = _regular_tree(a.wait_journal)
        captures = _regular_tree(a.wait_capture_archive) if a.wait_capture_archive else None
        research_root = p["target"].parent
        if not journal.is_relative_to(research_root) or (
                captures is not None and not captures.is_relative_to(research_root)):
            raise ValueError("WAIT inputs must remain under the existing Research root")
        for item in originals:
            path = journal / (item["event_id"] + ".json")
            if (path.is_symlink() or not 1 <= path.stat().st_size <= 16000
                    or hashlib.sha256(path.read_bytes()).hexdigest() != item["content_sha256"]):
                raise ValueError("original Mini-PC WAIT receipt differs from Cloud readback")
        generated = run_isolated_wait_witness(originals, captures)
        print(json.dumps({"kind": WAIT_REPLAY, "release_commit": p["stage_sha"],
                          "originals_sha256": a.wait_originals_sha256, "originals": originals,
                          "generated": generated, "capture_archive_supplied": captures is not None,
                          "observed_at_utc": datetime.now(timezone.utc).isoformat(),
                          "technical_release_proofs_credited": 0,
                          "production_authorized": False}, sort_keys=True))
        return 0
    if a.free_rule_input is not None or a.expected_input_sha256 is not None:
        if (a.free_rule_input is None or not a.expected_input_sha256
                or a.readback_existing or a.execute_host_offline
                or a.expected_isolated_cloud_digest is not None):
            cli.error("free-rule witness requires the separate input and digest, without historical flags")
        p = inspect(source=a.source, stage=a.stage, stage_sha=a.expected_stage_sha)
        print(json.dumps(run_free_rule_witness(p, a.free_rule_input, a.expected_input_sha256),
                         sort_keys=True))
        return 0
    if a.execute_host_offline and a.readback_existing:
        raise ValueError("cannot reexecute writer during existing journal readback")
    if a.expected_isolated_cloud_digest is not None and not a.readback_existing:
        raise ValueError("historical Cloud digest is readback-only")
    p = inspect(source=a.source, stage=a.stage, stage_sha=a.expected_stage_sha)
    output = p["target"]
    if a.readback_existing:
        # -I removes current working directory AND script directory from
        # import search. Reintroduce only the independently verified,
        # SHA-pinned stage plus the clean Git source required for the
        # original read-only journal auditor. Do not reexecute its writer.
        sys.path.insert(0, str(p["stage"]))
        sys.path.insert(1, str(p["source"]))
        report = inspect_existing_offline_originals(
            output, p["series_id"], a.expected_isolated_cloud_digest,
            stage_sha=p["stage_sha"])
        report["historical_source_git_sha"] = p["stage_sha"]
        report["windows_crlf_checkout_files"] = p["windows_crlf_checkout_files"]
        report["original_source_manifest_sha256_checked"] = (
            p["source_manifest_sha256_checked_for_every_file"])
        # The exact offline witness still has ZERO automatic originalhost
        # release authority, original live model proof, or Cloud attestation.
        print(json.dumps(report, sort_keys=True))
        return 0
    if output.exists():
        raise ValueError("ONE_SHOT_WITNESS_TARGET_ALREADY_EXISTS_NO_RETRY")
    if not a.execute_host_offline:
        print(json.dumps({"status": "READ_ONLY_PREVIEW_NO_WRITES",
                          "stage_sha": p["stage_sha"],
                          "source_head": p["source_head"],
                          "files_verified": p["verified_files"],
                          "windows_crlf_checkout_files": p["windows_crlf_checkout_files"],
                          "target": str(output),
                          "model_http": 0, "orders": False,
                          "paper_release_authorized": False}, sort_keys=True))
        return 0
    # Only approved isolated Research target is created. On error leave partial
    # files intact for owner review; never silently retry and overwrite.
    output.mkdir(mode=0o700)
    report = run_offline_cases(output, p["series_id"],
                               stage=p["stage"], source=p["source"])
    report["stage_source_sha"] = p["stage_sha"]
    report["independent_source_git_sha"] = p["source_head"]
    report["journal_path"] = str(output / "journal")
    report["ack_path_planned_only"] = str(output / "cloud-ack.json")
    path = output / "offline-model-stub-witness.json"
    with path.open("x", encoding="utf-8") as fh:
        json.dump(report, fh, sort_keys=True, indent=2)
        fh.flush()
        os.fsync(fh.fileno())
    # No relay call here. Existing v3_paper_cloud_receipt_sync_v1.py is the
    # separately user-authorized transport; independent SQL query after that.
    print(json.dumps({"status": report["status"], "series_id": p["series_id"],
                      "witness_file": str(path), "journal_path": report["journal_path"],
                      "cases": [{"case": x["case"], "decision": x["p4_decision"],
                                 "paper_fills": x["paper_fill_count"]}
                                for x in report["cases"]],
                      "cloud_ack": False, "orders": False,
                      "technical_release_proofs_credited": 0},
                     sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
