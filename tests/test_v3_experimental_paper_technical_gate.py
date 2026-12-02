"""No-profit-before-paper is permitted ONLY with actual technical proofs."""
import contextlib
import copy
import hashlib
import io
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from datetime import datetime, timezone
from unittest.mock import Mock, patch

from tools import v3_experimental_paper_technical_gate as technical_gate
from tools.v3_experimental_paper_technical_gate import (
    PROOFS, PROOF_KIND, PROOF_ORIGINS, validate_experimental_paper_packet,
    assess_v3_experimental_source_inventory, BUNDLE_SOURCE, REQUIRED_SOURCE_ANCHORS,
    assess_v3_native_source_import_closure, native_source_closure_readonly_main,
    reconcile_v3_cloud_canary_model_p4_rows,
)
from tools.strategy_successor_gate import ROOT, GATE_FILE, validate_learning_gate


class R7FailedActivationLineageTests(unittest.TestCase):
    """Synthetic unit contracts, never physical or release evidence."""

    def test_exact_fifth_runtime_recovery_is_not_generic_prior_proof_reuse(self):
        g = technical_gate
        binding = {"kind": "V3_SAME_SERIES_RUNTIME_TRANSITION_V1",
                   "series_id": "PAPER-V3-20261124T140152Z",
                   "previous": copy.deepcopy(g._R7_FIFTH_FAILED_RUNTIME),
                   "previous_release_packet_sha256": g._R7_FIFTH_FAILED_RUNTIME_PACKET_SHA256}
        self.assertTrue(g._r7_failed_activation_parent(binding, binding["series_id"]))
        foreign = copy.deepcopy(binding)
        foreign["previous"]["repo_sha"] = "0"*40
        self.assertFalse(g._r7_failed_activation_parent(foreign, binding["series_id"]))
        foreign = copy.deepcopy(binding)
        foreign["previous_release_packet_sha256"] = "0"*64
        self.assertFalse(g._r7_failed_activation_parent(foreign, binding["series_id"]))
        prior = {"same_series_runtime_transition": {
            "kind": binding["kind"], "series_id": binding["series_id"],
            "previous": g._R7_FOURTH_FAILED_ACTIVATION_RUNTIME,
            "next": g._R7_FIFTH_FAILED_RUNTIME,
            "previous_release_packet_sha256": g._R7_FOURTH_FAILED_ACTIVATION_PACKET_SHA256}}
        digest = hashlib.sha256(json.dumps(prior, sort_keys=True, separators=(",", ":"),
                                           allow_nan=False).encode()).hexdigest()
        binding["previous_release_packet_sha256"] = digest
        with patch.object(g, "_R7_FIFTH_FAILED_RUNTIME_PACKET_SHA256", digest):
            self.assertEqual(g._retained_same_series_anchor(prior, binding, binding["series_id"]),
                             g._R7_FAILED_ACTIVATION_ANCHOR)
        self.assertIn("paper_evaluator/v3_paper_minipc_selective_tick_v1.py",
                      g._R7_FIFTH_RECOVERY_REQUIRED_DELTA)

    def test_exact_pr820_scanner_recovery_lineage_and_delta(self):
        g = technical_gate
        series = "PAPER-V3-20261124T140152Z"
        binding = {"kind": "V3_SAME_SERIES_RUNTIME_TRANSITION_V1",
                   "series_id": series,
                   "previous": copy.deepcopy(g._R7_ROUTINE_FIRST_PARENT),
                   "previous_release_packet_sha256": g._R7_ROUTINE_FIRST_PARENT_PACKET}
        self.assertTrue(g._r7_failed_activation_parent(binding, series))
        for key in ("repo_sha", "bundle_sha256", "strategy_sha256", "manifest_sha256"):
            foreign = copy.deepcopy(binding)
            foreign["previous"][key] = "0" * len(foreign["previous"][key])
            self.assertFalse(g._r7_failed_activation_parent(foreign, series))
        foreign = dict(binding, previous_release_packet_sha256="0" * 64)
        self.assertFalse(g._r7_failed_activation_parent(foreign, series))
        self.assertFalse(g._r7_failed_activation_parent(binding, "PAPER-V3-20261125T140152Z"))
        prior = {"same_series_runtime_transition": {
            "kind": binding["kind"], "series_id": series,
            "previous": g._R7_FIFTH_FAILED_RUNTIME,
            "next": g._R7_ROUTINE_FIRST_PARENT,
            "previous_release_packet_sha256": g._R7_FIFTH_FAILED_RUNTIME_PACKET_SHA256}}
        digest = self.digest(prior)
        binding["previous_release_packet_sha256"] = digest
        with patch.object(g, "_R7_ROUTINE_FIRST_PARENT_PACKET", digest):
            self.assertEqual(g._retained_same_series_anchor(prior, binding, series),
                             g._R7_FAILED_ACTIVATION_ANCHOR)
        wrong_prior = copy.deepcopy(prior)
        wrong_prior["same_series_runtime_transition"]["previous_release_packet_sha256"] = "0" * 64
        wrong_digest = self.digest(wrong_prior)
        with patch.object(g, "_R7_ROUTINE_FIRST_PARENT_PACKET", wrong_digest):
            self.assertIsNone(g._retained_same_series_anchor(
                wrong_prior, dict(binding, previous_release_packet_sha256=wrong_digest), series))
        delta = {p: {"previous_sha256": "a" * 64, "next_sha256": "b" * 64}
                 for p in g._R7_SCANNER_RECOVERY_REQUIRED_DELTA | g._R7_ROUTINE_ALLOWED_DELTA}
        self.assertTrue(g._r7_scanner_recovery_delta_allowed(delta))
        relay = "supabase/functions/v3-paper-evidence-relay/index.ts"
        delta[relay] = copy.deepcopy(g._R7_ROUTINE_RELAY_DIAGNOSTIC)
        self.assertTrue(g._r7_scanner_recovery_delta_allowed(delta))
        delta[relay]["next_sha256"] = "0" * 64
        self.assertFalse(g._r7_scanner_recovery_delta_allowed(delta))
        del delta[relay]
        delta["paper_evaluator/v3_paper_position_protection_v1.py"] = {
            "previous_sha256": "a" * 64, "next_sha256": "b" * 64}
        self.assertFalse(g._r7_scanner_recovery_delta_allowed(delta))
        del delta["paper_evaluator/v3_paper_position_protection_v1.py"]
        del delta["paper_evaluator/v3_paper_minipc_native_launcher_v1.py"]
        self.assertFalse(g._r7_scanner_recovery_delta_allowed(delta))

    def setUp(self):
        self.series = "PAPER-V3-20261124T140152Z"
        self.prior = {
            "same_series_runtime_transition": {
                "kind": "V3_SAME_SERIES_RUNTIME_TRANSITION_V1",
                "series_id": self.series,
                "previous": copy.deepcopy(technical_gate._R7_FAILED_ACTIVATION_ANCHOR),
                "next": copy.deepcopy(technical_gate._R7_FAILED_ACTIVATION_RUNTIME),
                "previous_release_packet_sha256": "a" * 64,
                "rollback_bundle_sha256": "b" * 64,
            },
            "paper_only": True,
        }
        self.pin = self.digest(self.prior)
        self.binding = {
            "kind": "V3_SAME_SERIES_RUNTIME_TRANSITION_V1",
            "series_id": self.series,
            "previous": copy.deepcopy(technical_gate._R7_FAILED_ACTIVATION_RUNTIME),
            "previous_release_packet_sha256": self.pin,
        }

    @staticmethod
    def digest(packet):
        return hashlib.sha256(json.dumps(packet, sort_keys=True,
            separators=(",", ":"), allow_nan=False).encode("utf-8")).hexdigest()

    def test_exact_prior_same_series_packet_selects_original_anchor(self):
        with patch.object(technical_gate, "_R7_FAILED_ACTIVATION_PACKET_SHA256", self.pin):
            self.assertTrue(technical_gate._r7_failed_activation_parent(self.binding, self.series))
            self.assertEqual(technical_gate._retained_same_series_anchor(
                self.prior, self.binding, self.series),
                technical_gate._R7_FAILED_ACTIVATION_ANCHOR)

    def test_wrong_packet_digest_series_or_identity_cannot_inherit(self):
        with patch.object(technical_gate, "_R7_FAILED_ACTIVATION_PACKET_SHA256", self.pin):
            changed = copy.deepcopy(self.prior)
            changed["paper_only"] = False
            self.assertIsNone(technical_gate._retained_same_series_anchor(
                changed, self.binding, self.series))
            self.assertIsNone(technical_gate._retained_same_series_anchor(
                self.prior, self.binding, "PAPER-V3-20261125T140152Z"))
            changed_binding = copy.deepcopy(self.binding)
            changed_binding["previous"]["repo_sha"] = "0" * 40
            self.assertIsNone(technical_gate._retained_same_series_anchor(
                self.prior, changed_binding, self.series))

    def test_even_hash_bound_packet_cannot_break_original_anchor(self):
        for changed in ("previous", "next"):
            with self.subTest(changed=changed):
                packet = copy.deepcopy(self.prior)
                packet["same_series_runtime_transition"][changed]["manifest_sha256"] = "0" * 64
                pin = self.digest(packet)
                binding = dict(self.binding, previous_release_packet_sha256=pin)
                with patch.object(technical_gate, "_R7_FAILED_ACTIVATION_PACKET_SHA256", pin):
                    self.assertIsNone(technical_gate._retained_same_series_anchor(
                        packet, binding, self.series))

    def test_historical_marker_cannot_alias_a_same_series_parent(self):
        packet = copy.deepcopy(self.prior)
        packet["historical_proof_reuse"] = "PR699_PR700_EXACT_POSTCAS_REUSE_20261124_V1"
        pin = self.digest(packet)
        binding = dict(self.binding, previous_release_packet_sha256=pin)
        with patch.object(technical_gate, "_R7_FAILED_ACTIVATION_PACKET_SHA256", pin):
            self.assertIsNone(technical_gate._retained_same_series_anchor(
                packet, binding, self.series))

    def test_original_first_rebind_anchor_is_unchanged(self):
        packet = {"historical_proof_reuse": "PR699_PR700_EXACT_POSTCAS_REUSE_20261124_V1"}
        binding = dict(self.binding, previous=technical_gate._R7_FAILED_ACTIVATION_ANCHOR,
                       previous_release_packet_sha256=self.digest(packet))
        self.assertEqual(technical_gate._retained_same_series_anchor(packet, binding, self.series),
                         technical_gate._R7_FAILED_ACTIVATION_ANCHOR)

    def test_recovery_delta_does_not_admit_strategy_or_cloud_changes(self):
        allowed = technical_gate._R7_RECOVERY_ALLOWED_DELTA
        self.assertEqual(technical_gate._R7_RECOVERY_REQUIRED_DELTA, {
            "paper_evaluator/v3_paper_minipc_native_launcher_v1.py",
            "tools/v3-one-time-paper-same-series.ps1",
            "tools/v3_experimental_paper_technical_gate.py",
        })
        self.assertNotIn("paper_evaluator/v3_paper_position_protection_v1.py", allowed)
        self.assertNotIn("supabase/v3-cas-audit-same-series-runtime-rebind-INACTIVE.sql", allowed)


