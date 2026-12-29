"""Existing H11 capture: targeted source read only, never a trade signal."""
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from paper_evaluator import v3_paper_public_source_refresh_v1 as refresh
from unittest.mock import patch

PATH=Path(__file__).resolve().parents[1]/"tools"/"v3-h11-polymarket-state-capture.py"
SPEC=importlib.util.spec_from_file_location("h11_target_capture",PATH)
capture=importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(capture)


class TargetedCaptureTest(unittest.TestCase):
    def run_capture(self, market):
        calls=[]
        def get(url):
            calls.append(url)
            if "/markets/" in url:
                return market
            if "/book?" in url:
                return {"bids":[{"price":".30"}],"asks":[{"price":".34"}],
                        "timestamp":"original","hash":"original-hash"}
            if "/midpoint?" in url:
                return {"mid":".32"}
            if "/spread?" in url:
                return {"spread":".04"}
            self.fail("unexpected market/discovery read")
        with tempfile.TemporaryDirectory() as tmp:
            output=Path(tmp)/"source.json"
            with patch.object(capture,"get",side_effect=get), patch("sys.argv",[
                    "capture","--market-id","123","--market-id","123","--output",str(output)]), contextlib.redirect_stdout(io.StringIO()):
                code=capture.main()
            return code,calls,json.loads(output.read_text())

    def test_exact_target_dedup_and_original_outcome_identity(self):
        code,calls,out=self.run_capture({"id":"123","active":True,"closed":False,
                    "outcomes":'["No","Yes"]',"clobTokenIds":'["1","2"]'})
        self.assertEqual(code,0)
        self.assertEqual(len(calls),7)
        self.assertEqual(out["selection_rule"],"EXPLICIT_OPERATOR_SELECTED_MARKET_IDS")
        self.assertEqual(out["rows"][0]["yes_token_id"],"2")
        self.assertEqual(out["rows"][0]["no_token_id"],"1")
        self.assertTrue(all(x["known_at_utc"]<=out["retrieved_at_utc"] for x in out["rows"][0]["tokens"]))
        self.assertFalse(out["interpretation"]["predictive_conclusion_allowed"])
        self.assertFalse(out["guardrails"]["orders"])

    def test_two_targeted_captures_publish_market_scope_review_hint(self):
        def fixture(mid,stamp):
            return {"status":"PASS","selection_rule":"EXPLICIT_OPERATOR_SELECTED_MARKET_IDS","rows":[{
                "market_id":"123","yes_token_id":"1","no_token_id":"2","market_liquidity_usd":50000,
                "tokens":[{"token_id":"1","status":"CAPTURED","known_at_utc":stamp,"midpoint":mid}]}]}
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"latest-verified-sources.json";p.write_text('{"macro_h5":{"existing":true}}')
            old=fixture(.3,"2026-12-21T12:00:00Z");new=fixture(.5,"2026-12-21T12:05:00Z")
            with patch.object(capture,"now",return_value="2026-12-21T12:05:01Z"):
                self.assertTrue(capture.publish_context(path=p,previous=old,current=new,scope="market",pairs=[]))
            actual=json.loads(p.read_text());self.assertTrue(actual["macro_h5"]["existing"])
            self.assertEqual(actual["polymarket_h11"]["event_scope"],"market")
            self.assertAlmostEqual(actual["polymarket_h11"]["observed_probability_delta"],.2)
            self.assertFalse(capture.publish_context(path=p,previous=new,current=old,scope="market",pairs=[]))

    def test_closed_wrong_or_ambiguous_market_not_polled(self):
        for market in (
            {"id":"999","active":True,"closed":False},
            {"id":"123","active":True,"closed":True},
            {"id":"123","active":True,"closed":False,
                "outcomes":["Team A","Team B"],"clobTokenIds":["1","2"]},
        ):
            with self.subTest(market=market):
                code,calls,out=self.run_capture(market)
                self.assertEqual(code,2)
                self.assertEqual(len(calls),1)
                self.assertEqual(out["captured_token_states"],0)

