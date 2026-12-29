"""Offline release-owner WAIT->fresh free P4 integration; never calls an API."""
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from paper_evaluator import evaluate
from paper_evaluator import v3_paper_minipc_selective_tick_v1 as native
from paper_evaluator import v3_paper_position_protection_v1 as positions
from paper_evaluator.v3_experimental_paper_journal_v1 import make_receipt, store_receipt_explicitly
from paper_evaluator.v3_paper_wait_observer_v1 import candidate_receipts
from tests.test_rule_based_paper_decision_v1 import fixture, iso, source_fixture

SERIES="PAPER-V3-20261106T190000Z"

class WaitNativeFreshRuleTests(unittest.TestCase):
    def exercise(self, *, cash=800, current_spread=0.1, current_volume=2.2, matched_spread=None,
                 stale=False, minute_watch=False, source_context=False):
        now=datetime.fromisoformat(iso(0).replace("Z","+00:00"))
        parent_at=(now-timedelta(minutes=11)).isoformat()
        parent_decision=(now-timedelta(minutes=2 if minute_watch else 10)).isoformat()
        base,quote,context,_,_=fixture(volume=current_volume,atr=2.2)
        if source_context:
            base,quote,context,_,_=source_fixture()
            parent_decision=iso(-90)
            context["source_assisted_entry"]["reaction_at_utc"]=iso(-100)
        pair=base["pair"]
        parent=dict(base,candidate_id="WAIT-PARENT-ORIGINAL",entry_origin="SCANNER",
                    event_time_utc=parent_at)
        # 5m bar closes after the original WAIT, not the previously observed bar.
        coin=context["candidate_entry_evidence"]
        quote.update(pair=pair,observed_at_utc=iso(-2),spread_pct=current_spread,
                     bid=100*(200-current_spread)/(200+current_spread))
        meta=dict(context["kraken_pair_metadata"],pair=pair,spot=True,quote="EUR",
                  minimum_order_passed=True,observed_at_utc=iso(-1))
        if stale: meta["observed_at_utc"]=iso(-500)
        rows=[
            ("SCANNER_CAPTURE","SEEN","FIRST",{"candidate_origin":"SCANNER"}),
            ("FULL_REVIEW_ELIGIBILITY","PASS","FIRST",{}),
            ("FULL_REVIEW_ELIGIBILITY","PASS","FRESHRECHECK",{}),
            ("MODEL_REQUEST","SKIP","FRESHRECHECK",{"source_status":"FREE_RULE_V3_P4_NO_MODEL",
                "model_http_attempts_reserved":0}),
            ("P4_VALIDATION","WAIT","FRESHRECHECK",{"p4_decision":"WAIT",
                "p4_completed_at_utc":parent_decision,"rule_based_primary":True,
                "model_http_requests":0}),
            ("WAIT_WATCH","WAIT","FRESHRECHECK",{"raw_wait_ttl_minutes":30,
                "raw_watch_conditions":[
                 {"metric":"closed_5m_close_eur","op":">=","value":99.8},
                 {"metric":"closed_5m_volume_ratio_5","op":">=","value":2.0},
                 {"metric":"spread_pct","op":"<=","value":0.2}]})
        ]
        if source_context:
            rows[2][-1]["market_phase_evidence"]={"source_assisted_entry":context["source_assisted_entry"]}
        if minute_watch:
            rows[-1][-1]["raw_watch_conditions"]=[
                {"metric":"closed_1m_close_eur","op":">=","value":99.8},
                {"metric":"spread_pct","op":"<=","value":0.35}]
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            journal,capture,budget,ack=(root/x for x in ("journal","capture","budget","ack"))
            for d in (journal,capture,budget,ack):d.mkdir()
            ack_file=ack/"ack.json"
            for phase,result,key,data in rows:
                store_receipt_explicitly(journal,make_receipt(series_id=SERIES,
                    revision=native.REVISION,candidate_id=parent["candidate_id"],pair=pair,
                    event_time_utc=parent_at,known_at_utc=parent_decision,
                    phase=phase,result=result,event_key=key,data=data))
            if matched_spread is not None:
                from paper_evaluator.v3_paper_wait_observer_v1 import observe_wait
                observe_wait(journal=journal,series_id=SERIES,candidate_id=parent["candidate_id"],
                    snapshot={"pair":pair,"observed_at_utc":iso(-12),"known_at_utc":iso(-5),
                              "closed_5m_end_utc":coin["frames"]["5"]["last_closed_bar_end_utc"],
                              "values":{"closed_5m_close_eur":99.9,"closed_5m_volume_ratio_5":2.2,
                                        "spread_pct":matched_spread}},now_at_utc=iso(-5),
                    native_review_enabled=True)
            cloud={"series_id":SERIES,"status":"active","observed_at_utc":iso(0),
                   "paper_budget":{"kind":"PAPER_APP_BUDGET_V1","series_id":SERIES,
                       "read_at":iso(0),"currency":"EUR","amount_eur":cash,
                       "source":"OWNER_CONFIGURED_PAPER","real_money":False}}
            kwargs=dict(candidate=parent,series_id=SERIES,journal=journal,capture_dir=capture,
                model_reservations=budget,ack_file=ack_file,
                expected_repo_sha="a"*40,expected_bundle_sha256="b"*64,
                expected_strategy_sha256="c"*64,read_active_series=lambda _:cloud,
                clock_now=lambda:iso(0),capture=lambda **kw:{
                    "status":"CLOSED_KRAKEN_1M_SNAPSHOT_SAVED","count":1},
                fetch=lambda *_:coin,ticker=lambda *_:quote,require_shared_paper_budget=True)
            with patch.object(native,"_require_released_paper_cloud",return_value=cloud), \
                 patch("paper_evaluator.v3_p3_ab_five_bounded_research.verified_spot_metadata",return_value=meta), \
                 patch.object(evaluate,"http_json",side_effect=AssertionError("unexpected HTTP")):
                out=native.released_paper_followup_tick_once(**kwargs)
                again=native.released_paper_followup_tick_once(**kwargs)
            data=[json.loads(p.read_text()) for p in journal.glob("*.json")]
            fills=[r for r in data if r["phase"]=="PAPER_FILL"]
            self.assertLessEqual(len(fills),1)
            self.assertFalse(any(r["phase"]=="MODEL_RESPONSE" for r in data))
            self.assertFalse(list(budget.iterdir()))
            self.assertEqual(len([r for r in candidate_receipts(journal,SERIES,parent["candidate_id"])
                                  if r["phase"]=="P4_VALIDATION"]),1)
            self.assertFalse(again.get("paper_entry_receipt_verified_local",False))
            if fills:
                child=positions.candidate_capture(capture,SERIES,fills[0]["candidate_id"],pair,
                                                 fills[0]["event_time_utc"])
                self.assertEqual(child["entry_origin"],"WAIT_RECHECK")
                self.assertEqual(child["reentry_parent_candidate_id"],parent["candidate_id"])
                self.assertTrue(native.plan_canary_resume(candidate=child,series_id=SERIES,
                    journal=journal,model_reservations=budget,ack_file=ack_file,
                    _released_planner_capability=native._RELEASED_TICK_AFTER_LIVE_CLOUD_LOCK,
                    _position_protection_only=True)["can_tick"])
                inv=positions.position_inventory(journal,SERIES,ack_file)
                self.assertIn(child["candidate_id"],inv["positions"])
                # If existing retention subsequently moves the parent to
                # Mistral, current position protection must not depend on it.
                for path in journal.glob("*.json"):
                    if json.loads(path.read_text())["candidate_id"]==parent["candidate_id"]:
                        path.unlink()  # isolated temporary test fixture only
                self.assertTrue(native.plan_canary_resume(candidate=child,series_id=SERIES,
                    journal=journal,model_reservations=budget,ack_file=ack_file,
                    _released_planner_capability=native._RELEASED_TICK_AFTER_LIVE_CLOUD_LOCK,
                    _position_protection_only=True)["can_tick"])
            return out,fills,data

    def test_matched_wait_can_buy_once_via_real_p4_and_restart_protection(self):
        out,fills,_=self.exercise()
        self.assertTrue(out.get("paper_entry_receipt_verified_local"),out)
        self.assertEqual(len(fills),1)

    def test_new_minute_wait_can_buy_before_next_five_minute_close(self):
        out,fills,data=self.exercise(minute_watch=True)
        self.assertEqual(len(fills),1,out)
        matches=[r for r in data if r["phase"]=="WAIT_RECHECK" and r["result"]=="PASS"]
        self.assertEqual(len(matches),1)
        self.assertIn("watch_closed_1m_end_utc",matches[0]["data"])

    def test_wait_child_uses_actual_parent_p4_review_context(self):
        out,fills,data=self.exercise(minute_watch=True,source_context=True)
        self.assertEqual(len(fills),1,out)
        p4=next(r for r in data if r["phase"]=="P4_VALIDATION" and r["candidate_id"]==fills[0]["candidate_id"])
        self.assertEqual(p4["data"]["p4_reason_codes"],["RULE_V3_SOURCE_CONTEXT_RESEARCH_PASS"])

    def test_actual_budget_and_current_market_remain_required(self):
        for opts in (dict(cash=0),dict(current_spread=0.25,matched_spread=0.1),
                     dict(current_volume=1.5,matched_spread=0.1),dict(stale=True),
                     dict(current_spread=0.25),dict(current_volume=1.5)):
            with self.subTest(**opts):
                out,fills,_=self.exercise(**opts)
                self.assertFalse(fills,out)

    def test_verified_small_cash_funds_only_risk_sized_paper_scout(self):
        out,fills,data=self.exercise(cash=10)
        self.assertEqual(len(fills),1,out)
        d=fills[0]["data"]
        self.assertLess(d["paper_entry_qty"]*d["paper_entry_ask_eur"]+d["paper_entry_fee_eur"],10)
        self.assertGreater(d["paper_entry_qty"],0)
        self.assertEqual(d["market_phase_evidence"]["adaptive_allocation"]["kind"],"R7_ADAPTIVE_SCOUT_ALLOCATION_V1")

    def test_spread_improves_on_same_closed_bar_without_duplicate_fill(self):
        out,fills,_=self.exercise(matched_spread=0.25)
        self.assertEqual(len(fills),1,out)

if __name__=="__main__":unittest.main()