def fixture(root:Path)->dict:
    items=[]
    for key in sorted(PROOFS):
        dest=root/"research"/("proof-"+key.lower()+".json")
        dest.parent.mkdir(parents=True,exist_ok=True)
        originals=[]
        # Synthetic unit envelope exercises the *structure* of a proof;
        # never represent this helper as a true Mini-PC/Cloud E2E success.
        for origin in sorted(PROOF_ORIGINS[key]):
            oid=f"test-contract/{origin}/{key}"
            record={"source_id":oid,"observed_at_utc":"2026-10-13T09:30:00Z",
                    "source_status":"ACK_READBACK_AVAILABLE"}
            if key=="V3_REAL_MODEL_COIN_PIT_P4_INPUT_E2E" and origin=="MINIPC_PHYSICAL":
                # Contract fixtures only. These literal hashes/flags are NOT
                # physical ACK, Cloud receipt or evidence of a real model BUY.
                def writer(case,cid,p4_result,fill_result,fill_count):
                    return {
                        "case":case,"series_id":"PAPER-V3-CANARY-TEST-001",
                        "candidate_id":cid,
                        "execution_kind":"PHYSICAL_MINIPC_OFFLINE_MODEL_STUB",
                        "p4_decision":p4_result,
                        "paper_fill_result":fill_result,
                        "paper_fill_count":fill_count,
                        "paper_scout_eur":50,
                        "paper_entry_taker_fee_eur":0.30,
                        "p4_known_at_utc":"2026-10-13T09:30:00Z",
                        "paper_fill_known_at_utc":"2026-10-13T09:30:01Z",
                        "original_native_owner_lock_verified":True,
                        "disk_ledger_readback_verified":True,
                        "no_real_orders":True,
                        "no_provider_model_http_in_dryrun":True,
                        "v2r4_runtime_unchanged":True,
                        "p4_record_sha256":("d" if case=="POSITIVE_BUY_SCOUT" else "c")*64,
                        "native_journal_record_sha256":(
                            "e" if case=="POSITIVE_BUY_SCOUT" else "f")*64,
                    }
                record.update({
                    # An original physical observation cannot predate the
                    # underlying real 16 October model/P4 event.
                    "observed_at_utc":"2026-10-19T09:32:00Z",
                    "original_model_p4_readback":{
                        "model_http_attempts_reserved":1,
                        "model_http_retries":0,
                        "p4_decision":"WAIT",
                        "source_pit_complete":True,
                        "no_real_orders":True,
                        "model_response_id":"CI_REAL_RESPONSE_ID_SHAPE_ONLY",
                        "original_pit_sha256":"a"*64,
                        "original_p4_receipt_sha256":"b"*64,
                        "original_series_id":"PAPER-V3-CANARY-ONESHOT-20261016",
                        "original_candidate_id":"20261016-190002-TIA-EUR-r17497221611485",
                        "original_event_key":"FRESHRECHECK",
                        "model_response_known_at_utc":"2026-10-16T19:04:48.008903Z",
                        "p4_known_at_utc":"2026-10-16T19:04:48.020750Z",
                    },
                    "native_paper_writer_dryrun_cases":[
                        writer("POSITIVE_BUY_SCOUT","CI-BUY-SCOUT-ONE",
                               "BUY_SCOUT","PAPER_FILLED",1),
                        writer("NEGATIVE_REJECT","CI-REJECT-ONE",
                               "REJECT","NO_PAPER_FILL",0),
                    ],
                })
            if key=="V3_REAL_MODEL_COIN_PIT_P4_INPUT_E2E" and origin=="SUPABASE_CLOUD":
                # Production original can only authenticate the real model/P4
                # TIA WAIT source, never the separate synthetic BUY fixture.
                record.update({
                    "cloud_project_id":"nlgzjmqgwueojlyqmoru",
                    "observed_at_utc":"2026-10-19T09:32:00Z",
                    "read_only":True,
                    "cloud_cas_performed":False,
                    "active_paper_series_changed":False,
                    "v2r4_live_strategy_modified":False,
                    "independent_original_receipt_query":True,
                    "same_event_id_reread_no_duplicate_verified":True,
                    "original_model_response_id":"CI_REAL_RESPONSE_ID_SHAPE_ONLY",
                    "original_model_p4_receipt_sha256":"b"*64,
                    "original_model_series_id":"PAPER-V3-CANARY-ONESHOT-20261016",
                    "original_model_candidate_id":"20261016-190002-TIA-EUR-r17497221611485",
                    "original_model_event_key":"FRESHRECHECK",
                    "original_model_response_known_at_utc":"2026-10-16T19:04:48.008903Z",
                    "original_p4_known_at_utc":"2026-10-16T19:04:48.020750Z",
                })
            if key=="V3_REAL_MODEL_COIN_PIT_P4_INPUT_E2E" and origin=="SUPABASE_SANDBOX":
                # An already witnessed historical 16/16 synthetic journal
                # readback from the separate PAUSED/revoked sandbox.
                record.update({
                    "cloud_project_id":"zxyhunwpviafyxyqysne",
                    "observed_at_utc":"2026-10-13T09:32:00Z",
                    "read_only":True,
                    "cloud_cas_performed":False,
                    "active_paper_series_changed":False,
                    "v2r4_live_strategy_modified":False,
                    "historical_independent_original_query_previously_completed":True,
                    "fresh_sandbox_network_access":False,
                    "synthetic_offline_fixtures_only":True,
                    "original_synthetic_event_count":16,
                    "original_historical_join_sha256":
                        "a5f9660f96fd714447566607539d1a05ce700fdab0a779cc457b746dc7dd25d1",
                    "same_event_id_reread_no_duplicate_verified":True,
                    "paper_writer_dryrun_case_readbacks":[
                        {"case":"POSITIVE_BUY_SCOUT",
                         "series_id":"PAPER-V3-CANARY-TEST-001",
                         "candidate_id":"CI-BUY-SCOUT-ONE",
                         "p4_decision":"BUY_SCOUT",
                         "p4_record_sha256":"d"*64,
                         "native_journal_record_sha256":"e"*64,
                         "paper_fill_count":1,"paper_fill_result":"PAPER_FILLED",
                         "cloud_query_readback_verified":True,
                         "orders":False,"real_money_actions":False},
                        {"case":"NEGATIVE_REJECT",
                         "series_id":"PAPER-V3-CANARY-TEST-001",
                         "candidate_id":"CI-REJECT-ONE",
                         "p4_decision":"REJECT",
                         "p4_record_sha256":"c"*64,
                         "native_journal_record_sha256":"f"*64,
                         "paper_fill_count":0,"paper_fill_result":"NO_PAPER_FILL",
                         "cloud_query_readback_verified":True,
                         "orders":False,"real_money_actions":False},
                    ],
                })
            if key=="V3_FAIL_CLOSED_STOP_STAGE2_FEE_WAIT_CONTRACT" and origin=="MINIPC_PHYSICAL":
                record.update({
                    "paper_scout_eur":50,"paper_stage2_eur":50,
                    "taker_fee_pct_each_side":0.6,
                    "paper_entry_fee_eur":0.30,
                })
                for chk in (
                    "stop_below_current_ask_tested",
                    "stage2_above_current_ask_and_ttl_tested",
                    "taker_fee_roundtrip_spread_slippage_counted_tested",
                    "invalid_stop_or_stage2_never_creates_fill_tested",
                    "negative_net_edge_never_creates_fill_tested",
                    "wait_trigger_no_buy_without_new_full_model_p4_tested",
                    "missing_response_id_quarantined_tested",
                    "p4_buy_without_durable_fill_quarantined_tested",
                    "interrupted_http_reservation_never_retried_tested",
                    "duplicate_child_episode_never_bought_twice_tested",
                    "no_real_orders_tested",
                ):
                    record[chk]=True
            if key=="V3_JOURNAL_REASONS_ERRORS_6H24H_FOLLOWUP_CENSURE":
                # Structural fixture only; these flags are NEVER real host ACKs.
                record.update({
                    "witnessed_v3_series_id":"PAPER-V3-CANARY-ONESHOT-20261016",
                    "witnessed_v3_candidate_id":"20261016-190002-TIA-EUR-r17497221611485",
                })
                if origin=="MINIPC_PHYSICAL":
                    record.update({
                        "original_v3_single_writer_wait_tick_tested":True,
                        "valid_closed_5m_wait_observation_within_ttl_tested":True,
                        "missing_or_late_wait_ticks_become_unknown_tested":True,
                        "trigger_requires_fresh_full_model_and_p4_tested":True,
                        "no_buy_wait_reject_skip_unknown_followup_routing_tested":True,
                        "prospective_closed_1m_no_historical_backfill_tested":True,
                        "followup_6h24h72h_and_gap_censor_logic_tested":True,
                        "old_v2r4_aftercare_separate_series_preserved_tested":True,
                    })
                if origin=="SUPABASE_CLOUD":
                    record.update({
                        "v3_wait_recheck_expiry_original_readback_verified":True,
                        "v3_no_buy_followup_original_journal_readback_verified":True,
                        "missingness_never_claimed_as_zero_pnl_verified":True,
                        "old_v2r4_aftercare_remains_original_series_verified":True,
                    })
            if key=="V3_SINGLE_WRITER_FENCE_CLOUD_CAS_DRYRUN":
                record.update({
                    "expected_predecessor_series_id":"PAPER-V2R4-20261009T110135Z",
                    "proposed_successor_series_id":"PAPER-V3-EXPERIMENTAL-TEST-001",
                    "dry_run_only":True,
                    "expected_old_repo_sha":"d8b35a8ec2e6f392f219b1c36cad95f3ad629b64",
                    "proposed_v3_repo_sha":"c"*40,
                    "proposed_v3_bundle_sha256":"a"*64,
                    "proposed_v3_strategy_sha256":"b"*64,
                })
                if origin=="MINIPC_PHYSICAL":
                    record.update({
                        "physical_writer_fence_dry_run_passed":True,
                        "new_v3_writer_started":False,
                        "v2r4_live_strategy_modified":False,
                        "precommit_original_backup_verified":True,
                        "precommit_restore_only_before_cloud_commit_tested":True,
                        "old_followups_retained_on_original_series_tested":True,
                        "old_followup_owner_running_after_cutover_tested":True,
                        "old_supervisor_intake_rearm_fence_tested":True,
                    })
                if origin=="SUPABASE_CLOUD":
                    record.update({
                        "single_active_unique_index_present":True,
                        "expected_predecessor_cas_dry_run_passed":True,
                        "v2r4_only_rotation_not_invoked":True,
                        "active_paper_series_changed":False,
                        "phase":"CLOUD_COMMIT_NOT_ATTEMPTED",
                        "active_paper_series":[{
                            "series_id":"PAPER-V2R4-20261009T110135Z",
                            "status":"active"}],
                        "stale_predecessor_cas_rejected_tested":True,
                        "ambiguous_cloud_outcome_quarantines_both_tested":True,
                        "postcommit_no_predecessor_restart_tested":True,
                        "closed_old_series_followup_update_accepted_tested":True,
                        "closed_old_series_trade_exit_update_accepted_tested":True,
                        "closed_old_series_new_intake_rejected_tested":True,
                    })
            if key=="V3_MINIPC_SUPERVISOR_STOP_START_ROLLBACK" and origin=="MINIPC_PHYSICAL":
                record.update({
                    "original_task_identity_and_source_pins_verified":True,
                    "stop_only_candidates_wait_lifecycle_continues":True,
                    "unknown_python_worker_blocks_unclassified":True,
                    "admin_shell_path_reference_not_worker":True,
                    "interrupted_marker_transition_preserves_armed_backup":True,
                    "atomic_marker_repair_has_verified_backup":True,
                    "partial_restore_keeps_fence_until_actual_worker_ack":True,
                    "both_original_worker_heartbeats_advance_after_restart":True,
                    "supervisor_healthy_after_marker_removed":True,
                    "cloudsync_returns_active_original_no_network_hold_cleared":True,
                    "no_v3_cas_or_real_money_actions":True,
                    "final_fence_state":"ABSENT",
                    "restore_boundary":"PRECOMMIT_ORIGINAL_ONLY",
                    "recovery_ack_kind":"REAL_MINIPC_POST_RESTORE_READBACK",
                })
            canonical=json.dumps(record,sort_keys=True,separators=(",",":")).encode()
            originals.append({"origin":origin,"original_id":oid,
                 "original_record":record,
                 "original_sha256":hashlib.sha256(canonical).hexdigest()})
        dest.write_text(json.dumps({"kind":PROOF_KIND,"proof_id":key,
                          "source_originals":originals},sort_keys=True),
                        encoding="utf-8")
        items.append({"id":key,"status":"VERIFIED_PHYSICAL_OR_CLOUD_E2E",
                      "evidence_path":dest.relative_to(root).as_posix(),
                      "sha256":hashlib.sha256(dest.read_bytes()).hexdigest()})
    return {"kind":"SUCCESSOR_STRATEGY_CAUSAL_RELEASE_EVIDENCE_V1",
            "strategy_revision":"V3-PAPER-EXPERIMENTAL-001",
            "paper_phase":"EXPERIMENTAL_PAPER_ONLY",
            "status":"READY_WITH_EXPLICIT_EXPERIMENTAL_PAPER_APPROVAL",
            "paper_only":True,"real_money_actions":False,
            "automatic_activation":False,
            "explicit_human_release_decision":"APPROVED_EXPERIMENTAL_PAPER",
            "code_fingerprint_sha256":"a"*64,
            "strategy_fingerprint_sha256":"b"*64,
            "economic_alpha_claimed":False,
            "post_experiment_promotion_requires_economic_gate":True,
            "physical_single_writer_cutover_dry_run_passed":True,
            "physical_single_writer_cutover_ack_obtained":False,
            "fixed_api_cost_limit_user_authorized":True,
            "bounded_research_scope":{
              "max_candidates":100,"max_model_http_attempts_including_retries":200,
              "max_observation_days":14,"deduplicate_pair_clock":True,
              "mandatory_real_6h_24h_and_censored_followups":True,
              "stop_when_budget_exhausted":True},
            "frozen_execution_risk":{
              "taker_pct_each_side":0.6,"scout_eur":50,"stage2_eur":50,
              "kraken_online_spot_eur":True,"true_pit_1m5m15m_atr_stop":True,
              "full_model_decision_before_any_paper_buy":True,
              "stop_stage2_spread_slippage_required":True,
              "no_real_orders":True,"no_h3_h6_auto_activation":True},
            "experimental_paper_technical_proofs":items,
            "prospective_feasibility":{"evaluated_candidates":0,"valid_buy_scouts":0}}


