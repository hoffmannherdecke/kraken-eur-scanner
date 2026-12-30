"""Isolated R7 integration hooks. Call observed_sweep in the existing sweep
and evaluate_aftercare from the existing aftercare callback, after journal/ACK
export and outside the protection decision. Nothing runs on import.
"""
import argparse
import hashlib
import io
import importlib
import json
import os
import runpy
import sys
import tempfile
import threading
import time
import zipfile
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from contextlib import ExitStack
from pathlib import Path
from collections import defaultdict

HERE = Path(__file__).resolve().parent
HORIZONS = (30, 60, 120, 360, 1440, 4320)
_ORIGINAL_PART_CACHE = {}
_ORIGINAL_PART_CACHE_BYTES = 0
_ORIGINAL_PART_CACHE_LIMIT = 128 * 1024 * 1024
# Verified metadata for unchanged content-addressed partitions, not a second store.
_VERIFIED_ARCHIVE_INDEX = {}
_RESTORE_VERIFIED_MANIFESTS = set()
_AFTERCARE_RESULT_CACHE = None
_ORIGINAL_ARCHIVE_CACHE_LOCK = threading.RLock()
_background_checkpoint = lambda: None


def configure_background_checkpoint(checkpoint):
    """Set only by the existing isolated economics/retention worker."""
    global _background_checkpoint
    _background_checkpoint = checkpoint


@lru_cache(maxsize=4)
def components(filename):
    return runpy.run_path(str(HERE/filename))


def observed_sweep(native, observation_dir, **kwargs):
    try:
        adapter = components("R7-Paper-Beobachtung.py")
        target = Path(observation_dir).resolve(strict=True)
        protected = [Path(kwargs[key]).resolve() for key in ("journal", "capture_dir", "ack_file")]
        if not target.is_dir() or any(target == p or p in target.parents or target in p.parents for p in protected):
            raise ValueError("Dedicated observation directory required")
        budget = 30_000
        for _ in target.glob("*.json"):
            budget -= 1
            if budget == 0:
                raise ValueError("Observation capacity exhausted")
    except Exception:
        return {**native.run_position_sweep(**kwargs), "quote_observation_status":"UNAVAILABLE"}

    def record(quote):
        nonlocal budget
        if budget <= 0:
            raise OSError("Observation capacity exhausted")
        budget -= 1
        raw = adapter["encode"](quote)
        adapter["write_once"](target/(hashlib.sha256(raw).hexdigest()+".json"),raw)

    return native.run_position_sweep(**kwargs,quote_observer=record)


def evaluate_native_aftercare(native, trial, runtime_identity, journal, ack_file,
                              observation_dir, snapshot_dir, output, horizon_minutes, *,
                              latest_only=False, original_inventory=None):
    """Call from existing aftercare after journal/ACK reconciliation. No manual export."""
    if runtime_identity["repo_sha"] != trial["source_commit"]:
        raise ValueError("Trial does not match the deployed source identity")
    series = runtime_identity["series_id"]
    ack = ack_file.read_bytes()
    current_ack_value = _ack_checkpoint(ack)
    if current_ack_value["series_id"] != series:
        raise ValueError("ACK series mismatch")
    initial_files = sorted(journal.glob("*.json"))
    with tempfile.TemporaryDirectory(prefix="r7-native-aftercare-") as directory:
        archive = Path(directory)/"native.zip"
        counts = {"journal": 0, "capture_dir": 0, "quotes": 0}
        archived = {}
        archived_ack = set()
        local_digests = {}
        with zipfile.ZipFile(archive,"w",zipfile.ZIP_DEFLATED) as z:
            if original_inventory is not None:
                inventories = ([original_inventory] if Path(original_inventory).is_file() else
                               sorted(Path(original_inventory).glob("R7-Originalbestand-*.json")))
                for inventory_manifest in inventories:
                    for name, raw in verified_original_inventory(inventory_manifest):
                        _background_checkpoint()
                        if name == "ack.json":
                            previous = json.loads(raw)
                            current = json.loads(ack)
                            if (previous["series_id"] != series or previous["revision"] != current["revision"]
                                    or not isinstance(previous.get("acked"), list)):
                                raise ValueError("Archive acknowledgement identity mismatch")
                            archived_ack.update(previous["acked"])
                            continue
                        group, leaf = name.split("/", 1)
                        if group == "journal":
                            if not leaf.endswith(".json") or json.loads(raw)["series_id"] != series:
                                continue
                        elif leaf.endswith(".quote"):
                            if json.loads(raw)["series_id"] != series:
                                continue
                            group, name = "quotes", f"quotes/{leaf}"
                        elif not leaf.endswith(".json") or json.loads(raw).get("kind") != "KRAKEN_CLOSED_1M_PATH_SNAPSHOT_V1":
                            continue
                        digest = _original_digest(raw)
                        if name in archived:
                            if archived[name] != digest:
                                raise ValueError("Conflicting original bytes across archived inventories")
                            continue
                        archived[name] = digest
                        z.writestr(name, raw)
                        counts[group] += 1
            for path in initial_files:
                _background_checkpoint()
                raw = path.read_bytes()
                local_digests[path] = _original_digest(raw)
                if json.loads(raw)["series_id"] == series:
                    name = "journal/" + path.name
                    if name in archived:
                        if archived[name] != _original_digest(raw):
                            raise ValueError("Active and archived original journal bytes differ")
                        continue
                    z.writestr(name, raw)
                    counts["journal"] += 1
            _verify_immutable_prefix(local_digests)
            _verify_ack_progress(current_ack_value, ack_file.read_bytes())
            ack_value = json.loads(ack)
            if (ack_value.get("series_id") != series or ack_value.get("revision") != current_ack_value.get("revision")
                    or not isinstance(ack_value.get("acked"), list)):
                raise ValueError("Active acknowledgement identity mismatch")
            merged_ack = sorted(set(ack_value["acked"]) | archived_ack)
            if merged_ack != sorted(set(ack_value["acked"])):
                ack_value["acked"] = merged_ack
                ack = components("R7-Paper-Beobachtung.py")["encode"](ack_value)
            z.writestr("ack.json",ack)
            z.writestr("manifest.json",json.dumps({
                "runtime":runtime_identity,"packet_position_execution_contract_count":0,
                "original_sha256":{"ack":hashlib.sha256(ack).hexdigest()},
                "journal_count":counts["journal"],"capture_count":counts["capture_dir"],
                "quote_count":counts["quotes"]}))
        return evaluate_aftercare(native,trial,archive,observation_dir,snapshot_dir,output,horizon_minutes,latest_only=latest_only,
                                  unified_retention=True)


def optional_aftercare(evaluate, *args, **kwargs):
    """Report evaluation failure independently from protection and ACK."""
    try:
        report = evaluate(*args, **kwargs)
    except Exception as error:
        return {"status":"UNAVAILABLE","failure_class":type(error).__name__}
    return {"status":"COMPLETE","report":str(report)}


def parameter_check(native, trial, envelope, series, strategy_hash, profile):
    """Check a caller-supplied execution contract structurally; issue no authorization."""
    expected = trial["exit_policies"][profile]
    validated = native.validate_position_execution_contract(envelope, series, strategy_hash)
    if validated is None or validated["exit_policy"] != expected:
        raise ValueError("Execution contract does not match the selected trial profile")
    api = components("R7-Originaldaten-Vergleich-v2.py")
    return {"profile":profile, "policy_sha256":api["fingerprint"](expected),
            "contract_sha256":api["fingerprint"](validated),
            "scope":"STRUCTURAL_CHECK_ONLY", "operator_modes":["Parameters","Notebook"]}


