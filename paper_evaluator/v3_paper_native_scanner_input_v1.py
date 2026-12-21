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


def original_candidate(event: dict, *, observed: datetime, series_started: datetime) -> dict | None:
    """Preserve the original scanner clock and the existing canonical handoff ID."""
    # Legacy liquidity/recheck labels belong to the source evidence.
    # The released V3 preflight alone determines review eligibility.
    pair = event.get("pair")
    if (event.get("kind") != "V2R4_WS_SHADOW_DISCOVERY"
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
    return {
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
            "source": "MINIPC_V2R4_WS_SHADOW_DISCOVERY", "source_event_id": event_id,
            "sensor_price_eur": price, "spread_pct": event.get("spread_pct"),
            "turnover24h_eur": event.get("turnover24h_eur"), "source_event": event,
        },
    }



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
            for pair, row in snapshot["pairs"].items():
                if not isinstance(row, dict) or row.get("symbol") != pair or not pair.endswith("/EUR"):
                    continue
                try:
                    value = row.get("change24_pct")
                    received = utc(row["received_at_utc"])
                    if (type(value) in (float,int) and math.isfinite(value)
                            and 0 <= (observed-received).total_seconds() <= 180):
                        returns[pair] = value
                except (KeyError, ValueError, TypeError, OverflowError, AttributeError):
                    continue
            cache.clear()
            count = len(returns)
            if "BTC/EUR" in returns and "XBT/EUR" in returns:
                returns.pop("XBT/EUR")
                count = len(returns)
            pair_count = snapshot.get("pair_count")
            if not count or type(pair_count) is not int or pair_count < count:
                return {}
            cache.update(generation=generation, observed=observed, returns=returns,
                         known=clock(), pair_count=pair_count,
                         positive_pct=round(100*sum(v>0 for v in returns.values())/count,4),
                         dispersion=statistics.pstdev(returns.values()))
        observed, known = cache["observed"], cache["known"]
        moment = clock()
        if not observed <= known <= moment or not 0 <= (moment-observed).total_seconds() <= 15:
            return {}
        returns = cache["returns"]
        if not returns:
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
        heapq.heappop(pending)
        if cid is not None:
            attempted.add(cid)
            scan_progress["attempted"].add(cid)

    while pending:
        checkpoint(before_work)
        _, name = pending[0]
        if name[:23] < earliest:
            # The heap is newest first; the entire remaining tail has expired.
            pending.clear()
            break
        if name[:23] > latest:
            due = scan_progress["future_due"]
            scan_progress["future_due"] = name[:23] if due is None else min(due, name[:23])
            consume()
            continue
        known_id = ids.get(name)
        if known_id is not None and (known_id in seen or known_id in attempted):
            consume()
            continue
        path = source / name
        try:
            event = read_json(path)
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