class IndependentPublicRefreshTest(unittest.TestCase):
    def setUp(self):
        self.now=datetime(2026,12,21,12,0,tzinfo=timezone.utc)
        self.market={"id":"123","active":True,"closed":False,"question":"Will the Fed cut rates in January?",
                     "outcomes":'["No","Yes"]',"clobTokenIds":'["1","2"]',"liquidityNum":50000}
        self.calls=[]
        self.mid=.32
    def clock(self):
        return self.now
    def rss(self, family, when=None):
        d=format_datetime(when or self.now)
        domain={"FED":"www.federalreserve.gov","BLS_CPI":"www.bls.gov","BLS_JOBS":"www.bls.gov","BEA":"www.bea.gov","SEC":"www.sec.gov"}[family]
        title={"FED":"Federal Reserve issues FOMC statement","BLS_CPI":"Consumer Price Index",
               "BLS_JOBS":"Employment Situation","BEA":"Personal Income and Outlays","SEC":"SEC Approves Solana ETF"}[family]
        return f"<rss><channel><item><title>{title}</title><link>https://{domain}/release</link><pubDate>{d}</pubDate></item></channel></rss>".encode()
    def fetch(self,url,headers):
        self.calls.append((url,headers))
        family=next(k for k,u in refresh.FEEDS if u==url)
        return self.rss(family),{"ETag":"test"}
    def query(self,url):
        self.calls.append((url,{}))
        if url.startswith(refresh.GAMMA):
            return [{"active":True,"closed":False,"markets":[self.market,{**self.market,"id":"456","question":"Who will win football?"}]}]
        self.assertIn("token_id=2",url)
        return {"asset_id":"2","timestamp":str(int(self.now.timestamp()*1000)),
                "bids":[{"price":str(self.mid-.01)}],"asks":[{"price":str(self.mid+.01)}]}

    def bls_fetch(self):
        return bls_payload("2026-11","2026-11")

    def test_regular_collection_and_original_context(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"Research"/"V3Paper"/"context"/"latest-verified-sources.json"
            p.parent.mkdir(parents=True)
            p.write_text('{"smart_money_h10":{"existing":true}}')
            cache={}
            refresh.refresh_once(p,cache,clock=self.clock,fetch=self.fetch,query=self.query,bls_fetch=self.bls_fetch)
            first=json.loads(p.read_text())
            self.assertTrue(first["news_sentiment"]["source_verified"])
            self.assertNotIn("source_verified",first["polymarket_h11"])
            self.assertEqual(len(self.calls),7)
            self.now+=timedelta(minutes=3);self.mid=.38
            refresh.refresh_once(p,cache,clock=self.clock,fetch=lambda url,headers:(None,{}),query=self.query,bls_fetch=self.bls_fetch)
            self.now+=timedelta(minutes=3);self.mid=.44
            refresh.refresh_once(p,cache,clock=self.clock,fetch=lambda url,headers:(None,{}),query=self.query,bls_fetch=self.bls_fetch)
            row=json.loads(p.read_text())
            self.assertTrue(row["smart_money_h10"]["existing"])
            self.assertEqual(first["news_sentiment"]["known_at_utc"],row["news_sentiment"]["known_at_utc"])
            self.assertGreaterEqual(row["polymarket_h11"]["observed_probability_delta"],.10)
            self.assertEqual(row["polymarket_h11"]["event_scope"],"market")
            self.assertEqual(row["polymarket_h11"]["market_id"],"123")
            self.assertLess(p.stat().st_size,5000)
            from paper_evaluator.v3_paper_native_scanner_input_v1 import existing_source_hints
            hints=existing_source_hints(source=Path(tmp)/"State"/"v2r4-ws-shadow-events",
                clock=self.clock,read_json=lambda path:json.loads(path.read_text()),cache={})
            self.assertEqual({h["scope"] for h in hints},{"market","coin"})
            self.assertEqual(len(hints),3)
    def test_coin_specific_polymarket_event_has_explicit_yes_outcome_not_a_price_forecast(self):
        coin={**self.market,"id":"456","question":"Will a Solana ETF be approved?",
              "clobTokenIds":'["3","4"]'}
        bad={**coin,"id":"789","question":"Will Solana reach $200?"}
        multiple={**coin,"id":"790","question":"Will a Solana or Ethereum ETF be approved?"}
        events=[{"active":True,"closed":False,"markets":[coin,bad,multiple]}]
        markets=refresh.coin_event_markets(events)
        self.assertEqual([(m["market_id"],m["pair"]) for m in markets],[("456","SOL/EUR")])
        p=markets[0]
        old={**p,"midpoint":.3,"known_at_utc":self.now.isoformat()}
        self.now+=timedelta(minutes=3)
        new={**p,"midpoint":.48,"known_at_utc":self.now.isoformat()}
        hint=refresh.probability_hint(old,new,self.now,scope="coin",pairs=("SOL/EUR",))
        self.assertEqual(hint["pair"],"SOL/EUR")
        self.assertIs(hint["direct_positive_outcome_for_pair"],True)
        ambiguous={**new,"question":"Will Solana ETF approval be delayed?"}
        unqualified=refresh.probability_hint(old,ambiguous,self.now,scope="coin",pairs=("SOL/EUR",))
        self.assertNotIn("direct_positive_outcome_for_pair",unqualified)
        self.assertEqual(refresh.fresh_scoped_events({"BAD/EUR":{"pair":"BAD/EUR","source_verified":True,
            "observed_at_utc":"invalid"}},[hint],self.now),{"SOL/EUR":hint})

    def test_source_failures_do_not_create_or_refresh_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"latest-verified-sources.json"
            def failing(*args): raise TimeoutError()
            refresh.refresh_once(p,{},clock=self.clock,fetch=failing,query=failing,bls_fetch=failing)
            out=json.loads(p.read_text())
            self.assertNotIn("source_verified",out["news_sentiment"])
            self.assertNotIn("source_verified",out["polymarket_h11"])
            self.assertEqual(out["news_sentiment"]["public_refresh"]["providers"]["FED"],"TimeoutError")
            self.assertIsNone(refresh.official_event(self.rss("FED",self.now-timedelta(hours=1)),"FED",self.now))
            self.assertIsNone(refresh.official_event(self.rss("FED").replace(b"www.federalreserve.gov",b"example.org"),"FED",self.now))
    def test_worker_stops_independently_and_has_no_trade_dependency(self):
        class Stop:
            done=False
            def is_set(self): return self.done
            def wait(self,seconds):
                self.done=True
                self.seconds=seconds
        stop=Stop()
        with patch.object(refresh,"refresh_once") as call:
            refresh.run_refresh(Path("unused"),stop)
        call.assert_called_once()
        self.assertEqual(stop.seconds,refresh.POLL_SECONDS)

    def bls_fetch(self):
        return bls_payload("2026-11","2026-11")


def bls_payload(cpi,jobs):
    return {"status":"REQUEST_SUCCEEDED","Results":{"series":[
        {"seriesID":sid,"data":[{"year":period[:4],"period":"M"+period[5:],"value":"42.5"}]}
        for sid,period in zip(refresh.BLS_SERIES,(cpi,jobs,jobs))]}}


class BLSReleaseTest(unittest.TestCase):
    def setUp(self):
        self.now=datetime(2026,12,21,12,tzinfo=timezone.utc)
        self.calls=0
        self.payload=bls_payload("2026-11","2026-11")
        self.state={}
    def query(self):
        self.calls+=1
        return self.payload
    def step(self,context=None):
        self.state,event=refresh.refresh_bls(context or {},self.state,self.now,lambda:self.now,self.query)
        return event
    def test_bootstrap_release_dates_and_no_replay_after_restart(self):
        self.assertIsNone(self.step())
        self.assertEqual(self.state["status"],"OK")
        self.now=datetime(2027,1,7,13,30,tzinfo=timezone.utc)
        self.assertIsNone(self.step())
        self.assertEqual(self.calls,1)
        self.now=datetime(2027,1,8,13,30,tzinfo=timezone.utc)
        self.assertIsNone(self.step())  # API still old
        self.now+=timedelta(minutes=3)
        self.payload=bls_payload("2026-11","2026-12")
        event=self.step()
        self.assertEqual(event["news_category"],"BLS_JOBS")
        self.assertEqual(event["observed_at_utc"],self.now.isoformat())
        self.state=json.loads(json.dumps(self.state))  # restart / persistent cache
        self.now+=timedelta(minutes=3)
        self.assertIsNone(self.step())
        self.assertEqual(self.calls,3)
        self.now=datetime(2027,1,13,13,30,tzinfo=timezone.utc)
        self.payload=bls_payload("2026-12","2026-12")
        self.assertEqual(self.step()["news_category"],"BLS_CPI")
        self.assertEqual(self.calls,4)
    def test_delayed_data_catchup_not_news_and_partial_jobs(self):
        self.step()
        self.now=datetime(2027,1,8,13,30,tzinfo=timezone.utc)
        self.payload=bls_payload("2026-11","2026-12")
        self.payload["Results"]["series"][2]["data"][0]["period"]="M11"
        self.assertIsNone(self.step())
        self.now+=timedelta(minutes=3)
        self.payload=bls_payload("2026-11","2026-12")
        self.assertEqual(self.step()["news_category"],"BLS_JOBS")
        self.now=datetime(2027,1,13,15,tzinfo=timezone.utc)
        self.payload=bls_payload("2026-12","2026-12")
        self.assertIsNone(self.step())
        self.assertEqual(self.state["latest"][refresh.BLS_SERIES[0]]["period"],"2026-12")
    def test_missing_calendar_weekday_window_and_recent_observation(self):
        self.now=datetime(2028,1,3,13,27,tzinfo=timezone.utc)
        self.payload=bls_payload("2027-11","2027-11")
        self.assertIsNone(self.step())
        self.now+=timedelta(minutes=3)
        self.payload=bls_payload("2027-11","2027-12")
        self.assertEqual(self.step()["news_category"],"BLS_JOBS")
        self.assertIsNone(self.state["last_release"]["scheduled_at_utc"])
    def test_original_candidate_path_requires_actual_upward_market(self):
        from paper_evaluator import v3_paper_native_scanner_input_v1 as scanner
        self.step()
        self.now=datetime(2027,1,8,13,30,tzinfo=timezone.utc)
        self.payload=bls_payload("2026-11","2026-12")
        event=self.step()
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); context=root/"Research/V3Paper/context"
            context.mkdir(parents=True)
            state=root/"State";state.mkdir()
            (context/"latest-verified-sources.json").write_text(json.dumps({"news_sentiment":event}))
            source=state/"absent-scanner"; base={"BTC/EUR":100,"ETH/EUR":100,"FAST/EUR":100,"OTHER/EUR":100}
            def snapshot(prices,cache):
                ts=self.now.isoformat()
                (state/"kraken-eur-ticker-latest.json").write_text(json.dumps({
                    "kind":"MINIPC_KRAKEN_EUR_TICKER_LATEST_V1","public_data_only":True,
                    "written_at_utc":ts,"pair_count":len(prices),"pairs":{
                        pair:{"symbol":pair,"last_eur":price,"received_at_utc":ts,"change24_pct":0}
                        for pair,price in prices.items()}}))
                return scanner.early_market_events(source=source,clock=lambda:self.now,
                    read_json=lambda p:json.loads(p.read_text()),cache=cache,universe_size=len(prices))
            cache={}
            self.assertEqual(snapshot(base,cache),{})
            self.now+=timedelta(minutes=1)
            self.assertEqual(snapshot({**base,"FAST/EUR":100.4},cache),{})
            self.now+=timedelta(minutes=1)
            result=snapshot({**base,"BTC/EUR":100.2,"ETH/EUR":100.2,"FAST/EUR":100.7,"OTHER/EUR":100.2},cache)
            self.assertEqual(result["FAST/EUR"]["reasons"],["SOURCE_ASSISTED_EARLY_REVIEW"])
            self.assertEqual(result["FAST/EUR"]["optional_source_hints"][0]["source_owner"],"OFFICIAL_PUBLIC_BLS_API")
            self.assertFalse(result["FAST/EUR"]["real_money_actions_enabled"])

    def test_wrong_payload_and_dst(self):
        self.payload={"status":"REQUEST_NOT_PROCESSED"}
        self.assertIsNone(self.step())
        self.assertEqual(self.state["status"],"ValueError")
        self.assertNotIn("latest",self.state)
        self.assertEqual(refresh.bls_schedule(datetime(2027,11,1,tzinfo=timezone.utc),{})["BLS_JOBS"].hour,12)
        self.assertEqual(refresh.bls_schedule(datetime(2027,11,1,tzinfo=timezone.utc),{})["BLS_CPI"].hour,13)
