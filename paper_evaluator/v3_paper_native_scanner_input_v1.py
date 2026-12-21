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
from paper_evaluator.evaluate import (http_json, kraken_ticker, HTTP_JSON_TIMEOUT_SECONDS,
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
            if not 0 <= (now-observed).total_seconds() <= 15:
                return {}
            returns = {}
            quotes = {}
            for pair, row in snapshot["pairs"].items():
                if not isinstance(row, dict) or row.get("symbol") != pair or not pair.endswith("/EUR"):
                    continue
                try:
                    value = row.get("change24_pct")
                    received = utc(row["received_at_utc"])
                    if (type(value) in (float,int) and math.isfinite(value)
                            and 0 <= (observed-received).total_seconds() <= 180):
                        returns[pair] = value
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
                         known=clock(), pair_count=pair_count,
                         positive_pct=round(100*sum(v>0 for v in returns.values())/count,4) if count else None,
                         dispersion=statistics.pstdev(returns.values()) if count else None)
        observed, known = cache["observed"], cache["known"]
        moment = clock()
        if not observed <= known <= moment or not 0 <= (moment-observed).total_seconds() <= 15:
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
                                  "fresh_pairs":count,"universe_pairs":cache["pair_count"]},
               "cross_market_dispersion": {"rolling_24h_stdev_pct": cache["dispersion"]},
               "candidate_relative_strength": {"rolling_24h_pct":own,
                    "vs_btc_pct_points": own-btc if own is not None and btc is not None else None,
                    "vs_eth_pct_points": own-eth if own is not None and eth is not None else None}}
        return {"global_market_crosscheck": row}
    except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError):
        return {}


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
        for pair, (returns, anchors, received, price, spread, turnover) in moves.items():
            reasons = [f"EARLY_{seconds//60}M" for seconds, threshold in EARLY_WINDOWS
                       if returns.get(f"ret{seconds//60}m", -math.inf) >= threshold]
            if not reasons:
                if returns:
                    active.discard(pair)
                continue
            if pair in active:
                continue
            active.add(pair)
            strength = max(returns[k] / threshold for seconds, threshold in EARLY_WINDOWS
                           for k in [f"ret{seconds//60}m"] if k in returns)
            relative = [value-benchmark[k] for k, value in returns.items()
                        for benchmark in (btc,eth) if k in benchmark]
            # Prefer relative leaders in weak markets, absolute momentum in broad
            # advances. All candidates still enter the same free technical P4.
            relative_strength = statistics.mean(relative) if relative else 0.0
            weight = 1-(breadth/100) if breadth is not None else .5
            score = strength + weight*relative_strength
            if not math.isfinite(score):
                continue
            pending[pair] = {"kind":EARLY_KIND,"schema_version":1,"pair":pair,
                "shadow_only":True,"paper_only":True,"real_money_actions_enabled":False,
                "fresh_recheck_invoked":False,"next_action":"SHADOW_OBSERVE_ONLY",
                "observed_at_utc":now.isoformat(),"source_pair_received_at_utc":received.isoformat(),
                "source_snapshot_written_at_utc":seen_at.isoformat(),"last_eur":price,
                "spread_pct":spread,"turnover24h_eur":turnover,"returns":returns,"reasons":reasons,
                "original_price_anchors":anchors,"market_priority":{"score":score,
                    "relative_short_pct_points":relative_strength,"breadth_24h_positive_pct":breadth,
                    "btc_short_returns_pct":btc,"eth_short_returns_pct":eth}}
        return pending
    except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError):
        return {}


def prepare_next_scanner_input(*, source: Path, series_id: str, series_started: datetime,
                               seen: set[str], attempted: set[str], clock, read_json,
                               before_public_read=lambda seconds: None,
                               asset_pairs_cache=None, scan_progress=None,
                               before_work=lambda: None,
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
    if (not source.is_dir() or any(p.is_symlink() or getattr(p, "is_junction", lambda: False)()
                                  for p in (source, *source.parents))):
        raise ValueError("original Scanner event directory missing or linked")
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

    generation = directory_generation()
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
    if "entries" not in scan_progress and (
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
            heapq.heappop(pending)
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
        early_pair = max(early, key=lambda pair: (early[pair]["observed_at_utc"],
                        early[pair]["market_priority"]["score"], pair), default=None)
        early_stamp = (utc(early[early_pair]["observed_at_utc"]).strftime("%Y%m%dT%H%M%S.%fZ")
                       if early_pair is not None else "")
        if pending and pending[0][1][:23] >= early_stamp:
            early_pair = None
        if early_pair is not None:
            name = early_stamp+"-"+early_pair.replace("/","-")+".json"
        else:
            _, name = pending[0]
        if name[:23] < earliest:
            # The heap is newest first; the entire remaining tail has expired.
            pending.clear()
            if early_pair is not None:
                early.pop(early_pair, None)
            if early:
                continue
            break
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

            evidence = fetch_public_entry_evidence(alt, pair, clock=checked_clock, loader=load_ohlc)
            if guard_error is not None:
                raise guard_error
            checkpoint(before_public_read, HTTP_JSON_TIMEOUT_SECONDS + KRAKEN_PUBLIC_SLOT_WAIT_SECONDS)
            ticker = dict(kraken_ticker(alt), pair=pair, observed_at_utc=checked_clock().isoformat())
            checkpoint(before_work)
            rows = asset_pairs_cache["rows"]
            matching_raw = {key: row for key, row in rows.items()
                            if isinstance(row, dict) and (row.get("altname") or key) == alt}
            metadata = dict(verified_spot_metadata(alt, pair, ticker,
                asset_pairs={"result": matching_raw}, observed_at_utc=asset_pairs_cache["observed"].isoformat()), altname=alt)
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
                context = local_market_context(path=source.parent / "kraken-eur-ticker-latest.json",
                    candidate=candidate, clock=clock, cache=scan_progress.setdefault("market_context_cache", {}),
                    universe_size=len(asset_pairs_cache["universe"]))
                checkpoint(before_work)
                consume(cid)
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