def retain_completed_quotes(adapter, augmented, grouped, acked, matched, output, capture_dir,
                            series, retention, now, horizon_results=None, actual_results=None):
    """Retire completed cases or permanently censored quotes after the retention deadline."""
    if not isinstance(retention, dict) or set(retention) - {"minimum_hours", "maximum_case_reports", "maximum_incomplete_hours"}:
        raise ValueError("Invalid Paper research retention configuration")
    minimum = retention["minimum_hours"]
    maximum = retention["maximum_case_reports"]
    incomplete_hours = retention.get("maximum_incomplete_hours", max(168, minimum))
    if type(incomplete_hours) is not int or not minimum <= incomplete_hours <= 1440:
        raise ValueError("Incomplete observation retention outside bounds")
    if type(minimum) is not int or not 12 <= minimum <= 720 or type(maximum) is not int or not 1 <= maximum <= 4096:
        raise ValueError("Paper research retention outside bounds")
    eligible = {}
    for case in matched["cases"]:
        cid = case["case_id"]
        records = grouped[cid]
        fills = [row for _,row in records if row["phase"] == "PAPER_FILL" and row["result"] == "PAPER_FILLED"]
        if len(fills) != 1:
            continue
        closed = [row for eid, row in records if row["phase"] == "PAPER_EXIT" and row["result"] == "CLOSED" and eid in acked]
        if len(closed) != 1:
            continue
        age = now - adapter["instant"](closed[0]["known_at_utc"])
        if age >= timedelta(hours=minimum if case["complete"] else incomplete_hours):
            eligible[cid] = case
    if not eligible:
        return
    evidence = {cid: [] for cid in eligible}
    with zipfile.ZipFile(augmented) as archive:
        for member in archive.infolist():
            if not member.filename.startswith("quotes/"):
                continue
            raw = archive.read(member)
            row = json.loads(raw)
            cid = row["candidate_id"]
            if cid in evidence:
                evidence[cid].append((Path(member.filename).name, raw))
    available = maximum - len(list(output.glob("R7-Wirkungsfall-*.json")))
    for cid, files in evidence.items():
        _background_checkpoint()
        if not files:
            continue
        if available <= 0:
            raise OSError("Economic archive case capacity reached; originals retained")
        case = eligible[cid]
        # Preserve the verified original bytes before releasing local capture space.
        # Keep journal identities and the exact ACK and relevant native candles.
        filled = next(row for _,row in grouped[cid] if row["phase"] == "PAPER_FILL"
                      and row["result"] == "PAPER_FILLED")
        first = min(adapter["instant"](row["known_at_utc"]) for _,row in grouped[cid])
        last = max(adapter["instant"](row["known_at_utc"]) for _,row in grouped[cid])
        buffer = io.BytesIO()
        journal_names = {"journal/"+eid+".json" for eid,_ in grouped[cid]}
        with zipfile.ZipFile(augmented) as original, zipfile.ZipFile(buffer,"w",zipfile.ZIP_DEFLATED) as saved:
            manifest = json.loads(original.read("manifest.json"))
            selected = []
            for name in sorted(original.namelist()):
                _background_checkpoint()
                if name in journal_names or name == "ack.json":
                    selected.append(name)
                elif name.startswith("capture_dir/"):
                    snapshot = json.loads(original.read(name))
                    if snapshot["pair"] == filled["pair"] and first <= adapter["instant"](snapshot["observed_at_utc"]) <= last+timedelta(hours=72, minutes=15):
                        selected.append(name)
            if not journal_names <= set(selected):
                raise ValueError("Incomplete original journal archive")
            for name in selected:
                saved.writestr(zipfile.ZipInfo(name),original.read(name),compress_type=zipfile.ZIP_DEFLATED)
            for name,raw in sorted(files):
                saved.writestr(zipfile.ZipInfo("quotes/"+name),raw,compress_type=zipfile.ZIP_DEFLATED)
            manifest.update(journal_count=len(journal_names),capture_count=sum(n.startswith("capture_dir/") for n in selected),
                            quote_count=len(files),byte_verified_supplemental_snapshots=sum(n.startswith("capture_dir/") for n in selected))
            saved.writestr(zipfile.ZipInfo("manifest.json"),adapter["encode"](manifest),compress_type=zipfile.ZIP_DEFLATED)
        original_bytes = buffer.getvalue()
        if len(original_bytes) > 32 * 1024 * 1024:
            raise OSError("Economic original archive capacity reached; originals retained")
        original_digest = hashlib.sha256(original_bytes).hexdigest()
        original_path = output / f"R7-Originalfall-{original_digest}.zip"
        compact = adapter["encode"]({"kind":"R7_PAPER_WIRKUNGSFALL_V1","series_id":series,
                    "trial_sha256":matched["trial_sha256"],"horizon_minutes":matched["horizon_minutes"],
                    "case":case,"retired_quote_sha256":[Path(name).stem for name,_ in files],
                    "original_archive_sha256":original_digest,"actual_case_economics":(actual_results or {}).get(cid),
                    "horizon_cases": {str(h): next((c for c in r["observations"]["cases"] if c["case_id"] == cid),None)
                                      for h,r in (horizon_results or {}).items()}})
        if len(compact) > 524288:
            raise OSError("Economic compact report capacity reached; originals retained")
        key = hashlib.sha256(compact).hexdigest()
        path = output / f"R7-Wirkungsfall-{key}.json"
        publish_report(original_path,original_bytes)
        publish_report(path,compact)
        for name, raw in files:
            quote = capture_dir / name
            if quote.is_file() and not quote.is_symlink() and quote.read_bytes() == raw:
                quote.unlink()
        available -= 1


def publish_report(path, raw):
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as handle:
        temp = Path(handle.name)
        try:
            handle.write(raw)
            handle.flush()
            os.fsync(handle.fileno())
        except BaseException:
            handle.close()
            temp.unlink(missing_ok=True)
            raise
    try:
        os.replace(temp,path)
        if path.read_bytes() != raw:
            raise OSError("Paper report readback differs from published bytes")
    finally:
        temp.unlink(missing_ok=True)


def _original_files(journal, ack_file, capture):
    files = {"ack.json": ack_file}
    for group, directory in (("journal", journal), ("capture_dir", capture)):
        if directory is None:
            continue  # optional retention selects captures by directory-entry metadata
        if not directory.is_dir() or directory.is_symlink():
            raise ValueError(f"Invalid original directory: {group}")
        files.update((f"{group}/{path.name}", path) for path in sorted(directory.iterdir())
                     if not (path.name.startswith(".v3-original-") and path.name.endswith(".tmp")))
    if any(path.is_symlink() or not path.is_file() for path in files.values()):
        raise ValueError("Regular original files required")
    return files


def _original_digest(raw):
    return hashlib.sha256(raw).hexdigest()


def _ack_checkpoint(raw):
    value = json.loads(raw)
    if not isinstance(value, dict):
        raise ValueError("Invalid ACK checkpoint")
    ids = value.get("acked")
    if (not isinstance(value.get("series_id"), str) or not isinstance(value.get("revision"), str)
            or not isinstance(ids, list) or any(not isinstance(i, str) or len(i) != 64
                or any(c not in "0123456789abcdef" for c in i) for i in ids)
            or len(ids) != len(set(ids))):
        raise ValueError("Invalid ACK checkpoint")
    return value


def _verify_ack_progress(previous, current_raw):
    current = _ack_checkpoint(current_raw)
    if (any(previous.get(key) != current.get(key) for key in ("schema", "series_id", "revision"))
            or not set(previous["acked"]) <= set(current["acked"])):
        raise ValueError("ACK checkpoint identity or monotone progress changed")
    return current


def _verify_immutable_prefix(digests):
    # Only files selected at the checkpoint must be unchanged. New immutable
    # originals are a subsequent generation, never a veto on the chosen one.
    for path, digest in digests.items():
        _background_checkpoint()
        if path.is_symlink() or not path.is_file() or _original_digest(path.read_bytes()) != digest:
            raise ValueError("Selected immutable original changed during checkpoint")


def _original_partition(output, entries):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, raw in entries.items():
            archive.writestr(zipfile.ZipInfo(name), raw, compress_type=zipfile.ZIP_DEFLATED)
    raw = buffer.getvalue()
    digest = _original_digest(raw)
    path = output / f"R7-Originalbestand-{digest}.zip"
    if path.exists():
        if path.is_symlink() or path.read_bytes() != raw:
            raise ValueError("Existing original partition differs from expected bytes")
    else:
        publish_report(path, raw)
    return {"sha256": digest, "files": {name: _original_digest(raw) for name, raw in entries.items()}}


def _verified_archive_index(target, current_ack):
    prior, ack_digests = {}, set()
    manifests = sorted(target.glob("R7-Originalbestand-*.json"))
    known = {key[0] for key in _VERIFIED_ARCHIVE_INDEX if Path(key[0]).parent == target}
    if known - {str(path) for path in manifests}:
        raise ValueError("previously verified original archive manifest is missing")
    for manifest in manifests:
        _background_checkpoint()
        raw = manifest.read_bytes()
        if manifest.is_symlink() or manifest.name != f"R7-Originalbestand-{_original_digest(raw)}.json":
            raise ValueError("Original inventory manifest digest mismatch")
        value = json.loads(raw)
        if value.get("kind") != "R7_ORIGINALBESTAND_V1" or not isinstance(value.get("parts"), list):
            raise ValueError("unsupported original inventory manifest")
        signature = []
        locations = {}
        for part in value["parts"]:
            part_sha = part["sha256"]
            if (not isinstance(part_sha, str) or len(part_sha) != 64
                    or any(ch not in "0123456789abcdef" for ch in part_sha)
                    or not isinstance(part.get("files"), dict) or len(part["files"]) > 1024):
                raise ValueError("invalid original inventory partition")
            packed = target / f"R7-Originalbestand-{part_sha}.zip"
            st = packed.stat()
            if packed.is_symlink():
                raise ValueError("Invalid original partition path")
            signature.append((part["sha256"], st.st_size, st.st_mtime_ns, st.st_ctime_ns))
            for name in part["files"]:
                if name in locations:
                    raise ValueError("duplicate original archive member")
                locations[name] = (packed, part["sha256"])
        if "ack.json" not in locations:
            raise ValueError("Original ACK missing")
        key = (str(manifest), tuple(signature), current_ack["series_id"], current_ack["revision"])
        cached = _VERIFIED_ARCHIVE_INDEX.get(key)
        if cached is None:
            records, acks = {}, set()
            native = sys.modules.get("paper_evaluator.v3_paper_position_protection_v1")
            cached_parts = []
            if native is not None:
                for part in value["parts"]:
                    packed = target / f"R7-Originalbestand-{part['sha256']}.zip"
                    cached_part = native.verified_archive_partition_metadata(packed, part["sha256"], part["files"])
                    if cached_part is None:
                        cached_parts = []
                        break
                    cached_parts.extend(cached_part)
            if cached_parts:
                # Same content-addressed partition and metadata identity was
                # independently verified by the accounting cache. Capture raw
                # bytes are not retained there and are re-read before deletion.
                members = ((name, checksum, data) for name, checksum, _, data in cached_parts)
            else:
                members = ((name, _original_digest(data), data) for name, data in verified_original_inventory(manifest))
            for name, digest, data in members:
                if name == "ack.json":
                    ack = _ack_checkpoint(data)
                    if (ack["series_id"], ack["revision"]) != (current_ack["series_id"], current_ack["revision"]):
                        raise ValueError("Archived ACK identity mismatch")
                    acks.add(digest)
                else:
                    records[name] = (digest, *locations[name])
            cached = (records, acks)
            _VERIFIED_ARCHIVE_INDEX[key] = cached
        records, acks = cached
        ack_digests.update(acks)
        for name, record in records.items():
            if name in prior and prior[name][0] != record[0]:
                raise ValueError("Archived original conflict across checkpoints")
            prior[name] = record
    return manifests, prior, ack_digests


