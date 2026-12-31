"""Development candidate for the existing V3 native owner's locked phase.

No CLI, credentials, scheduler, independent writer or default production path.
Only explicit paths and the existing owner wrapper may call the sweep. The
capability is an accidental-misuse guard, not release authority. All fills are
virtual Paper receipts. New Stage2 execution requires a separately approved
policy; the technical baseline does not implicitly activate it.
"""
from __future__ import annotations

import hashlib
import copy
import io
import json
import math
import os
import re
import stat
import time
import zipfile
import threading
from collections import defaultdict
from datetime import timedelta
from pathlib import Path
from typing import Any, Callable

from paper_evaluator.v3_experimental_paper_journal_v1 import (
    KIND, clock, make_receipt, store_receipt_explicitly, publish_immutable_bytes, journal_original_index,
)
from paper_evaluator.v3_paper_cloud_receipt_sync_v1 import REVISION

_LOCKED_SWEEP_CAPABILITY = object()
# Process-local rotation only; never an authority, journal or additional task.
_LAST_STRATEGY_FIRST = None
TRADE_PHASES = {"PAPER_FILL", "PAPER_STAGE2", "PAPER_PARTIAL_EXIT", "PAPER_STOP_UPDATE", "PAPER_EXIT"}
FINAL_HORIZONS = {"FOLLOWUP_6H", "FOLLOWUP_24H", "FOLLOWUP_72H"}
ORIGINS = {"SCANNER_CAPTURE", "P1_CHILD_ENROLLMENT", "SOURCE_CATALYST"}
FEE = 0.006                  # existing V3 policy, each side
SLIPPAGE = 0.0008            # existing free-rule P4 assumption, each side
SCOUT_EUR = 50.0
STAGE2_EUR = 50.0
MAX_JOURNAL_FILES = 30000    # active retention target, never a reconstruction veto
MAX_CAPTURE_FILES = 30000
MAX_RECEIPT_BYTES = 16000
_ORIGINAL_INVENTORY_ARCHIVE: Path | None = None
_ORIGINAL_INVENTORY_DEFER_CACHE_MISS = False
_ORIGINAL_INVENTORY_CACHE = None
_ORIGINAL_INVENTORY_PART_CACHE = {}
_ORIGINAL_INVENTORY_PART_CACHE_BYTES = 0
_ORIGINAL_INVENTORY_CACHE_LOCK = threading.RLock()
# One exact-byte inventory memo, under the existing single-writer owner. A
# cache miss never prevents processing. Keep caller mutations out of the memo.
_POSITION_FOLD_MEMO = None
# The last reported live ledger had 4,153 Journal/ACK receipts. 512 MiB also
# covers 30k maximum-size receipts plus the existing 8 MiB ACK bound, while
# keeping Capture originals out of the hot-path cache.
MAX_ARCHIVE_POSITION_CACHE_BYTES = 512 * 1024 * 1024

class ArchivePositionCacheCapacityDeferred(MemoryError):
    """The complete historical position snapshot exceeds its existing bound."""

CAPTURE_LAG_MINUTES = 15     # existing prospective provenance contract
CAPTURE_CADENCE_MINUTES = 5  # existing capture observation intent
HEX = re.compile(r"[0-9a-f]{64}")


def _regular(path: Path, size: int) -> bytes:
    if not path.is_file() or any(p.is_symlink() or getattr(p, "is_junction", lambda: False)() for p in (path, *path.parents)):
        raise ValueError("unsafe evidence path")
    n = path.stat().st_size
    if not 0 < n <= size:
        raise ValueError("bounded evidence size")
    raw = path.read_bytes()
    if len(raw) != n:
        raise ValueError("evidence changed during read")
    return raw


def _json(path: Path, size: int) -> dict:
    def unique(pairs):
        d = {}
        for k, v in pairs:
            if k in d:
                raise ValueError("duplicate JSON field")
            d[k] = v
        return d
    def no_constant(_):
        raise ValueError("nonfinite JSON")
    v = json.loads(_regular(path, size), object_pairs_hook=unique, parse_constant=no_constant)
    if not isinstance(v, dict):
        raise ValueError("evidence object required")
    return v


def _number(x: Any, *, zero=False) -> float:
    if type(x) not in (int, float) or not math.isfinite(x) or (x < 0 if zero else x <= 0):
        raise ValueError("invalid positive/nonnegative Paper number")
    return float(x)


def _same(a, b) -> bool:
    return math.isclose(a, b, rel_tol=1e-8, abs_tol=1e-9)


def _witnessed_structural_stop(data, new_stop):
    """Recognize the existing strategic support cap, not an arbitrary below-cost stop."""
    evidence = data.get("market_phase_evidence")
    if not isinstance(evidence, dict) or evidence.get("broader_trend_intact") is not True:
        return False
    thesis = evidence.get("qualitative_thesis")
    if not isinstance(thesis, dict) or not isinstance(thesis.get("direct_direction"), str) or thesis["direct_direction"] == "NEGATIVE":
        return False
    try:
        # The producer rounds its strictly positive score to six decimals.
        _number(evidence["combined_score"], zero=True)
        return _number(evidence["relevant_support_eur"]) == new_stop
    except (ValueError, KeyError, TypeError):
        return False


def event_id(row: dict) -> str:
    return hashlib.sha256("|".join(str(row[k]) for k in (
        "series_id", "candidate_id", "phase", "event_key")).encode()).hexdigest()


def scout_quantity(notional, ask, *, adaptive=False):
    return math.floor(notional/ask*1e10)/1e10 if adaptive else round(notional/ask,10)


def valid_scout_size(fill_data, p4_data=None):
    """Preserve exact legacy receipts; new bounded size requires matching P4.

    The native release is unchanged. Check actual EUR risk, market minimum,
    selected amount, fee, and no greater-than-50 amount from original data.
    """
    try:
        ask=_number(fill_data["paper_entry_ask_eur"]); qty=_number(fill_data["paper_entry_qty"])
        fee=_number(fill_data["paper_entry_fee_eur"],zero=True)
        allocation=fill_data.get("market_phase_evidence",{}).get("adaptive_allocation")
        if allocation is None:
            return _same(qty*ask,SCOUT_EUR) and _same(fee,SCOUT_EUR*FEE)
        kind=allocation.get("kind")
        new=kind=="R7_COMPARATIVE_PAPER_ALLOCATION_V2"
        if (not isinstance(p4_data,dict)
                or p4_data.get("p4_decision")!="BUY_SCOUT"
                or p4_data.get("p4_status")!="FULL_BUY_SCOUT_CONTRACT_VALIDATED_OFFLINE_NOT_RELEASE_EVIDENCE"
                or p4_data.get("market_phase_evidence",{}).get("adaptive_allocation")!=allocation
                or kind not in ("R7_ADAPTIVE_SCOUT_ALLOCATION_V1","R7_COMPARATIVE_PAPER_ALLOCATION_V2")):
            return False
        amount=_number(allocation["scout_eur"])
        if not (40<=amount<=240 if new else 0<amount<=SCOUT_EUR) or abs(amount*100-round(amount*100))>1e-6:
            return False
        stop=_number(fill_data["validated_stop_eur"])
        factor=(1-SLIPPAGE)*(1-FEE)
        ref=(min(240.,_number(allocation["budget_eur"])) if new else SCOUT_EUR)*(1+FEE-.98*factor)
        group=_number(allocation["pair_open_stop_risk_eur"],zero=True) if new else 0.
        if new and (qty*ask<40-1e-8 or amount+_number(allocation["pair_open_cost_eur"],zero=True)/(1+FEE)>240+1e-8):
            return False
        actual_risk=amount*(1+FEE-stop/ask*factor)
        return (stop<ask and _same(p4_data["ask_eur"],ask)
            and _same(p4_data["validated_stop_eur"],stop)
            and _same(p4_data["validated_stage2_eur"],fill_data["validated_stage2_eur"])
            and _same(allocation["reference_risk_eur"],ref)
            and _same(allocation["stop_risk_eur"],actual_risk)
            and 0<actual_risk<=ref-group+1e-8
            and amount*(1+FEE)<=_number(allocation["cash_before_eur"])+1e-8
            and qty>=_number(allocation["ordermin"])
            and qty*ask+1e-8>=_number(allocation["costmin"],zero=True)
            and _same(qty,scout_quantity(amount,ask,adaptive=True))
            and _same(fee,round(amount*FEE,6)))
    except (ValueError,TypeError,KeyError,AttributeError,OverflowError,ZeroDivisionError):
        return False

def adaptive_position(p):
    allocation=p["fill"]["data"].get("market_phase_evidence",{}).get("adaptive_allocation")
    return allocation if isinstance(allocation,dict) and allocation.get("kind") in ("R7_ADAPTIVE_SCOUT_ALLOCATION_V1","R7_COMPARATIVE_PAPER_ALLOCATION_V2") else None

def _same_position(a: dict, b: dict) -> bool:
    return all(a[k] == b[k] for k in ("series_id", "candidate_id", "revision", "pair")) and clock(a["event_time_utc"]) == clock(b["event_time_utc"])


def configure_original_inventory_archive(directory: Path | None, *, defer_cache_miss=False) -> None:
    """Set the existing Mistral path; a hot owner cycle may forbid cold reads."""
    global _ORIGINAL_INVENTORY_ARCHIVE, _ORIGINAL_INVENTORY_DEFER_CACHE_MISS
    _ORIGINAL_INVENTORY_DEFER_CACHE_MISS = bool(defer_cache_miss)
    if directory is None:
        _ORIGINAL_INVENTORY_ARCHIVE = None
        return
    if defer_cache_miss:
        # Only the existing background verifier touches the Mistral device.
        # The local owner records the expected path without a filesystem read.
        _ORIGINAL_INVENTORY_ARCHIVE = Path(os.path.abspath(directory))
        return
    directory = Path(directory).resolve(strict=False)
    existing = [p for p in (directory, *directory.parents) if p.exists()]
    if any(p.is_symlink() or getattr(p, "is_junction", lambda: False)() for p in existing):
        raise ValueError("verified original inventory archive directory required")
    _ORIGINAL_INVENTORY_ARCHIVE = directory


def _read_verified_archived_originals(directory: Path, *, checkpoint=lambda: None):
    """Stream members covered by the existing partitioned inventory hashes."""
    global _ORIGINAL_INVENTORY_PART_CACHE_BYTES
    if directory is None:
        return
    if not directory.exists():
        raise OSError("original inventory archive unavailable")
    if (not directory.is_dir() or any(p.is_symlink() or getattr(p, "is_junction", lambda: False)()
                                      for p in (directory, *directory.parents))):
        raise ValueError("original inventory archive unavailable")
    names: dict[str, str] = {}
    ack_digests: set[str] = set()
    manifests = sorted(directory.glob("R7-Originalbestand-*.json"))
    if not manifests:
        raise OSError("verified original inventory manifest unavailable")
    if len(manifests) > 10000:
        raise ValueError("original inventory manifest capacity exceeded")
    for manifest in manifests:
        checkpoint()
        if manifest.is_symlink() or not manifest.is_file() or manifest.stat().st_size > 8_000_000:
            raise ValueError("invalid original inventory manifest")
        wire = manifest.read_bytes()
        if manifest.name != f"R7-Originalbestand-{hashlib.sha256(wire).hexdigest()}.json":
            raise ValueError("original inventory manifest digest mismatch")
        value = json.loads(wire)
        if (value.get("kind") != "R7_ORIGINALBESTAND_V1"
                or not isinstance(value.get("parts"), list) or len(value["parts"]) > 4096):
            raise ValueError("unsupported original inventory manifest")
        manifest_names: set[str] = set()
        for part in value["parts"]:
            checkpoint()
            digest, expected = part.get("sha256"), part.get("files")
            if (not isinstance(digest, str) or not HEX.fullmatch(digest)
                    or not isinstance(expected, dict) or len(expected) > 1024):
                raise ValueError("invalid original inventory partition")
            path = directory / f"R7-Originalbestand-{digest}.zip"
            if path.is_symlink() or not path.is_file() or path.stat().st_size > 32*1024*1024:
                raise ValueError("original inventory partition unavailable")
            stat_result = path.stat()
            part_key = (str(path.resolve()), digest, stat_result.st_size,
                        stat_result.st_mtime_ns, stat_result.st_ctime_ns)
            with _ORIGINAL_INVENTORY_CACHE_LOCK:
                cached_part = _ORIGINAL_INVENTORY_PART_CACHE.get(part_key)
            if cached_part is None:
                packed = path.read_bytes()
                if hashlib.sha256(packed).hexdigest() != digest:
                    raise ValueError("original inventory partition digest mismatch")
                with zipfile.ZipFile(io.BytesIO(packed)) as archive:
                    if sorted(archive.namelist()) != sorted(expected):
                        raise ValueError("original inventory partition membership mismatch")
                    records = []
                    for name, checksum in expected.items():
                        checkpoint()
                        member = archive.getinfo(name)
                        raw = archive.read(name)
                        if len(raw) > 16*1024*1024 or hashlib.sha256(raw).hexdigest() != checksum:
                            raise ValueError("original inventory member digest mismatch")
                        records.append((name, checksum, member.file_size,
                                        raw if name == "ack.json" or name.startswith("journal/") else None))
                cache_bytes = sum(len(raw) for _, _, _, raw in records if raw is not None) + len(records) * 128
                cached_part = tuple(records)
                with _ORIGINAL_INVENTORY_CACHE_LOCK:
                    if _ORIGINAL_INVENTORY_PART_CACHE_BYTES + cache_bytes <= MAX_ARCHIVE_POSITION_CACHE_BYTES:
                        _ORIGINAL_INVENTORY_PART_CACHE[part_key] = cached_part
                        _ORIGINAL_INVENTORY_PART_CACHE_BYTES += cache_bytes
            if tuple(sorted(name for name, _, _, _ in cached_part)) != tuple(sorted(expected)):
                raise ValueError("original inventory partition membership mismatch")
            for name, checksum, member_size, raw in cached_part:
                checkpoint()
                group, separator, leaf = name.partition("/")
                if (name in manifest_names or not isinstance(checksum, str) or not HEX.fullmatch(checksum)
                        or expected.get(name) != checksum or member_size > 16*1024*1024
                        or (name != "ack.json" and (group not in {"journal", "capture_dir"}
                        or not separator or not leaf or leaf.endswith((".", " "))
                        or any(ch in leaf for ch in "/\\:")))):
                    raise ValueError("invalid original inventory member")
                manifest_names.add(name)
                if name == "ack.json":
                    if raw is None:
                        raise ValueError("Original ACK missing from verified cache")
                    ack_digest = hashlib.sha256(raw).hexdigest()
                    if ack_digest not in ack_digests:
                        ack_digests.add(ack_digest)
                        yield f"ack.json:{ack_digest}", raw
                else:
                    previous = names.get(name)
                    if previous is not None and previous != checksum:
                        raise ValueError("archived original conflicts across manifests")
                    if previous is None:
                        names[name] = checksum
                        # The complete archive also retains non-receipt files.
                        # Project only the same JSON receipt domain as the live
                        # journal glob; all member bytes were verified above.
                        if group == "journal" and Path(leaf).match("*.json"):
                            if raw is None:
                                raise ValueError("Archived journal missing from verified cache")
                            yield name, raw


def verified_archive_partition_metadata(path, digest, expected):
    """Share existing verified archive metadata, not unverified original bytes."""
    if path.is_symlink() or not path.is_file():
        return None
    st = path.stat()
    key = (str(path.resolve()), digest, st.st_size, st.st_mtime_ns, st.st_ctime_ns)
    with _ORIGINAL_INVENTORY_CACHE_LOCK:
        cached = _ORIGINAL_INVENTORY_PART_CACHE.get(key)
    if cached is None or {name: checksum for name, checksum, _, _ in cached} != expected:
        return None
    return cached


def _archive_directory_signature(directory: Path):
    info = directory.stat()
    return info.st_mtime_ns, info.st_ctime_ns, info.st_size


def _verified_archived_originals(directory: Path, *, allow_cold=False, checkpoint=lambda: None):
    """Reuse a process-local verified position snapshot for unchanged archives.

    The content-addressed Mistral files are verified on a cold read. The
    position path retains only Journal/ACK bytes; Capture originals are still
    checked on cold reads but are not kept in memory. Directory metadata
    invalidates the snapshot when an immutable manifest/partition is added or
    removed. Owner cycles never perform a cold network read when configured to
    defer it; they use local active originals until the optional worker warms it.
    """
    global _ORIGINAL_INVENTORY_CACHE
    if directory is None:
        return
    expected = Path(os.path.abspath(directory))
    if not allow_cold and _ORIGINAL_INVENTORY_DEFER_CACHE_MISS:
        # No remote stat/resolve or lock held during remote IO in the Writer.
        # A previously byte-verified, immutable snapshot is local evidence.
        with _ORIGINAL_INVENTORY_CACHE_LOCK:
            cache = _ORIGINAL_INVENTORY_CACHE
        if cache is None or cache[0] != expected:
            raise OSError("verified original inventory cache is not warm")
        yield from cache[2]
        return
    directory = expected.resolve(strict=False)
    if directory != expected:
        with _ORIGINAL_INVENTORY_CACHE_LOCK:
            if _ORIGINAL_INVENTORY_CACHE is not None and _ORIGINAL_INVENTORY_CACHE[0] == expected:
                _ORIGINAL_INVENTORY_CACHE = None
        raise ValueError("original inventory archive redirected")
    if not directory.exists():
        raise OSError("original inventory archive unavailable")
    signature = _archive_directory_signature(directory)
    with _ORIGINAL_INVENTORY_CACHE_LOCK:
        cache = _ORIGINAL_INVENTORY_CACHE
    if cache is not None and cache[0] == directory and cache[1] == signature:
        yield from cache[2]
        return
    retained, retained_bytes = [], 0
    ack_basis = []
    # Verify away from the core-path lock. Only publish a whole verified
    # snapshot; no partial manifests, changed bytes or local retirement.
    try:
        for name, raw in _read_verified_archived_originals(directory, checkpoint=checkpoint):
            if name.startswith("ack.json:"):
                # Every archived original has already passed the manifest,
                # partition and member checks. Validate every ACK before
                # dropping a redundant subset from this *position cache*.
                # Retain exact original bytes, never synthesize an ACK or
                # change the on-disk archive. Incomparable and foreign-series
                # checkpoints stay distinct so the later series gate cannot
                # mistake them for an authenticated current-series union.
                a = json.loads(raw)
                if not isinstance(a, dict) or not isinstance(a.get("series_id"), str):
                    raise ValueError("foreign or ambiguous original ACK")
                series = a["series_id"]
                ids = _validated_ack_ids(a, series)
                if any(old_series == series and ids <= old_ids
                       for _, _, old_series, old_ids in ack_basis):
                    continue
                kept = []
                for old_name, old_raw, old_series, old_ids in ack_basis:
                    if old_series == series and old_ids <= ids:
                        retained_bytes -= len(old_raw) + 128
                    else:
                        kept.append((old_name, old_raw, old_series, old_ids))
                ack_basis = kept
                ack_basis.append((name, raw, series, ids))
            elif name.startswith("journal/"):
                retained.append((name, raw))
            else:
                continue
            # Bound the complete position snapshot, not redundant historical
            # ACK copies. The separate full partition cache keeps its bound.
            retained_bytes += len(raw) + 128
            if retained_bytes > MAX_ARCHIVE_POSITION_CACHE_BYTES:
                raise ArchivePositionCacheCapacityDeferred("verified original inventory position cache capacity exceeded")
        retained.extend((name, raw) for name, raw, _, _ in ack_basis)
        if _archive_directory_signature(directory) != signature:
            raise OSError("original inventory changed during verification")
    except (ValueError, MemoryError):
        # Do not advertise a complete old snapshot after a failed capacity or integrity check.
        with _ORIGINAL_INVENTORY_CACHE_LOCK:
            if _ORIGINAL_INVENTORY_CACHE is not None and _ORIGINAL_INVENTORY_CACHE[0] == directory:
                _ORIGINAL_INVENTORY_CACHE = None
        raise
    with _ORIGINAL_INVENTORY_CACHE_LOCK:
        _ORIGINAL_INVENTORY_CACHE = (directory, signature, tuple(retained), retained_bytes)
    yield from retained


def prepare_original_inventory_archive(directory: Path | None = None, *, checkpoint=lambda: None):
    """Warm the existing verified position snapshot from the optional worker."""
    directory = Path(directory or _ORIGINAL_INVENTORY_ARCHIVE)
    return tuple(_verified_archived_originals(directory, allow_cold=True, checkpoint=checkpoint))


def original_inventory_cache_usage():
    """Compact readback for the existing capacity warning; no archive IO."""
    with _ORIGINAL_INVENTORY_CACHE_LOCK:
        used = _ORIGINAL_INVENTORY_CACHE[3] if _ORIGINAL_INVENTORY_CACHE is not None else None
    return {"archive_position_cache_bytes": used,
            "archive_position_cache_limit_bytes": MAX_ARCHIVE_POSITION_CACHE_BYTES}


