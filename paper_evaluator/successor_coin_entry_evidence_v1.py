#!/usr/bin/env python3
"""Inactive, public Kraken Spot-EUR entry-evidence adapter for a future PAPER candidate.

NOT imported by active V2R4. No orders or model calls. It does not decide BUY/WAIT/REJECT.
A live observation may be used only *after* known_at_utc; never backdate a fetch.
"""
from __future__ import annotations

import json
import copy
import math
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from typing import Any, Callable

INTERVALS = (1, 5, 15)
MAX_ROWS = 32
# Same Kraken 15m response (no extra request): 289 closed bars cover
# the already implemented 72h horizon, including the initial close.
MAX_TREND_15M_ROWS = 289
USER_AGENT = "kraken-paper-successor-context/1.0 (public-readonly)"

# Only the native V3 owner opts in. Expire each closed interval at its actual
# next close; this is neither a quote cache nor a new history repository.
_NATIVE_CLOSED = {}
_ACTIVE_POSITION_PAIRS = set()
_POSITION_15M_ATTEMPTS = {}


def retain_native_position_pairs(pairs):
    """Retain the existing 15m cache only for active positions across closes."""
    _ACTIVE_POSITION_PAIRS.clear()
    _ACTIVE_POSITION_PAIRS.update(pairs)
    for pair in list(_POSITION_15M_ATTEMPTS):
        if pair not in _ACTIVE_POSITION_PAIRS:
            del _POSITION_15M_ATTEMPTS[pair]


def refresh_native_position_15m(pair, altname, *, clock, loader):
    """Optional one public aggregated read per active pair/closed interval.

    Reuse the entry owner cache; cold start requests at most 289 closed
    15m bars, later requests only the overlap/new bars. Missing/conflicting
    evidence is neutral, never synthetic. The caller owns the time budget.
    """
    observed = clock()
    current = native_closed_15m_horizons(pair, observed)
    if current and "4320" in current["horizons"]:
        return current
    bucket = _closed_bucket(observed, 15)
    if pair not in _ACTIVE_POSITION_PAIRS or _POSITION_15M_ATTEMPTS.get(pair) == bucket:
        return current
    if not altname or not altname.isalnum():
        return current
    _POSITION_15M_ATTEMPTS[pair] = bucket
    key = (pair, altname, 15)
    previous = _NATIVE_CLOSED.get(key)
    old = {}
    if previous and previous[0] <= previous[1] <= observed:
        raw = next(iter(previous[2]["result"].values()))
        old = {int(r[0]):r for r in raw if int(r[0])+900 <= previous[0].timestamp()}
    lower = (bucket-MAX_TREND_15M_ROWS)*900
    # Incomplete previous history needs a full 15m window, not a forever
    # incomplete incremental cache. Otherwise include one closed overlap.
    since = max(lower, max(old)-900) if len(old)>=MAX_TREND_15M_ROWS else lower
    try:
        reply=loader(altname,since)
        received=clock()
        if received<observed or _closed_bucket(received,15)!=bucket or reply.get("error"):
            return current
        result=reply["result"]
        matches=[(k,v) for k,v in result.items() if k!="last"]
        if len(matches)!=1 or not isinstance(matches[0][1],list):
            return current
        name,rows=matches[0]
        fresh={int(r[0]):r for r in rows if lower<=int(r[0]) and int(r[0])+900<=observed.timestamp()}
        if len(fresh)!=sum(lower<=int(r[0]) and int(r[0])+900<=observed.timestamp() for r in rows):
            return None
        overlap=set(old)&set(fresh)
        # Compare actual numeric OHLCV rather than textual formatting.
        if any(tuple(float(old[k][i]) for i in (1,2,3,4,6)) != tuple(float(fresh[k][i]) for i in (1,2,3,4,6)) for k in overlap):
            old={}
            _NATIVE_CLOSED.pop(key,None)
            current=None
        if since>lower and not overlap:
            old={}
        combined={**old,**fresh}
        closed=[combined[k] for k in sorted(combined) if k>=lower][-MAX_TREND_15M_ROWS:]
        frame=_frame(closed,15,observed)
        if frame.get("status")!="VALID" or _utc(frame["last_closed_bar_end_utc"]).timestamp()!=bucket*900:
            return current
        _NATIVE_CLOSED[key]=(observed,received,{"error":[],"result":{name:closed}},frame)
        return native_closed_15m_horizons(pair,received)
    except (ValueError,TypeError,KeyError,AttributeError,IndexError,OverflowError,OSError,RuntimeError):
        return current