def archive_original_inventory(journal, ack_file, capture, output, *, selected=None, ack_snapshot=None):
    """Append only new immutable originals to the existing partitioned Mistral inventory."""
    active_ack = ack_file.read_bytes() if ack_snapshot is None else ack_snapshot
    current_ack = _ack_checkpoint(active_ack)
    files = _original_files(journal, ack_file, capture) if selected is None else selected
    target = output.resolve(strict=True)
    if not target.is_dir() or any(target == p or p in target.parents or target in p.parents
                                  for p in (journal.resolve(), capture.resolve(), ack_file.resolve())):
        raise ValueError("Separate archive directory required")
    manifests, archive_index, prior_ack_digests = _verified_archive_index(target, current_ack)
    prior = {name: record[0] for name, record in archive_index.items()}
    if selected is not None and not {"journal/"+rid+".json" for rid in current_ack["acked"]} <= (set(prior) | set(files)):
        raise ValueError("selected archive ACK lacks its original journal")
    parts, entries, size = [], {}, 0
    new_originals = False
    selected_digests = {}
    limit = 16 * 1024 * 1024
    for name, path in files.items():
        _background_checkpoint()
        if name == "ack.json":
            raw = active_ack
        else:
            # Runtime selected captures with content-addressed names will be
            # checked against the exact Mistral member at deletion. No raw
            # reread of all previously archived optional files is needed here.
            if (selected is not None and name.startswith("capture_dir/")
                    and prior.get(name) == path.stem):
                continue
            with path.open("rb") as handle:
                raw = handle.read(limit + 1)
            selected_digests[path] = _original_digest(raw)
        if len(raw) > limit:
            raise ValueError(f"Original exceeds archive member limit: {name}")
        if name != "ack.json" and name in prior:
            if prior[name] != _original_digest(raw):
                raise ValueError(f"Archived original differs from active bytes: {name}")
            continue
        if name != "ack.json":
            new_originals = True
        if entries and (size + len(raw) > limit or len(entries) == 1024):
            parts.append(_original_partition(target, entries))
            entries, size = {}, 0
        entries[name] = raw
        size += len(raw)
    _verify_immutable_prefix(selected_digests)
    _verify_ack_progress(current_ack, ack_file.read_bytes())
    if not new_originals and _original_digest(active_ack) in prior_ack_digests:
        if not manifests:
            raise ValueError("Original inventory has no verifiable ACK checkpoint")
        return manifests[-1]
    if entries:
        parts.append(_original_partition(target, entries))
    manifest = components("R7-Paper-Beobachtung.py")["encode"]({
        "kind": "R7_ORIGINALBESTAND_V1", "parts": parts,
    })
    path = target / f"R7-Originalbestand-{_original_digest(manifest)}.json"
    publish_report(path, manifest)
    return path


def verified_original_inventory(manifest):
    """Read original bytes one verified partition at a time."""
    global _ORIGINAL_PART_CACHE_BYTES
    if manifest.is_dir():
        inventories = sorted(manifest.glob("R7-Originalbestand-*.json"))
        if not inventories:
            raise ValueError("Verified original inventory manifests required")
        for item in inventories:
            yield from verified_original_inventory(item)
        return
    if manifest.is_symlink() or not manifest.is_file():
        raise ValueError("Regular original inventory manifest required")
    raw = manifest.read_bytes()
    if manifest.name != f"R7-Originalbestand-{_original_digest(raw)}.json":
        raise ValueError("Original inventory manifest digest mismatch")
    inventory = json.loads(raw)
    if inventory["kind"] != "R7_ORIGINALBESTAND_V1":
        raise ValueError("Unsupported original inventory manifest")
    names = set()
    for part in inventory["parts"]:
        _background_checkpoint()
        digest = part["sha256"]
        if len(digest) != 64 or any(ch not in "0123456789abcdef" for ch in digest):
            raise ValueError("Invalid original partition digest")
        path = manifest.with_name(f"R7-Originalbestand-{digest}.zip")
        if path.is_symlink() or path.stat().st_size > 32 * 1024 * 1024:
            raise ValueError("Invalid original partition file")
        stat_result = path.stat()
        cache_key = (str(path.resolve()), digest, stat_result.st_size,
                     stat_result.st_mtime_ns, stat_result.st_ctime_ns)
        expected = part["files"]
        with _ORIGINAL_ARCHIVE_CACHE_LOCK:
            cached = _ORIGINAL_PART_CACHE.get(cache_key)
        if cached is not None:
            if cached[0] != tuple(sorted(expected.items())):
                raise ValueError("Original partition inventory mismatch")
            members = cached[1]
        else:
            raw = path.read_bytes()
            if _original_digest(raw) != digest:
                raise ValueError("Original partition digest mismatch")
            members = []
            with zipfile.ZipFile(io.BytesIO(raw)) as archive:
                if len(expected) > 1024 or sorted(archive.namelist()) != sorted(expected):
                    raise ValueError("Original partition inventory mismatch")
                for name, checksum in expected.items():
                    _background_checkpoint()
                    group, separator, leaf = name.partition("/")
                    member = archive.getinfo(name)
                    if (name in names or member.file_size > 16 * 1024 * 1024 or
                            (name != "ack.json" and (group not in {"journal", "capture_dir"}
                             or not separator or not leaf or leaf.endswith((".", " "))
                             or any(ch in leaf for ch in "/\\:")))):
                        raise ValueError("Invalid original inventory member")
                    data = archive.read(member)
                    if _original_digest(data) != checksum:
                        raise ValueError("Original member digest mismatch")
                    members.append((name, data))
            member_bytes = sum(len(data) for _, data in members)
            with _ORIGINAL_ARCHIVE_CACHE_LOCK:
                if _ORIGINAL_PART_CACHE_BYTES + member_bytes <= _ORIGINAL_PART_CACHE_LIMIT:
                    _ORIGINAL_PART_CACHE[cache_key] = (tuple(sorted(expected.items())), tuple(members))
                    _ORIGINAL_PART_CACHE_BYTES += member_bytes
        for name, data in members:
            if name in names:
                raise ValueError("Invalid original inventory member")
            names.add(name)
            yield name, data
    if "ack.json" not in names:
        raise ValueError("Original ACK missing")


def restore_original_inventory(manifest, destination):
    """Verify every original before publishing an isolated restored directory."""
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(destination)
    if manifest.is_dir():
        inventories = sorted(manifest.glob("R7-Originalbestand-*.json"))
        if not inventories:
            raise ValueError("Verified original inventory manifests required")
        with tempfile.TemporaryDirectory(dir=destination.parent) as temp:
            stage = Path(temp) / "restored"
            (stage / "journal").mkdir(parents=True)
            (stage / "capture_dir").mkdir()
            ack_ids, ack_raws, identity, names = set(), {}, None, {}
            for item in inventories:
                for name, data in verified_original_inventory(item):
                    _background_checkpoint()
                    if name == "ack.json":
                        current = json.loads(data)
                        key = (current.get("series_id"), current.get("revision"), current.get("schema"))
                        ids = current.get("acked")
                        if (not key[0] or not isinstance(key[1], str) or not isinstance(ids, list)
                                or any(not isinstance(x, str) or len(x) != 64
                                       or any(c not in "0123456789abcdef" for c in x) for x in ids)
                                or len(ids) != len(set(ids))):
                            raise ValueError("Invalid archived ACK checkpoint")
                        if identity is not None and key != identity:
                            raise ValueError("Archived ACK checkpoint identity conflict")
                        identity = key
                        ack_ids.update(ids)
                        ack_raws[_original_digest(data)] = data
                        continue
                    digest = _original_digest(data)
                    previous = names.get(name)
                    if previous is not None:
                        if previous != digest:
                            raise ValueError("Archived original conflict during restore")
                        continue
                    names[name] = digest
                    group, leaf = name.split("/", 1)
                    with (stage / group / leaf).open("xb") as handle:
                        handle.write(data)
            if len(ack_raws) == 1:
                ack_data = next(iter(ack_raws.values()))
            else:
                ack_data = components("R7-Paper-Beobachtung.py")["encode"]({
                    "schema": identity[2], "series_id": identity[0],
                    "revision": identity[1], "acked": sorted(ack_ids),
                })
                history = stage / "ack_history"
                history.mkdir()
                for digest, data in ack_raws.items():
                    (history / f"{digest}.json").write_bytes(data)
            with (stage / "ack.json").open("xb") as handle:
                handle.write(ack_data)
            if destination.exists() or destination.is_symlink():
                raise FileExistsError(destination)
            stage.rename(destination)
        return
    with tempfile.TemporaryDirectory(dir=destination.parent) as temp:
        stage = Path(temp) / "restored"
        (stage / "journal").mkdir(parents=True)
        (stage / "capture_dir").mkdir()
        for name, data in verified_original_inventory(manifest):
            _background_checkpoint()
            with (stage / name).open("xb") as handle:
                handle.write(data)
        if destination.exists() or destination.is_symlink():
            raise FileExistsError(destination)
        stage.rename(destination)


