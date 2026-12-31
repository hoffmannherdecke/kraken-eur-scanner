"""Read the existing Mini-PC scanner originals for the signed V3 Paper task."""

from datetime import datetime, timedelta, timezone
import hashlib
import json
import statistics
import heapq
import math
import os
from pathlib import Path
import re
from urllib.parse import urlencode

from market_data.universe import online_eur_universe
from paper_evaluator.evaluate import (http_json, kraken_ticker,
                                     KRAKEN_PUBLIC_SLOT_WAIT_SECONDS)
from paper_evaluator.successor_coin_entry_evidence_v1 import fetch_public_entry_evidence, NativeScannerPreflight
from paper_evaluator.v3_p3_ab_five_bounded_research import verified_spot_metadata
from paper_evaluator.v3_paper_positive_source_entry_v1 import STREAMS, utc
from paper_evaluator.v3_paper_single_writer_preflight_v1 import plan_writer_preflight


PUBLIC_READ_TIMEOUT_SECONDS = 9
PUBLIC_READ_RESERVE_SECONDS = PUBLIC_READ_TIMEOUT_SECONDS + KRAKEN_PUBLIC_SLOT_WAIT_SECONDS
# Recognition only: earlier than the existing FAST_10M 1.25% review trigger.
# These are prospective Paper discovery hypotheses, not entry requirements.
EARLY_WINDOWS = ((60, .5), (120, .75), (300, 1.25))
EARLY_KIND = "V3_NATIVE_WS_EARLY_DISCOVERY_V1"


def original_candidate(event: dict, *, observed: datetime, series_started: datetime) -> dict | None:
    """Preserve the original scanner clock and the existing canonical handoff ID."""
    # Legacy liquidity/recheck labels belong to the source evidence.
    # The released V3 preflight alone determines review eligibility.
    pair = event.get("pair")
    if (event.get("kind") not in ("V2R4_WS_SHADOW_DISCOVERY", EARLY_KIND)
            or type(event.get("schema_version")) is not int or event["schema_version"] != 1
            or event.get("shadow_only") is not True
            or event.get("paper_only") is not True
            or event.get("real_money_actions_enabled") is not False
            or event.get("fresh_recheck_invoked") is not False
            or event.get("next_action") != "SHADOW_OBSERVE_ONLY"
            or not isinstance(pair, str) or re.fullmatch(r"[A-Z0-9]{2,20}/EUR", pair) is None):
        return None
    try:
        event_at = utc(event["observed_at_utc"])
        received = utc(event["source_pair_received_at_utc"])
        snapshot = utc(event["source_snapshot_written_at_utc"])
        price = event["last_eur"]
        if (not received <= snapshot <= event_at or event_at < series_started
                or not 0 <= (observed - event_at).total_seconds() <= 600
                or type(price) not in (int, float) or not math.isfinite(price) or price <= 0
                or not isinstance(event.get("returns"), dict)
                or not isinstance(event.get("reasons"), list)):
            return None
    except (KeyError, ValueError, TypeError, OverflowError, AttributeError):
        return None

    material = "|".join(str(event[key]) for key in (
        "pair", "observed_at_utc", "source_pair_received_at_utc", "last_eur"))
    event_id = hashlib.sha256(material.encode()).hexdigest()[:24]
    run_id = int(hashlib.sha256(event_id.encode()).hexdigest()[:12], 16)
    tag = pair.replace("/", "-")
    stamp = int(event_at.timestamp())
    result = {
        "kind": "CANONICAL_CANDIDATE_HANDOFF_V1", "schema_version": 1,
        "entry_origin": "SCANNER", "action": "REVIEW_ONLY_NOT_ORDER", "pair": pair,
        "candidate_id": f"{event_at:%Y%m%d-%H%M%S}-{tag}-r{run_id}",
        "queue_id": f"{run_id}:{tag}:{stamp}", "source_scanner_run_id": run_id,
        "event_time_utc": event_at.isoformat().replace("+00:00", "Z"), "event_ts": stamp,
        "scanner_candidate": {"pair": pair, "price": price, "reasons": event["reasons"],
                              **{k: event["returns"].get(k) for k in (
                                  "ret10m", "ret30m", "ret1h", "ret3h", "ret6h", "ret12h",
                                  "ret_day_open")}},
        "scanner_market_context": {
            "source": ("MINIPC_V3_NATIVE_WS_EARLY_DISCOVERY" if event["kind"] == EARLY_KIND
                       else "MINIPC_V2R4_WS_SHADOW_DISCOVERY"), "source_event_id": event_id,
            "sensor_price_eur": price, "spread_pct": event.get("spread_pct"),
            "turnover24h_eur": event.get("turnover24h_eur"), "source_event": event,
        },
    }
    if event["kind"] == EARLY_KIND:
        result["scanner_candidate"].update({k: event["returns"].get(k) for k in ("ret1m", "ret2m", "ret5m")})
    return result