def _closed_bucket(at, interval):
    return int(at.timestamp()) // (interval * 60)


def native_closed_1m_original(pair, altname, at):
    item = _NATIVE_CLOSED.get((pair, altname, 1))
    if item and item[0] <= item[1] <= at and _closed_bucket(item[0], 1) == _closed_bucket(at, 1):
        return item[0], item[1], copy.deepcopy(item[2])
    return None



def native_closed_15m_horizons(pair, at):
    """Use an existing, still-current native 15m acquisition only.

    No refresh, I/O, or timestamp relabelling; a cache miss is neutral.
    The returned observations retain the original acquisition clocks.
    """
    matches = []
    for (cached_pair, _, interval), item in _NATIVE_CLOSED.items():
        if cached_pair != pair or interval != 15:
            continue
        observed, known, _, frame = item
        if (observed <= known <= at
                and _closed_bucket(observed, 15) == _closed_bucket(at, 15)
                and frame.get("status") == "VALID"
                and _utc(frame["last_closed_bar_end_utc"]).timestamp()
                    == _closed_bucket(at, 15)*900):
            matches.append({"pair":pair, "observed_at_utc":_iso(observed),
                            "known_at_utc":_iso(known),
                            "last_closed_at_utc":frame["last_closed_bar_end_utc"],
                            "horizons":copy.deepcopy(frame.get("economic_horizons",{}))})
    if len(matches) != 1:
        return None
    return matches[0]


def _utc(value: str) -> datetime:
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        raise ValueError("timestamp must include timezone")
    return dt.astimezone(timezone.utc)


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _number(value: Any) -> float:
    n = float(value)
    if not math.isfinite(n):
        raise ValueError("nonfinite OHLC value")
    return n


def _normalize(rows: list[Any], interval: int, as_of: datetime) -> list[dict[str, float | int]]:
    """Strictly discard the still-open Kraken bar and any look-ahead data."""
    if not isinstance(rows, list):
        raise ValueError("OHLC rows must be a list")
    result = []
    for row in rows:
        if not isinstance(row, (tuple, list)) or len(row) < 7:
            raise ValueError("invalid Kraken OHLC row")
        ts = int(row[0]); span = interval * 60
        if ts <= 0 or ts % span:
            raise ValueError("unaligned Kraken candle timestamp")
        if ts + span > as_of.timestamp():
            continue  # newest mutable candle, even if it looks promising
        o, h, l, c, v = (_number(row[k]) for k in (1, 2, 3, 4, 6))
        if min(o, h, l, c) <= 0 or v < 0 or h < max(o, c) or l > min(o, c) or l > h:
            raise ValueError("invalid Kraken candle prices or volume")
        result.append({"start_utc": ts, "open": o, "high": h, "low": l, "close": c, "volume": v})
    result.sort(key=lambda a: a["start_utc"])
    if any(result[i]["start_utc"] == result[i - 1]["start_utc"] for i in range(1, len(result))):
        raise ValueError("duplicate Kraken candle")
    return result[-(MAX_TREND_15M_ROWS if interval == 15 else MAX_ROWS):]


def _contiguous(rows: list[dict], interval: int, count: int) -> bool:
    if len(rows) < count:
        return False
    seq = rows[-count:]
    return all(seq[i]["start_utc"] - seq[i - 1]["start_utc"] == interval * 60
               for i in range(1, len(seq)))


