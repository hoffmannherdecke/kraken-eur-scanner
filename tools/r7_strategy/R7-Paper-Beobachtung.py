"""Opt-in observation adapter for an isolated R7 sweep and its offline replay.

Import observe_sweep to wrap the existing native sweep in an isolated driver.
Its observation directory must be precreated outside all runtime directories.
The CLI converts the immutable observations to the existing replay quote input
and optionally augments the existing export with byte-verified native candles.
"""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import zipfile
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path


def instant(value):
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.utcoffset() is None:
        raise ValueError("Timezone-aware observation required")
    return dt


def write_once(path, raw):
    try:
        with path.open("xb") as handle:
            handle.write(raw)
            handle.flush()
            os.fsync(handle.fileno())
    except FileExistsError:
        if path.read_bytes() != raw:
            raise


def encode(value):
    return (json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)+"\n").encode()


def observe_sweep(native, observation_dir, **kwargs):
    """Call the native sweep with caller-supplied isolated fixtures and record accepted quotes."""
    observation_dir = Path(observation_dir)
    target = observation_dir.resolve(strict=True)
    protected = [Path(kwargs[key]).resolve() for key in ("journal", "capture_dir", "ack_file")]
    if not target.is_dir() or any(target == p or p in target.parents or target in p.parents for p in protected):
        raise ValueError("Dedicated observation directory required")
    candidates = {}
    fetched = defaultdict(list)
    clock = kwargs["clock_now"]
    ticker = kwargs["ticker"]
    authorize = kwargs["authorize_candidate"]

    def candidate(row):
        decision = authorize(row)
        if decision.get("can_tick") is True:
            candidates[row["candidate_id"]] = row["altname"]
        return decision

    def observe(altname):
        raw = ticker(altname)
        if isinstance(raw, dict):
            fetched[altname].append((instant(clock()), raw.copy()))
        return raw

    sweep = native.run_position_sweep(**{**kwargs,"ticker":observe,"authorize_candidate":candidate})
    for state in sweep.get("positions", []):
        cid = state["candidate_id"]
        accepted = state.get("last_valid_quote_at_utc")
        if not accepted or state["status"] in ("UNKNOWN", "POSITION_CHECK_UNKNOWN"):
            continue
        at = instant(state["checked_at_utc"])
        observed = instant(accepted)
        matches = [raw for received,raw in fetched[candidates[cid]]
                   if received <= at and raw.get("bid") == state["bid_eur"]
                   and instant(raw.get("observed_at_utc", accepted)) == observed]
        if not matches or len({(raw["bid"],raw["ask"]) for raw in matches}) != 1:
            continue
        quote = matches[-1]
        record = {"kind":"R7_ACCEPTED_SWEEP_QUOTE_V1","series_id":kwargs["series_id"],
                  "candidate_id":cid,"pair":state["pair"],"at_utc":at.isoformat(),
                  "observed_at_utc":observed.isoformat(),"bid":quote["bid"],"ask":quote["ask"]}
        raw = encode(record)
        write_once(target/(hashlib.sha256(raw).hexdigest()+".json"),raw)
    return sweep


def _quote_records(blobs, series_id):
    grouped = defaultdict(dict)
    for name, raw in blobs:
        if len(raw) > 4096 or name != hashlib.sha256(raw).hexdigest():
            raise ValueError("Observation hash or size mismatch")
        rec = json.loads(raw)
        if rec["kind"] != "R7_ACCEPTED_SWEEP_QUOTE_V1" or rec["series_id"] != series_id:
            raise ValueError("Foreign observation")
        cid = rec["candidate_id"]
        at = instant(rec["at_utc"])
        quote = {k:rec[k] for k in ("pair","at_utc","observed_at_utc","bid","ask")}
        old=grouped[cid].get(at)
        if old is not None and any(old[k]!=quote[k] for k in quote):
            raise ValueError("Conflicting decision quotes")
        if "comparison_input" in rec:
            if old and "comparison_input" in old and old["comparison_input"]!=rec["comparison_input"]:
                raise ValueError("Conflicting decision input witnesses")
            quote["comparison_input"]=rec["comparison_input"]
        elif old and "comparison_input" in old:
            quote["comparison_input"]=old["comparison_input"]
        grouped[cid][at] = quote
    return {"kind":"R7_ORIGINAL_DECISION_QUOTES_V1","series_id":series_id,
            "candidates":{cid:[by_at[at] for at in sorted(by_at)] for cid,by_at in sorted(grouped.items())}}


def quote_tape(directory, series_id, *, native_capture=False):
    pattern = "*.quote" if native_capture else "*.json"
    return _quote_records(((p.stem,p.read_bytes()) for p in sorted(directory.glob(pattern))),series_id)


