"""Offline regression tests: no network, secrets, orders, runner or active strategy."""
import unittest
import json
from datetime import datetime, timezone
from paper_evaluator.successor_coin_entry_evidence_v1 import (
    build_entry_evidence, fetch_public_entry_evidence, NativeScannerPreflight,
)

BASE = 1791550800  # aligned 15m boundary, fixed UTC anchor

def bars(interval, n=24, *, gap=False, spike=1.0):
    span = interval * 60
    result=[]
    for i in range(n):
        ts=BASE - n * span + i * span
        if gap and i == n-3:
            continue
        o=10 + i*0.01
        c=o+0.004
        v=100 * (spike if i == n-1 else 1.0)
        result.append([ts, str(o), str(o+0.07), str(o-0.07), str(c), str(c), str(v), "3"])
    return result

class SuccessorCoinEntryEvidenceTests(unittest.TestCase):
    def test_closed_only_ratios_atr_and_no_trade_authority(self):
        # The final row of each interval is still open at BASE.
        snap={i:bars(i)+[[BASE,"900","901","899","900","900","999999","1"]] for i in (1,5,15)}
        result=build_entry_evidence("ETH/EUR",snap,
                 observed_at_utc=datetime.fromtimestamp(BASE,timezone.utc).isoformat(),
                 known_at_utc=datetime.fromtimestamp(BASE+11,timezone.utc).isoformat())
        self.assertEqual(result["status"],"COMPLETE")
        self.assertEqual(result["frames"]["5"]["closed_close_eur"],10.234)
        self.assertEqual(result["frames"]["15"]["volume_ratio_prior_5"],1.0)
        self.assertGreater(result["frames"]["15"]["atr14_eur"],0)
        self.assertTrue(result["guardrails"]["no_buy_authority"])
        self.assertEqual(len(result["initial_pit_closed_15m_ohlc"]),4)
        self.assertTrue(all(x["open"] < 900 and x["high"] < 900
                            for x in result["initial_pit_closed_15m_ohlc"]))
        self.assertTrue(all(x["start_utc"] + 900 <= BASE
                            for x in result["initial_pit_closed_15m_ohlc"]))
    def test_missing_feed_is_not_reject(self):
        result=build_entry_evidence("ETH/EUR",{1:bars(1),5:None,15:bars(15)},
              observed_at_utc=datetime.fromtimestamp(BASE,timezone.utc).isoformat(),
              known_at_utc=datetime.fromtimestamp(BASE+5,timezone.utc).isoformat())
        self.assertEqual(result["status"],"PARTIAL_OR_MISSING")
        self.assertEqual(result["frames"]["5"]["status"],"MISSING")
        self.assertNotIn("decision",result)
    def test_gap_fails_closed_without_fake_atr(self):
        result=build_entry_evidence("SOL/EUR",{i:bars(i,gap=True) for i in (1,5,15)},
              observed_at_utc=datetime.fromtimestamp(BASE,timezone.utc).isoformat(),
              known_at_utc=datetime.fromtimestamp(BASE+5,timezone.utc).isoformat())
        self.assertEqual(result["frames"]["5"]["status"],"INCOMPLETE")
        self.assertEqual(result["status"],"PARTIAL_OR_MISSING")
    def test_zero_volume_baseline_does_not_invent_ratio(self):
        snap={i:bars(i) for i in (1,5,15)}
        for row in snap[5][-6:-1]: row[6]="0"
        result=build_entry_evidence("ETH/EUR",snap,
             observed_at_utc=datetime.fromtimestamp(BASE,timezone.utc).isoformat(),
             known_at_utc=datetime.fromtimestamp(BASE+5,timezone.utc).isoformat())
        self.assertIsNone(result["frames"]["5"]["volume_ratio_prior_5"])
    def test_stale_missing_and_future_timestamp(self):
        result=build_entry_evidence("ETH/EUR",{i:bars(i) for i in (1,5,15)},
             observed_at_utc=datetime.fromtimestamp(BASE+1200,timezone.utc).isoformat(),
             known_at_utc=datetime.fromtimestamp(BASE+1210,timezone.utc).isoformat())
        self.assertEqual(result["frames"]["1"]["status"],"STALE")
        with self.assertRaises(ValueError):
            build_entry_evidence("ETH/EUR",{},observed_at_utc="2026-10-09T11:00:00Z",known_at_utc="2026-10-09T10:00:00Z")
    def test_three_bounded_reads_and_no_persistence(self):
        requests=[]
        def loader(pair, interval):
            requests.append((pair,interval))
            return {"error":[],"result":{"XXBTZEUR":bars(interval),"last":123}}
        times=iter((datetime.fromtimestamp(BASE,timezone.utc),datetime.fromtimestamp(BASE+8,timezone.utc)))
        result=fetch_public_entry_evidence("XBTEUR","XBT/EUR",clock=lambda:next(times),loader=loader)
        self.assertEqual(requests,[("XBTEUR",1),("XBTEUR",5),("XBTEUR",15)])
        self.assertEqual(result["status"],"COMPLETE")
        self.assertEqual(result["available_for_decision_no_earlier_than_utc"],"2026-10-09T"+datetime.fromtimestamp(BASE+8,timezone.utc).strftime("%H:%M:%S")+"Z")
    def test_native_preflight_reuses_original_closed_evidence_only_same_minute(self):
        def at(offset):
            return datetime.fromtimestamp(BASE+offset,timezone.utc).isoformat()
        candidate={"candidate_id":"original", "pair":"ETH/EUR", "altname":"ETHEUR"}
        evidence=build_entry_evidence("ETH/EUR",{i:bars(i) for i in (1,5,15)},
                    observed_at_utc=at(1), known_at_utc=at(8))
        preflight=NativeScannerPreflight({"series_id":"paper"},candidate,"paper",evidence)
        self.assertIs(preflight.closed_evidence(candidate,"paper",at(12)),evidence)
        self.assertEqual(preflight.closed_evidence(candidate,"paper",at(59))["known_at_utc"],evidence["known_at_utc"])
        self.assertIsNone(preflight.closed_evidence(candidate,"paper",at(60)))
        self.assertIsNone(preflight.closed_evidence(candidate,"paper",at(7)))
        self.assertIsNone(preflight.closed_evidence(candidate,"other-series",at(12)))
        for key in ("candidate_id","pair","altname"):
            self.assertIsNone(preflight.closed_evidence(dict(candidate,**{key:"other"}),"paper",at(12)))
        # Public/persisted preflight contract remains unchanged.
        self.assertEqual(json.loads(json.dumps(preflight)),{"series_id":"paper"})
        evidence["frames"]["1"]["last_closed_bar_end_utc"]=at(-60)
        self.assertIsNone(preflight.closed_evidence(candidate,"paper",at(12)))

    def test_short_closed_returns_and_metadata_reuse(self):
        def at(offset):
            return datetime.fromtimestamp(BASE+offset,timezone.utc).isoformat()
        candidate={"candidate_id":"original", "pair":"ETH/EUR", "altname":"ETHEUR"}
        evidence=build_entry_evidence("ETH/EUR",{i:bars(i) for i in (1,5,15)},
                    observed_at_utc=at(1), known_at_utc=at(8))
        returns=evidence["frames"]["1"]["closed_short_returns_pct"]
        self.assertEqual(set(returns),{"1","2","5"})
        self.assertAlmostEqual(returns["5"],100*(10.234/10.184-1),places=7)
        raw={"result":{"ETHZEUR":{"altname":"ETHEUR"}}}
        preflight=NativeScannerPreflight({},candidate,"paper",evidence,
                    asset_pairs=raw,metadata_observed_at=at(0))
        self.assertEqual(preflight.original_asset_pairs(candidate,"paper",at(12)),
                         {"asset_pairs":raw,"observed_at_utc":at(0)})
        self.assertEqual(preflight.original_asset_pairs(candidate,"paper",at(61)),{})
        self.assertEqual(preflight.original_asset_pairs(candidate,"paper",at(-1)),{})
        self.assertEqual(preflight.original_asset_pairs(candidate,"other",at(12)),{})

    def test_native_72h_uses_same_three_reads_and_expires_at_actual_boundary(self):
        from paper_evaluator import successor_coin_entry_evidence_v1 as mod
        mod._NATIVE_CLOSED.clear()
        self.addCleanup(mod._NATIVE_CLOSED.clear)
        calls=[]
        def loader(symbol,interval):
            calls.append(interval)
            return {"error":[],"result":{symbol:bars(interval,n=300 if interval==15 else 24)}}
        now=datetime.fromtimestamp(BASE+10,timezone.utc)
        data=mod.fetch_public_entry_evidence("ETHEUR","ETH/EUR",clock=lambda:now,loader=loader,native_reuse=True)
        self.assertIn("4320",data["frames"]["15"]["economic_horizons"])
        current=mod.native_closed_15m_horizons("ETH/EUR",now)
        self.assertIn("4320",current["horizons"])
        self.assertEqual(current["known_at_utc"],now.isoformat().replace("+00:00","Z"))
        self.assertIsNone(mod.native_closed_15m_horizons("BTC/EUR",now))
        self.assertIsNone(mod.native_closed_15m_horizons("ETH/EUR",datetime.fromtimestamp(BASE+900,timezone.utc)))
        self.assertEqual(calls,[1,5,15])

    def test_active_position_cold_72h_and_incremental_refresh_without_scanner(self):
        from paper_evaluator import successor_coin_entry_evidence_v1 as mod
        from paper_evaluator.rule_based_paper_decision_v1 import position_horizon_context
        mod._NATIVE_CLOSED.clear()
        mod.retain_native_position_pairs({"ETH/EUR"})
        self.addCleanup(mod._NATIVE_CLOSED.clear)
        self.addCleanup(mod.retain_native_position_pairs,set())
        timeline=bars(15,n=300)
        timeline.append([BASE,"13","13.07","12.93","13.004","13.004","100","3"])
        now=[datetime.fromtimestamp(BASE+10,timezone.utc)]
        calls=[]
        def loader(symbol,since):
            calls.append(since)
            return {"error":[],"result":{symbol:[r for r in timeline if r[0]>=since]}}
        get=lambda:mod.refresh_native_position_15m("ETH/EUR","ETHEUR",clock=lambda:now[0],loader=loader)
        first=get()
        self.assertIn("4320",first["horizons"])
        self.assertIn("1440",first["horizons"])
        self.assertEqual(len(calls),1)
        self.assertEqual(get(),first)
        self.assertEqual(len(calls),1)
        now[0]=datetime.fromtimestamp(BASE+910,timezone.utc)
        self.assertIsNone(mod.native_closed_15m_horizons("ETH/EUR",now[0]))
        second=get()
        self.assertIn("4320",second["horizons"])
        self.assertLessEqual(BASE-1800,calls[-1])
        self.assertEqual(len(calls),2)
        self.assertEqual(second["last_closed_at_utc"],datetime.fromtimestamp(BASE+900,timezone.utc).isoformat().replace("+00:00","Z"))
        current, origins, _=position_horizon_context({},{"native_closed_15m_horizons":second},"ETH/EUR",
            now[0],now[0],{},13.,1.5)
        self.assertEqual(set(current),{"15","30","60","120","240","360","1440","4320"})
        self.assertEqual(origins["4320"],"CURRENT_NATIVE_CLOSED_15M")
        self.assertEqual(get(),second)

    def test_native_reuses_only_unchanged_closed_intervals_and_preserves_clocks(self):
        from paper_evaluator import successor_coin_entry_evidence_v1 as mod
        from paper_evaluator.v3_paper_minipc_closed_1m_capture_v1 import capture_public_1m
        from pathlib import Path
        from tempfile import TemporaryDirectory
        mod._NATIVE_CLOSED.clear()
        self.addCleanup(mod._NATIVE_CLOSED.clear)
        counter = []
        current = [BASE+10]
        def clock():
            return datetime.fromtimestamp(current[0], timezone.utc)
        def loader(symbol, interval):
            counter.append((symbol, interval))
            boundary = current[0] // (interval*60) * (interval*60)
            rows = bars(interval)
            for row in rows:
                row[0] += boundary - BASE
            return {"error": [], "result": {symbol: rows}}
        def fetch(pair="ETH/EUR", alias="ETHEUR"):
            return mod.fetch_public_entry_evidence(alias, pair, clock=clock, loader=loader, native_reuse=True)
        first = fetch()
        current[0] = BASE+25
        same = fetch()
        self.assertEqual(len(counter), 3)
        self.assertEqual(same["known_at_utc"], first["known_at_utc"])
        self.assertEqual(same["frames"], first["frames"])
        obs, received, raw = mod.native_closed_1m_original("ETH/EUR", "ETHEUR", clock())
        with TemporaryDirectory() as tmp:
            times = iter((obs, received))
            snapshot = capture_public_1m(pair="ETH/EUR", altname="ETHEUR", outdir=Path(tmp),
                                        loader=lambda _:raw, clock=lambda:next(times))
            self.assertEqual(snapshot["observed_at_utc"], obs.isoformat())
            self.assertEqual(snapshot["captured_at_utc"], received.isoformat())
        current[0] = BASE+65
        next_minute = fetch()
        self.assertEqual(counter[-1], ("ETHEUR", 1))
        self.assertEqual(len(counter), 4)
        self.assertEqual(next_minute["original_interval_observations"]["5"], first["original_interval_observations"]["5"])
        current[0] = BASE+305
        fetch()
        self.assertEqual(counter[-2:], [("ETHEUR", 1), ("ETHEUR", 5)])
        current[0] = BASE+905
        fetch()
        self.assertEqual(counter[-3:], [("ETHEUR", 1), ("ETHEUR", 5), ("ETHEUR", 15)])
        fetch("BTC/EUR", "XBTEUR")
        self.assertEqual(counter[-3:], [("XBTEUR", 1), ("XBTEUR", 5), ("XBTEUR", 15)])

    def test_native_close_crossed_in_flight_only_refreshes_changed_interval(self):
        from paper_evaluator import successor_coin_entry_evidence_v1 as mod
        mod._NATIVE_CLOSED.clear()
        self.addCleanup(mod._NATIVE_CLOSED.clear)
        current = [BASE+59]
        reads = []
        def now(): return datetime.fromtimestamp(current[0], timezone.utc)
        def loader(symbol, interval):
            reads.append(interval)
            boundary = current[0] // (interval*60) * (interval*60)
            rows = bars(interval)
            for row in rows: row[0] += boundary - BASE
            if len(reads)==2: current[0] += 3  # delayed 5m reply crosses 1m close only
            return {"error":[], "result":{symbol:rows}}
        result = mod.fetch_public_entry_evidence("ETHEUR", "ETH/EUR", clock=now, loader=loader, native_reuse=True)
        self.assertEqual(reads,[1,5,15,1])
        self.assertEqual(result["status"],"COMPLETE")
        self.assertEqual(result["frames"]["1"]["last_closed_bar_end_utc"],mod._iso(datetime.fromtimestamp(BASE+60,timezone.utc)))
        self.assertEqual(result["original_interval_observations"]["5"]["observed_at_utc"],mod._iso(datetime.fromtimestamp(BASE+59,timezone.utc)))
        # A failed newer 1m fetch cannot recycle the old closed candle.
        current[0] = BASE+125
        def fail(symbol, interval):
            self.assertEqual(interval,1)
            raise TimeoutError("fixture")
        partial = mod.fetch_public_entry_evidence("ETHEUR","ETH/EUR",clock=now,loader=fail,native_reuse=True)
        self.assertEqual(partial["status"],"PARTIAL_OR_MISSING")
        self.assertEqual(partial["frames"]["1"]["status"],"MISSING")
        self.assertIsNone(mod.native_closed_1m_original("ETH/EUR","ETHEUR",now()))

    def test_native_metadata_cache_uses_original_time_and_fresh_ask(self):
        from unittest.mock import patch
        from paper_evaluator import v3_p3_ab_five_bounded_research as mod
        mod._NATIVE_ASSET_PAIRS.clear()
        self.addCleanup(mod._NATIVE_ASSET_PAIRS.clear)
        current = [datetime.fromtimestamp(BASE, timezone.utc)]
        row = {"status":"online", "wsname":"ETH/EUR", "quote":"ZEUR", "ordermin":"1", "costmin":"1"}
        payload = {"error":[], "result":{"ETHEUR":row}}
        with patch.object(mod, "now_utc", side_effect=lambda:current[0]), patch.object(mod.evaluate, "http_json", return_value=payload) as get:
            one = mod.verified_spot_metadata("ETHEUR", "ETH/EUR", {"ask":10}, native_reuse=True)
            current[0] = datetime.fromtimestamp(BASE+30, timezone.utc)
            two = mod.verified_spot_metadata("ETHEUR", "ETH/EUR", {"ask":20}, native_reuse=True)
            self.assertEqual(one, two)
            self.assertEqual(get.call_count, 1)
            self.assertEqual(mod.verified_spot_metadata("ETHEUR", "ETH/EUR", {"ask":60}, native_reuse=True),two)
            with self.assertRaises(ValueError):
                mod.verified_spot_metadata("ETHEUR", "ETH/EUR", {"ask":241}, native_reuse=True)
            current[0] = datetime.fromtimestamp(BASE+61, timezone.utc)
            mod.verified_spot_metadata("ETHEUR", "ETH/EUR", {"ask":20}, native_reuse=True)
            self.assertEqual(get.call_count, 2)

    def test_native_preflight_incomplete_or_malformed_never_reused(self):
        candidate={"candidate_id":"original", "pair":"ETH/EUR", "altname":"ETHEUR"}
        at=datetime.fromtimestamp(BASE+12,timezone.utc).isoformat()
        for bad in (None, {}, {"kind":"SUCCESSOR_COIN_ENTRY_EVIDENCE_V1"}):
            self.assertIsNone(NativeScannerPreflight({},candidate,"paper",bad)
                              .closed_evidence(candidate,"paper",at))

    def test_malformed_response_fail_soft(self):
        times=iter((datetime.fromtimestamp(BASE,timezone.utc),datetime.fromtimestamp(BASE+8,timezone.utc)))
        result=fetch_public_entry_evidence("XBTEUR","XBT/EUR",clock=lambda:next(times),loader=lambda p,i:{"error":["bad"]})
        self.assertTrue(all(x["status"]=="MISSING" for x in result["frames"].values()))

if __name__ == "__main__": unittest.main()