def _capture_inventory_count(capture):
    # Both immutable candle snapshots AND decision quotes consume the same
    # local capture directory, metadata scan time and retention capacity.
    with os.scandir(capture) as entries:
        return sum(entry.name.endswith((".json", ".quote")) for entry in entries)


def retention_window_for_inventory(journal, capture, native):
    """Use the existing local thresholds to trigger retirement before pressure."""
    journal_count = sum(1 for _ in Path(journal).glob("*.json"))
    capture_count = _capture_inventory_count(capture)
    journal_limit = native.MAX_JOURNAL_FILES
    capture_limit = native.MAX_CAPTURE_FILES
    if (type(journal_limit) is not int or type(capture_limit) is not int
            or journal_limit <= 0 or capture_limit <= 0):
        raise ValueError("existing bounded inventory capacities required")
    from paper_evaluator.v3_paper_minipc_closed_1m_capture_v1 import MIN_LOCAL_CAPTURE_RETENTION_HOURS
    utilization = max(journal_count / journal_limit, capture_count / capture_limit)
    days = 90 if utilization >= 0.85 else 180 if utilization >= 0.70 else 365
    return {"retention_days": days, "capture_retention_hours": MIN_LOCAL_CAPTURE_RETENTION_HOURS if utilization >= 0.70 else 24, "journal_files": journal_count,
            "capture_files": capture_count, "journal_capacity": journal_limit,
            "capture_capacity": capture_limit, "maximum_utilization": utilization,
            "journal_target_files": max(1, int(journal_limit * 0.6)) if journal_count >= journal_limit * 0.7 else None}


def _retire_optional_captures(native, journal, ack_file, capture, archive_dir, *,
                              now, retention_hours, retirement_guard):
    """Existing Mistral partition format; only archive-proven optional originals.

    No journal/ACK mutation. New writer receipts cannot veto retirement of
    immutable capture bytes. Exact selected archive readback and native owner
    lock remain mandatory. A bounded byte/time slice yields to the core.
    """
    ack_snapshot = ack_file.read_bytes()
    current_ack = _ack_checkpoint(ack_snapshot)
    cutoff = now - timedelta(hours=retention_hours)
    # Journal/ACK is preserved in the checkpoint; scanner identities remain local.
    selected = {name: path for name, path in _original_files(journal, ack_file, None).items()
                if name == "ack.json" or (name.startswith("journal/") and path.suffix == ".json")}
    # The mutable native owner lock is neither a receipt nor archive evidence.
    # Windows may deny reads while it is actually locked; never read it here.
    if not capture.is_dir() or capture.is_symlink():
        raise ValueError("Invalid original directory: capture_dir")
    candidates = []
    # One metadata-only directory pass: on Windows DirEntry reuses the
    # enumeration metadata, rather than issuing three stat calls per original.
    # All selected original bytes and the archive readback are still verified.
    cutoff_epoch = cutoff.timestamp()
    with os.scandir(capture) as entries:
        for entry in entries:
            if entry.name.startswith(".v3-original-") and entry.name.endswith(".tmp"):
                continue
            if entry.is_symlink() or not entry.is_file(follow_symlinks=False):
                raise ValueError("Regular original files required")
            if not entry.name.endswith((".json", ".quote")):
                continue
            st = entry.stat(follow_symlinks=False)
            if st.st_mtime >= cutoff_epoch:
                continue
            candidates.append((st.st_mtime, "capture_dir/" + entry.name, Path(entry.path)))
    candidates.sort()
    # 16 MiB per archive partition, flexible throughput while protecting disk and lock time.
    chosen = {}
    closed = None
    size = 0
    more_pending = False
    for n, (_, name, path) in enumerate(candidates):
        if path.suffix != ".quote" or n % 8 == 0:
            _background_checkpoint()
        # Quote size is an original producer contract, not a lifetime ceiling.
        with path.open("rb") as handle:
            raw = handle.read(4097) if path.suffix == ".quote" else handle.read()
        if path.suffix == ".quote" and len(raw) > 4096:
            raise ValueError("capture quote exceeds original member limit")
        if _original_digest(raw) != path.stem:
            raise ValueError("capture original digest mismatch during retirement")
        item = json.loads(raw)
        if path.suffix == ".json":
            if item.get("kind") != "KRAKEN_CLOSED_1M_PATH_SNAPSHOT_V1":
                continue
            at = native.clock(item["captured_at_utc"])
        else:
            # Quotes are optional replay evidence, but retain those for open
            # positions. Derive closed identities from the actual ledger once.
            if closed is None:
                closed = native.position_inventory(journal, current_ack["series_id"], ack_file,
                                                   checkpoint=_background_checkpoint)["closed"]
            if (item.get("kind") != "R7_ACCEPTED_SWEEP_QUOTE_V1"
                    or item.get("series_id") != current_ack["series_id"]
                    or item.get("candidate_id") not in closed):
                continue
            at = native.clock(item["observed_at_utc"])
        if at >= cutoff:
            continue
        chosen[name] = (path, path.stem)
        size += len(raw)
        if size >= 32*1024*1024 or len(chosen) >= 4096:
            more_pending = True
            break
    selected.update({name: row[0] for name, row in chosen.items()})
    manifest = archive_original_inventory(journal, ack_file, capture, archive_dir, selected=selected, ack_snapshot=ack_snapshot)
    _, index, _ = _verified_archive_index(archive_dir, current_ack)
    # Refresh the existing accounting cache before ever deleting local bytes.
    native.prepare_original_inventory_archive(archive_dir, checkpoint=_background_checkpoint)
    from paper_evaluator.v3_paper_minipc_closed_1m_capture_v1 import original_capture_catalog
    catalog = original_capture_catalog(capture)
    by_part = defaultdict(list)
    for name, (path, digest) in chosen.items():
        archived_digest, packed, part_sha = index[name]
        if archived_digest != digest:
            raise ValueError("archived capture identity mismatch")
        by_part[(packed, part_sha)].append((name, path, digest))
    retired = 0
    maintenance_deadline = time.monotonic() + 8
    # Verify a partition once, then verify every selected local file inside
    # the short owner lease. Contention simply defers this optional work.
    for (packed, part_sha), rows in by_part.items():
        if time.monotonic() >= maintenance_deadline:
            break
        _background_checkpoint()
        raw = packed.read_bytes()
        if _original_digest(raw) != part_sha:
            raise ValueError("original partition digest mismatch before retirement")
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            for name, path, digest in rows:
                if _original_digest(archive.read(name)) != digest:
                    raise ValueError("archive readback differs from selected capture")
        try:
            with retirement_guard():
                started = time.monotonic()
                for name, path, digest in rows:
                    if path.is_symlink() or _original_digest(path.read_bytes()) != digest:
                        raise ValueError("selected original changed before retirement")
                    path.unlink()
                    if catalog is not None and path.suffix == ".json":
                        catalog.discard(path)
                    retired += 1
                    if time.monotonic()-started >= 0.5:
                        break
        except ValueError as exc:
            if str(exc) != "ANOTHER_CANARY_OWNER_RUNNING_FAIL_CLOSED":
                raise
            break
    return {"status":"VERIFIED_ORIGINALS_RETIRED", "manifest":str(manifest),
            "retired_files":retired, "retirement_deferred":more_pending or retired < len(chosen),
            "capture_retention_hours":retention_hours}


