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
        domain={"FED":"www.federalreserve.gov","BLS_CPI":"www.bls.gov","BLS_JOBS":"www.bls.gov","BEA":"www.bea.gov"}[family]
        title={"FED":"Federal Reserve issues FOMC statement","BLS_CPI":"Consumer Price Index",
               "BLS_JOBS":"Employment Situation","BEA":"Personal Income and Outlays"}[family]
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
    def test_regular_collection_and_original_context(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"Research"/"V3Paper"/"context"/"latest-verified-sources.json"
            p.parent.mkdir(parents=True)
            p.write_text('{"smart_money_h10":{"existing":true}}')
            cache={}
            refresh.refresh_once(p,cache,clock=self.clock,fetch=self.fetch,query=self.query)
            first=json.loads(p.read_text())
            self.assertTrue(first["news_sentiment"]["source_verified"])
            self.assertNotIn("source_verified",first["polymarket_h11"])
            self.assertEqual(len(self.calls),7)
            self.now+=timedelta(minutes=3);self.mid=.38
            refresh.refresh_once(p,cache,clock=self.clock,fetch=lambda url,headers:(None,{}),query=self.query)
            self.now+=timedelta(minutes=3);self.mid=.44
            refresh.refresh_once(p,cache,clock=self.clock,fetch=lambda url,headers:(None,{}),query=self.query)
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
            self.assertEqual({h["scope"] for h in hints},{"market"})
            self.assertEqual(len(hints),2)
    def test_source_failures_do_not_create_or_refresh_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"latest-verified-sources.json"
            def failing(*args): raise TimeoutError()
            refresh.refresh_once(p,{},clock=self.clock,fetch=failing,query=failing)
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

if __name__=="__main__":
    unittest.main()
