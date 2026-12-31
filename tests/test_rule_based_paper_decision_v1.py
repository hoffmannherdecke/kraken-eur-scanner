"""Closed-candle free-paper rule regressions; never touch OpenAI or Kraken."""
import copy
import unittest
from datetime import datetime, timezone, timedelta
from unittest.mock import patch

from paper_evaluator import evaluate
from paper_evaluator.rule_based_paper_decision_v1 import assess

NOW = datetime(2026,11,6,20,0,0,tzinfo=timezone.utc)


def iso(seconds):
    return (NOW+timedelta(seconds=seconds)).isoformat().replace("+00:00","Z")


def fixture(*,volume=1.5,c1=100.0,c5=99.9,c15=99.4,atr=2.0):
    candidate = {
        "candidate_id": "20261106-195800-BTC-EUR-r12",
        "event_time_utc": iso(-120), "action": "REVIEW_ONLY_NOT_ORDER",
        "pair": "BTC/EUR", "altname": "XBTEUR"
    }
    quote = {"ask":100.0,"bid":99.9,"last":99.9,"spread_pct":0.1}
    def frame(interval, close, age, **extra):
        return dict(status="VALID",interval_min=interval,
                    closed_close_eur=close,last_closed_bar_end_utc=iso(-age),
                    volume_ratio_prior_5=volume,**extra)
    evidence = {
        "kind": "SUCCESSOR_COIN_ENTRY_EVIDENCE_V1",
        "pair": "BTC/EUR", "status": "COMPLETE",
        "observed_at_utc": iso(-12), "known_at_utc": iso(-5),
        "frames": {
            "1": frame(1,c1,60,volume_ratio_status="VALID",closed_volume_base=10.),
            "5": frame(5,c5,300,closed_high_eur=100.0),
            "15": frame(15,c15,900,atr14_eur=atr,recent_8bar_low_eur=97.0)
        }
    }
    context = {"kraken_pair_metadata":{"available":True,"status":"online",
                "ordermin":"0.01","costmin":"0.45"},
               "candidate_entry_evidence":evidence}
    spec = {"real_money_actions_enabled":False,
            "entry":{"scout_notional_eur":50,"stage2_notional_eur":50}}
    control = {"real_money_actions_enabled":False,"series_id":"PAPER-V2R4-test",
               "target_completed_paper_trades":20}
    return candidate,quote,context,spec,control


def source_fixture(name="news_sentiment",scope="market"):
    args=fixture(volume=1.0,c1=99.8,c5=100.1,c15=99.4,atr=2.0)
    frames=args[2]["candidate_entry_evidence"]["frames"]
    frames["1"].update(closed_short_returns_pct={"1":0.25,"2":0.5,"5":0.6},
                       volume_ratio_prior_5=1.4,volume_ratio_status="VALID",closed_volume_base=10.0)
    frames["5"]["closed_low_eur"]=98.7
    args[2]["source_assisted_entry"]={"pair":"BTC/EUR","reaction_at_utc":iso(-15),
        "short_returns_pct":{"ret1m":0.4,"ret2m":0.5},"market_up_windows":["ret1m"],
        "hints":[{"name":name,"scope":scope,"pairs":[] if scope=="market" else ["BTC/EUR"],
          "source_owner":"FIXTURE","source_id":"fixture-source","hint_id":"fixture-hint",
          "observed_at_utc":iso(-180),"known_at_utc":iso(-170),"event_at_utc":iso(-165)}]}
    return args