def maintain_original_inventory(native, journal, ack_file, capture, archive_dir, *,
                                now=None, retention_days=365, retirement_guard=None, capture_retention_hours=None,
                                journal_target_files=None):
    """Checkpoint to the existing Mistral store, prove readback, then retire old closed originals."""
    if type(retention_days) is not int or retention_days < 90:
        raise ValueError("Paper original retention must be at least 90 days")
    pressure = journal_target_files is not None
    if pressure and (type(journal_target_files) is not int or journal_target_files < 1):
        raise ValueError("positive active journal target required")
    # Pressure maintenance is the same archive/restore transaction, but
    # prioritizes journal and ACK, not unrelated mutable lock/capture files.
    def selected_paths():
        files = _original_files(journal, ack_file, None if pressure else capture)
        return ({name: path for name, path in files.items()
                 if name == "ack.json" or name.endswith(".json")} if pressure else files)
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError("timezone-aware retention clock required")
    archive_dir = Path(archive_dir).resolve(strict=True)
    series_id = json.loads(ack_file.read_bytes())["series_id"]
    has_prior_archive = any(archive_dir.glob("R7-Originalbestand-*.json"))
    native.configure_original_inventory_archive(archive_dir if has_prior_archive or pressure else None,
                                                defer_cache_miss=True)
    if (not pressure and capture_retention_hours is not None and retirement_guard is not None
            and sum(1 for _ in journal.glob("*.json")) < native.MAX_JOURNAL_FILES * 0.7):
        if type(capture_retention_hours) is not int or capture_retention_hours < 2:
            raise ValueError("bounded optional capture retention required")
        return _retire_optional_captures(native, journal, ack_file, capture, archive_dir,
            now=now, retention_hours=capture_retention_hours, retirement_guard=retirement_guard)
    if has_prior_archive:
        native.prepare_original_inventory_archive(archive_dir, checkpoint=_background_checkpoint)
    ack_snapshot = ack_file.read_bytes()
    retirement_ack = _ack_checkpoint(ack_snapshot)
    retirement_paths = selected_paths()
    manifest = (archive_original_inventory(journal, ack_file, capture, archive_dir,
                selected=retirement_paths, ack_snapshot=ack_snapshot) if pressure else
                archive_original_inventory(journal, ack_file, capture, archive_dir))
    # Only new immutable parts are fetched after a checkpoint; verified old
    # partitions are reused by the native per-part and snapshot caches.
    native.configure_original_inventory_archive(archive_dir, defer_cache_miss=True)
    native.prepare_original_inventory_archive(archive_dir, checkpoint=_background_checkpoint)
    # A verified checkpoint is durable even if the writer has appended since
    # the retirement snapshot. Do not compare two different live generations
    # or delete/rewrite across them. Verify the isolated delta first.
    def retirement_advanced():
        current = selected_paths()
        ack_now = _verify_ack_progress(retirement_ack, ack_file.read_bytes())
        if not retirement_paths.keys() <= current.keys():
            raise ValueError("Selected original disappeared during retention")
        # Under pressure a verified immutable checkpoint is sufficient. The
        # selected candidate lineages are checked again under the owner lock.
        return not pressure and (current.keys() != retirement_paths.keys() or ack_now != retirement_ack)

    def deferred_retirement():
        with tempfile.TemporaryDirectory(prefix="r7-retention-delta-") as temp:
            restored = Path(temp) / "restored"
            restore_original_inventory(manifest, restored)
            recovered = _original_files(restored / "journal", restored / "ack.json", restored / "capture_dir")
            if any(name not in recovered or recovered[name].read_bytes() != data
                   for name, data in verified_original_inventory(manifest)):
                raise RuntimeError("retention delta restore differs from archived originals")
        return {"status": "VERIFIED_CHECKPOINT_RETIREMENT_DEFERRED", "manifest": str(manifest),
                "retired_files": 0, "retirement_deferred": True, "retention_days": retention_days}

    if retirement_advanced():
        return deferred_retirement()
    if pressure:
        # The complete verified archive (including its ACK history) is the
        # snapshot authority. Do not require the live inventory to have
        # completed first, or a quiet writer during archive/restore.
        with tempfile.TemporaryDirectory(prefix="r7-retention-snapshot-") as temp:
            isolated = Path(temp) / "journal"
            isolated.mkdir()
            snapshot_ack = Path(temp) / "ack.json"
            snapshot_ack.write_bytes(ack_snapshot)
            before = native.position_inventory(isolated, series_id, snapshot_ack,
                                               checkpoint=_background_checkpoint)
    else:
        before = native.position_inventory(journal, series_id, ack_file, checkpoint=_background_checkpoint)
    if not before["original_history_available"] or before["acked_without_local"]:
        return deferred_retirement()
    if retirement_advanced():
        return deferred_retirement()
    # Complete isolated restore is the release condition for local retirement.
    try:
        original = retirement_paths if pressure else selected_paths()
        manifests = sorted(archive_dir.glob("R7-Originalbestand-*.json"))
        manifest_names = {item.name for item in manifests}
        verified_before = {name for path, name in _RESTORE_VERIFIED_MANIFESTS
                           if path == str(archive_dir)}
        if verified_before - manifest_names:
            raise RuntimeError("previously verified original archive manifest is missing")
        new_manifests = [item for item in manifests if item.name not in verified_before]
        # A cold archive still gets one complete isolated restore. Later
        # checkpoints restore only their new immutable delta; prior manifests
        # have already completed this exact check and remain content-addressed.
        full_restore = not verified_before or not (manifest_names - {item.name for item in new_manifests}) <= verified_before
        restore_targets = [archive_dir] if full_restore else new_manifests
        archive_acks = set()
        archived_digests = {}
        for name, data in verified_original_inventory(archive_dir):
            digest = _original_digest(data)
            if name == "ack.json":
                archive_acks.add(digest)
            else:
                if name in archived_digests and archived_digests[name] != digest:
                    raise RuntimeError("conflicting verified archive originals")
                archived_digests[name] = digest
                if original.get(name) is not None and original[name].read_bytes() != data:
                    raise RuntimeError("active original differs from verified archive")
        if retirement_advanced():
            return deferred_retirement()
        if _original_digest(ack_snapshot if pressure else original["ack.json"].read_bytes()) not in archive_acks:
            raise RuntimeError("active ACK checkpoint missing from verified archive")
        for target in restore_targets:
            with tempfile.TemporaryDirectory(prefix="r7-retention-restore-") as temp:
                restored = Path(temp) / "restored"
                restore_original_inventory(target, restored)
                recovered = _original_files(restored / "journal", restored / "ack.json", restored / "capture_dir")
                if full_restore:
                    if retirement_advanced():
                        return deferred_retirement()
                    # A cold restart after any subset of local retirement may
                    # restore MORE originals and ACKs than remain locally. Every
                    # surviving original must match and every active ACK must
                    # be in the restored, independently verified union.
                    if (not original.keys() <= recovered.keys()
                            or any(original[name].read_bytes() != recovered[name].read_bytes()
                                   for name in original if name != "ack.json")):
                        raise RuntimeError("retention restore differs from active originals")
                    _verify_ack_progress(retirement_ack, recovered["ack.json"].read_bytes())
                    native.configure_original_inventory_archive(archive_dir, defer_cache_miss=True)
                    if native.position_inventory(restored / "journal", series_id, restored / "ack.json", checkpoint=_background_checkpoint) != before:
                        raise RuntimeError("retention restore changes position inventory")
                else:
                    if any(name not in recovered or recovered[name].read_bytes() != data
                           for name, data in verified_original_inventory(target)):
                        raise RuntimeError("retention delta restore differs from archived originals")
            if target == archive_dir:
                for name in manifest_names:
                    _RESTORE_VERIFIED_MANIFESTS.add((str(archive_dir), name))
            else:
                _RESTORE_VERIFIED_MANIFESTS.add((str(archive_dir), target.name))
    except BaseException:
        native.configure_original_inventory_archive(archive_dir, defer_cache_miss=True)
        raise
    native.configure_original_inventory_archive(archive_dir, defer_cache_miss=True)
    if not pressure:
        archived_view = native.position_inventory(journal, series_id, ack_file, checkpoint=_background_checkpoint)
        if retirement_advanced():
            return deferred_retirement()
        if archived_view != before:
            raise RuntimeError("verified Mistral archive changes active position inventory")

    cutoff = now - timedelta(days=retention_days)
    removable_candidates = {}
    for candidate_id, rows in before["by"].items():
        _background_checkpoint()
        ids = {native.event_id(row) for row in rows}
        last = max(native.clock(row["known_at_utc"]) for row in rows)
        if (candidate_id not in before["positions"]
                and candidate_id not in before["conflicts"]
                and candidate_id not in before["research_pending"]
                and ids <= before["acked"]):
            # Pressure can shorten local residence, never the evidence horizon.
            # Require all three unique final horizons and the existing live
            # reentry window to be past before retiring younger candidates.
            final_horizons = [row["phase"] for row in rows
                              if row["phase"] in native.FINAL_HORIZONS
                              and row["result"] in ("MATURE_COMPLETE", "CENSORED")]
            younger_final = (pressure and len(final_horizons) == 3
                             and set(final_horizons) == native.FINAL_HORIZONS
                             and last < now - timedelta(hours=4))
            if last < cutoff or younger_final:
                removable_candidates[candidate_id] = last
    # Prepare the destructive subset outside the owner lock. Native retirement
    # uses small batches, while offline isolated restore retains its full check.
    removals = []
    batch_limit = 1024 if retirement_guard is not None else float("inf")
    if pressure:
        batch_limit = min(batch_limit, max(0, len(retirement_paths)-1-journal_target_files))
    selected_candidates = set()
    # Retire a closed candidate's fill FIRST. If power/IO fails mid-batch
    # and Mistral is temporarily absent, remaining exit/stop receipts without
    # a fill are quarantined, never misread as a new open position. Every
    # selected receipt was already verified in the complete archive.
    for cid in sorted(removable_candidates, key=lambda cid: (removable_candidates[cid], cid)):
        if len(removals) >= batch_limit:
            break
        rows = sorted(before["by"][cid], key=lambda row: (row["phase"] != "PAPER_FILL", native.event_id(row)))
        for row in rows:
            _background_checkpoint()
            rid = native.event_id(row)
            name = "journal/" + rid + ".json"
            if name not in retirement_paths:
                continue
            path = retirement_paths[name]
            digest = archived_digests.get(name)
            if digest is None or _original_digest(path.read_bytes()) != digest:
                raise RuntimeError("journal original not present byte-for-byte in verified archive")
            removals.append((path, digest, rid))
            selected_candidates.add(cid)
            if len(removals) >= batch_limit:
                break
        if len(removals) >= batch_limit:
            break
    if not pressure and len(removals) < batch_limit:
        for path in sorted(capture.glob("*.json")):
            _background_checkpoint()
            raw = path.read_bytes()
            digest = _original_digest(raw)
            if digest != path.stem:
                raise ValueError("capture original digest mismatch during retirement")
            item = json.loads(raw)
            captured = components("R7-Paper-Beobachtung.py")["instant"](item["captured_at_utc"])
            if captured < cutoff:
                if archived_digests.get("capture_dir/" + path.name) != digest:
                    raise RuntimeError("capture original not present byte-for-byte in verified archive")
                removals.append((path, digest, None))
                if len(removals) >= batch_limit:
                    break
    from contextlib import ExitStack
    retired = 0
    retired_ids = set()
    with ExitStack() as guard:
        if removals and retirement_guard is not None:
            try:
                guard.enter_context(retirement_guard())
            except ValueError as exc:
                if str(exc) != "ANOTHER_CANARY_OWNER_RUNNING_FAIL_CLOSED":
                    raise
                return deferred_retirement()
        # No concurrent phase may mutate the native journal or ACK while
        # applying the verified subset. No expensive restore under this lock.
        ack = _verify_ack_progress(retirement_ack, ack_file.read_bytes())
        expected_journal = {name for name in retirement_paths if name.startswith("journal/") and name.endswith(".json")}
        live_journal = {"journal/"+path.name for path in journal.glob("*.json")}
        changed = ack != retirement_ack or live_journal != expected_journal
        if pressure and changed and expected_journal <= live_journal:
            # Other candidates and monotone ACKs may advance. A candidate
            # selected for retirement must still have the exact same lineage.
            added = live_journal - expected_journal
            changed = len(added) > 1024
            if not changed:
                for name in added:
                    path = journal / Path(name).name
                    row = native._json(path, native.MAX_RECEIPT_BYTES)
                    if (native.event_id(row) != path.stem
                            or row["candidate_id"] in selected_candidates):
                        changed = True
                        break
        if pressure and not changed:
            for cid in selected_candidates:
                for row in before["by"][cid]:
                    name = "journal/" + native.event_id(row) + ".json"
                    if name in retirement_paths:
                        path = retirement_paths[name]
                        if path.is_symlink() or _original_digest(path.read_bytes()) != archived_digests[name]:
                            raise ValueError("selected candidate lineage changed before retirement")
        if changed:
            # Release the native lock before the optional restore.
            guard.close()
            return deferred_retirement()
        for path, digest, receipt_id in removals:
            if path.is_symlink() or _original_digest(path.read_bytes()) != digest:
                raise ValueError("selected original changed before retirement")
        for path, digest, receipt_id in removals:
            path.unlink()
            retired += 1
            if receipt_id is not None:
                retired_ids.add(receipt_id)
        if retired_ids:
            ack["acked"] = sorted(set(ack["acked"]) - retired_ids)
            publish_report(ack_file, components("R7-Paper-Beobachtung.py")["encode"](ack))
    # The complete verified archive remains the authority for retired IDs.
    # An advancing native writer is not a failed retirement equivalence;
    # the isolated restore and exact locked byte/ACK commit prove the subset.
    final = (None if pressure else native.position_inventory(journal, series_id, ack_file, checkpoint=_background_checkpoint))
    if retirement_guard is None and not pressure and final != before:
        raise RuntimeError("local retirement changed the archive-backed position inventory")
    if retirement_guard is not None:
        retired_names = {"journal/" + path.name for path, _, rid in removals if rid is not None}
        live_names = {"journal/" + path.name for path in journal.glob("*.json")}
        if (not pressure and _ack_checkpoint(ack_file.read_bytes()) == ack and live_names == expected_journal-retired_names
                and final != before):
            raise RuntimeError("local retirement changed the archive-backed position inventory")
    return {"status": "VERIFIED_ORIGINALS_RETIRED", "manifest": str(manifest),
            "retired_files": retired, "retirement_deferred": (bool(retired) and len(removals) >= batch_limit),
            "active_journal_files": len(list(journal.glob("*.json"))),
            "active_ack_ids": len(ack["acked"]), "archive_manifest_count": len(manifests),
            "active_capture_files": _capture_inventory_count(capture),
            "retention_days": retention_days}