def local_market_context(*, path, candidate, clock, cache, universe_size):
    """Reuse the existing public ticker snapshot; no web/second scan.

    Global breadth is labelled with its actual fresh sample coverage.
    Missing source or unrelated pair is neutral, never an entry condition.
    """
    try:
        if (not path.is_file() or any(p.is_symlink() or
                getattr(p, "is_junction", lambda: False)() for p in (path, *path.parents))):
            return {}
        now = clock()
        stat = path.stat()
        generation = (stat.st_ino, stat.st_mtime_ns, stat.st_size)
        if cache.get("generation") != generation:
            # Compact fixed-field ticker snapshot, size bound derived from the
            # actual Kraken universe, not a fixed pair/record count. An invalid
            # optional file can never hold up a trade or consume all memory.
            max_bytes = max(65536, 4096 * universe_size)
            if stat.st_size > max_bytes:
                return {}
            with path.open("rb") as stream:
                raw = stream.read(max_bytes + 1)
            if len(raw) > max_bytes:
                return {}
            snapshot = json.loads(raw)
            if (snapshot.get("kind") != "MINIPC_KRAKEN_EUR_TICKER_LATEST_V1"
                    or snapshot.get("public_data_only") is not True
                    or not isinstance(snapshot.get("pairs"), dict)):
                return {}
            observed = utc(snapshot["written_at_utc"])
            if not 0 <= (now-observed).total_seconds() <= 180:
                return {}
            returns = {}
            quotes = {}
            comparison_quotes = {}
            for pair, row in snapshot["pairs"].items():
                if not isinstance(row, dict) or row.get("symbol") != pair or not pair.endswith("/EUR"):
                    continue
                try:
                    value = row.get("change24_pct")
                    received = utc(row["received_at_utc"])
                    if (type(value) in (float,int) and math.isfinite(value)
                            and 0 <= (observed-received).total_seconds() <= 180):
                        returns[pair] = value
                    bid,ask=row.get("bid_eur"),row.get("ask_eur")
                    if (type(bid) in (float,int) and type(ask) in (float,int)
                            and math.isfinite(bid) and math.isfinite(ask) and 0<bid<=ask
                            and 0<=(observed-received).total_seconds()<=15):
                        comparison_quotes[pair]={"pair":pair,"bid":bid,"ask":ask,
                            "observed_at_utc":received.isoformat()}
                    price = row.get("last_eur")
                    # No stale last price may fabricate a recent movement.
                    if (type(price) in (float, int) and math.isfinite(price) and price > 0
                            and 0 <= (observed-received).total_seconds() <= 15):
                        spread, turnover = (row.get(k) for k in ("spread_pct", "turnover24_est_eur"))
                        quotes[pair] = (received, price,
                            spread if type(spread) in (int,float) and math.isfinite(spread) else None,
                            turnover if type(turnover) in (int,float) and math.isfinite(turnover) else None)
                except (KeyError, ValueError, TypeError, OverflowError, AttributeError):
                    continue
            count = len(returns)
            if "BTC/EUR" in returns and "XBT/EUR" in returns:
                returns.pop("XBT/EUR")
                count = len(returns)
            pair_count = snapshot.get("pair_count")
            if (type(pair_count) is not int or pair_count < max(count, len(quotes))
                    or pair_count > universe_size):
                return {}
            cache.update(generation=generation, observed=observed, returns=returns, quotes=quotes,
                         comparison_quotes=comparison_quotes,
                         known=clock(), pair_count=pair_count,
                         positive_pct=round(100*sum(v>0 for v in returns.values())/count,4) if count else None,
                         dispersion=statistics.pstdev(returns.values()) if count else None)
        observed, known = cache["observed"], cache["known"]
        moment = clock()
        if not observed <= known <= moment or not 0 <= (moment-observed).total_seconds() <= 180:
            return {}
        returns = cache["returns"]
        if not returns or candidate is None:
            return {}
        # Kraken uses BTC/EUR in WS v2; accept XBT only when unambiguous.
        btc = returns.get("BTC/EUR", returns.get("XBT/EUR"))
        eth = returns.get("ETH/EUR")
        own = returns.get(candidate["pair"])
        count = len(returns)
        row = {"source_verified": True,
               "source_owner": "MINIPC_KRAKEN_EUR_TICKER_LATEST",
               "source_id": observed.isoformat(),
               "observed_at_utc": observed.isoformat(), "known_at_utc": known.isoformat(),
               "pair": candidate["pair"],
               "btc_state": {"rolling_24h_pct": btc},
               "eth_state": {"rolling_24h_pct": eth},
               "market_breadth": {"positive_pct": cache["positive_pct"],
                                  "fresh_pairs":count,"universe_pairs":max(cache["pair_count"],universe_size)},
               "cross_market_dispersion": {"rolling_24h_stdev_pct": cache["dispersion"]},
               "candidate_relative_strength": {"rolling_24h_pct":own,
                    "vs_btc_pct_points": own-btc if own is not None and btc is not None else None,
                    "vs_eth_pct_points": own-eth if own is not None and eth is not None else None}}
        return {"global_market_crosscheck": row}
    except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError):
        return {}