def _frame(rows: list[Any], interval: int, as_of: datetime) -> dict[str, Any]:
    candles = _normalize(rows, interval, as_of)
    if not candles:
        return {"status": "MISSING", "reason": "NO_CLOSED_BARS", "interval_min": interval}
    last = candles[-1]
    age = as_of.timestamp() - (last["start_utc"] + interval * 60)
    if age > interval * 60 * 1.5:
        return {"status": "STALE", "reason": "LAST_CLOSED_BAR_TOO_OLD", "interval_min": interval,
                "last_closed_bar_end_utc": _iso(datetime.fromtimestamp(last["start_utc"] + interval * 60, timezone.utc))}
    if not _contiguous(candles, interval, 6):
        return {"status": "INCOMPLETE", "reason": "INSUFFICIENT_CONTIGUOUS_BARS", "interval_min": interval,
                "last_closed_bar_end_utc": _iso(datetime.fromtimestamp(last["start_utc"] + interval * 60, timezone.utc))}
    prev_vols = [r["volume"] for r in candles[-6:-1]]
    avg_prior = sum(prev_vols) / len(prev_vols)
    # V3 P4 permits 15m volume_ratio_4 (four prior CLOSED candles).
    # Never substitute the existing five-bar ratio; that changes the thesis.
    four_prior_volumes = [r["volume"] for r in candles[-5:-1]]
    avg_prior_four = sum(four_prior_volumes)/len(four_prior_volumes)
    out: dict[str, Any] = {
        "status": "VALID", "interval_min": interval,
        "last_closed_bar_end_utc": _iso(datetime.fromtimestamp(last["start_utc"] + interval * 60, timezone.utc)),
        "closed_close_eur": round(last["close"], 10),
        "closed_high_eur": round(last["high"], 10),
        "closed_low_eur": round(last["low"], 10),
        "closed_volume_base": round(last["volume"], 10),
        "prior_5_closed_high_eur": round(max(r["high"] for r in candles[-6:-1]), 10),
        "volume_ratio_prior_5": round(last["volume"] / avg_prior, 5) if avg_prior > 0 else None,
        "volume_ratio_prior_4": round(last["volume"] / avg_prior_four, 5) if avg_prior_four>0 else None,
        "volume_ratio_status": "VALID" if avg_prior > 0 else "MISSING_ZERO_BASELINE",
    }
    if interval == 1:
        # Same already-normalized CLOSED bars; no requests or new samples.
        # These are observed features, not new profitable-entry thresholds.
        out["closed_short_returns_pct"] = {
            str(minutes): round(100 * (last["close"] / candles[-minutes-1]["close"] - 1), 8)
            for minutes in (1, 2, 5) if _contiguous(candles, 1, minutes+1)
        }
    if interval == 15:
        # Compact causal summaries, not extra persistent raw history.
        from paper_evaluator.rule_based_paper_decision_v1 import horizon_observations
        out["economic_horizons"] = horizon_observations(candles, interval=15)
        if _contiguous(candles, 15, 15):
            tail = candles[-15:]
            tr = [max(r["high"] - r["low"], abs(r["high"] - tail[i - 1]["close"]),
                      abs(r["low"] - tail[i - 1]["close"]))
                  for i, r in enumerate(tail) if i > 0]
            out["atr14_eur"] = round(sum(tr) / len(tr), 10)
            out["atr_status"] = "VALID"
        else:
            out["atr14_eur"] = None
            out["atr_status"] = "MISSING_CONTIGUOUS_15_BARS"
        if _contiguous(candles, 15, 8):
            out["recent_8bar_low_eur"] = round(min(r["low"] for r in candles[-8:]), 10)
        else:
            out["recent_8bar_low_eur"] = None
    return out