class FreeRuleTests(unittest.TestCase):
    def test_recent_first_acknowledged_loss_decays_without_double_counting(self):
        from paper_evaluator.rule_based_paper_decision_v1 import economic_history_penalty
        from paper_evaluator.v3_paper_position_protection_v1 import economic_inventory_context
        inv={"accounting":{"loss":{"pair":"AEVO/EUR","position_status":"CLOSED",
            "trade_cloud_acked":True,"last_transition_at_utc":iso(-3600),
            "buy_cost_eur":20,"realized_net_pnl_eur":-1.14}}}
        ctx=economic_inventory_context(inv,"AEVO/EUR",iso(0))
        self.assertAlmostEqual(ctx["economic_history"]["recent_episode_ages_hours"][0],1.)
        initial=economic_history_penalty(ctx,"AEVO/EUR")
        self.assertGreater(initial,0.)
        ctx["economic_history"]["recent_episode_ages_hours"]=[12.]
        self.assertLess(economic_history_penalty(ctx,"AEVO/EUR"),initial)
        ctx["economic_history"]["recent_episode_ages_hours"]=[24.]
        self.assertEqual(economic_history_penalty(ctx,"AEVO/EUR"),0.)
        self.assertEqual(economic_history_penalty(ctx,"OTHER/EUR"),0.)
        inv["accounting"]["loss"]["trade_cloud_acked"]=False
        self.assertEqual(economic_history_penalty(economic_inventory_context(inv,"AEVO/EUR",iso(0)),"AEVO/EUR"),0.)

    def test_adverse_followup_can_temper_current_positive_entry(self):
        from paper_evaluator.rule_based_paper_decision_v1 import economic_followup_feedback
        ctx={"economic_history":{"pair":"BTC/EUR","followup_episode_returns":{"REJECT":[[-3.,-1.]]*6}}}
        self.assertLess(economic_followup_feedback(ctx,"BTC/EUR",.8,1.56)[0],0.)
        self.assertEqual(economic_followup_feedback(ctx,"BTC/EUR",.8,1.56,position=True)[0],0.)
        ctx["economic_history"]["followup_episode_returns"]["REJECT"]=[[5.,-.2]]*6
        self.assertEqual(economic_followup_feedback(ctx,"BTC/EUR",-.8,1.56)[0],0.)

    def test_witnessed_continuation_is_executable_without_waiting_for_old_low(self):
        args=fixture(volume=2.,atr=1.)
        frames=args[2]["candidate_entry_evidence"]["frames"]
        frames["1"]["closed_short_returns_pct"]={"1":.1,"2":.4,"5":1.2}
        frames["5"].update(closed_low_eur=97.,prior_5_closed_high_eur=99.)
        frames["15"].update(recent_8bar_low_eur=92.,economic_horizons={
            "60":{"return_pct":6.,"efficiency":.8,"range_pct":8.,"support_eur":92.,"resistance_eur":98.},
            "240":{"return_pct":8.,"efficiency":.7,"range_pct":10.,"support_eur":90.,"resistance_eur":99.}})
        def decide(a):
            return assess(*a,decision_at_utc=iso(0),v3_paper_entry_profile=True)
        result=decide(args)
        self.assertEqual(result["decision"],"BUY_SCOUT")
        self.assertEqual(result["stop_eur"],97.)
        self.assertEqual(result["economic_evidence"]["stop_basis"],"ORIGINAL_CLOSED_BREAKOUT_STRUCTURE")
        self.assertEqual(result["expected_remaining_move_pct"],8.)
        self.assertTrue(result["economic_evidence"]["witnessed_continuation"]["not_a_forecast"])
        for variant in ("unbroken_resistance","weak_trend","expensive_quote","negative_short_response"):
            with self.subTest(variant=variant):
                changed=copy.deepcopy(args)
                frame=changed[2]["candidate_entry_evidence"]["frames"]
                if variant=="unbroken_resistance": frame["5"]["prior_5_closed_high_eur"]=101.
                if variant=="weak_trend": frame["15"]["economic_horizons"]["60"]["return_pct"]=-1.
                if variant=="expensive_quote": changed[1]["spread_pct"]=.4
                if variant=="negative_short_response": frame["1"]["closed_short_returns_pct"]["5"]=-1.
                self.assertNotEqual(decide(changed)["decision"],"BUY_SCOUT")

    def test_repeat_entry_requires_new_evidence_and_economic_improvement(self):
        from paper_evaluator.rule_based_paper_decision_v1 import renewed_pair_opportunity
        from paper_evaluator.v3_paper_position_protection_v1 import economic_inventory_context
        eco={"gross_scenario_pct":4.6272,"opportunity_quality":{"scenario_net_pct":3.144,
             "scenario_downside_pct":3.889,"scenario_reward_risk":.8084,"scenario_rank":1.2449},
             "entry_horizon_snapshot":{"last_closed_at_utc":iso(-600)}}
        fill={"pair":"UNI/EUR","known_at_utc":iso(-240),"data":{
             "paper_entry_ask_eur":4.7134,"validated_stop_eur":4.6,"market_phase_evidence":eco}}
        inv={"accounting":{"first":{"pair":"UNI/EUR","position_status":"OPEN","remaining_cost_eur":137.0675}},
             "positions":{"first":{"fill":fill,"cost":137.0675,"qty":28.9069461535,"stop":4.6}},"by":{}}
        context=economic_inventory_context(inv,"UNI/EUR",iso(0))
        frames={"15":{"last_closed_bar_end_utc":iso(-600)},"5":{"last_closed_bar_end_utc":iso(-120)}}
        same={"gross_scenario_pct":4.6272,"opportunity_quality":{"scenario_net_pct":3.0697,
              "scenario_downside_pct":3.9737,"scenario_reward_risk":.7725,"scenario_rank":1.0899}}
        def check(e,ask=4.7139,stop=4.6):
            return renewed_pair_opportunity(context,e,frames,ask=ask,stop=stop,spread=.1975,now=NOW)
        self.assertFalse(check(same)["eligible"])
        better=copy.deepcopy(same)
        better["opportunity_quality"].update(scenario_net_pct=3.6,scenario_downside_pct=3.5,
            scenario_reward_risk=3.6/3.5,scenario_rank=1.5)
        self.assertFalse(check(better)["eligible"])  # no new fact
        self.assertTrue(check(better,ask=4.69)["eligible"])  # renewed closed pullback
        self.assertFalse(check(same,ask=4.69)["eligible"])  # cheap alone isn't sufficient
        frames["15"]["last_closed_bar_end_utc"]=iso(-60)
        self.assertTrue(check(better,stop=4.64)["eligible"])  # new higher original structure
        less_upside=copy.deepcopy(better)
        less_upside["opportunity_quality"].update(scenario_net_pct=2.9,scenario_downside_pct=2.5,
            scenario_reward_risk=2.9/2.5)
        self.assertTrue(check(less_upside,stop=4.64)["eligible"])  # reduced risk outweighs lower upside
        frames["15"]["last_closed_bar_end_utc"]=iso(-600)
        inv["accounting"]["first"].update(position_status="CLOSED",remaining_cost_eur=0.,
            trade_cloud_acked=True,last_transition_at_utc=iso(-60),buy_cost_eur=137.0675,realized_net_pnl_eur=-1.)
        inv["positions"]={}; inv["by"]={"first":[{**fill,"phase":"PAPER_FILL"}]}
        context=economic_inventory_context(inv,"UNI/EUR",iso(0))
        self.assertFalse(check(same)["eligible"])  # closed and same original signal
        frames["15"]["last_closed_bar_end_utc"]=iso(0)
        self.assertTrue(check(better,stop=4.64)["eligible"])

    def test_admitted_same_pair_repeat_is_rejected_by_p4_not_just_by_sizing(self):
        args=fixture(volume=2.,atr=1.)
        frames=args[2]["candidate_entry_evidence"]["frames"]
        frames["1"]["closed_short_returns_pct"]={"1":.1,"2":.4,"5":1.2}
        frames["5"].update(closed_low_eur=97.,prior_5_closed_high_eur=99.)
        frames["15"].update(recent_8bar_low_eur=92.,economic_horizons={
            "60":{"return_pct":6.,"efficiency":.8,"range_pct":8.,"support_eur":92.,"resistance_eur":98.},
            "240":{"return_pct":8.,"efficiency":.7,"range_pct":10.,"support_eur":90.,"resistance_eur":99.}})
        result=assess(*args,decision_at_utc=iso(0),v3_paper_entry_profile=True)
        self.assertEqual(result["decision"],"BUY_SCOUT")
        q=result["economic_evidence"]["opportunity_quality"]
        args[2]["economic_history"]={"pair":"BTC/EUR","pair_open_positions":1,"prior_pair_entries":{"OPEN":{
           "entry_at_utc":iso(-120),"ask_eur":100.,"stop_eur":97.,
           "scenario_gross_pct":8.,"scenario_net_pct":q["scenario_net_pct"],
           "scenario_downside_pct":q["scenario_downside_pct"],"scenario_reward_risk":q["scenario_reward_risk"],
           "scenario_rank":q["scenario_rank"],"positive_source_ids":[]}}}
        repeat=assess(*args,decision_at_utc=iso(0),v3_paper_entry_profile=True)
        self.assertEqual(repeat["decision"],"REJECT")
        self.assertIn("RULE_PAIR_ENTRY_NOT_NEW_OR_IMPROVED",repeat["reason_codes"])

    def test_sustained_trend_does_not_need_a_fresh_breakout(self):
        from paper_evaluator.rule_based_paper_decision_v1 import witnessed_continuation
        args=fixture(volume=2.,atr=1.)
        evidence=args[2]["candidate_entry_evidence"]
        frames=evidence["frames"]
        frames["1"]["closed_short_returns_pct"]={"1":.1,"2":.4,"5":1.2}
        frames["5"].update(closed_low_eur=97.,prior_5_closed_high_eur=101.)
        frames["15"].update(closed_low_eur=97.,recent_8bar_low_eur=97.,economic_horizons={
            "60":{"return_pct":1.,"efficiency":.3,"resistance_eur":98.},
            "240":{"return_pct":8.,"efficiency":.8,"resistance_eur":99.}})
        observed=witnessed_continuation(evidence,ask=100.,bid=99.9,costs=1.5)
        self.assertEqual(observed["mode"],"SUSTAINED_ORIGINAL_STRUCTURE")
        self.assertEqual(observed["invalidation_eur"],97.)
        self.assertEqual(observed["scenario_pct"],8.)
        frames["15"]["recent_8bar_low_eur"]=94.
        self.assertIsNone(witnessed_continuation(evidence,ask=100.,bid=99.9,costs=1.5))

    def test_admitted_size_uses_owner_range_only_with_verified_capacity(self):
        from paper_evaluator.rule_based_paper_decision_v1 import adaptive_scout_allocation
        context={"economic_history":{"pair":"BTC/EUR","trade_ack_complete":True,
                 "spendable_cash_eur":60.,"budget_eur":800.}}
        def size(cap):
            return adaptive_scout_allocation(context=context,pair="BTC/EUR",ask=100.,stop=97.,
                 net_rr=1.,evidence={"opportunity_quality":{"qualified":True,"scenario_rank":1.},
                 "entry_liquidity_capacity_eur":cap},metadata={"ordermin":.01,"costmin":1.})
        result=size(50.)
        self.assertEqual(result["scout_eur"],45.)
        self.assertLessEqual(result["stop_risk_eur"],result["reference_risk_eur"])
        self.assertEqual(size(39.)["scout_eur"],0.)
        context["economic_history"]["spendable_cash_eur"]=39.
        self.assertEqual(size(50.)["scout_eur"],0.)

    def test_intermediate_barriers_need_observed_continuation(self):
        from paper_evaluator.rule_based_paper_decision_v1 import _entry_economics
        candidate,quote,ctx,_,_=fixture()
        evidence=ctx["candidate_entry_evidence"]
        f=evidence["frames"]
        f["15"]["economic_horizons"]={
            "30":{"return_pct":1.,"efficiency":.8,"range_pct":2.,"support_eur":97.,"resistance_eur":103.},
            "60":{"return_pct":-.5,"efficiency":.1,"range_pct":7.,"support_eur":95.,"resistance_eur":107.},
            "240":{"return_pct":-4.,"efficiency":.5,"range_pct":15.,"support_eur":92.,"resistance_eur":112.}}
        weak,_,audit=_entry_economics({},evidence,candidate,NOW,100.,2.5,1.56)
        self.assertGreaterEqual(weak,3.)
        self.assertLess(weak,5.)
        # Genuine closed-bar break and volume plus intact broad trend can
        # justify farther opportunity without any stop or cost relaxation.
        for key in ("60","240"):
            f["15"]["economic_horizons"][key].update(return_pct=7.,efficiency=.95,range_pct=8.)
        f["5"].update(closed_close_eur=100.,prior_5_closed_high_eur=98.,volume_ratio_prior_5=4.)
        strong,_,audit=_entry_economics({},evidence,candidate,NOW,100.,2.5,1.56)
        self.assertGreater(strong,weak)
        self.assertLessEqual(strong,10.)

    def test_optional_followup_sampling_is_bounded_and_preserves_final(self):
        from paper_evaluator.v3_paper_position_protection_v1 import preserve_economic_6h_sample
        data={"rule_based_primary":True,"total_cost_pct":1.56,"market_phase_evidence":{
            "combined_score":.5,"gross_scenario_pct":6.,"structural_stop_eur":97.,
            "comparison_input":{"status":"CAPTURED","fresh_ticker":{"ask":100.,"spread_pct":.2},"entry_evidence":{"status":"COMPLETE"}}}}
        def row(i):
            return {"phase":"P4_VALIDATION","result":"REJECT","candidate_id":"case-"+str(i),
                    "event_time_utc":iso(-6*3600-1800),"data":data}
        chosen=[row(i) for i in range(400) if preserve_economic_6h_sample([row(i)],NOW)]
        self.assertEqual(len(chosen),400)
        self.assertTrue(preserve_economic_6h_sample([chosen[0]],NOW-timedelta(hours=4)))
        self.assertTrue(preserve_economic_6h_sample([chosen[0],{"phase":"FOLLOWUP_6H","result":"CENSORED"}],NOW))
        self.assertFalse(preserve_economic_6h_sample([chosen[0]]+[{"phase":f"FOLLOWUP_{h}H","result":"CENSORED"} for h in (6,24,72)],NOW))
        self.assertFalse(preserve_economic_6h_sample([chosen[0]],NOW+timedelta(hours=73)))

    def test_qualified_research_changes_allocation_without_weakening_hard_risk(self):
        from paper_evaluator.rule_based_paper_decision_v1 import adaptive_scout_allocation
        context={"economic_history":{"pair":"BTC/EUR","trade_ack_complete":True,
                 "spendable_cash_eur":800.,"budget_eur":800.}}
        kwargs=dict(context=context,pair="BTC/EUR",ask=100.,stop=97.,net_rr=1.5,
                    metadata={"ordermin":.001,"costmin":.5})
        neutral=adaptive_scout_allocation(**kwargs,evidence={})
        positive=adaptive_scout_allocation(**kwargs,evidence={"research_contributions":{"onchain_h8":.10}})
        negative=adaptive_scout_allocation(**kwargs,evidence={"research_contributions":{"derivatives_h2":-.15}})
        self.assertGreater(positive["scout_eur"],neutral["scout_eur"])
        self.assertLess(negative["scout_eur"],neutral["scout_eur"])
        for allocation in (positive,negative,neutral):
            self.assertLessEqual(allocation["stop_risk_eur"],allocation["reference_risk_eur"])

    def test_prospective_research_stop_first_and_costs(self):
        from paper_evaluator.v3_paper_missed_opportunity_followup_v1 import research_replay
        rows=[{"phase":"P4_VALIDATION","result":"REJECT","data":{"market_phase_evidence":{
            "r7_opportunity_class":"TREND","structural_stop_eur":97.,
            "gross_scenario_pct":6.,"comparison_input":{"status":"CAPTURED",
                "entry_evidence":{"status":"COMPLETE"},"decision_at_utc":iso(0),
                "fresh_ticker":{"ask":100.}}}}}]
        bars=[{"start_at_utc":iso(-60),"open":50.,"high":110.,"low":49.,"close":100.},
              {"start_at_utc":iso(60),"open":100.,"high":110.,"low":96.,"close":109.}]
        replay=research_replay(rows,bars)
        self.assertTrue(replay["simulated_only"])
        self.assertLess(replay["stop_first_net_pct"],-3.)
        self.assertEqual(replay["stop_first_net_pct"],replay["target_or_stop_net_pct"])
        self.assertIsNone(research_replay(rows,bars[:1]))
        rows[0]["data"]["market_phase_evidence"]["gross_scenario_pct"]=0.
        control=research_replay(rows,bars)
        self.assertEqual(control["stop_first_net_pct"],control["target_or_stop_net_pct"])
        rows[0]["data"]["market_phase_evidence"]["structural_stop_eur"]=95.
        self.assertIsNotNone(research_replay(rows,bars))  # inclusive 5% boundary

    def test_research_virtual_portfolios_respect_cash_and_never_book_paper(self):
        import runpy
        from pathlib import Path
        api=runpy.run_path(str(Path(__file__).resolve().parents[1]/"tools/r7_strategy/R7-Paper-Wirtschaftsreplay.py"))
        witness={"economic_context":{"economic_history":{"budget_eur":11}},
                 "pair_metadata":{"ordermin":.001,"costmin":.5}}
        p4={"phase":"P4_VALIDATION","result":"REJECT",
            "data":{"market_phase_evidence":{"comparison_input":witness}}}
        simulated={"kind":"R7_RESEARCH_REPLAY_V1","simulated_only":True,
                   "entry_ask_eur":100.,"original_stop_eur":97.,"scenario_gross_pct":7.,
                   "all_in_cost_pct":1.5,"entry_at_utc":iso(0),
                   "stop_first":{"exit_at_utc":iso(3600),"exit_bid_eur":98.},
                   "target_or_stop":{"exit_at_utc":iso(1800),"exit_bid_eur":107.}}
        follow={"phase":"FOLLOWUP_6H","result":"MATURE_COMPLETE",
                "data":{"path_contiguous_1m_verified":True,"r7_research_replay":simulated}}
        grouped={"a":[("p1",p4),("f1",follow)],"b":[("p2",p4),("f2",follow)]}
        report=api["prospective_research_portfolios"](grouped,{"p1","f1","p2","f2"})
        arms=report["horizons"]["FOLLOWUP_6H"]["budgets"][0]["arms"]
        self.assertEqual(arms["STOP_FIRST"]["scouts_skipped_for_cash"],1)
        self.assertLess(arms["STOP_FIRST"]["realized_net_eur"],0.)
        self.assertGreater(arms["TARGET_OR_STOP"]["realized_net_eur"],0.)
        self.assertFalse(report["profitability_proven"])

    def test_latest_capture_navigation_does_not_change_full_history(self):
        from paper_evaluator.v3_paper_minipc_closed_1m_capture_v1 import OriginalCaptureCatalog
        from pathlib import Path
        catalog=OriginalCaptureCatalog(Path("example"))
        catalog.by_pair={"BTC/EUR":[(NOW-timedelta(minutes=2),"a"),(NOW,"b")],
                         "ETH/EUR":[(NOW,"c")]}
        self.assertEqual(len(list(catalog.paths(NOW-timedelta(minutes=4),NOW))),3)
        latest=list(catalog.paths(NOW-timedelta(minutes=4),NOW,latest_only=True))
        self.assertEqual({p.name for p in latest},{"b.json","c.json"})

    def test_refresh_status_without_verified_event_is_not_invalid_signal(self):
        from paper_evaluator.v3_paper_context_bridge_v1 import fuse_existing_sources
        result=fuse_existing_sources({"polymarket_h11":{"public_refresh":{"providers":{"crypto":"OK"}}}},
            decision_at_utc=iso(0),pair="BTC/EUR")
        self.assertEqual(result["sources"]["polymarket_h11"]["state"],"NOT_AVAILABLE")

    def test_empirical_admission_and_adverse_controls_with_selected(self):
        from paper_evaluator.rule_based_paper_decision_v1 import opportunity_quality
        ev={"r7_opportunity_class":"CATALYST","combined_score":0.}
        def q(control,selected,net=1.):
            return opportunity_quality({"economic_history":{"research_class_returns":{"CATALYST":control},
                "selected_class_returns":{"CATALYST":selected}}},ev,net_pct=net,downside_pct=3.,direction=True)
        self.assertFalse(q([],[])["qualified"])
        self.assertEqual(q([12.]*3,[])["economic_basis"],"UNCALIBRATED_PAPER_HYPOTHESIS")
        self.assertTrue(q([12.]*8,[])["qualified"])
        self.assertFalse(q([12.]*8,[],net=-.1)["qualified"])
        self.assertFalse(q([-4.]*8,[-3.]*8,net=6.)["qualified"])
        self.assertTrue(q([-4.]*8,[],net=6.)["qualified"])

    def test_direct_news_no_relative_volume_confirmation(self):
        args=fixture(volume=.3,c1=99.5,c5=100.1,c15=99.7,atr=2.5)
        f=args[2]["candidate_entry_evidence"]["frames"]["1"]
        f.update(volume_ratio_status="VALID",closed_volume_base=10.,volume_ratio_prior_5=.2,
            closed_short_returns_pct={"1":0.,"2":0.,"5":0.})
        args[2]["source_event_hints"]=[dict(name="news_sentiment",scope="coin",pairs=["BTC/EUR"],
            source_owner="OFFICIAL_PUBLIC_KRAKEN_EVENT_RSS",source_id="fixture",hint_id="fixture",
            economic_direction="POSITIVE",impact_mechanism="KRAKEN_SPOT_AVAILABILITY_EVENT",
            observed_at_utc=iso(-10),known_at_utc=iso(-9),event_at_utc=iso(-10))]
        self.assertEqual(assess(*args,decision_at_utc=iso(0),v3_paper_entry_profile=True)["decision"],"BUY_SCOUT")
        f["closed_volume_base"]=.01
        self.assertNotEqual(assess(*args,decision_at_utc=iso(0),v3_paper_entry_profile=True)["decision"],"BUY_SCOUT")

    def test_observed_entry_scenario_replaces_weak_theoretical_target(self):
        args=fixture(volume=.3,c1=99.5,c5=100.1,c15=99.7,atr=2.5)
        f=args[2]["candidate_entry_evidence"]["frames"]["1"]
        f.update(volume_ratio_status="VALID",closed_volume_base=10.,volume_ratio_prior_5=.2,
            closed_short_returns_pct={"1":0.,"2":0.,"5":0.})
        args[2]["source_event_hints"]=[dict(name="news_sentiment",scope="coin",pairs=["BTC/EUR"],
            source_owner="OFFICIAL_PUBLIC_KRAKEN_EVENT_RSS",source_id="fixture",hint_id="fixture",
            economic_direction="POSITIVE",impact_mechanism="KRAKEN_SPOT_AVAILABILITY_EVENT",
            observed_at_utc=iso(-10),known_at_utc=iso(-9),event_at_utc=iso(-10))]
        with patch("paper_evaluator.rule_based_paper_decision_v1._entry_economics",
                   return_value=(.4,0.,{"trend":0.,"market":0.,"horizons":{},"combined_score":0.})):
            args[2]["economic_history"]={"research_class_returns":{"CATALYST":[]}}
            self.assertNotEqual(assess(*args,decision_at_utc=iso(0),v3_paper_entry_profile=True)["decision"],"BUY_SCOUT")
            args[2]["economic_history"]["research_class_returns"]["CATALYST"]=[12.]*8
            result=assess(*args,decision_at_utc=iso(0),v3_paper_entry_profile=True)
            self.assertEqual(result["decision"],"BUY_SCOUT")
            self.assertEqual(result["economic_evidence"]["observed_net_scenario_basis"],"SHRUNK_ACKED_STOP_FIRST_RESEARCH_EPISODES")
            self.assertEqual(result["stop_eur"],97.)
            f["closed_volume_base"]=0.01
            self.assertNotEqual(assess(*args,decision_at_utc=iso(0),v3_paper_entry_profile=True)["decision"],"BUY_SCOUT")

    def test_direct_economic_impulse_before_technical_momentum(self):
        args=fixture(volume=.8,c1=99.5,c5=100.1,c15=99.7,atr=2.5)
        args[2]["candidate_entry_evidence"]["frames"]["1"].update(
            volume_ratio_status="VALID",closed_volume_base=10.,
            closed_short_returns_pct={"1":0.0,"2":0.0,"5":0.0})
        def decide():
            return assess(*args,decision_at_utc=iso(0),v3_paper_entry_profile=True)["decision"]
        self.assertEqual(decide(),"WAIT")
        hint=dict(name="smart_money_h10",scope="coin",pairs=["BTC/EUR"],
            source_owner="EXISTING_H10_HYPERLIQUID_PROSPECTIVE_CAPTURE",
            source_id="fixture",hint_id="fixture",economic_direction="POSITIVE",
            impact_mechanism="INDEPENDENT_WALLET_NET_POSITIONING",
            observed_at_utc=iso(-5),known_at_utc=iso(-4),event_at_utc=iso(-5))
        args[2]["source_event_hints"]=[hint]
        self.assertEqual(decide(),"BUY_SCOUT")
        for field,bad in (("economic_direction","NEGATIVE"),("pairs",["ETH/EUR"]),
                          ("known_at_utc",iso(5)),("source_owner","UNKNOWN")):
            old=hint[field]; hint[field]=bad
            self.assertNotEqual(decide(),"BUY_SCOUT")
            hint[field]=old

    def test_original_structure_not_shortened_even_with_positive_news(self):
        for structural,short in ((93.48,99.10),(91.22,99.27),(84.96,97.20)):
            args=fixture(volume=2.5,atr=2.2)
            frames=args[2]["candidate_entry_evidence"]["frames"]
            frames["15"]["recent_8bar_low_eur"]=structural
            frames["5"]["closed_low_eur"]=short
            frames["1"].update(closed_short_returns_pct={"1":.5,"2":.9,"5":1.4},
                volume_ratio_prior_5=3.,volume_ratio_status="VALID",closed_volume_base=10.)
            args[2]["source_event_hints"]=[dict(name="news_sentiment",scope="coin",pairs=["BTC/EUR"],
                source_owner="OFFICIAL_PUBLIC_SEC_RSS",source_id="fixture",hint_id="fixture",
                economic_direction="POSITIVE",impact_mechanism="OFFICIAL_COIN_ETF_REGULATORY_OUTCOME",
                observed_at_utc=iso(-10),known_at_utc=iso(-9),event_at_utc=iso(-10))]
            d=assess(*args,decision_at_utc=iso(0),v3_paper_entry_profile=True)
            self.assertEqual(d["decision"],"WAIT")
            self.assertEqual(d["reason_codes"],["RULE_STRUCTURAL_PULLBACK_REQUIRED"])
            self.assertIsNone(d["stop_eur"])
            self.assertEqual(d["economic_evidence"]["structural_stop_eur"],structural)
            self.assertEqual(d["watch_conditions"][0]["metric"],"ask_eur")

    def test_direct_qualified_news_poly_h10_can_each_change_entry_not_stop(self):
        for name,owner,mechanism in (
                ("news_sentiment","OFFICIAL_PUBLIC_SEC_RSS","OFFICIAL_COIN_ETF_REGULATORY_OUTCOME"),
                ("polymarket_h11","EXISTING_H11_POLYMARKET_TARGETED_CAPTURE","COIN_ETF_REGULATORY_EVENT_PROBABILITY"),
                ("smart_money_h10","EXISTING_H10_HYPERLIQUID_PROSPECTIVE_CAPTURE","INDEPENDENT_WALLET_NET_POSITIONING")):
            args=fixture(volume=.8,c1=99.5,c5=100.1,c15=99.7,atr=2.5)
            args[2]["candidate_entry_evidence"]["frames"]["1"].update(volume_ratio_status="VALID",
                closed_volume_base=10.,closed_short_returns_pct={"1":0.,"2":0.,"5":0.})
            args[2]["source_event_hints"]=[dict(name=name,scope="coin",pairs=["BTC/EUR"],
                source_owner=owner,source_id="fixture",hint_id="fixture",economic_direction="POSITIVE",
                impact_mechanism=mechanism,observed_at_utc=iso(-5),known_at_utc=iso(-4),event_at_utc=iso(-5))]
            d=assess(*args,decision_at_utc=iso(0),v3_paper_entry_profile=True)
            self.assertEqual(d["decision"],"BUY_SCOUT")
            self.assertEqual(d["stop_eur"],97.)
            args[2]["source_event_hints"][0]["economic_direction"]="NEGATIVE"
            self.assertNotEqual(assess(*args,decision_at_utc=iso(0),v3_paper_entry_profile=True)["decision"],"BUY_SCOUT")

    def test_allocation_responds_to_economic_conviction_and_real_minimum(self):
        from paper_evaluator.rule_based_paper_decision_v1 import adaptive_scout_allocation
        context={"economic_history":{"pair":"BTC/EUR","trade_ack_complete":True,
                 "spendable_cash_eur":100.,"budget_eur":800.}}
        def size(impulse,minimum=.01):
            return adaptive_scout_allocation(context=context,pair="BTC/EUR",ask=100.,stop=97.,
                 net_rr=2.5,evidence={"qualitative_thesis":{"source_impulse":impulse}},
                 metadata={"ordermin":minimum,"costmin":1.})
        weak,strong=size(-.3),size(.5)
        self.assertGreater(strong["scout_eur"],weak["scout_eur"])
        self.assertLessEqual(strong["scout_eur"],240.)
        self.assertGreaterEqual(strong["scout_eur"],40.)
        self.assertLessEqual(strong["stop_risk_eur"],strong["reference_risk_eur"])
        self.assertEqual(size(.5,minimum=1.1)["scout_eur"],0.)
        context["economic_history"]["pair_open_stop_risk_eur"]=5.
        correlated=size(.5)
        self.assertTrue(correlated["scout_eur"]==0 or correlated["scout_eur"]>=40.)
        self.assertLess(correlated["scout_eur"],strong["scout_eur"])
        context["economic_history"]["trade_ack_complete"]=False
        self.assertEqual(size(.5)["scout_eur"],0.)

    def test_market_minimum_within_risk_capacity_not_needlessly_rejected(self):
        from paper_evaluator.rule_based_paper_decision_v1 import adaptive_scout_allocation
        context={"economic_history":{"pair":"BTC/EUR","trade_ack_complete":True,
                 "spendable_cash_eur":10.,"budget_eur":800.}}
        def size(minimum):
            return adaptive_scout_allocation(context=context,pair="BTC/EUR",ask=100.,stop=97.,
                net_rr=1.5,evidence={},metadata={"ordermin":minimum,"costmin":1.})
        result=size(.08)
        self.assertEqual(result["scout_eur"],0.)
        self.assertLessEqual(result["stop_risk_eur"],result["reference_risk_eur"])
        self.assertLessEqual(1.006*result["scout_eur"],10.)
        self.assertEqual(size(.10)["scout_eur"],0.)

    def test_realistic_closed_continuation_can_buy_paper(self):
        args=fixture()
        decision=assess(*args,decision_at_utc=iso(0))
        self.assertEqual(decision["decision"],"BUY_SCOUT")
        self.assertGreater(decision["stage2_trigger_eur"],args[1]["ask"])
        self.assertLess(decision["stop_eur"],args[1]["ask"])
        self.assertGreater(decision["risk_reward_after_costs"],1.5)
        evaluate.common_validate(decision)
        self.assertEqual(evaluate.fail_safe_normalize(decision,args[1])["decision"],"BUY_SCOUT")
        self.assertEqual(evaluate.apply_public_tradability_gate(decision,args[1],args[2],args[3])["decision"],"BUY_SCOUT")

    def test_structured_wait_and_no_immediate_buy(self):
        args=fixture(volume=0.9,c1=99.4)
        d=assess(*args,decision_at_utc=iso(0))
        self.assertEqual(d["decision"],"WAIT")
        self.assertEqual(len(d["watch_conditions"]),2)
        self.assertEqual(d["ttl_minutes"],30)
        evaluate.common_validate(d)
        from paper_evaluator.v2r4_trigger_plan import build_wait_trigger_plan
        plan=build_wait_trigger_plan(args[0],d,iso(0))
        self.assertEqual(plan["on_match"],"FRESH_PAPER_RECHECK_ONLY")

    def test_v3_entry_profile_is_scoped_and_watch_matches_buy_gates(self):
        for volume, spread, expected in ((2.0, 0.2, "BUY_SCOUT"), (1.5, 0.1, "WAIT"),
                                         (2.5, 0.25, "WAIT"), (2.5, 0.36, "REJECT")):
            args=list(fixture(volume=volume,atr=2.2))
            args[1]["spread_pct"]=spread
            args[1]["bid"]=100*(200-spread)/(200+spread)
            with self.subTest(volume=volume, spread=spread):
                d=assess(*args,decision_at_utc=iso(0),v3_paper_entry_profile=True)
                self.assertEqual(d["decision"],expected)
                if expected=="WAIT":
                    self.assertIn({"metric":"spread_pct","op":"<=","value":0.2},d["watch_conditions"])
                    self.assertIn({"metric":"closed_5m_volume_ratio_5","op":">=","value":2.0},d["watch_conditions"])
                if spread<=0.35:
                    self.assertEqual(assess(*args,decision_at_utc=iso(0))["decision"],"BUY_SCOUT")

    def test_early_momentum_alternative_only_v3_with_cost_and_risk(self):
        args=fixture(volume=1.3, c1=99.8, c5=100.1, c15=99.4,atr=2.2)
        args[1].update(spread_pct=0.32,bid=100*(200-0.32)/(200+0.32))
        f1=args[2]["candidate_entry_evidence"]["frames"]["1"]
        f1["closed_short_returns_pct"]={"1":0.55,"2":0.9,"5":1.4}
        d=assess(*args,decision_at_utc=iso(0),v3_paper_entry_profile=True)
        self.assertEqual(d["decision"],"BUY_SCOUT")
        self.assertIn("RULE_EARLY_MOMENTUM_COST_AND_RISK_PASS",d["reason_codes"])
        self.assertNotEqual(assess(*args,decision_at_utc=iso(0))["decision"],"BUY_SCOUT")
        f1["closed_short_returns_pct"]["2"]=-0.1
        d=assess(*args,decision_at_utc=iso(0),v3_paper_entry_profile=True)
        self.assertEqual(d["decision"],"WAIT")
        self.assertEqual(d["watch_conditions"][0]["metric"],"closed_1m_close_eur")
        args[1].update(spread_pct=0.5,bid=99.5)
        self.assertEqual(assess(*args,decision_at_utc=iso(0),v3_paper_entry_profile=True)["decision"],"REJECT")

    def test_v3_independent_minute_volume_and_short_risk_research(self):
        args=fixture(volume=0.05, c1=99.8, c5=100.1, c15=99.4, atr=0.9)
        frames=args[2]["candidate_entry_evidence"]["frames"]
        frames["1"].update(closed_short_returns_pct={"1":0.55,"2":0.9,"5":1.4},
                           volume_ratio_prior_5=3.0, volume_ratio_status="VALID",
                           closed_volume_base=10.0)
        frames["5"]["closed_low_eur"]=98.7
        d=assess(*args,decision_at_utc=iso(0),v3_paper_entry_profile=True)
        self.assertNotEqual(d["decision"],"BUY_SCOUT")
        self.assertFalse(d["economic_evidence"]["opportunity_quality"]["qualified"])
        self.assertEqual(d["economic_evidence"]["structural_stop_eur"],97.0)
        frames["15"]["atr14_eur"]=2.0
        d=assess(*args,decision_at_utc=iso(0),v3_paper_entry_profile=True)
        self.assertEqual(d["decision"],"BUY_SCOUT")
        self.assertEqual(d["reason_codes"],["RULE_V3_SHORT_MOMENTUM_RESEARCH_PASS"])
        self.assertEqual(d["stop_eur"],97.0)
        self.assertNotEqual(assess(*args,decision_at_utc=iso(0))["decision"],"BUY_SCOUT")
        for field,value in (("closed_volume_base",0.01),("volume_ratio_status","MISSING_ZERO_BASELINE")):
            bad=copy.deepcopy(args)
            bad[2]["candidate_entry_evidence"]["frames"]["1"][field]=value
            self.assertNotEqual(assess(*bad,decision_at_utc=iso(0),v3_paper_entry_profile=True)["decision"],"BUY_SCOUT")
        frames["15"]["atr14_eur"]=0.2
        self.assertNotEqual(assess(*args,decision_at_utc=iso(0),v3_paper_entry_profile=True)["decision"],"BUY_SCOUT")

    def test_qualified_sources_can_change_actual_free_decision(self):
        for name,scope in (("macro_h5","market"),("news_sentiment","market"),
                           ("polymarket_h11","sector"),("smart_money_h10","coin")):
            with self.subTest(name=name):
                args=source_fixture(name,scope)
                base=copy.deepcopy(args); base[2].pop("source_assisted_entry")
                self.assertNotEqual(assess(*base,decision_at_utc=iso(0),v3_paper_entry_profile=True)["decision"],"BUY_SCOUT")
                d=assess(*args,decision_at_utc=iso(0),v3_paper_entry_profile=True)
                self.assertEqual(d["decision"],"BUY_SCOUT")
                self.assertEqual(d["reason_codes"],["RULE_V3_SOURCE_CONTEXT_RESEARCH_PASS"])
                self.assertGreaterEqual(d["risk_reward_after_costs"],1.25)
                self.assertEqual(assess(*args,decision_at_utc=iso(0)),assess(*base,decision_at_utc=iso(0)))

    def test_source_cannot_bypass_cost_risk_or_market_confirmation(self):
        for fault in ("stale","future","pre_event_bar","other_pair","no_broad_response",
                      "negative_price","low_volume","high_spread","low_atr","bad_stop"):
            args=source_fixture(); ctx=args[2]["source_assisted_entry"]; f=args[2]["candidate_entry_evidence"]["frames"]
            if fault=="stale": ctx["reaction_at_utc"]=iso(-180)
            elif fault=="future": ctx["hints"][0]["known_at_utc"]=iso(10)
            elif fault=="pre_event_bar": ctx["hints"][0]["event_at_utc"]=iso(-30)
            elif fault=="other_pair": ctx["hints"][0].update(scope="coin",pairs=["ETH/EUR"])
            elif fault=="no_broad_response":ctx["market_up_windows"]=[]
            elif fault=="negative_price":f["1"]["closed_short_returns_pct"]["2"]=-0.1
            elif fault=="low_volume":f["1"]["closed_volume_base"]=0.01
            elif fault=="high_spread":args[1].update(bid=99.5,spread_pct=.5)
            elif fault=="low_atr":f["15"]["atr14_eur"]=0.1
            elif fault=="bad_stop":f["15"]["recent_8bar_low_eur"]=90
            with self.subTest(fault=fault):
                self.assertNotEqual(assess(*args,decision_at_utc=iso(0),v3_paper_entry_profile=True)["decision"],"BUY_SCOUT")

    def test_weak_recovery_is_watch_not_standard_buy(self):
        args=fixture(volume=2.5)
        e=args[2]["candidate_entry_evidence"]
        e["frames"]["1"]["closed_short_returns_pct"]={"1":0.4,"2":0.4,"5":0.4}
        e["initial_pit_closed_15m_ohlc"]=[
            {"start_utc":900*i,"close":c} for i,c in enumerate((103,102,100,99.4))]
        self.assertEqual(assess(*args,decision_at_utc=iso(0),v3_paper_entry_profile=True)["decision"],"WAIT")
        self.assertEqual(assess(*args,decision_at_utc=iso(0))["decision"],"BUY_SCOUT")

    def test_missing_stale_and_bad_guard_sources_cannot_buy(self):
        for kind in ("missing","stale","future","bad_pair","volume","spread","stop","no_authority"):
            args=list(fixture())
            args[2]=copy.deepcopy(args[2])
            args[0]=dict(args[0])
            args[1]=dict(args[1])
            if kind=="missing": args[2].pop("candidate_entry_evidence")
            if kind=="stale": args[2]["candidate_entry_evidence"]["known_at_utc"]=iso(-200)
            if kind=="future": args[2]["candidate_entry_evidence"]["known_at_utc"]=iso(10)
            if kind=="bad_pair": args[2]["candidate_entry_evidence"]["pair"]="ETH/EUR"
            if kind=="volume": args[2]["candidate_entry_evidence"]["frames"]["5"]["volume_ratio_prior_5"]=None
            if kind=="spread": args[1]["spread_pct"]=1.0
            if kind=="stop": args[2]["candidate_entry_evidence"]["frames"]["15"]["recent_8bar_low_eur"]=101
            if kind=="no_authority": args[3]["real_money_actions_enabled"]=True
            with self.subTest(kind=kind):
                d=assess(*args,decision_at_utc=iso(0))
                self.assertEqual(d["decision"],"REJECT")
                self.assertIsNone(d["stop_eur"])

    def test_wait_recheck_requires_fresh_matching_receipt(self):
        args=list(fixture())
        args[0]=dict(args[0], candidate_id="20261106-193000-BTC-EUR-r12",
                     event_time_utc=iso(-1800))
        receipt={
            "kind":"V2R4_PAPER_WAIT_TRIGGER_RECEIPT",
            "candidate_id":args[0]["candidate_id"],"pair":"BTC/EUR",
            "paper_only":True,"matched":True,"expired":False,
            "real_money_actions_enabled":False,
            "next_action":"FRESH_PAPER_RECHECK_ONLY",
            "observed_at_utc":iso(-10),
        }
        args[0]["v2r4_fresh_recheck_context"]={
            "kind":"V2R4_TRIGGERED_FRESH_PAPER_RECHECK",
            "trigger_receipt":receipt}
        d=assess(*args,decision_at_utc=iso(0))
        self.assertEqual(d["decision"],"BUY_SCOUT")
        bad=copy.deepcopy(args)
        bad[0]["v2r4_fresh_recheck_context"]["trigger_receipt"]["observed_at_utc"]=iso(-500)
        self.assertEqual(assess(*bad,decision_at_utc=iso(0))["decision"],"REJECT")

    def test_economic_pullback_wait_preserves_cost_and_structure(self):
        args=fixture(volume=2.5,atr=1.1)
        frame=args[2]["candidate_entry_evidence"]["frames"]["15"]
        frame["economic_horizons"]={str(k):{"return_pct":4.,
            "efficiency":.85,"range_pct":8.4,"support_eur":95.,
            "resistance_eur":109.} for k in (15,30,60,240)}
        d=assess(*args,decision_at_utc=iso(0),v3_paper_entry_profile=True)
        self.assertEqual(d["decision"],"WAIT")
        self.assertIn("RULE_ECONOMIC_PULLBACK_REVIEW",d["reason_codes"])
        ev=d["economic_evidence"]
        cap=ev["economic_pullback_max_ask_eur"]
        target=ev["economic_pullback_target_eur"]
        cost=1.36+(100.-99.9)/99.95*100
        risk=max((cap-97.)/cap*100,1.1/cap*100)
        net=(target-cap)/cap*100-cost
        self.assertLess(cap,100.)
        self.assertGreaterEqual(risk,.5)
        self.assertLessEqual(risk,5.)
        self.assertGreaterEqual(net+1e-8,ev["economic_pullback_required_net_pct"])
        self.assertGreaterEqual(net/(risk+cost)+1e-8,ev["economic_pullback_required_rr"])
        self.assertEqual(d["ttl_minutes"],30)
        self.assertEqual({w["metric"] for w in d["watch_conditions"]},
                         {"ask_eur","bid_eur","closed_1m_close_eur","spread_pct"})
        again=copy.deepcopy(args)
        again[0]["entry_origin"]="WAIT_RECHECK"
        d=assess(*again,decision_at_utc=iso(0),v3_paper_entry_profile=True)
        self.assertNotIn("RULE_ECONOMIC_PULLBACK_REVIEW",d["reason_codes"])
        for row in frame["economic_horizons"].values():
            row.update(return_pct=-4.,efficiency=-.85)
        d=assess(*args,decision_at_utc=iso(0),v3_paper_entry_profile=True)
        self.assertNotIn("RULE_ECONOMIC_PULLBACK_REVIEW",d["reason_codes"])

    def test_multihorizon_changes_actual_entry_and_does_not_inflate_atr(self):
        def view(direction):
            args=fixture(volume=2.5,atr=2.1)
            frame=args[2]["candidate_entry_evidence"]["frames"]["15"]
            frame["economic_horizons"]={str(k):{"return_pct":direction*5,
                "efficiency":direction*.9,"range_pct":8.4,"support_eur":95.,"resistance_eur":109.} for k in (30,60,240,1440)}
            return args
        positive=view(1)
        negative=view(-1)
        a=assess(*positive,decision_at_utc=iso(0),v3_paper_entry_profile=True)
        b=assess(*negative,decision_at_utc=iso(0),v3_paper_entry_profile=True)
        self.assertEqual(a["decision"],"BUY_SCOUT")
        self.assertNotEqual(b["decision"],"BUY_SCOUT")
        self.assertGreater(a["economic_evidence"]["combined_score"],b["economic_evidence"]["combined_score"])
        narrow=view(1)
        for row in narrow[2]["candidate_entry_evidence"]["frames"]["15"]["economic_horizons"].values():
            row.update(range_pct=1.,return_pct=.2,resistance_eur=101.)
        d=assess(*narrow,decision_at_utc=iso(0),v3_paper_entry_profile=True)
        self.assertNotEqual(d["decision"],"BUY_SCOUT")
        self.assertAlmostEqual(d["economic_evidence"]["gross_scenario_pct"],1.)

    def test_benchmark_and_repeated_acknowledged_loss_can_change_borderline_entry(self):
        args=fixture(volume=2.5,atr=2.1)
        frame=args[2]["candidate_entry_evidence"]["frames"]["15"]
        frame["economic_horizons"]={"60":{"return_pct":0.,"efficiency":0.,"range_pct":8.4,"support_eur":95.,"resistance_eur":108.4}}
        base=assess(*args,decision_at_utc=iso(0),v3_paper_entry_profile=True)
        self.assertEqual(base["decision"],"BUY_SCOUT")
        args[2]["global_market_crosscheck"]={"pair":"BTC/EUR","source_verified":True,
            "known_at_utc":iso(-5),"observed_at_utc":iso(-6),
            "candidate_relative_strength":{"rolling_24h_pct":-10,"vs_btc_pct_points":-5,"vs_eth_pct_points":-5},
            "market_breadth":{"positive_pct":15,"fresh_pairs":100,"universe_pairs":100}}
        args[2]["economic_history"]={"pair":"BTC/EUR","day_returns_pct":[-3.,-4.,-3.,-4.,-3.,-4.]}
        weak=assess(*args,decision_at_utc=iso(0),v3_paper_entry_profile=True)
        self.assertNotEqual(weak["decision"],"BUY_SCOUT")
        # No blacklist and stale/other-coin context is neutral.
        args[2]["global_market_crosscheck"]["known_at_utc"]=iso(10)
        args[2]["economic_history"]["pair"]="ETH/EUR"
        self.assertEqual(assess(*args,decision_at_utc=iso(0),v3_paper_entry_profile=True)["decision"],"BUY_SCOUT")

    def test_same_reaction_context_negative_and_future_are_distinguished(self):
        from paper_evaluator.rule_based_paper_decision_v1 import economic_source_score
        _,_,context,_,_=source_fixture()
        row=context["source_assisted_entry"]
        frame={"last_closed_bar_end_utc":iso(-60)}
        score,p,n=economic_source_score(context,"BTC/EUR",NOW,frame)
        self.assertGreater(score,0)
        row["short_returns_pct"]={"ret1m":-.4,"ret2m":-.5}
        row["market_up_windows"]=[]
        row["market_down_windows"]=["ret1m"]
        score,p,n=economic_source_score(context,"BTC/EUR",NOW,frame)
        self.assertLess(score,0)
        self.assertEqual(n,["news_sentiment"])
        row["hints"][0]["known_at_utc"]=iso(20)
        self.assertEqual(economic_source_score(context,"BTC/EUR",NOW,frame),(0.,[],[]))

    def test_entry_structure_is_bound_and_current_horizon_preferred_over_old_thesis(self):
        from paper_evaluator.rule_based_paper_decision_v1 import position_horizon_context
        args=fixture(volume=2.5,atr=2.1)
        row={"return_pct":5.,"efficiency":.9,"range_pct":8.4,"support_eur":95.,"resistance_eur":104.}
        args[2]["candidate_entry_evidence"]["frames"]["15"]["economic_horizons"]={"60":row,"1440":row,"4320":row}
        d=assess(*args,decision_at_utc=iso(0),v3_paper_entry_profile=True)
        self.assertNotEqual(d["decision"],"BUY_SCOUT")
        row["resistance_eur"]=109.
        d=assess(*args,decision_at_utc=iso(0),v3_paper_entry_profile=True)
        self.assertEqual(d["decision"],"BUY_SCOUT")
        entry=d["economic_evidence"]
        self.assertEqual(entry["entry_horizon_snapshot"]["known_at_utc"],iso(-5))
        t=NOW+timedelta(minutes=24)
        ctx={"global_market_crosscheck":{"pair":"BTC/EUR","source_verified":True,
            "observed_at_utc":iso(1440-5),"known_at_utc":iso(1440-1),
            "candidate_relative_strength":{"rolling_24h_pct":4.,"vs_btc_pct_points":2.,"vs_eth_pct_points":2.},
            "market_breadth":{"positive_pct":72.,"fresh_pairs":30,"universe_pairs":30}}}
        fresh={"pair":"BTC/EUR","observed_at_utc":iso(1440-5),"known_at_utc":iso(1440-1),
               "last_closed_at_utc":iso(900),"horizons":{"1440":{**row,"return_pct":-5.,"efficiency":-.9}}}
        ctx["native_closed_15m_horizons"]=fresh
        current,origins,anchors=position_horizon_context({},ctx,"BTC/EUR",t,NOW,entry,99.,1.5)
        self.assertLess(current["1440"]["return_pct"],0)
        self.assertEqual(origins["1440"],"CURRENT_NATIVE_CLOSED_15M")
        self.assertNotIn("1440",anchors)
        self.assertIn("4320",anchors)
        self.assertFalse(position_horizon_context({},ctx,"BTC/EUR",t,NOW,entry,94.,1.5)[2])
        fresh["known_at_utc"]=iso(1450)
        self.assertFalse(position_horizon_context({},ctx,"BTC/EUR",t,NOW,entry,99.,1.5)[0])
        self.assertFalse(position_horizon_context({}, {}, "BTC/EUR",t,NOW,entry,99.,1.5)[2])

    def test_horizon_aggregation_excludes_gaps_and_keeps_24h(self):
        from paper_evaluator.rule_based_paper_decision_v1 import horizon_observations
        rows=[{"start_utc":900*(100+i),"open":100+i*.1,"high":101+i*.1,
               "low":99+i*.1,"close":100+i*.1} for i in range(97)]
        horizons=horizon_observations(rows,interval=15)
        self.assertIn("1440",horizons)
        self.assertGreater(horizons["240"]["efficiency"],0)
        del rows[-25]
        partial=horizon_observations(rows,interval=15)
        self.assertNotIn("1440",partial)
        self.assertIn("60",partial)

    def test_normal_entrypoint_cannot_send_paid_api(self):
        args=list(fixture())
        # The production evaluator accepts evidence already validated by the
        # original closed-candle adapter; no network is needed in this case.
        with patch.object(evaluate,"http_json",side_effect=AssertionError("HTTP invoked")):
            with patch("paper_evaluator.rule_based_paper_decision_v1.datetime") as dt:
                dt.now.return_value=NOW
                dt.fromisoformat.side_effect=datetime.fromisoformat
                dt.timezone=timezone
                d,m=evaluate.call_evaluator(*args)
        self.assertEqual(d["decision"],"BUY_SCOUT")
        self.assertIsNone(m["response_id"])
        self.assertEqual(m["attempt"],0)
        self.assertIsNone(m["model"])


if __name__=="__main__":
    unittest.main()