def existing_source_hints(*,source,clock,read_json,cache,pair=None):
    """Existing isolated research context; no collection, no new file, no veto."""
    path=source.parent.parent / "Research" / "V3Paper" / "context" / "latest-verified-sources.json"
    try:
        if path.is_file() and not any(p.is_symlink() or getattr(p,"is_junction",lambda:False)()
                                      for p in (path,*path.parents)):
            stat=path.stat(); generation=(stat.st_ino,stat.st_mtime_ns,stat.st_size)
            if cache.get("source_hint_generation")!=generation:
                rows=read_json(path)
                cache["source_hint_rows"]=rows if isinstance(rows,dict) else {}
                cache["source_hint_generation"]=generation
        else:
            cache.pop("source_hint_rows",None)
            cache.pop("source_hint_generation",None)
    except (OSError,ValueError,TypeError,AttributeError):
        cache.pop("source_hint_rows",None)
        cache.pop("source_hint_generation",None)
    rows=dict(cache.get("source_hint_rows",{}))
    # The existing authenticated H10 reader may supply one fresh RAM snapshot
    # via the already-existing optional worker. It never writes a new store.
    scoped=cache.get("pair_research",{}).get(pair,{}) if pair else {}
    if isinstance(scoped.get("smart_money_h10"),dict):
        rows["smart_money_h10"]=scoped["smart_money_h10"]
    elif isinstance(cache.get("h10_hint"),dict):
        rows["smart_money_h10"]=cache["h10_hint"]
    now=clock(); hints=[]
    calendar=rows.get("macro_h5")
    if isinstance(calendar,dict) and isinstance(calendar.get("events"),list):
        recent=[]
        for item in calendar["events"]:
            try:
                if 0<=(now-utc(item["event_time_utc"])).total_seconds()<=1800:
                    recent.append(item)
            except (ValueError,TypeError,KeyError,AttributeError): continue
        if recent:
            event=max(recent,key=lambda item:utc(item["event_time_utc"]))
            rows["macro_h5"]={**calendar,**{k:event.get(k) for k in ("event_id","event_type","event_time_utc","source_url")},"events":None}
        else: rows.pop("macro_h5",None)
    entries=[(name,rows.get(name)) for name in ("macro_h5","news_sentiment","polymarket_h11","smart_money_h10")]
    if pair is None:
        # Scanner discovery must see every verified pair-specific H10 row,
        # not just the previously most recently fetched coin.
        entries.extend(("smart_money_h10", r["smart_money_h10"])
                       for r in cache.get("pair_research",{}).values()
                       if isinstance(r.get("smart_money_h10"),dict))

    # Preserve both exact scoped owner signals and the distinct macro stream.
    for name in ("news_sentiment","polymarket_h11"):
        row=rows.get(name)
        if isinstance(row,dict) and isinstance(row.get("public_refresh"),dict):
            macro=row["public_refresh"].get("latest_macro_event")
            if name=="news_sentiment" and isinstance(macro,dict):
                entries.append((name,macro))
            market=row["public_refresh"].get("latest_market_event")
            if isinstance(market,dict) and market.get("source_id")!=row.get("source_id"):
                entries.append((name,market))
            scoped_events=row["public_refresh"].get("latest_coin_events",{})
            if isinstance(scoped_events,dict):
                entries.extend((name,event) for key,event in scoped_events.items()
                               if pair is None or key==pair or {key,pair}=={"BTC/EUR","XBT/EUR"})
    for name,row in entries:
        if not isinstance(row,dict) or row.get("source_verified") is not True:
            continue
        try:
            known=utc(row["known_at_utc"]); observed=utc(row["observed_at_utc"])
            age=1800 if name in ("macro_h5","news_sentiment","smart_money_h10") else 900
            if not observed<=known<=now or (name!="macro_h5" and not 0<=(now-observed).total_seconds()<=age):
                continue
            owner=row["source_owner"]; sid=row["source_id"]
            if not all(isinstance(v,str) and 0<len(v)<=150 for v in (owner,sid)):
                continue
            scope=row.get("event_scope","coin" if row.get("pair") else "market" if name=="macro_h5" else None)
            pairs=[]
            if scope=="coin":
                pairs=[row.get("pair")]
                if row.get("source_owner") in ("OFFICIAL_PUBLIC_SEC_RSS","OFFICIAL_PUBLIC_KRAKEN_EVENT_RSS","PUBLIC_PUBLISHER_EVENT_RSS","EXISTING_H11_POLYMARKET_TARGETED_CAPTURE") and row.get("pair") in ("BTC/EUR","XBT/EUR"):
                    pairs=[pair] if pair in ("BTC/EUR","XBT/EUR") else ["BTC/EUR","XBT/EUR"]
            elif scope=="sector" and row.get("scope_verified") is True:
                pairs=row.get("affected_pairs",[])
            elif scope!="market" or (name!="macro_h5" and row.get("scope_verified") is not True):
                continue
            if not isinstance(pairs,list) or any(not isinstance(p,str) or not re.fullmatch(r"[A-Z0-9]{2,20}/EUR",p) for p in pairs):
                continue
            if scope in ("coin","sector") and not pairs:
                continue
            def finite(v): return type(v) in (int,float) and math.isfinite(v)
            direction=None
            mechanism=None
            if name=="macro_h5":
                # Observed market reaction AFTER known scheduled/official event;
                # the calendar itself never proves an economic surprise.
                from urllib.parse import urlparse
                url=urlparse(row.get("official_primary_url",row.get("source_url","")))
                event_at=utc(row["event_time_utc"])
                if (url.scheme!="https" or not (url.hostname or "").endswith(".gov") or url.username or url.password
                        or scope!="market" or row.get("official_confirmation") is not True
                        or not 0<=(now-event_at).total_seconds()<=1800):
                    continue
            elif name=="news_sentiment":
                from urllib.parse import urlparse
                url=urlparse(row.get("official_primary_url", ""))
                official=(row.get("official_confirmation") is True
                          and ((url.hostname or "").endswith(".gov") or url.hostname=="www.ecb.europa.eu"))
                exchange=(owner=="OFFICIAL_PUBLIC_KRAKEN_EVENT_RSS" and row.get("official_confirmation") is True
                          and url.hostname=="blog.kraken.com" and row.get("impact_mechanism")=="KRAKEN_SPOT_AVAILABILITY_EVENT")
                publisher=(owner=="PUBLIC_PUBLISHER_EVENT_RSS" and row.get("official_confirmation") is False
                           and url.hostname in ("blog.kraken.com","www.coindesk.com","cointelegraph.com","decrypt.co"))
                if url.scheme!="https" or url.username or url.password or not (official or exchange or publisher):
                    continue
                event_at=observed
                # A primary macro release is a macro source, not a second
                # independent news vote. Publisher headlines only corroborate
                # observed causal market reaction, never direct polarity.
                if official and scope=="market" and row.get("news_category") in (
                        "FED","BEA","ECB","ECB_STATS","BLS_CPI","BLS_JOBS"):
                    name="macro_h5"
                # A verified primary coin-specific interpretation, not a
                # sentiment label applied to generic macro news.
                if ((official or exchange) and scope=="coin" and row.get("coin_relevance_verified") is True
                        and isinstance(row.get("impact_mechanism"),str) and row["impact_mechanism"]
                        and row.get("sentiment") in ("POSITIVE","NEGATIVE")
                        and (row.get("direct_pair_beneficiary") is True or row["sentiment"]=="NEGATIVE")):
                    direction=row["sentiment"]; mechanism=row["impact_mechanism"][:180]
            elif name=="polymarket_h11":
                if row.get("persistent_context_only") is True:continue
                delta=row.get("observed_probability_delta"); liquidity=row.get("market_liquidity_usd")
                if (owner!="EXISTING_H11_POLYMARKET_TARGETED_CAPTURE" or not row.get("market_id") or row.get("market_resolved") is not False
                        or not finite(delta) or not 0<abs(delta)<=1
                        or not finite(liquidity) or liquidity<10000):
                    continue
                if abs(delta)<.10:
                    try:
                        ob,oa,nb,na=(float(row[k]) for k in ("previous_yes_bid","previous_yes_ask","yes_bid","yes_ask"))
                        if not (0<ob<=oa<1 and 0<nb<=na<1 and max(nb-oa,ob-na)>=.01
                                and math.isclose((nb+na-ob-oa)/2,delta,abs_tol=1e-8)):
                            continue
                    except (KeyError,ValueError,TypeError):
                        continue
                event_at=observed
                # The current macro-odds feed has no direct coin polarity.
                # Only a verified positive-outcome association establishes it.
                if (scope=="coin" and (row.get("direct_positive_outcome_for_pair") is True) != (row.get("direct_negative_outcome_for_pair") is True)
                        and row.get("coin_relevance_verified") is True
                        and isinstance(row.get("impact_mechanism"),str) and row["impact_mechanism"]):
                    direction="POSITIVE" if (delta>0)==(row.get("direct_positive_outcome_for_pair") is True) else "NEGATIVE"; mechanism=row["impact_mechanism"][:180]
            else:
                net=row.get("approximate_net_exposure_change_quote",row.get("confirmed_net_buy_usd"))
                count=row.get("independent_wallet_count")
                if (scope!="coin" or owner!="EXISTING_H10_HYPERLIQUID_PROSPECTIVE_CAPTURE"
                        or row.get("consensus_direction") not in ("LONG","NET_BUY","SHORT","NET_SELL")
                        or type(count) is not int or count<3 or not finite(net)
                        or (net<=0 if row.get("consensus_direction") in ("LONG","NET_BUY") else net>=0)
                        or not 0<=(now-utc(row["source_fill_seen_at_utc"])).total_seconds()<=1800):
                    continue
                event_at=observed
                # Confirmed aggregate net positioning is a distinct economic
                # implication, not copy-trading or a guaranteed spot-flow fact.
                direction="POSITIVE" if net>0 else "NEGATIVE"
                mechanism="INDEPENDENT_WALLET_NET_POSITIONING"
            identity=hashlib.sha256(f"{name}|{sid}|{row.get('event_id','')}|{event_at.isoformat()}".encode()).hexdigest()[:24]
            hints.append(dict(name=name,scope=scope,pairs=pairs,source_id=sid,source_owner=owner,
                              observed_at_utc=observed.isoformat(),known_at_utc=known.isoformat(),
                              event_at_utc=event_at.isoformat(),hint_id=identity,
                              **({"source_strength":min(1.,abs(delta)/.10)} if name=="polymarket_h11" else {}),
                              **({"economic_direction":direction,"impact_mechanism":mechanism} if direction else {})))
        except (ValueError,TypeError,KeyError,AttributeError,OverflowError):
            continue
    return list({h["hint_id"]:h for h in hints}.values())