def retained_quote_blobs(adapter, output, series, candidates, *, available=(), missing=None):
    """Recover original quotes through the existing Mistral case reports."""
    available = set(available)
    unresolved = defaultdict(set)
    for index, report in enumerate(sorted(output.glob("R7-Wirkungsfall-*.json")), 1):
        _background_checkpoint()
        if index > 4096 or report.is_symlink() or report.stat().st_size > 524288:
            raise ValueError("Invalid retained case report inventory")
        raw = report.read_bytes()
        if report.name != f"R7-Wirkungsfall-{hashlib.sha256(raw).hexdigest()}.json":
            raise ValueError("Retained case report digest mismatch")
        case = json.loads(raw)
        if case["kind"] != "R7_PAPER_WIRKUNGSFALL_V1":
            raise ValueError("Invalid retained case report kind")
        cid = case["case"]["case_id"]
        if case["series_id"] != series or cid not in candidates:
            continue
        # Older verified compact reports predate the per-case ZIP pointer.
        # Their report hash is evidence of the recorded result, NOT of the
        # original quote bytes. Reuse quotes already verified in the current
        # original inventory; otherwise disclose the missing originals.
        if "original_archive_sha256" not in case:
            retired = case.get("retired_quote_sha256")
            if (not isinstance(retired, list) or not retired or
                    any(not isinstance(key, str) or len(key) != 64 or
                        any(c not in "0123456789abcdef" for c in key) for key in retired)):
                raise ValueError("Invalid historical quote inventory")
            if missing is not None:
                unresolved[cid].update(set(retired) - available)
            continue
        digest = case["original_archive_sha256"]
        if len(digest) != 64 or any(ch not in "0123456789abcdef" for ch in digest):
            raise ValueError("Invalid retained archive digest")
        path = output / f"R7-Originalfall-{digest}.zip"
        if path.is_symlink() or path.stat().st_size > 32 * 1024 * 1024:
            raise ValueError("Invalid retained archive file")
        original = path.read_bytes()
        if hashlib.sha256(original).hexdigest() != digest:
            raise ValueError("Retained archive digest mismatch")
        blobs = list(adapter["archived_quote_blobs"](io.BytesIO(original)))
        if sorted(key for key, _ in blobs) != sorted(case["retired_quote_sha256"]):
            raise ValueError("Retained quote inventory mismatch")
        if any(json.loads(raw)["candidate_id"] != cid for _, raw in blobs):
            raise ValueError("Retained quote candidate mismatch")
        for key, raw in blobs:
            yield key, raw
            available.add(key)
    if missing is not None:
        for cid, keys in unresolved.items():
            unavailable = keys - available
            if unavailable:
                missing[cid] = len(unavailable)


def candidate_windows(adapter, rows, bars, conflicts=None):
    """Candidate-source price progression, not an executable or simulated fill."""
    seen = [row for _,row in rows if row["phase"] == "SCANNER_CAPTURE" and row["result"] == "SEEN"]
    if not seen:
        return None
    origin = min(seen,key=lambda row:adapter["instant"](row["known_at_utc"]))
    known = adapter["instant"](origin["known_at_utc"])
    minute = timedelta(minutes=1)
    start = known.replace(second=0,microsecond=0)
    if start < known:
        start += minute
    index = bars.get(origin["pair"],{})
    disputed = (conflicts or {}).get(origin["pair"], ())
    windows = {}
    for h in HORIZONS:
        records = [index.get(start+i*minute) for i in range(h)]
        count = sum(record is not None for record in records)
        complete = count == h
        # Only original closed-trade candle prices; no bid/ask or fill claim.
        windows[str(h)] = {"status":"COMPLETE" if complete else "INCOMPLETE",
                           "original_minutes":count,"expected_minutes":h,
                           "conflicting_minutes":sum(start <= at < start+h*minute for at in disputed),
                           "first_close_eur":records[0][1]["close"] if records[0] else None,
                           "last_close_eur":records[-1][1]["close"] if records[-1] else None,
                           "close_to_close_pct":100*(records[-1][1]["close"]/records[0][1]["close"]-1)
                                                if complete else None}
    return {"pair":origin["pair"],"candidate_known_at_utc":origin["known_at_utc"],
            "price_basis":"ORIGINAL_CLOSED_1M_TRADE_CANDLES_NOT_EXECUTION",
            "windows":windows}