def _validated_ack_ids(a, series_id: str) -> set[str]:
    if not isinstance(a, dict):
        raise ValueError("foreign or ambiguous original ACK")
    row = a.get("acked")
    if (a.get("series_id") != series_id or a.get("revision") != REVISION
            or not isinstance(row, list) or any(not isinstance(x, str) or not HEX.fullmatch(x) for x in row)):
        raise ValueError("foreign or ambiguous original ACK")
    ids = set(row)
    if len(row) != len(ids):
        raise ValueError("foreign or ambiguous original ACK")
    return ids


def _ack_ids(ack_file: Path, series_id: str, archived=()) -> set[str]:
    ids: set[str] = set()
    if ack_file.exists():
        ids.update(_validated_ack_ids(_json(ack_file, 8_000_000), series_id))
    # Stream even the explicit historical/offline path. Do not retain parsed
    # copies of hundreds of historical ACK lists in a single working set.
    for name, raw in archived:
        if name.startswith("ack.json:"):
            ids.update(_validated_ack_ids(json.loads(raw), series_id))
    return ids


def _one(rows, phase):
    match = [r for r in rows if r["phase"] == phase]
    if len(match) > 1:
        raise ValueError("ambiguous Paper trade transition")
    return match[0] if match else None


def _policy_lineage_step(data, current, previous_at, event_at):
    """Fold an immutable strategic receipt, without resetting any trade state.

    Migration metadata is provenance from the authenticated position contract,
    not an independent authorization. The native signed packet remains the
    only production entry point. Rollback is a new forward-dated migration.
    """
    digest = data.get("exit_policy_sha256")
    migration = data.get("exit_policy_migration")
    if digest is None:
        if "exit_policy_migration" in data:
            raise ValueError("migration without policy fingerprint")
        return current
    if not HEX.fullmatch(str(digest)):
        raise ValueError("invalid protection policy fingerprint")
    if current in (None, digest):
        if "exit_policy_migration" in data:
            raise ValueError("unexpected or repeated policy migration")
        return digest
    keys = {"previous_exit_policy_sha256", "next_exit_policy_sha256",
            "effective_from_utc", "strategy_fingerprint_sha256"}
    legacy = {"owner_strategy_decision_sha256", "economic_evidence_sha256"}
    if (not isinstance(migration, dict) or set(migration) - legacy != keys
            or migration["previous_exit_policy_sha256"] != current
            or migration["next_exit_policy_sha256"] != digest
            or not HEX.fullmatch(str(migration["strategy_fingerprint_sha256"]))
            or not previous_at < clock(migration["effective_from_utc"]) <= event_at):
        raise ValueError("existing protection requires explicit strategy migration")
    return digest


def due_purchase_followups(inventory, eligible, now):
    """Prioritize actual fills with at least one due, not yet immutable horizon."""
    now = clock(now) if isinstance(now, str) else now
    due = set()
    by = inventory.get("by", {})
    for cid in eligible:
        # Priority is optional. A missing/malformed candidate detail is not
        # an authorization: leave that candidate in ordinary rotation where
        # the existing locked exact original planner validates every effect.
        try:
            rows = by.get(cid, ())
            fills = [r for r in rows if r["phase"] == "PAPER_FILL" and r["result"] == "PAPER_FILLED"]
            if len(fills) != 1:
                continue
            entry = clock(fills[0]["known_at_utc"])
            minute = entry.replace(second=0, microsecond=0)
            if minute < entry:
                minute += timedelta(minutes=1)
            finals = {r["phase"] for r in rows if r["result"] in ("MATURE_COMPLETE", "CENSORED")}
            if any(f"FOLLOWUP_{hrs}H" not in finals and now >= minute + timedelta(hours=hrs)
                   for hrs in (6, 24, 72)):
                due.add(cid)
        except Exception:
            continue
    return due


def _horizon_base(stamp):
    minute = stamp.replace(second=0, microsecond=0)
    return minute if minute == stamp else minute + timedelta(minutes=1)


def preserve_economic_6h_sample(rows, now):
    """Bounded, deterministic no-buy followup selection, no new IO.
    
    Sample original, complete P4 observations prospectively by immutable
    identity; prioritize economic near-misses without losing a control sample.
    Never change immutable finalized outcomes or delay any actual trade.
    """
    try:
        p4=next(r for r in rows if r["phase"]=="P4_VALIDATION")
        if (p4["result"] not in ("REJECT","WAIT") or
                p4["data"].get("rule_based_primary") is not True or
                all(any(r["phase"]==f"FOLLOWUP_{h}H" and r["result"] in ("MATURE_COMPLETE","CENSORED") for r in rows) for h in (6,24,72))):
            return False
        origin=_horizon_base(clock(p4["event_time_utc"]))
        if not origin<=now<origin+timedelta(hours=73):
            return False
        data=p4["data"]
        eco=data.get("market_phase_evidence",{})
        witness=eco.get("comparison_input") or {}
        if witness.get("status")!="CAPTURED" or witness.get("entry_evidence",{}).get("status")!="COMPLETE":
            return False
        # Do not reserve scarce capture for a hypothetical trade that cannot
        # be replayed from its original executable quote and structural stop.
        ask=float(witness["fresh_ticker"]["ask"])
        stop=float(eco.get("structural_stop_eur") or witness["entry_evidence"]["frames"]["15"]["recent_8bar_low_eur"])
        if not (0<stop<ask and .5-1e-8<=100*(1-stop/ask)<=5+1e-8):
            return False
        score=float(eco.get("combined_score",0) or 0)
        gross=float(eco.get("gross_scenario_pct",0) or 0)
        # REJECT/WAIT have no execution cost field. Reconstruct the
        # original all-in scenario from the witnessed quote, not zero.
        spread=witness.get("fresh_ticker",{}).get("spread_pct")
        costs=2*(FEE+SLIPPAGE)*100+float(spread) if spread is not None else float(data.get("total_cost_pct") or 0)
        relevant=math.isfinite(score) and math.isfinite(gross) and math.isfinite(costs) and score>0 and gross>costs>0
        # Preserve all plausible opportunities and a deterministic quarter of
        # complete controls for all three horizons; pair captures are shared.
        digest=hashlib.sha256(p4["candidate_id"].encode()).digest()[0]
        return relevant or digest < (128 if not any(r["phase"]=="FOLLOWUP_6H" and r["result"] in ("MATURE_COMPLETE","CENSORED") for r in rows) else 64)
    except (StopIteration,ValueError,TypeError,KeyError,AttributeError,OverflowError):
        return False


def _expired_pre_model_research(rows, now):
    """Prove an expired optional scanner original without any trade or live watch.

    No model reservation, response, WAIT, reentry or trade may be inferred away.
    The caller separately verifies the existing reservation inventory.
    """
    try:
        by_key = {(r["phase"], r["event_key"]): r for r in rows}
        origin = by_key.get(("SCANNER_CAPTURE", "FIRST"))
        admitted = by_key.get(("FULL_REVIEW_ELIGIBILITY", "FIRST"))
        source = by_key.get(("SOURCE_INPUT", "FRESHRECHECK"))
        review = by_key.get(("FULL_REVIEW_ELIGIBILITY", "FRESHRECHECK"))
        request = by_key.get(("MODEL_REQUEST", "FRESHRECHECK"))
        decision = by_key.get(("P4_VALIDATION", "FRESHRECHECK"))
        if (len(by_key) != len(rows) or not origin or not admitted
                or origin["result"] != "SEEN"
                or origin["data"].get("candidate_origin") != "SCANNER"
                or origin["data"].get("source_status") != "ORIGINAL_SELECTED_FOR_PRE_MODEL_REVIEW_ONLY"
                or admitted["result"] not in {"PASS", "UNKNOWN"}
                or now-clock(origin["event_time_utc"]) <= timedelta(minutes=10)):
            return None
        allowed = {("SCANNER_CAPTURE", "FIRST"), ("FULL_REVIEW_ELIGIBILITY", "FIRST"),
                   ("SOURCE_INPUT", "FRESHRECHECK"), ("FULL_REVIEW_ELIGIBILITY", "FRESHRECHECK"),
                   ("MODEL_REQUEST", "FRESHRECHECK")}
        if decision is not None:
            if (decision["result"] not in {"REJECT", "UNKNOWN"}
                    or decision["data"].get("p4_decision") != decision["result"]
                    or decision["data"].get("rule_based_primary") is not True
                    or decision["data"].get("model_http_requests") != 0
                    or now < _horizon_base(clock(origin["event_time_utc"])) + timedelta(hours=6)):
                return None
            allowed.add(("P4_VALIDATION", "FRESHRECHECK"))
        for hrs in (6, 24, 72):
            key = (f"FOLLOWUP_{hrs}H", f"NOBUY{hrs}H")
            previous = by_key.get(key)
            if previous is not None:
                data = previous["data"]
                censored = (previous["result"] == "CENSORED"
                            and data.get("followup_source") == "OWNER_OPTIONAL_RESEARCH_REDUCED"
                            and data.get("path_contiguous_1m_verified") is False
                            and (str(data.get("censor_reason", "")).startswith("CENSORED_EXPIRED_PRE_MODEL_")
                                 if decision is None else data.get("censor_reason") == "CENSORED_OPTIONAL_RESEARCH_BUDGET"))
                mature_nobuy = (decision is not None and previous["result"] == "MATURE_COMPLETE"
                                and data.get("source_status") == "NO_BUY_OPPORTUNITY_LABEL_NOT_EXECUTABLE_TRADED_PNL"
                                and data.get("path_contiguous_1m_verified") is True)
                if (not (censored or mature_nobuy)
                        or data.get("position_net_pnl_eur") is not None
                        or data.get("position_net_return_pct") is not None
                        or clock(previous["known_at_utc"]) < _horizon_base(clock(origin["event_time_utc"])) + timedelta(hours=hrs)):
                    return None
                allowed.add(key)
        if not set(by_key) <= allowed:
            return None
        chain = [origin, admitted]
        if source is not None:
            if source["result"] not in {"PASS", "UNKNOWN"}:
                return None
            chain.append(source)
        if review is not None:
            if (source is None or review["result"] not in {"PASS", "SKIP", "UNKNOWN"}
                    or review["data"].get("review_family") != "FIRST_SCANNER_EARLY_REVIEW"
                    or review["data"].get("candidate_origin") != "SCANNER"):
                return None
            chain.append(review)
        if request is not None:
            if (source is None or review is None or review["result"] != "PASS"
                    or request["result"] != "SKIP"
                    or request["data"].get("source_status") != "FREE_RULE_V3_P4_NO_MODEL"
                    or request["data"].get("model_http_attempts_reserved") != 0):
                return None
            chain.append(request)
        if decision is not None:
            if request is None or source["result"] != "PASS":
                return None
            chain.append(decision)
        stamps = [clock(r["known_at_utc"]) for r in chain]
        if stamps != sorted(stamps) or not all(
                _same_position(origin, r) and clock(r["known_at_utc"]) <= now
                and r == make_receipt(**{k: r[k] for k in (
                    "series_id", "revision", "candidate_id", "pair", "event_time_utc",
                    "known_at_utc", "phase", "event_key", "result", "data")}) for r in rows):
            return None
        if decision is not None and preserve_economic_6h_sample(rows,now):
            return None  # existing native tick can collect the six-hour original
        reason = ("CENSORED_OPTIONAL_RESEARCH_BUDGET" if decision is not None
                  else "CENSORED_EXPIRED_PRE_MODEL_SOURCE_UNKNOWN" if source and source["result"] == "UNKNOWN"
                  else "CENSORED_EXPIRED_PRE_MODEL_REVIEW_SKIPPED" if review and review["result"] == "SKIP"
                  else "CENSORED_EXPIRED_PRE_MODEL_NO_P4")
        return origin, reason
    except (ValueError, KeyError, TypeError, OverflowError):
        return None


def _expired_pre_model_research_candidates(inventory, series_id, model_reservations, now):
    plans = {
        cid: plan for cid in inventory["research_pending"]
        if (plan := _expired_pre_model_research(inventory["by"][cid], now)) is not None
    }
    if not plans:
        return plans
    if not model_reservations.is_dir() or model_reservations.is_symlink():
        raise ValueError("isolated model reservation directory required")
    for path in model_reservations.glob("*.reserved.json"):
        if path.is_symlink():
            raise ValueError("model reservation provenance conflict")
        item = _json(path, 4096)
        if item.get("series_id") == series_id:
            if (item.get("kind") != "V3_PAPER_MODEL_HTTP_RESERVED_BEFORE_NETWORK_V1"
                    or item.get("no_automatic_retry") is not True
                    or not isinstance(item.get("candidate_id"), str)):
                raise ValueError("model reservation provenance conflict")
            plans.pop(item["candidate_id"], None)
    return plans


def active_followup_candidates(inventory, series_id, model_reservations, now):
    """Keep live WAIT/P1, fills and ambiguous histories on their original path.

    Proven optional pre-model and free-rule non-buy research is finalized in
    the same locked sweep, not merely excluded from the backlog.
    """
    pending = set(inventory["research_pending"])
    now = clock(now) if isinstance(now, str) else now
    historical = _expired_pre_model_research_candidates(inventory, series_id, model_reservations, now)
    dormant_optional = set()
    for cid in pending - historical.keys():
        rows = inventory["by"][cid]
        try:
            decisions = [r for r in rows if r["phase"] == "P4_VALIDATION"]
            origins = [r for r in rows if r["phase"] in ORIGINS and r["result"] == "SEEN"]
            if (len(decisions) == len(origins) == 1
                    and not any(r["phase"] in TRADE_PHASES | {"FRESH_SECOND_LEG"} for r in rows)
                    and _same_position(origins[0], decisions[0])):
                watches = [r for r in rows if r["phase"] == "WAIT_WATCH"]
                expiry = [r for r in rows if r["phase"] == "WAIT_EXPIRY"]
                no_buy_final = decisions[0]["result"] in ("REJECT", "UNKNOWN") and not watches
                wait_final = (decisions[0]["result"] == "WAIT" and len(watches) == len(expiry) == 1
                              and expiry[0]["result"] in ("CLOSED", "UNKNOWN")
                              and all(_same_position(origins[0], r) for r in watches + expiry))
                if not (no_buy_final or wait_final):
                    continue
                origin_at = clock(origins[0]["event_time_utc"])
                base = _horizon_base(origin_at)
                finals = {r["phase"] for r in rows if r["result"] in ("MATURE_COMPLETE", "CENSORED")}
                # A genuine EXTENDED P1 source may still have the existing
                # later-review window, even after an original WAIT expired.
                from paper_evaluator.v3_extended_reentry_review_v1 import MAX_ORIGINAL_TO_LATER_REVIEW_SECONDS
                live_window = (MAX_ORIGINAL_TO_LATER_REVIEW_SECONDS
                               if any(r["phase"] == "MODEL_RESPONSE" and r["result"] == "PASS"
                                      and r["data"].get("raw_setup_lane") == "EXTENDED" for r in rows)
                               else 3600)
                sampled=preserve_economic_6h_sample(rows,now)
                horizon_due=any(f"FOLLOWUP_{hrs}H" not in finals and now >= base+timedelta(hours=hrs)
                                for hrs in (6,24,72))
                # Sample retention is not a request to run every candidate
                # every cycle. The existing per-pair capture sweep tracks
                # samples independently; only mature decisions need assembly.
                # This leaves the finite live WAIT/P1 review untouched.
                if (not horizon_due and (now-origin_at > timedelta(seconds=live_window)
                        or (sampled and no_buy_final and live_window==3600))):
                    dormant_optional.add(cid)
        except (ValueError, KeyError, TypeError, OverflowError):
            pass  # uncertain cases stay on the existing validation path
    return pending - historical.keys() - dormant_optional


def research_horizon_backlog(inventory, now, optional_plans=None):
    """Count actual horizons, including dormant and ambiguous originals."""
    now = clock(now) if isinstance(now, str) else now
    fields = ("overdue", "not_due", "final", "unknown")
    totals = dict.fromkeys(fields, 0)
    states = {}
    for cid, rows in inventory["by"].items():
        origins = [r for r in rows if r["phase"] in ORIGINS and r["result"] == "SEEN"]
        fills = [r for r in rows if r["phase"] == "PAPER_FILL" and r["result"] == "PAPER_FILLED"]
        if not origins and not fills:
            continue
        p4 = [r for r in rows if r["phase"] == "P4_VALIDATION"]
        final_phases = {r["phase"] for r in rows if r["phase"] in FINAL_HORIZONS
                        and r["result"] in ("MATURE_COMPLETE", "CENSORED")}
        if fills:
            state = "ACTUAL_FILL"
        elif len(p4) == 1:
            state = "P4_" + p4[0]["result"]
        elif p4:
            state = "AMBIGUOUS_P4"
        elif final_phases == FINAL_HORIZONS:
            state = "NO_P4_RESEARCH_FINAL"
        elif optional_plans is None:
            state = "NO_P4_UNCLASSIFIED"
        elif cid in optional_plans:
            state = "NO_P4_EXPIRED_OPTIONAL"
        else:
            state = "NO_P4_RECONCILIATION_OR_NOT_YET_EXPIRED"
        counts = states.setdefault(state, dict.fromkeys(fields, 0))
        try:
            base = _horizon_base(clock(fills[0]["known_at_utc"] if fills else origins[0]["event_time_utc"]))
            if len(origins) != 1 or len(fills) > 1 or len(p4) > 1:
                raise ValueError("ambiguous horizon origin")
        except (ValueError, KeyError, TypeError, IndexError, OverflowError):
            counts["unknown"] += 3
            totals["unknown"] += 3
            continue
        for hrs in (6, 24, 72):
            finals = [r for r in rows if r["phase"] == f"FOLLOWUP_{hrs}H"
                      and r["result"] in ("MATURE_COMPLETE", "CENSORED")]
            field = ("unknown" if len(finals) > 1 else "final" if finals
                     else "overdue" if now >= base+timedelta(hours=hrs) else "not_due")
            counts[field] += 1
            totals[field] += 1
    return {**totals, "sampled_at_utc": now.isoformat(),
            "pre_model_classification_verified": optional_plans is not None, "by_state": states}


def _finalize_expired_pre_model_research(*, inventory, series_id, journal, model_reservations,
                                          clock_now, deadline, monotonic):
    """Use existing CENSORED receipts and one existing ACK batch, no public IO.

    The caller is already inside the authenticated native journal lock and
    has completed actual positions. Stop optional writes on pressure/error;
    no synthetic decision, price, P4, or trade is ever stored.
    """
    now = clock(clock_now())
    plans = None
    created = 0
    status = "DEFERRED_PROTECTION_OR_ACK"
    try:
        if (inventory["original_history_available"] and not inventory["conflicts"]
                and not inventory["acked_without_local"] and not inventory["pending_trade_event_ids"]):
            plans = _expired_pre_model_research_candidates(inventory, series_id, model_reservations, now)
            # All writes must fit the normal 30-receipt ACK batch; never delay
            # an already-pending trade or create an optional Cloud backlog.
            capacity = max(0, 30-len(inventory["pending_event_ids"]))
            due = []
            for cid, (origin, reason) in plans.items():
                rows = inventory["by"][cid]
                # Prior original provenance must already be durably acknowledged.
                if any(event_id(r) not in inventory["acked"] for r in rows):
                    continue
                finals = {r["phase"] for r in rows if r["result"] in ("MATURE_COMPLETE", "CENSORED")}
                base = _horizon_base(clock(origin["event_time_utc"]))
                for hrs in (6, 24, 72):
                    when = base + timedelta(hours=hrs)
                    if when <= now and f"FOLLOWUP_{hrs}H" not in finals:
                        due.append((when, cid, hrs, origin, reason))
            status = "COMPLETE_DUE_BATCH" if not due else "DEFERRED_CAPACITY_OR_TIME"
            # A bounded finalization batch can make an entire old candidate
            # eligible for retirement even under active-journal pressure.
            for _, cid, hrs, origin, reason in sorted(due)[:capacity]:
                if monotonic() >= deadline:
                    break
                phase = f"FOLLOWUP_{hrs}H"
                receipt = make_receipt(series_id=series_id, revision=REVISION,
                    candidate_id=cid, pair=origin["pair"], event_time_utc=origin["event_time_utc"],
                    known_at_utc=clock_now(), phase=phase, result="CENSORED",
                    event_key=f"NOBUY{hrs}H", data={
                        "followup_source":"OWNER_OPTIONAL_RESEARCH_REDUCED",
                        "path_contiguous_1m_verified":False,
                        "position_net_pnl_eur":None, "position_net_return_pct":None,
                        "censor_reason":reason})
                written, _ = store_receipt_explicitly(journal, receipt)
                if written == "IMMUTABLE_NEW_RECEIPT":
                    created += 1
                    inventory["by"][cid].append(receipt)
                    inventory["pending_event_ids"].add(event_id(receipt))
                    if len({r["phase"] for r in inventory["by"][cid]
                            if r["phase"] in FINAL_HORIZONS and r["result"] in ("MATURE_COMPLETE", "CENSORED")}) == 3:
                        inventory["research_pending"].discard(cid)
            if created == len(due):
                status = "COMPLETE_DUE_BATCH"
    except Exception as exc:
        # Optional receipt I/O or reservation errors cannot undo protection.
        # The normal ACK/fresh inventory will reconcile any partial writes.
        status = "DEFERRED_" + type(exc).__name__.upper()
    return {"status": status, "new_local_final_horizons": created,
            "research_pending_candidates": len(inventory["research_pending"]),
            "horizons": research_horizon_backlog(inventory, now, plans)}


