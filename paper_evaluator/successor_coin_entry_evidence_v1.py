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
USER_AGENT = "kraken-paper-successor-context/1.0 (public-readonly)"

# Only the native V3 owner opts in. Expire each closed interval at its actual
# next close; this is neither a quote cache nor a new history repository.
_NATIVE_CLOSED = {}


def _closed_bucket(at, interval):
    return int(at.timestamp()) // (interval * 60)


def native_closed_1m_original(pair, altname, at):
    item = _NATIVE_CLOSED.get((pair, altname, 1))
    if item and item[0] <= item[1] <= at and _closed_bucket(item[0], 1) == _closed_bucket(at, 1):
        return item[0], item[1], copy.deepcopy(item[2])
    return None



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
    return result[-MAX_ROWS:]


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
        try:
            # Existing local feed's own snapshot-age contract, not a BUY gate.
            row = self._optional_context["global_market_crosscheck"]
            if 0 <= (_utc(now)-_utc(row["observed_at_utc"])).total_seconds() <= 15:
                return self._optional_context
        except (KeyError, ValueError, TypeError, AttributeError, OverflowError):
            pass
        return {}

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
    snapshots: dict[int, list[Any] | None] = {}
    source_times = {}
    prepared_frames = {}
    if native_reuse:
        for key, item in list(_NATIVE_CLOSED.items()):
            if item[1] > start or _closed_bucket(item[0], key[2]) != _closed_bucket(start, key[2]):
                del _NATIVE_CLOSED[key]
    for interval in INTERVALS:
        try:
            key = (pair, altname, interval)
            item = _NATIVE_CLOSED.get(key) if native_reuse else None
            if item is not None:
                observed, received, reply, cached_frame = item
            else:
                reply = loader(altname, interval)
                observed, received = start, clock() if native_reuse else start
            if not isinstance(reply, dict) or reply.get("error") or not isinstance(reply.get("result"), dict):
                raise ValueError("Kraken OHLC source error")
            matching = [(k, v) for k, v in reply["result"].items() if k != "last"]
            if len(matching) != 1 or not isinstance(matching[0][1], list):
                raise ValueError("ambiguous Kraken OHLC response")
            snapshots[interval] = matching[0][1]
            if native_reuse:
                source_times[str(interval)] = (observed, received)
                # Cache only correctly aligned, complete closed evidence.
                frame = copy.deepcopy(cached_frame) if item is not None else _frame(snapshots[interval], interval, start)
                prepared_frames[str(interval)] = frame
                if (frame.get("status") == "VALID"
                        and _utc(frame["last_closed_bar_end_utc"]).timestamp()
                            == _closed_bucket(start, interval) * interval * 60
                        and observed <= received
                        and _closed_bucket(start, interval) == _closed_bucket(received, interval)):
                    if item is None:
                        # Keep original returned rows, including the 60-minute
                        # prospective capture window. Never reuse an open candle.
                        keep = 62 if interval == 1 else MAX_ROWS + 1
                        compact = {"error": [], "result": {k: sorted(v, key=lambda row: int(row[0]))[-keep:] for k, v in reply["result"].items() if k != "last"}}
                        _NATIVE_CLOSED[key] = (observed, received, compact, copy.deepcopy(frame))
                else:
                    _NATIVE_CLOSED.pop(key, None)
        except (ValueError, KeyError, TypeError, OSError, TimeoutError):
            snapshots[interval] = None
    end = clock()
    if not native_reuse:
        return build_entry_evidence(pair, snapshots, observed_at_utc=_iso(start), known_at_utc=_iso(end))
    # The 1m observation remains the actual original time; longer closed
    # intervals may be from earlier observations within their same close.
    # Never label a wholly reused snapshot as newly acquired.
    observed = source_times.get("1", (start, end))[0]
    known = max((value[1] for value in source_times.values()), default=end)
    if not isinstance(pair, str) or not pair.endswith("/EUR") or len(pair) > 24 or known < observed:
        raise ValueError("canonical native market observation required")
    # All cached frames were closed at the same interval boundary; retain
    # their validated values, and never cache missing or invalid observations.
    for interval in INTERVALS:
        if str(interval) not in prepared_frames:
            prepared_frames[str(interval)] = {"status": "MISSING", "reason": "SOURCE_UNAVAILABLE", "interval_min": interval}
    result = _assemble_entry_evidence(pair, snapshots, prepared_frames, observed, known)
    result["original_interval_observations"] = {key: {"observed_at_utc": _iso(a), "known_at_utc": _iso(b)}
                                                for key, (a, b) in source_times.items()}
    return result
