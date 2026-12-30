"""Repository integration tests; all prices/clock/Cloud callbacks are fixtures.
No physical release authority, credential access, live network or orders.
"""
from datetime import timedelta
from pathlib import Path
import hashlib
import json
import tempfile
import unittest

from paper_evaluator import v3_experimental_paper_journal_v1 as journal
from paper_evaluator import v3_paper_cloud_receipt_sync_v1 as sync
from paper_evaluator import v3_paper_position_protection_v1 as pos

SERIES = "PAPER-V3-20261124T140152Z"
REV = sync.REVISION
REPO, BUNDLE, STRATEGY = "a"*40, "b"*64, "c"*64
# Actual entry prices and risk marks; the paths and clocks below are test fixtures.
A = ("test-algo", "ALGO/EUR", "2026-11-25T15:53:50Z", "2026-11-25T16:03:03Z", .06867, .06827, .06963957, 1.447413)
B = ("test-night", "NIGHT/EUR", "2026-11-28T13:59:49Z", "2026-11-28T14:02:00Z", .04957, .04928, .04971871, 1.521518)


class LedgerLifecycle(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.j, self.c, self.m, self.a = (root/name for name in ("journal", "capture", "reservations", "ack"))
        for path in (self.j, self.c, self.m, self.a): path.mkdir()
        self.ack = self.a/"ack.json"
        self.when = journal.clock("2026-11-29T12:25:54Z")
        self.quotes, self.calls = {}, []

    def test_prospective_replay_receipt_roundtrip_never_books_a_trade(self):
        from paper_evaluator.v3_paper_missed_opportunity_followup_v1 import research_replay
        start = journal.clock(A[2])
        rows = [{"phase":"P4_VALIDATION", "result":"WAIT", "data":{"market_phase_evidence":{
            "comparison_input":{"status":"CAPTURED","decision_at_utc":start.isoformat(),
                "entry_evidence":{"status":"COMPLETE","frames":{str(k):{"closed_close_eur":1.0} for k in (1,5,15)}},
                "fresh_ticker":{"ask":1.0,"spread_pct":.1}},
            "structural_stop_eur":.95,"gross_scenario_pct":7.0}}}]
        bars = [{"start_at_utc":start.isoformat(),"open":1.0,"low":.99,"high":1.02,"close":1.01}]
        replay = research_replay(rows, bars)
        self.assertIsNotNone(replay)
        base = dict(followup_source="KRAKEN_CLOSED_1M_PATH_CAPTURE_V1",
                    path_contiguous_1m_verified=True,
                    source_status="NO_BUY_OPPORTUNITY_LABEL_NOT_EXECUTABLE_TRADED_PNL",
                    position_net_pnl_eur=None,position_net_return_pct=None)
        for hrs in (6,24,72):
            args = dict(series_id=SERIES,revision=REV,candidate_id=A[0],pair=A[1],
                        event_time_utc=A[2],known_at_utc=(start+timedelta(hours=hrs)).isoformat(),
                        phase=f"FOLLOWUP_{hrs}H",result="MATURE_COMPLETE",event_key=f"NOBUY{hrs}H")
            original = journal.make_receipt(**args,data=base)
            self.assertNotIn("r7_research_replay",original["data"])
            row = journal.make_receipt(**args,data={**base,"r7_research_replay":replay})
            self.assertIsNone(row["data"]["position_net_pnl_eur"])
            self.assertEqual(journal.store_receipt_explicitly(self.j,row)[0],"IMMUTABLE_NEW_RECEIPT")
            with self.assertRaisesRegex(ValueError,"non-secret telemetry"):
                journal.make_receipt(**args,data={**base,"r7_research_replay":replay,"unknown_field":True})
            with self.assertRaisesRegex(ValueError,"cannot book actual"):
                journal.make_receipt(**args,data={**base,"r7_research_replay":replay,"position_net_pnl_eur":1.0})
        envelopes = sync.batch(self.j,SERIES,set(),limit=30,prioritize_trade=True)
        self.assertEqual(len(envelopes),3)
        self.assertTrue(all(json.loads(e["canonical_json"])["data"]["r7_research_replay"] == replay for e in envelopes))
        self.ack_all()
        inv = pos.position_inventory(self.j,SERIES,self.ack)
        self.assertFalse(inv["positions"])
        self.assertFalse(inv["conflicts"])
        self.assertFalse(inv["pending_event_ids"])

    def test_due_followup_turn_cannot_starve_scanner_or_mature_research(self):
        from paper_evaluator.v3_paper_minipc_native_launcher_v1 import (
            _reserve_followup_turn, _followup_missed_after_scanner)
        backlog = {"horizons":{"overdue":591}}
        missed = False
        turns = []
        # Continuous scanner demand uses the available fresh window. Only
        # alternate on real pressure; a failed reserved turn cannot monopolize.
        for _ in range(8):
            reserved = _reserve_followup_turn(missed, backlog, set())
            turns.append("followup" if reserved else "scanner")
            missed = _followup_missed_after_scanner(reserved, not reserved, True, False)
        self.assertEqual(turns, ["scanner","followup"] * 4)
        self.assertFalse(_reserve_followup_turn(True, {"horizons":{"overdue":0}}, set()))
        self.assertFalse(_reserve_followup_turn(True, {"horizons":None}, set()))
        self.assertTrue(_reserve_followup_turn(True, {}, {"live-wait"}))
        self.assertFalse(_reserve_followup_turn(False, backlog, {"live-wait"}))
        # Under normal load, completion or a still-available window keeps
        # scanner-first multi-decision scheduling intact.
        self.assertFalse(_followup_missed_after_scanner(False, True, False, False))
        self.assertFalse(_followup_missed_after_scanner(False, True, True, True))
        self.assertFalse(_followup_missed_after_scanner(False, False, True, False))
        self.assertFalse(_followup_missed_after_scanner(True, True, True, False))

    def test_mature_economic_research_cannot_be_outsorted_by_new_candidates(self):
        from paper_evaluator.v3_paper_minipc_native_launcher_v1 import _select_followup_candidate
        checked = {"z-mature":20, "fill":10}
        eligible = {"fill", "z-mature", "a-new"}
        # Three protected purchase/live-WAIT turns, then genuinely due
        # economic research even if a new unexamined ID would sort first.
        for streak in range(3):
            cid, _, _ = _select_followup_candidate(eligible, {"fill"}, checked, None, False, streak,
                                                    due_research={"z-mature"})
            self.assertEqual(cid,"fill")
        cid, _, streak = _select_followup_candidate(eligible, {"fill"}, checked, None, False, 3,
                                                      due_research={"z-mature"})
        self.assertEqual((cid,streak),("z-mature",0))
        cid, turn, _ = _select_followup_candidate(eligible, set(), checked, "a-new", True, 0,
                                                    due_research={"z-mature"})
        self.assertEqual((cid,turn),("a-new",False))  # one saved-prefix continuation
        cid, _, _ = _select_followup_candidate(eligible, set(), checked, "a-new", False, 0,
                                               due_research={"z-mature"})
        self.assertEqual(cid,"z-mature")
        cid, _, _ = _select_followup_candidate(eligible, set(), checked, None, False, 0)
        self.assertEqual(cid,"a-new")  # unchanged when no relevant mature research is due

    def test_candidate_exception_only_reconciles_pending_originals(self):
        from paper_evaluator.v3_paper_minipc_native_launcher_v1 import _reconcile_candidate_exception_inventory
        from unittest.mock import Mock
        clean = dict(conflicts={},acked_without_local=set(),pending_event_ids=set(),
                     pending_trade_event_ids=set(),original_history_available=True)
        err = ValueError("fixture")
        read = Mock(return_value=clean); ack = Mock()
        self.assertIs(_reconcile_candidate_exception_inventory(read,ack,err), clean)
        read.assert_called_once(); ack.assert_not_called()
        pending = {**clean,"pending_event_ids":{"receipt"}}
        read = Mock(side_effect=[pending,clean]); ack = Mock()
        self.assertIs(_reconcile_candidate_exception_inventory(read,ack,err),clean)
        self.assertEqual(read.call_count,2); ack.assert_called_once()
        bad = {**clean,"pending_event_ids":{"trade"},"pending_trade_event_ids":{"trade"}}
        read = Mock(side_effect=[bad,bad]); ack = Mock()
        with self.assertRaisesRegex(ValueError,"fixture"):
            _reconcile_candidate_exception_inventory(read,ack,err)
        ack.assert_called_once()
        read = Mock(return_value={**clean,"conflicts":{"candidate":"fixture"}}); ack = Mock()
        with self.assertRaisesRegex(ValueError,"fixture"):
            _reconcile_candidate_exception_inventory(read,ack,err)
        ack.assert_not_called()

    def test_archive_ack_basis_keeps_exact_supersets_and_incomparable_originals(self):
        from unittest.mock import patch
        def ack(ids, series=SERIES):
            raw = json.dumps({"series_id": series, "revision": REV, "acked": ids}).encode()
            return "ack.json:" + hashlib.sha256(raw).hexdigest(), raw
        a, b, c = "a"*64, "b"*64, "c"*64
        small, covering, other = ack([a]), ack([a, b]), ack([c])
        history = (small, covering, small, other)
        bound = sum(len(raw) + 128 for _, raw in (covering, other))
        with patch.object(pos, "_ORIGINAL_INVENTORY_CACHE", None), \
             patch.object(pos, "MAX_ARCHIVE_POSITION_CACHE_BYTES", bound), \
             patch.object(pos, "_read_verified_archived_originals", return_value=iter(history)):
            snapshot = pos.prepare_original_inventory_archive(self.a)
            self.assertEqual(set(snapshot), {covering, other})
            self.assertEqual(pos.original_inventory_cache_usage()["archive_position_cache_bytes"], bound)
            self.assertEqual(pos._ack_ids(self.ack, SERIES, snapshot), {a, b, c})
            self.assertEqual(pos._ack_ids(self.ack, SERIES, history), {a, b, c})
        # A foreign checkpoint with identical IDs is never silently subsumed.
        foreign = ack([a], "PAPER-V3-20261125T140152Z")
        with patch.object(pos, "_ORIGINAL_INVENTORY_CACHE", None), \
             patch.object(pos, "_read_verified_archived_originals", return_value=iter((covering, foreign))):
            snapshot = pos.prepare_original_inventory_archive(self.a)
            with self.assertRaisesRegex(ValueError, "foreign or ambiguous original ACK"):
                pos._ack_ids(self.ack, SERIES, snapshot)
        # Invalid duplicates are rejected before any compact snapshot appears,
        # even when an already checked original covers their apparent IDs.
        with patch.object(pos, "_ORIGINAL_INVENTORY_CACHE", None), \
             patch.object(pos, "_read_verified_archived_originals", return_value=iter((covering, ack([a, a])))):
            with self.assertRaisesRegex(ValueError, "foreign or ambiguous original ACK"):
                pos.prepare_original_inventory_archive(self.a)
            self.assertIsNone(pos._ORIGINAL_INVENTORY_CACHE)

    def test_exact_byte_fold_cache_observes_mutation_ack_and_caller_isolation(self):
        from unittest.mock import patch
        import os
        pos._POSITION_FOLD_MEMO = None
        self.addCleanup(setattr, pos, "_POSITION_FOLD_MEMO", None)
        self.fill(A)
        first = pos.position_inventory(self.j, SERIES, self.ack)
        expected = pos.position_inventory(self.j, SERIES, self.ack)
        first["positions"][A[0]]["qty"] = -1
        first["by"][A[0]][0]["data"]["tampered"] = True
        with patch.object(pos, "event_id", side_effect=AssertionError("unchanged fold recomputed")):
            self.assertEqual(pos.position_inventory(self.j, SERIES, self.ack), expected)
        self.ack_all()
        acked = pos.position_inventory(self.j, SERIES, self.ack)
        self.assertFalse(acked["pending_trade_event_ids"])
        target = next(p for p in self.j.glob("*.json") if json.loads(p.read_bytes())["phase"]=="SCANNER_CAPTURE")
        original = target.read_bytes(); stamp = target.stat()
        modified = original.replace(b'"orders":false', b'"orders":true ')
        self.assertNotEqual(modified, original)
        self.assertEqual(len(modified), len(original))
        target.write_bytes(modified)
        os.utime(target, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
        with self.assertRaises(ValueError):
            pos.position_inventory(self.j, SERIES, self.ack)
        target.write_bytes(original)
        self.assertEqual(pos.position_inventory(self.j, SERIES, self.ack), acked)
        self.fill(B)
        self.assertIn(B[0], pos.position_inventory(self.j, SERIES, self.ack)["positions"])

    def test_completed_acked_history_skips_content_reads_but_detects_audit_drift(self):
        from unittest.mock import patch
        import os
        pos._POSITION_FOLD_MEMO = None
        self.addCleanup(setattr, pos, "_POSITION_FOLD_MEMO", None)
        self.emit(A,"SCANNER_CAPTURE","SEEN","FIRST",{},A[2])
        for h in (6,24,72):
            self.emit(A,f"FOLLOWUP_{h}H","CENSORED",f"NOBUY{h}H",{"censor_reason":"TEST_FIXTURE"},self.clock())
        self.fill(B)
        self.ack_all()
        first = pos.position_inventory(self.j,SERIES,self.ack)
        self.assertNotIn(A[0],first["research_pending"])
        originals = {p.name:json.loads(p.read_bytes()) for p in self.j.glob("*.json")}
        history = {name for name,row in originals.items() if row["candidate_id"]==A[0]}
        active = {name for name,row in originals.items() if row["candidate_id"]==B[0]}
        # Pick an audit bucket not containing any historical receipt.
        bucket = next(b for b in range(32) if all(int(n[:2],16)%32!=b for n in history))
        journal._JOURNAL_AUDIT_TURN = (bucket-1)%32
        actual = Path.read_bytes; reads=[]
        def read(path):
            if path.parent==self.j: reads.append(path.name)
            return actual(path)
        with patch.object(Path,"read_bytes",read):
            self.assertEqual(pos.position_inventory(self.j,SERIES,self.ack),first)
        self.assertTrue(active.issubset(reads)); self.assertFalse(history.intersection(reads))
        # Explicit historical archive validation reads every original, without
        # altering/evicting the live writer's reuse state.
        memo, index = pos._POSITION_FOLD_MEMO, journal._JOURNAL_INDEX_STATE
        reads.clear()
        with patch.object(Path,"read_bytes",read):
            self.assertEqual(pos.position_inventory(self.j,SERIES,self.ack,checkpoint=lambda:None),first)
        self.assertTrue(set(originals).issubset(reads))
        self.assertIs(pos._POSITION_FOLD_MEMO,memo); self.assertIs(journal._JOURNAL_INDEX_STATE,index)
        target=self.j/next(iter(history)); raw=target.read_bytes(); before=target.stat()
        modified=raw.replace(b'"orders":false',b'"orders":true ')
        self.assertNotEqual(raw,modified); target.write_bytes(modified)
        os.utime(target,ns=(before.st_atime_ns,before.st_mtime_ns))
        # Simulate unchanged metadata (NTFS creation-time ambiguity). The
        # rotating exact-byte audit must still discover the drift.
        st=target.stat(); old=journal._JOURNAL_INDEX_STATE[1][target.name]
        journal._JOURNAL_INDEX_STATE[1][target.name]=((st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns,st.st_ctime_ns,st.st_nlink),old[1],old[2])
        journal._JOURNAL_AUDIT_TURN=(int(target.name[:2],16)%32-1)%32
        with self.assertRaisesRegex(ValueError,"historical journal receipt changed"):
            pos.position_inventory(self.j,SERIES,self.ack)
        target.write_bytes(raw)
        self.assertEqual(pos.position_inventory(self.j,SERIES,self.ack),first)

    def clock(self): return self.when.isoformat()

    def emit(self, record, phase, result, key, data, at=None):
        cid, pair, signal, entry, *_ = record
        row = journal.make_receipt(series_id=SERIES, revision=REV, candidate_id=cid, pair=pair,
            event_time_utc=signal, known_at_utc=at or entry, phase=phase, result=result, event_key=key, data=data)
        journal.store_receipt_explicitly(self.j, row)
        return row

    def test_historical_no_p4_is_research_only_but_reservation_still_quarantined(self):
        self.emit(A, "SCANNER_CAPTURE", "SEEN", "FIRST",
                  {"candidate_origin":"SCANNER",
                   "source_status":"ORIGINAL_SELECTED_FOR_PRE_MODEL_REVIEW_ONLY"}, A[2])
        self.emit(A, "FULL_REVIEW_ELIGIBILITY", "PASS", "FIRST", {})
        self.emit(A, "SOURCE_INPUT", "UNKNOWN", "FRESHRECHECK", {})
        self.emit(B, "SCANNER_CAPTURE", "SEEN", "FIRST",
                  {"candidate_origin":"SCANNER",
                   "source_status":"ORIGINAL_SELECTED_FOR_PRE_MODEL_REVIEW_ONLY"}, B[2])
        self.emit(B, "FULL_REVIEW_ELIGIBILITY", "PASS", "FIRST", {})
        self.emit(B, "SOURCE_INPUT", "PASS", "FRESHRECHECK", {})
        self.emit(B, "FULL_REVIEW_ELIGIBILITY", "SKIP", "FRESHRECHECK",
                  {"candidate_origin":"SCANNER","review_family":"FIRST_SCANNER_EARLY_REVIEW"})
        self.ack_all()
        inventory = pos.position_inventory(self.j, SERIES, self.ack)
        original = {p.name:p.read_bytes() for p in self.j.iterdir()}
        self.assertEqual(inventory["research_pending"], {A[0], B[0]})
        self.assertEqual(pos.active_followup_candidates(inventory, SERIES, self.m, self.clock()), set())
        self.assertEqual(pos.active_followup_candidates(inventory, SERIES, self.m, self.clock()), set())
        (self.m/"fixture.reserved.json").write_text(json.dumps({
            "series_id":SERIES,"candidate_id":A[0],
            "kind":"V3_PAPER_MODEL_HTTP_RESERVED_BEFORE_NETWORK_V1","no_automatic_retry":True}))
        self.assertEqual(pos.active_followup_candidates(inventory, SERIES, self.m, self.clock()), {A[0]})
        self.assertEqual(original, {p.name:p.read_bytes() for p in self.j.iterdir()})
        self.assertEqual(inventory["research_pending"], {A[0], B[0]})

    def _no_p4(self, record, disposition):
        self.emit(record, "SCANNER_CAPTURE", "SEEN", "FIRST",
                  {"candidate_origin":"SCANNER",
                   "source_status":"ORIGINAL_SELECTED_FOR_PRE_MODEL_REVIEW_ONLY"}, record[2])
        self.emit(record, "FULL_REVIEW_ELIGIBILITY", "PASS", "FIRST", {})
        if disposition == "source_unknown":
            self.emit(record, "SOURCE_INPUT", "UNKNOWN", "FRESHRECHECK", {})
        elif disposition == "review_skip":
            self.emit(record, "SOURCE_INPUT", "PASS", "FRESHRECHECK", {})
            self.emit(record, "FULL_REVIEW_ELIGIBILITY", "SKIP", "FRESHRECHECK",
                      {"candidate_origin":"SCANNER","review_family":"FIRST_SCANNER_EARLY_REVIEW"})
        elif disposition == "free_rule_interrupted":
            self.emit(record, "SOURCE_INPUT", "PASS", "FRESHRECHECK", {})
            self.emit(record, "FULL_REVIEW_ELIGIBILITY", "PASS", "FRESHRECHECK",
                      {"candidate_origin":"SCANNER","review_family":"FIRST_SCANNER_EARLY_REVIEW"})
            self.emit(record, "MODEL_REQUEST", "SKIP", "FRESHRECHECK",
                      {"source_status":"FREE_RULE_V3_P4_NO_MODEL","model_http_attempts_reserved":0})

    def _close_optional(self, *, deadline=100, monotonic=lambda: 0):
        inventory = pos.position_inventory(self.j, SERIES, self.ack)
        return pos._finalize_expired_pre_model_research(
            inventory=inventory, series_id=SERIES, journal=self.j, model_reservations=self.m,
            clock_now=self.clock, deadline=deadline, monotonic=monotonic)

    def test_expired_no_p4_originals_close_due_only_and_continue_at_maturity(self):
        old = A
        mid = B
        early = ("early-only", B[1], B[2], B[3], *B[4:])
        skipped_model = ("free-rule-interrupted", B[1], B[2], B[3], *B[4:])
        for record, disposition in ((old,"source_unknown"), (mid,"review_skip"),
                (early,"initial_only"), (skipped_model,"free_rule_interrupted")):
            self._no_p4(record, disposition)
        self.ack_all()
        immutable = {p.name:p.read_bytes() for p in self.j.iterdir()}
        self.when = journal.clock(B[2]) + timedelta(hours=25)
        before = pos.research_horizon_backlog(pos.position_inventory(self.j,SERIES,self.ack),self.when)
        self.assertEqual(before["overdue"], 9)
        self.assertEqual(before["not_due"], 3)
        closed = self._close_optional()
        self.assertEqual(closed["new_local_final_horizons"], 9)
        self.assertEqual(closed["horizons"]["overdue"], 0)
        self.assertEqual(closed["horizons"]["not_due"], 3)
        self.assertEqual(closed["horizons"]["final"], 9)
        self.assertEqual(closed["research_pending_candidates"], 3)
        self.assertEqual(self._close_optional()["new_local_final_horizons"], 0)
        self.assertEqual(immutable, {name:(self.j/name).read_bytes() for name in immutable})
        new = [json.loads(p.read_bytes()) for p in self.j.iterdir() if p.name not in immutable]
        self.assertTrue(all(r["result"]=="CENSORED" and r["phase"].startswith("FOLLOWUP_")
                            and r["data"]["position_net_pnl_eur"] is None
                            and r["data"]["position_net_return_pct"] is None for r in new))
        self.ack_all()
        self.when = journal.clock(B[2]) + timedelta(hours=73)
        closed = self._close_optional()
        self.assertEqual(closed["new_local_final_horizons"], 3)
        self.assertEqual(closed["research_pending_candidates"], 0)
        self.assertEqual(closed["horizons"]["final"], 12)
        self.assertEqual(self._close_optional()["new_local_final_horizons"], 0)

    def test_free_rule_nonbuy_horizons_reuse_existing_batch_without_touching_wait_or_prior_final(self):
        for record, decision in ((A,"REJECT"),(B,"WAIT")):
            self._no_p4(record, "free_rule_interrupted")
            self.emit(record,"P4_VALIDATION",decision,"FRESHRECHECK",
                {"p4_decision":decision,"rule_based_primary":True,"model_http_requests":0})
        self.when = journal.clock(B[2]) + timedelta(hours=25)
        self.emit(A,"FOLLOWUP_6H","MATURE_COMPLETE","NOBUY6H",
            {"source_status":"NO_BUY_OPPORTUNITY_LABEL_NOT_EXECUTABLE_TRADED_PNL", "followup_source":"KRAKEN_CLOSED_1M_PATH_CAPTURE_V1",
             "path_contiguous_1m_verified":True,"position_net_pnl_eur":None,
             "position_net_return_pct":None}, at=self.clock())
        self.ack_all()
        immutable = {p.name:p.read_bytes() for p in self.j.iterdir()}
        self.assertEqual(self._close_optional()["new_local_final_horizons"], 1 + 1) # A 24h and 72h
        self.assertEqual(immutable,{name:(self.j/name).read_bytes() for name in immutable})
        new = [json.loads(p.read_bytes()) for p in self.j.iterdir() if p.name not in immutable]
        self.assertTrue(all(r["candidate_id"] == A[0] and r["result"] == "CENSORED"
                            and r["data"]["censor_reason"] == "CENSORED_OPTIONAL_RESEARCH_BUDGET" for r in new))
        self.ack_all()
        self.assertEqual(self._close_optional()["new_local_final_horizons"],0)

    def test_expired_no_p4_reservation_response_and_actual_trade_do_not_close(self):
        self._no_p4(A, "source_unknown")
        self._no_p4(B, "review_skip")
        self.emit(B, "MODEL_RESPONSE", "PASS", "FRESHRECHECK", {})
        filled = ("real-position", A[1], A[2], A[3], *A[4:])
        self.fill(filled)
        (self.m/"fixture.reserved.json").write_text(json.dumps({
            "series_id":SERIES,"candidate_id":A[0],
            "kind":"V3_PAPER_MODEL_HTTP_RESERVED_BEFORE_NETWORK_V1","no_automatic_retry":True}))
        self.ack_all()
        self.when = journal.clock(B[2]) + timedelta(hours=73)
        old = {p.name:p.read_bytes() for p in self.j.iterdir()}
        result = self._close_optional()
        self.assertEqual(result["new_local_final_horizons"], 0)
        self.assertEqual(result["horizons"]["overdue"], 9)
        self.assertEqual(old, {p.name:p.read_bytes() for p in self.j.iterdir()})
        self.assertEqual(pos.position_inventory(self.j,SERIES,self.ack)["positions"].keys(), {filled[0]})

    def test_optional_batch_fits_existing_ack_and_resumes_after_partial_failure(self):
        from unittest.mock import patch
        for i in range(12):
            self._no_p4((f"old-{i:02}", A[1], A[2], A[3], *A[4:]),"source_unknown")
        self.ack_all()
        self.when = journal.clock(A[2]) + timedelta(hours=73)
        self.assertEqual(self._close_optional(deadline=0)["new_local_final_horizons"], 0)
        original = pos.store_receipt_explicitly
        calls = 0
        def fail_third(*args):
            nonlocal calls
            calls += 1
            if calls == 3: raise OSError("fixture disk unavailable")
            return original(*args)
        with patch.object(pos, "store_receipt_explicitly", fail_third):
            partial = self._close_optional()
        self.assertEqual(partial["new_local_final_horizons"], 2)
        self.assertEqual(partial["status"], "DEFERRED_OSERROR")
        self.assertEqual(partial["horizons"]["overdue"], 34)
        self.ack_all()
        batch = self._close_optional()
        self.assertEqual(batch["new_local_final_horizons"], 30)
        self.assertEqual(batch["horizons"]["overdue"], 4)
        self.ack_all()
        self.assertEqual(self._close_optional()["new_local_final_horizons"], 4)
        self.assertEqual(self._close_optional()["horizons"]["overdue"], 0)

    def test_optional_sweep_respects_trade_ack_and_protection_priority(self):
        self._no_p4(A,"source_unknown")
        self.ack_all()
        self.when = journal.clock(A[2]) + timedelta(hours=73)
        # Native current sweep, no public requests for this historical original.
        args=dict(series_id=SERIES,journal=self.j,capture_dir=self.c,ack_file=self.ack,
                  clock_now=self.clock,ticker=self.ticker,capture=self.no_capture,
                  authorize_candidate=lambda c:{"can_tick":True}, _capability=pos._LOCKED_SWEEP_CAPABILITY,
                  optional_research_reservations=self.m)
        held=pos.run_position_sweep(**args,capture_budget_seconds=0)
        self.assertEqual(held["research"]["optional_horizons"]["new_local_final_horizons"],0)
        self.fill(B)  # actual trade ACK still pending
        held=pos.run_position_sweep(**args,capture_budget_seconds=2)
        self.assertEqual(held["research"]["optional_horizons"]["new_local_final_horizons"],0)
        self.ack_all()
        self.quotes["NIGHTEUR"]=TimeoutError()
        held=pos.run_position_sweep(**args,capture_budget_seconds=2)
        self.assertFalse(held["position_checks_complete"])
        self.assertEqual(held["research"]["optional_horizons"]["new_local_final_horizons"],0)
        self.quotes["NIGHTEUR"]={"bid":B[4]*1.02,"ask":B[4]*1.021}
        final=pos.run_position_sweep(**args,capture_budget_seconds=2)
        self.assertTrue(final["position_checks_complete"])
        self.assertEqual(final["research"]["optional_horizons"]["new_local_final_horizons"],3)
        self.assertTrue(final["accounting"]["cloud_trade_ack_complete"])
        self.assertEqual(final["open_positions_after"],1)

    def test_historical_ambiguous_or_final_p4_not_filtered(self):
        self.fill(A)
        self.emit(B, "SCANNER_CAPTURE", "SEEN", "FIRST",
                  {"candidate_origin":"SCANNER",
                   "source_status":"ORIGINAL_SELECTED_FOR_PRE_MODEL_REVIEW_ONLY"}, B[2])
        self.emit(B, "FULL_REVIEW_ELIGIBILITY", "PASS", "FIRST", {})
        self.emit(B, "SOURCE_INPUT", "UNKNOWN", "FRESHRECHECK", {})
        self.emit(B, "MODEL_RESPONSE", "PASS", "FRESHRECHECK", {})
        self.ack_all()
        inventory = pos.position_inventory(self.j, SERIES, self.ack)
        self.assertEqual(pos.active_followup_candidates(inventory, SERIES, self.m, self.clock()), {A[0], B[0]})

    def test_optional_final_no_buy_waits_for_due_horizon_without_mutation(self):
        self.fill(A)
        origin = journal.clock(B[2])
        self.emit(B, "SCANNER_CAPTURE", "SEEN", "FIRST", {"candidate_origin":"SCANNER"}, B[2])
        self.emit(B, "P4_VALIDATION", "REJECT", "FIRST", {})
        self.ack_all()
        inventory = pos.position_inventory(self.j, SERIES, self.ack)
        original = {p.name:p.read_bytes() for p in self.j.iterdir()}
        self.when = origin + timedelta(hours=2)
        self.assertEqual(pos.active_followup_candidates(inventory, SERIES, self.m, self.clock()), {A[0]})
        self.when = origin + timedelta(hours=7)
        self.assertEqual(pos.active_followup_candidates(inventory, SERIES, self.m, self.clock()), {A[0], B[0]})
        self.assertEqual(original, {p.name:p.read_bytes() for p in self.j.iterdir()})
        self.assertEqual(inventory["research_pending"], {A[0], B[0]})

    def test_pr898_due_actual_fill_finalizes_despite_future_capture_failure(self):
        from paper_evaluator import v3_paper_minipc_selective_tick_v1 as tick
        from paper_evaluator import v3_paper_minipc_closed_1m_capture_v1 as cap
        from unittest.mock import patch
        self.fill(A); self.ack_all()
        entry = journal.clock(A[3])
        first = entry.replace(second=0, microsecond=0) + timedelta(minutes=1)
        self.when = first + timedelta(hours=9)
        self.assertEqual(pos.due_purchase_followups(
            pos.position_inventory(self.j, SERIES, self.ack), {A[0], B[0]}, self.when), {A[0]})
        # 360 real fixture minute bars, each witnessed immediately.
        for start in range(0, 360, 10):
            observed = first + timedelta(minutes=start+10)
            def loader(_, start=start):
                return {"error": [], "result": {"ALGOEUR": [
                    [int((first+timedelta(minutes=i)).timestamp()), ".06867", ".069",
                     ".0685", ".0688", ".0688", "10", 2]
                    for i in range(start, start+10)], "last": 1}}
            cap.capture_public_1m(pair=A[1], altname="ALGOEUR", outdir=self.c,
                                 loader=loader, clock=lambda:observed)
        candidate = pos.candidate_capture(self.c, SERIES, A[0], A[1], A[2])
        class UnknownCaptureFailure(Exception): pass
        def unavailable(**kw): raise UnknownCaptureFailure()
        with patch.dict(cap._capture_catalogs, clear=True):
            catalog = cap.enable_original_capture_catalog(self.c); catalog.build()
            result = tick.tick_once(candidate=candidate, series_id=SERIES, journal=self.j,
                capture_dir=self.c, clock_now=self.clock, capture=unavailable,
                _released_tick_capability=tick._RELEASED_TICK_AFTER_LIVE_CLOUD_LOCK)
        self.assertEqual(result["horizons"], {"6h":"IMMUTABLE_NEW_RECEIPT"})
        self.assertEqual(result["source_capture"], "FOLLOWUP_FUTURE_CAPTURE_DEFERRED")
        inv=pos.position_inventory(self.j, SERIES, self.ack)
        final=[r for r in inv["by"][A[0]] if r["phase"]=="FOLLOWUP_6H" and r["result"]=="MATURE_COMPLETE"]
        self.assertEqual(len(final),1)
        self.assertEqual(pos.due_purchase_followups(inv, {A[0]}, self.when), set())
        self.ack_all()
        self.assertFalse(pos.position_inventory(self.j,SERIES,self.ack)["pending_trade_event_ids"])

    def test_pr898_closed_observation_precedes_bulk_and_does_not_use_open_planner(self):
        from unittest.mock import patch
        self.fill(A); self.ack_all()
        self.when = journal.clock(A[3])+timedelta(minutes=10)
        self.quotes["ALGOEUR"]={"bid":A[5]*.9,"ask":A[5]*.901}
        self.assertEqual(self.sweep(initial_budget_eur=800)["open_positions_after"],0)
        self.ack_all()
        # Last 72h horizon is measured from the actual exit, not the fill.
        self.when += timedelta(hours=72, seconds=30)
        quotes, called = [], []
        def forbid_open_planner(_): raise AssertionError("closed original is not an open position")
        def bulk(**kw):
            self.assertEqual(len(quotes),1)
            called.append("bulk")
            return {"status":"FIXTURE"}
        with patch.object(pos,"_research_capture",side_effect=bulk):
            result=pos.run_position_sweep(series_id=SERIES,journal=self.j,capture_dir=self.c,
                ack_file=self.ack,clock_now=self.clock,ticker=self.ticker,capture=self.no_capture,
                authorize_candidate=forbid_open_planner,_capability=pos._LOCKED_SWEEP_CAPABILITY,
                initial_budget_eur=800,capture_budget_seconds=10,quote_observer=quotes.append,
                observe_after_exit=True)
        self.assertTrue(result["position_checks_complete"])
        self.assertEqual(result["new_receipts"],0)
        self.assertEqual(result["pending_trade_acks"],0)
        self.assertEqual(len(quotes),1)
        self.assertEqual(quotes[0]["candidate_id"],A[0])
        self.assertEqual(called,["bulk"])

    def test_expired_research_window_does_not_scan_or_capture_again(self):
        self.emit(A, "SCANNER_CAPTURE", "SEEN", "FIRST",
                  {"candidate_origin":"SCANNER"}, A[2])
        self.ack_all()
        inventory = pos.position_inventory(self.j, SERIES, self.ack)
        # Old candidate remains economically observable from original data,
        # but fresh snapshots cannot witness its already expired window.
        self.assertEqual(inventory["research_pending"], {A[0]})
        from unittest.mock import patch
        with patch.object(pos, "_recent_capture_index", side_effect=AssertionError("no active pair")):
            result = pos._research_capture(inv=inventory, series_id=SERIES, capture_dir=self.c,
                capture=self.no_capture, clock_now=self.clock, budget_seconds=10, monotonic=lambda:0)
        self.assertEqual(result["tracked_pairs"], 0)
        self.assertTrue(result["coverage_complete_not_proven"])
        self.assertEqual(inventory["research_pending"], {A[0]})

    def fill(self, record, final=False, allocation=None):
        cid, pair, signal, entry, ask, stop, trigger, cost = record
        self.emit(record, "SCANNER_CAPTURE", "SEEN", "FIRST", {"candidate_origin":"SCANNER"}, signal)
        for key in ("FIRST", "FRESHRECHECK"):
            self.emit(record, "FULL_REVIEW_ELIGIBILITY", "PASS", key, {})
        self.emit(record, "MODEL_REQUEST", "SKIP", "FRESHRECHECK", {"source_status":"FREE_RULE_V3_P4_NO_MODEL", "model_http_attempts_reserved":0})
        market_evidence = {"adaptive_allocation":allocation,"gross_scenario_pct":8.0} if allocation else None
        witness = {"market_phase_evidence":market_evidence} if market_evidence else {}
        amount = allocation["scout_eur"] if allocation else 50.
        self.emit(record, "P4_VALIDATION", "BUY_SCOUT", "FRESHRECHECK", {
            "p4_decision":"BUY_SCOUT", "p4_status":"FULL_BUY_SCOUT_CONTRACT_VALIDATED_OFFLINE_NOT_RELEASE_EVIDENCE",
            "rule_based_primary":True, "model_http_requests":0, "ask_eur":ask,
            "validated_stop_eur":stop, "validated_stage2_eur":trigger, "total_cost_pct":cost, **witness})
        self.emit(record, "PAPER_FILL", "PAPER_FILLED", "FRESHRECHECK", {
            "paper_entry_ask_eur":ask, "paper_entry_qty":pos.scout_quantity(amount,ask,adaptive=True) if allocation else 50/ask, "paper_entry_fee_eur":round(amount*pos.FEE,6),
            "validated_stop_eur":stop, "validated_stage2_eur":trigger, "stage2_ttl_minutes":30,
            "total_cost_pct":cost, "source_status":"ASSUMED_VIRTUAL_PAPER_ASK_NOT_REAL_EXCHANGE_FILL", **witness})
        for h in (6,24,72):
            self.emit(record, f"FOLLOWUP_{h}H", "PENDING", "FRESHRECHECK", {})
            if final:
                self.emit(record, f"FOLLOWUP_{h}H", "CENSORED", f"FINAL{h}H", {"censor_reason":"TEST_FIXTURE"}, self.clock())
        pos.preserve_candidate_capture(self.c, SERIES, {"candidate_id":cid, "pair":pair, "event_time_utc":signal,
            "altname":pair.replace("/", ""), "entry_origin":"SCANNER"})
        self.quotes[pair.replace("/", "")] = {"bid":ask*1.02, "ask":ask*1.021}

    def ack_all(self):
        sync._replace_json(self.ack, {"schema":1, "series_id":SERIES, "revision":REV,
            "acked":sorted(p.stem for p in self.j.glob("*.json"))})

    def ticker(self, alias):
        self.calls.append(alias); value = self.quotes[alias]
        if isinstance(value, Exception): raise value
        return value

    def no_capture(self, **kw):
        raise RuntimeError("no market network in fixture")

    def sweep(self, **kw):
        return pos.run_position_sweep(series_id=SERIES, journal=self.j, capture_dir=self.c, ack_file=self.ack,
            clock_now=self.clock, ticker=self.ticker, capture=self.no_capture,
            authorize_candidate=lambda c: {"can_tick":True}, _capability=pos._LOCKED_SWEEP_CAPABILITY,
            capture_budget_seconds=0, **kw)

    def lossy_post(self):
        accepted, sent = {}, []
        def post(url, token, payload):
            sent.append([r["event_id"] for r in payload["receipts"]])
            for row in payload["receipts"]:
                self.assertEqual(hashlib.sha256(row["canonical_json"].encode()).hexdigest(),row["sha256"])
                self.assertEqual(accepted.setdefault(row["event_id"],row["sha256"]),row["sha256"])
            if len(sent)==1: raise TimeoutError("lost ACK after simulated remote commit")
            return {"ok":True,"series_id":SERIES,"accepted_receipts":len(payload["receipts"])}
        return post, accepted, sent

    def test_historical_capture_count_does_not_consume_live_index_capacity(self):
        import os
        from unittest.mock import patch
        for i in range(4):
            path = self.c / (str(i) + ".json")
            path.write_text("historical original retained")
            old = (self.when - timedelta(days=2)).timestamp()
            os.utime(path, (old, old))
        with patch.object(pos, "MAX_CAPTURE_FILES", 2):
            self.assertEqual(pos._recent_capture_index(self.c, self.clock()), {})
            calls = []
            result = pos.reuse_or_capture(pair="ALGO/EUR", altname="ALGOEUR",
                outdir=self.c, capture=lambda **kw: calls.append(kw) or {"status":"CAPTURED"},
                clock_now=self.clock)
            self.assertEqual(result["status"], "CAPTURED")
            self.assertEqual(len(calls), 1)
        self.assertEqual(len(list(self.c.glob("*.json"))), 4)

    def test_recent_capture_deadline_applies_even_to_historical_files(self):
        import os
        for i in range(3):
            p = self.c / (str(i)+".json")
            p.write_text("old")
            old=(self.when-timedelta(days=2)).timestamp()
            os.utime(p,(old,old))
        elapsed=iter([0,1,2,3])
        with self.assertRaisesRegex(pos.RecentCaptureCapacityExceeded, "time budget"):
            pos._recent_capture_index(self.c,self.clock(),deadline=1,
                                      monotonic=lambda:next(elapsed))
        self.assertEqual(len(list(self.c.glob("*.json"))),3)

    def test_recent_capture_capacity_remains_enforced(self):
        import os
        from unittest.mock import patch
        for i in range(3):
            raw = json.dumps({"kind":"OTHER", "i":i}).encode()
            path = self.c / (hashlib.sha256(raw).hexdigest() + ".json")
            path.write_bytes(raw)
            os.utime(path, (self.when.timestamp(), self.when.timestamp()))
        with patch.object(pos, "MAX_CAPTURE_FILES", 2):
            with self.assertRaisesRegex(ValueError, "recent capture index capacity"):
                pos._recent_capture_index(self.c, self.clock())

    def test_partial_lifecycle_with_stage2_gap_and_lost_ack(self):
        self.fill(A); self.fill(B); self.ack_all()
        self.when=journal.clock(B[3])+timedelta(minutes=5)
        self.quotes["NIGHTEUR"]={"bid":B[6]*1.0001,"ask":B[6]*1.0002}
        stage={B[0]:dict(trigger_basis="FRESH_BID",candidate_id=B[0],max_effective_price_eur=B[6]*1.003,max_position_loss_eur=10)}
        partial={B[0]:dict(candidate_id=B[0],partial_fraction=.4,min_net_gain_r=1,min_partial_eur=10)}
        r=self.sweep(stage2_policies=stage,partial_policies=partial,initial_budget_eur=1000)
        self.assertEqual(r["new_receipts"],1); self.assertTrue(r["position_checks_complete"])
        self.quotes["ALGOEUR"]=TimeoutError()
        self.assertAlmostEqual(r["accounting"]["open_cost_eur"],150.9)
        self.when+=timedelta(seconds=5); self.quotes["NIGHTEUR"]={"bid":B[4]*1.15,"ask":B[4]*1.151}
        self.assertEqual(self.sweep(stage2_policies=stage,partial_policies=partial,initial_budget_eur=1000)["new_receipts"],0)
        self.ack_all(); r=self.sweep(stage2_policies=stage,partial_policies=partial,initial_budget_eur=1000)
        self.assertEqual(r["new_receipts"],1); self.assertAlmostEqual(r["accounting"]["open_cost_eur"],110.66)
        self.assertGreater(r["accounting"]["realized_net_pnl_eur"],0)
        self.assertFalse(r["accounting"]["cloud_trade_ack_complete"])
        self.assertEqual(self.sweep(stage2_policies=stage,partial_policies=partial,initial_budget_eur=1000)["new_receipts"],0)
        self.when+=timedelta(seconds=5); self.quotes["NIGHTEUR"]={"bid":B[5]*.95,"ask":B[5]*.951}
        r=self.sweep(stage2_policies=stage,partial_policies=partial,initial_budget_eur=1000)
        self.assertEqual(r["new_receipts"],1); self.assertEqual(r["open_positions_after"],1)
        self.assertAlmostEqual(r["accounting"]["open_cost_eur"],50.3)
        post, accepted, sent=self.lossy_post()
        args=dict(journal=self.j,series_id=SERIES,ack_file=self.ack,token="test-only-not-credential-00000000",post=post,
                  _released_cloud_sync_capability=sync._RELEASED_CLOUD_SYNC_NATIVE_OWNER)
        with self.assertRaises(sync.TransientCloudReceiptAckUnavailable): sync.sync_once(**args)
        self.assertEqual(self.sweep(stage2_policies=stage,partial_policies=partial,initial_budget_eur=1000)["new_receipts"],0)
        sync.sync_once(**args); self.assertEqual(sent[0],sent[1]); self.assertEqual(len(accepted),2)
        inv=pos.position_inventory(self.j,SERIES,self.ack); account=pos.financial_snapshot(inv,1000)
        self.assertTrue(account["cloud_trade_ack_complete"])
        self.assertAlmostEqual(account["available_cash_eur"],1000-account["total_buy_cost_eur"]+account["cash_released_eur"])
        self.assertAlmostEqual(account["total_buy_cost_eur"],account["open_cost_eur"]+account["cash_released_eur"]-account["realized_net_pnl_eur"])
        self.assertIsNone(pos.financial_snapshot(inv)["available_cash_eur"])
        self.assertEqual(account["positions"][B[0]]["remaining_qty"],0)

    def test_all_stops_precede_stage2_and_no_double_spending(self):
        # Two test-only simultaneous scouts; later position failure must block
        # the earlier optional buy, but not a subsequent valid stop.
        late=("test-night-late", "NIGHT/EUR", B[2], B[3], *B[4:])
        early=("test-algo-early", "ALGO/EUR", B[2], B[3], *A[4:])
        self.fill(early); self.fill(late); self.ack_all()
        self.when=journal.clock(B[3])+timedelta(minutes=5)
        policies={r[0]:dict(trigger_basis="FRESH_BID",candidate_id=r[0],max_effective_price_eur=r[6]*1.003,max_position_loss_eur=10) for r in (early,late)}
        self.quotes["ALGOEUR"]={"bid":early[6]*1.0001,"ask":early[6]*1.0002}
        self.quotes["NIGHTEUR"]=TimeoutError()
        r=self.sweep(stage2_policies=policies,initial_budget_eur=151)
        self.assertEqual(r["new_receipts"],0); self.assertFalse(r["position_checks_complete"])
        self.quotes["NIGHTEUR"]={"bid":late[6]*1.0001,"ask":late[6]*1.0002}
        self.assertEqual(self.sweep(stage2_policies=policies,initial_budget_eur=None)["new_receipts"],0)
        r=self.sweep(stage2_policies=policies,initial_budget_eur=151)
        self.assertEqual(r["new_receipts"],1); self.assertAlmostEqual(r["accounting"]["open_cost_eur"],150.9)
        self.assertIsNone(r["accounting"]["spendable_cash_eur"])
        self.ack_all(); self.assertEqual(self.sweep(stage2_policies=policies,initial_budget_eur=151)["new_receipts"],0)
        self.quotes["ALGOEUR"]={"bid":early[5]*.9,"ask":early[5]*.901}
        self.quotes["NIGHTEUR"]={"bid":late[5]*.9,"ask":late[5]*.901}
        self.when+=timedelta(seconds=5)
        r=self.sweep(stage2_policies=policies,initial_budget_eur=151)
        self.assertEqual(r["new_receipts"],2); self.assertEqual(r["open_positions_after"],0)
        self.assertIsNone(r["accounting"]["spendable_cash_eur"])
        self.ack_all(); r=self.sweep(stage2_policies=policies,initial_budget_eur=151)
        self.assertEqual(r["new_receipts"],0)
        self.assertAlmostEqual(r["accounting"]["spendable_cash_eur"],151+r["accounting"]["realized_net_pnl_eur"])

    def assembled_fixture(self,pair,at,bars=()):
        return {"kind":"KRAKEN_CLOSED_1M_PATH_CAPTURE_V1","source":"KRAKEN_SPOT_EUR_PUBLIC",
                "pair":pair,"no_future_backfill":True,"historical_late_backfill_excluded":True,
                "source_snapshots_with_conflicts":False,"max_original_snapshot_lag_minutes":15,
                "captured_at_utc":at,"closed_bars":list(bars)}

    def test_long_position_horizons_reuse_only_verified_memory_without_filling_gaps(self):
        from paper_evaluator.rule_based_paper_decision_v1 import horizon_observations
        start=self.when.replace(second=0,microsecond=0)-timedelta(minutes=4500)
        memo=None
        for i in range(0,4500,225):
            rows=[{"start_at_utc":(start+timedelta(minutes=j)).isoformat(),
                   "open":10+j*.001,"high":10+j*.001,"low":10+j*.001,"close":10+j*.001}
                  for j in range(i,i+225)]
            at=(start+timedelta(minutes=i+225)).isoformat()
            memo,path=pos.reuse_witnessed_position_horizons(memo,self.assembled_fixture(A[1],at,rows),pair=A[1])
        self.assertEqual(len(path["closed_bars"]),4321)
        self.assertIn("4320",horizon_observations(path["closed_bars"],interval=1))
        # Conflicting overlap must drop old long context, not synthesize history.
        changed={**rows[0],"open":9.,"high":9.,"low":9.,"close":9.}
        memo,path=pos.reuse_witnessed_position_horizons(memo,self.assembled_fixture(A[1],at,[changed,*rows[1:]]),pair=A[1])
        self.assertEqual(len(path["closed_bars"]),225)
        self.assertNotIn("1440",horizon_observations(path["closed_bars"],interval=1))

    def test_stage2_scarce_cash_prefers_stronger_review_without_changing_notional(self):
        from unittest.mock import patch
        early=("test-algo-early", "ALGO/EUR", B[2], B[3], *A[4:])
        late=("test-night-late", "NIGHT/EUR", B[2], B[3], *B[4:])
        self.fill(early); self.fill(late); self.ack_all()
        self.when=journal.clock(B[3])+timedelta(minutes=5)
        policies={r[0]:dict(trigger_basis="FRESH_BID",candidate_id=r[0],max_effective_price_eur=r[6]*1.003,max_position_loss_eur=10) for r in (early,late)}
        exits={r[0]:self.exit_policy(r) for r in (early,late)}
        self.quotes["ALGOEUR"]={"bid":early[6]*1.0001,"ask":early[6]*1.0002}
        self.quotes["NIGHTEUR"]={"bid":late[6]*1.0001,"ask":late[6]*1.0002}
        def review(p,*args,**kwargs):
            score=.8 if p["fill"]["candidate_id"]==late[0] else .1
            return {"status":"HOLD","evidence":{"combined_score":score,"regime":"RISING"}}
        with patch("paper_evaluator.v3_paper_minipc_closed_1m_capture_v1.assemble",side_effect=lambda **kw:self.assembled_fixture(kw["pair"],kw["observed_at_utc"])), patch.object(pos,"strategic_protection",side_effect=review):
            result=self.sweep(stage2_policies=policies,exit_policies=exits,initial_budget_eur=151)
        self.assertEqual(result["new_receipts"],1)
        inv=pos.position_inventory(self.j,SERIES,self.ack)
        self.assertIsNotNone(inv["positions"][late[0]]["stage2"])
        self.assertIsNone(inv["positions"][early[0]]["stage2"])
        self.assertAlmostEqual(result["accounting"]["open_cost_eur"],150.9)

    def test_capture_catalog_unknown_read_and_integrity_conflict_rechecked(self):
        from unittest.mock import patch
        from paper_evaluator import v3_paper_minipc_closed_1m_capture_v1 as capture
        class UnknownFixture(Exception):
            pass
        self.when = journal.clock(B[3]) + timedelta(minutes=5)
        self.witnessed_fixture(B, [B[4]] * 5)
        catalog = capture.OriginalCaptureCatalog(self.c)
        with patch.object(capture, "_snapshot_bytes", side_effect=UnknownFixture()):
            with self.assertRaises(UnknownFixture):
                catalog.build()
        with self.assertRaises((ValueError, capture.CaptureReadBudgetExceeded)):
            list(catalog.paths(self.when-timedelta(minutes=1), self.when, B[1]))
        catalog.build()
        paths = list(catalog.paths(self.when-timedelta(minutes=1), self.when, B[1]))
        self.assertEqual(len(paths), 1)
        original = paths[0].read_bytes()
        catalog.after_write(paths[0], {}, False)
        paths[0].write_bytes(b"corrupt")
        with self.assertRaises(ValueError):
            catalog.build()
        with self.assertRaises(ValueError):
            list(catalog.paths(self.when-timedelta(minutes=1), self.when, B[1]))
        paths[0].write_bytes(original)
        catalog.build()
        self.assertEqual(list(catalog.paths(self.when-timedelta(minutes=1), self.when, B[1])), paths)

    def test_owner_recent_catalog_does_not_read_58200_old_originals(self):
        from types import SimpleNamespace
        from unittest.mock import patch, Mock
        from paper_evaluator import v3_paper_minipc_closed_1m_capture_v1 as cap
        now = self.when = journal.clock(B[3]) + timedelta(minutes=5)
        self.witnessed_fixture(B, [B[4]] * 5)
        recent = next(self.c.glob("*.json"))
        class Entries:
            def __enter__(self):
                old = SimpleNamespace(name="old.json", stat=lambda **kw:SimpleNamespace(st_mtime=0))
                current = SimpleNamespace(name=recent.name,path=str(recent),stat=lambda **kw:SimpleNamespace(st_mtime=now.timestamp()))
                return iter([old]*58200+[current])
            def __exit__(self,*args): pass
        catalog = cap.OriginalCaptureCatalog(self.c)
        with patch.object(cap.os,"scandir",return_value=Entries()), patch.object(cap,"_snapshot_bytes",wraps=cap._snapshot_bytes) as read:
            catalog.build(recent_since=now-timedelta(hours=2))
            catalog.build(recent_since=now-timedelta(hours=2))
            self.assertEqual(read.call_count,1)
        self.assertEqual(len(list(catalog.paths(now-timedelta(hours=1),now,B[1]))),1)
        with self.assertRaises(cap.CaptureReadBudgetExceeded):
            list(catalog.paths(now-timedelta(hours=3),now,B[1]))
        with patch.object(pos,"_recent_capture_index",side_effect=pos.RecentCaptureCapacityExceeded("warming")):
            fresh = Mock(return_value={"status":"fresh"})
            self.assertEqual(pos.reuse_or_capture(pair=B[1],altname="NIGHTEUR",outdir=self.c,capture=fresh,clock_now=now.isoformat),{"status":"fresh"})
            fresh.assert_called_once()
        with patch.object(pos,"_recent_capture_index",side_effect=ValueError("corrupt")):
            with self.assertRaises(ValueError):
                pos.reuse_or_capture(pair=B[1],altname="NIGHTEUR",outdir=self.c,capture=fresh,clock_now=now.isoformat)

    def test_owner_expired_buy_followup_is_explicit_local_gap_without_public_io(self):
        from unittest.mock import patch, Mock
        from paper_evaluator import v3_paper_minipc_closed_1m_capture_v1 as cap
        from paper_evaluator import v3_paper_minipc_selective_tick_v1 as tick
        self.fill(A); self.ack_all()
        self.when = journal.clock(A[3])+timedelta(hours=74)
        candidate=pos.candidate_capture(self.c,SERIES,A[0],A[1],A[2])
        with patch.dict(cap._capture_catalogs, clear=True):
            catalog=cap.enable_original_capture_catalog(self.c)
            # An unfinished catalog is retryable, NOT proof of lost history.
            capture=Mock(side_effect=AssertionError("optional public request"))
            args=dict(candidate=candidate,series_id=SERIES,journal=self.j,capture_dir=self.c,
                clock_now=self.clock,capture=capture,_released_tick_capability=tick._RELEASED_TICK_AFTER_LIVE_CLOUD_LOCK)
            with self.assertRaises(cap.CaptureReadBudgetExceeded):
                tick.tick_once(**args)
            catalog.build(recent_since=self.when-timedelta(hours=12))
            result=tick.tick_once(**args)
            self.assertEqual(set(result["horizons"]),{"6h","24h","72h"})
            capture.assert_not_called()
        rows=tick.candidate_receipts(self.j,SERIES,A[0])
        finals=[r for r in rows if r["result"]=="CENSORED"]
        self.assertEqual(len(finals),3)
        self.assertTrue(all(r["data"]["censor_reason"]=="CENSORED_LOCAL_CATALOG_OUTSIDE_COVERAGE"
                            and r["data"]["position_net_pnl_eur"] is None for r in finals))
        self.assertIn(A[0],pos.position_inventory(self.j,SERIES,self.ack)["positions"])

    def test_adaptive_actual_buy_matures_after_optional_cutoff_and_preserves_receipts(self):
        from unittest.mock import patch, Mock
        from paper_evaluator import v3_paper_minipc_closed_1m_capture_v1 as cap
        from paper_evaluator import v3_paper_minipc_selective_tick_v1 as tick
        from paper_evaluator import v3_paper_minipc_followup_v1 as followup
        self.fill(A,allocation={"scout_eur":43.86}); self.ack_all()
        start=journal.clock(A[3]).replace(second=0,microsecond=0)+timedelta(minutes=1)
        for offset in range(10,361,10):
            self.when=start+timedelta(minutes=offset)
            self.witnessed_fixture(A,[A[4]*1.02]*10)
        self.when=start+timedelta(hours=8)
        candidate=pos.candidate_capture(self.c,SERIES,A[0],A[1],A[2])
        immutable={p.name:p.read_bytes() for p in self.j.glob("*.json")}
        with patch.dict(cap._capture_catalogs, clear=True):
            catalog=cap.enable_original_capture_catalog(self.c)
            catalog.build(recent_since=self.when-timedelta(hours=12))
            capture=Mock(return_value={"status":"CLOSED_KRAKEN_1M_SNAPSHOT_SAVED","count":1})
            args=dict(candidate=candidate,series_id=SERIES,journal=self.j,capture_dir=self.c,
                clock_now=self.clock,capture=capture,_released_tick_capability=tick._RELEASED_TICK_AFTER_LIVE_CLOUD_LOCK)
            result=tick.tick_once(**args)
            self.assertEqual(result["horizons"]["6h"],"IMMUTABLE_NEW_RECEIPT")
            # Future horizons may capture once; matured history itself uses existing bytes.
            capture.assert_called_once()
            rows=tick.candidate_receipts(self.j,SERIES,A[0])
            final=next(r for r in rows if r["phase"]=="FOLLOWUP_6H" and r["result"]=="MATURE_COMPLETE")
            self.assertEqual(final["data"]["estimate_scout_eur"],43.86)
            self.assertEqual(final["data"]["estimate_stage2_eur"],0.)
            self.assertEqual(final["data"]["economic_estimate_kind"],"ADAPTIVE_SCOUT_ONLY_NOT_ACTUAL_POSITION_PNL")
            self.assertEqual(immutable,{name:(self.j/name).read_bytes() for name in immutable})
            # A missing future path is incomplete, not zero profit, and can still be journaled.
            gap_time=(start+timedelta(hours=25,minutes=1)).isoformat()
            gap=followup._record_horizon_from_rows(journal=self.j,series_id=SERIES,candidate_id=A[0],
                captured_1m=self.assembled_fixture(A[1],gap_time),horizon_hours=24,rows=rows)
            self.assertEqual(gap["status"],"IMMUTABLE_NEW_RECEIPT")
            self.assertIsNone(gap["net_estimate_eur"])
            # Existing offline report reconstructs the same result from the
            # verified archive price index; it cannot modify any receipt.
            import runpy
            hook=runpy.run_path(str(Path(__file__).resolve().parents[1]/"tools/r7_strategy/R7-Paper-Nachbetrachtung.py"))
            adapter=hook["components"]("R7-Paper-Beobachtung.py")
            index={}
            for path in self.c.glob("*.json"):
                snap=cap._snapshot_bytes(path)
                if snap.get("kind")!="KRAKEN_CLOSED_1M_PATH_SNAPSHOT_V1":
                    continue
                for bar in snap["closed_bars"]:
                    index[journal.clock(bar["start_at_utc"])]=(journal.clock(snap["captured_at_utc"]),bar)
            checkpoint={p.name:p.read_bytes() for p in self.j.glob("*.json")}
            estimated=hook["actual_fill_horizon_estimates"](adapter,
                [(pos.event_id(r),r) for r in rows],set(p.stem for p in self.j.glob("*.json")),
                {A[1]:index},{},journal.clock(gap_time))
            self.assertEqual(estimated["6"]["status"],"MATURE_ESTIMATED_PAPER_NET_NOT_VERIFIED_FILL")
            self.assertEqual(estimated["6"]["net_pnl_eur"],final["data"]["position_net_pnl_eur"])
            self.assertIsNone(estimated["24"]["net_pnl_eur"])
            self.assertNotIn("72",estimated)
            self.assertEqual(checkpoint,{p.name:p.read_bytes() for p in self.j.glob("*.json")})
            final_data=final["data"].copy(); final_data["not_a_telemetry_field"]=True
            with self.assertRaisesRegex(ValueError,"non-secret telemetry"):
                journal.make_receipt(series_id=SERIES,revision=REV,candidate_id=A[0],pair=A[1],
                    event_time_utc=A[2],known_at_utc=self.clock(),phase="FOLLOWUP_6H",result="MATURE_COMPLETE",
                    data=final_data,event_key="FINAL6H")

    def test_cached_archive_verification_binds_member_checksums_not_only_names(self):
        import runpy
        hook=runpy.run_path(str(Path(__file__).resolve().parents[1]/"tools/r7_strategy/R7-Paper-Nachbetrachtung.py"))
        archive=self.c.parent/"archive"; archive.mkdir()
        self.fill(A); self.ack_all()
        manifest=hook["archive_original_inventory"](self.j,self.ack,self.c,archive)
        self.assertTrue(list(hook["verified_original_inventory"](manifest)))
        wrong=json.loads(manifest.read_bytes())
        part=next(part for part in wrong["parts"] if part["files"])
        name=next(iter(part["files"]))
        part["files"][name]="0"*64
        raw=json.dumps(wrong,sort_keys=True).encode()
        contradictory=archive/("R7-Originalbestand-"+hashlib.sha256(raw).hexdigest()+".json")
        contradictory.write_bytes(raw)
        with self.assertRaisesRegex(ValueError,"partition inventory mismatch"):
            list(hook["verified_original_inventory"](contradictory))
        self.assertTrue(list(hook["verified_original_inventory"](manifest)))

    def test_owner_optional_archive_retirement_preserves_original_and_ack(self):
        import contextlib, os, runpy
        from datetime import datetime, timezone
        from unittest.mock import patch
        hook = runpy.run_path(str(Path(__file__).resolve().parents[1]/"tools/r7_strategy/R7-Paper-Nachbetrachtung.py"))
        archive = self.c.parent/"mistral"; archive.mkdir()
        now = datetime.now(timezone.utc)
        raw = json.dumps({"kind":"KRAKEN_CLOSED_1M_PATH_SNAPSHOT_V1", "captured_at_utc":(now-timedelta(days=2)).isoformat()}).encode()
        digest = hashlib.sha256(raw).hexdigest(); original = self.c/(digest+".json"); original.write_bytes(raw)
        old = (now-timedelta(days=2)).timestamp(); os.utime(original,(old,old))
        ack = self.a/"cloud.json"; ack.write_text(json.dumps({"schema":"test","series_id":SERIES,"revision":REV,"acked":[]}))
        before=ack.read_bytes()
        lock=self.j/".v3-existing-owner-cycle.lock";lock.write_bytes(b"\0")
        recent = {self.c / f"recent-{i}.json" for i in range(64)}
        for path in recent: path.write_bytes(b"not selected")
        read_bytes, stat = Path.read_bytes, Path.stat
        def read_original(path):
            if path==lock: raise PermissionError("native exclusive lock is not original data")
            if path in recent: self.fail("recent capture content read")
            return read_bytes(path)
        def stat_original(path, *args, **kwargs):
            if path in recent: self.fail("redundant individual capture metadata query")
            return stat(path, *args, **kwargs)
        with patch.object(pos,"prepare_original_inventory_archive"), patch.object(Path,"read_bytes",read_original), patch.object(Path,"stat",stat_original):
            result=hook["_retire_optional_captures"](pos,self.j,ack,self.c,archive,now=now,retention_hours=12,retirement_guard=contextlib.nullcontext)
        self.assertEqual(result["retired_files"],1)
        self.assertTrue(all(path.is_file() for path in recent))
        self.assertFalse(original.exists()); self.assertEqual(before,ack.read_bytes())
        recovered=dict(hook["verified_original_inventory"](archive))
        self.assertEqual(recovered["capture_dir/"+digest+".json"],raw)
        # Unchanged archives are not reopened to build their metadata index.
        scope=hook["_verified_archive_index"].__globals__
        with patch.dict(scope,{"verified_original_inventory":lambda path: self.fail("unchanged archive reread")}):
            _,index,_=hook["_verified_archive_index"](archive,json.loads(before))
        self.assertEqual(index["capture_dir/"+digest+".json"][0],digest)

    def test_full_archive_replay_reads_verified_quote_and_candles_without_touching_originals(self):
        import runpy
        from collections import defaultdict
        here=Path(__file__).resolve().parents[1]/"tools/r7_strategy"
        aftercare=runpy.run_path(str(here/"R7-Paper-Nachbetrachtung.py"))
        replay=runpy.run_path(str(here/"R7-Paper-Wirtschaftsreplay.py"))
        self.fill(A); self.ack_all()
        self.witnessed_fixture(A,[A[4]*k for k in (1.01,1.02,1.03,1.04)])
        pos.quote_capture_observer(self.c)({"kind":"R7_ACCEPTED_SWEEP_QUOTE_V1",
            "series_id":SERIES,"candidate_id":A[0],"pair":A[1],"at_utc":self.clock(),
            "observed_at_utc":self.clock(),"bid":A[4],"ask":A[4]*1.001})
        archive=self.j.parent/"full-archive";archive.mkdir()
        aftercare["archive_original_inventory"](self.j,self.ack,self.c,archive)
        before={x.name:hashlib.sha256(x.read_bytes()).hexdigest() for x in archive.iterdir()}
        grouped,bars,tapes,acked=defaultdict(list),defaultdict(dict),{},set()
        report,conflicts=replay["augment_original_archives"](pos,[archive,archive],grouped,bars,acked,tapes,series_id=SERIES)
        self.assertIn(A[0],grouped)
        self.assertEqual(len(tapes[A[0]]),1)
        self.assertEqual(len(bars[A[1]]),4)
        self.assertFalse(any(conflicts.values()))
        self.assertEqual(before,{x.name:hashlib.sha256(x.read_bytes()).hexdigest() for x in archive.iterdir()})

    def test_strategy_supplement_verifies_raw_receipts_and_witness_clocks(self):
        import runpy
        import zipfile
        replay=runpy.run_path(str(Path(__file__).resolve().parents[1]/"tools/r7_strategy/R7-Paper-Wirtschaftsreplay.py"))
        self.fill(A); self.ack_all()

        def envelope(name, raw, **extra):
            return {"name":name, "raw_utf8":raw.decode(),
                    "sha256":hashlib.sha256(raw).hexdigest(), **extra}

        receipts=[envelope(p.name,p.read_bytes(),acked=True,disputed=False)
                  for p in self.j.glob("*.json")]
        raw=json.dumps({"kind":"R7_ACCEPTED_SWEEP_QUOTE_V1","series_id":SERIES,
            "candidate_id":A[0],"pair":A[1],"at_utc":self.clock(),
            "observed_at_utc":self.clock(),"bid":A[4],"ask":A[4]*1.001}).encode()
        quote=envelope(hashlib.sha256(raw).hexdigest()+".quote",raw)
        minute=self.when.replace(second=0,microsecond=0)-timedelta(minutes=3)
        at=int(minute.timestamp())
        bar={"pair":A[1],"start_utc":at,"ohlc":[A[4]]*4,
             "first_known_observed_sha256":[at+61,at+60,"b"*64],
             "prospective_15m_known_observed_sha256":[at+61,at+60,"b"*64]}
        late={**bar,"start_utc":at+60,
              "first_known_observed_sha256":[at+1200,at+1200,"a"*64],
              "prospective_15m_known_observed_sha256":None}
        manifest={"kind":"R7_STRATEGY_ORIGINAL_SUPPLEMENT_V1","source_commit":REPO,
            "series_id":SERIES,"cutoff_utc":(self.when+timedelta(minutes=30)).isoformat(),
            "completion":"ORIGINAL_READ_COMPLETE_FOR_LOCATED_SOURCES",
            "production_writes":False,"writer_control_actions":False,"errors":{},
            "ack_without_read_receipt":0,"disputed_receipts":[],"quote_conflicts":0,
            "candle_conflicts":0,"acked_ids":len(receipts),"fill_count":1,
            "counts":{"capture_dir.quote":1}}
        path=self.j.parent/"supplement.zip"

        def write(q=quote, candles=(bar,late)):
            with zipfile.ZipFile(path,"w") as archive:
                archive.writestr("Auswertungsnachweis.json",json.dumps(manifest))
                archive.writestr("verified-ack-union.json",json.dumps([r["name"][:-5] for r in receipts]))
                for name,rows in (("original-journal.jsonl",receipts),
                                  ("original-bid-ask.jsonl",[q]),
                                  ("original-closed-1m-deduplicated.jsonl",candles),
                                  ("conflicting-1m.jsonl",[])):
                    archive.writestr(name,"".join(json.dumps(r)+"\n" for r in rows))

        def load():
            return replay["read_original_supplement"](pos,path,{"source_commit":REPO})

        write()
        before=path.read_bytes()
        grouped,bars,acked,tapes,conflicts,coverage=load()
        self.assertIn(A[0],grouped)
        self.assertEqual(len(acked),len(receipts))
        self.assertEqual(len(tapes[A[0]]),1)
        self.assertEqual(list(bars[A[1]]),[minute])
        self.assertFalse(conflicts)
        self.assertEqual(coverage["projected_minute_bars"],2)
        self.assertEqual(coverage["prospective_minute_bars"],1)
        self.assertEqual(before,path.read_bytes())
        write(q={**quote,"raw_utf8":quote["raw_utf8"]+" "})
        with self.assertRaisesRegex(ValueError,"digest mismatch"):
            load()
        write(candles=(bar,{**late,"prospective_15m_known_observed_sha256":late["first_known_observed_sha256"]}))
        with self.assertRaisesRegex(ValueError,"Late or inconsistent"):
            load()

    def test_existing_quote_capture_preserves_actual_protection_clock_and_policy(self):
        self.fill(A);self.ack_all()
        self.when=journal.clock(A[3])+timedelta(seconds=30)
        quotes=[]
        self.quotes["ALGOEUR"]={"bid":A[4],"ask":A[4]*1.001}
        result=self.sweep(initial_budget_eur=800,exit_policies={A[0]:self.exit_policy(A)},
                          quote_observer=quotes.append)
        self.assertTrue(result["position_checks_complete"])
        self.assertEqual(result["new_receipts"],0)
        trace=quotes[0]["comparison_input"]
        self.assertEqual(trace["status"],"CAPTURED")
        self.assertEqual(trace["hard_stop_at_utc"],quotes[0]["at_utc"])
        self.assertEqual(trace["strategy_mode"],"WARMUP")
        self.assertEqual(trace["exit_policy"],self.exit_policy(A))
        self.assertLess(len(json.dumps(quotes[0]).encode()),4096)

    def test_controlled_stage2_and_portfolio_paths_are_offline_and_budgeted(self):
        import runpy
        root=Path(__file__).resolve().parents[1]/"tools/r7_strategy"
        replay=runpy.run_path(str(root/"R7-Paper-Wirtschaftsreplay.py"))
        api=runpy.run_path(str(root/"R7-Originaldaten-Vergleich-v2.py"))
        start=journal.clock(A[3]); cid=A[0]; pair=A[1]
        decision={"decision":"BUY_SCOUT","execution_ask_eur":100.,"stop_eur":97.0,
                  "stage2_trigger_eur":100.3,"stage2_ttl_minutes":30,"total_round_trip_cost_pct":1.6}
        row={"series_id":SERIES,"revision":REV,"candidate_id":cid,"pair":pair,
             "event_time_utc":A[2],"event_key":"FRESHRECHECK","known_at_utc":start.isoformat()}
        plan={"record":row,"witness":{"fresh_ticker":{"observed_at_utc":start.isoformat()},
                                     "pair_metadata":{"costmin":.45,"ordermin":.001}},
              "ADAPTIVE":decision}
        comparison={"kind":"R7_MARKET_ONLY_COMPARISON_INPUT_V1","status":"CAPTURED",
                    "economic_context":{},"exit_policy":None,
                    "stage2_policy_template":{"max_price_over_trigger_pct":2.,"max_position_loss_eur":10.},
                    "pending_trade_acks":0}
        tape=[{"at_utc":(start+timedelta(seconds=t)).isoformat(),
               "observed_at_utc":(start+timedelta(seconds=t)).isoformat(),
               "pair":pair,"bid":bid,"ask":bid+.1,"comparison_input":comparison}
              for t,bid in ((30,100.4),(60,96.9))]
        path=lambda **kw:replay["controlled_case_path"](pos,api,plan,cid,[],{},tape,timedelta(minutes=2),arm="ADAPTIVE",**kw)
        with_stage=path()
        no_stage=path(allow_stage2=False)
        self.assertEqual(with_stage["status"],"COMPLETE_TERMINAL",with_stage)
        self.assertEqual(with_stage["stage2_count"],1)
        self.assertEqual(no_stage["stage2_count"],0)
        self.assertEqual(no_stage["status"],"COMPLETE_TERMINAL")
        self.assertLess(with_stage["net_eur"],no_stage["net_eur"])
        reduced=path(risk_distance=.02)
        self.assertEqual(reduced["status"],"COMPLETE_TERMINAL",reduced)
        self.assertLess(reduced["events"][0]["cost_delta"],with_stage["events"][0]["cost_delta"])
        # A portfolio that can pay only the scout must use the fully re-run
        # no-Stage2 branch, not the original Stage2 path with a scaled PnL.
        report=replay["controlled_portfolio_schedule"]({cid:with_stage},60.,no_stage2_paths={cid:no_stage})
        self.assertEqual(report["status"],"CAPITAL_SCHEDULE_FEASIBLE")
        self.assertEqual(report["stage2_declined_for_cash"],1)
        self.assertAlmostEqual(report["realized_net_eur"],no_stage["net_eur"])
        self.assertEqual(list(self.j.iterdir()),[])
        # Lost native context is not silently treated as a hold.
        tape[0].pop("comparison_input")
        self.assertEqual(path()["status"],"ORIGINAL_STRATEGIC_INPUT_MISSING")

    def test_unknown_quote_failure_isolated_from_other_hard_stop(self):
        class UnknownFixture(Exception):
            pass
        self.fill(A); self.fill(B); self.ack_all()
        self.when = journal.clock(B[3]) + timedelta(minutes=5)
        self.quotes["ALGOEUR"] = UnknownFixture()
        self.quotes["NIGHTEUR"] = {"bid": B[5]*.9, "ask": B[5]*.901}
        blocked = self.sweep(initial_budget_eur=800)
        self.assertFalse(blocked["position_checks_complete"])
        self.assertFalse(blocked["new_intake_allowed_before_recheck"])
        self.assertEqual(blocked["new_receipts"], 1)
        self.assertEqual(blocked["open_positions_after"], 1)
        self.ack_all()
        self.quotes["ALGOEUR"] = {"bid": A[5]*.9, "ask": A[5]*.901}
        recovered = self.sweep(initial_budget_eur=800)
        self.assertEqual(recovered["open_positions_after"], 0)
        self.assertEqual(recovered["new_receipts"], 1)
        self.ack_all()
        self.assertEqual(self.sweep(initial_budget_eur=800)["new_receipts"], 0)

    def test_ack_unknown_outcome_and_local_persistence_reconcile_exact_bytes(self):
        from unittest.mock import patch
        class UnknownFixture(Exception):
            pass
        self.fill(A)
        accepted, attempts = {}, []
        def uncertain_post(url, token, body):
            attempts.append(body)
            for record in body["receipts"]:
                eid, digest = record["event_id"], record["sha256"]
                self.assertEqual(accepted.setdefault(eid, digest), digest)
            if len(attempts) == 1:
                raise UnknownFixture()
            return {"ok": True, "series_id": SERIES, "accepted_receipts": len(body["receipts"])}
        args = dict(journal=self.j, series_id=SERIES, ack_file=self.ack,
                    token="x"*24, post=uncertain_post,
                    _released_cloud_sync_capability=sync._RELEASED_CLOUD_SYNC_NATIVE_OWNER)
        with self.assertRaises(sync.TransientCloudReceiptAckUnavailable):
            sync.sync_once(**args)
        self.assertFalse(self.ack.exists())
        with patch.object(sync, "_replace_json", side_effect=UnknownFixture()):
            with self.assertRaises(sync.TransientCloudReceiptAckUnavailable):
                sync.sync_once(**args)
        self.assertFalse(self.ack.exists())
        result = sync.sync_once(**args)
        self.assertEqual(result["status"], "V3_RECEIPTS_CLOUD_ACK_VERIFIED")
        self.assertEqual(attempts[0], attempts[1])
        self.assertEqual(attempts[1], attempts[2])
        self.assertEqual(set(json.loads(self.ack.read_text())["acked"]), set(accepted))
        self.assertEqual(sync.sync_once(**args)["count"], 0)

    def exit_policy(self, rec):
        # Explicit TEST ONLY policy; never an economic selection or release.
        return dict(candidate_id=rec[0],break_even_r=1,atr_period=3,momentum_period=3,momentum_band_atr=.5,
                    atr_multiples={"RISING":3,"RANGE":2,"FALLING":1},time_review_minutes=20,
                    partial_r=1,partial_fraction=.4,min_partial_eur=10)

    def witnessed_fixture(self, rec, closes):
        self.when=self.when.replace(second=0,microsecond=0)
        rows=[]
        for i,c in enumerate(closes):
            at=self.when-timedelta(minutes=len(closes)-i)
            rows.append(dict(start_at_utc=at.isoformat(),open=c,close=c,high=c*1.001,low=c*.999))
        report=dict(kind="KRAKEN_CLOSED_1M_PATH_SNAPSHOT_V1",source="KRAKEN_SPOT_EUR_PUBLIC",pair=rec[1],altname=rec[1].replace("/",""),
                    observed_at_utc=self.clock(),captured_at_utc=self.clock(),closed_bars=rows,orders=False,real_money_actions=False)
        raw=(json.dumps(report,sort_keys=True,separators=(",",":"))+"\n").encode()
        (self.c/(hashlib.sha256(raw).hexdigest()+".json")).write_bytes(raw)

    def test_adaptive_stage2_during_warmup_and_protection(self):
        from paper_evaluator.rule_based_paper_decision_v1 import adaptive_scout_allocation
        rec=("adaptive-scout","ALGO/EUR",A[2],A[3],100.,97.,100.4,1.46)
        allocation=adaptive_scout_allocation(context={"economic_history":{"pair":rec[1],
            "trade_ack_complete":True,"spendable_cash_eur":100.,"budget_eur":800.}},
            pair=rec[1],ask=100.,stop=97.,net_rr=2.5,
            evidence={"qualitative_thesis":{"source_impulse":.5}},
            metadata={"ordermin":.01,"costmin":1.})
        self.fill(rec,allocation=allocation); self.ack_all()
        before=pos.position_inventory(self.j,SERIES,self.ack)
        self.assertFalse(before["conflicts"])
        self.when=journal.clock(rec[3])+timedelta(minutes=1)
        self.quotes["ALGOEUR"]={"bid":100.5,"ask":100.6}
        policy={rec[0]:dict(trigger_basis="FRESH_BID",candidate_id=rec[0],
                   max_effective_price_eur=101.2,max_position_loss_eur=10.)}
        result=self.sweep(exit_policies={rec[0]:self.exit_policy(rec)},stage2_policies=policy,
                          initial_budget_eur=800.)
        self.assertEqual(result["new_receipts"],1)
        after=pos.position_inventory(self.j,SERIES,self.ack)
        self.assertFalse(after["conflicts"])
        add=next(r for r in after["by"][rec[0]] if r["phase"]=="PAPER_STAGE2")
        self.assertGreater(add["data"]["paper_stage2_qty"],0.)
        notional=add["data"]["paper_stage2_qty"]*add["data"]["paper_stage2_fill_eur"]
        self.assertGreaterEqual(notional,40.)
        self.assertLessEqual(notional+allocation["scout_eur"],240.)
        self.assertEqual(after["positions"][rec[0]]["stop"],97.)
        self.assertEqual(self.sweep(stage2_policies=policy,initial_budget_eur=800.)["new_receipts"],0)
        self.ack_all(); self.when+=timedelta(seconds=5)
        self.quotes["ALGOEUR"]={"bid":96.,"ask":96.1}
        self.assertEqual(self.sweep(initial_budget_eur=800.)["open_positions_after"],0)

    def test_existing_structural_stop_below_cost_reconstructs_and_protects(self):
        from unittest.mock import patch
        self.fill(A); self.ack_all()
        before=pos.position_inventory(self.j,SERIES,self.ack)
        original=before["positions"][A[0]]
        support=A[4]*.998
        self.assertGreater(support,original["stop"])
        self.assertLess(support*original["qty"]*(1-pos.SLIPPAGE)*(1-pos.FEE),original["cost"])
        self.witnessed_fixture(A,[A[4]*k for k in (1.12,1.13,1.14,1.15)])
        self.quotes["ALGOEUR"]={"bid":A[4]*1.151,"ask":A[4]*1.152}
        from paper_evaluator import rule_based_paper_decision_v1 as rules
        horizon={"support_eur":support,"resistance_eur":A[4]*1.2}
        with patch.object(rules,"position_horizon_context",return_value=({"1440":horizon},{},{})), \
             patch.object(rules,"economic_trend",return_value=(.8,{"1440":.8})):
            report=self.sweep(exit_policies={A[0]:self.exit_policy(A)})
        self.assertEqual(report["new_receipts"],1)
        self.ack_all()
        inv=pos.position_inventory(self.j,SERIES,self.ack,checkpoint=lambda:None)
        self.assertFalse(inv["conflicts"])
        self.assertEqual(inv["positions"][A[0]]["stop"],support)
        self.assertFalse(inv["pending_trade_event_ids"])
        stop=next(row for row in inv["by"][A[0]] if row["phase"]=="PAPER_STOP_UPDATE")
        self.assertTrue(stop["data"]["market_phase_evidence"]["broader_trend_intact"])
        for evidence in ({}, {**stop["data"]["market_phase_evidence"],"broader_trend_intact":False},
                         {**stop["data"]["market_phase_evidence"],"relevant_support_eur":support*.99}):
            self.assertFalse(pos._witnessed_structural_stop({"market_phase_evidence":evidence},support))
        self.when+=timedelta(seconds=5)
        self.quotes["ALGOEUR"]={"bid":support*.99,"ask":support}
        self.assertEqual(self.sweep()["open_positions_after"],0)
        self.ack_all()
        final=pos.position_inventory(self.j,SERIES,self.ack,checkpoint=lambda:None)
        self.assertFalse(final["conflicts"])
        self.assertIn(A[0],final["closed"])

    def test_below_cost_stop_without_structural_evidence_remains_conflict(self):
        self.fill(A); self.ack_all()
        state=pos.position_inventory(self.j,SERIES,self.ack)["positions"][A[0]]
        self.emit(A,"PAPER_STOP_UPDATE","PASS","STOP_000001",{
            "previous_stop_eur":state["stop"],"validated_stop_eur":A[4]*.998,
            "bid_eur":A[4]*1.05,"ask_eur":A[4]*1.051,
            "position_remaining_qty":state["qty"],"position_cost_eur":state["cost"],
            "protection_basis_id":state["basis_id"],"protection_sequence":1,
            "exit_policy_sha256":"a"*64,"market_phase_evidence":{},
            "input_known_at_utc":self.clock()},self.clock())
        self.ack_all()
        self.assertIn(A[0],pos.position_inventory(self.j,SERIES,self.ack)["conflicts"])

    def test_persistent_profit_stop_restart_and_gap(self):
        self.fill(A,final=True); self.fill(B); self.ack_all()
        p={A[0]:self.exit_policy(A)}; self.witnessed_fixture(A,[A[4]*k for k in (1.12,1.13,1.14,1.15)])
        self.quotes["ALGOEUR"]={"bid":A[4]*1.151,"ask":A[4]*1.152}; self.quotes["NIGHTEUR"]=TimeoutError()
        r=self.sweep(exit_policies=p); self.assertEqual(r["new_receipts"],1); self.assertFalse(r["new_intake_allowed_before_recheck"])
        inv=pos.position_inventory(self.j,SERIES,self.ack); st=inv["positions"][A[0]]["stop"]
        self.assertGreater(st,A[4]); self.assertEqual(inv["positions"][A[0]]["protection_sequence"],1)
        self.when+=timedelta(seconds=5); self.quotes["ALGOEUR"]={"bid":st*.98,"ask":st*.981}
        r=self.sweep(); self.assertEqual(r["new_receipts"],1); self.assertEqual(r["open_positions_after"],1)
        self.assertEqual(self.sweep()["new_receipts"],0)
        inv=pos.position_inventory(self.j,SERIES,self.ack); e=next(r for r in inv["by"][A[0]] if r["phase"]=="PAPER_EXIT")
        self.assertEqual(e["data"]["paper_exit_reason"],"NET_GAIN_PROTECTION"); self.assertLess(e["data"]["paper_exit_bid_eur"],st)
        self.assertEqual(inv["accounting"][A[0]]["remaining_qty"],0); self.assertEqual(len(inv["pending_trade_event_ids"]),2)
        post,accepted,sent=self.lossy_post()
        args=dict(journal=self.j,series_id=SERIES,ack_file=self.ack,token="test-only-not-credential-00000000",post=post,
                  _released_cloud_sync_capability=sync._RELEASED_CLOUD_SYNC_NATIVE_OWNER)
        with self.assertRaises(sync.TransientCloudReceiptAckUnavailable): sync.sync_once(**args)
        self.assertEqual(self.sweep()["new_receipts"],0)
        sync.sync_once(**args); self.assertEqual(sent[0],sent[1]); self.assertEqual(len(accepted),2)
        self.assertTrue(pos.financial_snapshot(pos.position_inventory(self.j,SERIES,self.ack),800)["cloud_trade_ack_complete"])

    def test_missing_strategy_bars_do_not_disable_stop_or_capture(self):
        self.fill(A); self.ack_all(); p={A[0]:self.exit_policy(A)}; calls=[]
        def capture(**kw): calls.append(kw["pair"]); raise RuntimeError("fixture no network")
        r=pos.run_position_sweep(series_id=SERIES,journal=self.j,capture_dir=self.c,ack_file=self.ack,clock_now=self.clock,
            ticker=self.ticker,capture=capture,authorize_candidate=lambda c:{"can_tick":True},_capability=pos._LOCKED_SWEEP_CAPABILITY,exit_policies=p)
        self.assertTrue(r["position_checks_complete"]); self.assertFalse(r["strategy_checks_complete"])
        self.assertTrue(r["new_intake_allowed_before_recheck"]); self.assertEqual(calls,["ALGO/EUR"])
        self.assertEqual(r["strategy_optional_pending_count"], 1)
        self.quotes["ALGOEUR"]={"bid":A[5]*.99,"ask":A[5]}; self.assertEqual(self.sweep(exit_policies=p)["open_positions_after"],0)

    def test_optional_warmup_and_trade_ack_are_independent_intake_gates(self):
        self.fill(A); self.ack_all()
        opts=dict(exit_policies={A[0]:self.exit_policy(A)}, require_shared_paper_budget=True,
                  shared_budget_projection=self.budget_projection(800))
        r=self.sweep(**opts)
        self.assertTrue(r["position_checks_complete"])
        self.assertTrue(r["new_intake_allowed_before_recheck"])
        self.assertFalse(r["strategy_checks_complete"])
        self.quotes["ALGOEUR"]={"bid":A[5]*.99,"ask":A[5]}
        r=self.sweep(**opts)
        self.assertFalse(r["new_intake_allowed_before_recheck"])
        self.assertTrue(r["new_intake_requires_ack_recheck"])
        self.assertEqual(r["intake_block_reason"],"POSITION_TRADE_ACK_PENDING")
        self.ack_all()
        self.assertTrue(self.sweep(**opts)["new_intake_allowed_before_recheck"])
        opts["shared_budget_projection"]=None
        r=self.sweep(**opts)
        self.assertFalse(r["new_intake_allowed_before_recheck"])
        self.assertFalse(r["new_intake_requires_ack_recheck"])
        self.assertEqual(r["intake_block_reason"],"POSITION_BUDGET_UNVERIFIED")

    def test_trade_receipts_precede_research_backlog_in_locked_ack(self):
        self.fill(A)
        # Existing ACK protocol is still bounded to 30 and content-hash checked.
        for i in range(40):
            self.emit(A,"FOLLOWUP_6H","PENDING",f"FIXTURE_{i}",{})
        envelopes=sync.batch(self.j,SERIES,set(),limit=3,prioritize_trade=True)
        self.assertEqual(len(envelopes),3)
        self.assertEqual(json.loads(envelopes[0]["canonical_json"])["phase"],"PAPER_FILL")
        self.assertEqual(envelopes,sync.batch(self.j,SERIES,set(),limit=3,prioritize_trade=True))
        self.assertTrue(all(hashlib.sha256(r["canonical_json"].encode()).hexdigest()==r["sha256"]
                            for r in envelopes))

    def test_native_warm_catalog_supports_long_held_positions_across_pairs(self):
        import os
        from unittest.mock import patch
        from paper_evaluator import v3_paper_minipc_closed_1m_capture_v1 as capture
        from paper_evaluator import v3_paper_minipc_native_launcher_v1 as launcher
        third = ("test-third", "ETH/EUR", *B[2:])
        records = [A, ("test-algo-second", *A[1:]), B,
                   ("test-night-second", *B[1:]), third]
        for record in records:
            self.fill(record)
        self.ack_all()
        now = self.when.replace(second=0, microsecond=0)
        # 250 continuous minutes, witnessed prospectively in five-minute
        # captures (not retrospectively downloaded today's history).
        for record in (A, B, third):
            for i in range(50):
                self.when = now - timedelta(minutes=245-5*i)
                closes = [record[4]*(1.12 + (5*i+j)*.00012) for j in range(5)]
                before = set(self.c.glob("*.json"))
                self.witnessed_fixture(record, closes)
                new = set(self.c.glob("*.json")) - before
                self.assertEqual(len(new), 1)
                path = new.pop()
                os.utime(path, (self.when.timestamp(), self.when.timestamp()))
            self.quotes[record[1].replace("/", "")] = {
                "bid": record[4]*1.151, "ask": record[4]*1.152}
        self.when = now
        with patch.object(launcher, "_originalhost_wall_clock_utc", return_value=now), \
             patch.object(launcher, "_background_windows_priority"), \
             patch.object(launcher, "_paper_economics_mistral", side_effect=OSError()):
            launcher._paper_economics_aftercare(sources={}, spec={"series_id": SERIES},
                params={"capture_dir": self.c}, run_retention=False, run_economics=True)
        self.addCleanup(capture._capture_catalogs.pop, self.c.resolve(), None)
        catalog = capture.original_capture_catalog(self.c)
        self.assertIsNotNone(catalog)
        path = capture.assemble(snapshots=self.c, pair=A[1],
            entry_at_utc=(now-timedelta(minutes=248)).isoformat(),
            observed_at_utc=now.isoformat())
        self.assertEqual(len(path["closed_bars"]), 248)
        with patch.object(capture, "assemble", wraps=capture.assemble) as reads:
            result = self.sweep(exit_policies={r[0]: self.exit_policy(r) for r in records})
        self.assertTrue(result["position_checks_complete"])
        self.assertTrue(result["strategy_checks_complete"], result["positions"])
        self.assertEqual(result["strategy_optional_pending_count"], 0)
        self.assertEqual(reads.call_count, 3)
        self.assertEqual([row["strategy_status"] for row in result["positions"]], ["TIGHTEN"]*5)
        self.assertFalse(pos.position_inventory(self.j, SERIES, self.ack)["conflicts"])
        with self.assertRaises(capture.CaptureReadBudgetExceeded):
            list(catalog.paths(now-timedelta(hours=13), now, A[1]))

    def test_equal_pair_windows_reuse_authenticated_bars_within_sweep(self):
        from unittest.mock import patch
        from paper_evaluator import v3_paper_minipc_closed_1m_capture_v1 as capture
        other=("test-algo-second",*A[1:])
        self.fill(A); self.fill(other); self.ack_all()
        self.witnessed_fixture(A,[A[4]*k for k in (1.12,1.13,1.14,1.15)])
        self.quotes["ALGOEUR"]={"bid":A[4]*1.151,"ask":A[4]*1.152}
        # A second identical source scan would spend 12s and violate the
        # unchanged 10s strategy budget. Keep the same authenticated minute
        # window and original decision times, rather than extending the budget.
        elapsed = [0.0]
        assemble = capture.assemble
        def slow_assemble(**kw):
            elapsed[0] += 6.0
            return assemble(**kw)
        with patch.object(capture,"assemble",side_effect=slow_assemble) as read:
            r=self.sweep(exit_policies={A[0]:self.exit_policy(A),other[0]:self.exit_policy(other)},
                         monotonic=lambda: elapsed[0])
        self.assertEqual(read.call_count,1)
        self.assertTrue(r["position_checks_complete"])
        self.assertTrue(r["strategy_checks_complete"])
        self.assertEqual([row["strategy_status"] for row in r["positions"]],["TIGHTEN","TIGHTEN"])

    def test_optional_analysis_uses_freshness_slack_and_rotates_each_sweep(self):
        from unittest.mock import patch
        from paper_evaluator import v3_paper_minipc_closed_1m_capture_v1 as capture
        self.fill(A); self.fill(B); self.ack_all()
        self.quotes["ALGOEUR"]={"bid":A[4],"ask":A[4]*1.001}
        self.quotes["NIGHTEUR"]={"bid":B[4],"ask":B[4]*1.001}
        policies={A[0]:self.exit_policy(A),B[0]:self.exit_policy(B)}
        elapsed=[0.0]; calls=[]; duration=[12.0]
        def assemble(**kw):
            calls.append(kw["pair"]); elapsed[0]+=duration[0]
            return self.assembled_fixture(kw["pair"],kw["observed_at_utc"])
        with patch.object(capture,"assemble",side_effect=assemble), \
             patch.object(pos,"strategic_protection",return_value={"status":"HOLD"}):
            result=self.sweep(exit_policies=policies,monotonic=lambda:elapsed[0])
            self.assertTrue(result["position_checks_complete"])
            self.assertTrue(result["strategy_checks_complete"])
            self.assertEqual(len(calls),2)  # two 12s analyses, no fixed shared 10s cap
            duration[0]=48.0
            first=[]
            for _ in range(2):
                calls.clear(); elapsed[0]=0.0
                result=self.sweep(exit_policies=policies,monotonic=lambda:elapsed[0])
                self.assertTrue(result["position_checks_complete"])
                self.assertTrue(result["new_intake_allowed_before_recheck"])
                self.assertFalse(result["strategy_checks_complete"])
                self.assertEqual(len(calls),1)
                first.append(calls[0])
            self.assertEqual(set(first),{A[1],B[1]})

    def test_many_open_positions_share_locked_original_index_and_individual_lineage(self):
        from unittest.mock import patch
        from paper_evaluator import v3_paper_minipc_selective_tick_v1 as native
        records = [((f"p{i}",) + (A if i%2==0 else B)[1:]) for i in range(10)]
        for record in records:
            self.fill(record)
        self.ack_all()
        reservations = self.j.parent / "reservations"
        reservations.mkdir(exist_ok=True)
        def sweep():
            return native.released_paper_followup_tick_once(
                candidate=None, series_id=SERIES, journal=self.j, capture_dir=self.c,
                model_reservations=reservations, ack_file=self.ack,
                expected_repo_sha="a"*40, expected_bundle_sha256="b"*64,
                expected_strategy_sha256="c"*64, read_active_series=lambda _: {},
                clock_now=self.clock, ticker=self.ticker, capture=self.no_capture,
                position_sweep=True, protection_recheck_only=True)
        glob=Path.glob
        def forbid_journal_rescan(path, pattern):
            if path==self.j and pattern=="*.json":
                raise AssertionError("per-position full journal read")
            return glob(path,pattern)
        with patch.object(native,"_require_released_paper_cloud",return_value={}), \
             patch.object(Path,"glob",new=forbid_journal_rescan), \
             patch.object(pos,"journal_original_index",wraps=pos.journal_original_index) as index:
            report=sweep()
            self.assertTrue(report["position_checks_complete"])
            self.assertEqual(len(report["positions"]),10)
            self.assertEqual(len(self.calls),2) # Same pair, same real quote, ten independent lineages.
            self.assertEqual(index.call_count,1)
        # One altered free-rule lineage must not disable the other nine positions.
        for path in self.j.glob("*.json"):
            original=json.loads(path.read_text())
            if original["candidate_id"]=="p0" and original["phase"]=="MODEL_REQUEST":
                original["data"]["source_status"]="FOREIGN"
                path.write_text(json.dumps(original))
                break
        with patch.object(native,"_require_released_paper_cloud",return_value={}):
            report=sweep()
        self.assertFalse(report["position_checks_complete"])
        self.assertFalse(report["new_intake_allowed_before_recheck"])
        self.assertEqual(sum(r["status"]=="HOLD_VALID" for r in report["positions"]),9)

    def test_recheck_keeps_hard_stops_without_restarting_strategic_analysis(self):
        from unittest.mock import patch
        self.fill(A); self.fill(B); self.ack_all()
        self.quotes["ALGOEUR"]={"bid":A[5]*.99,"ask":A[5]}
        with patch.object(pos,"strategic_protection",side_effect=AssertionError("repeated analysis")):
            report=self.sweep(protection_recheck_only=True,
                exit_policies={A[0]:self.exit_policy(A),B[0]:self.exit_policy(B)})
        self.assertTrue(report["protection_recheck_only"])
        self.assertTrue(report["position_checks_complete"])
        self.assertFalse(report["strategy_checks_complete"])
        self.assertFalse(report["new_intake_allowed_before_recheck"]) # real stop needs ACK
        self.assertEqual(report["new_receipts"],1)
        self.assertEqual(report["open_positions_after"],1)

    def test_duration_is_not_a_standalone_exit(self):
        self.fill(A); self.ack_all(); p={A[0]:self.exit_policy(A)}
        # Long-held position, falling candles but no confirmed/retested break.
        self.witnessed_fixture(A,[A[4]*k for k in (1.008,1.007,1.006,1.005)])
        self.quotes["ALGOEUR"]={"bid":A[4]*1.003,"ask":A[4]*1.004}
        self.assertEqual(self.sweep(exit_policies=p)["new_receipts"],0)
        self.assertEqual(self.sweep(exit_policies=p)["open_positions_after"],1)

    def test_confirmed_market_break_can_exit_before_former_time_gate(self):
        self.fill(A); self.ack_all(); self.when=journal.clock(A[3])+timedelta(minutes=10)
        p={A[0]:self.exit_policy(A)}
        self.witnessed_fixture(A,[A[4]*k for k in (1.008,1.007,1.006,1.003)])
        self.quotes["ALGOEUR"]={"bid":A[4]*1.003,"ask":A[4]*1.004}
        # The existing replay operator must retain the old paired control.
        from runpy import run_path
        from unittest.mock import patch
        replay=run_path(str(Path(__file__).resolve().parents[1]/"tools/r7_strategy/R7-Originaldaten-Vergleich-v2.py"))
        legacy=replay["isolated_time_variant"](pos,replay["_TIMED_MID"])
        with patch.object(pos,"strategic_protection",legacy):
            self.assertEqual(self.sweep(exit_policies=p)["open_positions_after"],1)
        self.assertEqual(self.sweep(exit_policies=p)["open_positions_after"],0)
        e=next(r for r in pos.position_inventory(self.j,SERIES,self.ack)["by"][A[0]] if r["phase"]=="PAPER_EXIT")
        self.assertEqual(e["data"]["paper_exit_reason"],"MOMENTUM_STRUCTURE_TIME_EXIT")
        evidence=e["data"]["market_phase_evidence"]
        self.assertEqual(evidence["regime"],"FALLING")
        self.assertLess(evidence["holding_minutes"],p[A[0]]["time_review_minutes"])
        self.assertEqual(evidence["structure_exit_mode"],"CONFIRMED_MARKET_BREAK_NO_TIME_GATE")

    def test_optional_structure_exit_requires_spread_independent_confirmation(self):
        self.fill(A); self.ack_all(); p={A[0]:self.exit_policy(A)}
        self.witnessed_fixture(A,[A[4]*k for k in (1.008,1.007,1.006,1.003)])
        # Closed break has recovered on mid; a low bid alone is not enough.
        self.quotes["ALGOEUR"]={"bid":A[4]*1.0047,"ask":A[4]*1.0054}
        r=self.sweep(exit_policies=p)
        self.assertEqual(r["open_positions_after"],1)
        self.assertEqual(r["new_receipts"],0)
        self.when+=timedelta(seconds=5); self.quotes["ALGOEUR"]={"bid":A[4]*1.003,"ask":A[4]*1.004}
        self.assertEqual(self.sweep(exit_policies=p)["open_positions_after"],0)
        e=next(r for r in pos.position_inventory(self.j,SERIES,self.ack)["by"][A[0]] if r["phase"]=="PAPER_EXIT")
        self.assertEqual(e["data"]["paper_exit_reason"],"MOMENTUM_STRUCTURE_TIME_EXIT")

    def test_signed_net_floor_can_protect_during_warmup_and_keeps_hard_stop_priority(self):
        self.fill(A); self.ack_all()
        self.when=journal.clock(A[3])+timedelta(minutes=2)
        policy={A[0]:self.exit_policy(A)}
        self.quotes["ALGOEUR"]={"bid":A[4]*1.05,"ask":A[4]*1.051}
        report=self.sweep(exit_policies=policy)
        self.assertEqual(report["new_receipts"],1)
        rows=pos.position_inventory(self.j,SERIES,self.ack)["by"][A[0]]
        change=next(row for row in rows if row["phase"]=="PAPER_STOP_UPDATE")
        self.assertEqual(change["data"]["market_phase_evidence"]["protection_mode"],"NET_COST_FLOOR_WITHOUT_OPTIONAL_MARKET_BARS")
        self.assertGreater(change["data"]["validated_stop_eur"],A[5])
        self.assertEqual(report["positions"][0]["stage2_status"],"CANCELLED_AFTER_PROTECTION")
        self.ack_all();self.when+=timedelta(seconds=10)
        self.quotes["ALGOEUR"]={"bid":A[5]*.99,"ask":A[5]}
        closed=self.sweep(exit_policies=policy)
        self.assertEqual(closed["open_positions_after"],0)

    def test_mature_learning_uses_only_acked_pit_same_pair_and_one_horizon(self):
        from paper_evaluator.rule_based_paper_decision_v1 import economic_followup_feedback
        now=journal.clock("2026-11-29T12:00:00Z")
        by={}; acked=set()
        for i in range(5):
            at=now-timedelta(days=i+4)
            cid=f"learning-{i}"
            pair=A[1] if i!=4 else B[1]
            def receipt(phase,result,key,data,known):
                return {"series_id":SERIES,"candidate_id":cid,"pair":pair,"phase":phase,
                        "event_key":key,"result":result,"data":data,"event_time_utc":at.isoformat(),
                        "known_at_utc":known.isoformat()}
            d=receipt("P4_VALIDATION","REJECT","FIRST",{},at)
            def follow(hours,close,known):
                return receipt(f"FOLLOWUP_{hours}H","MATURE_COMPLETE",f"NOBUY{hours}H",
                   {"followup_source":"KRAKEN_CLOSED_1M_PATH_CAPTURE_V1",
                    "source_status":"NO_BUY_OPPORTUNITY_LABEL_NOT_EXECUTABLE_TRADED_PNL",
                    "path_contiguous_1m_verified":True,"close_return_pct":close,"mae_pct":-.5},known)
            a=follow(6,-99,at+timedelta(hours=6))
            b=follow(24,8,at+timedelta(hours=24))
            c=follow(72,99,now+timedelta(hours=1)) # future-known ignored
            by[cid]=[d,a,b,c]
            acked.update(pos.event_id(r) for r in (d,a,c))
            if i!=3: acked.add(pos.event_id(b))
            else: acked.discard(pos.event_id(a)) # no verified horizon
        history=pos.economic_followup_history({"by":by,"acked":acked},A[1],now.isoformat())
        self.assertEqual(history["REJECT"],[[8.,-.5]]*3)
        ctx={"economic_history":{"pair":A[1],"followup_episode_returns":history}}
        score,proof=economic_followup_feedback(ctx,A[1],.8,1.5)
        self.assertGreater(score,0.)
        self.assertEqual(proof["REJECT"]["episode_count"],3)
        self.assertEqual(economic_followup_feedback(ctx,A[1],0.,1.5)[0],0.)
        self.assertEqual(economic_followup_feedback(ctx,B[1],.8,1.5)[0],0.)
        self.assertLess(economic_followup_feedback(ctx,A[1],.8,10.)[0],0.)
        self.assertEqual(economic_followup_feedback(ctx,A[1],.8,1.5,position=True)[0],0.)

    def test_confirmed_learning_can_change_borderline_entry_without_overriding_cost(self):
        import copy
        from tests.test_rule_based_paper_decision_v1 import fixture, iso
        from paper_evaluator.rule_based_paper_decision_v1 import assess
        args=fixture(volume=2.5,atr=2.05)
        args[2]["candidate_entry_evidence"]["frames"]["15"]["economic_horizons"]={
            "60":{"return_pct":2.,"efficiency":.9,"range_pct":8.4,"support_eur":95.,"resistance_eur":109.}}
        args[2]["economic_history"]={"pair":"BTC/EUR","open_cost_eur":48.,"budget_eur":100.}
        def decision(x): return assess(*x,decision_at_utc=iso(0),v3_paper_entry_profile=True)
        self.assertEqual(decision(args)["decision"],"WAIT")
        learned=copy.deepcopy(args)
        learned[2]["economic_history"]["followup_episode_returns"]={"REJECT":[[8.,-.5]]*12}
        result=decision(learned)
        # Historical feedback improves relative rank, not an automatic BUY.
        self.assertGreater(result["economic_evidence"]["opportunity_quality"]["scenario_rank"],
                           decision(args)["economic_evidence"]["opportunity_quality"]["scenario_rank"])
        self.assertGreater(result["economic_evidence"]["followup_learning"]["REJECT"]["contribution"],0.)
        limited=copy.deepcopy(learned)
        limited[2]["candidate_entry_evidence"]["frames"]["15"]["economic_horizons"]["60"]["resistance_eur"]=101.
        self.assertNotEqual(decision(limited)["decision"],"BUY_SCOUT")

    def test_post_exit_learning_requires_actual_contiguous_post_exit_path(self):
        from paper_evaluator.v3_paper_minipc_followup_v1 import post_actual_exit_observation
        start=journal.clock("2026-11-25T10:00:00Z")
        fill={"candidate_id":A[0],"pair":A[1],"known_at_utc":start.isoformat()}
        at=start+timedelta(hours=5,minutes=58,seconds=12)
        exit={"candidate_id":A[0],"pair":A[1],"phase":"PAPER_EXIT","result":"CLOSED",
              "known_at_utc":at.isoformat(),"data":{"paper_exit_bid_eur":100.}}
        bars=[{"start_at_utc":(start+timedelta(minutes=359)).isoformat(),
               "open":103.,"high":105.,"low":102.,"close":104.}]
        observed=(start+timedelta(hours=6)).isoformat()
        result=post_actual_exit_observation(fill,[exit],bars,6,observed)
        self.assertEqual(result["close_return_pct"],4.)
        self.assertIsNone(post_actual_exit_observation(fill,[exit],[],6,observed))
        self.assertIsNone(post_actual_exit_observation(fill,[exit],bars,6,at.isoformat()))

    def test_warmup_reviews_sources_even_without_profit_floor_or_stage2(self):
        self.fill(A); self.ack_all()
        self.when=journal.clock(A[3])+timedelta(minutes=2)
        self.quotes["ALGOEUR"]={"bid":A[4]*1.0001,"ask":A[4]*1.0002}
        calls=[]
        def context(pair):
            calls.append(pair)
            now=self.clock()
            return {"source_event_hints":[{"name":"news_sentiment","scope":"coin","pairs":[pair],
                 "observed_at_utc":now,"known_at_utc":now,"event_at_utc":now,
                 "source_owner":"OFFICIAL_PUBLIC_SEC_RSS","source_id":"verified-test",
                 "hint_id":"test-positive","economic_direction":"POSITIVE","impact_mechanism":"ETF_APPROVAL"}]}
        held=self.sweep(exit_policies={A[0]:self.exit_policy(A)},economic_market_context=context)
        self.assertEqual(calls,[A[1]])
        self.assertEqual(held["new_receipts"],0)
        self.assertEqual(held["positions"][0]["market_phase_evidence"]["qualitative_thesis"]["direct_direction"],"POSITIVE")

    def test_warmup_uses_current_broader_support_before_cost_floor(self):
        self.fill(A); self.ack_all()
        self.when=journal.clock(A[3])+timedelta(minutes=2)
        policy={A[0]:self.exit_policy(A)}
        self.quotes["ALGOEUR"]={"bid":A[4]*1.05,"ask":A[4]*1.051}
        closed=self.when.replace(minute=0,second=0,microsecond=0)
        ctx={"native_closed_15m_horizons":{"pair":A[1],"last_closed_at_utc":closed.isoformat(),
             "observed_at_utc":self.clock(),"known_at_utc":self.clock(),"horizons":{"1440":{
             "return_pct":8.,"efficiency":.9,"range_pct":10.,"support_eur":A[4]*.998,
             "resistance_eur":A[4]*1.09}}}}
        held=self.sweep(exit_policies=policy,economic_market_context=lambda pair:ctx)
        self.assertEqual(held["new_receipts"],0)
        self.assertEqual(pos.position_inventory(self.j,SERIES,self.ack)["positions"][A[0]]["stop"],A[5])
        # Fresh adverse information is not a reason to defer quote protection.
        ctx["native_closed_15m_horizons"]["horizons"]["1440"]["return_pct"]=-8.
        ctx["native_closed_15m_horizons"]["horizons"]["1440"]["efficiency"]=-.9
        protected=self.sweep(exit_policies=policy,economic_market_context=lambda pair:ctx)
        self.assertEqual(protected["new_receipts"],1)
        self.ack_all();self.when+=timedelta(seconds=5)
        self.quotes["ALGOEUR"]={"bid":A[5]*.99,"ask":A[5]}
        self.assertEqual(self.sweep(exit_policies=policy)["open_positions_after"],0)

    def test_adaptive_holding_distinguishes_pullback_from_actual_trend_break(self):
        self.fill(A); self.ack_all()
        p=pos.position_inventory(self.j,SERIES,self.ack)["positions"][A[0]]
        at=self.when.replace(second=0,microsecond=0)
        q={"bid":A[4]*1.018,"ask":A[4]*1.019,"spread_pct":.1,
           "observed_at":at,"received_at":at}
        policy=self.exit_policy(A)
        # 60-minute witnessed upward structure with a sharp final local
        # retracement but above earlier support. Same quote and policy for
        # exact historical comparison with PR921.
        def path(closes):
            return {"kind":"KRAKEN_CLOSED_1M_PATH_CAPTURE_V1","source":"KRAKEN_SPOT_EUR_PUBLIC",
                "pair":A[1],"no_future_backfill":True,"historical_late_backfill_excluded":True,
                "source_snapshots_with_conflicts":False,"max_original_snapshot_lag_minutes":15,
                "captured_at_utc":at.isoformat(),"closed_bars":[
                    {"start_at_utc":(at-timedelta(minutes=len(closes)-i)).isoformat(),
                     "open":x,"close":x,"high":x*1.001,"low":x*.999} for i,x in enumerate(closes)]}
        closes=[A[4]*(1+i*.0006) for i in range(58)]+[A[4]*1.035,A[4]*1.033,A[4]*1.030,A[4]*1.018]
        assembled=path(closes)
        old=pos.strategic_protection(p,q,at.isoformat(),policy,assembled,_historical_921_control=True)
        new=pos.strategic_protection(p,q,at.isoformat(),policy,assembled)
        self.assertEqual(old["status"],"EXIT")
        self.assertNotEqual(new["status"],"EXIT")
        self.assertTrue(new["evidence"]["broader_trend_intact"])
        # The exact same current quote in a sustained weakening structure
        # cannot be held merely because it was once bought.
        falling=[A[4]*(1.065-i*.0005) for i in range(58)]+[A[4]*1.035,A[4]*1.033,A[4]*1.030,A[4]*1.018]
        broken=pos.strategic_protection(p,q,at.isoformat(),policy,path(falling))
        self.assertEqual(broken["status"],"EXIT")
        hard={**q,"bid":p["stop"]*.99,"ask":p["stop"]}
        self.assertEqual(pos._trade_receipt(p,hard,at.isoformat())["data"]["paper_exit_reason"],"STOP")

    def test_old_position_with_intact_rising_trend_stays_open(self):
        self.fill(A,final=True); self.ack_all(); p={A[0]:self.exit_policy(A)}
        self.witnessed_fixture(A,[A[4]*k for k in (1.12,1.13,1.14,1.15)])
        self.quotes["ALGOEUR"]={"bid":A[4]*1.151,"ask":A[4]*1.152}
        r=self.sweep(exit_policies=p)
        self.assertEqual(r["open_positions_after"],1)
        self.assertEqual(r["new_receipts"],1) # tighten, not liquidate
        self.assertEqual(r["positions"][0]["market_phase_evidence"]["regime"],"RISING")
        self.assertGreater(r["positions"][0]["market_phase_evidence"]["holding_minutes"],120)

    def test_tightening_cancels_unused_stage2_and_policy_cannot_drift(self):
        self.fill(A); self.ack_all(); self.when=journal.clock(A[3])+timedelta(minutes=10)
        p={A[0]:self.exit_policy(A)}; self.witnessed_fixture(A,[A[4]*k for k in (1.12,1.13,1.14,1.15)])
        self.quotes["ALGOEUR"]={"bid":A[4]*1.151,"ask":A[4]*1.152}
        r=self.sweep(exit_policies=p); self.assertEqual(r["positions"][0]["stage2_status"],"CANCELLED_AFTER_PROTECTION")
        self.ack_all(); self.when+=timedelta(seconds=5)
        r=self.sweep(exit_policies=p,stage2_policies={A[0]:dict(trigger_basis="FRESH_BID",candidate_id=A[0],max_effective_price_eur=1,max_position_loss_eur=100)})
        self.assertEqual(r["new_receipts"],0); self.assertEqual(r["positions"][0]["stage2_status"],"CANCELLED_AFTER_PROTECTION")
        original=pos.position_inventory(self.j,SERIES,self.ack)["positions"][A[0]]["stop"]
        altered={A[0]:{**p[A[0]],"break_even_r":2}}
        held=self.sweep(exit_policies=altered)
        self.assertFalse(held["strategy_checks_complete"])
        self.assertFalse(held["new_intake_allowed_before_recheck"])
        self.assertEqual(held["intake_block_reason"],"POSITION_STRATEGY_AUTHORIZATION_HOLD")
        self.assertEqual(pos.position_inventory(self.j,SERIES,self.ack)["positions"][A[0]]["stop"],original)

    def test_explicit_contract_budget_and_cutover_existing_positions(self):
        self.fill(A); self.ack_all()
        cutover=self.when.isoformat()
        policy=self.exit_policy(A); del policy["candidate_id"]
        contract=dict(kind="V3_POSITION_EXECUTION_CONTRACT_V1",series_id=SERIES,strategy_fingerprint_sha256=STRATEGY,
            explicit_owner_strategy_decision="APPROVED_PAPER_EXIT_PARAMETERS_AND_BUDGET",owner_strategy_decision_sha256="d"*64,
            economic_evidence_sha256="e"*64,budget_source_sha256="f"*64,initial_budget_eur=100.6,effective_from_utc=cutover,
            existing_positions_policy="ORIGINAL_STOP_ONLY",exit_policy=policy,stage2_policy=dict(max_price_over_trigger_pct=.5,max_position_loss_eur=10))
        c=pos.validate_position_execution_contract(contract,SERIES,STRATEGY)
        self.assertTrue(pos.scout_budget_status(self.j,SERIES,self.ack,100.6))
        self.assertFalse(pos.scout_budget_status(self.j,SERIES,self.ack,100.5))
        with self.assertRaises(ValueError): pos.validate_position_execution_contract(contract,SERIES,"0"*64)
        with self.assertRaises(ValueError): pos.validate_position_execution_contract({**contract,"initial_budget_eur":None},SERIES,STRATEGY)
        self.assertEqual(pos.execution_policies(pos.position_inventory(self.j,SERIES,self.ack),c,self.clock()),({},{ }))
        # Explicit cutover choice may enable gain protection on old scouts,
        # but cannot reactivate any of their old Stage2 authorizations.
        self.witnessed_fixture(A,[A[4]*k for k in (1.12,1.13,1.14,1.15)])
        self.quotes["ALGOEUR"]={"bid":A[4]*1.151,"ask":A[4]*1.152}
        self.when+=timedelta(seconds=60)
        self.assertEqual(self.sweep(execution_contract=c)["new_receipts"],0)
        c={**c,"existing_positions_policy":"APPROVED_EXIT_RULES_FROM_CUTOVER"}
        self.assertEqual(self.sweep(execution_contract=c)["new_receipts"],1)
        self.assertFalse(pos.scout_budget_status(self.j,SERIES,self.ack,100.6))
        self.ack_all();self.assertTrue(pos.scout_budget_status(self.j,SERIES,self.ack,100.6))
        # Future contract does not disable previously durable protection.
        stop=pos.position_inventory(self.j,SERIES,self.ack)["positions"][A[0]]["stop"]
        self.when+=timedelta(seconds=5);self.quotes["ALGOEUR"]={"bid":stop*.98,"ask":stop*.981}
        future={**c,"effective_from_utc":(self.when+timedelta(hours=1)).isoformat()}
        r=self.sweep(execution_contract=future);self.assertEqual(r["open_positions_after"],0)
        self.assertFalse(r["new_intake_allowed_before_recheck"])

    def test_protection_only_rollback_preserves_all_stops_and_residuals(self):
        # Fixture policy only. Disable all optional policies after durable
        # Stage2, partial sale and two independently persisted stop updates.
        self.fill(A,final=True); self.fill(B); self.ack_all()
        self.when=journal.clock(B[3])+timedelta(minutes=5)
        self.quotes["NIGHTEUR"]={"bid":B[6]*1.0001,"ask":B[6]*1.0002}
        stage={B[0]:dict(trigger_basis="FRESH_BID",candidate_id=B[0],max_effective_price_eur=B[6]*1.003,max_position_loss_eur=10)}
        self.assertEqual(self.sweep(stage2_policies=stage,initial_budget_eur=1000)["new_receipts"],1)
        self.ack_all();self.when+=timedelta(seconds=5)
        self.quotes["NIGHTEUR"]={"bid":B[4]*1.15,"ask":B[4]*1.151}
        partial={B[0]:dict(candidate_id=B[0],partial_fraction=.4,min_net_gain_r=1,min_partial_eur=10)}
        self.assertEqual(self.sweep(partial_policies=partial)["new_receipts"],1);self.ack_all()
        self.when=journal.clock("2026-11-29T12:25:00Z")
        for rec in (A,B):
            self.witnessed_fixture(rec,[rec[4]*k for k in (1.12,1.13,1.14,1.15)])
            self.quotes[rec[1].replace("/","")]={"bid":rec[4]*1.151,"ask":rec[4]*1.152}
        self.assertEqual(self.sweep(exit_policies={r[0]:self.exit_policy(r) for r in (A,B)})["new_receipts"],2)
        def snapshot():
            inv=pos.position_inventory(self.j,SERIES,self.ack)
            self.assertFalse(inv["conflicts"])
            return {cid:(p["stop"],p["qty"],p["cost"],p["protection_sequence"]) for cid,p in inv["positions"].items()}
        before=snapshot();self.assertEqual(len(before),2)
        self.assertTrue(all(v[3]==1 for v in before.values()))
        immutable={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in self.j.glob("*.json")}
        self.when+=timedelta(seconds=5)
        for rec in (A,B):
            stop=before[rec[0]][0]
            self.quotes[rec[1].replace("/","")]={"bid":stop*1.001,"ask":stop*1.002}
        self.assertEqual(self.sweep()["new_receipts"],0);self.assertEqual(snapshot(),before)
        self.when+=timedelta(seconds=5)
        for rec in (A,B):
            stop=before[rec[0]][0];bid=(stop+rec[5])/2
            self.assertTrue(rec[5]<bid<stop)
            self.quotes[rec[1].replace("/","")]={"bid":bid,"ask":bid*1.001}
        r=self.sweep();self.assertEqual(r["new_receipts"],2);self.assertEqual(r["open_positions_after"],0)
        self.assertIsNone(r["accounting"]["spendable_cash_eur"])
        self.assertEqual(self.sweep()["new_receipts"],0)
        inv=pos.position_inventory(self.j,SERIES,self.ack);self.assertFalse(inv["conflicts"])
        for cid,s in before.items():
            exits=[r for r in inv["by"][cid] if r["phase"]=="PAPER_EXIT"]
            self.assertEqual(len(exits),1);self.assertEqual(exits[0]["data"]["paper_exit_reason"],"NET_GAIN_PROTECTION")
            self.assertAlmostEqual(exits[0]["data"]["position_exit_qty"],s[1]);self.assertEqual(exits[0]["data"]["validated_stop_eur"],s[0])
        self.assertEqual(immutable,{n:hashlib.sha256((self.j/n).read_bytes()).hexdigest() for n in immutable})
        post,accepted,sent=self.lossy_post()
        args=dict(journal=self.j,series_id=SERIES,ack_file=self.ack,token="test-only-not-credential-00000000",post=post,
                  _released_cloud_sync_capability=sync._RELEASED_CLOUD_SYNC_NATIVE_OWNER)
        with self.assertRaises(sync.TransientCloudReceiptAckUnavailable):sync.sync_once(**args)
        self.assertEqual(self.sweep()["new_receipts"],0)
        sync.sync_once(**args);self.assertEqual(sent[0],sent[1]);self.assertEqual(len(accepted),4)
        final=pos.financial_snapshot(pos.position_inventory(self.j,SERIES,self.ack))
        self.assertTrue(final["cloud_trade_ack_complete"]);self.assertEqual(final["open_cost_eur"],0)
        self.assertIsNone(final["available_cash_eur"])

    def cloud(self, sid):
        return dict(series_id=SERIES,status="active",strategy_revision=REV,observed_at_utc=self.clock(),config=dict(
            series_id=SERIES,strategy_revision=REV,release_repo_sha=REPO,runtime_bundle_fingerprint_sha256=BUNDLE,
            strategy_fingerprint_sha256=STRATEGY,paper_only=True,real_money_actions_enabled=False,
            automatic_activation_allowed=False,physical_v2r4_writer_fence_verified=True,
            supervisor_old_intake_rearm_blocked=True,old_followup_owner_preserved=True,independent_six_e2e_proofs_verified=True))

    def test_actual_native_dispatch_after_research_final_and_lost_ack(self):
        # Import real source dispatcher, not a stand-in. Only transport/clock fixtures.
        from paper_evaluator.v3_paper_minipc_native_launcher_v1 import dispatch_one_owned_paper_phase
        self.fill(A,final=True); self.fill(B); self.ack_all()
        self.quotes["ALGOEUR"]={"bid":A[5]*.95,"ask":A[5]*.951}; self.quotes["NIGHTEUR"]=TimeoutError()
        common=dict(series_id=SERIES,repo_sha=REPO,bundle_sha256=BUNDLE,strategy_sha256=STRATEGY,
            journal=self.j,capture_dir=self.c,model_reservations=self.m,ack_file=self.ack,
            read_active_series=self.cloud,clock_now=self.clock)
        def protect():
            return dispatch_one_owned_paper_phase(phase="FOLLOWUP_6H24H72H",position_sweep=True,
                source_capture=self.no_capture,source_ticker=self.ticker,**common)
        r=protect(); self.assertEqual(r["new_receipts"],1); self.assertEqual(r["open_positions_after"],1)
        self.assertFalse(r["new_intake_allowed_before_recheck"])
        post,accepted,sent=self.lossy_post()
        def ack():
            return dispatch_one_owned_paper_phase(phase="CLOUD_RECEIPT_ACK",relay_token="test-only-not-credential-00000000",cloud_post=post,**common)
        with self.assertRaises(sync.TransientCloudReceiptAckUnavailable): ack()
        self.calls.clear(); self.assertEqual(protect()["new_receipts"],0); self.assertNotIn("ALGOEUR",self.calls)
        ack(); self.assertEqual(sent[0],sent[1]); self.assertEqual(len(accepted),1)
        self.quotes["NIGHTEUR"]={"bid":B[4]*1.05,"ask":B[4]*1.051}
        r=protect(); self.assertTrue(r["position_checks_complete"]); self.assertTrue(r["new_intake_allowed_before_recheck"])
        self.assertEqual(r["positions"][0]["stage2_status"],"EXPIRED")
        self.assertTrue(r["accounting"]["cloud_trade_ack_complete"])
        # A mismatched Cloud pin must fail before any ticker or journal mutation.
        bad={**common,"read_active_series":lambda sid:{**self.cloud(sid),"status":"closed"}}
        self.calls.clear(); before=set(self.j.glob("*.json"))
        with self.assertRaises(ValueError):
            dispatch_one_owned_paper_phase(phase="FOLLOWUP_6H24H72H",position_sweep=True,source_capture=self.no_capture,source_ticker=self.ticker,**bad)
        self.assertEqual(before,set(self.j.glob("*.json"))); self.assertEqual(self.calls,[])


    def test_native_dispatch_contract_cash_hold_and_protection(self):
        # The real native dispatcher and original owner lock; fixture transport
        # and clock only. This is not a physical Windows/Cloud release proof.
        from paper_evaluator.v3_paper_minipc_native_launcher_v1 import dispatch_one_owned_paper_phase
        self.fill(A); self.ack_all()
        policy=self.exit_policy(A); del policy["candidate_id"]
        contract=dict(kind="V3_POSITION_EXECUTION_CONTRACT_V1",series_id=SERIES,strategy_fingerprint_sha256=STRATEGY,
            explicit_owner_strategy_decision="APPROVED_PAPER_EXIT_PARAMETERS_AND_BUDGET",owner_strategy_decision_sha256="d"*64,
            economic_evidence_sha256="e"*64,budget_source_sha256="f"*64,initial_budget_eur=50.3,effective_from_utc=self.clock(),
            existing_positions_policy="ORIGINAL_STOP_ONLY",exit_policy=policy,stage2_policy=None)
        common=dict(series_id=SERIES,repo_sha=REPO,bundle_sha256=BUNDLE,strategy_sha256=STRATEGY,
            journal=self.j,capture_dir=self.c,model_reservations=self.m,ack_file=self.ack,
            read_active_series=self.cloud,clock_now=self.clock)
        def protect(c):
            return dispatch_one_owned_paper_phase(phase="FOLLOWUP_6H24H72H",position_sweep=True,
                source_capture=self.no_capture,source_ticker=self.ticker,position_execution_contract=c,**common)
        self.quotes["ALGOEUR"]={"bid":A[4]*1.05,"ask":A[4]*1.051}
        r=protect(contract)
        self.assertAlmostEqual(r["accounting"]["spendable_cash_eur"],0)
        candidate={"candidate_id":"budget-next","entry_origin":"SCANNER",
                   "kind":"CANONICAL_CANDIDATE_HANDOFF_V1","action":"REVIEW_ONLY_NOT_ORDER"}
        preflight=dict(series_id=SERIES,selected_candidates=[candidate],ingress={"capacity_deferred_originals":[]},
            prospective_first_1m_capture_enrollment=[{}],review_preflights=[{"candidate_id":"budget-next","eligible_for_full_model_review":True}],
            paper_writer_active=False,model_http_authorized=False)
        before=set(self.j.glob("*.json"))
        r=dispatch_one_owned_paper_phase(phase="FIRST_SCANNER_MODEL_P4",candidate=candidate,preflight=preflight,
            source_capture=self.no_capture,position_execution_contract=contract,**common)
        self.assertEqual(r["status"],"FIRST_SCANNER_POSITION_BUDGET_HOLD")
        self.assertEqual(set(self.j.glob("*.json")),before)
        self.calls.clear()
        with self.assertRaises(ValueError): protect({**contract,"strategy_fingerprint_sha256":"0"*64})
        self.assertEqual(self.calls,[])
        # Exhausted capital cannot suppress a pre-existing protective sale.
        self.when+=timedelta(seconds=5)
        self.quotes["ALGOEUR"]={"bid":A[5]*.98,"ask":A[5]*.981}
        self.assertEqual(protect(contract)["open_positions_after"],0)
        self.assertIsNone(pos.financial_snapshot(pos.position_inventory(self.j,SERIES,self.ack),50.3)["spendable_cash_eur"])
        self.ack_all()
        self.assertGreater(pos.financial_snapshot(pos.position_inventory(self.j,SERIES,self.ack),50.3)["spendable_cash_eur"],0)


    def budget_projection(self, amount):
        return dict(kind="PAPER_APP_BUDGET_V1",series_id=SERIES,read_at=self.clock(),
                    currency="EUR",amount_eur=amount,source="OWNER_CONFIGURED_PAPER",real_money=False)

    def test_shared_budget_changes_preserve_positions_and_ack(self):
        self.fill(A);self.fill(B);self.ack_all()
        def sweep(amount):
            return self.sweep(require_shared_paper_budget=True,
                shared_budget_projection=None if amount is None else self.budget_projection(amount))
        r=sweep(800);self.assertAlmostEqual(r["accounting"]["open_cost_eur"],100.6)
        self.assertAlmostEqual(r["accounting"]["spendable_cash_eur"],699.4)
        self.assertIsNone(r["accounting"]["initial_budget_eur"])
        self.assertEqual(r["accounting"]["configured_paper_budget_eur"],800)
        self.assertTrue(r["new_intake_allowed_before_recheck"])
        r=sweep(100);self.assertAlmostEqual(r["accounting"]["available_cash_eur"],-.6)
        self.assertEqual(r["accounting"]["spendable_cash_eur"],0)
        self.assertFalse(r["new_intake_allowed_before_recheck"])
        self.assertTrue(r["position_checks_complete"]);self.assertEqual(r["new_receipts"],0)
        self.assertAlmostEqual(sweep(900)["accounting"]["spendable_cash_eur"],799.4)
        stale=self.budget_projection(800);self.when+=timedelta(seconds=91)
        r=self.sweep(require_shared_paper_budget=True,shared_budget_projection=stale)
        self.assertIsNone(r["accounting"]["spendable_cash_eur"]);self.assertFalse(r["new_intake_allowed_before_recheck"])
        self.quotes["ALGOEUR"]={"bid":A[5]*.98,"ask":A[5]*.981}
        r=sweep(None);self.assertEqual(r["open_positions_after"],1)
        self.assertTrue(r["position_checks_complete"]);self.assertEqual(r["new_receipts"],1)
        self.assertEqual(sweep(800)["new_receipts"],0)
        self.assertIsNone(sweep(800)["accounting"]["spendable_cash_eur"])
        self.ack_all();self.assertGreater(sweep(800)["accounting"]["spendable_cash_eur"],699.4)

    def test_shared_budget_projection_validation_and_transport(self):
        b=self.budget_projection(800);v=dict(ok=True,kind="V3_PAPER_ACTIVE_SERIES_READONLY_V1",
            series_id=SERIES,status="active",strategy_revision=REV,read_only=True,orders=False,
            real_money_actions=False,cloud_cas_performed=False,physical_release_proofs_credited=0,
            observed_at_utc=self.clock(),config={},paper_budget=b)
        read=lambda:sync.read_active_paper_series(series_id=SERIES,token="test-only-not-credential-00000000",post=lambda *a:v)
        self.assertEqual(pos.shared_paper_budget(read(),SERIES,self.clock()),b)
        for key,value in (("amount_eur",True),("amount_eur",800.001),("amount_eur",float("nan")),
                          ("series_id","OTHER"),("real_money",True),("currency","USD"),("read_at","2026-01-01T00:00:00Z")):
            v["paper_budget"]={**b,key:value}
            self.assertIsNone(pos.shared_paper_budget(read(),SERIES,self.clock()))
        del v["paper_budget"];self.assertIsNone(pos.shared_paper_budget(read(),SERIES,self.clock()))

    def test_native_shared_budget_hold_without_strategic_contract(self):
        # Actual source dispatcher, original lock and live-read seam. Fixture
        # transport only: no production release authority or price requests.
        from paper_evaluator.v3_paper_minipc_native_launcher_v1 import dispatch_one_owned_paper_phase
        self.fill(A);self.ack_all();amount=[800]
        def cloud(sid):
            v=self.cloud(sid)
            if amount[0] is not None:v["paper_budget"]=self.budget_projection(amount[0])
            return v
        common=dict(series_id=SERIES,repo_sha=REPO,bundle_sha256=BUNDLE,strategy_sha256=STRATEGY,
            journal=self.j,capture_dir=self.c,model_reservations=self.m,ack_file=self.ack,
            read_active_series=cloud,clock_now=self.clock,require_shared_paper_budget=True)
        def protect():
            return dispatch_one_owned_paper_phase(phase="FOLLOWUP_6H24H72H",position_sweep=True,
                source_capture=self.no_capture,source_ticker=self.ticker,**common)
        self.assertAlmostEqual(protect()["accounting"]["spendable_cash_eur"],749.7)
        amount[0]=50.3;r=protect();self.assertFalse(r["new_intake_allowed_before_recheck"])
        self.assertTrue(r["position_checks_complete"]);self.assertEqual(r["new_receipts"],0)
        candidate={"candidate_id":"budget-next","entry_origin":"SCANNER",
                   "kind":"CANONICAL_CANDIDATE_HANDOFF_V1","action":"REVIEW_ONLY_NOT_ORDER"}
        preflight=dict(series_id=SERIES,selected_candidates=[candidate],ingress={"capacity_deferred_originals":[]},
            prospective_first_1m_capture_enrollment=[{}],review_preflights=[{"candidate_id":"budget-next","eligible_for_full_model_review":True}],
            paper_writer_active=False,model_http_authorized=False)
        before=set(self.j.glob("*.json"))
        r=dispatch_one_owned_paper_phase(phase="FIRST_SCANNER_MODEL_P4",candidate=candidate,preflight=preflight,
            source_capture=self.no_capture,**common)
        self.assertEqual(r["status"],"FIRST_SCANNER_POSITION_BUDGET_HOLD")
        self.assertEqual(set(self.j.glob("*.json")),before)
        amount[0]=None;self.quotes["ALGOEUR"]={"bid":A[5]*.98,"ask":A[5]*.981}
        self.assertEqual(protect()["open_positions_after"],0)
        self.assertEqual(protect()["new_receipts"],0)
        amount[0]=800;self.assertIsNone(protect()["accounting"]["spendable_cash_eur"])
        self.ack_all();self.assertGreater(protect()["accounting"]["spendable_cash_eur"],749.7)


    def _migration_contract(self, policy, effective, prior=None, approval="d"):
        return dict(kind="V3_POSITION_EXECUTION_CONTRACT_V1",series_id=SERIES,
            strategy_fingerprint_sha256=STRATEGY,
            explicit_owner_strategy_decision="APPROVED_PAPER_EXIT_PARAMETERS_AND_BUDGET",
            owner_strategy_decision_sha256=approval*64,economic_evidence_sha256="e"*64,
            budget_source_sha256="f"*64,initial_budget_eur=800,
            effective_from_utc=effective,existing_positions_policy="APPROVED_EXIT_RULES_FROM_CUTOVER",
            exit_policy={k:v for k,v in policy.items() if k!="candidate_id"},stage2_policy=None,
            **({"existing_policy_migrations":{A[0]:prior}} if prior is not None else {}))

    def test_explicit_parameter_migration_restart_rollback_and_ack(self):
        # Actual ledger, strategy planner and immutable receipt append. Quotes,
        # times and owner decisions here are fixtures, not production authority.
        self.fill(A); self.ack_all()
        self.when=journal.clock(A[3])+timedelta(minutes=10)
        old=self.exit_policy(A)
        self.witnessed_fixture(A,[A[4]*k for k in (1.12,1.13,1.14,1.15)])
        self.quotes["ALGOEUR"]={"bid":A[4]*1.151,"ask":A[4]*1.152}
        first=self._migration_contract(old,self.clock())
        def position():
            inv=pos.position_inventory(self.j,SERIES,self.ack)
            self.assertFalse(inv["conflicts"])
            return inv["positions"][A[0]]
        self.assertEqual(self.sweep(execution_contract=first)["new_receipts"],1)
        p0=position(); old_hash=p0["protection_policy_sha256"]
        self.ack_all()
        immutable={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in self.j.glob("*.json")}
        self.when+=timedelta(minutes=10)
        self.witnessed_fixture(A,[A[4]*k for k in (1.22,1.23,1.24,1.25)])
        self.quotes["ALGOEUR"]={"bid":A[4]*1.251,"ask":A[4]*1.252}
        new={**old,"atr_multiples":{"RISING":1,"RANGE":1,"FALLING":1}}
        effective=(self.when-timedelta(minutes=1)).isoformat()
        for bad in (self._migration_contract(new,effective),
                    self._migration_contract(new,effective,"0"*64),
                    self._migration_contract(new,first["effective_from_utc"],old_hash)):
            r=self.sweep(execution_contract=bad)
            self.assertEqual(r["new_receipts"],0)
            self.assertFalse(r["strategy_checks_complete"])
            self.assertEqual(position()["stop"],p0["stop"])
        future=self._migration_contract(new,(self.when+timedelta(minutes=1)).isoformat(),old_hash)
        self.assertEqual(self.sweep(execution_contract=future)["new_receipts"],0)
        approved=self._migration_contract(new,effective,old_hash,approval="a")
        self.assertEqual(self.sweep(execution_contract=approved)["new_receipts"],1)
        p1=position(); new_hash=p1["protection_policy_sha256"]
        self.assertNotEqual(old_hash,new_hash)
        self.assertGreater(p1["stop"],p0["stop"])
        self.assertEqual((p1["qty"],p1["cost"]),(p0["qty"],p0["cost"]))
        self.assertEqual(p1["protection_sequence"],2)
        self.assertEqual(self.sweep(execution_contract=approved)["new_receipts"],0)
        # A lost ACK cannot repeat or remove the migrated stop.
        post,accepted,sent=self.lossy_post()
        args=dict(journal=self.j,series_id=SERIES,ack_file=self.ack,
            token="test-only-not-credential-00000000",post=post,
            _released_cloud_sync_capability=sync._RELEASED_CLOUD_SYNC_NATIVE_OWNER)
        with self.assertRaises(sync.TransientCloudReceiptAckUnavailable):sync.sync_once(**args)
        self.assertEqual(position()["stop"],p1["stop"])
        sync.sync_once(**args);self.assertEqual(sent[0],sent[1]);self.assertEqual(len(accepted),1)
        self.when+=timedelta(minutes=10)
        self.witnessed_fixture(A,[A[4]*k for k in (1.32,1.33,1.34,1.35)])
        self.quotes["ALGOEUR"]={"bid":A[4]*1.351,"ask":A[4]*1.352}
        rollback=self._migration_contract(old,(self.when-timedelta(minutes=1)).isoformat(),new_hash,approval="b")
        self.assertEqual(self.sweep(execution_contract=rollback)["new_receipts"],1)
        p2=position()
        self.assertEqual(p2["protection_policy_sha256"],old_hash)
        self.assertGreaterEqual(p2["stop"],p1["stop"])
        self.assertEqual(p2["protection_sequence"],3)
        self.assertEqual((p2["qty"],p2["cost"]),(p0["qty"],p0["cost"]))
        self.assertEqual(immutable,{n:hashlib.sha256((self.j/n).read_bytes()).hexdigest() for n in immutable})
        self.ack_all();self.when+=timedelta(seconds=5)
        self.quotes["ALGOEUR"]={"bid":p2["stop"]*.98,"ask":p2["stop"]*.981}
        self.assertEqual(self.sweep()["open_positions_after"],0)
        self.assertEqual(self.sweep()["new_receipts"],0)
        inv=pos.position_inventory(self.j,SERIES,self.ack);self.assertFalse(inv["conflicts"])
        self.assertEqual(inv["accounting"][A[0]]["current_stop_eur"],p2["stop"])
        self.assertEqual(inv["accounting"][A[0]]["remaining_qty"],0)

    def test_migration_partial_exit_chronology_and_tamper_hold(self):
        self.fill(A);self.ack_all()
        self.when=journal.clock(A[3])+timedelta(minutes=10)
        old=self.exit_policy(A)
        self.witnessed_fixture(A,[A[4]*k for k in (1.12,1.13,1.14,1.15)])
        self.quotes["ALGOEUR"]={"bid":A[4]*1.151,"ask":A[4]*1.152}
        self.assertEqual(self.sweep(execution_contract=self._migration_contract(old,self.clock()))["new_receipts"],1)
        self.ack_all()
        before=pos.position_inventory(self.j,SERIES,self.ack)["positions"][A[0]]
        self.when+=timedelta(minutes=10)
        self.witnessed_fixture(A,[A[4]*1.25]*4)
        self.quotes["ALGOEUR"]={"bid":A[4]*1.251,"ask":A[4]*1.252}
        new={**old,"break_even_r":100}
        contract=self._migration_contract(new,(self.when-timedelta(minutes=1)).isoformat(),
                                           before["protection_policy_sha256"],approval="a")
        self.assertEqual(self.sweep(execution_contract=contract)["new_receipts"],1)
        inv=pos.position_inventory(self.j,SERIES,self.ack)
        self.assertFalse(inv["conflicts"])
        after=inv["positions"][A[0]]
        self.assertEqual(after["stop"],before["stop"])
        self.assertAlmostEqual(after["qty"],before["qty"]*.6)
        self.assertAlmostEqual(after["cost"],before["cost"]*.6)
        self.assertIsNotNone(after["partial"])
        self.assertEqual(self.sweep(execution_contract=contract)["new_receipts"],0)
        # Corrupt only a disposable copy of a migration receipt; the fold
        # must quarantine it even though the event ID is unchanged.
        receipt=after["partial"]
        target=self.j/(pos.event_id(receipt)+".json")
        raw=target.read_bytes()
        corrupt=json.loads(raw)
        corrupt["data"]["exit_policy_migration"]["previous_exit_policy_sha256"]="0"*64
        target.write_text(json.dumps(corrupt),encoding="utf-8")
        self.assertIn(A[0],pos.position_inventory(self.j,SERIES,self.ack)["conflicts"])
        target.write_bytes(raw)
        self.assertFalse(pos.position_inventory(self.j,SERIES,self.ack)["conflicts"])


if __name__ == "__main__": unittest.main()