def _inventory_checkpoint():
    pass


def position_inventory(journal: Path, series_id: str, ack_file: Path, *, checkpoint=_inventory_checkpoint, _local_index_observer=None) -> dict:
    """Extend the AP2 inventory: a complete journal fold, not a follow-up list.

    Invalid trade lineage is quarantined per candidate; no such candidate can
    be reopened or treated as a confirmed zero. A corrupt journal/ACK fails
    closed globally. Caller holds the original owner lock for execution.
    """
    global _POSITION_FOLD_MEMO
    if not journal.is_dir() or journal.is_symlink():
        raise ValueError("isolated original journal required")
    original_history_available = True
    try:
        archived = list(_verified_archived_originals(_ORIGINAL_INVENTORY_ARCHIVE)) if _ORIGINAL_INVENTORY_ARCHIVE else []
    except (OSError, MemoryError):
        # Open positions and their transitions remain local. Historical accounting
        # is explicitly incomplete until the existing Mistral path returns.
        archived = []
        original_history_available = False
    acked = _ack_ids(ack_file, series_id, archived)
    by = defaultdict(list)
    ids = set()
    seen, pending = set(), set()
    completed = defaultdict(set)
    originals = {name.split("/", 1)[1]: raw for name, raw in archived if name.startswith("journal/")}
    scope = (journal.resolve(), series_id, ack_file.resolve())
    # Existing optional archive/restore workers supply a checkpoint. Those
    # explicit historical validations read all originals and cannot evict
    # the live index or its exact fold, or block the trading owner on a lock.
    live_memo = checkpoint is _inventory_checkpoint
    memo = _POSITION_FOLD_MEMO if live_memo else None
    historical = set()
    if memo is not None and memo[0] == scope and original_history_available and memo[4]:
        previous_originals, previous_validated, previous_acked, _, previous_result = memo[1:]
        state = previous_result[1]
        # Only previously validated, positively ACKed and fully closed
        # research candidates can omit redundant exact reads. Trade phases,
        # pending research/WAIT, open/conflicted positions and archive
        # overlaps always remain on the fresh-byte path.
        active = state["research_pending"] | set(state["positions"]) | set(state["conflicts"])
        historical = {name for name, (eid, cid, _, phase) in previous_validated.items()
                      if cid in previous_result[2] and cid not in active and phase not in TRADE_PHASES and eid in previous_acked and eid in acked and name not in originals}
    def refresh(name, identity):
        return name not in historical or identity[0] != series_id or identity[2] in TRADE_PHASES
    entries = journal_original_index(journal, refresh=refresh, checkpoint=checkpoint,
                                     audit_history=live_memo, retain_index=live_memo)
    if _local_index_observer is not None:
        _local_index_observer(entries)
    # Archive pressure must not prevent a complete original fold. The
    # existing historical, per-receipt and integrity bounds still apply.
    for name, (_, raw, identity) in entries.items():
        previous = originals.get(name)
        if previous is not None and previous != raw:
            raise ValueError("active and archived original journal bytes differ")
        if name in historical and previous_originals.get(name) != raw:
            raise ValueError("verified immutable historical journal receipt changed")
        originals[name] = raw
    if len(originals) > 1_000_000:
        raise ValueError("verified historical journal capacity exceeded")
    # Full byte comparison on the current critical path, verified history
    # reuse with file identity/change detection and rotating original audits.
    if memo is not None and memo[0] == scope:
        previous_originals, previous_validated, previous_acked, previous_history, previous_result = memo[1:]
        if (originals == previous_originals and acked == previous_acked
                and original_history_available == previous_history):
            checkpoint()
            try:
                # Decode the already verified collection in one C-level JSON
                # operation instead of deepcopying thousands of Python dicts.
                compact_by, remaining, _ = previous_result
                result = copy.deepcopy(remaining)
                result["by"] = defaultdict(list, json.loads(compact_by))
                for cid, position in result["positions"].items():
                    for field, phase in (("fill", "PAPER_FILL"), ("stage2", "PAPER_STAGE2"), ("partial", "PAPER_PARTIAL_EXIT")):
                        if position[field] is not None:
                            position[field] = _one(result["by"][cid], phase)
                return result
            except MemoryError:
                pass  # Recompute normally if the memo cannot be copied.
        # On an append/ACK change, deserialize the previous verified rows in
        # one pass. Only changed original bytes require individual parsing.
        try:
            previous_rows = json.loads(previous_result[0])
        except MemoryError:
            previous_originals, previous_validated, previous_rows = {}, {}, {}
    else:
        previous_originals, previous_validated, previous_rows = {}, {}, {}
    validated = {}
    # Existing memory budget is only an optional cache admission, never an
    # inventory/trading ceiling. Keep a single generation, not all history.
    memo_allowed = live_memo and sum(len(raw) * 4 + 512 for raw in originals.values()) <= MAX_ARCHIVE_POSITION_CACHE_BYTES
    for filename, raw in sorted(originals.items()):
        checkpoint()
        path_stem = Path(filename).stem
        if len(raw) > MAX_RECEIPT_BYTES:
            raise ValueError("receipt too large")
        reused = filename in previous_validated and previous_originals.get(filename) == raw
        if reused:
            eid, prior_cid, prior_index, _ = previous_validated[filename]
            row = previous_rows[prior_cid][prior_index]
        else:
            row = json.loads(raw)
            if row.get("series_id") != series_id:
                continue
            eid = event_id(row)
        if eid in ids or (not reused and (row.get("kind") != KIND or row.get("revision") != REVISION
                or row.get("orders") is not False or row.get("real_money_actions") is not False
                or path_stem != eid or ("event_id" in row and row["event_id"] != eid) or eid in ids
                or not isinstance(row.get("candidate_id"), str) or not isinstance(row.get("pair"), str)
                or not row["pair"].endswith("/EUR") or clock(row["known_at_utc"]) < clock(row["event_time_utc"]))):
            raise ValueError("journal identity/integrity conflict")
        ids.add(eid)
        cid, phase = row["candidate_id"], row["phase"]
        if memo_allowed:
            validated[filename] = (eid, cid, len(by[cid]), phase)
        by[cid].append(row)
        if phase == "SCANNER_CAPTURE":
            seen.add(cid)
            if row["event_key"] == "FIRST" and row["result"] == "SEEN":
                pending.add(cid)
        if phase in FINAL_HORIZONS and row["result"] in ("MATURE_COMPLETE", "CENSORED"):
            completed[cid].add(phase)
    research = {cid for cid in pending if len(completed[cid]) < 3}
    positions, conflicts, closed, accounting = {}, {}, set(), {}
    for cid, rows in by.items():
        checkpoint()
        if not any(r["phase"] in TRADE_PHASES for r in rows):
            continue
        try:
            fill = _one(rows, "PAPER_FILL")
            stage2 = _one(rows, "PAPER_STAGE2")
            partial = _one(rows, "PAPER_PARTIAL_EXIT")
            exit_row = _one(rows, "PAPER_EXIT")
            if fill is None or fill["result"] != "PAPER_FILLED":
                raise ValueError("trade without unique original fill")
            d = fill["data"]
            ask = _number(d["paper_entry_ask_eur"])
            qty = _number(d["paper_entry_qty"])
            fee = _number(d["paper_entry_fee_eur"], zero=True)
            stop = _number(d["validated_stop_eur"])
            trigger = _number(d["validated_stage2_eur"])
            ttl = d["stage2_ttl_minutes"]
            original_cost = _number(d["total_cost_pct"])
            p4_rows=[r for r in rows if r["phase"]=="P4_VALIDATION" and r["event_key"]==fill["event_key"] and r["result"]=="BUY_SCOUT"]
            p4_data=p4_rows[0]["data"] if len(p4_rows)==1 and _same_position(fill,p4_rows[0]) and clock(p4_rows[0]["known_at_utc"])<=clock(fill["known_at_utc"]) else None
            if (not stop < ask < trigger or type(ttl) is not int or not 1 <= ttl <= 60
                    or not valid_scout_size(d,p4_data)
                    or original_cost < 1.2 or d.get("paper_stage2_triggered") is True
                    or d.get("source_status") != "ASSUMED_VIRTUAL_PAPER_ASK_NOT_REAL_EXCHANGE_FILL"):
                raise ValueError("unsupported original scout/Stage2 contract")
            at = clock(fill["known_at_utc"])
            expiry = at + timedelta(minutes=ttl)
            cost = qty * ask + fee
            initial_stop = stop
            trade_ids = [event_id(fill)]
            bases = {event_id(fill): (qty, cost, at)}
            if stage2 is not None:
                s = stage2["data"]
                sq = _number(s["paper_stage2_qty"])
                sp = _number(s["paper_stage2_fill_eur"])
                sf = _number(s["paper_stage2_fee_eur"], zero=True)
                adaptive=adaptive_position({"fill":fill})
                stage_notional=sq*sp
                size_ok=(_same(stage_notional,STAGE2_EUR) and _same(sf,STAGE2_EUR*FEE)) if adaptive is None else (
                    (40-1e-8<=stage_notional<=240-adaptive["scout_eur"]+1e-8 if adaptive["kind"]=="R7_COMPARATIVE_PAPER_ALLOCATION_V2" else 0<stage_notional<=STAGE2_EUR+1e-8) and sq>=adaptive["ordermin"]
                    and stage_notional>=adaptive["costmin"] and _same(sf,stage_notional*FEE)
                    and isinstance(s.get("market_phase_evidence",{}).get("adaptive_stage2"),dict)
                    and _same(s["market_phase_evidence"]["adaptive_stage2"].get("notional_eur",-1),stage_notional)
                    and stage_notional*(1+FEE-stop/sp*(1-SLIPPAGE)*(1-FEE))<=adaptive["reference_risk_eur"]+1e-8
                    and s.get("bid_eur",0)>=trigger and s.get("bid_eur",0)>ask
                    and s.get("spread_pct",1) <= .35)
                if (stage2["result"] != "PAPER_FILLED" or stage2["event_key"] != "STAGE2"
                        or not _same_position(fill, stage2) or not at < clock(stage2["known_at_utc"]) < expiry
                        or s.get("paper_stage2_triggered") is not True
                        or not size_ok):
                    raise ValueError("invalid Stage2 receipt lineage")
                next_qty = qty + sq
                next_cost = cost + sq * sp + sf
                if (not _same(_number(s["position_remaining_qty"]), next_qty)
                        or not _same(_number(s["position_cost_eur"]), next_cost)
                        or not _same(_number(s["validated_stop_eur"]), stop)
                        or not _same(_number(s["validated_stage2_eur"]), trigger)):
                    raise ValueError("Stage2 quantity, cost or protection conflict")
                qty, cost = next_qty, next_cost
                trade_ids.append(event_id(stage2))
                bases[event_id(stage2)] = (qty, cost, clock(stage2["known_at_utc"]))
            buy_cost = cost
            realized, cash_back = 0.0, 0.0
            last = clock(stage2["known_at_utc"]) if stage2 else at
            if partial is not None:
                e = partial["data"]
                sold = _number(e["position_exit_qty"])
                remaining = _number(e["position_remaining_qty"])
                px = _number(e["paper_exit_bid_eur"])
                fee_out = _number(e["paper_exit_fee_eur"], zero=True)
                allocated = cost * sold / qty
                if (partial["result"] != "PARTIALLY_CLOSED" or partial["event_key"] != "PARTIAL"
                        or not _same_position(fill, partial) or clock(partial["known_at_utc"]) < last
                        or not 0 < sold < qty or not _same(remaining, qty - sold)
                        or not _same(_number(e["position_cost_eur"]), cost)
                        or not _same(_number(e["position_released_cost_eur"]), allocated)
                        or not _same(_number(e["position_remaining_cost_eur"]), cost - allocated)
                        or not _same(fee_out, sold * px * FEE)
                        or not _same(float(e["position_net_pnl_eur"]), sold * px - fee_out - allocated)
                        or float(e["position_net_pnl_eur"]) <= 0):
                    raise ValueError("unreconciled partial exit receipt")
                realized = sold * px - fee_out - allocated
                cash_back = sold * px - fee_out
                qty, cost = remaining, cost - allocated
                last = clock(partial["known_at_utc"])
                trade_ids.append(event_id(partial))
                bases[event_id(partial)] = (qty, cost, last)
            # Protection amendments are immutable, ordered and bound to the exact
            # trade basis. Never re-arm Stage2 after a gain-protection decision.
            updates = sorted((r for r in rows if r["phase"]=="PAPER_STOP_UPDATE"),
                             key=lambda r:r["data"]["protection_sequence"])
            previous_time = at
            for seq,u in enumerate(updates,1):
                d = u["data"]; t = clock(u["known_at_utc"])
                basis = d["protection_basis_id"]
                bqty, bcost, bat = bases[basis]
                newest = max((k for k,v in bases.items() if v[2]<=t), key=lambda k:(bases[k][2], list(bases).index(k)))
                new_stop = _number(d["validated_stop_eur"])
                digest = d["exit_policy_sha256"]
                if (u["result"]!="PASS" or u["event_key"]!=f"STOP_{seq:06d}" or d["protection_sequence"]!=seq
                        or not _same_position(fill,u) or t<=previous_time or basis!=newest or t<bat
                        or (stage2 is not None and t<clock(stage2["known_at_utc"]))
                        or not HEX.fullmatch(str(digest))
                        or not _same(_number(d["previous_stop_eur"]),stop)
                        or not stop<new_stop<_number(d["bid_eur"])
                        or not _same(_number(d["position_remaining_qty"]),bqty)
                        or not _same(_number(d["position_cost_eur"]),bcost)
                        or (new_stop*bqty*(1-SLIPPAGE)*(1-FEE)<bcost-1e-8
                            and not _witnessed_structural_stop(d, new_stop))):
                    raise ValueError("unreconciled persistent protection chain")
                stop, previous_time = new_stop,t
                trade_ids.append(event_id(u))
            if partial is not None and "exit_policy_sha256" in partial["data"]:
                if partial["data"].get("protection_basis_id")!=event_id(stage2 or fill):
                    raise ValueError("partial exit policy/basis conflict")
            # Policy transitions follow actual receipt chronology, not the
            # accounting fold order (partial quantity is folded before stops).
            # All original amount/basis/sequence/strict stop checks above stay.
            policy_hash = None
            policy_at = at
            policy_events = [*updates, *([stage2] if stage2 else []),
                             *([partial] if partial else []), *([exit_row] if exit_row else [])]
            for event in sorted(policy_events, key=lambda row: clock(row["known_at_utc"])):
                event_at = clock(event["known_at_utc"])
                if event["phase"]=="PAPER_STAGE2" and "exit_policy_migration" in event["data"]:
                    raise ValueError("Stage2 cannot migrate exit policy")
                policy_hash = _policy_lineage_step(event["data"], policy_hash, policy_at, event_at)
                policy_at = event_at
            last=max(last,previous_time)
            if exit_row is not None:
                e = exit_row["data"]
                if "exit_policy_sha256" in e and (not HEX.fullmatch(str(e["exit_policy_sha256"]))
                        or e.get("protection_basis_id")!=event_id(partial or stage2 or fill)):
                    raise ValueError("terminal exit policy/basis conflict")
                if (exit_row["result"] != "CLOSED" or exit_row["event_key"] != "TERMINAL" or not _same_position(fill, exit_row)
                        or clock(exit_row["known_at_utc"]) < last
                        or (updates and not _same(_number(e["validated_stop_eur"]),stop))
                        or not _same(_number(e["position_exit_qty"]), qty)
                        or e.get("position_remaining_qty") != 0
                        or not _same(_number(e["position_cost_eur"]), cost)
                        or not _same(_number(e["paper_exit_fee_eur"], zero=True), qty * _number(e["paper_exit_bid_eur"]) * FEE)
                        or not _same(float(e["position_net_pnl_eur"]), qty * _number(e["paper_exit_bid_eur"]) * (1-FEE) - cost)):

                    raise ValueError("unreconciled terminal receipt")
                trade_ids.append(event_id(exit_row))
                realized += float(e["position_net_pnl_eur"])
                cash_back += qty * _number(e["paper_exit_bid_eur"]) - _number(e["paper_exit_fee_eur"], zero=True)
                closed.add(cid)
                accounting[cid] = {"pair": fill["pair"], "buy_cost_eur": buy_cost, "remaining_cost_eur": 0.0,
                                   "remaining_qty": 0.0, "realized_net_pnl_eur": realized, "cash_released_eur": cash_back,
                                   "trade_cloud_acked": all(eid in acked for eid in trade_ids),
                                   "position_status": "CLOSED", "original_entry_qty": _number(fill["data"]["paper_entry_qty"]),
                                   "initial_stop_eur": initial_stop, "current_stop_eur": stop,
                                   "stage2_expires_at_utc": expiry.isoformat(), "stage2_filled": stage2 is not None,
                                   "partial_filled": partial is not None, "protection_sequence": len(updates),
                                   "exit_policy_sha256": e.get("exit_policy_sha256",policy_hash),
                                   "last_transition_at_utc": exit_row["known_at_utc"], "entry_revision": fill["revision"]}
                continue
            accounting[cid] = {"pair": fill["pair"], "buy_cost_eur": buy_cost, "remaining_cost_eur": cost,
                               "remaining_qty": qty, "realized_net_pnl_eur": realized, "cash_released_eur": cash_back,
                               "trade_cloud_acked": all(eid in acked for eid in trade_ids),
                               "position_status": "OPEN", "original_entry_qty": _number(fill["data"]["paper_entry_qty"]),
                               "initial_stop_eur": initial_stop, "current_stop_eur": stop,
                               "stage2_expires_at_utc": expiry.isoformat(), "stage2_filled": stage2 is not None,
                               "partial_filled": partial is not None, "protection_sequence": len(updates),
                               "exit_policy_sha256": policy_hash, "last_transition_at_utc": last.isoformat(),
                               "entry_revision": fill["revision"]}
            positions[cid] = {"fill": fill, "stage2": stage2, "partial": partial, "qty": qty, "cost": cost,
                              "buy_cost": buy_cost, "realized": realized, "cash_back": cash_back,
                              "stop": stop, "initial_stop": initial_stop, "protection_sequence": len(updates),
                              "protection_policy_sha256": policy_hash, "last_transition_at": last,
                              "basis_id": event_id(partial or stage2 or fill),
                              "trigger": trigger, "expires_at": expiry,
                              "original_cost_pct": original_cost, "trade_ids": trade_ids,
                              "pending_trade_ack": [eid for eid in trade_ids if eid not in acked]}
            if len(completed[cid]) < 3:
                research.add(cid)
        except (ValueError, KeyError, TypeError, OverflowError) as exc:
            # Never include raw payload or credential-bearing exceptions.
            conflicts[cid] = type(exc).__name__
    result = {"positions": positions, "conflicts": conflicts, "closed": closed, "accounting": accounting,
            "research_pending": research, "seen": seen, "by": by, "acked": acked,
            "original_history_available": original_history_available,
            "pending_event_ids": ids - acked, "acked_without_local": acked - ids,
            "pending_trade_event_ids": {event_id(r) for rows in by.values() for r in rows
                                        if r["phase"] in TRADE_PHASES and event_id(r) not in acked}}
    if live_memo:
        _POSITION_FOLD_MEMO = None
    if memo_allowed:
        try:
            compact = (json.dumps(by, separators=(",", ":"), ensure_ascii=True),
                       copy.deepcopy({k: v for k, v in result.items() if k != "by"}),
                       {cid for cid, phases in completed.items() if len(phases) == 3})
            _POSITION_FOLD_MEMO = (scope, originals, validated, set(acked), original_history_available, compact)
        except MemoryError:
            pass  # Optional reuse must not hold the writer.
    return result