def early_market_events(*, source, clock, read_json, cache, universe_size):
    """Use the same compact public ticker generation, only RAM and original clocks.

    At most one sample per 30-second bucket per pair, retained for the longest window and
    anchor tolerance. An episode emits once until its discovery condition clears.
    No new REST calls, filesystem writes, V2R4 changes or source-dependent veto.
    """
    try:
        ticker_path = source.parent / "kraken-eur-ticker-latest.json"
        if not ticker_path.is_file():
            return {}
        now = clock()
        if not universe_size:
            heartbeat_path = source.parent / "kraken-eur-universe-heartbeat.json"
            if not heartbeat_path.is_file():
                return {}
            heartbeat = read_json(heartbeat_path)
            if (heartbeat.get("kind") != "MINIPC_KRAKEN_EUR_UNIVERSE_V1"
                    or not 0 <= (now-utc(heartbeat["checked_at_utc"])).total_seconds() <= 15
                    or type(heartbeat.get("pair_count")) is not int
                    or heartbeat["pair_count"] <= 0):
                return {}
            universe_size = heartbeat["pair_count"]
        local_market_context(path=ticker_path,
                             candidate=None, clock=clock, cache=cache, universe_size=universe_size)
        now = clock()
        seen_at = cache.get("observed")
        if seen_at is None or not 0 <= (now-seen_at).total_seconds() <= 15:
            return {}
        pending = cache.setdefault("early_pending", {})
        for pair, row in list(pending.items()):
            if (now-utc(row["observed_at_utc"])).total_seconds() > 600:
                pending.pop(pair)
        generation = cache["generation"]
        if cache.get("early_generation") == generation:
            return pending
        cache["early_generation"] = generation
        history = cache.setdefault("short_history", {})
        active = cache.setdefault("early_active", set())
        cutoff = now-timedelta(seconds=330)
        for pair in list(history):
            history[pair] = [row for row in history[pair] if row[0] >= cutoff]
            if not history[pair]:
                history.pop(pair)
                active.discard(pair)
        moves = {}
        for pair, (received, price, spread, turnover) in cache["quotes"].items():
            if re.fullmatch(r"[A-Z0-9]{2,20}/EUR", pair) is None:
                continue
            samples = history.setdefault(pair, [])
            if samples and received <= samples[-1][0]:
                continue
            returns = {}; anchors = {}
            for seconds, _ in EARLY_WINDOWS:
                target = received-timedelta(seconds=seconds)
                anchor = next((row for row in reversed(samples) if row[0] <= target), None)
                if anchor and (target-anchor[0]).total_seconds() <= 30:
                    key = f"ret{seconds//60}m"
                    movement = 100*(price/anchor[1]-1)
                    if not math.isfinite(movement):
                        continue
                    returns[key] = movement
                    anchors[key] = {"received_at_utc":anchor[0].isoformat(), "last_eur":anchor[1]}
            # Keep one observed sample per half-minute bucket, not a tick archive.
            if not samples or int(received.timestamp())//30 != int(samples[-1][0].timestamp())//30:
                samples.append((received, price))
            moves[pair] = (returns, anchors, received, price, spread, turnover)
        # Short benchmark values share the actual public snapshot clock. 24h
        # breadth supplies a fallback regime; no benchmark means neutral.
        btc = moves.get("BTC/EUR", moves.get("XBT/EUR", ({},)))[0]
        eth = moves.get("ETH/EUR", ({},))[0]
        breadth = cache.get("positive_pct")
        hints=existing_source_hints(source=source,clock=clock,read_json=read_json,cache=cache)
        used=cache.setdefault("used_source_hints",{})
        for ident, when in list(used.items()):
            if (now-when).total_seconds()>1800: used.pop(ident)
        eligible_hints={}
        short_market_up=set()
        short_market_down=set()
        for seconds,_ in EARLY_WINDOWS:
            k=f"ret{seconds//60}m"
            vv=[x[0][k] for x in moves.values() if k in x[0]]
            if len(vv)>=3 and sum(x>0 for x in vv)>len(vv)/2 and any(b.get(k,0)>0 for b in (btc,eth)):
                short_market_up.add(k)
            if len(vv)>=3 and sum(x<0 for x in vv)>len(vv)/2 and any(b.get(k,0)<0 for b in (btc,eth)):
                short_market_down.add(k)
        probe=None
        # All actual matching reactions may support a current P4, regardless
        # of whether the event has already been used for one discovery.
        # The existing one-shot discovery dedup remains separate.
        entry_contexts = {}
        cache["source_entry_contexts"] = entry_contexts
        macro_reactions=cache.setdefault("source_macro_reactions",{})
        persistent=cache.setdefault("source_persistent_reactions",{})
        for key,record in list(persistent.items()):
            if (now-utc(record["reaction_at_utc"])).total_seconds()>21600:persistent.pop(key,None)
        for pair,record in list(macro_reactions.items()):
            if (now-utc(record["reaction_at_utc"])).total_seconds()>21600:
                macro_reactions.pop(pair,None)
        for pair,(returns,anchors,received,price,spread,turnover) in moves.items():
            strength=max((returns[k]/threshold for seconds,threshold in EARLY_WINDOWS
                         for k in [f"ret{seconds//60}m"] if k in returns),default=0.)
            # Probe a strong subthreshold move or a positive relative leader.
            # Existing optional probe budget and P4 requirements stay intact.
            relative=[value-benchmark[k] for k,value in returns.items() for benchmark in (btc,eth) if k in benchmark]
            rank=strength+(statistics.mean(relative) if relative else 0)*.5
            if 0 < strength < 1 and (strength>=.5 or any(v>0 for v in relative)) and pair not in active and (probe is None or (rank,pair)>probe):
                probe=(rank,pair)
            matching=[]
            for hint in hints:
                if hint["scope"]!="market" and pair not in hint["pairs"]:
                    continue
                if received<max(utc(hint["known_at_utc"]),utc(hint["event_at_utc"])): continue
                if hint["scope"]=="market":
                    # Confirm actual concurrent broad upward response, not an
                    # assumed bullish interpretation of a headline or odds.
                    if not any((k in short_market_up and v>0) or (k in short_market_down and v<0)
                               for k,v in returns.items()):
                        continue
                event_known=max(utc(hint["known_at_utc"]),utc(hint["event_at_utc"]))
                causal=[k for k in returns if utc(anchors[k]["received_at_utc"])>=event_known]
                matching.append({**hint,"pairs":[pair] if hint["scope"]!="market" else [],
                                 "causal_return_windows":causal})
                direct=hint.get("economic_direction")=="POSITIVE" and hint["scope"] in ("coin","sector")
                # Do not consume the one discovery before P4 can observe a
                # complete post-information minute. Earlier movement is not
                # causal evidence. Positive relative leadership can qualify
                # below the old half-momentum threshold; P4 still decides.
                closed=received.replace(second=0,microsecond=0)
                reaction=(0 < strength < 1 and (strength>=.5 or any(v>0 for v in relative))
                          and closed-timedelta(minutes=1)>=event_known
                          and any(v>0 and k in causal
                                  and (hint["scope"]!="market" or k in short_market_up)
                                  for k,v in returns.items()))
                event_review=(hint["scope"] in ("coin","sector") and hint["name"]=="news_sentiment"
                              and hint.get("economic_direction")!="NEGATIVE")
                if (hint["hint_id"] not in used and (direct or event_review or pair not in active)
                        and (direct or event_review or reaction and hint.get("economic_direction")!="NEGATIVE")):
                    # Direct catalyst can initiate a review before the
                    # standalone price threshold. The same canonical P4 still
                    # verifies liquidity, economics and the protected scout.
                    candidate_rank=rank+int(direct)
                    current=eligible_hints.get(hint["hint_id"])
                    if current is None or (candidate_rank,pair)>current[:2]:
                        eligible_hints[hint["hint_id"]]=(candidate_rank,pair,hint)
                    continue
            if matching:
                # Retain exactly one original post-publication reaction per
                # pair/source. No observation is a second independent vote.
                for hint in matching:
                    name=hint.get("name")
                    if name not in ("macro_h5","news_sentiment","polymarket_h11"):continue
                    causal=set(hint.get("causal_return_windows",()))
                    if hint.get("scope")=="market":
                        up=any(returns.get(k,0)>0 for k in causal&short_market_up)
                        down=any(returns.get(k,0)<0 for k in causal&short_market_down)
                    elif name!="macro_h5" and hint.get("scope") in ("coin","sector"):
                        up=any(returns.get(k,0)>0 for k in causal)
                        down=any(returns.get(k,0)<0 for k in causal)
                    else:continue
                    if up==down or (received-max(utc(hint["known_at_utc"]),utc(hint["event_at_utc"]))).total_seconds()<60:continue
                    if hint.get("economic_direction") in ("POSITIVE","NEGATIVE") and hint["economic_direction"]!=("POSITIVE" if up else "NEGATIVE"):continue
                    key=(pair,name);prior=persistent.get(key,{})
                    if prior.get("hint_id")!=hint["hint_id"]:
                        record={"pair":pair,"source_id":hint["source_id"],"hint_id":hint["hint_id"],
                            "scope":hint["scope"],"event_at_utc":hint["event_at_utc"],
                            "known_at_utc":hint["known_at_utc"],"reaction_at_utc":received.isoformat(),
                            "direction":1 if up else -1}
                        persistent[key]=record
                        if name=="macro_h5":macro_reactions[pair]=record
                entry_contexts[pair]={"pair":pair,"reaction_at_utc":received.isoformat(),
                    "short_returns_pct":returns,"market_up_windows":sorted(short_market_up),
                    "market_down_windows":sorted(short_market_down),
                    "hints":matching}
        cache["h10_probe_pair"]=probe[1] if probe else None
        by_pair={}
        for _,pair,hint in eligible_hints.values():
            by_pair.setdefault(pair,[]).append(hint)
        # Relative leaders can reach the same P4 without meeting the old
        # absolute momentum threshold. Rank the market snapshot, not each
        # pair in isolation, and preserve the original episode dedup.
        relative_active=cache.setdefault("relative_leader_active",set())
        leaders=[]
        for pair,(returns,anchors,received,price,spread,turnover) in moves.items():
            relative=[value-benchmark[k] for k,value in returns.items() for benchmark in (btc,eth) if k in benchmark]
            if (len(returns)>=2 and sum(v>0 for v in returns.values())>=2 and relative
                    and statistics.mean(relative)>0 and spread is not None and turnover is not None
                    and spread<=.3 and turnover>0 and pair not in active):
                leaders.append((statistics.mean(relative)+statistics.mean(returns.values()),pair))
        # Reserve one of the existing three relative-review slots for an
        # advancing multi-hour leader, even without a 1/2/5-minute spike.
        # The current ticker's 24h change is only discovery evidence; fresh
        # P4 still validates candles, turnover, stop, all-in cost and sizing.
        daily=cache.get("returns",{})
        benchmarks=[daily[k] for k in ("BTC/EUR","ETH/EUR") if k in daily]
        if "BTC/EUR" not in daily and "XBT/EUR" in daily:
            benchmarks.append(daily["XBT/EUR"])
        persistent=[]
        for pair,(returns,anchors,received,price,spread,turnover) in moves.items():
            own=daily.get(pair)
            if (benchmarks and own is not None and spread is not None and turnover is not None
                    and 0<=spread<=.35 and turnover>=40 and returns
                    and any(v>0 for v in returns.values()) and statistics.mean(returns.values())>0
                    and own>1.36+spread and own>max(benchmarks) and pair not in active):
                persistent.append(((own-statistics.mean(benchmarks))/(1.36+spread),pair))
        # Leaving the top three is not a new signal. Keep the episode
        # active while the pair still meets discovery conditions, and use
        # the available slots for other eligible pairs.
        eligible_relative={pair for _,pair in leaders+persistent}
        relative_active.difference_update(set(moves)-eligible_relative)
        relative_active.intersection_update(history)
        # Re-arm a still-leading episode only on a material fresh move
        # beyond its prior discovery price, not on rank rotation alone.
        episode_prices=cache.setdefault("relative_episode_prices",{})
        for pair in list(episode_prices):
            if pair not in relative_active:
                episode_prices.pop(pair)
        for pair in list(relative_active & set(moves)):
            _,_,_,price,spread,_=moves[pair]
            previous=episode_prices.get(pair)
            if previous and spread is not None and abs(price/previous-1)*100>=1.36+spread:
                relative_active.discard(pair)
                episode_prices.pop(pair,None)
        reviewed=cache.get("reviewed_pairs",{})
        def leader_priority(item):
            score,pair=item
            return (pair not in reviewed,score,pair)
        persistent_pool=[item for item in persistent if item[1] not in relative_active and item[1] not in pending]
        relative_pool=[item for item in leaders if item[1] not in relative_active and item[1] not in pending]
        persistent_leader=max(persistent_pool,key=leader_priority,default=(0.,None))[1]
        relative_leaders={pair for _,pair in sorted(relative_pool,key=leader_priority,reverse=True)[:3]}
        if persistent_leader and persistent_leader not in relative_leaders:
            relative_leaders={pair for _,pair in sorted(relative_pool,key=leader_priority,reverse=True)[:2]}|{persistent_leader}
        for pair, (returns, anchors, received, price, spread, turnover) in moves.items():
            reasons = [f"EARLY_{seconds//60}M" for seconds, threshold in EARLY_WINDOWS
                       if returns.get(f"ret{seconds//60}m", -math.inf) >= threshold]
            source_hints=by_pair.get(pair,[])
            if not reasons and source_hints:
                reasons=["SOURCE_ASSISTED_EARLY_REVIEW"]
            if not reasons and pair in relative_leaders and pair not in relative_active:
                reasons=["PERSISTENT_RELATIVE_LEADER_REVIEW" if pair==persistent_leader else "RELATIVE_LEADER_EARLY_REVIEW"]
            if not reasons:
                if returns:
                    active.discard(pair)
                continue
            if pair in active and not any(h.get("economic_direction")=="POSITIVE" for h in source_hints):
                continue
            if reasons in (["RELATIVE_LEADER_EARLY_REVIEW"],["PERSISTENT_RELATIVE_LEADER_REVIEW"]):
                relative_active.add(pair)
                episode_prices[pair]=price
            else:
                active.add(pair)
            strength = max((returns[k] / threshold for seconds, threshold in EARLY_WINDOWS
                           for k in [f"ret{seconds//60}m"] if k in returns), default=0.)
            relative = [value-benchmark[k] for k, value in returns.items()
                        for benchmark in (btc,eth) if k in benchmark]
            # Prefer relative leaders in weak markets, absolute momentum in broad
            # advances. All candidates still enter the same free technical P4.
            relative_strength = statistics.mean(relative) if relative else 0.0
            weight = 1-(breadth/100) if breadth is not None else .5
            # Compare price opportunity to friction *across* the existing
            # market snapshot. Do not rank merely by magnitude of one spike.
            # Dispersion and reversal risk penalize inconsistent spikes; the
            # qualified same-pair sources can corroborate or oppose the rank.
            friction=1.36+(spread if spread is not None else .35)
            observed_moves=list(returns.values())
            persistence=statistics.mean(observed_moves) if observed_moves else 0.
            adverse=max(0.,-min(observed_moves,default=0.))
            scoped=entry_contexts.get(pair,{}).get("hints",[])
            pos=any(h.get("economic_direction")=="POSITIVE" for h in scoped)
            neg=any(h.get("economic_direction")=="NEGATIVE" for h in scoped)
            score=(persistence+weight*relative_strength-adverse)/max(friction,.01)+int(pos)-int(neg)
            if reasons==["PERSISTENT_RELATIVE_LEADER_REVIEW"]:
                score+=math.log1p(max(0.,(daily[pair]-statistics.mean(benchmarks))/friction))
            if not math.isfinite(score):
                continue
            for hint in source_hints: used[hint["hint_id"]]=now
            pending[pair] = {"kind":EARLY_KIND,"schema_version":1,"pair":pair,
                "shadow_only":True,"paper_only":True,"real_money_actions_enabled":False,
                "fresh_recheck_invoked":False,"next_action":"SHADOW_OBSERVE_ONLY",
                "observed_at_utc":now.isoformat(),"source_pair_received_at_utc":received.isoformat(),
                "source_snapshot_written_at_utc":seen_at.isoformat(),"last_eur":price,
                "spread_pct":spread,"turnover24h_eur":turnover,"returns":returns,"reasons":reasons,
                "original_price_anchors":anchors,"optional_source_hints":source_hints,"market_priority":{"score":score,
                    "relative_short_pct_points":relative_strength,"breadth_24h_positive_pct":breadth,
                    **({"own_24h_pct":daily[pair],"benchmark_24h_pct":benchmarks} if reasons==["PERSISTENT_RELATIVE_LEADER_REVIEW"] else {}),
                    "btc_short_returns_pct":btc,"eth_short_returns_pct":eth}}
        return pending
    except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError):
        return {}