def build_entry_evidence(
    pair: str, rows_by_interval: dict[int, list[Any] | None], *,
    observed_at_utc: str, known_at_utc: str,
) -> dict[str, Any]:
    """Pure, independently testable adapter. Missing source is NOT a bearish signal.

    observed_at_utc is the timestamp fixed before acquisition.
    known_at_utc is the completion timestamp (never earlier than observed_at_utc).
    The result must never be treated as known before known_at_utc.
    """
    observed, known = _utc(observed_at_utc), _utc(known_at_utc)
    if known < observed:
        raise ValueError("known_at earlier than observation")
    if not isinstance(pair, str) or not pair.endswith("/EUR") or len(pair) > 24:
        raise ValueError("Kraken EUR pair required")
    frames = {}
    for interval in INTERVALS:
        rows = rows_by_interval.get(interval)
        if rows is None:
            frames[str(interval)] = {"status": "MISSING", "reason": "SOURCE_UNAVAILABLE", "interval_min": interval}
            continue
        try:
            frames[str(interval)] = _frame(rows, interval, observed)
        except (ValueError, TypeError, OverflowError, KeyError) as exc:
            frames[str(interval)] = {"status": "INVALID", "reason": type(exc).__name__, "interval_min": interval}
    return _assemble_entry_evidence(pair, rows_by_interval, frames, observed, known)


def _assemble_entry_evidence(pair, rows_by_interval, frames, observed, known):
    statuses = [f["status"] for f in frames.values()]
    # Reuse the SAME original Kraken 15m response already acquired for P0.
    # Bounded source-known OHLC history is NOT proof these bars were observed
    # at their historical closes. Only the original capture's known_at clock
    # can authorize a later, genuinely NEW 5m continuity decision.
    initial_closed_15m = []
    if frames["15"].get("status") == "VALID":
        try:
            initial_closed_15m = _normalize(rows_by_interval[15], 15, observed)[-4:]
        except (ValueError, TypeError, KeyError, OverflowError):
            initial_closed_15m = []
    return {
        "kind": "SUCCESSOR_COIN_ENTRY_EVIDENCE_V1", "schema_version": 1,
        "authority": "RESEARCH_ONLY_NOT_A_TRADE_OR_STOP_PLAN",
        "source": "kraken_public_spot_eur_ohlc_closed_bars", "pair": pair,
        "observed_at_utc": _iso(observed), "known_at_utc": _iso(known),
        "available_for_decision_no_earlier_than_utc": _iso(known),
        "status": "COMPLETE" if all(s == "VALID" for s in statuses) and frames["15"].get("atr_status") == "VALID" else "PARTIAL_OR_MISSING",
        "frames": frames,
        "initial_pit_closed_15m_ohlc": initial_closed_15m,
        "guardrails": {"no_orders": True, "no_buy_authority": True,
                       "missing_is_not_negative": True, "incomplete_bar_discarded": True,
                       "historical_backfill_claimed": False},
    }