def actual_fill_horizon_estimates(adapter, rows, acked, bars, conflicts, observed):
    """Recover archived actual-fill research without writing journal receipts."""
    from paper_evaluator.v3_paper_minipc_followup_v1 import estimate_actual_fill_path
    fills = [(eid,row) for eid,row in rows if row["phase"] == "PAPER_FILL" and row["result"] == "PAPER_FILLED"]
    if len(fills) != 1 or fills[0][0] not in acked:
        return None
    _,fill = fills[0]
    entry = adapter["instant"](fill["known_at_utc"])
    minute = timedelta(minutes=1)
    first = entry.replace(second=0,microsecond=0)
    if first < entry:
        first += minute
    index = bars.get(fill["pair"],{})
    disputed = conflicts.get(fill["pair"],set())
    result = {}
    for h in (6,24,72):
        _background_checkpoint()
        end = first + timedelta(hours=h)
        if observed < end:
            # Leave not-yet-due horizons uncached so the next verified
            # generation can evaluate them after their prospective cutoff.
            continue
        if any(first <= at < end for at in disputed):
            result[str(h)] = {"status":"CENSORED_ORIGINAL_CLOSED_1M_CONFLICT",
                              "net_pnl_eur":None,"net_return_pct":None}
            continue
        witnessed = [row for at,(captured,row) in sorted(index.items())
                     if first <= at < end and at+minute <= captured <= min(observed,at+16*minute)]
        try:
            result[str(h)] = estimate_actual_fill_path(fill,observed.isoformat(),witnessed,h)
        except (ValueError,TypeError,KeyError,OverflowError):
            result[str(h)] = {"status":"UNKNOWN_INVALID_ORIGINAL_FILL_EVIDENCE",
                              "net_pnl_eur":None,"net_return_pct":None}
    return result

def actual_case_economics(native, adapter, rows, acked, quotes):
    """Original receipts only; witnessed marks are not a reconstructed peak."""
    order = {"PAPER_FILL":0,"PAPER_STAGE2":1,"PAPER_PARTIAL_EXIT":2,"PAPER_EXIT":3}
    trades = sorted(((eid,row) for eid,row in rows if row["phase"] in order and
                     row["result"] in {"PAPER_FILLED","PARTIALLY_CLOSED","CLOSED"}),
                    key=lambda item:(adapter["instant"](item[1]["known_at_utc"]),order[item[1]["phase"]]))
    if not trades or trades[0][1]["phase"] != "PAPER_FILL":
        return None
    phases = [row["phase"] for _,row in trades]
    if len(set(phases)) != len(phases) or phases != sorted(phases,key=order.get):
        return {"status":"INCOMPLETE_ORIGINAL_TRADE_EVIDENCE"}
    if any(eid not in acked for eid,_ in trades):
        return {"status":"PENDING_TRADE_ACK"}
    at = adapter["instant"](trades[0][1]["known_at_utc"])
    start = at
    qty = cost = realized = capital = 0.0
    closed_at = None
    states = []
    for _,row in trades:
        now = adapter["instant"](row["known_at_utc"])
        capital += cost*(now-at).total_seconds()/60
        at = now
        data = row["data"]
        phase = row["phase"]
        if phase == "PAPER_FILL":
            qty = data["paper_entry_qty"]
            cost = qty*data["paper_entry_ask_eur"]+data["paper_entry_fee_eur"]
        elif phase == "PAPER_STAGE2":
            qty,cost = data["position_remaining_qty"],data["position_cost_eur"]
        elif phase == "PAPER_PARTIAL_EXIT":
            realized += data["position_net_pnl_eur"]
            qty,cost = data["position_remaining_qty"],data["position_remaining_cost_eur"]
        else:
            realized += data["position_net_pnl_eur"]
            qty = cost = 0.0
            closed_at = at
        states.append((at,qty,cost,realized))
    observed_peak = None
    quote_count = 0
    state_index = 0
    last_mark = None
    post_exit = {}
    for quote in quotes:
        moment = adapter["instant"](quote["at_utc"])
        source_time = adapter["instant"](quote["observed_at_utc"])
        if not 0 <= (moment-source_time).total_seconds() <= 60 or quote["bid"] <= 0:
            continue
        if closed_at and moment > closed_at:
            for h in HORIZONS:
                offset = (moment-closed_at).total_seconds()-h*60
                if 0 <= offset <= 60 and str(h) not in post_exit:
                    post_exit[str(h)] = {"at_utc":quote["at_utc"],"bid_eur":quote["bid"],
                                         "ask_eur":quote["ask"],"source_at_utc":quote["observed_at_utc"]}
        elif moment >= start:
            while state_index+1 < len(states) and states[state_index+1][0] <= moment:
                state_index += 1
            _,q,c,r = states[state_index]
            mark = r+q*quote["bid"]*(1-native.SLIPPAGE)*(1-native.FEE)-c
            observed_peak = mark if observed_peak is None else max(observed_peak,mark)
            quote_count += 1
            last_mark = (moment,mark)
    if closed_at is None and last_mark is not None and last_mark[0] >= at:
        capital += cost*(last_mark[0]-at).total_seconds()/60
    return {"status":"ACKED_CLOSED" if closed_at else "ACKED_OPEN",
            "realized_net_eur":realized,"remaining_cost_eur":cost,"remaining_qty":qty,
            "capital_eur_minutes":capital,"capital_through_utc":(closed_at or max(at,last_mark[0] if last_mark else at)).isoformat(),
            "observed_peak_net_eur":observed_peak,"observed_mark_count":quote_count,
            "observed_peak_giveback_lower_bound_eur":max(0,observed_peak-realized) if closed_at and observed_peak is not None else None,
            "peak_completeness":"NOT_ASSUMED_FROM_OBSERVED_QUOTES",
            "post_exit_quotes":{str(h):post_exit.get(str(h)) for h in HORIZONS}}