def financial_snapshot(inv: dict, initial_budget_eur=None) -> dict:
    """Derived local journal accounting; no second position authority.

    An external verified opening budget is required for cash balance; the
    current native release has none. Local and Cloud-confirmed values differ
    while trade ACKs are pending. Never use research outcomes as realized PnL.
    """
    complete = (not inv["conflicts"] and not inv["acked_without_local"]
                and inv.get("original_history_available", True) is True)
    result = {"kind": "V3_PAPER_POSITION_ACCOUNTING_V1", "complete": complete,
              "paper_only": True, "real_money_actions": False,
              "ledger_scope": "LOCAL_ORIGINAL_JOURNAL", "cloud_inventory_verified": False,
              "cloud_trade_ack_complete": complete and not inv["pending_trade_event_ids"],
              "initial_budget_eur": None, "available_cash_eur": None, "spendable_cash_eur": None,
              "open_cost_eur": None, "realized_net_pnl_eur": None,
              "cash_released_eur": None, "total_buy_cost_eur": None, "positions": None}
    if not complete:
        return result
    items = inv["accounting"]
    for key in ("remaining_cost_eur", "realized_net_pnl_eur", "cash_released_eur", "buy_cost_eur"):
        if any(not math.isfinite(r[key]) for r in items.values()):
            raise ValueError("invalid accounting total")
    invested = math.fsum(r["remaining_cost_eur"] for r in items.values())
    realized = math.fsum(r["realized_net_pnl_eur"] for r in items.values())
    released = math.fsum(r["cash_released_eur"] for r in items.values())
    spent = math.fsum(r["buy_cost_eur"] for r in items.values())
    if not _same(spent, invested + released - realized):
        raise ValueError("Paper capital conservation conflict")
    budget = None if initial_budget_eur is None else _number(initial_budget_eur, zero=True)
    result.update(initial_budget_eur=budget, available_cash_eur=None if budget is None else budget-spent+released,
                  open_cost_eur=invested, realized_net_pnl_eur=realized, cash_released_eur=released,
                  total_buy_cost_eur=spent, positions=items)
    if budget is not None and result["cloud_trade_ack_complete"]:
        result["spendable_cash_eur"] = max(0.0, budget-spent+released)
    return result


# No new authority: this object can be populated in production ONLY from the
# exact packet already authenticated by the existing originalhost release gate.
# Fixture callers exercise the source seam; they cannot authorize a release.
def validate_position_execution_contract(contract, series_id, strategy_sha256):
    if contract is None:
        return None
    keys={"kind","series_id","strategy_fingerprint_sha256",
          "initial_budget_eur","effective_from_utc","existing_positions_policy","exit_policy","stage2_policy"}
    legacy={"explicit_owner_strategy_decision","owner_strategy_decision_sha256",
            "economic_evidence_sha256","budget_source_sha256"}
    if (not isinstance(contract,dict) or set(contract)-legacy-{"existing_policy_migrations"}!=keys
            or contract["kind"]!="V3_POSITION_EXECUTION_CONTRACT_V1"
            or contract["series_id"]!=series_id or contract["strategy_fingerprint_sha256"]!=strategy_sha256
            or not HEX.fullmatch(str(contract["strategy_fingerprint_sha256"]))
            or contract["existing_positions_policy"] not in ("ORIGINAL_STOP_ONLY","APPROVED_EXIT_RULES_FROM_CUTOVER")):
        raise ValueError("exact runtime-bound position execution contract required")
    if "existing_policy_migrations" in contract:
        migrations=contract["existing_policy_migrations"]
        if (contract["existing_positions_policy"]!="APPROVED_EXIT_RULES_FROM_CUTOVER"
                or not isinstance(migrations,dict) or not 1<=len(migrations)<=100
                or any(not isinstance(cid,str) or not 1<=len(cid)<=150
                       or not isinstance(digest,str) or not HEX.fullmatch(digest)
                       for cid,digest in migrations.items())):
            raise ValueError("exact explicit existing-position migration map required")
    budget=_number(contract["initial_budget_eur"])
    clock(contract["effective_from_utc"])
    policy=contract["exit_policy"]
    pkeys={"break_even_r","atr_period","momentum_period","momentum_band_atr","atr_multiples","time_review_minutes","partial_r","partial_fraction","min_partial_eur"}
    if not isinstance(policy,dict) or set(policy)!=pkeys:
        raise ValueError("complete explicit exit parameters required")
    if not all(type(policy[k]) is int and 1<=policy[k]<=4320 for k in ("atr_period","momentum_period","time_review_minutes")):
        raise ValueError("bounded policy windows required")
    for key in ("break_even_r","momentum_band_atr","partial_r","partial_fraction","min_partial_eur"):
        _number(policy[key])
    m=policy["atr_multiples"]
    if policy["partial_fraction"]>=1 or not isinstance(m,dict) or set(m)!={"RISING","RANGE","FALLING"}:
        raise ValueError("explicit regime and partial parameters required")
    for v in m.values(): _number(v)
    stage2=contract["stage2_policy"]
    if stage2 is not None:
        if not isinstance(stage2,dict) or set(stage2)!={"max_price_over_trigger_pct","max_position_loss_eur"}:
            raise ValueError("separate Stage2 price and risk parameters required")
        _number(stage2["max_price_over_trigger_pct"],zero=True); _number(stage2["max_position_loss_eur"])
    # Strict portable copy; never mutate the authenticated packet object.
    raw=json.dumps(contract,sort_keys=True,separators=(",",":"),allow_nan=False)
    if len(raw.encode())>16000: raise ValueError("bounded strategy contract required")
    return json.loads(raw)


def shared_paper_budget(original, series_id, now):
    """Owner-configured App projection from the already authenticated series read.

    This is adjustable total Paper capital, not a historical opening balance.
    Missing, stale or foreign data never grants capital; no fallback to a fixed
    packet amount. The caller must enforce original Cloud/host/lock authority.
    """
    try:
        b=original["paper_budget"]
        if (not isinstance(b,dict) or set(b)!={"kind","series_id","read_at","currency","amount_eur","source","real_money"}
                or b["kind"]!="PAPER_APP_BUDGET_V1" or b["series_id"]!=series_id
                or original["series_id"]!=series_id or original["status"]!="active"
                or b["currency"]!="EUR" or b["source"]!="OWNER_CONFIGURED_PAPER" or b["real_money"] is not False
                or b["read_at"]!=original["observed_at_utc"]
                or not 0<=(clock(now)-clock(b["read_at"])).total_seconds()<=90):
            return None
        value=b["amount_eur"]
        if type(value) not in (int,float) or not 0<value<=1_000_000_000 or not math.isfinite(value) or abs(value*100-round(value*100))>0.00001:
            return None
        return dict(b)
    except (ValueError,TypeError,KeyError,AttributeError,OverflowError):
        return None


def economic_followup_history(inv, pair, now):
    """Bounded, ACKed, same-pair PIT research; never a cash/accounting input.

    Each candidate contributes only its longest mature horizon known at the
    decision, and correlated candidates in the same 6h episode count once.
    No censored data, hindsight, raw high-as-profit or implicit zero returns.
    """
    as_of=clock(now)
    cohorts=defaultdict(list)
    acked=inv.get("acked",set())
    for cid, rows in inv.get("by",{}).items():
        if not rows or rows[0].get("pair")!=pair or cid in inv.get("conflicts",{}):
            continue
        try:
            completed=[r for r in rows if r["phase"] in FINAL_HORIZONS
                       and r["result"]=="MATURE_COMPLETE"
                       and r["data"].get("path_contiguous_1m_verified") is True
                       and r["data"].get("followup_source")=="KRAKEN_CLOSED_1M_PATH_CAPTURE_V1"
                       and event_id(r) in acked and clock(r["known_at_utc"])<=as_of]
            if not completed:
                continue
            row=max(completed,key=lambda r:int(r["phase"].split("_")[1][:-1]))
            at=clock(row["event_time_utc"])
            if not 0<=(as_of-at).total_seconds()<=30*86400:
                continue
            d=row["data"]
            decisions=[r for r in rows if r["phase"]=="P4_VALIDATION"
                       and clock(r["known_at_utc"])<=clock(row["known_at_utc"])
                       and event_id(r) in acked]
            bucket=int(at.timestamp())//21600
            if row["event_key"].startswith("NOBUY") and decisions and not any(r["phase"]=="PAPER_FILL" and clock(r["known_at_utc"])<=as_of for r in rows):
                decision=max(decisions,key=lambda r:clock(r["known_at_utc"]))["result"]
                if decision not in ("REJECT","WAIT") or d.get("source_status")!="NO_BUY_OPPORTUNITY_LABEL_NOT_EXECUTABLE_TRADED_PNL":
                    continue
                close,mae=(float(d[k]) for k in ("close_return_pct","mae_pct"))
                if math.isfinite(close) and math.isfinite(mae) and mae<=0:
                    cohorts[(decision,bucket)].append((close,mae))
            elif row["event_key"].startswith("FINAL"):
                account=inv.get("accounting",{}).get(cid,{})
                if account.get("position_status")!="CLOSED" or not account.get("trade_cloud_acked") or clock(account["last_transition_at_utc"])>as_of:
                    continue
                estimate=float(d["position_net_return_pct"])
                if math.isfinite(estimate):
                    cohorts[("BUY_SCOUT",bucket)].append((estimate,0.))
                # Only a genuinely observed, post-exit path qualifies here,
                # not the whole-entry MFE or synthetic stop-first estimate.
                post=next((x["data"]["post_actual_exit"] for x in sorted(completed,key=lambda r:int(r["phase"].split("_")[1][:-1]),reverse=True) if isinstance(x["data"].get("post_actual_exit"),dict)),None)
                if isinstance(post,dict):
                    close,mae=float(post["close_return_pct"]),float(post["mae_pct"])
                    if math.isfinite(close) and math.isfinite(mae) and mae<=0 and post.get("path_contiguous_1m_verified") is True and clock(post["exit_at_utc"])==clock(account["last_transition_at_utc"]):
                        cohorts[("POST_EXIT",bucket)].append((close,mae))
        except (KeyError,ValueError,TypeError,OverflowError,AttributeError):
            continue
    return {name:[[math.fsum(x[0] for x in cohorts[key])/len(cohorts[key]),
                   math.fsum(x[1] for x in cohorts[key])/len(cohorts[key])]
                  for key in sorted(cohorts) if key[0]==name][-30:]
            for name in ("REJECT","WAIT","BUY_SCOUT","POST_EXIT")}


def research_class_returns(inv, now, *, include_selected=False):
    """ACKed simulated, never booked, six-hour returns by market episode."""
    as_of=clock(now)
    cohorts=defaultdict(list)
    selected=defaultdict(list)
    acked=inv.get("acked",set())
    for cid,rows in inv.get("by",{}).items():
        if cid in inv.get("conflicts",{}):
            continue
        p4s=[r for r in rows if r["phase"]=="P4_VALIDATION" and event_id(r) in acked]
        if not p4s:
            continue
        for row in rows:
            if (row["phase"]!="FOLLOWUP_6H" or row["result"]!="MATURE_COMPLETE"
                    or row["data"].get("path_contiguous_1m_verified") is not True
                    or event_id(row) not in acked):
                continue
            replay=row["data"].get("r7_research_replay",{})
            try:
                known=clock(row["known_at_utc"])
                if not 0<=(as_of-known).total_seconds()<=30*86400:
                    continue
                bucket=int(clock(row["event_time_utc"]).timestamp())//21600
                if row["event_key"].startswith("NOBUY") and any(p["result"] in ("WAIT","REJECT") and clock(p["known_at_utc"])<=known for p in p4s):
                    value=float(replay["stop_first_net_pct"])
                    if replay["kind"]=="R7_RESEARCH_REPLAY_V1" and replay.get("simulated_only") is True and math.isfinite(value):
                        cohorts[(replay["opportunity_class"],bucket)].append(value)
                elif include_selected and row["event_key"]=="FINAL6H":
                    d=row["data"]
                    fill=next((r for r in rows if r["phase"]=="PAPER_FILL" and r["result"]=="PAPER_FILLED" and event_id(r) in acked and clock(r["known_at_utc"])<=known),None)
                    p4=next((p for p in p4s if fill and p["result"]=="BUY_SCOUT" and p["event_key"]==fill["event_key"] and clock(p["known_at_utc"])<=clock(fill["known_at_utc"])),None)
                    if (d.get("followup_source")=="KRAKEN_CLOSED_1M_PATH_CAPTURE_V1"
                            and d.get("economic_estimate_kind")=="ADAPTIVE_SCOUT_ONLY_NOT_ACTUAL_POSITION_PNL"
                            and d.get("estimate_stage2_eur")==0
                            and p4 is not None):
                        value=float(d["position_net_return_pct"])
                        name=p4["data"]["market_phase_evidence"]["r7_opportunity_class"]
                        if math.isfinite(value):
                            selected[(name,bucket)].append(value)
            except (KeyError,ValueError,TypeError,OverflowError):
                continue
    def aggregate(group):
        return {name:[math.fsum(group[key])/len(group[key]) for key in sorted(group) if key[0]==name][-30:]
                for name in sorted({key[0] for key in group})}
    return (aggregate(cohorts),aggregate(selected)) if include_selected else aggregate(cohorts)


def economic_inventory_context(inv, pair, now):
    """Reuse the already authenticated journal fold; no second disk scan.

    Closed acknowledged net outcomes are grouped by UTC trading day rather
    than treating repeated correlated same-day entries as independent samples.
    Unavailable history is neutral. Open exposure remains a separate risk fact.
    """
    as_of=clock(now)
    if inv.get("conflicts") or inv.get("acked_without_local") or not inv.get("original_history_available",True):
        return {}
    days=defaultdict(list)
    episodes=defaultdict(list)
    episode_latest={}
    exposure=0.0
    pair_accounts=[]
    for cid,row in inv["accounting"].items():
        if row.get("pair")!=pair:
            continue
        pair_accounts.append((cid,row))
        if row.get("position_status")=="OPEN":
            exposure+=row["remaining_cost_eur"]
        elif row.get("position_status")=="CLOSED" and row.get("trade_cloud_acked"):
            try:
                at=clock(row["last_transition_at_utc"])
                if at<=as_of and row["buy_cost_eur"]>0:
                    result=100*row["realized_net_pnl_eur"]/row["buy_cost_eur"]
                    days[at.date().isoformat()].append(result)
                    if 0<=(as_of-at).total_seconds()<=86400:
                        bucket=int(at.timestamp())//21600
                        episodes[bucket].append(result)
                        episode_latest[bucket]=max(at,episode_latest.get(bucket,at))
            except (TypeError,ValueError,KeyError,OverflowError):
                continue
    # Same-coin positions belong to one correlated exposure. The existing
    # authenticated fold supplies each remaining cost/quantity and live stop.
    group=[p for p in inv.get("positions",{}).values() if p["fill"]["pair"]==pair]
    group_risk=math.fsum(max(0.,p["cost"]-p["qty"]*p["stop"]*(1-SLIPPAGE)*(1-FEE))
                         for p in group)
    # Reuse the same authenticated inventory and immutable original fills.
    # A new candidate ID does not imply a new economic opportunity.
    prior_entries={}
    for cid,row in pair_accounts:
        try:
            status=row["position_status"]
            if status not in ("OPEN","CLOSED"):
                continue
            fill=(inv.get("positions",{}).get(cid,{}).get("fill") if status=="OPEN"
                  else _one(inv.get("by",{}).get(cid,[]),"PAPER_FILL"))
            if not fill:
                continue
            stage=(inv.get("positions",{}).get(cid,{}).get("stage2") if status=="OPEN"
                   else _one(inv.get("by",{}).get(cid,[]),"PAPER_STAGE2"))
            action=stage or fill
            at=clock(action["known_at_utc"])
            if at>as_of or (status in prior_entries and at<=clock(prior_entries[status]["entry_at_utc"])):
                continue
            d=fill["data"]; evidence=d.get("market_phase_evidence",{})
            quality=evidence.get("opportunity_quality",{})
            snapshot=evidence.get("entry_horizon_snapshot",{})
            prior_entries[status]={"entry_at_utc":action["known_at_utc"],
                "closed_at_utc":row["last_transition_at_utc"] if status=="CLOSED" else None,
                "ask_eur":stage["data"]["paper_stage2_fill_eur"] if stage else d["paper_entry_ask_eur"],
                "stop_eur":d["validated_stop_eur"],
                "last_closed_at_utc":snapshot.get("last_closed_at_utc"),
                "scenario_gross_pct":evidence.get("gross_scenario_pct"),
                "scenario_net_pct":quality.get("scenario_net_pct"),
                "scenario_downside_pct":quality.get("scenario_downside_pct"),
                "scenario_reward_risk":quality.get("scenario_reward_risk"),
                "scenario_rank":quality.get("scenario_rank"),
                "positive_source_ids":evidence.get("qualified_positive_source_ids",[])}
        except (KeyError,TypeError,ValueError,OverflowError):
            continue
    control_returns,selected_returns=research_class_returns(inv,now,include_selected=True)
    return {"economic_history":{"pair":pair,
        "day_returns_pct":[math.fsum(days[k])/len(days[k]) for k in sorted(days)[-30:]],
        "recent_episode_returns_pct":[math.fsum(episodes[k])/len(episodes[k]) for k in sorted(episodes)[-4:]],
        "recent_episode_ages_hours":[(as_of-episode_latest[k]).total_seconds()/3600 for k in sorted(episodes)[-4:]],
        "followup_episode_returns":economic_followup_history(inv,pair,now),
        "research_class_returns":control_returns,"selected_class_returns":selected_returns,
        "open_cost_eur":exposure,"pair_open_stop_risk_eur":group_risk,
        "pair_open_positions":len(group),"prior_pair_entries":prior_entries}}


def scout_budget_status(journal, series_id, ack_file, budget, *, pair=None, now=None, economic_context=None):
    """Existing owner lock required. No fabricated zero or same-cycle credit."""
    inv=position_inventory(journal,series_id,ack_file)
    account=financial_snapshot(inv,budget)
    cash=account["spendable_cash_eur"]
    if isinstance(economic_context,dict) and pair is not None and now is not None:
        economic_context.update(economic_inventory_context(inv,pair,now))
        if "economic_history" in economic_context:
            economic_context["economic_history"]["budget_eur"]=budget
            economic_context["economic_history"].update(spendable_cash_eur=cash,
                portfolio_open_cost_eur=account["open_cost_eur"],
                trade_ack_complete=account["cloud_trade_ack_complete"])
            loss_at_stops=math.fsum(max(0.,r["cost"]-r["qty"]*r["stop"]*(1-SLIPPAGE)*(1-FEE))
                                    for r in inv["positions"].values())
            economic_context["economic_history"]["portfolio_stop_risk_pct"]=100*loss_at_stops/budget if budget else 0.
    return cash is not None and cash>=(40. if isinstance(economic_context,dict) and "economic_history" in economic_context else SCOUT_EUR)*(1+FEE)