class NativeScannerPreflight(dict):
    """Same preflight mapping, with an ephemeral original OHLC observation.

    The sidecar is not JSON and cannot originate from a persisted release
    packet. It grants no admission or execution authority.
    """
    def __init__(self, preflight, candidate, series_id, evidence, *,
                 asset_pairs=None, metadata_observed_at=None, optional_context=None):
        super().__init__(preflight)
        self._closed_evidence = evidence
        self._asset_pairs = asset_pairs
        self._metadata_observed_at = metadata_observed_at
        self._optional_context = optional_context or {}
        self._identity = (series_id, candidate.get("candidate_id"),
                          candidate.get("pair"), candidate.get("altname"))

    def _matches(self, candidate, series_id):
        return self._identity == (series_id, candidate.get("candidate_id"),
                                  candidate.get("pair"), candidate.get("altname"))

    def original_asset_pairs(self, candidate, series_id, now):
        """Use the existing native 60s AssetPairs cache, without extending it."""
        try:
            if (self._matches(candidate, series_id) and self._asset_pairs
                    and 0 <= (_utc(now)-_utc(self._metadata_observed_at)).total_seconds() <= 60):
                return {"asset_pairs": self._asset_pairs,
                        "observed_at_utc": self._metadata_observed_at}
        except (ValueError, TypeError, AttributeError, OverflowError):
            pass
        return {}

    def optional_context(self, candidate, series_id, now):
        if not self._matches(candidate, series_id):
            return {}
        result=dict(self._optional_context)
        try:
            row=result["global_market_crosscheck"]
            if not 0 <= (_utc(now)-_utc(row["observed_at_utc"])).total_seconds() <= 15:
                result.pop("global_market_crosscheck",None)
        except (KeyError, ValueError, TypeError, AttributeError, OverflowError):
            result.pop("global_market_crosscheck",None)
        # Independent reaction provenance is checked at the actual P4 clock.
        return result

    def closed_evidence(self, candidate, series_id, now):
        """Reuse only while every closed interval remains the same."""
        if self._identity != (series_id, candidate.get("candidate_id"),
                              candidate.get("pair"), candidate.get("altname")):
            return None
        e = self._closed_evidence
        try:
            if (e["kind"] != "SUCCESSOR_COIN_ENTRY_EVIDENCE_V1"
                    or e["source"] != "kraken_public_spot_eur_ohlc_closed_bars"
                    or e["pair"] != candidate["pair"] or e["status"] != "COMPLETE"):
                return None
            observed, known, decision = _utc(e["observed_at_utc"]), _utc(e["known_at_utc"]), _utc(now)
            if not observed <= known <= decision:
                return None
            # One-minute boundary is sufficient for all three intervals.
            # Do not relabel old evidence with a new acquisition timestamp.
            if int(observed.timestamp()) // 60 != int(decision.timestamp()) // 60:
                return None
            for interval in INTERVALS:
                frame = e["frames"][str(interval)]
                if (frame["status"] != "VALID" or frame["interval_min"] != interval
                        or _utc(frame["last_closed_bar_end_utc"]).timestamp()
                           != int(decision.timestamp()) // (interval * 60) * (interval * 60)):
                    return None
            return e
        except (KeyError, TypeError, ValueError, AttributeError, OverflowError):
            return None


def _native_entry_evidence(altname, pair, clock, loader, start):
    """Use actual per-interval observation clocks and refresh only a crossed close."""
    for key, item in list(_NATIVE_CLOSED.items()):
        if item[1] > start or (_closed_bucket(item[0], key[2]) != _closed_bucket(start, key[2])
                               and not (key[2]==15 and key[0] in _ACTIVE_POSITION_PAIRS)):
            del _NATIVE_CLOSED[key]
    observations = {}
    def acquire(interval):
        key = (pair, altname, interval)
        observed = clock()
        item = _NATIVE_CLOSED.get(key)
        if item and item[0] <= item[1] <= observed and _closed_bucket(item[0], interval) == _closed_bucket(observed, interval):
            return item
        _NATIVE_CLOSED.pop(key, None)
        try:
            reply = loader(altname, interval)
            received = clock()
            if received < observed or not isinstance(reply, dict) or reply.get("error") or not isinstance(reply.get("result"), dict):
                raise ValueError("Kraken OHLC source error")
            matching = [(k, v) for k, v in reply["result"].items() if k != "last"]
            if len(matching) != 1 or not isinstance(matching[0][1], list):
                raise ValueError("ambiguous Kraken OHLC response")
            frame = _frame(matching[0][1], interval, observed)
            # Keep source rows only for their existing evidence windows; no
            # synthetic candle, altered source clock or new data store.
            keep = 62 if interval == 1 else MAX_TREND_15M_ROWS + 1 if interval == 15 else MAX_ROWS + 1
            compact = {"error": [], "result": {matching[0][0]: sorted(matching[0][1], key=lambda row: int(row[0]))[-keep:]}}
            item = (observed, received, compact, frame)
            if (frame.get("status") == "VALID"
                    and _utc(frame["last_closed_bar_end_utc"]).timestamp() == _closed_bucket(observed, interval) * interval * 60
                    and _closed_bucket(observed, interval) == _closed_bucket(received, interval)):
                _NATIVE_CLOSED[key] = item
            return item
        except (ValueError, KeyError, TypeError, OSError, TimeoutError, OverflowError):
            return None
    for interval in INTERVALS:
        observations[interval] = acquire(interval)
    # A slow response may cross a close, including while another interval is
    # read. Refresh only those actually crossed, longest interval first. No
    # retry loop or sleep. Failed/gapped data is not filled from older cache.
    for interval in reversed(INTERVALS):
        item = observations[interval]
        if item and _closed_bucket(item[0], interval) != _closed_bucket(clock(), interval):
            observations[interval] = acquire(interval)
    end = clock()
    observed = observations[1][0] if observations[1] else min(
        (item[0] for item in observations.values() if item is not None), default=start)
    frames, snapshots, source_times = {}, {}, {}
    for interval, item in observations.items():
        if item is not None:
            at, known, raw, frame = item
            source_times[str(interval)] = {"observed_at_utc": _iso(at), "known_at_utc": _iso(known)}
            # If the second observation still crossed a close, report partial
            # rather than inventing a newly closed candle or looping forever.
            if (_closed_bucket(at, interval) == _closed_bucket(end, interval)
                    and (not frame.get("last_closed_bar_end_utc") or _utc(frame["last_closed_bar_end_utc"]) <= observed)):
                frames[str(interval)] = copy.deepcopy(frame)
                snapshots[interval] = next(iter(raw["result"].values()))
                continue
        frames[str(interval)] = {"status": "MISSING", "reason": "SOURCE_UNAVAILABLE_OR_CLOSE_CHANGED", "interval_min": interval}
        snapshots[interval] = None
    known = max((item[1] for item in observations.values() if item is not None), default=end)
    if not isinstance(pair, str) or not pair.endswith("/EUR") or len(pair) > 24 or not observed <= known <= end:
        raise ValueError("canonical native market observation required")
    result = _assemble_entry_evidence(pair, snapshots, frames, observed, known)
    result["original_interval_observations"] = source_times
    return result


def fetch_public_entry_evidence(altname: str, pair: str, *,
                                clock: Callable[[], datetime] | None = None,
                                loader: Callable[[str, int], dict] | None = None,
                                native_reuse: bool = False) -> dict[str, Any]:
    """Manual research invocation only. Three bounded public reads, no persistence."""
    clock = clock or (lambda: datetime.now(timezone.utc))
    if not altname or len(altname) > 40 or not altname.isalnum():
        raise ValueError("verified Kraken AssetPairs altname required")
    start = clock()
    if start.tzinfo is None:
        raise ValueError("clock must be timezone-aware")
    def live_loader(symbol: str, interval: int) -> dict:
        qs = urllib.parse.urlencode({"pair": symbol, "interval": interval})
        request = urllib.request.Request("https://api.kraken.com/0/public/OHLC?" + qs,
                                         headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(request, timeout=9) as response:
            return json.loads(response.read(1_000_000).decode("utf-8"))
    loader = loader or live_loader
    if native_reuse:
        return _native_entry_evidence(altname, pair, clock, loader, start)
    snapshots: dict[int, list[Any] | None] = {}
    for interval in INTERVALS:
        try:
            reply = loader(altname, interval)
            if not isinstance(reply, dict) or reply.get("error") or not isinstance(reply.get("result"), dict):
                raise ValueError("Kraken OHLC source error")
            matching = [(k, v) for k, v in reply["result"].items() if k != "last"]
            if len(matching) != 1 or not isinstance(matching[0][1], list):
                raise ValueError("ambiguous Kraken OHLC response")
            snapshots[interval] = matching[0][1]
        except (ValueError, KeyError, TypeError, OSError, TimeoutError):
            snapshots[interval] = None
    end = clock()
    return build_entry_evidence(pair, snapshots, observed_at_utc=_iso(start), known_at_utc=_iso(end))