class ExperimentalV3PaperTechnicalReleaseTests(unittest.TestCase):
    def test_prepare_destination_delta_keeps_only_exact_proof_source_equivalence(self):
        root = Path(__file__).resolve().parents[1]
        stage_source = (root / "tools/stage-minipc-v3-paper-inactive.ps1").read_text(encoding="utf-8")
        operator_list = stage_source.split("$operatorSource=@(", 1)[1].split(")", 1)[0]
        paths = set(re.findall(r"'([^']+)'", operator_list))
        paths.update(("paper_context.py", BUNDLE_SOURCE, "supabase/functions/v3-paper-evidence-relay/index.ts"))
        for package in ("paper_evaluator", "market_data"):
            paths.update(file.relative_to(root).as_posix() for file in (root / package).glob("*.py")
                         if re.fullmatch(r"[A-Za-z0-9_]+\.py", file.name))
        closure = assess_v3_native_source_import_closure(root)
        paths.update(row[0] for row in closure["candidate_transitive_files"])
        inventory = {name: hashlib.sha256((root / name).read_bytes()).hexdigest() for name in paths}
        with tempfile.TemporaryDirectory() as temp:
            stage = Path(temp) / "Staging" / "V3Paper-INACTIVE-aaaaaaaaaaaa"
            (stage / "tools").mkdir(parents=True)
            gate_name = "tools/v3_experimental_paper_technical_gate.py"
            (stage / gate_name).write_bytes((root / gate_name).read_bytes())
            executable = stage / "offline-python-fixture"
            fixture = b"offline synthetic executable"
            executable.write_bytes(fixture)
            digest = hashlib.sha256

            def offline_sha256(data):
                # Keep all source and inventory checks real. CI has no Originalhost Python executable.
                if data == fixture:
                    return Mock(**{"hexdigest.return_value":
                        "72b29481593c5da37c99248c82777fbfb56217ea7809b771bc760d0a9ecb179b"})
                return digest(data)

            def pins():
                (stage / "v3-paper-inactive-source-manifest.json").write_text(json.dumps({
                    "source_git_sha": "a" * 40,
                    "source_manifest": [{"relative_path": name, "sha256": value}
                                        for name, value in inventory.items()],
                }), encoding="utf-8")
                return technical_gate._pr692_original_proof_pins(pr699=True)

            with patch.object(technical_gate, "__file__", str(stage / gate_name)), \
                 patch.object(technical_gate.sys, "executable", str(executable)), \
                 patch.object(technical_gate.hashlib, "sha256", side_effect=offline_sha256):
                # The new state-based resume operator has changed bytes.
                # Historical PR699 six-proof inheritance MUST reject that
                # modified source until independently admitted for release.
                original_release = "ff87d03c3f67155a6e2354f32eaed6978f0ab9a2d3fb37bd621b280b773be3ef"
                original_cas = "0056eeb0415fa3ca68ba2c70a103a6f48a6f82ab137afb9abf6d0aed7e3fb603"
                cas_path = "supabase/v3-experimental-paper-atomic-cas-INACTIVE-20261013.sql"
                current_release = inventory["tools/v3-one-time-paper-release.ps1"]
                current_cas = inventory[cas_path]
                self.assertNotEqual(current_release, original_release)
                self.assertNotEqual(current_cas, original_cas)
                self.assertIsNone(pins())
                # Historical proof claims are immutable: the original
                # adapter and its exact archived fingerprint remain in place.
                # No new operator/SQL source may silently inherit them.
                adapter_source = (root / gate_name).read_text(encoding="utf-8")
                self.assertIn(original_release, adapter_source)
                self.assertIn("60230cbf8fd6b4babdb9d26cf3fea56aa80ee1ee39babbc3b065e35b51f776a8", adapter_source)
                inventory["tools/v3-one-time-paper-release.ps1"] = original_release
                inventory[cas_path] = original_cas
                # The current staged inventory is NOT the archived original
                # stage, so it must remain closed until a new owner admission.
                self.assertIsNone(pins())
                inventory["tools/v3-one-time-paper-release.ps1"] = current_release
                inventory[cas_path] = current_cas
                self.assertIsNone(pins())
                for name in ("tools/v3-one-time-paper-release.ps1", "paper_context.py",
                             "tools/v3-one-time-release.ps1",
                             "supabase/v3-cas-audit-stage4-followup-release.sql"):
                    with self.subTest(name=name):
                        original = inventory[name]
                        inventory[name] = "0" * 64
                        self.assertIsNone(pins())
                        inventory[name] = original

    def test_current_v2r4_unchanged_and_no_v3_evidence_is_blocked(self):
        self.assertEqual(validate_learning_gate(ROOT,
            active_revision="V2R4-RELEASE-CANDIDATE-2026-10-05-TIMING-ISOLATION"),[])
        x=validate_learning_gate(ROOT,active_revision="V3-PAPER-EXPERIMENTAL-001")
        self.assertTrue(any("NEW_STRATEGY_BLOCKED" in e for e in x))

    def test_experimental_paper_technical_release_not_alpha(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            p=root/GATE_FILE
            p.parent.mkdir(parents=True,exist_ok=True)
            p.write_text((ROOT/GATE_FILE).read_text("utf-8"),encoding="utf-8")
            evidence=fixture(root)
            self.assertEqual(validate_learning_gate(root,"V3-PAPER-EXPERIMENTAL-001",
                                                    evidence),[])
            # NO requirement to invent a profitable BUY before a Paper experiment.
            self.assertEqual(evidence["prospective_feasibility"]["valid_buy_scouts"],0)
            self.assertFalse(evidence["economic_alpha_claimed"])
            self.assertFalse(evidence["physical_single_writer_cutover_ack_obtained"])
            # The later economic promotion path remains separate and strict.
            normal=copy.deepcopy(evidence)
            normal["paper_phase"]="ECONOMIC_PROMOTION"
            x=validate_learning_gate(root,"V3-PAPER-EXPERIMENTAL-001",normal)
            self.assertTrue(any("NEW_STRATEGY_BLOCKED" in e for e in x))

    def test_free_rule_route_requires_zero_http_and_independent_originals(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            packet=fixture(root)
            packet["primary_decision_route"]="FREE_RULE_P4"
            packet["fixed_api_cost_limit_user_authorized"]=False
            packet["bounded_research_scope"]["max_model_http_attempts_including_retries"]=0
            packet["frozen_execution_risk"]["full_rule_p4_decision_before_any_paper_buy"]=True
            del packet["frozen_execution_risk"]["full_model_decision_before_any_paper_buy"]
            risk_item=next(row for row in packet["experimental_paper_technical_proofs"]
                           if row["id"]=="V3_FAIL_CLOSED_STOP_STAGE2_FEE_WAIT_CONTRACT")
            risk_path=root/risk_item["evidence_path"]
            risk_envelope=json.loads(risk_path.read_bytes())
            risk_original=risk_envelope["source_originals"][0]
            risk_original["original_record"].update(
                wait_trigger_no_buy_without_new_full_rule_p4_tested=True,
                missing_rule_p4_quarantined_tested=True,
                rule_route_rejected_provider_inputs_tested=True)
            risk_original["original_sha256"]=hashlib.sha256(
                json.dumps(risk_original["original_record"],sort_keys=True,separators=(",",":")).encode()).hexdigest()
            risk_path.write_text(json.dumps(risk_envelope),encoding="utf-8")
            risk_item["sha256"]=hashlib.sha256(risk_path.read_bytes()).hexdigest()
            item=next(row for row in packet["experimental_paper_technical_proofs"]
                      if row["id"]=="V3_REAL_MODEL_COIN_PIT_P4_INPUT_E2E")
            path=root/item["evidence_path"]
            envelope=json.loads(path.read_text())
            by_origin={row["origin"]:row["original_record"] for row in envelope["source_originals"]}
            host=by_origin["MINIPC_PHYSICAL"]
            del host["original_model_p4_readback"]
            cloud=by_origin["SUPABASE_CLOUD"]
            for key in list(cloud):
                if key.startswith("original_model_"):
                    del cloud[key]
            sandbox=by_origin["SUPABASE_SANDBOX"]
            sandbox["independent_original_receipt_query"]=True
            for row in (host,sandbox):
                for pin in ("code_fingerprint_sha256","strategy_fingerprint_sha256"):
                    row[pin]=packet[pin]
            cases=host["native_paper_writer_dryrun_cases"]
            remote_cases=sandbox["paper_writer_dryrun_case_readbacks"]
            def canonical(row):
                return json.dumps(row,sort_keys=True,separators=(",",":")).encode()
            for case,remote in zip(cases,remote_cases,strict=True):
                case["execution_kind"]="PHYSICAL_MINIPC_FREE_RULE"
                case["original_pit_sha256"]="1"*64
                base={key:case[key] for key in ("series_id","candidate_id")}
                base.update(kind="V3_EXPERIMENTAL_PAPER_CANDIDATE_EVENT_V1", pair="TIA-EUR",
                            revision=packet["strategy_revision"],event_key="SCANNER",
                            event_time_utc="2026-10-13T09:29:00Z",
                            known_at_utc=case["p4_known_at_utc"],orders=False,real_money_actions=False)
                request=dict(base,phase="MODEL_REQUEST",result="SKIP",data={
                    "source_status":"FREE_RULE_V3_P4_NO_MODEL","model_http_attempts_reserved":0})
                p4=dict(base,phase="P4_VALIDATION",result=case["p4_decision"],data={
                    "rule_based_primary":True,"model_http_requests":0,"p4_decision":case["p4_decision"],
                    "p4_status":"FULL_BUY_SCOUT_CONTRACT_VALIDATED_OFFLINE_NOT_RELEASE_EVIDENCE",
                    "validated_stop_eur":9,"ask_eur":10,"validated_stage2_eur":11,"total_cost_pct":1.4})
                case.update(rule_request=request,rule_p4=p4,
                    rule_request_sha256=hashlib.sha256(canonical(request)+b"\n").hexdigest(),
                    p4_record_sha256=hashlib.sha256(canonical(p4)+b"\n").hexdigest())
                for key in ("rule_request_sha256","original_pit_sha256","p4_record_sha256"):
                    remote[key]=case[key]
            def validate():
                for row in envelope["source_originals"]:
                    row["original_sha256"]=hashlib.sha256(canonical(row["original_record"])).hexdigest()
                path.write_bytes(canonical(envelope))
                item["sha256"]=hashlib.sha256(path.read_bytes()).hexdigest()
                return validate_experimental_paper_packet(root,packet["strategy_revision"],packet)

            self.assertEqual(validate(),[])
            packet["bounded_research_scope"]["max_model_http_attempts_including_retries"]=1
            self.assertTrue(any("max_model_http_attempts" in e for e in validate()))
            packet["bounded_research_scope"]["max_model_http_attempts_including_retries"]=0
            case=cases[0]
            case["rule_p4"]["data"]["model_http_requests"]=1
            case["p4_record_sha256"]=hashlib.sha256(canonical(case["rule_p4"])+b"\n").hexdigest()
            remote_cases[0]["p4_record_sha256"]=case["p4_record_sha256"]
            self.assertTrue(any("zero provider" in e for e in validate()))
            case["rule_p4"]["data"]["model_http_requests"]=0
            case["p4_record_sha256"]=hashlib.sha256(canonical(case["rule_p4"])+b"\n").hexdigest()
            remote_cases[0]["p4_record_sha256"]=case["p4_record_sha256"]
            remote_cases[0]["rule_request_sha256"]="0"*64
            self.assertTrue(any("request/PIT digest mismatch" in e for e in validate()))

            remote_cases[0]["rule_request_sha256"]=case["rule_request_sha256"]
            from paper_evaluator.v3_paper_minipc_one_candidate_v1 import CONTROLLED_BUY_CANDIDATE_ID
            for host_case, remote in zip(cases, remote_cases, strict=True):
                host_case["series_id"]=remote["series_id"]="PAPER-V3-CANARY-PRECAS-FREE-0123456789AB"
                if host_case is case:
                    host_case["candidate_id"]=remote["candidate_id"]=CONTROLLED_BUY_CANDIDATE_ID
                for key in ("rule_request","rule_p4"):
                    host_case[key].update(series_id=host_case["series_id"],
                                          candidate_id=host_case["candidate_id"])
                for key, digest_key in (("rule_request","rule_request_sha256"),
                                        ("rule_p4","p4_record_sha256")):
                    host_case[digest_key]=remote[digest_key]=hashlib.sha256(
                        canonical(host_case[key])+b"\n").hexdigest()
            self.assertTrue(any("controlled BUY fixture" in e for e in validate()))
            case["input_origin"]="CONTROLLED_TECHNICAL_BUY_V1"
            remote_cases[0]["input_origin"]=case["input_origin"]
            self.assertTrue(any("real Scanner/PIT REJECT" in e for e in validate()))
            cases[1]["input_origin"]="ORIGINAL_SCANNER_PIT_V1"
            self.assertTrue(any("input provenance mismatch" in e for e in validate()))
            remote_cases[1]["input_origin"]=cases[1]["input_origin"]
            self.assertEqual(validate(),[])

    def test_missing_one_real_proof_wrong_hash_budget_approval_always_blocks(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            base=fixture(root)
            mods=[
                lambda d:d["experimental_paper_technical_proofs"].pop(),
                lambda d:d["experimental_paper_technical_proofs"][0].update(status="MOCK_ONLY"),
                lambda d:d["experimental_paper_technical_proofs"][0].update(sha256="0"*64),
                lambda d:d["experimental_paper_technical_proofs"][0].update(evidence_path="../secret"),
                lambda d:d["experimental_paper_technical_proofs"].append(
                    copy.deepcopy(d["experimental_paper_technical_proofs"][0])),
                lambda d:d.update(fixed_api_cost_limit_user_authorized=False),
                lambda d:d.update(explicit_human_release_decision="SILENT_AUTO_APPROVED"),
                lambda d:d.update(physical_single_writer_cutover_dry_run_passed=False),
                lambda d:d.update(physical_single_writer_cutover_ack_obtained=True),
                lambda d:d.update(real_money_actions=True),
                lambda d:d.update(paper_only=False),
                lambda d:d.update(automatic_activation=True),
                lambda d:d.update(economic_alpha_claimed=True),
                lambda d:d.update(code_fingerprint_sha256="test-not-a-sha"),
                lambda d:d["bounded_research_scope"].update(max_candidates=0),
                lambda d:d["bounded_research_scope"].update(max_observation_days=999),
                lambda d:d["bounded_research_scope"].update(
                    max_model_http_attempts_including_retries=1001),
                lambda d:d["bounded_research_scope"].update(
                    mandatory_real_6h_24h_and_censored_followups=False),
                lambda d:d["frozen_execution_risk"].update(taker_pct_each_side=0),
                lambda d:d["frozen_execution_risk"].update(
                    full_model_decision_before_any_paper_buy=False),
                lambda d:d["frozen_execution_risk"].update(no_real_orders=False),
                lambda d:d.update(strategy_revision="OLD_V2R4"),
            ]
            for m in mods:
                d=copy.deepcopy(base);m(d)
                self.assertTrue(
                    validate_experimental_paper_packet(root,"V3-PAPER-EXPERIMENTAL-001",d),
                    m)

    def test_evidence_fixture_paths_are_posix_and_backslashes_stay_rejected(self):
        # Release proof paths are canonical repository-relative POSIX paths.
        # pathlib stringification produces backslashes on Windows, causing
        # false invalid-path failures in otherwise valid synthetic fixtures.
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            packet=fixture(root)
            paths=[item["evidence_path"]
                   for item in packet["experimental_paper_technical_proofs"]]
            self.assertEqual(len(paths),len(PROOFS))
            self.assertTrue(all(p.startswith("research/") and "\\\\" not in p
                                for p in paths))
            self.assertEqual(validate_experimental_paper_packet(
                root,"V3-PAPER-EXPERIMENTAL-001",packet),[])
            bad=copy.deepcopy(packet)
            bad["experimental_paper_technical_proofs"][0]["evidence_path"]=(
                paths[0].replace("/", "\\\\"))
            self.assertTrue(validate_experimental_paper_packet(
                root,"V3-PAPER-EXPERIMENTAL-001",bad))

    def test_six_dummy_hash_correct_files_never_count_as_physical_e2e(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            evidence=fixture(root)
            for row in evidence["experimental_paper_technical_proofs"]:
                target=root/row["evidence_path"]
                target.write_text(json.dumps({"real_e2e_fixture_only":True}))
                row["sha256"]=hashlib.sha256(target.read_bytes()).hexdigest()
            self.assertTrue(validate_experimental_paper_packet(
                root,"V3-PAPER-EXPERIMENTAL-001",evidence))

    def test_original_content_tampering_and_missing_cloud_role_fail_closed(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            base=fixture(root)
            row=next(x for x in base["experimental_paper_technical_proofs"]
                     if x["id"]=="V3_SINGLE_WRITER_FENCE_CLOUD_CAS_DRYRUN")
            target=root/row["evidence_path"]
            valid_proof=json.loads(target.read_text("utf-8"))
            for modifier in (
                lambda proof: proof["source_originals"][0]
                    ["original_record"].update(source_status="FORGED"),
                lambda proof: proof.update(source_originals=[
                    x for x in proof["source_originals"]
                    if x["origin"]!="SUPABASE_CLOUD"]),
                lambda proof: proof.update(proof_id="WRONG_PROOF_ID"),
            ):
                proof=json.loads(target.read_text("utf-8"))
                modifier(proof)
                target.write_text(json.dumps(proof,sort_keys=True))
                row["sha256"]=hashlib.sha256(target.read_bytes()).hexdigest()
                self.assertTrue(validate_experimental_paper_packet(
                    root,"V3-PAPER-EXPERIMENTAL-001",base))
                target.write_text(json.dumps(valid_proof,sort_keys=True))
                row["sha256"]=hashlib.sha256(target.read_bytes()).hexdigest()

    def test_first_two_existing_proofs_reject_mismatched_positive_negative_and_costs(self):
        # Hash-correct synthetic claims alone cannot replace independent
        # physical-source review. This tests mandatory content boundaries.
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            packet=fixture(root)
            required=(
                "V3_REAL_MODEL_COIN_PIT_P4_INPUT_E2E",
                "V3_FAIL_CLOSED_STOP_STAGE2_FEE_WAIT_CONTRACT",
            )
            variants={
                required[0]:[
                    lambda h:h["original_model_p4_readback"].update(
                        model_http_attempts_reserved=2),
                    lambda h:h["original_model_p4_readback"].update(
                        model_response_id=""),
                    lambda h:h["native_paper_writer_dryrun_cases"][0].update(
                        paper_fill_count=0),
                    lambda h:h["native_paper_writer_dryrun_cases"][0].update(
                        paper_fill_result="NO_PAPER_FILL"),
                    lambda h:h["native_paper_writer_dryrun_cases"][0].update(
                        paper_entry_taker_fee_eur=0.0),
                    lambda h:h["native_paper_writer_dryrun_cases"][1].update(
                        paper_fill_count=1),
                    lambda h:h["native_paper_writer_dryrun_cases"][1].update(
                        candidate_id="CI-BUY-SCOUT-ONE"),
                    lambda h:h["native_paper_writer_dryrun_cases"][0].update(
                        paper_fill_known_at_utc="2026-10-13T09:29:00Z"),
                    lambda h:h["native_paper_writer_dryrun_cases"][0].update(
                        disk_ledger_readback_verified=False),
                    lambda h:h["native_paper_writer_dryrun_cases"][0].update(
                        no_real_orders=False),
                    lambda h:h["native_paper_writer_dryrun_cases"][0].update(
                        native_journal_record_sha256="not-a-physical-hash"),
                ],
                required[1]:[
                    lambda h:h.update(paper_scout_eur=100),
                    lambda h:h.update(paper_stage2_eur=0),
                    lambda h:h.update(taker_fee_pct_each_side=0.0),
                    lambda h:h.update(paper_entry_fee_eur=0),
                    lambda h:h.update(negative_net_edge_never_creates_fill_tested=False),
                    lambda h:h.update(p4_buy_without_durable_fill_quarantined_tested=None),
                    lambda h:h.update(interrupted_http_reservation_never_retried_tested=False),
                    lambda h:h.update(wait_trigger_no_buy_without_new_full_model_p4_tested=False),
                ],
            }
            for proof_id in required:
                row=next(x for x in packet["experimental_paper_technical_proofs"]
                         if x["id"]==proof_id)
                path=root/row["evidence_path"]
                valid=json.loads(path.read_text("utf-8"))
                for modifier in variants[proof_id]:
                    with self.subTest(proof_id=proof_id,modifier=repr(modifier)):
                        broken=copy.deepcopy(valid)
                        host=next(item for item in broken["source_originals"]
                                  if item["origin"]=="MINIPC_PHYSICAL")
                        modifier(host["original_record"])
                        original=json.dumps(host["original_record"],sort_keys=True,
                                            separators=(",",":")).encode()
                        host["original_sha256"]=hashlib.sha256(original).hexdigest()
                        path.write_text(json.dumps(broken,sort_keys=True))
                        row["sha256"]=hashlib.sha256(path.read_bytes()).hexdigest()
                        self.assertTrue(validate_experimental_paper_packet(
                            root,"V3-PAPER-EXPERIMENTAL-001",packet),
                            "invalid original model/positive-negative Paper dryrun must block")
                path.write_text(json.dumps(valid,sort_keys=True))
                row["sha256"]=hashlib.sha256(path.read_bytes()).hexdigest()
            self.assertEqual(validate_experimental_paper_packet(
                root,"V3-PAPER-EXPERIMENTAL-001",packet),[])

    def test_first_proof_requires_independently_read_same_cloud_paper_rows(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            packet=fixture(root)
            row=next(x for x in packet["experimental_paper_technical_proofs"]
                     if x["id"]=="V3_REAL_MODEL_COIN_PIT_P4_INPUT_E2E")
            path=root/row["evidence_path"]
            valid=json.loads(path.read_text("utf-8"))
            changes=[
                lambda p:p.update(source_originals=[
                    x for x in p["source_originals"] if x["origin"]!="SUPABASE_CLOUD"]),
                lambda p:p.update(source_originals=[
                    x for x in p["source_originals"] if x["origin"]!="SUPABASE_SANDBOX"]),
                lambda p:next(x for x in p["source_originals"]
                              if x["origin"]=="SUPABASE_SANDBOX")["original_record"].update(
                                  historical_independent_original_query_previously_completed=False),
                lambda p:next(x for x in p["source_originals"]
                              if x["origin"]=="SUPABASE_SANDBOX")["original_record"].update(
                                  original_model_response_id="ANOTHER_RESPONSE"),
                lambda p:next(x for x in p["source_originals"]
                              if x["origin"]=="SUPABASE_SANDBOX")["original_record"].update(
                                  observed_at_utc="2026-10-13T09:29:59Z"),
                lambda p:next(x for x in p["source_originals"]
                              if x["origin"]=="SUPABASE_SANDBOX")["original_record"]
                              ["paper_writer_dryrun_case_readbacks"][0].update(
                                  paper_fill_count=0),
                lambda p:next(x for x in p["source_originals"]
                              if x["origin"]=="SUPABASE_SANDBOX")["original_record"]
                              ["paper_writer_dryrun_case_readbacks"][1].update(
                                  native_journal_record_sha256="9"*64),
                lambda p:next(x for x in p["source_originals"]
                              if x["origin"]=="SUPABASE_SANDBOX")["original_record"]
                              ["paper_writer_dryrun_case_readbacks"][1].update(
                                  real_money_actions=True),
            ]
            for change in changes:
                with self.subTest(change=repr(change)):
                    altered=copy.deepcopy(valid)
                    change(altered)
                    for item in altered["source_originals"]:
                        payload=json.dumps(item["original_record"],sort_keys=True,
                                           separators=(",",":")).encode()
                        item["original_sha256"]=hashlib.sha256(payload).hexdigest()
                    path.write_text(json.dumps(altered,sort_keys=True))
                    row["sha256"]=hashlib.sha256(path.read_bytes()).hexdigest()
                    self.assertTrue(validate_experimental_paper_packet(
                        root,"V3-PAPER-EXPERIMENTAL-001",packet),
                        "a merely rehashed but mismatched Cloud original is NOT a V3 Paper fill")
            path.write_text(json.dumps(valid,sort_keys=True))
            row["sha256"]=hashlib.sha256(path.read_bytes()).hexdigest()
            self.assertEqual(validate_experimental_paper_packet(
                root,"V3-PAPER-EXPERIMENTAL-001",packet),[])

    def test_first_proof_pins_real_model_p4_to_same_original_candidate_episode(self):
        # Real production TIA Cloud receipt "received_at" inverted model/P4
        # delivery order, while its SOURCE known_at correctly has model first.
        # No ingestion order or synthetic writer timestamp can substitute.
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            packet=fixture(root)
            proof=next(x for x in packet["experimental_paper_technical_proofs"]
                       if x["id"]=="V3_REAL_MODEL_COIN_PIT_P4_INPUT_E2E")
            target=root/proof["evidence_path"]
            original=json.loads(target.read_text("utf-8"))
            self.assertEqual(validate_experimental_paper_packet(
                root,"V3-PAPER-EXPERIMENTAL-001",packet),[])
            def role(items,name):
                return next(x for x in items if x["origin"]==name)["original_record"]
            changes=[
                lambda xs: role(xs,"MINIPC_PHYSICAL")[
                    "original_model_p4_readback"].update(original_candidate_id=
                        "20261012-064219-ZRO-EUR-r168479886848322"),
                lambda xs: role(xs,"SUPABASE_CLOUD").update(
                    original_model_event_key="FIRST"),
                lambda xs: role(xs,"SUPABASE_CLOUD").update(
                    original_model_series_id="PAPER-V3-CANARY-20261011"),
                lambda xs: role(xs,"SUPABASE_CLOUD").update(
                    original_model_response_known_at_utc="2026-10-16T19:04:48.009999Z"),
                lambda xs: role(xs,"MINIPC_PHYSICAL")[
                    "original_model_p4_readback"].update(
                        p4_known_at_utc="2026-10-16T19:04:47.999999Z"),
                lambda xs: role(xs,"MINIPC_PHYSICAL")[
                    "original_model_p4_readback"].update(
                        model_response_known_at_utc="2026-10-16T19:04:48"),
                lambda xs: role(xs,"MINIPC_PHYSICAL")[
                    "original_model_p4_readback"].update(
                        original_event_key=""),
                # A rehashed original observed before its purported event
                # is impossible, even if candidate IDs and source clock match.
                lambda xs: role(xs,"MINIPC_PHYSICAL").update(
                    observed_at_utc="2026-10-15T19:04:48Z"),
                lambda xs: role(xs,"SUPABASE_CLOUD").update(
                    observed_at_utc="2026-10-15T19:04:48Z"),
            ]
            for change in changes:
                with self.subTest(change=repr(change)):
                    altered=copy.deepcopy(original)
                    change(altered["source_originals"])
                    for item in altered["source_originals"]:
                        encoded=json.dumps(item["original_record"],sort_keys=True,
                                           separators=(",",":")).encode()
                        item["original_sha256"]=hashlib.sha256(encoded).hexdigest()
                    target.write_text(json.dumps(altered,sort_keys=True))
                    proof["sha256"]=hashlib.sha256(target.read_bytes()).hexdigest()
                    self.assertTrue(validate_experimental_paper_packet(
                        root,"V3-PAPER-EXPERIMENTAL-001",packet),
                        "re-hashed cross-candidate/out-of-time original must not release V3")
            target.write_text(json.dumps(original,sort_keys=True))
            proof["sha256"]=hashlib.sha256(target.read_bytes()).hexdigest()
            self.assertEqual(validate_experimental_paper_packet(
                root,"V3-PAPER-EXPERIMENTAL-001",packet),[])

    def test_first_gate_rejects_mixed_or_wrong_cloud_project_without_new_cas(self):
        # Tests demonstrate that a rehashed cross-project synthetic report
        # cannot pose as the production paid-model readback (or vice versa).
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            packet=fixture(root)
            proof=next(x for x in packet["experimental_paper_technical_proofs"]
                       if x["id"]=="V3_REAL_MODEL_COIN_PIT_P4_INPUT_E2E")
            target=root/proof["evidence_path"]
            original=json.loads(target.read_text("utf-8"))
            for invalid in (
                lambda items: next(x for x in items if x["origin"]=="SUPABASE_CLOUD")
                    ["original_record"].update(cloud_project_id="zxyhunwpviafyxyqysne"),
                lambda items: next(x for x in items if x["origin"]=="SUPABASE_SANDBOX")
                    ["original_record"].update(cloud_project_id="nlgzjmqgwueojlyqmoru"),
                lambda items: next(x for x in items if x["origin"]=="SUPABASE_SANDBOX")
                    ["original_record"].update(fresh_sandbox_network_access=True),
                lambda items: next(x for x in items if x["origin"]=="SUPABASE_SANDBOX")
                    ["original_record"].update(original_historical_join_sha256="e"*64),
                lambda items: next(x for x in items if x["origin"]=="SUPABASE_SANDBOX")
                    ["original_record"].update(original_model_response_id="FORGED"),
                lambda items: next(x for x in items if x["origin"]=="SUPABASE_CLOUD")
                    ["original_record"].update(paper_writer_dryrun_case_readbacks=[]),
                lambda items: items.append(copy.deepcopy(next(
                    x for x in items if x["origin"]=="SUPABASE_SANDBOX"))),
            ):
                with self.subTest(change=repr(invalid)):
                    content=copy.deepcopy(original)
                    invalid(content["source_originals"])
                    for item in content["source_originals"]:
                        original_bytes=json.dumps(
                            item["original_record"],sort_keys=True,
                            separators=(",",":")).encode()
                        item["original_sha256"]=hashlib.sha256(original_bytes).hexdigest()
                    target.write_text(json.dumps(content,sort_keys=True))
                    proof["sha256"]=hashlib.sha256(target.read_bytes()).hexdigest()
                    self.assertTrue(validate_experimental_paper_packet(
                        root,"V3-PAPER-EXPERIMENTAL-001",packet))
            target.write_text(json.dumps(original,sort_keys=True))
            proof["sha256"]=hashlib.sha256(target.read_bytes()).hexdigest()
            self.assertEqual(validate_experimental_paper_packet(
                root,"V3-PAPER-EXPERIMENTAL-001",packet),[])

    def test_isolated_wait_requires_one_original_lineage_and_independent_sandbox_censors(self):
        from paper_evaluator.v3_paper_precas_wait_witness_v1 import (
            WAIT_REPLAY, _export_row, run_isolated_wait_witness,
        )
        from paper_evaluator.v3_experimental_paper_journal_v1 import make_receipt
        from paper_evaluator.v3_paper_minipc_one_candidate_v1 import REVISION
        from tools.v3_experimental_paper_technical_gate import _evidence_content_error
        from tools.v3_paper_precas_synthetic_cloud_sandbox_v1 import wait_sandbox_insert_sql

        key = "V3_JOURNAL_REASONS_ERRORS_6H24H_FOLLOWUP_CENSURE"
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            packet = fixture(root)
            entry = next(x for x in packet["experimental_paper_technical_proofs"] if x["id"] == key)
            proof = json.loads((root / entry["evidence_path"]).read_bytes())
            host, cloud = (next(r["original_record"] for r in proof["source_originals"] if r["origin"] == source)
                           for source in ("MINIPC_PHYSICAL", "SUPABASE_CLOUD"))
            at = "2026-10-16T19:00:00Z"
            originals = [_export_row(make_receipt(
                series_id=host["witnessed_v3_series_id"], candidate_id=host["witnessed_v3_candidate_id"],
                revision=REVISION, pair="TIA/EUR", event_time_utc=at, known_at_utc=at,
                phase=phase, result=result)) for phase, result in (
                    ("SCANNER_CAPTURE", "SEEN"), ("P4_VALIDATION", "WAIT"),
                    ("WAIT_WATCH", "WAIT"), ("WAIT_RECHECK", "WAIT"), ("WAIT_EXPIRY", "UNKNOWN"))]
            snapshots = root / "archive"
            snapshots.mkdir()
            generated = run_isolated_wait_witness(originals, snapshots)
            self.assertEqual(len(generated), 3)
            self.assertTrue(all(r["payload"]["result"] == "CENSORED" for r in generated))
            self.assertEqual(list(snapshots.iterdir()), [])
            sql = wait_sandbox_insert_sql(dict(kind=WAIT_REPLAY, originals=originals,
                generated=generated, production_authorized=False, technical_release_proofs_credited=0))
            self.assertIn("zxyhunwpviafyxyqysne", sql)
            self.assertIn("ISOLATED_PRECAS_WAIT_CENSOR_DRYRUN", sql)
            self.assertNotIn("nlgzjmqgwueojlyqmoru", sql)

            pins = dict(code_fingerprint_sha256="a"*64, strategy_fingerprint_sha256="b"*64,
                        release_commit="c"*40)
            recorded = datetime.now(timezone.utc).isoformat()
            host.update(pins, observed_at_utc=recorded, trigger_requires_fresh_full_rule_p4_tested=True,
                        wait_originals=originals, isolated_followups=generated)
            cloud.update(cloud_project_id="nlgzjmqgwueojlyqmoru", read_only=True, wait_originals=originals)
            cloud.pop("v3_no_buy_followup_original_journal_readback_verified")
            sandbox = dict(pins, source_id="sandbox:test:wait", observed_at_utc=recorded,
                           cloud_project_id="zxyhunwpviafyxyqysne", read_only=True,
                           independent_original_receipt_query=True, isolated_followups=copy.deepcopy(generated))
            proof["source_originals"].append(dict(origin="SUPABASE_SANDBOX",
                original_id=sandbox["source_id"], original_record=sandbox))
            proof["wait_witness_mode"] = WAIT_REPLAY

            def result():
                for row in proof["source_originals"]:
                    raw = json.dumps(row["original_record"], sort_keys=True, separators=(",", ":")).encode()
                    row["original_sha256"] = hashlib.sha256(raw).hexdigest()
                return _evidence_content_error(key, json.dumps(proof).encode(),
                    expected_code_sha="a"*64, expected_strategy_sha="b"*64, free_rule=True)

            self.assertIsNone(result())
            sandbox["isolated_followups"][0]["payload"]["candidate_id"] = "OTHER-CANDIDATE"
            self.assertIn("readback differs", result())
            proof["source_originals"].pop()
            self.assertIn("missing required", result())

    def test_v3_journal_wait_no_buy_inheritance_blocks_on_missing_originals(self):
        # All tests use synthetic packets; each edited source record is
        # consistently rehashed to show a valid SHA alone proves no coverage.
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            packet=fixture(root)
            row=next(x for x in packet["experimental_paper_technical_proofs"]
                     if x["id"]=="V3_JOURNAL_REASONS_ERRORS_6H24H_FOLLOWUP_CENSURE")
            path=root/row["evidence_path"]
            valid=json.loads(path.read_text("utf-8"))
            variants=[]
            for item in valid["source_originals"]:
                for key,value in item["original_record"].items():
                    if value is True:
                        variants.append((item["origin"],key,False))
                        variants.append((item["origin"],key,None))
            variants.extend([
                ("MINIPC_PHYSICAL","witnessed_v3_candidate_id","OTHER-TEST-CANDIDATE"),
                ("SUPABASE_CLOUD","witnessed_v3_series_id","PAPER-V3-WRONG-SERIES-001"),
                ("MINIPC_PHYSICAL","witnessed_v3_series_id","NOT_A_V3_SERIES"),
            ])
            for origin,key,value in variants:
                with self.subTest(origin=origin,key=key,value=value):
                    changed=copy.deepcopy(valid)
                    part=next(i for i in changed["source_originals"]
                              if i["origin"]==origin)
                    part["original_record"][key]=value
                    raw=json.dumps(part["original_record"],sort_keys=True,
                                   separators=(",",":")).encode()
                    part["original_sha256"]=hashlib.sha256(raw).hexdigest()
                    path.write_text(json.dumps(changed,sort_keys=True))
                    row["sha256"]=hashlib.sha256(path.read_bytes()).hexdigest()
                    self.assertTrue(validate_experimental_paper_packet(
                        root,"V3-PAPER-EXPERIMENTAL-001",packet),
                        "missing true TTL/No-BUY/Cloud evidence must block V3")
            path.write_text(json.dumps(valid,sort_keys=True))
            row["sha256"]=hashlib.sha256(path.read_bytes()).hexdigest()
            self.assertEqual(validate_experimental_paper_packet(
                root,"V3-PAPER-EXPERIMENTAL-001",packet),[])

    def test_v3_existing_recovery_proof_requires_failure_and_return_acks(self):
        # Synthetic contract-only fixture; a rehashed claim is not a live
        # receipt. The external owner must separately validate source truth.
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            packet=fixture(root)
            row=next(x for x in packet["experimental_paper_technical_proofs"]
                     if x["id"]=="V3_MINIPC_SUPERVISOR_STOP_START_ROLLBACK")
            target=root/row["evidence_path"]
            original=json.loads(target.read_text("utf-8"))
            host=original["source_originals"][0]["original_record"]
            bool_fields=[k for k,v in host.items() if v is True]
            cases=[(k,False) for k in bool_fields]
            cases += [(k,None) for k in bool_fields]
            cases += [
                ("final_fence_state","ARMED"),
                ("final_fence_state",None),
                ("restore_boundary","POSTCOMMIT"),
                ("recovery_ack_kind","SOURCE_ONLY_CI"),
            ]
            for key,bad in cases:
                with self.subTest(field=key,bad=bad):
                    changed=copy.deepcopy(original)
                    payload=changed["source_originals"][0]["original_record"]
                    payload[key]=bad
                    raw=json.dumps(payload,sort_keys=True,
                                   separators=(",",":")).encode()
                    changed["source_originals"][0]["original_sha256"]=hashlib.sha256(raw).hexdigest()
                    target.write_text(json.dumps(changed,sort_keys=True))
                    row["sha256"]=hashlib.sha256(target.read_bytes()).hexdigest()
                    self.assertTrue(validate_experimental_paper_packet(
                        root,"V3-PAPER-EXPERIMENTAL-001",packet),
                        "Unverified physical recovery must block even after rehash")
            target.write_text(json.dumps(original,sort_keys=True))
            row["sha256"]=hashlib.sha256(target.read_bytes()).hexdigest()
            self.assertEqual(validate_experimental_paper_packet(
                root,"V3-PAPER-EXPERIMENTAL-001",packet),[])

    def test_cas_dryrun_requires_same_original_predecessor_on_host_and_cloud(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            packet=fixture(root)
            row=next(x for x in packet["experimental_paper_technical_proofs"]
                     if x["id"]=="V3_SINGLE_WRITER_FENCE_CLOUD_CAS_DRYRUN")
            path=root/row["evidence_path"]
            valid=json.loads(path.read_text("utf-8"))
            for field,bad in (
                ("expected_predecessor_series_id","PAPER-V2R4-20261007T184255Z"),
                ("proposed_successor_series_id","PAPER-V3-CONFLICT-0001"),
                ("expected_predecessor_cas_dry_run_passed",False),
                ("v2r4_only_rotation_not_invoked",False),
                ("active_paper_series_changed",True),
                ("single_active_unique_index_present",False),
                ("expected_old_repo_sha","0"*40),
                ("proposed_v3_repo_sha","e"*40),
                ("proposed_v3_bundle_sha256","f"*64),
                ("proposed_v3_strategy_sha256","e"*64),
                ("stale_predecessor_cas_rejected_tested",False),
                ("postcommit_no_predecessor_restart_tested",False),
                ("closed_old_series_followup_update_accepted_tested",False),
                ("closed_old_series_trade_exit_update_accepted_tested",False),
                ("closed_old_series_new_intake_rejected_tested",False),
                ("phase","CLOUD_COMMITTED"),
                ("active_paper_series",[
                    {"series_id":"PAPER-V3-EXPERIMENTAL-TEST-001","status":"active"}]),
            ):
                with self.subTest(field=field):
                    proof=copy.deepcopy(valid)
                    cloud=next(x for x in proof["source_originals"]
                               if x["origin"]=="SUPABASE_CLOUD")
                    cloud["original_record"][field]=bad
                    raw=json.dumps(cloud["original_record"],
                                   sort_keys=True,separators=(",",":")).encode()
                    cloud["original_sha256"]=hashlib.sha256(raw).hexdigest()
                    path.write_text(json.dumps(proof,sort_keys=True))
                    row["sha256"]=hashlib.sha256(path.read_bytes()).hexdigest()
                    self.assertTrue(validate_experimental_paper_packet(
                        root,"V3-PAPER-EXPERIMENTAL-001",packet),
                        "cross-origin CAS mismatch must block even after rehash")
            path.write_text(json.dumps(valid,sort_keys=True))
            row["sha256"]=hashlib.sha256(path.read_bytes()).hexdigest()
            self.assertEqual(validate_experimental_paper_packet(
                root,"V3-PAPER-EXPERIMENTAL-001",packet),[])

    def test_isolated_aftercare_preserves_production_and_requires_independent_receipts(self):
        from tools.v3_experimental_paper_technical_gate import (
            ISOLATED_CUTOVER_MODE, ISOLATED_HOST_CASES, ISOLATED_CLOUD_CASES,
        )
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            packet = fixture(root)
            packet.update(primary_decision_route="FREE_RULE_P4")
            # Other proof categories are covered separately. Exercise the sixth content guard.
            from tools.v3_experimental_paper_technical_gate import _evidence_content_error
            row = next(x for x in packet["experimental_paper_technical_proofs"]
                       if x["id"] == "V3_SINGLE_WRITER_FENCE_CLOUD_CAS_DRYRUN")
            proof = json.loads((root / row["evidence_path"]).read_bytes())
            proof["cutover_witness_mode"] = ISOLATED_CUTOVER_MODE

            def digest(record):
                return hashlib.sha256(json.dumps(record, sort_keys=True, separators=(",", ":")).encode()).hexdigest()

            records = {x["origin"]: x["original_record"] for x in proof["source_originals"]}
            host, cloud = records["MINIPC_PHYSICAL"], records["SUPABASE_CLOUD"]
            for record in (host, cloud):
                record.update(proposed_successor_series_id="PAPER-V3-20261108T190000Z",
                              observed_at_utc="2026-11-08T19:00:30Z")
            for record, fields in ((host, ISOLATED_HOST_CASES), (cloud, ISOLATED_CLOUD_CASES)):
                for key in fields:
                    record.pop(key)
            pins = {"old_sender_sha256": "1"*64, "installed_cas_body_sha256": "2"*64,
                    "installed_relay_sha256": "3"*64}
            host["old_sender_sha256"] = pins["old_sender_sha256"]
            cloud.update(project_ref="nlgzjmqgwueojlyqmoru",
                         installed_cas_body_sha256=pins["installed_cas_body_sha256"],
                         installed_relay_sha256=pins["installed_relay_sha256"])
            run = "ISOLATED-" + "a"*32
            common = dict(isolated_run_id=run, observed_at_utc="2026-11-07T18:00:00Z",
                          executed_end_to_end=True, production_mutated=False, real_money_actions=False)
            records["MINIPC_ISOLATED"] = dict(common, **pins, source_id="isolated-host-1", computer_name="MINI-PC",
                                               **dict.fromkeys(ISOLATED_HOST_CASES, True))
            records["SUPABASE_SANDBOX"] = dict(common, **pins, source_id="isolated-sandbox-1",
                                                project_ref="zxyhunwpviafyxyqysne",
                                                independent_original_receipt_query=True,
                                                **dict.fromkeys(ISOLATED_CLOUD_CASES, True))
            records["WORK"] = dict(source_id="independent-work-1", isolated_run_id=run,
                                   observed_at_utc="2026-11-07T18:03:00Z",
                                   independent_original_receipts_verified=True,
                                   verified_receipt_sha256={k: digest(records[k])
                                       for k in ("MINIPC_ISOLATED", "SUPABASE_SANDBOX")})

            def check(value):
                proof["source_originals"] = [
                    dict(origin=k, original_id=r["source_id"], original_record=r, original_sha256=digest(r))
                    for k, r in value.items()
                ]
                return _evidence_content_error(row["id"], json.dumps(proof).encode(),
                    expected_code_sha=packet["code_fingerprint_sha256"],
                    expected_strategy_sha=packet["strategy_fingerprint_sha256"], free_rule=True)

            self.assertIsNone(check(records))
            for missing in ("MINIPC_PHYSICAL", "SUPABASE_CLOUD", "MINIPC_ISOLATED", "SUPABASE_SANDBOX", "WORK"):
                with self.subTest(missing=missing):
                    self.assertIsNotNone(check({k:r for k,r in records.items() if k != missing}))
            for origin, key, bad, reason in (
                ("MINIPC_PHYSICAL", "old_supervisor_intake_rearm_fence_tested", False, "pre-CAS"),
                ("SUPABASE_CLOUD", "phase", "CLOUD_COMMITTED", "pre-CAS"),
                ("SUPABASE_CLOUD", "observed_at_utc", "2026-11-08T19:10:00Z", "fresh paired"),
                ("SUPABASE_CLOUD", "project_ref", "zxyhunwpviafyxyqysne", "provenance"),
                ("WORK", "verified_receipt_sha256", {}, "receipt binding"),
                ("WORK", "observed_at_utc", "2026-11-08T19:00:01Z", "fresh paired"),
                ("MINIPC_ISOLATED", "executed_end_to_end", False, "required case"),
                ("SUPABASE_SANDBOX", "installed_cas_body_sha256", "5"*64, "differs from production"),
                ("SUPABASE_SANDBOX", "closed_old_series_trade_exit_update_accepted_tested", False, "required case"),
                ("SUPABASE_SANDBOX", "stale_predecessor_cas_rejected_tested", False, "required case"),
                ("SUPABASE_SANDBOX", "production_mutated", True, "required case"),
            ):
                with self.subTest(key=key):
                    invalid = copy.deepcopy(records)
                    invalid[origin][key] = bad
                    if origin in ("MINIPC_ISOLATED", "SUPABASE_SANDBOX"):
                        invalid["WORK"]["verified_receipt_sha256"][origin] = digest(invalid[origin])
                    self.assertIn(reason, check(invalid))

    def test_cas_mini_pc_old_followup_owner_missing_blocks_before_release(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            packet=fixture(root)
            row=next(x for x in packet["experimental_paper_technical_proofs"]
                     if x["id"]=="V3_SINGLE_WRITER_FENCE_CLOUD_CAS_DRYRUN")
            path=root/row["evidence_path"]
            valid=json.loads(path.read_text("utf-8"))
            changed=copy.deepcopy(valid)
            host=next(x for x in changed["source_originals"]
                      if x["origin"]=="MINIPC_PHYSICAL")
            host["original_record"]["old_followup_owner_running_after_cutover_tested"]=False
            raw=json.dumps(host["original_record"],sort_keys=True,
                           separators=(",",":")).encode()
            host["original_sha256"]=hashlib.sha256(raw).hexdigest()
            path.write_text(json.dumps(changed,sort_keys=True))
            row["sha256"]=hashlib.sha256(path.read_bytes()).hexdigest()
            self.assertTrue(validate_experimental_paper_packet(
                root,"V3-PAPER-EXPERIMENTAL-001",packet))
            path.write_text(json.dumps(valid,sort_keys=True))
            row["sha256"]=hashlib.sha256(path.read_bytes()).hexdigest()
            self.assertEqual(validate_experimental_paper_packet(
                root,"V3-PAPER-EXPERIMENTAL-001",packet),[])

    def test_cas_same_wrong_bundle_cannot_bypass_outer_release_hash(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            packet=fixture(root)
            row=next(r for r in packet["experimental_paper_technical_proofs"]
                     if r["id"]=="V3_SINGLE_WRITER_FENCE_CLOUD_CAS_DRYRUN")
            file=root/row["evidence_path"]
            original=json.loads(file.read_text(encoding="utf-8"))
            for key,bad in (
                    ("proposed_v3_bundle_sha256","e"*64),
                    ("proposed_v3_strategy_sha256","f"*64),
                    ("proposed_v3_repo_sha","bad"),
                    ("expected_old_repo_sha",None)):
                with self.subTest(key=key):
                    modified=copy.deepcopy(original)
                    for item in modified["source_originals"]:
                        item["original_record"][key]=bad
                        raw=json.dumps(item["original_record"],sort_keys=True,
                                       separators=(",",":")).encode()
                        item["original_sha256"]=hashlib.sha256(raw).hexdigest()
                    file.write_text(json.dumps(modified,sort_keys=True))
                    row["sha256"]=hashlib.sha256(file.read_bytes()).hexdigest()
                    self.assertTrue(validate_experimental_paper_packet(
                        root,"V3-PAPER-EXPERIMENTAL-001",packet),
                        "two matching but unapproved release fingerprints must fail")
            file.write_text(json.dumps(original,sort_keys=True))
            row["sha256"]=hashlib.sha256(file.read_bytes()).hexdigest()
            self.assertEqual(validate_experimental_paper_packet(
                root,"V3-PAPER-EXPERIMENTAL-001",packet),[])

    def test_canonical_cutover_runbook_does_not_delay_first_paper_until_profit(self):
        # The release gate already distinguishes experimentation from promotion.
        # Keep the *operational* host runbook aligned so an old A+B sentence
        # cannot become an artificial second 28h/72h Shadow requirement.
        text=(ROOT/"docs/v3-controlled-paper-cutover-20261011.md").read_text("utf-8")
        self.assertIn("## 2. Reihenfolge der physischen Mini-PC-Übernahme, erst **nach** A + technischem",text)
        self.assertIn("B: Wirtschaftliche Nachfolger-Promotion",text)
        self.assertIn("KEINE Vorbedingung für den ersten `EXPERIMENTAL_PAPER_ONLY`-Start",text)
        self.assertIn("sechs **echte**",text)
        self.assertIn("ein profitabler Vorabkauf ist dabei nicht gefordert",text)
        self.assertNotIn("erst **nach** A+B",text)

    def test_current_runtime_does_not_depend_on_experimental_gate(self):
        for f in ("paper_evaluator/evaluate.py",
                  "paper_evaluator/v2r4_local_recheck.py",
                  "tools/v2r4-paper-local-runtime.py"):
            s=(ROOT/f).read_text("utf-8")
            self.assertNotIn("v3_experimental_paper_technical_gate",s)


class V3ExistingReleaseSourceInventoryTests(unittest.TestCase):
    """Read-only source facts must never be promoted into live Paper authority."""

    def _sample(self,root:Path)->dict:
        source={
            "kind":"V3_EXPERIMENTAL_PAPER_ALL_LESSONS_POLICY_BUNDLE_V1",
            "strategy_revision":"V3-EXPERIMENTAL-PAPER-20261011-ALL-LESSONS-001",
            "status":"CODE_READY_INACTIVE_RUNTIME_NOT_ACTIVATED",
            "scope":"ONLY_EXPERIMENTAL_PAPER_NOT_REAL_MONEY",
            "canonical_modules":{
                "k"+str(i):path for i,path in
                enumerate(sorted(REQUIRED_SOURCE_ANCHORS))
            } | {"extra_module":"paper_evaluator/v3_paper_minipc_one_candidate_v1.py"},
            "entry_priority":[{
                "module":"paper_evaluator/v3_paper_minipc_one_candidate_v1.py",
                "runtime_enabled":False
            } for _ in range(6)],
        }
        target=root/BUNDLE_SOURCE
        target.parent.mkdir(parents=True,exist_ok=True)
        target.write_text(json.dumps(source,sort_keys=True),encoding="utf-8")
        for rel in REQUIRED_SOURCE_ANCHORS:
            dest=root/rel
            dest.parent.mkdir(parents=True,exist_ok=True)
            dest.write_text("# synthetic offline source\n",encoding="utf-8")
        return source

    def _assess(self,root:Path):
        result=assess_v3_experimental_source_inventory(root)
        self.assertFalse(result["paper_release_authorized"])
        self.assertFalse(result["physical_runtime_loaded_or_started_here"])
        self.assertFalse(result["real_model_e2e_authenticated_here"])
        self.assertFalse(result["model_api_budget_approved_here"])
        self.assertFalse(result["cloud_successor_cas_or_writer_started_here"])
        self.assertFalse(result["original_writer_stop_rollback_proven_here"])
        self.assertFalse(result["full_transitive_dependency_closure_proven"])
        self.assertTrue(result["candidate_digests_not_release_fingerprints"])
        self.assertEqual(result["authentic_technical_e2e_proofs_credited"],0)
        return result

    def test_native_source_import_closure_is_readonly_and_not_release(self):
        from tools.v3_experimental_paper_technical_gate import (
            assess_v3_native_source_import_closure)
        result=assess_v3_native_source_import_closure(ROOT)
        self.assertTrue(result["static_local_import_closure_complete"],
                        result["errors"])
        self.assertGreater(result["candidate_transitive_file_count"],20)
        self.assertEqual(len(result["candidate_transitive_source_sha256"]),64)
        self.assertFalse(result["actual_loaded_python_bytecode_independently_verified"])
        self.assertFalse(result["physical_mini_pc_or_cloud_release_proven"])
        self.assertFalse(result["paper_release_authorized"])
        self.assertFalse(result["real_money_actions"])
        included={r[0] for r in result["candidate_transitive_files"]}
        self.assertIn("paper_evaluator/v3_paper_minipc_native_launcher_v1.py",included)
        self.assertIn("tools/v3_experimental_paper_technical_gate.py",included)

    def test_native_source_import_closure_rejects_missing_and_linked_source(self):
        from tools.v3_experimental_paper_technical_gate import (
            assess_v3_native_source_import_closure)
        from unittest.mock import patch
        with patch("tools.v3_experimental_paper_technical_gate."
                   "assess_v3_experimental_source_inventory",
                   return_value={"source_inventory_complete":True,
                                 "candidate_source_files":[
                                  "paper_evaluator/not-installed.py"]}):
            report=assess_v3_native_source_import_closure(ROOT)
        self.assertFalse(report["static_local_import_closure_complete"])
        self.assertIn("INCOMPLETE",report["errors"][0])
        self.assertFalse(report["paper_release_authorized"])

    def test_native_source_import_closure_never_needs_runtime_or_network(self):
        from tools.v3_experimental_paper_technical_gate import (
            assess_v3_native_source_import_closure)
        from unittest.mock import patch
        with patch("subprocess.run",side_effect=AssertionError("no subprocess")), \
                patch("socket.create_connection",
                      side_effect=AssertionError("no network")):
            report=assess_v3_native_source_import_closure(ROOT)
        self.assertTrue(report["static_local_import_closure_complete"],report["errors"])


    def test_native_source_closure_cli_is_a_real_nonwriting_readback(self):
        buf=io.StringIO()
        with contextlib.redirect_stdout(buf):
            exit_code=native_source_closure_readonly_main(
                ["--source-closure-readonly", "--source-root", str(ROOT)])
        data=json.loads(buf.getvalue())
        self.assertEqual(exit_code,0,data["errors"])
        self.assertEqual(data["inspection_authority"],
                         "SOURCE_ONLY_NO_ORIGINALHOST_OR_CLOUD_ACK")
        self.assertGreater(data["candidate_transitive_file_count"],20)
        self.assertFalse(data["runtime_dependency_versions_verified"])
        self.assertFalse(data["physical_mini_pc_or_cloud_release_proven"])
        self.assertFalse(data["paper_release_authorized"])
        self.assertFalse(data["actual_loaded_python_bytecode_independently_verified"])
        self.assertEqual(set(data["external_import_prefixes_requiring_host_review"])
                         & set(data["stdlib_import_prefixes"]),set())
        self.assertFalse(
            {"paper_series_transition_guard", "v2r4_trigger_contract",
             "v2r4_trigger_plan"} &
            set(data["external_import_prefixes_requiring_host_review"]),
            "Existing local direct-script imports must not appear as pip requirements")
        print("V3_STATIC_RELEASE_STAGE_READBACK", json.dumps({
            "file_count":data["candidate_transitive_file_count"],
            "external_packages":data["external_import_prefixes_requiring_host_review"],
            "dynamic_import_file_count":
                len(data["dynamic_import_source_paths_review_required"]),
            "static_local_import_closure_complete":
                data["static_local_import_closure_complete"],
            "host_versions_verified":False,
        },sort_keys=True))

    def test_real_command_readonly_cli_runs_as_direct_script(self):
        # Python -B keeps this report read-only; Python -I additionally
        # removes the direct tools/ script directory, so the real stage
        # SOURCE listing is a separate command from the -I runtime smoke.
        command=[sys.executable,"-B",
                 str(ROOT/"tools/v3_experimental_paper_technical_gate.py"),
                 "--source-closure-readonly","--source-root",str(ROOT)]
        proc=subprocess.run(command,cwd=ROOT,text=True,capture_output=True,
                            check=False,timeout=30)
        self.assertEqual(proc.returncode,0,proc.stderr[:1500])
        result=json.loads(proc.stdout)
        self.assertTrue(result["static_local_import_closure_complete"],
                        result["errors"])
        self.assertFalse(result["paper_release_authorized"])
        self.assertEqual(result["inspection_authority"],
                         "SOURCE_ONLY_NO_ORIGINALHOST_OR_CLOUD_ACK")

    def test_native_source_closure_cli_rejects_missing_original_source(self):
        with tempfile.TemporaryDirectory() as empty:
            buf=io.StringIO()
            with contextlib.redirect_stdout(buf):
                result=native_source_closure_readonly_main(
                    ["--source-closure-readonly", "--source-root", empty])
            self.assertEqual(result,2)
            payload=json.loads(buf.getvalue())
            self.assertFalse(payload["static_local_import_closure_complete"])
            self.assertFalse(payload["paper_release_authorized"])

    def test_actual_canonical_bundle_has_source_inventory_but_not_release(self):
        r=self._assess(ROOT)
        self.assertTrue(r["source_inventory_complete"],r["source_inventory_errors"])
        self.assertGreaterEqual(r["source_files_count"],18)
        self.assertEqual(len(r["candidate_source_inventory_sha256"]),64)
        self.assertEqual(len(r["candidate_strategy_bundle_source_sha256"]),64)

    def test_inventory_is_stable_and_hash_changes_with_true_source_bytes(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            self._sample(root)
            before=self._assess(root)
            repeat=self._assess(root)
            self.assertEqual(before,repeat)
            self.assertTrue(before["source_inventory_complete"])
            self.assertEqual(before["source_files_count"],len(REQUIRED_SOURCE_ANCHORS))
            file=root/"paper_evaluator/v3_paper_minipc_one_candidate_v1.py"
            file.write_text("# changed synthetic source\n",encoding="utf-8")
            after=self._assess(root)
            self.assertTrue(after["source_inventory_complete"])
            self.assertNotEqual(before["candidate_source_inventory_sha256"],
                                after["candidate_source_inventory_sha256"])
            self.assertEqual(before["candidate_strategy_bundle_source_sha256"],
                             after["candidate_strategy_bundle_source_sha256"])

    def test_mutated_bundle_strategy_identity_does_not_change_code_by_itself(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            v=self._sample(root)
            before=self._assess(root)
            v["strategy_revision"]="V3-EXPERIMENTAL-PAPER-20261011-ALL-LESSONS-002"
            (root/BUNDLE_SOURCE).write_text(json.dumps(v),encoding="utf-8")
            after=self._assess(root)
            self.assertNotEqual(before["candidate_strategy_bundle_source_sha256"],
                                after["candidate_strategy_bundle_source_sha256"])
            self.assertNotEqual(before["candidate_source_inventory_sha256"],
                                after["candidate_source_inventory_sha256"])

    def test_missing_module_rejects_not_fake_released(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);self._sample(root)
            (root/"paper_evaluator/v3_experimental_paper_journal_v1.py").unlink()
            r=self._assess(root)
            self.assertFalse(r["source_inventory_complete"])
            self.assertIsNone(r["candidate_source_inventory_sha256"])
            self.assertIn("V3_MISSING_OR_UNSAFE_REFERENCED_SOURCE",r["source_inventory_errors"])

    def test_malicious_reference_and_false_activation_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);v=self._sample(root)
            v["entry_priority"][0]["module"]="../credentials.py"
            v["entry_priority"][1]["runtime_enabled"]=True
            (root/BUNDLE_SOURCE).write_text(json.dumps(v),encoding="utf-8")
            r=self._assess(root)
            self.assertFalse(r["source_inventory_complete"])
            self.assertIn("V3_UNSAFE_SOURCE_PATH",r["source_inventory_errors"])
            self.assertIn("V3_SOURCE_MISTAKENLY_RUNTIME_ENABLED",r["source_inventory_errors"])

    def test_missing_entry_module_reference_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);v=self._sample(root)
            v["entry_priority"][0]["module"]=None
            (root/BUNDLE_SOURCE).write_text(json.dumps(v),encoding="utf-8")
            r=self._assess(root)
            self.assertFalse(r["source_inventory_complete"])
            self.assertIn("V3_INVALID_ENTRY_MODULE_REFERENCE",
                          r["source_inventory_errors"])

    def test_missing_bundle_and_fake_ready_status_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);v=self._sample(root)
            bundle=root/BUNDLE_SOURCE
            bundle.unlink()
            r=self._assess(root)
            self.assertFalse(r["source_inventory_complete"])
            self.assertIn("V3_SOURCE_BUNDLE_UNAVAILABLE_OR_INVALID",
                          r["source_inventory_errors"])
            v["status"]="READY_FOR_V3_REAL_MONEY"
            bundle.write_text(json.dumps(v),encoding="utf-8")
            r=self._assess(root)
            self.assertFalse(r["source_inventory_complete"])
            self.assertIn("V3_BUNDLE_NOT_INACTIVE_PAPER_ONLY",
                          r["source_inventory_errors"])

    def test_symlinked_source_rejected_if_supported(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);self._sample(root)
            dest=root/"paper_evaluator/v3_experimental_paper_journal_v1.py"
            dest.unlink()
            target=root/"external.py"
            target.write_text("# should be rejected\n",encoding="utf-8")
            try:
                dest.symlink_to(target)
            except (OSError,NotImplementedError):
                self.skipTest("symlink creation unsupported")
            r=self._assess(root)
            self.assertFalse(r["source_inventory_complete"])
            self.assertIn("V3_MISSING_OR_UNSAFE_REFERENCED_SOURCE",
                          r["source_inventory_errors"])


class V3OriginalCloudKnownAtSequenceTests(unittest.TestCase):
    """Pure test rows, not live Supabase, physical host or real paid HTTP."""

    SERIES="PAPER-V3-CANARY-ONESHOT-20261016"
    CANDIDATE="20261016-190002-TIA-EUR-r17497221611485"
    EPISODE="FRESHRECHECK"

    def cloud_rows(self):
        roles=("SOURCE_INPUT","FULL_REVIEW_ELIGIBILITY",
               "MODEL_REQUEST","MODEL_RESPONSE","P4_VALIDATION")
        times=("2026-10-16T19:04:36.169022Z",
               "2026-10-16T19:04:36.181011Z",
               "2026-10-16T19:04:36.194720Z",
               "2026-10-16T19:04:48.008903Z",
               "2026-10-16T19:04:48.020750Z")
        rows=[]
        for phase,known in zip(roles,times):
            result="WAIT" if phase=="P4_VALIDATION" else "PASS"
            payload={
                "series_id":self.SERIES,"candidate_id":self.CANDIDATE,
                "pair":"TIA/EUR","phase":phase,"result":result,
                "event_key":self.EPISODE,"known_at_utc":known,
                "orders":False,"real_money_actions":False,
                "data":({"model_response_id":"resp_CI_STUB_NOT_PAID_HTTP",
                         "model_name":"CI-ONLY"} if phase=="MODEL_RESPONSE"
                        else {"model_http_attempts_reserved":1,
                              "input_fingerprint_sha256":"a"*64}
                        if phase=="MODEL_REQUEST"
                        else {"p4_decision":"WAIT",
                              "p4_status":"FULL_WAIT_VALIDATED_OFFLINE"}
                        if phase=="P4_VALIDATION" else {}),
            }
            event_id=hashlib.sha256(
                "|".join((self.SERIES,self.CANDIDATE,phase,self.EPISODE))
                .encode()).hexdigest()
            rows.append({
                "series_id":self.SERIES,
                "candidate_id":self.CANDIDATE,
                "pair":"TIA/EUR","phase":phase,"result":result,
                "source_known_at":known,
                # Deliberately cloud upload is NOT known-at order.
                "received_at":"2026-10-16T19:04:49.900000Z",
                "payload":payload,"event_id":event_id,
                "content_sha256":"a"*64,
            })
        return list(reversed(rows))

    def assess(self,rows):
        return reconcile_v3_cloud_canary_model_p4_rows(
            rows,series_id=self.SERIES,candidate_id=self.CANDIDATE,
            event_key=self.EPISODE)

    def test_cloud_upload_out_of_order_uses_original_known_at(self):
        result=self.assess(self.cloud_rows())
        self.assertEqual(result["p4_decision"],"WAIT")
        self.assertEqual(result["technical_release_proofs_credited"],0)
        self.assertFalse(result["cloud_content_bytes_independently_verified"])
        self.assertFalse(result["paper_release_authorized"])
        self.assertFalse(result["independent_host_model_http_verified"])
        self.assertEqual(len(result["cloud_event_ids_by_phase"]),5)

    def test_one_missing_or_duplicate_original_blocks(self):
        rows=self.cloud_rows()
        with self.assertRaisesRegex(ValueError,"incomplete"):
            self.assess(rows[1:])
        with self.assertRaisesRegex(ValueError,"duplicate"):
            self.assess(rows+[copy.deepcopy(rows[0])])

    def test_wrong_canonical_id_or_drifted_candidate_blocks(self):
        rows=self.cloud_rows()
        rows[0]["event_id"]="b"*64
        with self.assertRaisesRegex(ValueError,"canonical"):
            self.assess(rows)
        rows=self.cloud_rows()
        rows[0]["payload"]["candidate_id"]="OTHER-CANDIDATE"
        with self.assertRaisesRegex(ValueError,"identity"):
            self.assess(rows)

    def test_stage_order_from_true_source_time_not_cloud_receipt(self):
        rows=self.cloud_rows()
        # A forged source known-at for P4 predates MODEL_RESPONSE.
        p4=rows[0]
        p4["source_known_at"]="2026-10-16T19:04:30Z"
        p4["payload"]["known_at_utc"]="2026-10-16T19:04:30Z"
        with self.assertRaisesRegex(ValueError,"chronology"):
            self.assess(rows)

    def test_missing_billing_proof_stays_uncredited(self):
        rows=self.cloud_rows()
        rows[1]["payload"]["data"]["model_response_id"]=""
        with self.assertRaisesRegex(ValueError,"identifier"):
            self.assess(rows)
        rows=self.cloud_rows()
        rows[1]["payload"]["orders"]=True
        with self.assertRaisesRegex(ValueError,"identity"):
            self.assess(rows)

    def test_cloud_original_pair_is_bound_to_embedded_payload(self):
        rows=self.cloud_rows()
        rows[0]["payload"]["pair"]="OTHER/EUR"
        with self.assertRaisesRegex(ValueError,"identity"):
            self.assess(rows)

    def test_model_request_reservation_and_fingerprint_are_checked(self):
        # Reversed rows: MODEL_REQUEST is index 2, P4 is index 0.
        for field,value in (
            ("model_http_attempts_reserved",0),
            ("model_http_attempts_reserved",True),
            ("input_fingerprint_sha256","bad"),
        ):
            with self.subTest(field=field,value=value):
                rows=self.cloud_rows()
                rows[2]["payload"]["data"][field]=value
                with self.assertRaisesRegex(ValueError,"model request"):
                    self.assess(rows)
        rows=self.cloud_rows()
        del rows[2]["payload"]["data"]["input_fingerprint_sha256"]
        with self.assertRaisesRegex(ValueError,"model request"):
            self.assess(rows)

    def test_p4_result_must_match_its_original_payload(self):
        rows=self.cloud_rows()
        rows[0]["payload"]["data"]["p4_decision"]="BUY_SCOUT"
        with self.assertRaisesRegex(ValueError,"P4 decision"):
            self.assess(rows)
        rows=self.cloud_rows()
        rows[0]["payload"]["data"]["p4_status"]=""
        with self.assertRaisesRegex(ValueError,"P4 decision"):
            self.assess(rows)

    def test_missing_timezone_and_future_ingestion_rejected(self):
        rows=self.cloud_rows()
        rows[0]["source_known_at"]="2026-10-16T19:04:48"
        rows[0]["payload"]["known_at_utc"]="2026-10-16T19:04:48"
        with self.assertRaisesRegex(ValueError,"timestamp"):
            self.assess(rows)
        rows=self.cloud_rows()
        rows[0]["received_at"]="2026-10-16T19:04:00Z"
        with self.assertRaisesRegex(ValueError,"timestamp"):
            self.assess(rows)


class SameSeriesRuntimeTransitionTests(unittest.TestCase):
    """Synthetic validator fixtures only; never original release evidence."""

    proof_id = "V3_SINGLE_WRITER_FENCE_CLOUD_CAS_DRYRUN"
    series = "PAPER-V3-20261124T140152Z"

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.packet = fixture(self.root)
        self.stage = self.root / "Staging" / ("V3Paper-INACTIVE-" + "c" * 12)
        (self.stage / "tools").mkdir(parents=True)
        self.manifest = self.stage / "v3-paper-inactive-source-manifest.json"
        raw = json.dumps({"source_git_sha": "c" * 40}).encode("utf-8")
        self.manifest.write_bytes(raw)
        self.binding = {
            "kind": "V3_SAME_SERIES_RUNTIME_TRANSITION_V1", "series_id": self.series,
            "previous": {"repo_sha": "d" * 40, "bundle_sha256": "e" * 64,
                         "strategy_sha256": "f" * 64, "manifest_sha256": "1" * 64},
            "next": {"repo_sha": "c" * 40, "bundle_sha256": "a" * 64,
                     "strategy_sha256": "b" * 64,
                     "manifest_sha256": hashlib.sha256(raw).hexdigest()},
            "previous_release_packet_sha256": "2" * 64, "rollback_bundle_sha256": "3" * 64,
        }
        self.packet["same_series_runtime_transition"] = self.binding
        common = {"transition": self.binding, "observed_at_utc": "2026-11-30T12:00:00Z",
                  "dry_run_only": True, "production_mutated": False, "real_money_actions": False}
        host = dict(common, source_id="host-original", computer_name="MINI-PC",
                    new_v3_writer_started=False, production_writer_changed=False,
                    observed_active_series_id=self.series,
                    observed_active_runtime=self.binding["previous"])
        for key in ("original_task_identity_and_source_pins_verified",
                    "previous_signed_release_packet_verified",
                    "physical_writer_fence_dry_run_passed", "single_writer_exclusion_tested",
                    "precommit_original_backup_verified",
                    "precommit_restore_only_before_cloud_commit_tested",
                    "old_supervisor_intake_rearm_fence_tested",
                    "unknown_python_worker_blocks_unclassified",
                    "partial_restore_keeps_fence_until_actual_worker_ack",
                    "compatible_rollback_runtime_tested",
                    "original_positions_journal_and_ack_preserved_tested"):
            host[key] = True
        cloud = dict(common, source_id="cloud-original", project_ref=technical_gate.PRODUCTION_ORIGINAL_PROJECT,
                     read_only=True, active_series_count=1, observed_active_series_id=self.series,
                     observed_active_runtime={k: self.binding["previous"][k] for k in (
                         "repo_sha", "bundle_sha256", "strategy_sha256")},
                     active_paper_series_changed=False, cloud_cas_performed=False,
                     series_rotation_performed=False)
        for key in ("single_active_unique_index_present", "expected_runtime_identity_cas_dry_run_passed",
                    "stale_runtime_identity_cas_rejected_tested",
                    "ambiguous_cloud_outcome_quarantines_both_tested",
                    "postcommit_no_predecessor_restart_tested"):
            cloud[key] = True
        review = dict(common, source_id="review-original", independent_original_receipts_verified=True,
                      same_series_transition_reviewed=True)
        self.records = {"MINIPC_PHYSICAL": host, "SUPABASE_CLOUD": cloud, "WORK": review}
        self.row = next(row for row in self.packet["experimental_paper_technical_proofs"]
                        if row["id"] == self.proof_id)
        self.path = self.root / self.row["evidence_path"]
        self.old = self.path.read_bytes()

    def digest(self, record):
        return hashlib.sha256(json.dumps(record, sort_keys=True, separators=(",", ":"),
                                         allow_nan=False).encode("utf-8")).hexdigest()

    def write_proof(self):
        review = self.records["WORK"]
        review["verified_receipt_sha256"] = {
            key: self.digest(self.records[key]) for key in ("MINIPC_PHYSICAL", "SUPABASE_CLOUD")}
        proof = {"kind": PROOF_KIND, "proof_id": self.proof_id,
                 "cutover_witness_mode": self.binding["kind"], "fixture_only": False,
                 "real_e2e_fixture_only": False,
                 "source_originals": [{"origin": origin, "original_id": record["source_id"],
                                       "original_record": record, "original_sha256": self.digest(record)}
                                      for origin, record in self.records.items()]}
        self.write_raw(json.dumps(proof, sort_keys=True).encode("utf-8"))

    def write_raw(self, raw):
        self.path.write_bytes(raw)
        self.row["sha256"] = hashlib.sha256(raw).hexdigest()

    def validate(self, series):
        with patch.object(technical_gate, "__file__", str(self.stage / "tools" / "gate.py")):
            return validate_experimental_paper_packet(
                self.root, self.packet["strategy_revision"], self.packet, postcas_runtime_series=series)

    def test_explicit_same_series_binding_and_unchanged_legacy_path(self):
        self.write_proof()
        self.assertEqual(self.validate(self.series), [])
        for series in (None, "PAPER-V3-20261125T140152Z", "PAPER-V2R4-20261124T140152Z"):
            self.assertTrue(self.validate(series))
        del self.packet["same_series_runtime_transition"]
        self.assertTrue(self.validate(self.series))
        self.write_raw(self.old)
        self.assertEqual(self.validate(None), [])

    def test_legacy_proof_is_not_relabelled(self):
        self.write_raw(self.old)
        self.assertTrue(self.validate(self.series))

    def test_safety_boundaries_fail_closed_even_when_rehashed(self):
        cases = (
            ("MINIPC_PHYSICAL", "single_writer_exclusion_tested", False),
            ("MINIPC_PHYSICAL", "previous_signed_release_packet_verified", False),
            ("MINIPC_PHYSICAL", "compatible_rollback_runtime_tested", False),
            ("MINIPC_PHYSICAL", "original_positions_journal_and_ack_preserved_tested", False),
            ("MINIPC_PHYSICAL", "production_writer_changed", True),
            ("MINIPC_PHYSICAL", "partial_restore_keeps_fence_until_actual_worker_ack", False),
            ("SUPABASE_CLOUD", "active_series_count", 2),
            ("SUPABASE_CLOUD", "active_series_count", True),
            ("SUPABASE_CLOUD", "observed_active_series_id", "PAPER-V3-20261125T140152Z"),
            ("SUPABASE_CLOUD", "expected_runtime_identity_cas_dry_run_passed", False),
            ("SUPABASE_CLOUD", "stale_runtime_identity_cas_rejected_tested", False),
            ("SUPABASE_CLOUD", "ambiguous_cloud_outcome_quarantines_both_tested", False),
            ("SUPABASE_CLOUD", "postcommit_no_predecessor_restart_tested", False),
            ("SUPABASE_CLOUD", "cloud_cas_performed", True),
            ("SUPABASE_CLOUD", "series_rotation_performed", True),
            ("SUPABASE_CLOUD", "fixture_only", True),
            ("WORK", "independent_original_receipts_verified", False),
            ("WORK", "real_money_actions", True),
        )
        for origin, key, bad in cases:
            with self.subTest(origin=origin, key=key):
                record = self.records[origin]
                present, original = key in record, record.get(key)
                record[key] = bad
                self.write_proof()
                self.assertTrue(self.validate(self.series))
                if present:
                    record[key] = original
                else:
                    del record[key]
        self.write_proof()
        self.assertEqual(self.validate(self.series), [])

    def test_manifest_and_receipt_integrity(self):
        self.write_proof()
        raw = self.manifest.read_bytes()
        self.manifest.write_bytes(raw + b" ")
        self.assertTrue(self.validate(self.series))
        self.manifest.write_bytes(raw)
        proof = json.loads(self.path.read_bytes())
        proof["source_originals"][0]["original_sha256"] = "0" * 64
        self.write_raw(json.dumps(proof).encode("utf-8"))
        self.assertTrue(self.validate(self.series))

    def test_retained_original_scope_requires_exact_predecessor_delta_and_output(self):
        # Synthetic structure test, never operational release evidence.
        name="V3_REAL_MODEL_COIN_PIT_P4_INPUT_E2E"
        self.packet["primary_decision_route"]=technical_gate.FREE_RULE_ROUTE
        by_id={row["id"]:row for row in self.packet["experimental_paper_technical_proofs"]}
        data=(self.root/by_id[name]["evidence_path"]).read_bytes()
        original_sha=hashlib.sha256(data).hexdigest()
        gate_path="tools/v3_experimental_paper_technical_gate.py"
        old_stage=self.stage.parent/("V3Paper-INACTIVE-"+"d"*12)
        (old_stage/"tools").mkdir(parents=True)
        old_gate=b"# isolated prior gate fixture\n"
        (old_stage/gate_path).write_bytes(old_gate)
        old_hash=hashlib.sha256(old_gate).hexdigest()
        old_manifest=json.dumps({"source_git_sha":"d"*40,"source_manifest":[
            {"relative_path":gate_path,"sha256":old_hash}]}).encode()
        (old_stage/self.manifest.name).write_bytes(old_manifest)
        self.binding["previous"]["manifest_sha256"]=hashlib.sha256(old_manifest).hexdigest()
        new_manifest=json.dumps({"source_git_sha":"c"*40,"source_manifest":[
            {"relative_path":gate_path,"sha256":"9"*64}]}).encode()
        self.manifest.write_bytes(new_manifest)
        self.binding["next"]["manifest_sha256"]=hashlib.sha256(new_manifest).hexdigest()
        prior=copy.deepcopy(self.packet)
        del prior["same_series_runtime_transition"]
        prior.update(historical_proof_reuse="PR699_PR700_EXACT_POSTCAS_REUSE_20261124_V1",
                     code_fingerprint_sha256="e"*64,strategy_fingerprint_sha256="f"*64)
        prior_path=self.root/"research/same-series-previous-release-packet.json"
        prior_path.write_text(json.dumps(prior),encoding="utf-8")
        self.binding["previous_release_packet_sha256"]=self.digest(prior)
        delta={gate_path:{"previous_sha256":old_hash,"next_sha256":"9"*64}}
        modules=list(technical_gate._SAME_SERIES_RETAINED_MODULES[name])
        output=("\n".join(f"test_example ({m}.Fixture.test_example) ... ok" for m in modules)
                +f"\n\nRan {len(modules)} tests in 0.1s\n\nOK\n").encode()
        output_rel="research/retained-scope-fixture-output.txt"
        output_path=self.root/output_rel
        output_path.write_bytes(output)
        regression=dict(kind="V3_RETAINED_SCOPE_TARGETED_REGRESSION_V1",proof_id=name,
            original_envelope_sha256=original_sha,next_runtime=self.binding["next"],
            source_delta_sha256=self.digest(delta),test_modules=modules,tests_run=len(modules),
            failures=0,errors=0,skipped=0,result="PASS",output_evidence_path=output_rel,
            output_sha256=hashlib.sha256(output).hexdigest(),production_mutated=False,
            real_money_actions=False,isolated_current_source_only=True)
        self.records["MINIPC_PHYSICAL"]["retained_scope_regressions"]={name:regression}
        scope=dict(kind="V3_SAME_SERIES_RETAINED_ORIGINAL_SCOPE_V1",proof_id=name,
            original_envelope_sha256=original_sha,previous_release_packet_sha256=self.binding["previous_release_packet_sha256"],
            next_runtime=self.binding["next"],source_delta_sha256=self.digest(delta),
            verified_scope_regression_sha256=self.digest(regression),
            verified_cloud_original_sha256=self.digest(self.records["SUPABASE_CLOUD"]),
            original_scope_unchanged_or_targeted_delta_verified=True,physical_cloud_contract_unchanged=True,
            changed_files={gate_path:{**delta[gate_path],"disposition":"TARGETED_REGRESSION_PASS",
                                      "reason":"Synthetic exact delta regression fixture"}})
        self.records["WORK"]["retained_original_scope_reviews"]={name:scope}
        with patch.object(technical_gate,"__file__",str(self.stage/"tools/gate.py")), \
             patch.dict(technical_gate._SAME_SERIES_RETAINED_ORIGINALS,{name:original_sha}), \
             patch.object(technical_gate,"_pr692_original_proof_pins",return_value=("e"*64,"f"*64)) as old_pins, \
             patch.object(technical_gate,"_evidence_content_error",return_value=None) as old_schema:
            def check():
                self.write_proof()
                return technical_gate._same_series_retained_scope_error(
                    self.root,name,data,self.packet,self.series,by_id)
            self.assertIsNone(check())
            old_pins.assert_called_with(pr699=True,postcas_reuse=True,stage_root=old_stage)
            old_schema.assert_called_with(name,data,expected_code_sha="e"*64,expected_strategy_sha="f"*64,free_rule=True)
            output_path.write_bytes(output+b"\nchanged")
            self.assertIn("output digest",check())
            for wrong in (output.replace(b" ... ok",b" ... FAIL",1),
                          output.replace(modules[0].encode(),modules[1].encode(),1),
                          output.replace(b"OK\n",b"FAILED\n"),
                          b"Ran 5 tests in 0.1s\nOK\n"):
                output_path.write_bytes(wrong)
                regression["output_sha256"]=hashlib.sha256(wrong).hexdigest()
                scope["verified_scope_regression_sha256"]=self.digest(regression)
                self.assertIn("regression result incomplete",check())
            output_path.write_bytes(output)
            regression["output_sha256"]=hashlib.sha256(output).hexdigest()
            scope["verified_scope_regression_sha256"]=self.digest(regression)
            entry=scope["changed_files"].pop(gate_path)
            self.assertIn("delta review incomplete",check())
            scope["changed_files"][gate_path]=entry
            scope["physical_cloud_contract_unchanged"]=False
            self.assertIn("delta review incomplete",check())
            scope["physical_cloud_contract_unchanged"]=True
            regression["tests_run"]+=1
            scope["verified_scope_regression_sha256"]=self.digest(regression)
            self.assertIn("regression result incomplete",check())
            regression["tests_run"]-=1
            scope["verified_scope_regression_sha256"]=self.digest(regression)
            self.assertIsNone(check())
            with patch.object(technical_gate,"_pr692_original_proof_pins",return_value=None):
                self.assertIn("original scoped provenance",check())
            prior["strategy_fingerprint_sha256"]="0"*64
            prior_path.write_text(json.dumps(prior),encoding="utf-8")
            self.assertIn("prior signed release packet",check())


    def test_native_dispatch_passes_explicit_same_series_scope_not_legacy_alias(self):
        from paper_evaluator import v3_paper_minipc_native_launcher_v1 as native
        self.packet["strategy_revision"] = native.REVISION
        self.write_proof()
        args = dict(phase="CLOUD_RECEIPT_ACK", series_id=self.series,
                    repo_sha=self.binding["next"]["repo_sha"],
                    bundle_sha256=self.packet["code_fingerprint_sha256"],
                    strategy_sha256=self.packet["strategy_fingerprint_sha256"],
                    journal=self.root, capture_dir=self.root, model_reservations=self.root,
                    ack_file=self.root, read_active_series=Mock())
        owner = Mock(side_effect=AssertionError("owner must not be called on rejected proof"))
        with patch.object(native, "validate_one_owner_contract"), patch.object(
                native, "validate_experimental_paper_packet", return_value=["test stop"]) as validate:
            with self.assertRaisesRegex(ValueError, "six independent"):
                native.dispatch_after_native_release_readback(
                    originalhost_readback=owner, release_root=self.root,
                    release_packet=self.packet, **args)
            validate.assert_called_once_with(self.root, native.REVISION, self.packet,
                                             postcas_runtime_series=self.series)
            validate.reset_mock()
            self.packet["historical_proof_reuse"] = "PR699_PR700_EXACT_POSTCAS_REUSE_20261124_V1"
            with self.assertRaisesRegex(ValueError, "cannot relabel"):
                native.dispatch_after_native_release_readback(
                    originalhost_readback=owner, release_root=self.root,
                    release_packet=self.packet, **args)
            validate.assert_not_called()
            owner.assert_not_called()

    def test_current_packet_and_remaining_five_proofs_still_required(self):
        self.write_proof()
        self.packet["code_fingerprint_sha256"] = "0" * 64
        self.assertTrue(self.validate(self.series))
        self.packet["code_fingerprint_sha256"] = "a" * 64
        self.packet["physical_single_writer_cutover_ack_obtained"] = True
        self.assertTrue(self.validate(self.series))
        self.packet["physical_single_writer_cutover_ack_obtained"] = False
        self.packet["experimental_paper_technical_proofs"].pop(0)
        self.assertTrue(self.validate(self.series))


class R7OriginalBoundRecoveryTests(unittest.TestCase):
    """Synthetic boundary tests only; never original operating authority."""

    def fixture(self):
        import base64
        g = technical_gate
        def pack(obj):
            return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
        def pin(raw):
            return hashlib.sha256(raw).hexdigest()
        def b64(raw):
            return base64.b64encode(raw).decode("ascii")
        prev = dict(repo_sha="a"*40, bundle_sha256="b"*64,
                    strategy_sha256="c"*64, manifest_sha256="d"*64)
        nxt = dict(repo_sha="e"*40, bundle_sha256="f"*64,
                   strategy_sha256="1"*64, manifest_sha256="2"*64)
        series = "PAPER-V3-20261124T140152Z"
        t = dict(kind="V3_SAME_SERIES_RUNTIME_TRANSITION_V1", series_id=series,
                 previous=prev, next=nxt, previous_release_packet_sha256="3"*64,
                 rollback_bundle_sha256=prev["bundle_sha256"])
        pins = dict(previous_plan_sha256="4"*64, previous_runtime_approval_sha256="5"*64,
                    previous_fence_sha256="6"*64, previous_writer_action_sha256="7"*64)
        hb = dict(kind="V3_PAPER_SINGLE_WRITER_HEARTBEAT_V1", status="HOLD", operating_level=4,
                  cycle_status="HOLD_NEW_UNSEEN_FAILURE", series_id=series, release_repo_sha=prev["repo_sha"],
                  runtime_bundle_sha256=prev["bundle_sha256"], strategy_sha256=prev["strategy_sha256"],
                  runtime_approval_sha256=pins["previous_runtime_approval_sha256"],
                  runtime_scope="V3_PAPER_RUNTIME_UNTIL_REVOKED", expires_at_utc=None,
                  paper_only=True, orders=False, real_money_actions=False, pid=123,
                  checked_at_utc="2026-12-01T10:01:00Z")
        hbraw = pack(hb)
        obs = dict(kind="V3_ROUTINE_FAILED_PREDECESSOR_ORIGINAL_OBSERVATION_V1",
                   status="FAILED_PREDECESSOR_ORIGINALS_READY_NOT_AUTHORIZED",
                   proposed_release_commit=nxt["repo_sha"], series_id=series, previous=prev,
                   previous_release_packet_sha256=t["previous_release_packet_sha256"],
                   task_state="Ready", task_enabled=True, native_writer_absent=True,
                   last_heartbeat_status="HOLD", independent_review_required=True, recovery_authorized=False,
                   production_mutated=False, real_money_actions=False, last_task_result=1,
                   last_run_utc="2026-12-01T10:00:00Z", heartbeat_at_utc=hb["checked_at_utc"],
                   observed_at_utc="2026-12-02T10:00:00Z", heartbeat_sha256=pin(hbraw),
                   error_sha256=None, current_error_correlated=False, **pins)
        obsraw = pack(obs)
        failure = dict(kind=g._R7_ORIGINAL_BOUND_FAILURE_KIND, heartbeat_sha256=pin(hbraw),
                       readback_error_sha256=None, last_run_utc=obs["last_run_utc"],
                       last_task_result=1, observation_sha256=pin(obsraw))
        native = dict(writer_state="Ready", writer_pid=0, failed_predecessor_recovery=failure,
                      heartbeat_sha256=pin(hbraw), heartbeat_at_utc=hb["checked_at_utc"],
                      observed_at_utc=obs["observed_at_utc"], failed_observation_original_b64=b64(obsraw),
                      failed_heartbeat_original_b64=b64(hbraw), failed_error_original_b64=None, **pins)
        review = dict(failed_predecessor_resolution=dict(
            observation_sha256=failure["observation_sha256"], heartbeat_sha256=failure["heartbeat_sha256"],
            readback_error_sha256=None, successor_repo_sha=nxt["repo_sha"],
            disposition="REPAIRED_FORWARD_ONLY", actual_failure_cause_verified=True,
            no_unresolved_security_or_integrity_violation=True,
            original_positions_journal_ack_continuity_verified=True,
            failed_predecessor_restart_forbidden=True,
            reason="Synthetic independent repair review for an offline negative/positive test only."))
        return native, failure, t, review

    def test_new_failure_kind_is_data_not_programmed_incident(self):
        n, f, t, r = self.fixture()
        check = technical_gate._r7_original_bound_failure_error
        self.assertIsNone(check(n, f, t))
        self.assertIsNone(check(n, f, t, r))
        self.assertIsNotNone(check(n, f, t, {}))
        for key in ("actual_failure_cause_verified", "no_unresolved_security_or_integrity_violation",
                    "original_positions_journal_ack_continuity_verified", "failed_predecessor_restart_forbidden"):
            bad = copy.deepcopy(r)
            bad["failed_predecessor_resolution"][key] = False
            self.assertIsNotNone(check(n, f, t, bad), key)
        for key in ("observation_sha256", "heartbeat_sha256", "successor_repo_sha"):
            bad = copy.deepcopy(r)
            bad["failed_predecessor_resolution"][key] = "0"*64
            self.assertIsNotNone(check(n, f, t, bad), key)

    def test_original_mismatch_and_fabricated_current_owner_rejected(self):
        n, f, t, r = self.fixture()
        check = technical_gate._r7_original_bound_failure_error
        for key, value in (("writer_state", "Running"), ("writer_pid", 123),
                           ("failed_heartbeat_original_b64", "e30="),
                           ("failed_observation_original_b64", "e30="),
                           ("failed_error_original_b64", "e30=")):
            bad = copy.deepcopy(n)
            bad[key] = value
            self.assertIsNotNone(check(bad, f, t, r), key)
        for result in (0, -1, True, 4294967296):
            bad = dict(f, last_task_result=result)
            self.assertIsNotNone(check(n, bad, t, r))

    def test_only_reviewed_operational_delta_is_reusable(self):
        g = technical_gate
        path = "paper_evaluator/v3_paper_minipc_native_launcher_v1.py"
        delta = {path: dict(previous_sha256="a"*64, next_sha256="b"*64)}
        self.assertTrue(g._r7_original_bound_recovery_delta_allowed(delta))
        for forbidden in ("supabase/functions/v3-paper-evidence-relay/index.ts",
                          "paper_evaluator/v3_paper_position_protection_v1.py", "other.py"):
            self.assertFalse(g._r7_original_bound_recovery_delta_allowed(
                {**delta, forbidden: dict(previous_sha256="a"*64, next_sha256="b"*64)}))
        self.assertFalse(g._r7_original_bound_recovery_delta_allowed({path: dict(previous_sha256=None, next_sha256="b"*64)}))
        self.assertFalse(g._r7_original_bound_recovery_delta_allowed({path: dict(previous_sha256="a"*64, next_sha256="a"*64)}))


class R7AffectedComponentScopeTests(unittest.TestCase):
    """Synthetic policy fixtures. No physical or signed operating evidence."""

    def fixture(self):
        g = technical_gate
        delta = {
            "paper_evaluator/future_strategy_component.py": dict(previous_sha256="a"*64, next_sha256="b"*64),
            "tools/removed_component.py": dict(previous_sha256="c"*64, next_sha256=None),
            "tools/new_component.py": dict(previous_sha256=None, next_sha256="d"*64),
        }
        choices = {name: dict(mode="RETAINED", sha256="e"*64,
                              code_sha256="f"*64, strategy_sha256="1"*64)
                   for name in PROOFS - {g._R7_CAS_PROOF_ID}}
        evidence = dict(kind=g._R7_COMPONENT_EVIDENCE_KIND, source_delta_sha256=g._routine_digest(delta),
                        proofs=choices, transition_scope=dict(mode="RETAINED_NORMAL_SCOPE", sha256="2"*64))
        req = dict(affected_component_evidence=evidence, source_delta=delta,
                   transition=dict(next=dict(repo_sha="3"*40)),
                   retained_normal_scope_packet_sha256="2"*64, retained_normal_scope_proof_sha256="4"*64,
                   host=dict(current_native_observation={}), cloud={})
        template = g._r7_component_review_template(req, "5"*64, "6"*64)
        self.assertIsNone(template["independent_original_receipts_verified"])
        review = copy.deepcopy(template)
        scope = review["affected_component_scope_review"]
        for key in ("no_unresolved_security_or_integrity_violation",
                    "original_positions_journal_ack_continuity_verified",
                    "single_writer_safety_verified", "paper_only_safeguards_verified",
                    "strategy_semantics_unchanged_or_existing_authority_verified"):
            scope[key] = True
        scope["strategy_scope_reason"] = "Synthetic independent scope decision only."
        for item in scope["proof_reviews"].values():
            item["physical_cloud_contract_unchanged"] = True
            for entry in item["changed_components"].values():
                entry.update(disposition="UNAFFECTED_CONTRACT", reason="Synthetic unchanged contract.", test_ids=[])
        return delta, evidence, review, template

    def test_no_filename_allowlist_or_mandatory_launcher(self):
        g = technical_gate
        d, e, r, pending = self.fixture()
        self.assertTrue(g._r7_manifest_delta_well_formed(d))
        self.assertIsNone(g._r7_component_review_error(e, d, r, set(), "6"*64))
        self.assertIsNotNone(g._r7_component_review_error(e, d, pending, set(), "6"*64))
        for bad in (
            {"../outside.py": dict(previous_sha256=None, next_sha256="a"*64)},
            {"/absolute.py": dict(previous_sha256=None, next_sha256="a"*64)},
            {"tools/../other.py": dict(previous_sha256=None, next_sha256="a"*64)},
            {"a.py": dict(previous_sha256=None, next_sha256=None)},
            {"a.py": dict(previous_sha256="a"*64, next_sha256="a"*64)},
            {"a.py": dict(previous_sha256=None, next_sha256="invalid")},
            {"a.py": dict(previous_sha256=None, next_sha256="a"*64),
             "A.py": dict(previous_sha256=None, next_sha256="b"*64)},
        ):
            self.assertFalse(g._r7_manifest_delta_well_formed(bad), bad)

    def test_all_six_proofs_and_every_delta_need_independent_disposition(self):
        g = technical_gate
        d, e, r, _ = self.fixture()
        scope = r["affected_component_scope_review"]
        proof = g._R7_CAS_PROOF_ID
        path = next(iter(d))
        self.assertIsNone(g._r7_component_review_error(e, d, r, set(), "6"*64))
        for key in ("single_writer_safety_verified", "paper_only_safeguards_verified",
                    "original_positions_journal_ack_continuity_verified",
                    "no_unresolved_security_or_integrity_violation",
                    "strategy_semantics_unchanged_or_existing_authority_verified"):
            bad = copy.deepcopy(r)
            bad["affected_component_scope_review"][key] = False
            self.assertIsNotNone(g._r7_component_review_error(e, d, bad, set(), "6"*64), key)
        bad = copy.deepcopy(r)
        del bad["affected_component_scope_review"]["proof_reviews"][proof]
        self.assertIsNotNone(g._r7_component_review_error(e, d, bad, set(), "6"*64))
        bad = copy.deepcopy(r)
        del bad["affected_component_scope_review"]["proof_reviews"][proof]["changed_components"][path]
        self.assertIsNotNone(g._r7_component_review_error(e, d, bad, set(), "6"*64))
        entry = scope["proof_reviews"][proof]["changed_components"][path]
        entry.update(disposition="TARGETED_REGRESSION_PASS", test_ids=["actual_test (tests.actual.TestCase)"])
        self.assertIsNotNone(g._r7_component_review_error(e, d, r, set(), "6"*64))
        self.assertIsNone(g._r7_component_review_error(e, d, r, set(entry["test_ids"]), "6"*64))
        self.assertIsNotNone(g._r7_component_review_error(e, d, r, set(entry["test_ids"]), "7"*64))

    def test_changed_physical_contract_requires_actual_current_original(self):
        g = technical_gate
        d, e, r, _ = self.fixture()
        proof = g._R7_CAS_PROOF_ID
        path = next(iter(d))
        scope = r["affected_component_scope_review"]
        item = scope["proof_reviews"][proof]
        item["physical_cloud_contract_unchanged"] = False
        self.assertIsNotNone(g._r7_component_review_error(e, d, r, set(), "6"*64))
        item["changed_components"][path].update(disposition="CURRENT_ORIGINAL_PROOF")
        self.assertIsNotNone(g._r7_component_review_error(e, d, r, set(), "6"*64))
        e["transition_scope"] = dict(mode="CURRENT_ORIGINAL", sha256="9"*64)
        scope["evidence_sha256"] = g._routine_digest(e)
        item.update(mode="CURRENT_ORIGINAL", verified_evidence_sha256="9"*64)
        self.assertIsNone(g._r7_component_review_error(e, d, r, set(), "6"*64))
        item["verified_evidence_sha256"] = "0"*64
        self.assertIsNotNone(g._r7_component_review_error(e, d, r, set(), "6"*64))

    def test_prior_signed_packet_carries_exact_original_pins(self):
        g = technical_gate
        _, e, _, _ = self.fixture()
        series = "PAPER-V3-20261124T140152Z"
        identity = dict(repo_sha="a"*40, bundle_sha256="b"*64,
                        strategy_sha256="c"*64, manifest_sha256="d"*64)
        name = next(iter(e["proofs"]))
        e["proofs"][name]["mode"] = "CURRENT_ORIGINAL"
        rows = [dict(id=k, sha256=v["sha256"], status="VERIFIED_PHYSICAL_OR_CLOUD_E2E")
                for k, v in e["proofs"].items()]
        rows.append(dict(id=g._R7_CAS_PROOF_ID, sha256="2"*64, status="VERIFIED_PHYSICAL_OR_CLOUD_E2E"))
        prior = dict(same_series_runtime_transition=dict(kind="V3_SAME_SERIES_RUNTIME_TRANSITION_V1",
                        series_id=series, next=identity),
                     routine_original_scope_reuse=g._R7_ROUTINE_REUSE_KIND,
                     affected_component_evidence=e, experimental_paper_technical_proofs=rows)
        t = dict(kind="V3_SAME_SERIES_RUNTIME_TRANSITION_V1", series_id=series, previous=identity,
                 previous_release_packet_sha256=g._routine_digest(prior))
        self.assertIsNotNone(g._r7_routine_anchor(prior, t, series))
        choice = g._r7_component_prior_proof(prior, name, Path("stage"))
        self.assertEqual(choice, dict(e["proofs"][name], mode="RETAINED"))
        row = next(r for r in rows if r["id"] == name)
        row["sha256"] = "0"*64
        t["previous_release_packet_sha256"] = g._routine_digest(prior)
        self.assertIsNone(g._r7_routine_anchor(prior, t, series))
        with self.assertRaises(ValueError):
            g._r7_component_prior_proof(prior, name, Path("stage"))

    def test_retained_new_transition_original_must_match_prior_packet_pin(self):
        g = technical_gate
        _, evidence, _, _ = self.fixture()
        series = "PAPER-V3-20261124T140152Z"
        identity = dict(repo_sha="a"*40, bundle_sha256="b"*64,
                        strategy_sha256="c"*64, manifest_sha256="d"*64)
        old_transition = dict(kind="V3_SAME_SERIES_RUNTIME_TRANSITION_V1", series_id=series,
                              next=identity)
        host = dict(transition=old_transition)
        cloud = dict(transition=old_transition)
        work = dict(transition=old_transition, independent_original_receipts_verified=True,
                    same_series_transition_reviewed=True,
                    verified_receipt_sha256={"MINIPC_PHYSICAL":g._routine_digest(host),
                                            "SUPABASE_CLOUD":g._routine_digest(cloud)})
        original = dict(kind=g.PROOF_KIND, proof_id=g._R7_CAS_PROOF_ID,
                        fixture_only=False, real_e2e_fixture_only=False,
                        source_originals=[dict(origin=k, original_record=v, original_sha256=g._routine_digest(v))
                                          for k,v in (("MINIPC_PHYSICAL",host),("SUPABASE_CLOUD",cloud),("WORK",work))])
        raw = g._routine_canonical(original)
        pin = hashlib.sha256(raw).hexdigest()
        evidence["transition_scope"] = dict(mode="CURRENT_ORIGINAL", sha256=pin)
        prior = dict(affected_component_evidence=evidence, same_series_runtime_transition=old_transition)
        transition = dict(series_id=series, previous=identity,
                          previous_release_packet_sha256=g._routine_digest(prior))
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); research=root/"research"; research.mkdir()
            (research/("routine-transition-original-"+pin+".json")).write_bytes(raw)
            (research/"same-series-previous-release-packet.json").write_bytes(g._routine_canonical(prior))
            scope=dict(mode="RETAINED_PRIOR_SCOPE",sha256=pin)
            originals, packet_pin, proof_pin=g._r7_component_transition_originals(root,root,transition,scope)
            self.assertEqual(originals["MINIPC_PHYSICAL"]["original_record"],host)
            self.assertEqual(packet_pin,transition["previous_release_packet_sha256"])
            self.assertEqual(proof_pin,pin)
            evidence["transition_scope"]["sha256"]="0"*64
            transition["previous_release_packet_sha256"]=g._routine_digest(prior)
            (research/"same-series-previous-release-packet.json").write_bytes(g._routine_canonical(prior))
            with self.assertRaises(ValueError):
                g._r7_component_transition_originals(root,root,transition,scope)

    def test_fresh_proof_cannot_relabel_prior_or_foreign_original(self):
        g = technical_gate
        name = next(n for n in PROOFS if n != g._R7_CAS_PROOF_ID)
        nxt = dict(repo_sha="a"*40, bundle_sha256="b"*64, strategy_sha256="c"*64, manifest_sha256="d"*64)
        origins = sorted(g.PROOF_ORIGINS[name] - {"WORK"})
        self.assertTrue(origins)
        proof = dict(source_originals=[dict(origin=k, original_record=dict(current_runtime_binding=nxt)) for k in origins])
        raw = g._routine_canonical(proof)
        with patch.object(g, "_evidence_content_error", return_value=None):
            self.assertIsNone(g._r7_current_component_proof_error(name, raw, nxt, "0"*64))
            self.assertIsNotNone(g._r7_current_component_proof_error(name, raw, nxt, hashlib.sha256(raw).hexdigest()))
            proof["source_originals"][0]["original_record"]["current_runtime_binding"] = dict(nxt, repo_sha="e"*40)
            self.assertIsNotNone(g._r7_current_component_proof_error(name, g._routine_canonical(proof), nxt, "0"*64))


class R7RoutinePreparationTests(unittest.TestCase):
    """Synthetic file fixtures only; not original-host release evidence."""

    @staticmethod
    def raw(value):
        return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()

    def pin(self, value):
        return hashlib.sha256(self.raw(value)).hexdigest()

    def test_canonical_stage_uses_git_blob_not_windows_checkout_bytes(self):
        text = (ROOT / "tools/stage-minipc-v3-paper-inactive.ps1").read_text(encoding="utf-8")
        start = text.index("# Canonical tracked Git blobs")
        program = text[start:].split("$code=@'\n", 1)[1].split("\n'@", 1)[0]
        with tempfile.TemporaryDirectory() as tmp:
            src=Path(tmp)/"source"; target=Path(tmp)/"stage"; src.mkdir();target.mkdir()
            def git(*args):
                return subprocess.check_output(["git","-C",str(src),*args],stderr=subprocess.DEVNULL).decode().strip()
            git("init")
            git("config","core.autocrlf","false")
            git("config","user.email","fixture@example.invalid")
            git("config","user.name","Offline fixture")
            paths=["file%d.txt"%i for i in range(20)]
            for rel in paths:
                (src/rel).write_bytes(b"canonical\n")
                (target/rel).write_bytes(b"canonical\r\n")
            git("add",*paths);git("commit","-m","fixture")
            commit=git("rev-parse","HEAD")
            result=subprocess.run([sys.executable,"-I","-B","-",str(src),str(target),commit,*paths],
                                  input=program.encode(),capture_output=True,timeout=60,check=True)
            rows=json.loads(result.stdout)
            self.assertEqual(len(rows),20)
            for row in rows:
                self.assertEqual((target/row["relative_path"]).read_bytes(),b"canonical\n")
                self.assertEqual(row["sha256"],hashlib.sha256(b"canonical\n").hexdigest())
            self.assertEqual(git("status","--porcelain"),"")

    def test_exact_prior_scope_and_no_generic_recovery(self):
        g = technical_gate
        series = "PAPER-V3-20261124T140152Z"
        rows = [dict(id=k, sha256=v) for k,v in g._R7_ROUTINE_ORIGINALS.items()]
        rows.append(dict(id="V3_SINGLE_WRITER_FENCE_CLOUD_CAS_DRYRUN", sha256="1"*64))
        previous = dict(same_series_runtime_transition=dict(kind="V3_SAME_SERIES_RUNTIME_TRANSITION_V1",
                        series_id=series,next=g._R7_ROUTINE_FIRST_PARENT), experimental_paper_technical_proofs=rows)
        t = dict(kind="V3_SAME_SERIES_RUNTIME_TRANSITION_V1", series_id=series,
                 previous=g._R7_ROUTINE_FIRST_PARENT, previous_release_packet_sha256=self.pin(previous))
        with patch.object(g,"_R7_ROUTINE_FIRST_PARENT_PACKET",self.pin(previous)):
            self.assertEqual(g._r7_routine_anchor(previous,t,series),g._R7_FAILED_ACTIVATION_ANCHOR)
        self.assertIsNone(g._r7_routine_anchor(previous,t,series))
        previous["routine_original_scope_reuse"]=g._R7_ROUTINE_REUSE_KIND
        t["previous_release_packet_sha256"]=self.pin(previous)
        self.assertIsNotNone(g._r7_routine_anchor(previous,t,series))
        packet=dict(routine_original_scope_reuse=g._R7_ROUTINE_REUSE_KIND,
                    same_series_runtime_transition=t)
        self.assertTrue(g._r7_routine_scope_requested(packet,series))
        self.assertFalse(g._r7_routine_scope_requested(packet,"PAPER-V3-20261202T000000Z"))
        previous["experimental_paper_technical_proofs"][0]["sha256"]="0"*64
        t["previous_release_packet_sha256"]=self.pin(previous)
        self.assertIsNone(g._r7_routine_anchor(previous,t,series))

    def test_independent_original_envelope_requires_exact_review(self):
        g = technical_gate
        transition = dict(kind="V3_SAME_SERIES_RUNTIME_TRANSITION_V1", series_id="PAPER-V3-20261124T140152Z")
        host = dict(source_id="fixture-host", observed_at_utc="2026-12-02T09:00:00Z")
        cloud = dict(source_id="fixture-cloud", observed_at_utc="2026-12-02T09:00:01Z")
        request = dict(kind="V3_ROUTINE_INDEPENDENT_REVIEW_REQUEST_V1", transition=transition,
                       retained_normal_scope_packet_sha256="a"*64, retained_normal_scope_proof_sha256="b"*64,
                       host=host, cloud=cloud, independent_review_present=False)
        review = dict(kind="V3_ROUTINE_INDEPENDENT_ORIGINAL_REVIEW_V1", source_id="fixture-work",
                      review_request_sha256=self.pin(request), transition=transition,
                      retained_normal_scope_packet_sha256="a"*64, retained_normal_scope_proof_sha256="b"*64,
                      independent_original_receipts_verified=True, same_series_transition_reviewed=True,
                      retained_scope_reuse_reviewed=True,
                      verified_receipt_sha256={"MINIPC_PHYSICAL":self.pin(host),"SUPABASE_CLOUD":self.pin(cloud)})
        envelope = g._routine_original_envelope(request, review)
        self.assertEqual([x["origin"] for x in envelope["source_originals"]],
                         ["MINIPC_PHYSICAL","SUPABASE_CLOUD","WORK"])
        self.assertEqual(envelope["source_originals"][2]["original_record"], review)
        self.assertEqual(envelope["source_originals"][2]["original_sha256"], self.pin(review))
        self.assertFalse(request["independent_review_present"])
        for bad in ({}, dict(review, retained_scope_reuse_reviewed=False),
                    dict(review, review_request_sha256="0"*64),
                    dict(review, retained_normal_scope_packet_sha256="0"*64)):
            with self.assertRaisesRegex(ValueError, "INDEPENDENT_REVIEW_REQUIRED"):
                g._routine_original_envelope(request, bad)
        for bad in (dict(review, source_id=host["source_id"]),
                    dict(review, verified_receipt_sha256={"MINIPC_PHYSICAL":"0"*64,"SUPABASE_CLOUD":self.pin(cloud)})):
            with self.assertRaisesRegex(ValueError, "INDEPENDENT_REVIEW_BINDING_HOLD"):
                g._routine_original_envelope(request, bad)
        with self.assertRaisesRegex(ValueError, "INDEPENDENT_REVIEW_REQUIRED"):
            g._routine_original_envelope(dict(request, cloud=dict(cloud, observed_at_utc="2026-12-02T09:00:02Z")), review)

    def test_preparation_preserves_originals_and_holds_without_current_witness(self):
        g=technical_gate
        series="PAPER-V3-20261124T140152Z"
        with tempfile.TemporaryDirectory() as tmp:
            staging=Path(tmp)/"Staging"; staging.mkdir()
            old_commit="a"*40; new_commit="b"*40
            old=staging/("V3Paper-INACTIVE-"+old_commit[:12])
            stage=staging/("V3Paper-INACTIVE-"+new_commit[:12])
            operator="paper_evaluator/future_operational_or_strategy_component.py"
            paths=[operator]+["tools/fixture%d.py"%n for n in range(19)]
            def make_stage(root,commit,change):
                rows=[]
                for rel in paths:
                    raw=(b"changed" if change and rel==operator else b"retained")
                    f=root/rel;f.parent.mkdir(parents=True,exist_ok=True);f.write_bytes(raw)
                    rows.append(dict(relative_path=rel,sha256=hashlib.sha256(raw).hexdigest()))
                manifest=dict(source_git_sha=commit,source_manifest=rows)
                (root/"v3-paper-inactive-source-manifest.json").write_bytes(self.raw(manifest))
                return self.pin(manifest)
            old_pin=make_stage(old,old_commit,False)
            new_pin=make_stage(stage,new_commit,True)
            prev=dict(repo_sha=old_commit,bundle_sha256="c"*64,strategy_sha256="d"*64,manifest_sha256=old_pin)
            code=dict(source_manifest_sha256=new_pin)
            strategy=dict(policy_utf8_sha256="e"*64)
            identity=dict(repo_sha=new_commit,successor_series_id=series,code_identity=code,strategy_identity=strategy,
                          code_fingerprint_sha256=self.pin(code),strategy_fingerprint_sha256=self.pin(strategy),
                          paper_release_authorized=False,cloud_cas_performed=False)
            prior_root=staging/"old-evidence";(prior_root/"research").mkdir(parents=True)
            rows=[];pins={}
            cas="V3_SINGLE_WRITER_FENCE_CLOUD_CAS_DRYRUN"
            for name in sorted(PROOFS):
                raw=("original "+name).encode()
                rel="research/"+name+".json"
                (prior_root/rel).write_bytes(raw)
                pin=hashlib.sha256(raw).hexdigest()
                rows.append(dict(id=name,sha256=pin,evidence_path=rel,status="VERIFIED_PHYSICAL_OR_CLOUD_E2E"))
                if name!=cas:pins[name]=pin
            prior=dict(same_series_runtime_transition=dict(kind="V3_SAME_SERIES_RUNTIME_TRANSITION_V1",series_id=series,next=prev),
                       routine_original_scope_reuse=g._R7_ROUTINE_REUSE_KIND,
                       experimental_paper_technical_proofs=rows,strategy_revision="V3-fixture")
            prior_file=prior_root/"release-packet.VALIDATED-NOT-SIGNED.json"
            prior_file.write_bytes(self.raw(prior))
            # The previous fixture uses synthetic opaque strings, not real
            # six-proof originals. Mock only provenance/content validation.
            with (patch.object(g,"_R7_ROUTINE_ORIGINALS",pins),
                  patch.object(g,"_r7_component_inventory",return_value={}),
                  patch.object(g,"_pr692_original_proof_pins",return_value=("c"*64,"d"*64)),
                  patch.object(g,"_evidence_content_error",return_value=None)):
                result=g.prepare_r7_routine_release_evidence(stage,prior_file,self.pin(prior),identity)
                self.assertEqual(result["status"],"HOLD_CURRENT_TRANSITION_WITNESS_REQUIRED")
                self.assertEqual(result["retained_original_proofs"],5)
                self.assertFalse(result["start_authorized"])
                self.assertEqual(set(result["source_delta"]),{operator})
                self.assertEqual(g.prepare_r7_routine_release_evidence(stage,prior_file,self.pin(prior),identity),result)
                root=Path(result["evidence_directory"])
                for row in rows:
                    if row["id"]!=cas:
                        target=root/("research/routine-proof-"+row["id"]+"-"+row["sha256"]+".json")
                        self.assertEqual(target.read_bytes(),(prior_root/row["evidence_path"]).read_bytes())
                self.assertFalse(list(root.glob("release-packet.VALIDATED-NOT-SIGNED*.json")))
                (root/"research/routine-current-transition.json").write_text("{}",encoding="utf-8")
                # A stale legacy witness can never be used without the new
                # exact observation + independent component review request.
                self.assertEqual(g.prepare_r7_routine_release_evidence(stage,prior_file,self.pin(prior),identity),result)
                self.assertFalse(list(root.glob("release-packet.VALIDATED-NOT-SIGNED*.json")))
                with self.assertRaisesRegex(ValueError,"evidence digest"):
                    g.prepare_r7_routine_release_evidence(stage,prior_file,"0"*64,identity)


if __name__=="__main__":
    unittest.main()