def economic_pair_context(*,source,pair,clock,read_json,cache,universe_size):
    """Existing native read-only sources for both P4 and open positions.

    The same process cache and snapshot clocks are used. A missing optional
    source returns no signal; the protected decision never waits on HTTP.
    """
    # Same native generation/deduplicated short history; if no candidate can
    # be admitted, open positions still see new actual market reactions.
    early_market_events(source=source,clock=clock,read_json=read_json,cache=cache,universe_size=universe_size)
    if not universe_size:
        universe_size=cache.get("pair_count",0)
    context=local_market_context(path=source.parent/"kraken-eur-ticker-latest.json",
                                 candidate={"pair":pair},clock=clock,cache=cache,
                                 universe_size=universe_size)
    # A cached reaction stays eligible only under the decision-time source
    # clock checks, independently of whether it originated a scanner signal.
    reaction=cache.get("source_entry_contexts",{}).get(pair)
    if reaction:
        context["source_assisted_entry"]=reaction
    macro_reaction=cache.get("source_macro_reactions",{}).get(pair)
    if macro_reaction:
        context["source_macro_reaction"]=macro_reaction
    persistent=cache.get("source_persistent_reactions",{})
    retained={name:persistent[(pair,name)] for name in ("news_sentiment","polymarket_h11") if (pair,name) in persistent}
    if retained:context["source_persistent_reactions"]=retained
    # Reuse the native verified-source file and cache; no new endpoint.
    hints=existing_source_hints(source=source,clock=clock,read_json=read_json,cache=cache,pair=pair)
    context["source_event_hints"]=[{**h,"pairs":[pair] if h["scope"]!="market" else []}
        for h in hints if h["scope"]=="market" or pair in h["pairs"]]
    # The existing bridge validates scope, source clock and payload for all
    # locally available research snapshots. No new query or source owner.
    from paper_evaluator.v3_paper_context_bridge_v1 import fuse_existing_sources, scoped_source_snapshot
    raw={**cache.get("source_hint_rows",{}),**context}
    local_h10=scoped_source_snapshot("smart_money_h10",raw.get("smart_money_h10"),pair,clock())
    if isinstance(cache.get("h10_hint"),dict) and cache["h10_hint"].get("pair")==pair:
        raw["smart_money_h10"]=cache["h10_hint"]
    raw.update(cache.get("pair_research",{}).get(pair,{}))
    try:
        if local_h10.get("pair")==pair and local_h10.get("source_verified") is True:
            cloud=raw.get("smart_money_h10") or {}
            if cloud.get("pair")!=pair or utc(local_h10["observed_at_utc"])>utc(cloud["observed_at_utc"]):
                raw["smart_money_h10"]=local_h10
    except (ValueError,TypeError,AttributeError,KeyError):
        pass
    context["research_context"]=fuse_existing_sources(raw,decision_at_utc=clock().isoformat(),pair=pair)
    # Existing public refresh diagnostics, not trading evidence. Retain
    # compact outcome counts rather than headlines, URLs or provider payloads.
    acquisition={}
    for name in ("news_sentiment","polymarket_h11"):
        row=raw.get(name,{})
        refresh=row.get("public_refresh",{}) if isinstance(row,dict) else {}
        providers=refresh.get("providers",{}) if isinstance(refresh,dict) else {}
        try:
            checked=utc(refresh["checked_at_utc"])
            if checked>clock():
                continue
        except (ValueError,TypeError,KeyError,AttributeError,OverflowError):
            continue
        if isinstance(providers,dict):
            statuses=list(providers.values())
            acquisition[name]={"checked_at_utc":checked.isoformat(),
                "ok":sum(value in ("OK","NOT_MODIFIED") for value in statuses),
                "other":sum(value not in ("OK","NOT_MODIFIED") for value in statuses),
                "outcomes":{str(value)[:50]:statuses.count(value) for value in set(statuses) if isinstance(value,str)}}
    for name in ("derivatives_h2","onchain_h8"):
        status=cache.get("pair_provider_status",{}).get(name)
        if isinstance(status,dict):
            acquisition[name]=status
    local_refresh=cache.get("source_hint_rows",{}).get("smart_money_h10",{}).get("public_refresh",{})
    h10_status=cache.get("h10_read_status",{}).get(pair)
    if isinstance(local_refresh,dict) and "checked_at_utc" in local_refresh:
        h10_status={**(h10_status or {}),"local_capture":{k:local_refresh[k] for k in
            ("checked_at_utc","requested","qualified_wallets","qualified_pairs") if k in local_refresh}}
    if isinstance(h10_status,dict):
        acquisition["smart_money_h10"]=h10_status
    if acquisition:
        context["source_acquisition_status"]=acquisition
    from paper_evaluator.successor_coin_entry_evidence_v1 import native_closed_15m_horizons
    observed_horizons=native_closed_15m_horizons(pair,clock())
    if observed_horizons is not None:
        context["native_closed_15m_horizons"]=observed_horizons
    # For one bounded, non-trading comparison cohort only. The original WS
    # Bid/Ask is independently clocked; never reconstruct from last+spread.
    quote=cache.get("comparison_quotes",{}).get(pair)
    if quote:
        try:
            if 0<=(clock()-utc(quote["observed_at_utc"])).total_seconds()<=15:
                context["comparison_market_quote"]=quote
        except (ValueError,TypeError,KeyError):
            pass
    return context


