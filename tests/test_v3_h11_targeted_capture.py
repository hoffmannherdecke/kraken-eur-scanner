"""Existing H11 capture: targeted source read only, never a trade signal."""
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest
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

if __name__=="__main__":
    unittest.main()