def evaluate_aftercare(native, trial, archive, observation_dir, snapshot_dir, output, horizon_minutes, *,
                       latest_only=False, unified_retention=False):
    global _AFTERCARE_RESULT_CACHE
    adapter = components("R7-Paper-Beobachtung.py")
    api = components("R7-Originaldaten-Vergleich-v2.py")
    replay = components("R7-Paper-Wirtschaftsreplay.py")
    scorer = components("R7-Paper-Lernvergleich-v3.py")
    if horizon_minutes not in HORIZONS:
        raise ValueError("Unsupported comparison horizon")
    with tempfile.TemporaryDirectory(prefix="r7-aftercare-") as directory, ExitStack() as stack:
        augmented = Path(directory)/"verified.zip"
        adapter["augment"](archive,snapshot_dir,augmented,checkpoint=_background_checkpoint)
        manifest, grouped, bars, acked, _ = api["read_evidence"](
            augmented, trial, isolate_candle_conflicts=True, checkpoint=_background_checkpoint)
        conflicts = {pair: {adapter["instant"](at) for at in minutes}
                     for pair, minutes in manifest["conflicting_original_candles"].items()}
        series = manifest["runtime"]["series_id"]
        missing_retained_quotes = {}
        if observation_dir.resolve() == snapshot_dir.resolve():
            # Load verified original bytes progressively, with the original
            # canonical digest, and only materialize the case being replayed.
            available = set()
            def quote_blobs():
                for key, raw in adapter["archived_quote_blobs"](augmented, checkpoint=_background_checkpoint):
                    available.add(key)
                    yield key, raw
                yield from retained_quote_blobs(adapter, output, series, grouped,
                    available=available, missing=missing_retained_quotes)
            tapes = stack.enter_context(adapter["quote_index"](
                Path(directory)/"quotes.sqlite", checkpoint=_background_checkpoint))
            tapes.load(quote_blobs(), series)
            quote_digest = tapes.fingerprint()
        else:
            tapes = adapter["quote_tape"](observation_dir,series)["candidates"]
            quote_digest = api["fingerprint"](tapes)
        journal_digest = api["fingerprint"]({cid:sorted(rows) for cid,rows in grouped.items()})
        retained_cases = sorted(p.name for p in output.glob("R7-Wirkungsfall-*.json")) if latest_only else []
        result_key = None
        previous_result = {}
        if latest_only:
            # Compute from ALREADY byte-verified folded inputs. Repeated
            # snapshots with identical actual evidence do not require six
            # economic replays. No cached report can substitute for verification.
            bar_digests = {}
            for pair,index in sorted(bars.items()):
                digest = hashlib.sha256()
                for n,(at,(captured,bar)) in enumerate(sorted(index.items())):
                    if n % 128 == 0:
                        _background_checkpoint()
                    digest.update(json.dumps([at.isoformat(),captured.isoformat(),bar],sort_keys=True,
                        separators=(",",":"),allow_nan=False).encode("utf-8"))
                    digest.update(b"\n")
                bar_digests[pair] = digest.hexdigest()
            # The observation clock records the current read, not economic
            # evidence or release identity. A fresh clock alone must not force
            # six full replays after all original evidence was reverified.
            runtime_identity = {key: value for key, value in manifest["runtime"].items()
                                if key != "sampled_at_utc"}
            report_at = datetime.now(timezone.utc)
            due_fill_horizons = []
            for cid, rows in grouped.items():
                _background_checkpoint()
                for eid,row in rows:
                    if row["phase"] == "PAPER_FILL" and row["result"] == "PAPER_FILLED" and eid in acked:
                        entry = adapter["instant"](row["known_at_utc"])
                        first = entry.replace(second=0,microsecond=0)
                        if first < entry:
                            first += timedelta(minutes=1)
                        due_fill_horizons.append((cid, [h for h in (6,24,72)
                            if report_at >= first+timedelta(hours=h)]))
            result_key = api["fingerprint"]({"due_actual_fill_horizons":sorted(due_fill_horizons),
                "trial":trial,"runtime":runtime_identity,
                "horizon":horizon_minutes,"journal":journal_digest,"ack":manifest["original_sha256"]["ack"],
                "quotes":quote_digest,"bars":bar_digests,"conflicts":manifest["conflicting_original_candles"],
                "missing":missing_retained_quotes,"retained":retained_cases})
            path = output/"R7-Wirkung-aktuell.json"
            cached = _AFTERCARE_RESULT_CACHE
            if cached is not None and cached[0] == str(path.resolve()) and path.is_file() and not path.is_symlink():
                raw = path.read_bytes()
                if _original_digest(raw) == cached[2]:
                    previous_result = json.loads(raw)
                if previous_result and cached[1] == result_key:
                    result = previous_result
                    if (result["verified_supplemental_snapshots"] != manifest["byte_verified_supplemental_snapshots"]
                            or result["runtime_identity_at_report"] != manifest["runtime"]):
                        result["verified_supplemental_snapshots"] = manifest["byte_verified_supplemental_snapshots"]
                        result["runtime_identity_at_report"] = manifest["runtime"]
                        raw = adapter["encode"](result)
                        publish_report(path,raw)
                    retention = trial.get("observation_retention")
                    if retention and not unified_retention and observation_dir.resolve() == snapshot_dir.resolve():
                        retain_completed_quotes(adapter,augmented,grouped,acked,result["observations"],output,snapshot_dir,
                            series,retention,datetime.now(timezone.utc),result["horizon_results"],result["actual_case_economics"])
                    _AFTERCARE_RESULT_CACHE = (str(path.resolve()),result_key,_original_digest(raw))
                    return path
        def compare(horizon):
            _background_checkpoint()
            previous_cases = previous_result.get("horizon_results", {}).get(str(horizon), {}).get("observations", {}).get("cases", ())
            matched = replay["observations"](native,api,grouped,bars,acked,tapes,trial,timedelta(minutes=horizon),
                                              candle_conflicts=conflicts, previous_cases=previous_cases, checkpoint=_background_checkpoint)
            return {"observations":matched,"economic_report":scorer["evaluate"](matched),
                    "quote_quality_report":replay["quality_report"](matched),
                    "early_cost_floor_sensitivity":replay["sensitivity_report"](matched,scorer),
                    "structure_price_diagnostic":replay["structure_price_report"](matched)}
        primary = compare(horizon_minutes)
        matched = primary["observations"]
        result = {"kind":"R7_PAPER_AFTERCARE_ECONOMICS_V1","series_id":series,
                  "native_git_blob":trial["native_position_module_git_blob"],
                  "source_commit":trial["source_commit"],
                  "journal_evidence_sha256":journal_digest,
                  "ack_evidence_sha256":manifest["original_sha256"]["ack"],
                  "decision_quotes_sha256":quote_digest,
                  "verified_supplemental_snapshots":manifest["byte_verified_supplemental_snapshots"],
                  "conflicting_original_candles":manifest["conflicting_original_candles"],
                   "retained_quote_evidence": {"status": "INCOMPLETE" if missing_retained_quotes else "VERIFIED",
                                                "missing_quote_counts_by_candidate": missing_retained_quotes},
                   **primary}
        horizon_results = {}
        if latest_only:
            horizon_results = {str(h): primary if h == horizon_minutes else compare(h) for h in HORIZONS}
            result["horizon_results"] = horizon_results
            result["historical_capital_sensitivity"]=replay["historical_capital_sensitivity"](
                native,grouped,acked,tapes,checkpoint=_background_checkpoint)
            result["controlled_entry_comparison"],_=replay["controlled_entry_comparison"](
                native,grouped,acked,checkpoint=_background_checkpoint)
            result["prospective_research_portfolios"]=replay["prospective_research_portfolios"](grouped,acked,checkpoint=_background_checkpoint)
            result["runtime_identity_at_report"] = manifest["runtime"]
            result["journal_phase_counts"] = {}
            result["original_case_events"] = {}
            result["actual_case_economics"] = {}
            result["actual_fill_horizon_estimates"] = {}
            result["candidate_price_windows"] = {}
            result["retained_original_cases"] = retained_cases
            for cid,rows in sorted(grouped.items()):
                _background_checkpoint()
                events = []
                for eid,row in sorted(rows,key=lambda item: (item[1]["known_at_utc"],item[0])):
                    data = row["data"]
                    events.append({"receipt_id":eid,"phase":row["phase"],"result":row["result"],
                                   "known_at_utc":row["known_at_utc"],"acked":eid in acked,
                                   "pair":row["pair"],"data":data})
                result["original_case_events"][cid] = events
                candidate = candidate_windows(adapter,rows,bars,conflicts)
                if candidate is not None:
                    result["candidate_price_windows"][cid] = candidate
                try:
                    actual = actual_case_economics(native,adapter,rows,acked,tapes.get(cid,[]))
                except (ValueError,KeyError,TypeError,OverflowError):
                    actual = {"status":"INCOMPLETE_ORIGINAL_TRADE_EVIDENCE"}
                if actual is not None:
                    result["actual_case_economics"][cid] = actual
                estimates = actual_fill_horizon_estimates(adapter,rows,acked,bars,conflicts,report_at)
                if estimates is not None:
                    result["actual_fill_horizon_estimates"][cid] = estimates
                for eid,row in rows:
                    key = row["phase"] + ":" + row["result"]
                    counts = result["journal_phase_counts"].setdefault(key,{"total":0,"acked":0})
                    counts["total"] += 1
                    counts["acked"] += int(eid in acked)
        raw = adapter["encode"](result)
        path = output/("R7-Wirkung-aktuell.json" if latest_only else
                       "R7-Wirkung-"+hashlib.sha256(raw).hexdigest()+".json")
        publish_report(path,raw)
        retention = trial.get("observation_retention")
        if latest_only and retention and not unified_retention and observation_dir.resolve() == snapshot_dir.resolve():
            retain_completed_quotes(adapter,augmented,grouped,acked,matched,output,snapshot_dir,
                                    series,retention,datetime.now(timezone.utc),horizon_results,result["actual_case_economics"])
        if latest_only:
            _AFTERCARE_RESULT_CACHE = (str(path.resolve()),result_key,_original_digest(raw))
        return path


def native_from(root,trial):
    root = root.resolve(strict=True)
    module = root/"paper_evaluator"/"v3_paper_position_protection_v1.py"
    raw = module.read_bytes().replace(b"\r\n",b"\n")
    blob = hashlib.sha1(f"blob {len(raw)}\0".encode()+raw).hexdigest()
    if blob != trial["native_position_module_git_blob"]:
        raise ValueError("R7 native Git blob mismatch")
    sys.dont_write_bytecode = True
    sys.path.insert(0,str(root))
    native = importlib.import_module("paper_evaluator.v3_paper_position_protection_v1")
    if Path(native.__file__).resolve() != module:
        raise ValueError("Unexpected native module path")
    return native


def main():
    if sys.argv[1:2] == ["inventory"]:
        parser = argparse.ArgumentParser(description="Archive or restore an isolated R7 original inventory")
        commands = parser.add_subparsers(dest="action", required=True)
        archive = commands.add_parser("archive")
        for name in ("journal", "ack", "capture", "archive_dir"):
            archive.add_argument(name, type=Path)
        restore = commands.add_parser("restore")
        restore.add_argument("manifest", type=Path)
        restore.add_argument("destination", type=Path)
        replay = commands.add_parser("replay")
        for name in ("manifest", "runtime_identity", "journal", "ack", "capture",
                     "observations", "source_root", "trial", "output_dir"):
            replay.add_argument(name, type=Path)
        replay.add_argument("--horizon-minutes", type=int, default=120)
        args = parser.parse_args(sys.argv[2:])
        if args.action == "archive":
            print(archive_original_inventory(args.journal, args.ack, args.capture, args.archive_dir))
        elif args.action == "restore":
            restore_original_inventory(args.manifest, args.destination)
            print(args.destination)
        else:
            api = components("R7-Originaldaten-Vergleich-v2.py")
            trial = api["read_trial"](args.trial)
            print(evaluate_native_aftercare(
                native_from(args.source_root, trial), trial, json.loads(args.runtime_identity.read_bytes()),
                args.journal, args.ack, args.observations, args.capture, args.output_dir,
                args.horizon_minutes, original_inventory=args.manifest,
            ))
        return
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive",type=Path)
    parser.add_argument("observations",type=Path)
    parser.add_argument("snapshots",type=Path)
    parser.add_argument("source_root",type=Path)
    parser.add_argument("--trial",type=Path,required=True)
    parser.add_argument("--output-dir",type=Path)
    parser.add_argument("--horizon-minutes",type=int,default=120)
    args = parser.parse_args()
    api = components("R7-Originaldaten-Vergleich-v2.py")
    trial = api["read_trial"](args.trial)
    output = args.output_dir or Path(os.environ["USERPROFILE"])/"Downloads"
    for directory in (args.observations,args.snapshots,output):
        if not directory.is_dir():
            raise ValueError(f"Existing directory required: {directory}")
    print(evaluate_aftercare(native_from(args.source_root,trial),trial,args.archive,
                             args.observations,args.snapshots,output,args.horizon_minutes))


if __name__ == "__main__":
    main()