def execution_policies(inv,contract,now):
    if contract is None: return {},{}
    at=clock(now); cutover=clock(contract["effective_from_utc"])
    if at<cutover: return {},{}
    exits, stages={},{}
    for cid,p in inv["positions"].items():
        existing=clock(p["fill"]["known_at_utc"])<=cutover
        if not existing or contract["existing_positions_policy"]=="APPROVED_EXIT_RULES_FROM_CUTOVER":
            policy={**contract["exit_policy"],"candidate_id":cid}
            digest=hashlib.sha256(json.dumps(policy,sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest()
            current=p.get("protection_policy_sha256")
            prior=contract.get("existing_policy_migrations",{}).get(cid)
            if existing and current not in (None,digest) and prior is not None:
                policy["exit_policy_migration"]={
                    "previous_exit_policy_sha256":prior,
                    "next_exit_policy_sha256":digest,
                    "effective_from_utc":contract["effective_from_utc"],
                    "strategy_fingerprint_sha256":contract["strategy_fingerprint_sha256"],
                }
            exits[cid]=policy
        # Never backdate or re-arm Stage2 for pre-cutover positions.
        if not existing and contract["stage2_policy"] is not None:
            s=contract["stage2_policy"]
            stages[cid]={"candidate_id":cid,"trigger_basis":"FRESH_BID",
                         "max_effective_price_eur":p["trigger"]*(1+s["max_price_over_trigger_pct"]/100),
                         "max_position_loss_eur":s["max_position_loss_eur"]}
    return exits,stages


def candidate_capture(capture_dir: Path, series_id: str, cid: str, expected_pair: str, expected_event_time: str) -> dict:
    identity = hashlib.sha256((series_id + "|" + cid).encode()).hexdigest()
    c = _json(capture_dir / (identity + ".scanner"), 65536)
    if (c.get("candidate_id") != cid or c.get("pair") != expected_pair
            or clock(c["event_time_utc"]) != clock(expected_event_time)
            or not isinstance(c.get("altname"), str) or not c["altname"].isalnum()):
        raise ValueError("original candidate source mismatch")
    return c


def preserve_candidate_capture(capture_dir: Path, series_id: str, candidate: dict) -> None:
    """Same existing .scanner identity, also for future authorized child/source fills.

    Call only after original entry authority and validation, before durable fill.
    Never rewrite a pre-existing original capture.
    """
    cid = candidate["candidate_id"]
    identity = hashlib.sha256((series_id + "|" + cid).encode()).hexdigest()
    target = capture_dir / (identity + ".scanner")
    if target.exists():
        if _json(target, 65536) != candidate:
            raise ValueError("immutable candidate capture drift")
        return
    if not capture_dir.is_dir() or capture_dir.is_symlink():
        raise ValueError("original capture directory required")
    raw = json.dumps(candidate, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    if not 0 < len(raw) <= 65536:
        raise ValueError("bounded candidate capture required")
    publish_immutable_bytes(target, raw, conflict_message="immutable candidate capture drift")


def _quote(raw: dict, started: str, finished: str, pair: str, max_age_seconds: int) -> dict:
    t0, t1 = clock(started), clock(finished)
    if not 0 <= (t1 - t0).total_seconds() <= max_age_seconds:
        raise ValueError("quote request too slow or clock reversed")
    if not isinstance(raw, dict) or raw.get("pair", pair) != pair:
        raise ValueError("quote pair mismatch")
    bid, ask = _number(raw["bid"]), _number(raw["ask"])
    if bid > ask:
        raise ValueError("crossed quote")
    spread = 100 * (ask - bid) / ((ask + bid) / 2)
    if "spread_pct" in raw and not math.isclose(_number(raw["spread_pct"], zero=True), spread, rel_tol=1e-4, abs_tol=1e-4):
        raise ValueError("quote spread mismatch")
    # Kraken public ticker may omit exchange observation time. Local receipt
    # time is then the knowledge clock, explicitly not a trade timestamp.
    observed = clock(raw.get("observed_at_utc", finished))
    if not 0 <= (t1 - observed).total_seconds() <= max_age_seconds:
        raise ValueError("stale/future quote")
    return {"bid": bid, "ask": ask, "spread_pct": spread,
            "observed_at": observed, "received_at": t1}


def _stage2_state(p: dict, when) -> str:
    if p["stage2"] is not None:
        return "FILLED"
    if p.get("partial") is not None:
        return "CANCELLED_AFTER_PARTIAL"
    if p.get("protection_sequence",0):
        return "CANCELLED_AFTER_PROTECTION"
    return "EXPIRED" if when >= p["expires_at"] else "PENDING"


def adaptive_stage2_notional(p, quote, moment, stage2_policy, *, spendable, evidence=None, correlated_risk_eur=0.):
    """One bounded winning-position addition, not averaging down.
    
    Remaining plausible scenario must exceed current round-trip friction.
    Signed price and absolute position loss limits are still mandatory.
    No unacknowledged proceeds, no extra requests, no rearm after protection.
    """
    allocation=adaptive_position(p)
    if allocation is None:
        return STAGE2_EUR
    try:
        if stage2_policy is None or spendable is None or spendable<=0:
            return 0.
        px=quote["ask"]*(1+SLIPPAGE); entry=p["fill"]["data"]["paper_entry_ask_eur"]
        if quote["bid"]<p["trigger"] or quote["bid"]<=entry or quote["spread_pct"]>.35:
            return 0.
        observed=evidence or {}
        entry_evidence=p["fill"]["data"]["market_phase_evidence"]
        if observed.get("combined_score",0)<0 and observed.get("regime")!="RISING":
            return 0.
        if observed.get("qualitative_thesis",{}).get("direct_direction")=="NEGATIVE":
            return 0.
        # Price has already traversed part of the scout opportunity. An
        # updated witnessed resistance can imply remaining room, never a
        # fictitious target from the current quote alone.
        remaining=max(0.,entry_evidence.get("gross_scenario_pct",0)-100*(px/entry-1))
        if entry_evidence.get("stop_basis") in ("ORIGINAL_CLOSED_15M_STRUCTURE","ORIGINAL_CLOSED_BREAKOUT_STRUCTURE") and observed.get("economic_horizons"):
            # A fresh witnessed opportunity supersedes the stale entry
            # scenario, including when fresh evidence reduces remaining room.
            remaining=max(0.,observed.get("remaining_observed_opportunity_pct",0.))
        else:
            remaining=max(remaining,observed.get("remaining_observed_opportunity_pct",0.))
        friction=2*FEE*100+2*SLIPPAGE*100+quote["spread_pct"]
        if remaining<=friction:
            return 0.
        factor=(1-SLIPPAGE)*(1-FEE)
        unit=1+FEE-p["stop"]/px*factor
        current_loss=max(0.,p["cost"]-p["qty"]*p["stop"]*factor)
        limit=_number(stage2_policy["max_position_loss_eur"])
        ref=_number(allocation["reference_risk_eur"])
        if unit<=0:
            return 0.
        if entry_evidence.get("stop_basis") in ("ORIGINAL_CLOSED_15M_STRUCTURE","ORIGINAL_CLOSED_BREAKOUT_STRUCTURE"):
            # Never add merely because a price trigger crossed. The second
            # tranche must have the same all-in economic edge as the scout.
            # Adverse context/price action can reduce or prevent the addition.
            if (remaining-friction)/(max(0.,100*(1-p["stop"]/px))+friction)<1.25:
                return 0.
        new=allocation["kind"]=="R7_COMPARATIVE_PAPER_ALLOCATION_V2"
        maximum=240-allocation["scout_eur"] if new else STAGE2_EUR
        cap=min(maximum,spendable/(1+FEE),max(0.,limit-current_loss)/unit, max(0.,ref-current_loss-correlated_risk_eur)/unit if new else ref/unit)
        cap/=1+max(0.,_number(correlated_risk_eur,zero=True))/ref
        amount=math.floor(100*cap)/100
        return amount if amount>=max(40.,allocation["costmin"],allocation["ordermin"]*px) else 0.
    except (ValueError,KeyError,TypeError,OverflowError,ZeroDivisionError,AttributeError):
        return 0.

def stage2_economics(p, quote, moment, stage2_policy, *, notional_eur):
    """Pure existing Stage2 guard and arithmetic, shared with offline sizing.

    Legacy positions keep exactly 50 EUR. New adaptive scouts can receive a
    smaller addition within the same signed and absolute tranche ceilings.
    """
    if (_stage2_state(p,moment)!="PENDING" or stage2_policy is None
            or p["pending_trade_ack"] or quote["bid"]<p["trigger"]):
        return None
    if (stage2_policy.get("trigger_basis")!="FRESH_BID"
            or stage2_policy.get("candidate_id")!=p["fill"]["candidate_id"]):
        return None
    notional=_number(notional_eur)
    allocation=adaptive_position(p)
    maximum=240-allocation["scout_eur"] if allocation and allocation["kind"]=="R7_COMPARATIVE_PAPER_ALLOCATION_V2" else STAGE2_EUR
    if not 40<=notional<=maximum:
        return None
    price=quote["ask"]*(1+SLIPPAGE)
    qty=notional/price
    fee=notional*FEE
    cost=p["cost"]+notional+fee
    stop_loss=cost-(p["qty"]+qty)*p["stop"]*(1-SLIPPAGE)*(1-FEE)
    if (price>_number(stage2_policy["max_effective_price_eur"])
            or stop_loss>_number(stage2_policy["max_position_loss_eur"])
            or (adaptive_position(p) is None and 1.2+quote["spread_pct"]+2*SLIPPAGE*100>p["original_cost_pct"])
            or (adaptive_position(p) is not None and quote["spread_pct"]>.35)):
        return None
    return {"paper_stage2_triggered":True,"paper_stage2_fill_eur":price,
            "paper_stage2_qty":qty,"paper_stage2_fee_eur":fee,
            "validated_stage2_eur":p["trigger"],"position_remaining_qty":p["qty"]+qty,
            "position_cost_eur":cost}


def _trade_receipt(p: dict, quote: dict, now: str, *, stage2_policy: dict | None = None, partial_policy: dict | None = None, strategic_reason: str | None = None, stage2_notional=None):
    """One deterministic decision. No arbitrary new take-profit thresholds.

    Stage2 candidate is separately gated: the existing nominal, trigger and TTL
    are inherited; an explicit approved maximum effective price/risk is needed.
    An unapproved or expired Stage2 cannot prevent a stop.
    """
    f = p["fill"]
    moment = clock(now)
    if moment < quote["received_at"] or quote["observed_at"] < p.get("last_transition_at",clock(f["known_at_utc"])):
        raise ValueError("decision predates quote/fill")
    common = dict(series_id=f["series_id"], revision=f["revision"], candidate_id=f["candidate_id"],
                  pair=f["pair"], event_time_utc=f["event_time_utc"], known_at_utc=now)
    base = {"source_status": "VIRTUAL_PAPER_PUBLIC_TICKER_NOT_EXCHANGE_FILL",
            "input_known_at_utc": quote["received_at"].isoformat(),
            "bid_eur": quote["bid"], "ask_eur": quote["ask"], "spread_pct": quote["spread_pct"],
            "validated_stop_eur": p["stop"], "estimated_slippage_pct_each_side": SLIPPAGE * 100}
    if p.get("protection_policy_sha256"):
        base.update(exit_policy_sha256=p["protection_policy_sha256"],protection_basis_id=p["basis_id"])
    if strategic_reason not in (None,"MOMENTUM_STRUCTURE_TIME_EXIT"):
        raise ValueError("unknown strategic exit reason")
    if quote["bid"] <= p["stop"] or strategic_reason is not None:
        # Never use the historical stop price as a guaranteed fill through a gap.
        price = quote["bid"] * (1 - SLIPPAGE)
        exit_fee = p["qty"] * price * FEE
        pnl = p["qty"] * price - exit_fee - p["cost"]
        return make_receipt(**common, phase="PAPER_EXIT", result="CLOSED", event_key="TERMINAL",
                            data={**base, "paper_exit_bid_eur": price, "paper_exit_fee_eur": exit_fee,
                                  "paper_exit_reason": ("NET_GAIN_PROTECTION" if p.get("protection_sequence",0) else "STOP")
                                  if quote["bid"]<=p["stop"] else strategic_reason,
                                  "first_stop_hit_at_utc": now if quote["bid"]<=p["stop"] else None,
                                  "position_exit_qty": p["qty"], "position_remaining_qty": 0,
                                  "position_cost_eur": p["cost"], "position_net_pnl_eur": pnl,
                                  "position_net_return_pct": 100 * pnl / p["cost"]})
    # A partial sale is a distinct immutable trade, not a terminal close. No
    # parameter defaults or automatic selection. The native wrapper currently
    # supplies no partial_policy; this execution path stays inactive until an
    # exact strategy-release binding and economic approval are implemented.
    if partial_policy is not None and p.get("protection_policy_sha256") and strategic_reason is None:
        # The strategic caller must explicitly supply the verified digest via the
        # existing p state; raw unbound test seam cannot change an active policy.
        if partial_policy.get("exit_policy_sha256")!=p["protection_policy_sha256"]:
            raise ValueError("partial policy must match persistent strategy")
    if (partial_policy is not None and p.get("partial") is None and not p["pending_trade_ack"]
            and moment>p.get("last_transition_at",clock(f["known_at_utc"]))):
        if set(partial_policy)-{"exit_policy_sha256"} != {"candidate_id", "partial_fraction", "min_net_gain_r", "min_partial_eur"} or partial_policy["candidate_id"] != f["candidate_id"]:
            raise ValueError("exact explicit partial policy required")
        fraction = _number(partial_policy["partial_fraction"])
        minimum = _number(partial_policy["min_partial_eur"])
        gain_r = _number(partial_policy["min_net_gain_r"])
        if fraction >= 1:
            raise ValueError("partial fraction must be strictly below one")
        px = quote["bid"] * (1-SLIPPAGE)
        risk = p["cost"] - p["qty"] * p.get("initial_stop",p["stop"]) * (1-SLIPPAGE) * (1-FEE)
        net = p["qty"] * px * (1-FEE) - p["cost"]
        sold = p["qty"] * fraction
        allocated = p["cost"] * fraction
        fee_out = sold * px * FEE
        pnl = sold * px - fee_out - allocated
        if risk > 0 and net >= gain_r*risk and pnl > 0 and sold*px*(1-FEE) >= minimum and (p["qty"]-sold)*px*(1-FEE) >= minimum:
            return make_receipt(**common, phase="PAPER_PARTIAL_EXIT", result="PARTIALLY_CLOSED", event_key="PARTIAL",
                                data={**base, "paper_exit_bid_eur": px, "paper_exit_fee_eur": fee_out,
                                      "paper_exit_reason": "NET_PROFIT_PARTIAL", "position_exit_qty": sold,
                                      "position_remaining_qty": p["qty"]-sold, "position_cost_eur": p["cost"],
                                      "position_released_cost_eur": allocated, "position_remaining_cost_eur": p["cost"]-allocated,
                                      "position_net_pnl_eur": pnl, "position_net_return_pct": 100*pnl/allocated})
    if adaptive_position(p) is not None and (stage2_notional is None or stage2_notional<=0):
        return None
    notional=STAGE2_EUR if stage2_notional is None else stage2_notional
    stage=stage2_economics(p,quote,moment,stage2_policy,notional_eur=notional)
    if stage is not None and adaptive_position(p) is not None:
        stage["market_phase_evidence"]={"adaptive_stage2":{"notional_eur":notional,
            "reason":"CONFIRMED_WINNING_POSITION_WITHIN_SIGNED_RISK_AND_CAPITAL"}}
    if stage is None:
        return None
    return make_receipt(**common, phase="PAPER_STAGE2", result="PAPER_FILLED", event_key="STAGE2",
                        data={**base,**stage})


def _validated_strategic_policy(p, now, policy):
    """Validate authorization/lineage before trying optional market evidence."""
    keys={"candidate_id","break_even_r","atr_period","momentum_period","momentum_band_atr",
          "atr_multiples","time_review_minutes","partial_r","partial_fraction","min_partial_eur"}
    f=p["fill"]; t=clock(now)
    if not isinstance(policy,dict) or set(policy)-{"exit_policy_migration"}!=keys or policy["candidate_id"]!=f["candidate_id"]:
        raise ValueError("exact explicit exit policy required")
    policy=dict(policy)
    migration=policy.pop("exit_policy_migration",None)
    ap,mp,tr=(policy[k] for k in ("atr_period","momentum_period","time_review_minutes"))
    if not all(type(v) is int and 1<=v<=4320 for v in (ap,mp,tr)):
        raise ValueError("bounded policy windows required")
    br,band,pr,pf,minimum=(_number(policy[k]) for k in ("break_even_r","momentum_band_atr","partial_r","partial_fraction","min_partial_eur"))
    multiples=policy["atr_multiples"]
    if pf>=1 or not isinstance(multiples,dict) or set(multiples)!={"RISING","RANGE","FALLING"}:
        raise ValueError("explicit regime and partial parameters required")
    multiples={k:_number(v) for k,v in multiples.items()}
    digest=hashlib.sha256(json.dumps(policy,sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest()
    current=p.get("protection_policy_sha256")
    _policy_lineage_step({"exit_policy_sha256":digest, **({"exit_policy_migration":migration} if migration is not None else {})},
                         current,p.get("last_transition_at",clock(f["known_at_utc"])),t)
    migration_data={"exit_policy_migration":migration} if migration is not None else {}
    return policy, ap, mp, tr, br, band, pr, pf, minimum, multiples, digest, migration_data


def position_source_review(p,q,now,ctx):
    """Review all scoped available source context even before minute warmup.
    No source can independently execute a sale or relax an active stop.
    """
    from paper_evaluator.rule_based_paper_decision_v1 import (
        position_horizon_context,economic_trend,economic_market_context,
        qualitative_thesis,economic_research_context,economic_followup_feedback,qualified_horizon_snapshot)
    f=p["fill"]; t=clock(now); mid=(q["bid"]+q["ask"])/2
    friction=2*FEE*100+2*SLIPPAGE*100+q["spread_pct"]
    long,_,_=position_horizon_context({},ctx,f["pair"],t,clock(f["known_at_utc"]),
                                    f["data"].get("market_phase_evidence",{}),mid,friction)
    trend,_=economic_trend(long,friction_pct=friction)
    market=economic_market_context(ctx,f["pair"],t)
    # A recent native closed observation may establish a causal market
    # reaction during warmup; otherwise macro/news market hints stay neutral.
    frame={}
    native=ctx.get("native_closed_15m_horizons")
    if qualified_horizon_snapshot(native,f["pair"],t,decision_at=t):
        frame["last_closed_bar_end_utc"]=native["last_closed_at_utc"]
    thesis=qualitative_thesis(ctx,f["pair"],t,frame,trend=trend,market=market,friction=friction)
    research,contributions=economic_research_context(ctx,t,trend,friction)
    feedback,learning=economic_followup_feedback(ctx,f["pair"],trend,friction,position=True)
    return {"qualitative_thesis":thesis,"research_contributions":contributions,
            "followup_learning":learning,"combined_score":trend+.5*market+thesis["source_impulse"]+research+feedback,
            "source_review_at_utc":now,"source_availability":{k:v.get("state") for k,v in
                ctx.get("research_context",{}).get("sources",{}).items() if isinstance(v,dict)}}


def strategic_net_cost_floor(p, q, now, policy, *, economic_context=None, horizons=None):
    """Signed quote-only net protection; independent of optional candle history.

    Use the original break-even R trigger and current unallocated cost, not
    a new threshold. The existing journal transition still cancels unused
    Stage2 and never loosens the original stop. Hard-stop execution is first.
    A witnessed broader continuation may defer optional tightening even
    before enough post-entry minute bars have been observed.
    """
    f=p["fill"]; t=clock(now)
    _,_,_,_,br,_,_,_,_,_,digest,migration_data = _validated_strategic_policy(p,now,policy)
    if (q["bid"]<=p["stop"] or t<=p.get("last_transition_at",clock(f["known_at_utc"]))
            or t<q["received_at"] or q["observed_at"]<p.get("last_transition_at",clock(f["known_at_utc"]))):
        return None
    factor=(1-SLIPPAGE)*(1-FEE)
    risk=p["cost"]-p["qty"]*p.get("initial_stop",p["stop"])*factor
    net=p["qty"]*q["bid"]*factor-p["cost"]
    floor=p["cost"]/(p["qty"]*factor)
    if risk<=0 or net<br*risk or not p["stop"]<floor<q["bid"]:
        return None
    if economic_context or horizons:
        from paper_evaluator.rule_based_paper_decision_v1 import (
            position_horizon_context,economic_trend,economic_market_context,
            qualitative_thesis,economic_research_context,economic_followup_feedback)
        ctx=economic_context or {}
        mid=(q["bid"]+q["ask"])/2
        friction=2*FEE*100+2*SLIPPAGE*100+q["spread_pct"]
        entry=f["data"].get("market_phase_evidence",{})
        long,_,anchors=position_horizon_context(horizons or {},ctx,f["pair"],t,
                                                clock(f["known_at_utc"]),entry,mid,friction)
        trend,components=economic_trend(long,friction_pct=friction)
        market=economic_market_context(ctx,f["pair"],t)
        review=position_source_review(p,q,now,ctx)
        thesis=review["qualitative_thesis"]
        research,_=economic_research_context(ctx,t,trend,friction)
        prior=entry.get("trend")
        prior=.125*max(0.,min(1.,prior))/(1+len(components)) if type(prior) in (float,int) and math.isfinite(prior) and trend>0 else 0.
        feedback,_=economic_followup_feedback(ctx,f["pair"],trend,friction,position=True)
        combined=trend+.5*market+thesis["source_impulse"]+prior+research+feedback
        supported=[(v*math.log1p(int(k)/15),long[k]["support_eur"])
                   for k,v in components.items() if v>0 and mid>long[k]["support_eur"]]
        if not supported and trend>=0 and combined>0:
            supported=[(.125*row["score"],row["support_eur"]) for row in anchors.values()]
        if supported and combined>0 and thesis["direct_direction"]!="NEGATIVE" and max(supported)[1]<floor:
            return None
    return make_receipt(series_id=f["series_id"],revision=f["revision"],candidate_id=f["candidate_id"],pair=f["pair"],
        event_time_utc=f["event_time_utc"],known_at_utc=now,phase="PAPER_STOP_UPDATE",result="PASS",
        event_key=f'STOP_{p.get("protection_sequence",0)+1:06d}',data={
            "previous_stop_eur":p["stop"],"validated_stop_eur":floor,"bid_eur":q["bid"],"ask_eur":q["ask"],
            "position_remaining_qty":p["qty"],"position_cost_eur":p["cost"],"protection_basis_id":p["basis_id"],
            "protection_sequence":p.get("protection_sequence",0)+1,"exit_policy_sha256":digest,
            "market_phase_evidence":{**(position_source_review(p,q,now,economic_context) if economic_context else {}),"protection_mode":"NET_COST_FLOOR_WITHOUT_OPTIONAL_MARKET_BARS",
                                     "observed_net_eur":net,"initial_risk_eur":risk},
            **migration_data,"input_known_at_utc":q["received_at"].isoformat()})


def strategic_protection(p, q, now, policy, assembled, *, economic_context=None, _historical_921_control=False):
    """Explicit candidate policy, no defaults; only complete recent witnessed bars.

    This is not owner authorization. The native wrapper must not supply a
    policy unless the exact release and economic evidence have been approved.
    Hard stops are checked first, even with no policy or unavailable bars.
    """
    from paper_evaluator.v3_paper_minipc_closed_1m_capture_v1 import require_prospective_assembled_path
    f=p["fill"]; t=clock(now)
    original_policy=policy
    policy, ap, mp, tr, br, band, pr, pf, minimum, multiples, digest, migration_data = _validated_strategic_policy(p, now, policy)
    require_prospective_assembled_path(assembled=assembled,pair=f["pair"])
    if clock(assembled["captured_at_utc"])>t:
        raise ValueError("future path")
    n=max(ap,mp)+1
    available=[b for b in assembled["closed_bars"] if clock(b["start_at_utc"])>=clock(f["known_at_utc"])]
    bars=available[-n:]
    if len(bars)!=n:
        from paper_evaluator.rule_based_paper_decision_v1 import horizon_observations
        floor=None if _historical_921_control else strategic_net_cost_floor(
            p,q,now,original_policy,economic_context=economic_context,
            horizons=horizon_observations(available,interval=1))
        return {"status":"TIGHTEN","receipt":floor,"evidence":floor["data"]["market_phase_evidence"]} if floor else {"status":"INSUFFICIENT_WITNESSED_BARS"}
    times=[clock(b["start_at_utc"]) for b in bars]
    if any(b-a!=timedelta(minutes=1) for a,b in zip(times,times[1:])) or not 0<=(t-times[-1]-timedelta(minutes=1)).total_seconds()<=(CAPTURE_CADENCE_MINUTES+2)*60:
        return {"status":"STALE_OR_INCOMPLETE_WITNESSED_BARS"}
    vals=[tuple(_number(b[k]) for k in ("open","high","low","close")) for b in bars]
    if any(not l<=min(o,c)<=max(o,c)<=h for o,h,l,c in vals):
        raise ValueError("invalid OHLC")
    atr=math.fsum(max(h-l,abs(h-vals[i-1][3]),abs(l-vals[i-1][3])) for i,(_,h,l,_) in enumerate(vals) if i>=n-ap)/ap
    if atr<=0: return {"status":"VOLATILITY_UNPROVEN"}
    momentum=vals[-1][3]-vals[-mp-1][3]
    regime="RISING" if momentum>band*atr else "FALLING" if momentum<-band*atr else "RANGE"
    evidence={"regime":regime,"atr_eur":atr,"momentum_eur":momentum,"last_closed_at_utc":(times[-1]+timedelta(minutes=1)).isoformat()}
    def evidenced(receipt):
        if receipt is None: return None
        return make_receipt(series_id=f["series_id"],revision=f["revision"],candidate_id=f["candidate_id"],pair=f["pair"],
            event_time_utc=f["event_time_utc"],known_at_utc=now,phase=receipt["phase"],result=receipt["result"],event_key=receipt["event_key"],
            data={**receipt["data"],"exit_policy_sha256":digest,"protection_basis_id":p["basis_id"],"market_phase_evidence":evidence,**migration_data})
    risk=p["cost"]-p["qty"]*p.get("initial_stop",p["stop"])*(1-SLIPPAGE)*(1-FEE)
    net=p["qty"]*q["bid"]*(1-SLIPPAGE)*(1-FEE)-p["cost"]
    # Keep the signed time_review_minutes field for historical policy identity,
    # not as a holding or exit gate. Use the same witnessed momentum window.
    # Require a closed-candle break of the preceding support AND current mid
    # still below that support. A spread-only dip or recovered break cannot exit.
    # Hard stops and all actual execution/accounting continue to use fresh bid.
    prior_support=min(v[2] for v in vals[-mp-1:-1])
    evidence.update(holding_minutes=(t-clock(f["known_at_utc"])).total_seconds()/60,
                    prior_support_eur=prior_support, last_close_eur=vals[-1][3])
    from paper_evaluator.rule_based_paper_decision_v1 import (
        horizon_observations,economic_trend,economic_market_context,economic_source_score,economic_research_context,
        position_horizon_context,qualitative_thesis,economic_followup_feedback)
    # Use the same observed directional-quality scale as entry, but assess
    # prospective remaining opportunity rather than trying to recover cost.
    horizons={} if _historical_921_control else horizon_observations(available,interval=1)
    friction=2*FEE*100+2*SLIPPAGE*100+q["spread_pct"]
    ctx={} if _historical_921_control else economic_context or {}
    mid=(q["bid"]+q["ask"])/2
    entry_evidence=f["data"].get("market_phase_evidence",{})
    long,origins,anchors=position_horizon_context(
        horizons,ctx,f["pair"],t,clock(f["known_at_utc"]),
        {} if _historical_921_control else entry_evidence,mid,friction)
    trend, components=economic_trend(long,friction_pct=friction)
    market=economic_market_context(ctx,f["pair"],t)
    source_frame={"last_closed_bar_end_utc":evidence["last_closed_at_utc"]}
    source_vote,positive,negative=economic_source_score(ctx,f["pair"],t,source_frame)
    # The entry thesis is only a weak prior when current broader evidence
    # supports it. A negative/invalidated thesis is never a reason to wait.
    entry_trend=entry_evidence.get("trend") if isinstance(entry_evidence,dict) else None
    prior=0.0
    if not _historical_921_control and type(entry_trend) in (float,int) and math.isfinite(entry_trend) and trend>0:
        prior=.125*max(0.,min(1.,entry_trend))/(1+len(components))
    research,research_contributions=economic_research_context(ctx,t,trend,friction)
    thesis=qualitative_thesis(ctx,f["pair"],t,source_frame,trend=trend,market=market,friction=friction)
    feedback,learning=economic_followup_feedback(ctx,f["pair"],trend,friction,position=True)
    combined=trend+.5*market+thesis["source_impulse"]+prior+research+feedback
    evidence["followup_learning"]=learning
    if ctx:
        evidence["source_availability"]=position_source_review(p,q,now,ctx)["source_availability"]
    # Select the strongest still-intact longer-horizon structure, not the
    # tightest recent short low. A negative overall trend cannot defer exit.
    supported=[(v*math.log1p(int(k)/15),long[k]["support_eur"])
               for k,v in components.items() if v>0 and mid>long[k]["support_eur"]]
    # Current negative directional evidence takes precedence over an old thesis.
    # A supported entry anchor can bridge early warm-up where the fresh market
    # confirms it; it cannot overrule actual negative broader observations.
    if not supported and trend>=0 and combined>0 and anchors:
        supported=[(.125*row["score"],row["support_eur"]) for row in anchors.values()]
    relevant_support=max(supported)[1] if supported else None
    broader_intact=bool(relevant_support is not None and combined>0 and
                        thesis["direct_direction"]!="NEGATIVE")
    # A directly adverse, scoped information update can remove the prior
    # continuation assumption; an actual closed break/current mid must still
    # corroborate exit. Never use an ambiguous source as a hard stop.
    remaining=max((100*(v["resistance_eur"]/mid-1) for v in long.values()
                   if v["resistance_eur"]>mid),default=0.)
    if entry_evidence.get("stop_basis") in ("ORIGINAL_CLOSED_15M_STRUCTURE","ORIGINAL_CLOSED_BREAKOUT_STRUCTURE") and components:
        initial_atr=_number(entry_evidence["atr15_eur"])
        scenario_ceiling=400*initial_atr/mid
        if remaining:
            remaining=min(remaining,scenario_ceiling)
        else:
            remaining=scenario_ceiling*max(0.,trend)
    evidence.update(qualitative_thesis=thesis,remaining_observed_opportunity_pct=remaining,economic_horizons=components,horizon_source=origins,
                    entry_support_anchors=anchors,trend_score=round(trend,6),
                    market_score=round(market,6),source_score=round(source_vote,6),
                    qualified_positive_sources=positive,qualified_negative_sources=negative,
                    combined_score=round(combined,6),broader_trend_intact=broader_intact,
                    entry_trend_score=entry_trend,entry_thesis_prior=prior,
                    relevant_support_eur=relevant_support,research_contributions=research_contributions)
    if regime=="FALLING" and vals[-1][3]<prior_support and (q["bid"]+q["ask"])/2<prior_support and not broader_intact:
        # Preserve the existing journal reason for legacy consumers; explicit
        # evidence separates the new no-time-gate variant in economic reviews.
        evidence["structure_exit_mode"]="MULTIHORIZON_CONFIRMED_MARKET_BREAK" if long else "CONFIRMED_MARKET_BREAK_NO_TIME_GATE"
        return {"status":"EXIT","receipt":evidenced(_trade_receipt(p,q,now,strategic_reason="MOMENTUM_STRUCTURE_TIME_EXIT")),"evidence":evidence}
    if risk>0 and net>=br*risk:
        floor=p["cost"]/(p["qty"]*(1-SLIPPAGE)*(1-FEE))
        # Signed parameters remain authoritative. When a broader trend is
        # intact, allow ordinary wider retracements instead of instantly
        # tightening with the short falling-regime multiplier. Never loosen.
        stop_regime="RISING" if broader_intact else regime
        stop=max(floor,vals[-1][3]-multiples[stop_regime]*atr)
        if broader_intact:
            # The net-cost floor is economically counterproductive when
            # still-valid wider support is below it. Existing stop is never
            # loosened. Wait until the structure itself supports the higher
            # mark; prior hard risk remains in force. Legacy 921 unaffected.
            stop=min(stop,relevant_support)
        # Never backdate a newly tightened stop or cross the present bid.
        if p["stop"]<stop<q["bid"] and t>p.get("last_transition_at",clock(f["known_at_utc"])):
            seq=p.get("protection_sequence",0)+1
            r=make_receipt(series_id=f["series_id"],revision=f["revision"],candidate_id=f["candidate_id"],pair=f["pair"],
                event_time_utc=f["event_time_utc"],known_at_utc=now,phase="PAPER_STOP_UPDATE",result="PASS",event_key=f"STOP_{seq:06d}",
                data={"previous_stop_eur":p["stop"],"validated_stop_eur":stop,"bid_eur":q["bid"],"ask_eur":q["ask"],
                      "position_remaining_qty":p["qty"],"position_cost_eur":p["cost"],"protection_basis_id":p["basis_id"],
                      "protection_sequence":seq,"exit_policy_sha256":digest,"market_phase_evidence":evidence,**migration_data,
                      "input_known_at_utc":q["received_at"].isoformat()})
            return {"status":"TIGHTEN","receipt":r,"evidence":evidence}
    if regime!="RISING" and not broader_intact:
        r=_trade_receipt({**p,"protection_policy_sha256":digest},q,now,partial_policy={"candidate_id":f["candidate_id"],"partial_fraction":pf,"min_net_gain_r":pr,"min_partial_eur":minimum,"exit_policy_sha256":digest})
        if r is not None: return {"status":"PARTIAL","receipt":evidenced(r),"evidence":evidence}
    return {"status":"HOLD","evidence":evidence}


# The existing writer already verifies and assembles recent 1m captures.
# Retain only the rolling, verified observations for currently held pairs;
# no new reader, request, disk history, or dependence for hard stops.
_POSITION_HORIZON_MEMORY = {}


def reuse_witnessed_position_horizons(previous, path, *, pair):
    """Merge only previously verified and newly verified witnessed bars.

    This is a process-local bounded view of the same capture owner. Absolute
    timestamps and gaps stay intact; differing overlap discards the old view.
    After restart absent history remains missing rather than reconstructed.
    """
    from paper_evaluator.v3_paper_minipc_closed_1m_capture_v1 import require_prospective_assembled_path
    require_prospective_assembled_path(assembled=path,pair=pair)
    observed=clock(path["captured_at_utc"])
    rows={clock(b["start_at_utc"]):b for b in path["closed_bars"]}
    if not rows:
        return None,path
    latest=max(rows)
    if latest+timedelta(minutes=1)>observed:
        raise ValueError("future witnessed position bar")
    merged={}
    if previous is not None and previous[0]<=observed:
        stored=previous[1]
        if not any(k in stored and stored[k]!=v for k,v in rows.items()):
            cutoff=latest-timedelta(minutes=4320)
            merged={k:v for k,v in stored.items() if cutoff<=k<=latest}
    merged.update(rows)
    cutoff=latest-timedelta(minutes=4320)
    merged={k:v for k,v in merged.items() if cutoff<=k<=latest}
    return (observed,merged),{**path,"closed_bars":[merged[k] for k in sorted(merged)]}


class RecentCaptureCapacityExceeded(ValueError):
    """Bounded optional evidence lookup exhausted, not a trade-integrity violation."""


def _recent_capture_files(capture_dir: Path, since, *, until=None, pair=None, deadline=None, monotonic=time.monotonic):
    """Select local recent files only; timestamps never prove market evidence.

    Originals are immutable, created at capture time. Historical files remain
    available to the full-history research reader, without consuming live
    index capacity. Every selected file still requires its original hash.
    """
    if not capture_dir.is_dir() or capture_dir.is_symlink():
        raise ValueError("unsafe capture directory")
    from paper_evaluator.v3_paper_minipc_closed_1m_capture_v1 import (
        original_capture_catalog, CaptureReadBudgetExceeded,
    )
    catalog = original_capture_catalog(capture_dir)
    if catalog is not None:
        try:
            yield from catalog.paths(since, until or clock("9999-12-31T00:00:00Z"), pair, maximum=MAX_CAPTURE_FILES, latest_only=True)
        except CaptureReadBudgetExceeded as exc:
            raise RecentCaptureCapacityExceeded(str(exc)) from exc
        return
    cutoff = since.timestamp()
    with os.scandir(capture_dir) as entries:
        for entry in entries:
            if deadline is not None and monotonic() >= deadline:
                raise RecentCaptureCapacityExceeded("recent capture scan time budget exhausted")
            if entry.name.endswith(".json") and entry.stat(follow_symlinks=False).st_mtime >= cutoff:
                yield Path(entry.path)


def _recent_capture_index(capture_dir: Path, now: str, *, pair=None, deadline=None, monotonic=time.monotonic) -> dict[str, dict]:
    """Bounded reuse of existing immutable witnessed snapshots, no synthetic bars."""
    at = clock(now)
    found = {}
    for i, p in enumerate(_recent_capture_files(capture_dir, at - timedelta(minutes=CAPTURE_LAG_MINUTES + 2), until=at, pair=pair, deadline=deadline, monotonic=monotonic), 1):
        if deadline is not None and monotonic() >= deadline:
            raise RecentCaptureCapacityExceeded("recent capture index time budget exhausted")
        if i > MAX_CAPTURE_FILES:
            raise RecentCaptureCapacityExceeded("recent capture index capacity exceeded")
        raw = _regular(p, 1_000_000)
        if hashlib.sha256(raw).hexdigest() != p.stem:
            raise ValueError("capture SHA mismatch")
        s = json.loads(raw)
        if s.get("kind") != "KRAKEN_CLOSED_1M_PATH_SNAPSHOT_V1" or s.get("source") != "KRAKEN_SPOT_EUR_PUBLIC":
            continue
        observed, captured = clock(s["observed_at_utc"]), clock(s["captured_at_utc"])
        if not observed <= captured <= at or s.get("orders") is not False or s.get("real_money_actions") is not False:
            continue
        bars = s.get("closed_bars")
        if not isinstance(bars, list) or not bars or len(bars) > 720:
            continue
        if any(clock(b["start_at_utc"]) + timedelta(minutes=1) > observed for b in bars):
            raise ValueError("open candle in capture")
        last = max(clock(b["start_at_utc"]) + timedelta(minutes=1) for b in bars)
        # A recently downloaded but old/illiquid bar is not a current path.
        if (at - last).total_seconds() > CAPTURE_LAG_MINUTES * 60:
            continue
        item = {"captured": captured, "last_closed": last, "file": str(p), "sha256": p.stem,
                "altname": s.get("altname"), "count": len(bars), "observed": observed}
        old = found.get(s["pair"])
        if old is None or (captured, last) > (old["captured"], old["last_closed"]):
            found[s["pair"]] = item
    if deadline is not None and monotonic() >= deadline:
        raise RecentCaptureCapacityExceeded("recent capture index time budget exhausted")
    return found


def reuse_or_capture(*, pair, altname, outdir, capture, clock_now):
    now = clock_now()
    try:
        row = _recent_capture_index(outdir, now, pair=pair, deadline=time.monotonic()+2).get(pair)
    except RecentCaptureCapacityExceeded:
        # Reuse is optional. A fresh, independently verified public capture
        # does not require warming or scanning the old inventory.
        row = None
    if (row and row["altname"] == altname
            and (clock(now) - row["captured"]).total_seconds() < CAPTURE_CADENCE_MINUTES * 60
            and (clock(now) - row["last_closed"]).total_seconds() < CAPTURE_CADENCE_MINUTES * 60):
        return {"status": "CLOSED_KRAKEN_1M_SNAPSHOT_SAVED", "count": row["count"],
                "file": row["file"], "sha256": row["sha256"], "reused_verified_snapshot": True,
                "observed_at_utc": row["observed"].isoformat(), "captured_at_utc": row["captured"].isoformat()}
    return capture(pair=pair, altname=altname, outdir=outdir)


def _research_capture(*, inv, series_id, capture_dir, capture, clock_now, budget_seconds, monotonic, comparison_candidate=None):
    """Prioritize oldest due pair, deduplicate by pair, no full-history download.

    Insufficient throughput is visible, not called complete. Research may be
    deferred after protection; finalized/censored originals are never changed.
    """
    started = monotonic()
    now = clock_now()
    pairs, source_unknown = {}, 0
    protected_pairs = {p["fill"]["pair"] for p in inv["positions"].values()}
    traded_pairs = {r["pair"] for cid in inv["research_pending"] for r in inv["by"][cid]
                    if r["phase"] == "PAPER_FILL" and r["result"] == "PAPER_FILLED"}
    open_ids = set(inv["positions"])
    from paper_evaluator.v3_paper_minipc_closed_1m_capture_v1 import original_capture_catalog
    catalog = original_capture_catalog(capture_dir)
    limited = catalog is not None and catalog.recent_since is not None
    for cid in inv["research_pending"] | open_ids:
        rows = inv["by"][cid]
        if limited and cid != comparison_candidate and cid not in open_ids and not any(r["phase"] == "PAPER_FILL" for r in rows) and not preserve_economic_6h_sample(rows,clock(now)):
            continue  # optional no-buy observations do not compete for public reads
        origin = next((r for r in rows if r["phase"] in ORIGINS), None)
        if origin is None:
            source_unknown += 1; continue
        horizon_origin = max([clock(origin["event_time_utc"])] +
                             [clock(r["known_at_utc"]) for r in rows if r["phase"] == "PAPER_FILL"])
        if (cid not in open_ids and clock(now) >
                horizon_origin + timedelta(hours=72, minutes=CAPTURE_LAG_MINUTES)):
            continue
        try:
            c = candidate_capture(capture_dir, series_id, cid, origin["pair"], origin["event_time_utc"])
            old = pairs.setdefault(c["pair"], c["altname"])
            if old != c["altname"]:
                raise ValueError("ambiguous pair mapping")
        except Exception:
            source_unknown += 1
    index = (_recent_capture_index(capture_dir, now, deadline=started+budget_seconds, monotonic=monotonic)
             if pairs else {})
    at = clock(now)
    # Full 6/24/72h minute paths are retained with overlapping Kraken
    # snapshots. Optional research pairs need not repeat the same 720-bar
    # response every five minutes. Held/traded pairs retain their cadence.
    def cadence(pair):
        return CAPTURE_CADENCE_MINUTES * 60 if pair in protected_pairs or pair in traded_pairs else 3600
    due = [(pair, alias) for pair, alias in pairs.items() if pair not in index
           or index[pair]["altname"] != alias
           or (at - index[pair]["captured"]).total_seconds() >= cadence(pair)
           or (at - index[pair]["last_closed"]).total_seconds() >= cadence(pair)]
    due.sort(key=lambda x: (x[0] not in protected_pairs, x[0] not in traded_pairs,
                           index[x[0]]["captured"].timestamp() if x[0] in index else 0, x[0]))
    captured, failed, attempted = 0, 0, 0
    for pair, alias in due:
        if monotonic() - started >= budget_seconds:
            break
        attempted += 1
        try:
            r = capture(pair=pair, altname=alias, outdir=capture_dir)
            if r.get("status") != "CLOSED_KRAKEN_1M_SNAPSHOT_SAVED" or not r.get("count"):
                raise ValueError("no durable source capture")
            captured += 1
        except Exception:
            failed += 1
    return {"tracked_pairs": len(pairs), "due_pairs": len(due), "captured_pairs": captured,
            "failed_pairs": failed, "deferred_pairs": len(due) - attempted,
            "unknown_candidate_sources": source_unknown,
            "coverage_complete_not_proven": True}


def quote_capture_observer(capture_dir):
    """Write bounded immutable quote evidence alongside existing native captures."""
    import shutil
    checked = False
    def record(row):
        nonlocal checked
        if not checked:
            if shutil.disk_usage(capture_dir).free < 1024**3:
                raise OSError("Optional quote capture deferred for disk reserve")
            checked = True
        raw = (json.dumps(row, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n").encode()
        target = capture_dir / (hashlib.sha256(raw).hexdigest() + ".quote")
        publish_immutable_bytes(target, raw, conflict_message="Immutable quote digest collision")

    return record


_LAST_CLOSED_QUOTE_PAIR = None


def _observe_closed_positions(*, inv, series_id, capture_dir, ticker,
                              clock_now, max_quote_age_seconds, observer, monotonic, deadline,
                              quote_cache=None,context_reader=None,execution_contract=None):
    """Reuse verified open quotes; rotate additional pairs within the same budget."""
    global _LAST_CLOSED_QUOTE_PAIR
    now = clock(clock_now())
    from paper_evaluator.v3_paper_minipc_closed_1m_capture_v1 import original_capture_catalog
    catalog = original_capture_catalog(capture_dir)
    horizon_hours = 12 if catalog is not None and catalog.recent_since is not None else 72
    groups = defaultdict(list)
    for cid in sorted(inv["closed"]):
        if monotonic() >= deadline:
            return
        rows = inv["by"][cid]
        fill = _one(rows, "PAPER_FILL")
        terminal = _one(rows, "PAPER_EXIT")
        if not (clock(terminal["known_at_utc"]) < now <= clock(terminal["known_at_utc"]) + timedelta(hours=horizon_hours, minutes=1)):
            continue
        try:
            source = candidate_capture(capture_dir, series_id, cid, fill["pair"], fill["event_time_utc"])
            # The signed owner lock and position_inventory have already
            # verified this exact CLOSED original and its position arithmetic.
            # The open-position trade planner must not approve closed trades.
            # This observer only writes a public quote, never a trade receipt.
            groups[fill["pair"], source["altname"]].append(cid)
        except Exception:
            continue
    cached = quote_cache or {}
    missing = [key for key in groups if key not in cached or
               not 0 <= (now-cached[key]["observed_at"]).total_seconds() <= max_quote_age_seconds]
    # A clock modulo can repeatedly select the same pair when cycle length
    # aligns with the number of pairs. Move the cursor even after a failure.
    missing.sort()
    if missing and _LAST_CLOSED_QUOTE_PAIR is not None:
        pivot = next((i for i,key in enumerate(missing) if key > _LAST_CLOSED_QUOTE_PAIR), 0)
        missing = missing[pivot:] + missing[:pivot]
    extra = missing[:1] if inv["positions"] else missing
    for key in [key for key in groups if key not in missing] + extra:
        if monotonic() >= deadline:
            return
        pair, alias = key
        candidates = groups[key]
        try:
            if key in extra:
                _LAST_CLOSED_QUOTE_PAIR = key
                started = clock_now()
                raw = ticker(alias)
                finished = clock_now()
                quote = _quote(raw, started, finished, pair, max_quote_age_seconds)
            else:
                quote = cached[key]
                finished = clock_now()
            age = (clock(finished)-quote["observed_at"]).total_seconds()
            if not 0 <= age <= max_quote_age_seconds:
                continue
            comparison=None
            if context_reader is not None and monotonic()<deadline:
                try:
                    from paper_evaluator.rule_based_paper_decision_v1 import economic_context_witness
                    ctx=context_reader(pair) or {}
                    finished=clock_now()
                    if 0<=(clock(finished)-quote["observed_at"]).total_seconds()<=max_quote_age_seconds:
                        comparison={"kind":"R7_MARKET_ONLY_COMPARISON_INPUT_V1","status":"CAPTURED",
                            "economic_context":economic_context_witness(ctx,pair),
                            "exit_policy":execution_contract["exit_policy"] if execution_contract else None,
                            "stage2_policy_template":execution_contract["stage2_policy"] if execution_contract else None,
                            "pending_trade_acks":len(inv["pending_trade_event_ids"])}
                except (ValueError,TypeError,KeyError,AttributeError,OverflowError,OSError,RecursionError):
                    pass
            if not 0<=(clock(finished)-quote["observed_at"]).total_seconds()<=max_quote_age_seconds:
                continue
            for cid in candidates:
                if monotonic()>=deadline:
                    return
                try:
                    record={"kind": "R7_ACCEPTED_SWEEP_QUOTE_V1", "series_id": series_id,
                            "candidate_id": cid, "pair": pair, "at_utc": finished,
                            "observed_at_utc": quote["observed_at"].isoformat(),
                            "bid": quote["bid"], "ask": quote["ask"]}
                    if comparison is not None:
                        record["comparison_input"]=comparison
                        if len(json.dumps(record,sort_keys=True,separators=(",",":"),allow_nan=False).encode())>=4096:
                            record.pop("comparison_input")
                    observer(record)
                except Exception:
                    continue
        except Exception:
            continue


# One prospectively selected non-invested comparison case per existing owner.
# This is only a bounded quote/candle observation, never a simulated live trade.
_COMPARISON_COHORT = {}


def observe_comparison_candidate(*, inv, series_id, scope, execution_contract,
                                 context_reader, observer, clock_now, deadline, monotonic):
    if context_reader is None or observer is None or monotonic()>=deadline:
        return None
    now=clock(clock_now())
    key=(series_id,str(scope))
    active=_COMPARISON_COHORT.get(key)
    if active and (active[2]<=now or active[0] not in inv["by"]):
        active=None
    if active is None:
        candidates=[]
        for cid in inv["research_pending"]:
            if monotonic()>=deadline:
                return None
            if cid in inv["positions"] or cid in inv["closed"]:
                continue
            for row in inv["by"][cid]:
                if row["phase"]!="P4_VALIDATION" or row["result"] not in ("REJECT","WAIT"):
                    continue
                at=clock(row["known_at_utc"])
                if (0<=(now-at).total_seconds()<=60 and
                        row["data"].get("market_phase_evidence",{}).get("comparison_input",{}).get("status")=="CAPTURED"):
                    candidates.append((at,cid,row["pair"]))
        if not candidates:
            return None
        at,cid,pair=min(candidates)
        active=(cid,pair,at+timedelta(hours=72))
        _COMPARISON_COHORT.clear()
        _COMPARISON_COHORT[key]=active
    cid,pair,_=active
    if monotonic()>=deadline:
        return cid
    try:
        from paper_evaluator.rule_based_paper_decision_v1 import economic_context_witness
        ctx=context_reader(pair) or {}
        raw=ctx.get("comparison_market_quote")
        at=clock_now()
        if raw is None or monotonic()>=deadline:
            return cid
        q=_quote(raw,at,at,pair,15)
        record={"kind":"R7_ACCEPTED_SWEEP_QUOTE_V1","series_id":series_id,
            "candidate_id":cid,"pair":pair,"at_utc":at,"observed_at_utc":q["observed_at"].isoformat(),
            "bid":q["bid"],"ask":q["ask"],"comparison_input":{
                "kind":"R7_MARKET_ONLY_COMPARISON_INPUT_V1","status":"CAPTURED",
                "economic_context":economic_context_witness(ctx,pair),
                "exit_policy":execution_contract["exit_policy"] if execution_contract else None,
                "stage2_policy_template":execution_contract["stage2_policy"] if execution_contract else None,
                "pending_trade_acks":len(inv["pending_trade_event_ids"])}}
        if len(json.dumps(record,sort_keys=True,separators=(",",":"),allow_nan=False).encode())>=4096:
            record["comparison_input"]={"kind":"R7_MARKET_ONLY_COMPARISON_INPUT_V1",
                                        "status":"OMITTED_UNVALIDATED_OR_CAPACITY"}
        observer(record)
    except (ValueError,TypeError,KeyError,AttributeError,OverflowError,OSError,RecursionError):
        pass
    return cid


def run_position_sweep(*, series_id: str, journal: Path, capture_dir: Path, ack_file: Path,
                       clock_now: Callable, ticker: Callable, capture: Callable,
                       authorize_candidate: Callable, _capability=None,
                       max_quote_age_seconds: int = 60, capture_budget_seconds: float = 10.0,
                       stage2_policies: dict | None = None, partial_policies: dict | None = None,
                       initial_budget_eur=None, exit_policies: dict | None = None, execution_contract: dict | None = None,
                       require_shared_paper_budget: bool=False, shared_budget_projection: dict | None=None, monotonic=time.monotonic,
                       quote_observer: Callable | None = None, observe_after_exit: bool = False,
                       optional_research_reservations: Path | None = None,
                       economic_market_context: Callable | None = None,
                       _local_index_observer=None, protection_recheck_only=False) -> dict:
    """One call from the existing authenticated/locked FOLLOWUP wrapper.

    All positions are attempted before any research capture. No model or Cloud
    POST; the existing ACK phase uploads immutable receipts, including after
    restart. Unknown quote/lineage blocks new intake, not other valid stops.
    """
    if _capability is not _LOCKED_SWEEP_CAPABILITY:
        raise ValueError("original locked owner required")
    if type(protection_recheck_only) is not bool:
        raise ValueError("exact protection recheck mode required")
    if protection_recheck_only:
        capture_budget_seconds = 0
    if type(max_quote_age_seconds) is not int or not 1 <= max_quote_age_seconds <= 120:
        raise ValueError("bounded technical quote age required")
    if not 0 <= capture_budget_seconds <= 30:
        raise ValueError("bounded research time required")
    if type(require_shared_paper_budget) is not bool or (shared_budget_projection is not None and not require_shared_paper_budget):
        raise ValueError("exact shared Paper budget mode required")
    if require_shared_paper_budget and initial_budget_eur is not None:
        raise ValueError("fixed budget forbidden in shared budget mode")
    inv = position_inventory(journal, series_id, ack_file,
        **({"_local_index_observer": _local_index_observer} if _local_index_observer is not None else {}))
    if execution_contract is not None:
        if initial_budget_eur is not None or any(x is not None for x in (exit_policies,stage2_policies,partial_policies)):
            raise ValueError("cannot combine approved contract and injected policy")
        execution_contract=validate_position_execution_contract(execution_contract,series_id,execution_contract.get("strategy_fingerprint_sha256"))
        initial_budget_eur=execution_contract["initial_budget_eur"]
        exit_policies,stage2_policies=execution_policies(inv,execution_contract,clock_now())
    if require_shared_paper_budget:
        # Budget projection is independently read under the original lock.
        # Ignore the historical amount in a separately authorized strategy packet.
        initial_budget_eur=None
    def live_budget():
        if not isinstance(shared_budget_projection,dict): return None
        return shared_paper_budget({"paper_budget":shared_budget_projection,
            "series_id":series_id,"status":"active","observed_at_utc":shared_budget_projection.get("read_at")},series_id,clock_now())
    def account(inventory):
        b=live_budget() if require_shared_paper_budget else None
        amount=(None if b is None else b["amount_eur"]) if require_shared_paper_budget else initial_budget_eur
        a=financial_snapshot(inventory,amount)
        if require_shared_paper_budget:
            a["paper_budget"]=b
            a["configured_paper_budget_eur"]=amount
            a["initial_budget_eur"]=None  # adjustable budget is not historical opening capital
        return a
    if inv["acked_without_local"]:
        # A lost local receipt could be a close or a Stage2 fill. Do not
        # infer exposure or repeat a trade from an incomplete journal.
        return {"kind": "V3_NATIVE_POSITION_PROTECTION_CANDIDATE_V1", "series_id": series_id,
                "checked_at_utc": clock_now(), "positions": [],
                "position_checks_complete": False, "new_intake_allowed_before_recheck": False,
                "open_positions_after": None, "conflicts": {"journal": "ACK_WITHOUT_LOCAL_RECEIPT"},
                "acked_without_local_count": len(inv["acked_without_local"]),
                "pending_trade_acks": len(inv["pending_trade_event_ids"]), "new_receipts": 0,
                "accounting": account(inv),
                "research": {"status": "SKIPPED_INCOMPLETE_JOURNAL"},
                "paper_only": True, "orders": False, "real_money_actions": False}
    results, cache, eligible = [], {}, []
    decision_quotes = {}
    comparison_traces = {}
    comparison_sweep_key = None
    verified_aliases = {}
    # Only independently supplied, reconciled starting capital may fund an
    # additional optional buy. Never recycle unacknowledged sale proceeds.
    spendable = account(inv)["spendable_cash_eur"]
    initial_spendable = spendable
    new_receipts = 0
    strategy_effective = execution_contract is None or clock(clock_now())>=clock(execution_contract["effective_from_utc"])
    strategy_complete = strategy_effective
    strategy_authority_ok = strategy_effective
    optional_strategy_pending = set()

    def commit_trade(p, state, receipt):
        nonlocal new_receipts, spendable
        status, _ = store_receipt_explicitly(journal, receipt)
        new_receipts += status == "IMMUTABLE_NEW_RECEIPT"
        phase = receipt["phase"]
        state.update(status={"PAPER_EXIT": "CLOSED_LOCAL_ACK_PENDING", "PAPER_STAGE2": "STAGE2_LOCAL_ACK_PENDING",
                             "PAPER_PARTIAL_EXIT": "PARTIAL_LOCAL_ACK_PENDING", "PAPER_STOP_UPDATE": "PROTECTION_LOCAL_ACK_PENDING"}[phase],
                     remaining_qty=receipt["data"]["position_remaining_qty"], pending_trade_ack=state["pending_trade_ack"] + 1)
        if phase == "PAPER_STAGE2":
            spendable -= receipt["data"]["paper_stage2_qty"]*receipt["data"]["paper_stage2_fill_eur"]+receipt["data"]["paper_stage2_fee_eur"]
            state["stage2_status"] = "FILLED"
        elif phase == "PAPER_PARTIAL_EXIT" and p["stage2"] is None:
            state["stage2_status"] = "CANCELLED_AFTER_PARTIAL"
        elif phase == "PAPER_STOP_UPDATE":
            state["stop_eur"] = receipt["data"]["validated_stop_eur"]
            if p["stage2"] is None: state["stage2_status"] = "CANCELLED_AFTER_PROTECTION"

    def correlated_risk(p):
        return math.fsum(max(0.,other["cost"]-other["qty"]*other["stop"]*(1-SLIPPAGE)*(1-FEE))
                         for other in inv["positions"].values()
                         if other is not p and other["fill"]["pair"]==p["fill"]["pair"])

    def fresh(q, at):
        return 0 <= (clock(at) - q["observed_at"]).total_seconds() <= max_quote_age_seconds

    # First pass: ALL hard stops before any optional new exposure, even if a
    # later coin has a stale quote or a breached stop. Each valid stop may
    # execute independently of another position's failed price check.
    for cid, p in sorted(inv["positions"].items(), key=lambda kv: (kv[1]["fill"]["known_at_utc"], kv[0])):
        f = p["fill"]
        state = {"candidate_id": cid, "pair": f["pair"], "remaining_qty": p["qty"],
                 "stop_eur": p["stop"], "stage2_status": _stage2_state(p, clock(clock_now())),
                 "pending_trade_ack": len(p["pending_trade_ack"]), "checked_at_utc": clock_now(),
                 "last_valid_quote_at_utc": None, "status": "UNKNOWN"}
        try:
            candidate = candidate_capture(capture_dir, series_id, cid, f["pair"], f["event_time_utc"])
            gate = authorize_candidate(candidate)
            if gate.get("can_tick") is not True:
                raise ValueError("original entry lineage not authorized for protection")
            key = (f["pair"], candidate["altname"])
            verified_aliases[cid]=candidate["altname"]
            q = cache.get(key)
            if q is None or not fresh(q, clock_now()):
                start = clock_now(); raw = ticker(candidate["altname"]); finish = clock_now()
                q = _quote(raw, start, finish, f["pair"], max_quote_age_seconds)
                cache[key] = q
            decision_at = clock_now()
            if not fresh(q, decision_at):
                raise ValueError("quote stale at decision")
            r = _trade_receipt(p, q, decision_at)
            if quote_observer is not None:
                decision_quotes[cid] = (f["pair"], decision_at, q)
                if comparison_sweep_key is None:
                    comparison_sweep_key=decision_at
                comparison_traces[cid]={
                    "kind":"R7_POSITION_COMPARISON_INPUT_V1","status":"CAPTURED",
                    "sweep_key":comparison_sweep_key,"position_count":len(inv["positions"]),
                    "initial_spendable_eur":initial_spendable,
                    "pending_trade_acks":len(inv["pending_trade_event_ids"]),
                    "hard_stop_at_utc":decision_at,"quote_received_at_utc":q["received_at"].isoformat(),
                    "hard_stop_result":r["phase"] if r else "HOLD",
                    "exit_policy":(exit_policies or {}).get(cid),
                    "partial_policy":(partial_policies or {}).get(cid),
                    "stage2_policy":(stage2_policies or {}).get(cid)}
            state.update(checked_at_utc=decision_at, last_valid_quote_at_utc=q["observed_at"].isoformat(),
                         bid_eur=q["bid"], stage2_status=_stage2_state(p, clock(decision_at)), status="HOLD_VALID")
            if r is not None:
                commit_trade(p, state, r)
            else:
                eligible.append((cid, p, q, state))
        except Exception as exc:
            spendable = None
            state.update(status="POSITION_CHECK_UNKNOWN", failure_class=type(exc).__name__)
        results.append(state)

    # Second pass: optional risk-reducing partial sales, after all hard stop
    # attempts. Existing policy and individual ACK requirements still apply.
    global _LAST_STRATEGY_FIRST
    # Quote freshness, not a rigid shared analysis budget, determines the
    # available window. Reserve the actual bounded scanner preparation read
    # (including its Kraken slot) instead of the unrelated default HTTP timeout.
    from paper_evaluator.evaluate import KRAKEN_PUBLIC_SLOT_WAIT_SECONDS, http_json
    from paper_evaluator.v3_paper_native_scanner_input_v1 import PUBLIC_READ_RESERVE_SECONDS
    from urllib.parse import urlencode
    margin = min((max_quote_age_seconds - (clock(clock_now())-q["observed_at"]).total_seconds()
                  for _, _, q, _ in eligible), default=0.0)
    analysis_deadline = monotonic() + max(0, margin - PUBLIC_READ_RESERVE_SECONDS - 2)
    # Identical pair/minute windows in one sweep consume the same original
    # evidence. Reuse only an already authenticated, earlier observation;
    # never refresh its timestamp or reuse it between sweeps.
    assembled_paths = {}
    position_contexts = {}
    from paper_evaluator.successor_coin_entry_evidence_v1 import (
        retain_native_position_pairs, refresh_native_position_15m, native_closed_15m_horizons)
    retain_native_position_pairs({p["fill"]["pair"] for p in inv["positions"].values()})
    aggregate_read_used=False
    active_horizon_keys={(series_id,str(journal),p["fill"]["pair"]) for p in inv["positions"].values()}
    for key in list(_POSITION_HORIZON_MEMORY):
        if key not in active_horizon_keys:
            _POSITION_HORIZON_MEMORY.pop(key,None)
    # Each sweep advances the first analysis in actual processing order.
    # A slow analysis may use remaining safe slack, but cannot always be
    # first (including multiple sweeps within the same wall-clock minute).
    ids = [cid for cid, _, _, _ in eligible]
    scope = (series_id, str(journal))
    previous = _LAST_STRATEGY_FIRST
    offset = ((ids.index(previous[1]) + 1) % len(ids)
              if ids and previous and previous[0] == scope and previous[1] in ids else 0)
    analysis_order = eligible[offset:] + eligible[:offset]
    if analysis_order and not protection_recheck_only:
        _LAST_STRATEGY_FIRST = (scope, analysis_order[0][0])
    for cid, p, q, state in analysis_order:
        policy = (partial_policies or {}).get(cid)
        strategy = (exit_policies or {}).get(cid)
        trace=comparison_traces.get(cid)
        if policy is None and strategy is None:
            if trace is not None: trace["strategy_mode"]="NO_POLICY"
            continue
        # Signature/lineage errors are not optional market-data gaps.
        if strategy is not None:
            try:
                _validated_strategic_policy(p, clock_now(), strategy)
            except Exception as exc:
                strategy_authority_ok = strategy_complete = False
                optional_strategy_pending.add(cid)
                state.update(strategy_status="STRATEGIC_POLICY_INTEGRITY_HOLD", strategy_failure_class=type(exc).__name__)
                continue
        if protection_recheck_only:
            state["strategy_status"] = "STRATEGIC_ANALYSIS_ALREADY_ATTEMPTED_THIS_CYCLE"
            optional_strategy_pending.add(cid)
            strategy_complete = False
            continue
        try:
            decision_at = clock_now()
            if not fresh(q, decision_at):
                raise ValueError("quote stale before optional partial")
            if strategy is not None:
                pair=p["fill"]["pair"]
                ctx={}
                if economic_market_context is not None and monotonic()<analysis_deadline:
                    if pair not in position_contexts:
                        try:
                            position_contexts[pair]=dict(economic_market_context(pair) or {})
                        except (OSError,ValueError,TypeError,KeyError,OverflowError,AttributeError):
                            position_contexts[pair]={}
                        position_contexts[pair].update(economic_inventory_context(inv,pair,clock_now()))
                    ctx=dict(position_contexts[pair])
                    decision_at=clock_now()
                    if not fresh(q,decision_at): raise ValueError("quote stale after cached context")
                if ctx:
                    state["market_phase_evidence"]=position_source_review(p,q,decision_at,ctx)
                required = max(strategy["atr_period"], strategy["momentum_period"])+1
                first = clock(p["fill"]["known_at_utc"])
                first_minute = first.replace(second=0, microsecond=0)
                if first_minute < first:
                    first_minute += timedelta(minutes=1)
                if clock(decision_at) < first_minute + timedelta(minutes=required):
                    if trace is not None:
                        trace.update(strategy_mode="WARMUP",strategy_at_utc=decision_at)
                    growth=False
                    floor=strategic_net_cost_floor(p,q,decision_at,strategy)
                    stage=(stage2_policies or {}).get(cid)
                    stage_ready=(adaptive_position(p) is not None and state["stage2_status"]=="PENDING"
                                 and q["bid"]>=p["trigger"] and stage is not None)
                    if trace is not None:
                        trace.update(strategy_at_utc=decision_at,economic_context=ctx)
                    if stage_ready:
                        tm=clock(decision_at)
                        state["market_phase_evidence"]={**(state.get("market_phase_evidence") or position_source_review(p,q,decision_at,ctx)),"regime":"WARMUP"}
                        amount=adaptive_stage2_notional(p,q,tm,stage,spendable=spendable,evidence=state["market_phase_evidence"],correlated_risk_eur=correlated_risk(p))
                        growth=(amount>0 and new_receipts==0 and not inv["pending_trade_event_ids"]
                                and stage2_economics(p,q,tm,stage,notional_eur=amount) is not None)
                        if trace is not None:
                            trace.update(warmup_stage2_economic_candidate=growth)
                    if growth:
                        floor=None
                    elif floor is not None and economic_market_context is not None:
                        floor=strategic_net_cost_floor(p,q,decision_at,strategy,economic_context=ctx)
                    if floor is not None:
                        commit_trade(p,state,floor)
                        state.update(strategy_status="TIGHTEN",market_phase_evidence={**state.get("market_phase_evidence",{}),**floor["data"]["market_phase_evidence"]})
                        continue
                    state["strategy_status"] = "STRATEGIC_WARMUP_STAGE2_REVIEW_READY" if growth else "STRATEGIC_WARMUP_PENDING"
                    optional_strategy_pending.add(cid)
                    strategy_complete = False
                    continue
                if monotonic() >= analysis_deadline:
                    state["strategy_status"] = "STRATEGIC_ANALYSIS_DEFERRED_PROTECTION_WINDOW"
                    optional_strategy_pending.add(cid)
                    strategy_complete = False
                    continue
                from paper_evaluator.v3_paper_minipc_closed_1m_capture_v1 import assemble
                # Enforce the existing analysis time budget inside the full
                # integrity-checked scan; never use incomplete evidence.
                n=max(strategy["atr_period"],strategy["momentum_period"],240)+CAPTURE_CADENCE_MINUTES+3
                begin=max(clock(p["fill"]["known_at_utc"]),clock(decision_at)-timedelta(minutes=n))
                # Only whole closed minutes at or after begin are eligible.
                minute=begin.replace(second=0,microsecond=0)
                if minute < begin:
                    minute += timedelta(minutes=1)
                key=(p["fill"]["pair"],minute)
                if key not in assembled_paths:
                    assembled_paths[key]=assemble(snapshots=capture_dir,pair=p["fill"]["pair"],entry_at_utc=minute.isoformat(),observed_at_utc=decision_at,max_live_capture_lag_minutes=CAPTURE_LAG_MINUTES,deadline=analysis_deadline,monotonic=monotonic)
                path=assembled_paths[key]
                horizon_key=(series_id,str(journal),p["fill"]["pair"])
                prior_path=_POSITION_HORIZON_MEMORY.get(horizon_key)
                memo,path=reuse_witnessed_position_horizons(prior_path,path,pair=p["fill"]["pair"])
                if memo is not None:
                    _POSITION_HORIZON_MEMORY[horizon_key]=memo
                decision_at=clock_now()
                if monotonic() >= analysis_deadline or not fresh(q,decision_at): raise ValueError("optional protection window or quote age exceeded")
                # A position is not dependent on another scanner review of
                # its pair. The existing native 15m cache is replenished only
                # with safe slack, after ALL hard stops and short-path work.
                # One aggregate request per sweep at most; the owner also
                # deduplicates per pair/15m bucket, sharing entry's cache.
                pair=p["fill"]["pair"]
                cached=native_closed_15m_horizons(pair,clock(clock_now()))
                if cached:
                    ctx["native_closed_15m_horizons"]=cached
                if (economic_market_context is not None and not aggregate_read_used
                        and not (cached and "4320" in cached["horizons"])
                        and analysis_deadline-monotonic()>KRAKEN_PUBLIC_SLOT_WAIT_SECONDS+5):
                    def small_aggregate_read(alt,since):
                        nonlocal aggregate_read_used
                        aggregate_read_used=True
                        return http_json("https://api.kraken.com/0/public/OHLC?"+urlencode(
                            {"pair":alt,"interval":15,"since":since}),timeout=3)
                    refreshed=refresh_native_position_15m(pair,verified_aliases[cid],
                        clock=lambda:clock(clock_now()),loader=small_aggregate_read)
                    if refreshed:
                        ctx["native_closed_15m_horizons"]=refreshed
                decision_at=clock_now()
                if not fresh(q,decision_at) or monotonic()>=analysis_deadline:
                    raise ValueError("optional market context exhausted protection budget")
                if trace is not None:
                    path_rows=path["closed_bars"]
                    trace.update(strategy_mode="ANALYZED",strategy_at_utc=decision_at,
                        path={"captured_at_utc":path["captured_at_utc"],"count":len(path_rows),
                              "first":path_rows[0]["start_at_utc"] if path_rows else None,
                              "last":path_rows[-1]["start_at_utc"] if path_rows else None},
                        economic_context=ctx)
                result=strategic_protection(p,q,decision_at,strategy,path,
                    **({"economic_context":ctx} if ctx else {}))
                state["strategy_status"]=result["status"]
                if "evidence" in result: state["market_phase_evidence"]={**state.get("market_phase_evidence",{}),**result["evidence"]}
                r=result.get("receipt")
                if result["status"] not in ("HOLD","TIGHTEN","PARTIAL","EXIT"):
                    optional_strategy_pending.add(cid)
                    strategy_complete=False
            else:
                if trace is not None:
                    trace.update(strategy_mode="PARTIAL_ONLY",strategy_at_utc=decision_at)
                r = _trade_receipt(p, q, decision_at, partial_policy=policy)
        except Exception as exc:
            optional_strategy_pending.add(cid)
            strategy_complete=False
            # The old class alone cannot distinguish a genuine candle conflict
            # from the local analysis budget or a policy lineage error.
            tb=exc.__traceback__
            while tb is not None and tb.tb_next is not None:
                tb=tb.tb_next
            site=None if tb is None else {"file":Path(tb.tb_frame.f_code.co_filename).name,
                                         "function":tb.tb_frame.f_code.co_name,"line":tb.tb_lineno}
            if strategy is None:
                strategy_authority_ok = False
            state.update(strategy_status="STRATEGIC_EVIDENCE_UNKNOWN", strategy_failure_class=type(exc).__name__,
                         strategy_failure_site=site)
            continue
        if r is not None:
            try:
                commit_trade(p,state,r)
            except Exception as exc:
                spendable=None
                strategy_complete=False
                state.update(status="POSITION_CHECK_UNKNOWN",failure_class=type(exc).__name__)

    # Third pass: Stage2 only when all protections are known and fresh, no
    # exit/partial was committed this sweep, and no existing trade ACK is due.
    # Reserve the exact additional cost immediately; no same-cycle sale credit.
    def protection_clear():
        moment = clock_now()
        return (not inv["conflicts"] and all(
            state["status"] in {"HOLD_VALID", "STAGE2_LOCAL_ACK_PENDING"} and fresh(q, moment)
            for _, _, q, state in eligible) and len(eligible) == len(results))

    stage2_allowed = not protection_recheck_only and strategy_authority_ok and new_receipts == 0 and not inv["pending_trade_event_ids"] and protection_clear()
    def stage2_priority(item):
        evidence=item[3].get("market_phase_evidence",{})
        score=evidence.get("combined_score")
        return -float(score) if type(score) in (float,int) and math.isfinite(score) else 0.
    # Allocate scarce verified cash first to the strongest currently reviewed
    # setup; protection and ACK gates remain ahead of every capital addition.
    for cid, p, q, state in sorted(eligible,key=stage2_priority):
        trace=comparison_traces.get(cid)
        if trace is not None:
            trace.update(stage2_global_gate=stage2_allowed,
                         stage2_considered_at_utc=clock_now(),spendable_before_stage2_eur=spendable)
        if state["status"] != "HOLD_VALID" or state["stage2_status"] != "PENDING":
            continue
        if q["bid"]<p["trigger"]:
            continue
        requested = (stage2_policies or {}).get(cid)
        if requested is None:
            state["stage2_status"] = "PENDING_EXECUTION_POLICY_NOT_RELEASED"
            continue
        if (not stage2_allowed or (cid in optional_strategy_pending
                and state.get("strategy_status")!="STRATEGIC_WARMUP_STAGE2_REVIEW_READY")
                or not protection_clear()):
            state["stage2_status"] = "PENDING_PROTECTION_OR_ACK_PRIORITY"
            continue
        phase_evidence=state.get("market_phase_evidence",{})
        if phase_evidence.get("combined_score",0)<0 and phase_evidence.get("regime")!="RISING":
            state["stage2_status"]="PENDING_ECONOMIC_REASSESSMENT"
            continue
        if (require_shared_paper_budget and live_budget() is None) or spendable is None or spendable <=0:
            state["stage2_status"] = "PENDING_CAPITAL_NOT_VERIFIED_OR_INSUFFICIENT"
            continue
        try:
            decision_at = clock_now()
            if not fresh(q, decision_at):
                raise ValueError("quote stale before optional Stage2")
            if trace is not None:
                trace["stage2_at_utc"]=decision_at
            notional=adaptive_stage2_notional(p,q,clock(decision_at),requested,spendable=spendable,evidence=phase_evidence,correlated_risk_eur=correlated_risk(p))
            if notional<=0 or spendable<notional*(1+FEE):
                state["stage2_status"]="PENDING_ECONOMIC_OR_CAPITAL_SIZE_NOT_EXECUTABLE"
                continue
            if trace is not None: trace["stage2_notional_eur"]=notional
            r = _trade_receipt(p, q, decision_at, stage2_policy=requested,
                               stage2_notional=notional if adaptive_position(p) is not None else None)
            if r is not None:
                commit_trade(p, state, r)
            else:
                state["stage2_status"]="PENDING_SIGNED_PRICE_OR_POSITION_RISK_LIMIT"
        except Exception as exc:
            spendable = None
            stage2_allowed = False
            state.update(status="POSITION_CHECK_UNKNOWN", failure_class=type(exc).__name__)
    # Reconstruct after any durable write to detect interrupted/contradictory
    # trade state rather than treating an exception as an acknowledged fill.
    # No effect and no uncertain write: reuse the original validated inventory.
    # Otherwise re-fold, even if an interrupted write did not increment the count.
    after = (position_inventory(journal, series_id, ack_file)
             if new_receipts or any(r["status"] == "POSITION_CHECK_UNKNOWN" for r in results) else inv)
    complete = not inv["conflicts"] and not after["conflicts"] and all(
        r["status"] in {"HOLD_VALID", "CLOSED_LOCAL_ACK_PENDING", "STAGE2_LOCAL_ACK_PENDING", "PARTIAL_LOCAL_ACK_PENDING", "PROTECTION_LOCAL_ACK_PENDING"} for r in results)
    checks_at_decision_complete = complete
    moment = clock(clock_now())
    # A slow sweep must not call every old quote current. No fabricated freshness.
    complete = complete and all(r["last_valid_quote_at_utc"] is not None and
        0 <= (moment - clock(r["last_valid_quote_at_utc"])).total_seconds() <= max_quote_age_seconds
        for r in results if r["remaining_qty"] > 0)
    research = {"status": "SKIPPED_PROTECTION_PRIORITY", "coverage_complete_not_proven": True}
    # Do not spend the remaining protection freshness window on optional
    # history. Retain the original capture cadence and public limiter.
    quote_margin = min((max_quote_age_seconds - (moment - clock(r["last_valid_quote_at_utc"])).total_seconds()
                        for r in results if r["remaining_qty"] > 0 and r["last_valid_quote_at_utc"] is not None),
                       default=float("inf"))
    research_deadline = monotonic() + min(capture_budget_seconds, max(0, quote_margin-20))
    observation_failures = 0
    if quote_observer is not None:
        for state in results:
            cid = state["candidate_id"]
            if cid not in decision_quotes or state["status"] == "POSITION_CHECK_UNKNOWN":
                continue
            pair, at, quote = decision_quotes[cid]
            try:
                record={"kind": "R7_ACCEPTED_SWEEP_QUOTE_V1", "series_id": series_id,
                        "candidate_id": cid, "pair": pair, "at_utc": at,
                        "observed_at_utc": quote["observed_at"].isoformat(),
                        "bid": quote["bid"], "ask": quote["ask"]}
                # Existing observer only, after all protective decisions.
                # Preserve exact time, actual evaluated context and signed
                # policy; reference existing captured bars rather than duplicate
                # them. Optional capacity failures keep the original quote.
                trace=comparison_traces[cid]
                trace.update(final_status=state["status"],stage2_status=state["stage2_status"],
                             strategy_status=state.get("strategy_status"))
                try:
                    from paper_evaluator.rule_based_paper_decision_v1 import economic_context_witness
                    if "economic_context" in trace:
                        trace["economic_context"]=economic_context_witness(trace["economic_context"],pair)
                    record["comparison_input"]=trace
                    if len(json.dumps(record,sort_keys=True,separators=(",",":"),allow_nan=False).encode())>=4096:
                        raise ValueError("comparison quote capacity")
                except (ValueError,TypeError,KeyError,AttributeError,OverflowError,RecursionError):
                    record["comparison_input"]={"kind":"R7_POSITION_COMPARISON_INPUT_V1",
                                                "status":"OMITTED_UNVALIDATED_OR_CAPACITY"}
                quote_observer(record)
            except Exception:
                # The optional observer must never overturn the completed protection sweep.
                observation_failures += 1
    if complete and quote_observer is not None and observe_after_exit and capture_budget_seconds > 0:
        try:
            _observe_closed_positions(inv=after, series_id=series_id, capture_dir=capture_dir,
                                      ticker=ticker,
                                      clock_now=clock_now, max_quote_age_seconds=max_quote_age_seconds,
                                      observer=quote_observer, monotonic=monotonic,
                                      deadline=min(research_deadline, monotonic()+capture_budget_seconds/2),
                                      quote_cache=cache,context_reader=economic_market_context,execution_contract=execution_contract)
        except Exception:
            observation_failures += 1
    # The same bounded budget is shared: real trade observation precedes
    # bulk capture. Neither an optional failure nor a slow capture can erase
    # an already-persisted decision quote.
    comparison_candidate=None
    # Reuse the already available public WS snapshot after protection, in the
    # existing optional budget. No new HTTP reads and at most one extra quote.
    if complete and observe_after_exit and monotonic()<research_deadline:
        comparison_candidate=observe_comparison_candidate(inv=after,series_id=series_id,
            scope=journal,execution_contract=execution_contract,context_reader=economic_market_context,
            observer=quote_observer,clock_now=clock_now,deadline=research_deadline,monotonic=monotonic)
    remaining = research_deadline - monotonic()
    if complete and remaining > 0:
        try:
            research = _research_capture(inv=after, series_id=series_id, capture_dir=capture_dir, capture=capture,
                                         clock_now=clock_now, budget_seconds=remaining,
                                         monotonic=monotonic,comparison_candidate=comparison_candidate)
        except Exception as exc:
            research = {"status": "RESEARCH_CAPTURE_UNKNOWN", "failure_class": type(exc).__name__,
                        "coverage_complete_not_proven": True}
    # Optional closures share the existing research deadline, after actual
    # position protection and quote/candle observations. Never add another
    # phase, remote read or ACK round for historical research alone.
    if optional_research_reservations is not None:
        try:
            quote_margin = all(r["remaining_qty"] == 0 or (
                r["last_valid_quote_at_utc"] is not None and
                0 <= (clock(clock_now()) - clock(r["last_valid_quote_at_utc"])).total_seconds()
                <= max_quote_age_seconds - 2) for r in results)
            if complete and quote_margin and monotonic() < research_deadline:
                research["optional_horizons"] = _finalize_expired_pre_model_research(
                    inventory=after, series_id=series_id, journal=journal,
                    model_reservations=optional_research_reservations, clock_now=clock_now,
                    deadline=min(research_deadline, monotonic() + 1), monotonic=monotonic)
            else:
                research["optional_horizons"] = {"status": "DEFERRED_PROTECTION_PRIORITY",
                    "new_local_final_horizons": 0, "research_pending_candidates": len(after["research_pending"]),
                    "horizons": None}  # No redundant full journal scan after the budget expires.
        except Exception as exc:
            research["optional_horizons"] = {"status": "DEFERRED_" + type(exc).__name__.upper(),
                "new_local_final_horizons": 0}
    final = clock(clock_now())
    complete = complete and all(r["last_valid_quote_at_utc"] is not None and
        0 <= (final - clock(r["last_valid_quote_at_utc"])).total_seconds() <= max_quote_age_seconds
        for r in results if r["remaining_qty"] > 0)
    # An unacknowledged terminal is NOT a reason to perform it again. The
    # original ACK mechanism will reconcile it; intake waits for trade ACKs.
    trade_pending = len(after["pending_trade_event_ids"])
    accounting=account(after)
    cash=accounting["spendable_cash_eur"]
    budget_ready=not require_shared_paper_budget or (cash is not None and cash>=.01*(1+FEE))
    possible_cash = accounting["available_cash_eur"]
    after_ack_ready = (complete and strategy_authority_ok and trade_pending > 0
                       and accounting["complete"] is True
                       and (not require_shared_paper_budget or
                            (possible_cash is not None and possible_cash >= .01*(1+FEE))))
    intake_reason = ("POSITION_PROTECTION_NOT_COMPLETE_INTAKE_HELD" if not complete else
                     "POSITION_STRATEGY_AUTHORIZATION_HOLD" if not strategy_authority_ok else
                     "POSITION_TRADE_ACK_PENDING" if trade_pending else
                     "POSITION_BUDGET_UNVERIFIED" if require_shared_paper_budget and cash is None else
                     "POSITION_CAPITAL_EXHAUSTED" if not budget_ready else None)
    return {"kind": "V3_NATIVE_POSITION_PROTECTION_CANDIDATE_V1", "series_id": series_id,
            "checked_at_utc": final.isoformat(), "positions": results,
            "position_checks_complete": complete, "strategy_checks_complete": strategy_complete,
            "position_checks_at_decision_complete": checks_at_decision_complete,
            "strategy_authority_verified": strategy_authority_ok,
            **({"protection_recheck_only": True} if protection_recheck_only else {}),
            "new_intake_allowed_before_recheck": complete and strategy_authority_ok and trade_pending == 0 and budget_ready,
            "new_intake_requires_ack_recheck": after_ack_ready, "intake_block_reason": intake_reason,
            "strategy_optional_pending_count": len(optional_strategy_pending),
            "open_positions_after": len(after["positions"]), "conflicts": after["conflicts"],
            "pending_trade_acks": trade_pending, "new_receipts": new_receipts,
            "research": research, "accounting": accounting,
            **({"quote_observation_failures": observation_failures} if quote_observer is not None else {}),
            "paper_only": True, "orders": False, "real_money_actions": False}
