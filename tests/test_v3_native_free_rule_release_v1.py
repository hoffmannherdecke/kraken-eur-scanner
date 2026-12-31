"""Native existing-owner free P4 integration is no-model and non-replayable.

These are offline source/receipt tests, not physical Cloud/CAS authorizations.
"""
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from paper_evaluator import evaluate
from paper_evaluator.v3_paper_minipc_one_candidate_v1 import (
    one_candidate, _RELEASED_MODEL_NATIVE_OWNER,
)
from paper_evaluator import v3_paper_minipc_selective_tick_v1 as native
from tests.test_v3_paper_minipc_one_candidate_v1 import (
    fixture, fake_acquire, stage_scanner_original, SID,
)
from tests.test_v2r4_v3_entry_handoff_probe import dt
from paper_evaluator.v3_experimental_paper_journal_v1 import make_receipt, store_receipt_explicitly


class FreeRuleNativeTests(unittest.TestCase):
    def test_macro_reaction_reaches_real_p4_allocation_and_position_review(self):
        from tests.test_rule_based_paper_decision_v1 import source_fixture,iso,NOW
        from tests.test_v3_full_entry_decision_candidate_v1 import fixture as p4fixture
        from paper_evaluator.v3_full_entry_decision_candidate_v1 import validate_free_rule_based_entry
        from paper_evaluator.v3_paper_context_bridge_v1 import fuse_existing_sources
        from paper_evaluator.v3_paper_position_protection_v1 import position_source_review
        candidate,quote,ctx,*_=source_fixture()
        ev=ctx["candidate_entry_evidence"]
        horizons={str(k):{"return_pct":7.,"efficiency":.95,"range_pct":8.,
                  "support_eur":97.,"resistance_eur":110.} for k in (15,30,60,240)}
        ev["frames"]["15"]["economic_horizons"]=horizons
        pair=candidate["pair"]
        meta=dict(p4fixture()[4],pair=pair,observed_at_utc=iso(-1),ordermin=.01,costmin=.5)
        quote.update(pair=pair,observed_at_utc=iso(-1),spread_pct=(100-99.9)/99.95*100)
        eligibility=dict(p4fixture()[0],source_candidate_id=candidate["candidate_id"],pair=pair,
                         new_snapshot_known_at_utc=ev["known_at_utc"])
        ctx["economic_history"]={"pair":pair,"trade_ack_complete":True,"spendable_cash_eur":800.,"budget_eur":800.}
        row=dict(source_verified=True,source_owner="OFFICIAL_PUBLIC_MACRO_RSS",source_id="macro",
                 observed_at_utc=iso(-3600),known_at_utc=iso(-3590),official_confirmation=True)
        ctx["research_context"]=fuse_existing_sources({"macro_h5":row},decision_at_utc=iso(0),pair=pair)
        def decide():
            return validate_free_rule_based_entry(eligibility,candidate,ev,quote,meta,
                decision_at_utc=iso(0),source_assisted_entry=ctx["source_assisted_entry"],economic_context=ctx)
        first=decide()
        ctx["source_macro_reaction"]=dict(pair=pair,source_id="macro",event_at_utc=iso(-3600),
            known_at_utc=iso(-3590),reaction_at_utc=iso(-3400),direction=1)
        second=decide()
        self.assertEqual(first["decision"],"BUY_SCOUT")
        self.assertEqual(second["decision"],"BUY_SCOUT")
        self.assertGreater(second["scout_eur"],first["scout_eur"])
        self.assertEqual(second["stop_eur"],first["stop_eur"])
        ctx["native_closed_15m_horizons"]={"pair":pair,"last_closed_at_utc":
            datetime.fromtimestamp(int(NOW.timestamp())//900*900,timezone.utc).isoformat(),
            "observed_at_utc":iso(0),"known_at_utc":iso(0),"horizons":horizons}
        p={"fill":{"pair":pair,"known_at_utc":iso(-7200),"data":{}}}
        q={"bid":99.9,"ask":100.,"spread_pct":quote["spread_pct"]}
        position=position_source_review(p,q,iso(0),ctx)
        self.assertGreater(position["research_contributions"]["macro_h5"],0)
        ctx["source_macro_reaction"]["pair"]="OTHER/EUR"
        self.assertEqual(decide()["scout_eur"],first["scout_eur"])
        self.assertNotIn("macro_h5",position_source_review(p,q,iso(0),ctx)["research_contributions"])

    def test_h10_incremental_cursor_deduplicates_and_unchanged_cache(self):
        from paper_evaluator import v3_paper_public_source_refresh_v1 as refresh
        now=[datetime(2026,12,31,15,tzinfo=timezone.utc)]
        start=now[0]
        cache={"source_universe":("UNI/EUR",),"priority_pairs":("UNI/EUR",)}
        calls=[]
        def query(payload):
            calls.append(payload)
            return [{"coin":"UNI","tid":1,"px":"4","sz":"1000","dir":"Open Long",
                     "time":int((start-timedelta(seconds=1)).timestamp()*1000)}]
        for _ in range(10):row=refresh.refresh_h10_local(cache,clock=lambda:now[0],query=query)
        original=row["public_refresh"]["latest_coin_events"]["UNI/EUR"]
        revisions={w:s["revision"] for w,s in cache["h10_local_states"].items()}
        now[0]+=timedelta(seconds=180)
        updated=refresh.refresh_h10_local(cache,clock=lambda:now[0],query=query)
        self.assertEqual(len(calls),22)
        self.assertGreater(calls[-1]["startTime"],int((now[0]-timedelta(minutes=30)).timestamp()*1000))
        self.assertEqual(original,updated["public_refresh"]["latest_coin_events"]["UNI/EUR"])
        self.assertEqual(revisions,{w:s["revision"] for w,s in cache["h10_local_states"].items()})
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"latest.json"
            self.assertTrue(refresh.write_context(path,{"smart_money_h10":updated}))
            self.assertFalse(refresh.write_context(path,{"smart_money_h10":updated}))

    def test_slow_provider_does_not_block_independent_lanes_or_decision(self):
        import threading
        from paper_evaluator import v3_paper_public_source_refresh_v1 as refresh
        from tests.test_rule_based_paper_decision_v1 import source_fixture,iso
        from paper_evaluator.rule_based_paper_decision_v1 import assess
        stop=threading.Event(); release=threading.Event(); entered=threading.Event()
        progressed={lane:threading.Event() for lane in ("derivatives","onchain","h10_cloud","polymarket","h10")}
        def news_or_poly(path,cache,*,lane,publish):
            if lane=="news":
                entered.set(); release.wait(5); raise OSError("provider unavailable")
            progressed[lane].set();return {}
        def h10(cache):
            progressed["h10"].set();return {}
        def pair(cache,lane):
            if lane=="prepare":return {"source_universe":("UNI/EUR",),"priority_pairs":("UNI/EUR",)}
            return lambda:progressed[lane].set()
        with tempfile.TemporaryDirectory() as tmp, patch.object(refresh,"refresh_once",side_effect=news_or_poly), patch.object(refresh,"refresh_h10_local",side_effect=h10):
            worker=threading.Thread(target=refresh.run_refresh,args=(Path(tmp)/"cache.json",stop),kwargs={"pair_refresh":pair})
            worker.start()
            try:
                self.assertTrue(entered.wait(2))
                for lane,event in progressed.items():self.assertTrue(event.wait(3),lane)
                self.assertFalse(release.is_set())
                self.assertEqual(assess(*source_fixture(),decision_at_utc=iso(0),v3_paper_entry_profile=True)["decision"],"BUY_SCOUT")
                stop.set();worker.join(2)
                self.assertFalse(worker.is_alive())
            finally:
                stop.set();release.set();worker.join(5)

    def test_current_scoped_sources_replace_unrelated_top_and_route_macro(self):
        from paper_evaluator.v3_paper_context_bridge_v1 import fuse_existing_sources
        now=datetime(2026,12,31,15,tzinfo=timezone.utc)
        common={"source_verified":True,"source_owner":"OFFICIAL_PUBLIC_SEC_RSS","source_id":"old",
            "observed_at_utc":(now-timedelta(hours=2)).isoformat(),
            "known_at_utc":(now-timedelta(hours=2)).isoformat(),"official_confirmation":True}
        scoped={**common,"pair":"UNI/EUR","source_id":"uni","event_scope":"coin","scope_verified":True,
            "sentiment":"POSITIVE","coin_relevance_verified":True,"direct_pair_beneficiary":True,
            "impact_mechanism":"OFFICIAL_COIN_ETF_REGULATORY_OUTCOME"}
        macro={**common,"source_owner":"OFFICIAL_PUBLIC_MACRO_RSS","source_id":"macro",
            "event_scope":"market","scope_verified":True,"news_category":"FED"}
        rows={"news_sentiment":{**common,"pair":"OTHER/EUR","public_refresh":{
            "latest_coin_events":{"UNI/EUR":scoped},"latest_macro_event":macro}}}
        result=fuse_existing_sources(rows,decision_at_utc=now.isoformat(),pair="UNI/EUR")["sources"]
        self.assertEqual(result["news_sentiment"]["source_id"],"uni")
        self.assertEqual(result["macro_h5"]["source_id"],"macro")
        unrelated=fuse_existing_sources(rows,decision_at_utc=now.isoformat(),pair="ETH/EUR")["sources"]
        self.assertNotEqual(unrelated["news_sentiment"]["state"],"AVAILABLE_PIT_CONTEXT_ONLY")
        from paper_evaluator.rule_based_paper_decision_v1 import economic_research_context,economic_context_witness
        ctx={"research_context":{"sources":result},"source_macro_reaction":{
            "pair":"UNI/EUR","source_id":"macro","event_at_utc":macro["observed_at_utc"],
            "known_at_utc":macro["known_at_utc"],"reaction_at_utc":(now-timedelta(minutes=110)).isoformat(),"direction":1}}
        score,weights=economic_research_context(ctx,now,.8,1.5)
        self.assertGreater(weights["news_sentiment"],0)
        self.assertGreater(weights["macro_h5"],0)
        self.assertEqual(economic_research_context(economic_context_witness(ctx,"UNI/EUR"),now,.8,1.5),(score,weights))
        # No macro direction from the publication alone.
        ctx.pop("source_macro_reaction")
        self.assertNotIn("macro_h5",economic_research_context(ctx,now,.8,1.5)[1])

    def test_source_age_not_refreshed_by_poll_and_neutral_odds_not_trade_signal(self):
        from paper_evaluator.v3_paper_context_bridge_v1 import fuse_existing_sources
        now=datetime(2026,12,31,15,tzinfo=timezone.utc)
        row={"source_verified":True,"source_owner":"EXISTING_H11_POLYMARKET_TARGETED_CAPTURE",
            "source_id":"m","market_id":"m","pair":"UNI/EUR","scope_verified":True,"event_scope":"coin",
            "observed_at_utc":(now-timedelta(hours=3)).isoformat(),"known_at_utc":now.isoformat(),
            "market_liquidity_usd":2000,"yes_midpoint":.5,"market_resolved":False}
        states=lambda x:fuse_existing_sources({"polymarket_h11":x},decision_at_utc=now.isoformat(),pair="UNI/EUR")["sources"]
        self.assertEqual(states(row)["polymarket_h11"]["state"],"STALE_OPTIONAL")
        row["observed_at_utc"]=(now-timedelta(seconds=30)).isoformat()
        result=states({"public_refresh":{"latest_coin_events":{"UNI/EUR":row}}})
        self.assertEqual(result["polymarket_h11"]["state"],"AVAILABLE_PIT_CONTEXT_ONLY")
        from paper_evaluator.rule_based_paper_decision_v1 import economic_research_context
        self.assertEqual(economic_research_context({"research_context":{"sources":result}},now,.9,1.5),(0.,{}))

    def test_local_h10_original_cohort_coverage_and_no_trade_authority(self):
        from paper_evaluator import v3_paper_public_source_refresh_v1 as refresh
        from paper_evaluator.v3_paper_context_bridge_v1 import fuse_existing_sources
        from paper_evaluator.rule_based_paper_decision_v1 import economic_research_context
        manifest=json.loads((Path(__file__).resolve().parents[1]/"research/v3/h10-trader-cohort-v1.json").read_text())
        self.assertEqual(set(refresh.H10_PRIMARY_COHORT),{t["address"].lower() for t in manifest["traders"] if t["role"].upper()=="PRIMARY"})
        now=datetime(2026,12,31,15,tzinfo=timezone.utc)
        cache={"source_universe":("UNI/EUR",)}
        calls=[]
        def query(payload):
            calls.append(payload["user"])
            return [{"coin":"UNI","tid":1,"px":"4","sz":"1000","dir":"Open Long",
                "time":int((now-timedelta(minutes=2)).timestamp()*1000)}]
        for i in range(10):
            row=refresh.refresh_h10_local(cache,clock=lambda:now,query=query)
            if i<7:self.assertEqual(row["public_refresh"]["qualified_pairs"],0)
        self.assertEqual(len(set(calls)),20)
        source=row["public_refresh"]["latest_coin_events"]["UNI/EUR"]
        self.assertTrue(source["research_consensus_not_buy_authority"])
        self.assertNotIn("onchain_fills_confirmed",source)
        self.assertEqual(source["independent_wallet_count"],20)
        ctx={"research_context":fuse_existing_sources({"smart_money_h10":row},decision_at_utc=now.isoformat(),pair="UNI/EUR")}
        self.assertGreater(economic_research_context(ctx,now,.2,1.5)[0],0)
        # No synthetic new fill at the current read time; expired coverage removed.
        later=now+timedelta(minutes=40)
        empty=refresh.refresh_h10_local(cache,clock=lambda:later,query=lambda _:[])
        self.assertEqual(empty["public_refresh"]["qualified_pairs"],0)

    def test_second_derivative_venue_requires_identical_contract_history(self):
        from paper_evaluator.v3_paper_public_source_refresh_v1 import refresh_hyperliquid_derivatives
        t=[datetime(2026,12,31,15,tzinfo=timezone.utc)]
        cache={}
        oi=[100.]
        def query(payload):
            self.assertEqual(payload["type"],"metaAndAssetCtxs")
            return [{"universe":[{"name":"UNI"},{"name":"kUNI"}]},
                    [{"markPx":"4.01","oraclePx":"4","funding":".0001","openInterest":str(oi[0])},
                     {"markPx":"4","oraclePx":"4","funding":".0001","openInterest":"20"}]]
        pairs={"UNI/EUR","KUNI/EUR"}
        self.assertEqual(refresh_hyperliquid_derivatives(pairs,cache,clock=lambda:t[0],query=query),{})
        t[0]+=timedelta(minutes=1);oi[0]=110.
        rows=refresh_hyperliquid_derivatives(pairs,cache,clock=lambda:t[0],query=query)
        self.assertEqual(set(rows),{"UNI/EUR"})
        self.assertAlmostEqual(rows["UNI/EUR"]["derivatives_h2"]["open_interest_delta_pct"],10.)
        self.assertEqual(rows["UNI/EUR"]["derivatives_h2"]["funding_venue"],"HYPERLIQUID_HOURLY_FUNDING")

    def test_chain_tvl_is_not_exchange_flow(self):
        from paper_evaluator.v3_paper_public_source_refresh_v1 import refresh_chain_tvl
        now=datetime(2026,12,31,15,tzinfo=timezone.utc)
        data=[{"date":int(datetime(2026,12,d,tzinfo=timezone.utc).timestamp()),"tvl":v}
            for d,v in ((29,100.),(30,90.),(31,1000.))]
        result=refresh_chain_tvl({"ETH/EUR"},set(),{"ETH/EUR"},{},clock=lambda:now,query=lambda _:data)
        row=result["ETH/EUR"]["onchain_tvl_context"]
        self.assertAlmostEqual(row["chain_tvl_change_pct"],-10.)
        self.assertNotIn("netflow_direction",row)

    def test_existing_pair_research_sources_reach_pit_economic_scoring(self):
        from paper_evaluator.v3_paper_public_source_refresh_v1 import (
            refresh_derivative_batch, refresh_onchain_batch, source_pair_batch)
        from paper_evaluator.v3_paper_context_bridge_v1 import fuse_existing_sources
        from paper_evaluator.rule_based_paper_decision_v1 import economic_research_context
        moment=[datetime(2026,12,28,12,tzinfo=timezone.utc)]
        quantity=[100.]
        calls=[]
        pairs={"BTC/EUR","ZEC/EUR","LINK/EUR","DOGE/EUR","UNKNOWN/EUR"}
        def query(url):
            calls.append(url)
            if "futures.kraken" in url:
                return {"result":"success","serverTime":moment[0].isoformat(),"tickers":[
                    dict(symbol="PF_"+base+"USD",pair=base+":USD",tag="perpetual",suspended=False,
                         markPrice=101,indexPrice=100,fundingRate=.1,openInterest=quantity[0])
                    for base in ("XBT","ZEC","LINK","DOGE")]+[
                    dict(symbol="PF_1000UNKNOWNUSD",pair="UNKNOWN:USD",tag="perpetual",suspended=False,
                         markPrice=101,indexPrice=100,fundingRate=.1,openInterest=quantity[0])]}
            if "coinmetrics" in url:
                return {"data":[dict(asset=asset,time="2026-12-27T00:00:00Z",
                    AssetEODCompletionTime=str(int(datetime(2026,12,28,3,tzinfo=timezone.utc).timestamp())),
                    FlowInExUSD="1000",FlowOutExUSD="500") for asset in ("btc","zec","link","doge")]+[
                    dict(asset="unrelated",time="invalid")]}
            self.fail("unexpected provider")
        cache={}
        rows=refresh_onchain_batch({"ZEC/EUR"},pairs,cache,clock=lambda:moment[0],query=query)
        self.assertEqual(set(rows),pairs-{"UNKNOWN/EUR"})
        self.assertEqual(refresh_derivative_batch(pairs,cache,clock=lambda:moment[0],query=query),{})
        moment[0]+=timedelta(seconds=30)
        self.assertEqual(refresh_derivative_batch(pairs,cache,clock=lambda:moment[0],query=query),{})
        moment[0]+=timedelta(seconds=30)
        quantity[0]=110.
        derivatives=refresh_derivative_batch(pairs,cache,clock=lambda:moment[0],query=query)
        self.assertEqual(set(derivatives),pairs-{"UNKNOWN/EUR"})
        self.assertEqual(refresh_onchain_batch({"ZEC/EUR"},pairs,cache,clock=lambda:moment[0],query=query),{})
        self.assertEqual(len([u for u in calls if "coinmetrics" in u]),1)
        self.assertEqual(len([u for u in calls if "futures.kraken" in u]),2)
        for pair in derivatives:
            values={**rows[pair],**derivatives[pair]}
            self.assertAlmostEqual(values["derivatives_h2"]["open_interest_delta_pct"],10.)
            context={"research_context":fuse_existing_sources(values,decision_at_utc=moment[0].isoformat(),pair=pair)}
            score,contributions=economic_research_context(context,moment[0],0.,1.5)
            self.assertLess(score,0.)
            self.assertLess(contributions["derivatives_h2"],0.)
            self.assertLess(contributions["onchain_h8"],0.)
            wrong={"research_context":fuse_existing_sources(values,decision_at_utc=moment[0].isoformat(),pair="UNKNOWN/EUR")}
            self.assertEqual(economic_research_context(wrong,moment[0],0.,1.5),(0.,{}))

    def test_free_onchain_activity_does_not_require_paid_exchange_flows(self):
        from paper_evaluator.v3_paper_public_source_refresh_v1 import refresh_onchain_batch
        from paper_evaluator.v3_paper_context_bridge_v1 import fuse_existing_sources
        from paper_evaluator.rule_based_paper_decision_v1 import economic_research_context
        moment=datetime(2026,12,28,12,tzinfo=timezone.utc)
        def query(url):
            self.assertIn("AdrActCnt",url)
            return {"data":[dict(asset="zec",time=f"2026-12-{day}T00:00:00Z",
                    AssetEODCompletionTime=str(int(datetime(2026,12,day+1,3,tzinfo=timezone.utc).timestamp())),
                    AdrActCnt=str(count)) for day,count in ((26,100),(27,150))]}
        rows=refresh_onchain_batch({"ZEC/EUR"},set(),{},clock=lambda:moment,query=query)
        value=rows["ZEC/EUR"]["onchain_h8"]
        self.assertNotIn("netflow_direction",value)
        self.assertEqual(value["active_addresses_change_pct"],50.)
        ctx={"research_context":fuse_existing_sources(rows["ZEC/EUR"],decision_at_utc=moment.isoformat(),pair="ZEC/EUR")}
        self.assertGreater(economic_research_context(ctx,moment,.8,1.5)[0],0.)
        self.assertEqual(economic_research_context(ctx,moment,0.,1.5)[0],0.)
        self.assertLess(economic_research_context(ctx,moment,-.8,1.5)[0],0.)

    def test_official_news_and_polymarket_direction_reach_native_decision(self):
        from paper_evaluator import v3_paper_native_scanner_input_v1 as scanner
        from paper_evaluator.v3_paper_public_source_refresh_v1 import official_event, probability_hint, regulatory_outcome
        from paper_evaluator.rule_based_paper_decision_v1 import qualitative_thesis
        from email.utils import format_datetime
        from tests.test_rule_based_paper_decision_v1 import NOW
        from pathlib import Path
        import tempfile,json
        stamp=format_datetime(NOW-timedelta(minutes=2))
        raw=f"<rss><channel><item><title>SEC Approves Spot Bitcoin ETFs</title><link>https://www.sec.gov/news/positive</link><pubDate>{stamp}</pubDate></item><item><title>SEC Rejects Solana ETF</title><link>https://www.sec.gov/news/negative</link><pubDate>{stamp}</pubDate></item></channel></rss>".encode()
        news=official_event(raw,"SEC",NOW,all_scoped=True)
        self.assertEqual({row["pair"]:row["sentiment"] for row in news},{"BTC/EUR":"POSITIVE","SOL/EUR":"NEGATIVE"})
        self.assertIsNone(regulatory_outcome("Will the SEC not approve a Bitcoin ETF?",question=True))
        for question,expected in (("Will SEC approve a Bitcoin ETF?", "POSITIVE"),("Will SEC reject a Bitcoin ETF?","NEGATIVE")):
            direction=regulatory_outcome(question,question=True)
            self.assertEqual(direction,expected)
            new={"market_id":"123","yes_token_id":"1","no_token_id":"2","midpoint":.6,
                 "market_liquidity_usd":20000.,"known_at_utc":NOW.isoformat(),
                 "yes_economic_direction":direction,"question":question}
            old={**new,"known_at_utc":(NOW-timedelta(minutes=3)).isoformat(),"midpoint":.4}
            poly=probability_hint(old,new,NOW,scope="coin",pairs=["BTC/EUR"])
            # Smaller moves count only with independently witnessed
            # non-overlapping order-book intervals, not midpoint noise.
            small_old={**old,"midpoint":.45,"yes_bid":.44,"yes_ask":.46,"book_at_utc":old["known_at_utc"]}
            small_new={**new,"midpoint":.50,"yes_bid":.49,"yes_ask":.51,"book_at_utc":new["known_at_utc"]}
            self.assertIsNotNone(probability_hint(small_old,small_new,NOW,scope="coin",pairs=["BTC/EUR"]))
            noisy={**small_new,"midpoint":.46,"yes_bid":.45,"yes_ask":.47}
            self.assertIsNone(probability_hint(small_old,noisy,NOW,scope="coin",pairs=["BTC/EUR"]))
            with tempfile.TemporaryDirectory() as tmp:
                source=Path(tmp)/"State"/"events"
                path=Path(tmp)/"Research"/"V3Paper"/"context"/"latest-verified-sources.json"
                path.parent.mkdir(parents=True)
                path.write_text(json.dumps({"polymarket_h11":poly}))
                hints=scanner.existing_source_hints(source=source,clock=lambda:NOW,
                     read_json=lambda p:json.loads(p.read_text()),cache={},pair="BTC/EUR")
                self.assertEqual(hints[0]["economic_direction"],expected)
                thesis=qualitative_thesis({"source_event_hints":hints},"BTC/EUR",NOW,{})
                self.assertEqual(thesis["direct_direction"],expected)

    def test_dynamic_coin_attribution_and_confirmed_spot_notice(self):
        NOW=datetime(2026,12,31,12,tzinfo=timezone.utc)
        from email.utils import format_datetime
        from paper_evaluator import v3_paper_public_source_refresh_v1 as refresh
        universe={f"{x}/EUR" for x in ("ACU","NIGHT","CC","FHE","DASH","CTC")}
        for pair in universe:
            ticker=pair.split("/")[0]
            self.assertEqual(refresh.named_coin(f"Listing ({ticker})",universe),pair)
        self.assertIsNone(refresh.named_coin("NIGHT falls",universe))
        self.assertIsNone(refresh.named_coin("Listing ($ACU) and $NIGHT",universe))
        def notice(title):
            xml=f"<rss><channel><item><title>{title}</title><link>https://blog.kraken.com/post</link><pubDate>{format_datetime(NOW-timedelta(minutes=1))}</pubDate></item></channel></rss>"
            return refresh.official_event(xml.encode(),"KRAKEN_NEWS",NOW,all_scoped=True,universe=universe)
        self.assertTrue(any(r.get("sentiment")=="POSITIVE" for r in notice("ACU (ACU) now live for trading")))
        self.assertFalse(any(r.get("sentiment")=="POSITIVE" for r in notice("ACU (ACU) will soon be available for trading")))

    def test_broader_public_sources_batched_and_no_unconfirmed_direction(self):
        from paper_evaluator import v3_paper_public_source_refresh_v1 as refresh
        from paper_evaluator import v3_paper_native_scanner_input_v1 as scanner
        from email.utils import format_datetime
        now=[datetime(2026,12,29,12,tzinfo=timezone.utc)]
        def xml(title,link):
            return f"<rss><channel><item><title>{title}</title><link>{link}</link><pubDate>{format_datetime(now[0]-timedelta(minutes=1))}</pubDate></item></channel></rss>".encode()
        def fetch(url,headers):
            if "coindesk" in url:
                return xml("Chainlink network upgrade announced","https://www.coindesk.com/tech/article"),{}
            if "/rss/press.html" in url:
                return xml("ECB monetary policy decision","https://www.ecb.europa.eu/press/pr/date/article.html"),{}
            return b"<rss><channel/></rss>",{}
        markets=[]
        for i,name in enumerate(("Bitcoin","Ethereum","Solana","Chainlink","Avalanche","Cardano","Polkadot","Zcash","Aave","Filecoin"),1):
            markets.append({"id":str(i),"question":f"Will the SEC approve a {name} ETF?",
                "active":True,"closed":False,"outcomes":["Yes","No"],"clobTokenIds":[str(i),str(i+100)],
                "liquidityNum":20000+i})
        markets.append({**markets[0],"id":"99","question":"Will Bitcoin reach a price target?","clobTokenIds":["99","199"]})
        calls=[]
        def query(url):
            return [{"active":True,"closed":False,"markets":markets}]
        def books(tokens):
            calls.append(tuple(tokens))
            mid=.40 if len(calls)==1 else .55
            return [{"asset_id":t,"timestamp":str(int(now[0].timestamp()*1000)),
                     "bids":[{"price":str(mid-.01)}],"asks":[{"price":str(mid+.01)}]} for t in tokens]
        with tempfile.TemporaryDirectory() as tmp:
            source=Path(tmp)/"State"/"events"
            path=Path(tmp)/"Research"/"V3Paper"/"context"/"latest-verified-sources.json"
            cache={"priority_pairs":{"BTC/EUR"}}
            for _ in range(2):
                refresh.refresh_once(path,cache,clock=lambda:now[0],fetch=fetch,query=query,books_fetch=books,
                                     bls_fetch=lambda:{"status":"UNAVAILABLE"})
                now[0]+=timedelta(minutes=3)
            self.assertEqual(len(calls),2)
            self.assertGreater(len(calls[0]),3)
            self.assertIn("1",calls[0])
            self.assertNotIn("99",calls[0])
            hints=scanner.existing_source_hints(source=source,clock=lambda:now[0],
                 read_json=lambda p:json.loads(p.read_text()),cache={},pair="LINK/EUR")
            self.assertIn("macro_h5",{h["name"] for h in hints})
            publisher=next(h for h in hints if h["source_owner"]=="PUBLIC_PUBLISHER_EVENT_RSS")
            self.assertNotIn("economic_direction",publisher)
            self.assertEqual(publisher["pairs"],["LINK/EUR"])
            from paper_evaluator.rule_based_paper_decision_v1 import economic_source_score
            reaction=now[0].isoformat()
            context={"source_assisted_entry":{"pair":"LINK/EUR","reaction_at_utc":reaction,
                "short_returns_pct":{"ret1m":.5},"market_up_windows":["ret1m"],"market_down_windows":[],
                "hints":[publisher]}}
            frame={"last_closed_bar_end_utc":reaction}
            score,positive,negative=economic_source_score(context,"LINK/EUR",now[0],frame)
            self.assertGreater(score,0.)
            self.assertEqual(positive,["news_sentiment"])
            context["source_assisted_entry"]["short_returns_pct"]={"ret1m":0.}
            self.assertEqual(economic_source_score(context,"LINK/EUR",now[0],frame),(0.,[],[]))
            btc=scanner.existing_source_hints(source=source,clock=lambda:now[0],
                 read_json=lambda p:json.loads(p.read_text()),cache={},pair="BTC/EUR")
            self.assertTrue(any(h["name"]=="polymarket_h11" and h.get("economic_direction")=="POSITIVE" for h in btc))
            self.assertFalse(any(h["source_owner"]=="PUBLIC_PUBLISHER_EVENT_RSS" for h in btc))

    def test_partial_onchain_provider_retries_missing_asset_without_fake_data(self):
        from paper_evaluator.v3_paper_public_source_refresh_v1 import refresh_onchain_batch
        now=[datetime(2026,12,29,12,tzinfo=timezone.utc)]
        cache={}; calls=[]
        def query(url):
            calls.append(url)
            return {"data":[]}
        self.assertEqual(refresh_onchain_batch({"BTC/EUR"},set(),cache,clock=lambda:now[0],query=query),{})
        now[0]+=timedelta(minutes=59)
        self.assertEqual(refresh_onchain_batch({"BTC/EUR"},set(),cache,clock=lambda:now[0],query=query),{})
        self.assertEqual(len(calls),1)
        now[0]+=timedelta(minutes=1)
        refresh_onchain_batch({"BTC/EUR"},set(),cache,clock=lambda:now[0],query=query)
        self.assertEqual(len(calls),2)
        self.assertEqual(cache["onchain_status"]["qualified"],0)

    def test_source_queue_open_positions_priority_and_candidate_fairness(self):
        from paper_evaluator.v3_paper_public_source_refresh_v1 import source_pair_batch
        opened={"ZEC/EUR","SOL/EUR"}
        candidates={f"C{i}/EUR" for i in range(25)}
        attempts={}
        order=[]
        for now in range(0,300,10):
            batch=source_pair_batch(opened,candidates,attempts,now)
            if now<20:
                self.assertIn(batch[0],opened)
                self.assertIn(batch[1],candidates)
            order.extend(batch)
            attempts.update({pair:now for pair in batch})
        self.assertEqual(set(order),opened|candidates)
        self.assertEqual(len(order),27)
        self.assertEqual(source_pair_batch(opened,candidates,attempts,300),["SOL/EUR"])


    def test_no_release_capability_blocks_staged_free_paper(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            journal=root/"journal"; budget=root/"budget"
            journal.mkdir(); budget.mkdir()
            candidate=dict(fixture()[0],entry_origin="SCANNER",
                           action="REVIEW_ONLY_NOT_ORDER",altname="XBTEUR")
            stage_scanner_original(journal,candidate)
            with self.assertRaisesRegex(ValueError,"released OS owner"):
                one_candidate(
                    candidate=candidate,series_id=SID,local_receipts=journal,
                    model_reservations=budget,
                    admit_staged_scanner_one_free_rule=True,
                    acquire=lambda *_:self.fail("unreleased source fetch"),
                    clock=lambda:dt(12))
            self.assertFalse(list(budget.glob("*.reserved.json")))
            self.assertEqual(len(list(journal.glob("*.json"))),2)

    def test_original_locked_owner_writes_free_p4_and_never_model(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            journal=root/"journal"; capture=root/"capture";budget=root/"budget"
            journal.mkdir();capture.mkdir();budget.mkdir()
            candidate=dict(fixture()[0],kind="CANONICAL_CANDIDATE_HANDOFF_V1",
                           entry_origin="SCANNER",action="REVIEW_ONLY_NOT_ORDER",
                           altname="XBTEUR")
            preflight={
                "series_id":SID,"selected_candidates":[candidate],
                "ingress":{"capacity_deferred_originals":[]},
                "prospective_first_1m_capture_enrollment":[{"candidate_id":candidate["candidate_id"]}],
                "review_preflights":[{"candidate_id":candidate["candidate_id"],
                                      "eligible_for_full_model_review":True}],
                "paper_writer_active":False,"model_http_authorized":False,
            }
            def staged(**kwargs):
                stage_scanner_original(journal,candidate)
                return {"enrollment":[{"status":"FIRST_CLOSED_MINUTE_WITNESSED_RESEARCH_ONLY"}],
                        "source_capture_calls":1}
            with patch.object(native,"_require_released_paper_cloud") as gate, \
                 patch("paper_evaluator.v3_paper_intake_receipt_stage_v1.stage_and_witness_first_minute",
                       side_effect=staged), \
                 patch.object(evaluate,"http_json",side_effect=AssertionError("paid HTTP attempted")):
                result=native.released_paper_first_scanner_rule_once(
                    preflight=preflight,candidate=candidate,series_id=SID,
                    journal=journal,capture_dir=capture,model_reservations=budget,
                    expected_repo_sha="a"*40,
                    expected_bundle_sha256="b"*64,
                    expected_strategy_sha256="c"*64,
                    read_active_series=lambda *_:self.fail("patched release gate"),
                    acquire=fake_acquire,clock_now=lambda:dt(12))
            self.assertEqual(gate.call_count,1)
            self.assertEqual(result["model_http_calls"],0)
            self.assertEqual(result["model_http_attempts_reserved"],0)
            self.assertFalse(result["orders"])
            self.assertFalse(result["real_money_actions"])
            self.assertEqual(result["status"],"FIRST_SCANNER_FREE_RULE_P4_DURABLE_WAIT_FOR_FOLLOWUP")
            self.assertFalse(list(budget.glob("*.reserved.json")))
            rows=[json.loads(p.read_text("utf-8")) for p in journal.glob("*.json")]
            self.assertEqual(len([x for x in rows if x["phase"]=="MODEL_RESPONSE"]),0)
            self.assertEqual(len([x for x in rows if x["phase"]=="P4_VALIDATION"]),1)
            self.assertEqual(len([x for x in rows if x["phase"]=="MODEL_REQUEST"]),1)
            with patch.object(native,"_require_released_paper_cloud"):
                again=native.released_paper_first_scanner_rule_once(
                    preflight=preflight,candidate=candidate,series_id=SID,
                    journal=journal,capture_dir=capture,model_reservations=budget,
                    expected_repo_sha="a"*40,
                    expected_bundle_sha256="b"*64,
                    expected_strategy_sha256="c"*64,
                    read_active_series=lambda *_:self.fail("patched release gate"),
                    acquire=lambda *_:self.fail("no second source fetch"),
                    clock_now=lambda:dt(12))
            self.assertEqual(again["status"],"FIRST_SCANNER_ALREADY_JOURNALED_NO_RULE_REPLAY")


    def test_native_preflight_reuse_still_reads_fresh_quote_and_runs_p4(self):
        from paper_evaluator.successor_coin_entry_evidence_v1 import NativeScannerPreflight
        from paper_evaluator import v3_paper_minipc_one_candidate_v1 as worker
        for rollover in (False, True):
            with self.subTest(rollover=rollover), tempfile.TemporaryDirectory() as tmp:
                root=Path(tmp)
                journal=root/"journal"; capture=root/"capture"; budget=root/"budget"
                journal.mkdir(); capture.mkdir(); budget.mkdir()
                c,e,q,m=fixture()
                # This source-assisted integration witness needs an observed
                # economic range, not the old volatility-only target. Explicit
                # synthetic scenario; the narrow-range rejection is tested
                # separately through actual rule entry.
                e["frames"]["15"]["economic_horizons"]["240"].update(
                    return_pct=4.0,efficiency=.8,range_pct=8.5,resistance_eur=10.85)
                # Synthetic integration case: no closer unresolved overhead.
                # The dedicated barrier regression covers the opposite case.
                for h in e["frames"]["15"]["economic_horizons"].values():
                    h["resistance_eur"]=10.85
                    h["range_pct"]=max(h["range_pct"],100*(10.85/h["support_eur"]-1))
                candidate=dict(c,kind="CANONICAL_CANDIDATE_HANDOFF_V1",entry_origin="SCANNER",
                               action="REVIEW_ONLY_NOT_ORDER",altname="XBTEUR")
                preflight=NativeScannerPreflight({
                    "series_id":SID,"selected_candidates":[candidate],
                    "ingress":{"capacity_deferred_originals":[]},
                    "prospective_first_1m_capture_enrollment":[{"candidate_id":candidate["candidate_id"]}],
                    "review_preflights":[{"candidate_id":candidate["candidate_id"],
                                          "eligible_for_full_model_review":True}],
                    "paper_writer_active":False,"model_http_authorized":False,
                },candidate,SID,e,asset_pairs={"result":{"XBTEUR":{}}},
                    metadata_observed_at=dt(0),optional_context={
                        "global_market_crosscheck":{"observed_at_utc":dt(4),"known_at_utc":dt(4),
                            "source_verified":True,"pair":candidate["pair"]},
                        "research_context":{"sources":{"derivatives_h2":{"state":"AVAILABLE_PIT_CONTEXT_ONLY",
                            "hard_veto":False,"source_owner":"FIXTURE","source_id":"fixture",
                            "known_at_utc":dt(4),"observed_at_utc":dt(4),"values":{}}}},
                        "source_acquisition_status":{"smart_money_h10":{
                            "checked_at_utc":dt(4),"status":"ACK_NO_QUALIFIED_SOURCE"}},
                        "source_assisted_entry":{"pair":candidate["pair"],"reaction_at_utc":dt(4),
                            "short_returns_pct":{"ret1m":.4},"market_up_windows":["ret1m"],
                            "hints":[{"name":"macro_h5","scope":"market","pairs":[],
                              "source_owner":"FIXTURE","source_id":"fixture-source","hint_id":"fixture-hint",
                              "observed_at_utc":dt(-160),"known_at_utc":dt(-150),"event_at_utc":dt(-140)}]}})
                moment=[12]
                def staged(**kwargs):
                    stage_scanner_original(journal,candidate)
                    return {"enrollment":[{"status":"FIRST_CLOSED_MINUTE_WITNESSED_RESEARCH_ONLY"}],
                            "source_capture_calls":1}
                def ticker(*args):
                    if rollover:
                        moment[0]=61
                    return dict(q)
                def fresh_meta(*args, **kwargs):
                    return dict(m,observed_at_utc=kwargs.get("observed_at_utc",dt(moment[0])))
                with patch.object(native,"_require_released_paper_cloud") as gate, \
                     patch("paper_evaluator.v3_paper_intake_receipt_stage_v1.stage_and_witness_first_minute",
                           side_effect=staged), \
                     patch.object(worker,"fetch_public_entry_evidence",return_value=e) as ohlc, \
                     patch.object(worker,"verified_spot_metadata",side_effect=fresh_meta) as metadata, \
                     patch.object(evaluate,"kraken_ticker",side_effect=ticker) as live_ticker, \
                     patch.object(evaluate,"http_json",side_effect=AssertionError("paid HTTP attempted")):
                    result=native.released_paper_first_scanner_rule_once(
                        preflight=preflight,candidate=candidate,series_id=SID,
                        journal=journal,capture_dir=capture,model_reservations=budget,
                        expected_repo_sha="a"*40,expected_bundle_sha256="b"*64,
                        expected_strategy_sha256="c"*64,
                        read_active_series=lambda *_:self.fail("patched release gate"),
                        clock_now=lambda:dt(moment[0]))
                self.assertEqual(gate.call_count,1)
                self.assertEqual(ohlc.call_count,1 if rollover else 0)
                self.assertEqual(live_ticker.call_count,2 if rollover else 1)
                self.assertEqual(metadata.call_count,2 if rollover else 1)
                self.assertEqual("asset_pairs" in metadata.call_args.kwargs,not rollover)
                self.assertEqual(result["model_http_calls"],0)
                self.assertFalse(result["orders"])
                rows=[json.loads(p.read_text("utf-8")) for p in journal.glob("*.json")]
                source=next(x for x in rows if x["phase"]=="SOURCE_INPUT")
                self.assertEqual(source["data"]["source_phase"], "NATIVE_FRESH_CLOSED_OHLC" if rollover else "NATIVE_PREFLIGHT_CLOSED_OHLC_REUSED")
                self.assertEqual(len([x for x in rows if x["phase"]=="P4_VALIDATION"]),1)

                if not rollover:
                    p4=next(x for x in rows if x["phase"]=="P4_VALIDATION")
                    self.assertEqual(p4["data"]["p4_reason_codes"],["RULE_V3_SOURCE_CONTEXT_RESEARCH_PASS"])
                    self.assertEqual(p4["data"]["p4_decision"],"BUY_SCOUT")
                    review=next(x for x in rows if x["phase"]=="FULL_REVIEW_ELIGIBILITY"
                                and x["event_key"]==p4["event_key"])
                    self.assertIn("source_assisted_entry",review["data"]["market_phase_evidence"])
                    self.assertEqual(review["data"]["optional_context_states"]["derivatives_h2"],"AVAILABLE_PIT_CONTEXT_ONLY")
                    self.assertEqual(review["data"]["market_phase_evidence"]["source_acquisition_status"]["smart_money_h10"]["status"],
                                     "ACK_NO_QUALIFIED_SOURCE")

    def test_existing_websocket_context_is_pair_specific_and_nonblocking(self):
        from paper_evaluator.v3_paper_native_scanner_input_v1 import local_market_context
        from paper_evaluator.v3_paper_context_bridge_v1 import fuse_existing_sources
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"kraken-eur-ticker-latest.json"
            values={"BTC/EUR":2,"ETH/EUR":-1,"XBTTEST/EUR":5,"OLD/EUR":99}
            snapshot={"kind":"MINIPC_KRAKEN_EUR_TICKER_LATEST_V1",
                      "public_data_only":True,"written_at_utc":dt(1),"pair_count":4,
                      "pairs":{pair:{"symbol":pair,"change24_pct":value,
                                 "received_at_utc":dt(-181 if pair=="OLD/EUR" else 0)}
                               for pair,value in values.items()}}
            p.write_text(json.dumps(snapshot))
            cache={}
            ctx=local_market_context(path=p,candidate={"pair":"XBTTEST/EUR"},clock=lambda:datetime.fromisoformat(dt(5)),cache=cache,universe_size=4)
            self.assertEqual(ctx["global_market_crosscheck"]["market_breadth"]["fresh_pairs"],3)
            self.assertEqual(ctx["global_market_crosscheck"]["candidate_relative_strength"]["vs_btc_pct_points"],3)
            fused=fuse_existing_sources(ctx,decision_at_utc=dt(6),pair="XBTTEST/EUR")
            self.assertEqual(fused["sources"]["global_market_crosscheck"]["state"],"AVAILABLE_PIT_CONTEXT_ONLY")
            self.assertFalse(fused["sources"]["global_market_crosscheck"]["hard_veto"])
            other=fuse_existing_sources(ctx,decision_at_utc=dt(6),pair="ETH/EUR")
            self.assertEqual(other["sources"]["global_market_crosscheck"]["state"],"NOT_ASSOCIABLE_OTHER_PAIR")
            retained=local_market_context(path=p,candidate={"pair":"XBTTEST/EUR"},
                             clock=lambda:datetime.fromisoformat(dt(17)),cache=cache,universe_size=4)
            self.assertEqual(retained["global_market_crosscheck"]["observed_at_utc"],ctx["global_market_crosscheck"]["observed_at_utc"])
            self.assertEqual(local_market_context(path=p,candidate={"pair":"XBTTEST/EUR"},
                             clock=lambda:datetime.fromisoformat(dt(182)),cache=cache,universe_size=4),{})
            self.assertEqual(local_market_context(path=p.with_name("absent.json"),candidate={"pair":"XBTTEST/EUR"},
                             clock=lambda:datetime.fromisoformat(dt(5)),cache=cache,universe_size=4),{})

    def test_early_native_market_recognition_and_priority_no_network(self):
        from paper_evaluator import v3_paper_native_scanner_input_v1 as scanner
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); source=root/"events"; source.mkdir()
            start=datetime(2026,12,21,12,0,tzinfo=timezone.utc)
            moment=[start]; cache={}; prices={}
            def stamp(): return moment[0].isoformat()
            def snapshot(second, values):
                moment[0]=start+timedelta(seconds=second)
                (root/"kraken-eur-ticker-latest.json").write_text(json.dumps({
                    "kind":"MINIPC_KRAKEN_EUR_TICKER_LATEST_V1","public_data_only":True,
                    "written_at_utc":stamp(),"pair_count":len(values),"pairs":{
                    pair:{"symbol":pair,"last_eur":price,"received_at_utc":stamp(),
                          "change24_pct":-1,"spread_pct":.1,"turnover24_est_eur":1000000}
                    for pair,price in values.items()}}))
                return scanner.early_market_events(source=source,clock=lambda:moment[0],
                    read_json=lambda p:json.loads(p.read_text()),cache=cache,universe_size=len(values))
            base={"BTC/EUR":100,"ETH/EUR":100,"FAST/EUR":100,"TWO/EUR":100,"FIVE/EUR":100}
            self.assertEqual(snapshot(0,base),{})
            self.assertEqual(snapshot(30,base),{})
            first=snapshot(60,{**base,"FAST/EUR":100.6,"TWO/EUR":100.4,"FIVE/EUR":100.2})
            self.assertEqual(first["FAST/EUR"]["reasons"],["EARLY_1M"])
            event=first["FAST/EUR"]
            self.assertEqual(event["original_price_anchors"]["ret1m"]["last_eur"],100)
            self.assertGreater(event["market_priority"]["relative_short_pct_points"],0)
            self.assertEqual(snapshot(90,{**base,"FAST/EUR":100.8,"TWO/EUR":100.5,"FIVE/EUR":100.3})["FAST/EUR"],event)
            second=snapshot(120,{**base,"FAST/EUR":101,"TWO/EUR":100.8,"FIVE/EUR":100.4})
            self.assertIn("EARLY_2M",second["TWO/EUR"]["reasons"])
            for sec in (150,180,210,240,270,300):
                last=snapshot(sec,{**base,"FAST/EUR":101,"TWO/EUR":100.8,"FIVE/EUR":100+sec*.0043})
            self.assertIn("EARLY_5M",last["FIVE/EUR"]["reasons"])
            self.assertLessEqual(max(map(len,cache["short_history"].values())),12)
            (root/"kraken-eur-ticker-latest.json").unlink()
            moment[0]+=timedelta(seconds=16)
            self.assertEqual(scanner.early_market_events(source=source,clock=lambda:moment[0],
                read_json=lambda p:json.loads(p.read_text()),cache=cache,universe_size=5),{})

    def test_sustained_relative_leader_reaches_same_bounded_review(self):
        from paper_evaluator import v3_paper_native_scanner_input_v1 as scanner
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); source=root/"events"; source.mkdir()
            start=datetime(2026,12,21,12,0,tzinfo=timezone.utc); cache={}
            now=[start]
            def snap(sec, price):
                now[0]=start+timedelta(seconds=sec); stamp=now[0].isoformat()
                values={"BTC/EUR":(100.,1.,.1),"ETH/EUR":(100.,2.,.1),
                        "LEADER/EUR":(price,8.,.30),"WIDE/EUR":(price,20.,.4)}
                (root/"kraken-eur-ticker-latest.json").write_text(json.dumps({
                    "kind":"MINIPC_KRAKEN_EUR_TICKER_LATEST_V1","public_data_only":True,
                    "written_at_utc":stamp,"pair_count":len(values),"pairs":{
                        pair:{"symbol":pair,"last_eur":p,"received_at_utc":stamp,
                              "change24_pct":daily,"spread_pct":spread,"turnover24_est_eur":100000}
                        for pair,(p,daily,spread) in values.items()}}))
                return scanner.early_market_events(source=source,clock=lambda:now[0],
                    read_json=lambda p:json.loads(p.read_text()),cache=cache,universe_size=len(values))
            self.assertEqual(snap(0,100.),{})
            event=snap(60,100.2)["LEADER/EUR"]
            self.assertEqual(event["reasons"],["PERSISTENT_RELATIVE_LEADER_REVIEW"])
            self.assertEqual(event["market_priority"]["own_24h_pct"],8.)
            self.assertFalse(event["real_money_actions_enabled"])
            self.assertNotIn("WIDE/EUR",cache["early_pending"])
            self.assertEqual(snap(90,100.3)["LEADER/EUR"],event)

    def test_relative_review_slots_rotate_without_rank_retrigger(self):
        from paper_evaluator import v3_paper_native_scanner_input_v1 as scanner
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); source=root/"events"; source.mkdir()
            start=datetime(2026,12,21,12,0,tzinfo=timezone.utc); cache={}
            now=[start]
            def snap(sec, price):
                now[0]=start+timedelta(seconds=sec); stamp=now[0].isoformat()
                values={"BTC/EUR":(100.,1.),"ETH/EUR":(100.,2.),"LEADER/EUR":(price,9.),
                        "SECOND/EUR":(price,8.)}
                (root/"kraken-eur-ticker-latest.json").write_text(json.dumps({
                    "kind":"MINIPC_KRAKEN_EUR_TICKER_LATEST_V1","public_data_only":True,
                    "written_at_utc":stamp,"pair_count":len(values),"pairs":{
                        pair:{"symbol":pair,"last_eur":p,"received_at_utc":stamp,
                              "change24_pct":daily,"spread_pct":.2,"turnover24_est_eur":100000}
                        for pair,(p,daily) in values.items()}}))
                return scanner.early_market_events(source=source,clock=lambda:now[0],
                    read_json=lambda p:json.loads(p.read_text()),cache=cache,universe_size=len(values))
            self.assertEqual(snap(0,100.),{})
            self.assertIn("LEADER/EUR",snap(60,100.2))
            cache["early_pending"].pop("LEADER/EUR")
            self.assertIn("SECOND/EUR",snap(90,100.3))
            self.assertNotIn("LEADER/EUR",cache["early_pending"])
            cache["early_pending"].pop("SECOND/EUR")
            self.assertNotIn("LEADER/EUR",snap(120,100.4))

    def test_early_market_candidate_uses_existing_free_preflight(self):
        from paper_evaluator import v3_paper_native_scanner_input_v1 as scanner
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); source=root/"events"; source.mkdir()
            start=datetime(2026,12,21,12,0,tzinfo=timezone.utc); now=[start]
            progress={}; attempted=set(); seen=set()
            def ticker(sec, price):
                now[0]=start+timedelta(seconds=sec); stamp=now[0].isoformat()
                (root/"kraken-eur-ticker-latest.json").write_text(json.dumps({
                    "kind":"MINIPC_KRAKEN_EUR_TICKER_LATEST_V1","public_data_only":True,
                    "written_at_utc":stamp,"pair_count":2,"pairs":{
                    pair:{"symbol":pair,"last_eur":p,"received_at_utc":stamp,"change24_pct":0}
                    for pair,p in (("FAST/EUR",price),("SLOW/EUR",100+(price-100)/2))}}))
            raw={"FASTEUR":{"status":"online","wsname":"FAST/EUR","quote":"EUR","altname":"FASTEUR"},
                 "SLOWEUR":{"status":"online","wsname":"SLOW/EUR","quote":"EUR","altname":"SLOWEUR"}}
            assets={"observed":start,"rows":raw,"universe":scanner.online_eur_universe(raw)}
            args=dict(source=source,series_id="PAPER-V3-20261221T120000Z",series_started=start,
                      seen=seen,attempted=attempted,clock=lambda:now[0],read_json=lambda p:json.loads(p.read_text()),
                      scan_progress=progress,asset_pairs_cache=assets)
            with patch.object(scanner,"http_json",return_value={"result":raw}) as public, \
                 patch.object(scanner,"fetch_public_entry_evidence",return_value={"pit":"fixture"}) as ohlc, \
                 patch.object(scanner,"kraken_ticker",return_value={"ask":101.2}) as quote, \
                 patch.object(scanner,"verified_spot_metadata",return_value={"status":"online"}), \
                 patch.object(scanner,"plan_writer_preflight",side_effect=lambda **kw:{
                     "selected_candidates":kw["scanner_events"],"review_preflights":[{"eligible_for_full_model_review":True}]}) as plan:
                ticker(0,100); self.assertIsNone(scanner.prepare_next_scanner_input(**args))
                public.assert_not_called(); ohlc.assert_not_called()
                ticker(60,101.2)
                candidate, preflight=scanner.prepare_next_scanner_input(**args)
                self.assertEqual(candidate["pair"],"FAST/EUR")
                self.assertEqual(candidate["entry_origin"],"SCANNER")
                self.assertEqual(candidate["scanner_market_context"]["source_event"]["kind"],scanner.EARLY_KIND)
                self.assertEqual(preflight["selected_candidates"],[candidate])
                self.assertEqual(plan.call_args.kwargs["owner_event_packets"],[])
                self.assertEqual(plan.call_args.kwargs["market_observations"]["FAST/EUR"]["entry_evidence"],{"pit":"fixture"})
                self.assertEqual(ohlc.call_count,1); self.assertEqual(quote.call_count,1)
                # A deferred dispatch can be retried under the existing attempted set.
                attempted.clear()
                retry,_=scanner.prepare_next_scanner_input(**args)
                self.assertEqual(retry,candidate)
                seen.add(candidate["candidate_id"])
                cache=progress["market_context_cache"]
                repeat=dict(candidate["scanner_market_context"]["source_event"])
                repeat["last_eur"]+=.01   # different valid handoff ID, same pair and high score
                cache["early_pending"]["FAST/EUR"]=repeat
                other,_=scanner.prepare_next_scanner_input(**args)
                self.assertEqual(other["pair"],"SLOW/EUR")
                self.assertIn("FAST/EUR",cache["reviewed_pairs"])
                seen.add(other["candidate_id"])
                again,_=scanner.prepare_next_scanner_input(**args)
                self.assertEqual(again["pair"],"FAST/EUR")
                self.assertEqual(list(source.iterdir()),[])
                # The same path operates even when the legacy directory and
                # its conventional scanner producer are entirely absent.
                source.rmdir(); progress.clear(); attempted.clear(); seen.clear()
                args["allow_legacy"]=False
                ticker(0,100); self.assertIsNone(scanner.prepare_next_scanner_input(**args))
                ticker(60,101.2); direct,_=scanner.prepare_next_scanner_input(**args)
                self.assertEqual(direct["pair"],"FAST/EUR")
                self.assertFalse(source.exists())

    def test_scoped_macro_h10_h11_hints_need_real_price_reaction(self):
        from paper_evaluator import v3_paper_native_scanner_input_v1 as scanner
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); state=root/"State"; state.mkdir(); source=state/"events"
            context=root/"Research/V3Paper/context"; context.mkdir(parents=True)
            start=datetime(2026,12,21,12,0,tzinfo=timezone.utc); now=[start]; cache={}
            def snapshot(second, values):
                now[0]=start+timedelta(seconds=second); stamp=now[0].isoformat()
                (state/"kraken-eur-ticker-latest.json").write_text(json.dumps({
                    "kind":"MINIPC_KRAKEN_EUR_TICKER_LATEST_V1","public_data_only":True,
                    "written_at_utc":stamp,"pair_count":len(values),"pairs":{
                    pair:{"symbol":pair,"last_eur":price,"received_at_utc":stamp,"change24_pct":0}
                    for pair,price in values.items()}}))
                return scanner.early_market_events(source=source,clock=lambda:now[0],
                    read_json=lambda p:json.loads(p.read_text()),cache=cache,universe_size=len(values))
            base={"BTC/EUR":100,"ETH/EUR":100,"FAST/EUR":100,"OTHER/EUR":100}
            self.assertEqual(snapshot(0,base),{})
            stamp=(start+timedelta(seconds=30)).isoformat()
            row=dict(source_verified=True,source_owner="ORIGINAL_OFFICIAL_CALENDAR",source_id="FOMC",
                     observed_at_utc=start.isoformat(),known_at_utc=start.isoformat(),event_time_utc=stamp,
                     official_confirmation=True,source_url="https://www.federalreserve.gov/test",event_scope="market")
            (context/"latest-verified-sources.json").write_text(json.dumps({"macro_h5":row}))
            # A rise observed before a full causal minute cannot consume
            # the event's only source-assisted discovery.
            self.assertEqual(snapshot(60,{**base,"BTC/EUR":100.1,"ETH/EUR":100.1,"FAST/EUR":100.2,"OTHER/EUR":100.1}),{})
            snapshot(90,{**base,"BTC/EUR":100.11,"ETH/EUR":100.11,"FAST/EUR":100.23,"OTHER/EUR":100.11})
            events=snapshot(120,{**base,"BTC/EUR":100.2,"ETH/EUR":100.2,"FAST/EUR":100.4,"OTHER/EUR":100.2})
            self.assertEqual(list(events),["FAST/EUR"])
            self.assertEqual(events["FAST/EUR"]["reasons"],["SOURCE_ASSISTED_EARLY_REVIEW"])
            self.assertEqual(events["FAST/EUR"]["optional_source_hints"][0]["scope"],"market")
            self.assertEqual(events["FAST/EUR"]["optional_source_hints"][0]["name"],"macro_h5")
            self.assertFalse(events["FAST/EUR"]["real_money_actions_enabled"])
            entry_context=cache["source_entry_contexts"]["FAST/EUR"]
            self.assertEqual(entry_context["hints"][0]["name"],"macro_h5")
            self.assertIn("ret1m",entry_context["market_up_windows"])
            # Even a standalone early event can use the corroborated source;
            # the discovery one-shot must not consume its P4 evidence.
            snapshot(180,{**base,"BTC/EUR":100.5,"ETH/EUR":100.6,"FAST/EUR":101.6,"OTHER/EUR":100.8})
            self.assertEqual(cache["source_entry_contexts"]["FAST/EUR"]["hints"][0]["name"],"macro_h5")
            # Unrelated sector, unverified/stale sources and a single H10 wallet
            # cannot create candidate hints; exact wallet consensus can.
            rows={"polymarket_h11":dict(row,source_owner="EXISTING_H11_POLYMARKET_TARGETED_CAPTURE",
                source_id="123",market_id="123",event_scope="sector",scope_verified=True,
                affected_pairs=["OTHER/EUR"],observed_probability_delta=.2,market_liquidity_usd=20000,market_resolved=False),
                "smart_money_h10":dict(row,source_owner="EXISTING_H10_HYPERLIQUID_PROSPECTIVE_CAPTURE",source_id="H10",
                event_scope="coin",pair="FAST/EUR",independent_wallet_count=1,consensus_direction="LONG",
                approximate_net_exposure_change_quote=20000,source_fill_seen_at_utc=stamp,
                observed_at_utc=stamp,known_at_utc=stamp)}
            (context/"latest-verified-sources.json").write_text(json.dumps(rows))
            hints=scanner.existing_source_hints(source=source,clock=lambda:now[0],read_json=lambda p:json.loads(p.read_text()),cache=cache)
            self.assertEqual([x["name"] for x in hints],["polymarket_h11"])
            rows["smart_money_h10"]["independent_wallet_count"]=3
            cache["h10_hint"]=rows["smart_money_h10"]
            hints=scanner.existing_source_hints(source=source,clock=lambda:now[0],read_json=lambda p:json.loads(p.read_text()),cache=cache)
            self.assertEqual({x["name"] for x in hints},{"polymarket_h11","smart_money_h10"})

    def test_verified_public_news_and_polymarket_context_reaches_free_rule(self):
        from paper_evaluator import v3_paper_native_scanner_input_v1 as scanner
        from tests.test_rule_based_paper_decision_v1 import NOW,iso,source_fixture
        from paper_evaluator.rule_based_paper_decision_v1 import assess,economic_context_witness
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); source=root/"State"/"events"
            path=root/"Research"/"V3Paper"/"context"/"latest-verified-sources.json"
            path.parent.mkdir(parents=True)
            common=dict(source_verified=True,event_scope="market",scope_verified=True,
                        source_id="fixture",observed_at_utc=iso(-180),known_at_utc=iso(-170))
            rows={"news_sentiment":dict(common,source_owner="OFFICIAL_PUBLIC_MACRO_RSS",
                       official_confirmation=True,official_primary_url="https://www.federalreserve.gov/test"),
                  "polymarket_h11":dict(common,source_owner="EXISTING_H11_POLYMARKET_TARGETED_CAPTURE",
                       market_id="123",observed_probability_delta=.2,market_liquidity_usd=20000,
                       market_resolved=False)}
            for name,row in rows.items():
                with self.subTest(name=name):
                    path.write_text(json.dumps({name:row}))
                    hints=scanner.existing_source_hints(source=source,clock=lambda:NOW,
                         read_json=lambda p:json.loads(p.read_text()),cache={})
                    self.assertEqual(len(hints),1)
                    args=source_fixture(name,"market")
                    reaction=args[2]["source_assisted_entry"]
                    reaction["hints"]=[{**hints[0],"causal_return_windows":["ret1m"]}]
                    def decide(): return assess(*args,decision_at_utc=iso(0),v3_paper_entry_profile=True)["decision"]
                    self.assertEqual(decide(),"BUY_SCOUT")
                    witness=economic_context_witness(args[2],"BTC/EUR")
                    self.assertEqual(witness["source_assisted_entry"]["hints"][0]["causal_return_windows"],["ret1m"])
                    reaction["hints"][0]["causal_return_windows"]=[]
                    self.assertNotEqual(decide(),"BUY_SCOUT")

    def test_direct_verified_h10_discovers_candidate_without_prior_momentum(self):
        from paper_evaluator import v3_paper_native_scanner_input_v1 as scanner
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); source=root/"State"/"events"; source.mkdir(parents=True)
            now=datetime(2026,12,21,12,0,tzinfo=timezone.utc)
            stamp=now.isoformat()
            row=dict(source_verified=True,source_owner="EXISTING_H10_HYPERLIQUID_PROSPECTIVE_CAPTURE",
                source_id="H10",event_scope="coin",pair="FAST/EUR",independent_wallet_count=3,
                consensus_direction="LONG",approximate_net_exposure_change_quote=20000,
                source_fill_seen_at_utc=stamp,observed_at_utc=stamp,known_at_utc=stamp)
            (source.parent/"kraken-eur-ticker-latest.json").write_text(json.dumps({
                "kind":"MINIPC_KRAKEN_EUR_TICKER_LATEST_V1","public_data_only":True,
                "written_at_utc":stamp,"pair_count":1,"pairs":{"FAST/EUR":{
                "symbol":"FAST/EUR","last_eur":100.,"received_at_utc":stamp,
                "change24_pct":0.,"spread_pct":.1,"turnover24_est_eur":1000000}}}))
            def events(hint):
                return scanner.early_market_events(source=source,clock=lambda:now,
                    read_json=lambda p:json.loads(p.read_text()),cache={"h10_hint":hint},universe_size=1)
            got=events(row)
            self.assertEqual(got["FAST/EUR"]["reasons"],["SOURCE_ASSISTED_EARLY_REVIEW"])
            self.assertFalse(got["FAST/EUR"]["real_money_actions_enabled"])
            self.assertEqual(events({**row,"consensus_direction":"SHORT"}),{})

    def test_native_ticker_ready_without_legacy_and_optional_h10_worker(self):
        from paper_evaluator import v3_paper_minipc_native_launcher_v1 as launcher
        from paper_evaluator import v3_paper_native_scanner_input_v1 as scanner
        with tempfile.TemporaryDirectory() as tmp:
            state=Path(tmp); source=state/"missing-events"; now=datetime(2026,12,21,12,0,tzinfo=timezone.utc)
            (state/"kraken-eur-universe-heartbeat.json").write_text(json.dumps({"kind":"MINIPC_KRAKEN_EUR_UNIVERSE_V1",
                "status":"HEALTHY","pair_count":1,"checked_at_utc":now.isoformat()}))
            (state/"kraken-eur-ticker-latest.json").write_text(json.dumps({"kind":"MINIPC_KRAKEN_EUR_TICKER_LATEST_V1",
                "public_data_only":True,"pair_count":1,"written_at_utc":now.isoformat(),"pairs":{}}))
            with patch.object(launcher,"_originalhost_wall_clock_utc",return_value=now):
                self.assertFalse(launcher._original_legacy_scanner_ready(state))
                self.assertTrue(launcher._original_scanner_ready(state))
            self.assertIsNone(scanner.prepare_next_scanner_input(source=source,series_id="PAPER-V3-20261221T120000Z",
                series_started=now,seen=set(),attempted=set(),clock=lambda:now,read_json=lambda p:json.loads(p.read_text()),allow_legacy=False))
            cache={}
            with patch("paper_evaluator.v3_paper_h10_context_read_v1.fetch_h10",return_value={"sources":{"smart_money_h10":{"pair":"FAST/EUR"}}}) as fetch:
                launcher._optional_h10_probe(pair="FAST/EUR",token="fixture",cache=cache)
                fetch.assert_called_once_with(pair="FAST/EUR",token="fixture")
            self.assertEqual(cache["h10_hint"]["pair"],"FAST/EUR")
            with patch("paper_evaluator.v3_paper_h10_context_read_v1.fetch_h10",side_effect=OSError):
                launcher._optional_h10_probe(pair="FAST/EUR",token="fixture",cache=cache)

    def test_released_rule_wait_continues_without_provider_receipts(self):
        series = "PAPER-V3-20261108T100000Z"
        start = datetime(2026, 11, 8, 10, 0, tzinfo=timezone.utc)
        candidate = dict(candidate_id="SCANNER-WAIT-ORIGINAL", pair="XBT/EUR",
                         altname="XBTEUR", entry_origin="SCANNER", event_time_utc=start.isoformat())
        with tempfile.TemporaryDirectory() as tmp:
            journal, capture, budget, ack = (Path(tmp, name) for name in ("journal", "capture", "budget", "ack"))
            for root in (journal, capture, budget, ack):
                root.mkdir()
            original = [
                ("SCANNER_CAPTURE", "SEEN", "FIRST", {"candidate_origin": "SCANNER"}),
                ("FULL_REVIEW_ELIGIBILITY", "PASS", "FIRST", {}),
                ("FULL_REVIEW_ELIGIBILITY", "PASS", "FRESHRECHECK", {}),
                ("MODEL_REQUEST", "SKIP", "FRESHRECHECK",
                 {"source_status": "FREE_RULE_V3_P4_NO_MODEL", "model_http_attempts_reserved": 0}),
                ("P4_VALIDATION", "WAIT", "FRESHRECHECK",
                 {"p4_decision": "WAIT", "p4_completed_at_utc": start.isoformat(),
                  "rule_based_primary": True, "model_http_requests": 0}),
                ("WAIT_WATCH", "WAIT", "FRESHRECHECK",
                 {"raw_wait_ttl_minutes": 30, "raw_watch_conditions":
                  [{"metric": "ask_eur", "op": "<=", "value": 100.0}]}),
            ]
            def store(phase, result, key, data):
                store_receipt_explicitly(journal, make_receipt(
                    series_id=series, revision=native.REVISION,
                    candidate_id=candidate["candidate_id"], pair=candidate["pair"],
                    event_time_utc=start.isoformat(), known_at_utc=start.isoformat(),
                    phase=phase, result=result, event_key=key, data=data))
            for row in original:
                store(*row)
            now = start + timedelta(minutes=5, seconds=10)
            def tick():
                return native.released_paper_followup_tick_once(
                    candidate=candidate, series_id=series, journal=journal, capture_dir=capture,
                    model_reservations=budget, ack_file=ack / "readback.json",
                    expected_repo_sha="a"*40, expected_bundle_sha256="b"*64,
                    expected_strategy_sha256="c"*64,
                    read_active_series=lambda *_: self.fail("patched release gate"),
                    clock_now=lambda: now.isoformat(),
                    capture=lambda **_: {"status": "CLOSED_KRAKEN_1M_SNAPSHOT_SAVED", "count": 0},
                    fetch=lambda *_: {"pair": "XBT/EUR", "observed_at_utc": now.isoformat(),
                                     "frames": {"5": {"status": "VALID",
                                                      "last_closed_bar_end_utc":
                                                      (start+timedelta(minutes=5)).isoformat()}}},
                    ticker=lambda *_: {"ask": 99.0})
            with patch.object(native, "_require_released_paper_cloud"), \
                 patch.object(evaluate, "http_json", side_effect=AssertionError("unexpected HTTP")):
                result = tick()
                self.assertIn("wait", result, result)
                self.assertEqual(result["wait"]["status"], "WAIT_CONDITIONS_MATCHED_REQUIRES_NEW_RULE_P4")
                self.assertFalse(result["wait"]["authorized_buy"])
                now = start + timedelta(hours=7, seconds=1)
                result = tick()
                self.assertFalse(result["orders"])
                store("MODEL_RESPONSE", "PASS", "FRESHRECHECK", {})
                mixed = tick()
                self.assertFalse(mixed["tick_called"])
                self.assertEqual(mixed["source_capture_calls"], 0)
            phases = [json.loads(p.read_text())["phase"] for p in journal.glob("*.json")]
            self.assertIn("WAIT_RECHECK", phases)
            self.assertIn("WAIT_EXPIRY", phases)
            self.assertIn("FOLLOWUP_6H", phases)
            self.assertNotIn("PAPER_FILL", phases)
            self.assertEqual(phases.count("MODEL_RESPONSE"), 1)  # Deliberately mixed test input.
            self.assertFalse(list(budget.iterdir()))


if __name__=="__main__":
    unittest.main()