def prepare_next_scanner_input(*, source: Path, series_id: str, series_started: datetime,
                               seen: set[str], attempted: set[str], clock, read_json,
                               before_public_read=lambda seconds: None,
                               asset_pairs_cache=None, scan_progress=None,
                               before_work=lambda: None, allow_legacy=True,
                               on_candidate_error=lambda cid, exc: None):
    """Prepare the globally newest valid original from a resumable directory walk.

    Existing process-local filename index, candidate IDs and the latest
    optional public market summary are cached. Admission still reads the
    original and obtains fresh execution evidence.
    """
    if asset_pairs_cache is None:
        asset_pairs_cache = {}
    if scan_progress is None:
        scan_progress = {}
    if any(p.is_symlink() or getattr(p,"is_junction",lambda:False)() for p in (source,*source.parents)):
        raise ValueError("original Scanner event directory linked")
    if allow_legacy and not source.is_dir():
        raise ValueError("original Scanner event directory missing")
    observed = clock().astimezone(timezone.utc)
    earliest = (observed - timedelta(seconds=600)).strftime("%Y%m%dT%H%M%S.%fZ")
    # Directory metadata is a change hint, not eligibility evidence. A scan
    # already in progress is always completed, even when the producer writes
    # new entries meanwhile. A later call refreshes that changed generation.
    if scan_progress.get("source") != str(source):
        if "entries" in scan_progress:
            scan_progress["entries"].close()
        scan_progress.clear()
        scan_progress["source"] = str(source)
    def directory_generation():
        stat = source.stat()
        return (stat.st_dev, stat.st_ino, stat.st_mtime_ns, stat.st_ctime_ns)

    generation = directory_generation() if allow_legacy else None
    guard_error = None

    def checkpoint(fn, *args):
        nonlocal guard_error
        if guard_error is not None:
            raise guard_error
        try:
            return fn(*args)
        except Exception as exc:
            guard_error = exc
            raise

    def checked_clock():
        return checkpoint(clock)

    # Use the existing process-local scan cache. Only an actually seen
    # original rotates review priority; a deferred dispatch retains its
    # retry priority. The horizon is the existing 600s candidate lifetime.
    market_cache=scan_progress.setdefault("market_context_cache",{})
    reviewed=market_cache.setdefault("reviewed_pairs",{})
    prepared_pairs=scan_progress.setdefault("prepared_pairs",{})
    for cid,(pair,at) in list(prepared_pairs.items()):
        if cid in seen:
            reviewed[pair]=max(at,reviewed.get(pair,at))
            prepared_pairs.pop(cid)
        elif (observed-at).total_seconds()>600:
            prepared_pairs.pop(cid)
    for pair,at in list(reviewed.items()):
        if not 0<=(observed-at).total_seconds()<=600:
            reviewed.pop(pair)
    early_originals = {}
    if (source.parent / "kraken-eur-ticker-latest.json").is_file():
        checkpoint(before_work)
        early_originals = early_market_events(source=source, clock=checked_clock, read_json=read_json,
            cache=scan_progress.setdefault("market_context_cache", {}),
            universe_size=len(asset_pairs_cache.get("universe", [])))
        if guard_error is not None:
            raise guard_error
    early = {}
    early_observed = checked_clock() if early_originals else observed
    for pair, event in list(early_originals.items()):
        candidate = original_candidate(event, observed=early_observed, series_started=series_started)
        if candidate is None or candidate["candidate_id"] in seen:
            early_originals.pop(pair, None)
            continue
        if candidate["candidate_id"] not in attempted:
            early[pair] = event
    if not allow_legacy:
        if "entries" in scan_progress:
            scan_progress.pop("entries").close()
        scan_progress.update(index=[],pending=[],generation=None,attempted=set(attempted),future_due=None,ids={})
    if allow_legacy and "entries" not in scan_progress and (
            "index" not in scan_progress or scan_progress["generation"] != generation):
        checkpoint(before_work)
        scan_progress.update(entries=os.scandir(source), building=[], build_names=set(),
                             build_generation=generation, catchup=False)

    # Build a global priority heap incrementally. Never select from a partial
    # walk, and never restart the iterator because a protection guard yielded.
    # Historical names do not consume heap memory. No full sort is needed.
    while "entries" in scan_progress:
        checkpoint(before_work)
        try:
            entry = next(scan_progress["entries"], None)
        except OSError:
            scan_progress.pop("entries").close()
            scan_progress.pop("building")
            scan_progress.pop("build_names")
            scan_progress.pop("build_generation")
            scan_progress.pop("catchup")
            raise
        if entry is None:
            scan_progress.pop("entries").close()
            current = directory_generation()
            if current != scan_progress["build_generation"] and not scan_progress["catchup"]:
                # An arrival during the walk may be behind its cursor. Merge
                # one coalesced catch-up walk before admission. Continuous
                # writes never reset this cursor or indefinitely veto intake.
                scan_progress.update(entries=os.scandir(source), build_generation=current, catchup=True)
                continue
            scan_progress.pop("catchup")
            index = scan_progress.pop("building")
            names = scan_progress.pop("build_names")
            scan_progress.update(index=index, pending=index.copy(),
                                 generation=scan_progress.pop("build_generation"),
                                 attempted=set(attempted), future_due=None)
            scan_progress["ids"] = {name: cid for name, cid in scan_progress.get("ids", {}).items()
                                    if name in names}
            break
        name = entry.name
        if (name[:23] >= earliest
                and re.fullmatch(r"\d{8}T\d{6}\.\d{6}Z-[A-Z0-9]+-EUR\.json", name)
                and name not in scan_progress["build_names"]):
            scan_progress["build_names"].add(name)
            # Fixed-width UTC filename timestamps order chronologically.
            # Equal timestamps have a deterministic name tie-break.
            rank = -int(name[:8] + name[9:15] + name[16:22])
            heapq.heappush(scan_progress["building"], (rank, name))

    observed = checked_clock().astimezone(timezone.utc)
    earliest = (observed-timedelta(seconds=600)).strftime("%Y%m%dT%H%M%S.%fZ")
    latest = observed.strftime("%Y%m%dT%H%M%S.%fZ")
    if (not scan_progress["pending"]
            or bool(scan_progress["attempted"] - attempted - seen)
            or (scan_progress["future_due"] is not None and scan_progress["future_due"] <= latest)):
        scan_progress["pending"] = scan_progress["index"].copy()
        scan_progress["future_due"] = None
    scan_progress["attempted"] = set(attempted)
    pending = scan_progress["pending"]
    ids = scan_progress["ids"]

    def consume(cid=None):
        if early_pair is None:
            if pending_index==0:
                heapq.heappop(pending)
            else:
                last=pending.pop()
                if pending_index<len(pending):
                    pending[pending_index]=last
                    heapq.heapify(pending)
        else:
            early.pop(early_pair, None)
        if cid is not None:
            attempted.add(cid)
            scan_progress["attempted"].add(cid)

    while pending or early:
        checkpoint(before_work)
        # Keep the original global-newest rule; for simultaneous early market
        # observations prefer the relative/absolute leader. Older originals
        # remain queued and retain their original admission rules.
        early_pair = max(early, key=lambda pair: (pair not in reviewed, utc(early[pair]["observed_at_utc"]).replace(second=0,microsecond=0),
                        early[pair]["market_priority"]["score"], pair), default=None)
        early_stamp = (utc(early[early_pair]["observed_at_utc"]).strftime("%Y%m%dT%H%M%S.%fZ")
                       if early_pair is not None else "")
        # Legacy file candidates also rotate when their newest pair has
        # already been reviewed and an equally fresh alternative exists.
        # Read names only, retain the original heap and guard the walk.
        pending_index=0
        def file_pair(name):
            return name[24:-5].replace("-","/")
        if pending and file_pair(pending[0][1]) in reviewed:
            alternative=None
            for index,item in enumerate(pending):
                if index%64==0: checkpoint(before_work)
                if earliest<=item[1][:23]<=latest and file_pair(item[1]) not in reviewed:
                    if alternative is None or item<alternative[0]:
                        alternative=(item,index)
            if alternative is not None:
                pending_index=alternative[1]
        if pending:
            legacy_name=pending[pending_index][1]
            legacy_key=(file_pair(legacy_name) not in reviewed,legacy_name[:23])
            early_key=(early_pair not in reviewed,early_stamp) if early_pair is not None else (False,"")
            if early_pair is None or legacy_key>=early_key:
                early_pair=None
        if early_pair is not None:
            name = early_stamp+"-"+early_pair.replace("/","-")+".json"
        else:
            _, name = pending[pending_index]
        if name[:23] < earliest:
            # Priority rotation may select an older original; expire just
            # that entry, not an entire still-fresh tail.
            if early_pair is None and pending_index==0:
                pending.clear()  # newest legacy item is stale
            else:
                consume()
            continue
        if name[:23] > latest:
            due = scan_progress["future_due"]
            scan_progress["future_due"] = name[:23] if due is None else min(due, name[:23])
            consume()
            continue
        known_id = ids.get(name) if early_pair is None else None
        if known_id is not None and (known_id in seen or known_id in attempted):
            consume()
            continue
        path = source / name
        try:
            event = read_json(path) if early_pair is None else early[early_pair]
            if early_pair is None and event.get("kind") == EARLY_KIND:
                consume()
                continue  # Native-only derived originals never originate in the shared V2R4 directory.
        except Exception as exc:
            on_candidate_error(None, exc)
            consume()
            continue
        moment = checked_clock()
        try:
            candidate = original_candidate(event, observed=moment, series_started=series_started)
        except Exception as exc:
            on_candidate_error(None, exc)
            consume()
            continue
        if candidate is None:
            consume()
            continue
        cid, pair = candidate["candidate_id"], candidate["pair"]
        if early_pair is None:
            ids[name] = cid
        if cid in seen or cid in attempted:
            consume()
            continue
        # AssetPairs is shared source authority, not a candidate-only error.
        # Keep the original cursor on a failed shared read for safe recheck.
        moment = checked_clock()
        cached_at = asset_pairs_cache.get("observed")
        if cached_at is None or not 0 <= (moment-cached_at).total_seconds() <= 60:
            asset_pairs_cache.clear()
            checkpoint(before_public_read, PUBLIC_READ_RESERVE_SECONDS)
            asset_pairs = http_json("https://api.kraken.com/0/public/AssetPairs", timeout=PUBLIC_READ_TIMEOUT_SECONDS)
            if asset_pairs.get("error") or not isinstance(asset_pairs.get("result"), dict):
                raise ValueError("original Kraken AssetPairs unavailable")
            asset_pairs_cache.update(observed=checked_clock(), rows=asset_pairs["result"],
                                     universe=online_eur_universe(asset_pairs["result"]))
        try:
            matches = [row for row in asset_pairs_cache["universe"] if row["symbol"] == pair]
            if len(matches) != 1:
                consume(cid)
                continue
            alt = matches[0]["altname"]
            if not isinstance(alt, str) or not re.fullmatch(r"[A-Za-z0-9]{2,24}", alt):
                consume(cid)
                continue
            candidate["altname"] = alt
            candidate["scanner_candidate"]["altname"] = alt

            def load_ohlc(symbol, interval):
                checkpoint(before_public_read, PUBLIC_READ_RESERVE_SECONDS)
                return http_json("https://api.kraken.com/0/public/OHLC?" + urlencode({
                    "pair": symbol, "interval": interval}), timeout=PUBLIC_READ_TIMEOUT_SECONDS)

            evidence = fetch_public_entry_evidence(alt, pair, clock=checked_clock, loader=load_ohlc, native_reuse=True)
            if guard_error is not None:
                raise guard_error
            checkpoint(before_public_read, PUBLIC_READ_RESERVE_SECONDS)
            ticker = dict(kraken_ticker(alt, timeout=PUBLIC_READ_TIMEOUT_SECONDS), pair=pair, observed_at_utc=checked_clock().isoformat())
            checkpoint(before_work)
            rows = asset_pairs_cache["rows"]
            matching_raw = {key: row for key, row in rows.items()
                            if isinstance(row, dict) and (row.get("altname") or key) == alt}
            metadata = dict(verified_spot_metadata(alt, pair, ticker,
                asset_pairs={"result": matching_raw}, observed_at_utc=asset_pairs_cache["observed"].isoformat(), native_reuse=True), altname=alt)
            snapshot = {"entry_evidence": evidence, "ticker": ticker, "pair_metadata": metadata}
            preflight = plan_writer_preflight(
                scanner_events=[candidate], owner_event_packets=[], h10_context=None,
                h11_market_capture=None, h5_macro_calendar=None,
                authenticated_owner_ids={name: [] for name in STREAMS}, journal_receipts=[],
                known_pairs={pair: metadata}, market_observations={pair: snapshot},
                series_id=series_id, decision_at_utc=checked_clock().isoformat(), max_reviews=1)
            reviews = preflight["review_preflights"]
            if (len(reviews) == 1 and reviews[0]["eligible_for_full_model_review"]
                    and preflight["selected_candidates"] == [candidate]):
                checkpoint(before_work)
                context = economic_pair_context(source=source,pair=pair,clock=clock,read_json=read_json,
                    cache=scan_progress.setdefault("market_context_cache",{}),
                    universe_size=len(asset_pairs_cache["universe"]))
                # Same already-qualified in-memory source snapshot, no new
                # endpoint or source read. The free P4 rechecks time and scope.
                entry_context=scan_progress.get("market_context_cache", {}).get("source_entry_contexts", {}).get(pair)
                if entry_context:
                    context["source_assisted_entry"]=entry_context
                checkpoint(before_work)
                consume(cid)
                prepared_pairs[cid]=(pair,checked_clock())
                return candidate, NativeScannerPreflight(preflight, candidate, series_id, evidence,
                    asset_pairs={"result": matching_raw},
                    metadata_observed_at=asset_pairs_cache["observed"].isoformat(),
                    optional_context=context)
        except Exception as exc:
            if guard_error is not None:
                # A guard/STOP/lease interruption is never a candidate error.
                # Preserve this original for the next authorized window.
                raise guard_error
            on_candidate_error(cid, exc)
        consume(cid)
    return None