def archived_quote_blobs(archive):
    with zipfile.ZipFile(archive) as original:
        members = [m for m in original.infolist() if m.filename.replace(chr(92),"/").startswith("quotes/")]
        manifest = json.loads(original.read("manifest.json"))
        if (len(members) > 7200 or len({m.filename for m in members}) != len(members)
                or len(members) != manifest.get("quote_count", 0)
                or any(m.file_size > 4096 or
                       re.fullmatch(r"quotes/[a-f0-9]{64}\.quote",m.filename) is None for m in members)):
            raise ValueError("Archived quote inventory or capacity invalid")
        for member in members:
            yield Path(member.filename).stem, original.read(member)


def archived_quote_tape(archive, series_id):
    return _quote_records(archived_quote_blobs(archive), series_id)


def augment(old, source, out, *, checkpoint=lambda: None):
    with zipfile.ZipFile(old) as original, out.open("xb") as handle, zipfile.ZipFile(handle,"w",zipfile.ZIP_DEFLATED) as result:
        manifest = json.loads(original.read("manifest.json"))
        names = {name.replace(chr(92),"/") for name in original.namelist()}
        pairs = set()
        for name in original.namelist():
            checkpoint()
            if name == "manifest.json":
                continue
            raw = original.read(name)
            result.writestr(name, raw)
            if name.replace(chr(92),"/").startswith("journal/") and name.endswith(".json"):
                row = json.loads(raw)
                if ((row["phase"] == "PAPER_FILL" and row["result"] == "PAPER_FILLED")
                        or (row["phase"] == "SCANNER_CAPTURE" and row["result"] == "SEEN")):
                    pairs.add(row["pair"])
        snapshot_additions = 0
        for path in sorted(source.glob("*.json")):
            checkpoint()
            if not re.fullmatch(r"[a-f0-9]{64}",path.stem):
                continue
            raw = path.read_bytes()
            row = json.loads(raw)
            if row.get("kind") != "KRAKEN_CLOSED_1M_PATH_SNAPSHOT_V1" or row.get("pair") not in pairs:
                continue
            if (path.stem != hashlib.sha256(raw).hexdigest() or row.get("source") != "KRAKEN_SPOT_EUR_PUBLIC"
                    or row.get("orders") is not False or row.get("real_money_actions") is not False):
                raise ValueError("Native snapshot bytes or source failed verification")
            name = "capture_dir/"+path.name
            if name not in names:
                result.writestr(name, raw)
                snapshot_additions += 1
        quotes = [name for name in names if name.startswith("quotes/")]
        if len(quotes) > 7200:
            raise ValueError("Existing quote archive capacity exceeded")
        for path in sorted(source.glob("*.quote")):
            checkpoint()
            name = "quotes/"+path.name
            if name in names:
                continue
            if len(quotes) >= 7200 or path.is_symlink() or path.stat().st_size > 4096:
                raise ValueError("Quote archive capacity or source invalid")
            raw = path.read_bytes()
            row = json.loads(raw)
            if row["series_id"] != manifest["runtime"]["series_id"]:
                continue
            _quote_records(((path.stem,raw),),row["series_id"])
            quotes.append(name)
            result.writestr(name, raw)
        manifest["quote_count"] = len(quotes)
        manifest["capture_count"] += snapshot_additions
        manifest["byte_verified_supplemental_snapshots"] = snapshot_additions
        result.writestr("manifest.json",encode(manifest))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive",type=Path)
    parser.add_argument("observations",type=Path)
    parser.add_argument("--snapshots",type=Path)
    parser.add_argument("--output-dir",type=Path)
    parser.add_argument("--source-root",type=Path)
    parser.add_argument("--trial",type=Path)
    parser.add_argument("--horizon-minutes",type=int,default=120)
    args = parser.parse_args()
    if (args.source_root is None) != (args.trial is None):
        parser.error("--source-root and --trial must be supplied together")
    output = args.output_dir or Path(os.environ["USERPROFILE"])/"Downloads"
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    with zipfile.ZipFile(args.archive) as original:
        series = json.loads(original.read("manifest.json"))["runtime"]["series_id"]
    quotes = output/f"R7-Entscheidungsquotes-{stamp}.json"
    tape = quote_tape(args.observations,series)
    archive = args.archive
    if args.snapshots:
        archive = output/f"R7-Originaldaten-ergaenzt-{stamp}.zip"
        augment(args.archive,args.snapshots,archive)
        print(archive)
    write_once(quotes,encode(tape))
    print(quotes)
    if args.source_root:
        replay = Path(__file__).with_name("R7-Paper-Wirtschaftsreplay.py")
        result = output/f"R7-Wirtschaftsreplay-{stamp}.json"
        subprocess.run([sys.executable,"-B",str(replay),str(archive),str(args.source_root),
                        "--trial",str(args.trial),"--quotes",str(quotes),
                        "--horizon-minutes",str(args.horizon_minutes),"--output",str(result)],check=True)


if __name__ == "__main__":
    main()
