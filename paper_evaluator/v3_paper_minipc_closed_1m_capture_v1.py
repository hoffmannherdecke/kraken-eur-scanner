"""Read-only selective Kraken Spot EUR 1m capture reuse for V3 Paper followups.

Each invocation does ONE PUBLIC OHLC GET for a TRACKED candidate and persists
only closed 1m bars in a compact, append-only snapshot. Not a new scanner, not
a full market archive, not a scheduler. V2R4 and H3/H6 unchanged.
"""
from __future__ import annotations
import hashlib,json,os,time,urllib.parse,urllib.request
from bisect import bisect_left, bisect_right, insort
from collections import defaultdict, OrderedDict
from threading import Lock
from datetime import datetime,timezone,timedelta
from pathlib import Path
from typing import Any
from market_data.kraken_public_budget import (
    reserve_public_request, report_public_rate_limit, KrakenPublicBudgetDeferred,
)
import urllib.error,socket
from paper_evaluator.v3_experimental_paper_journal_v1 import publish_immutable_bytes

class PublicOHLCDeferred(RuntimeError):
    """Only a transient public source outage or unavailable recent bars, never disk/identity."""


class CaptureReadBudgetExceeded(RuntimeError):
    """Optional evidence scan exhausted its time budget; no partial proof."""


class CaptureOutsideRetainedCoverage(CaptureReadBudgetExceeded):
    """The live catalog cannot certify the requested historical start."""


class CaptureAssemblyPending(CaptureReadBudgetExceeded):
    """A verified native read prefix can be continued after a time slice."""


# Process-local navigation of the existing immutable original store. Nothing
# is written to a second data store, and offline archive/export readers continue
# to see every original at the identical path. Only the signed native owner
# enables this catalog; standalone/restore readers still read originals.
_capture_catalogs = {}
# Only unfinished native history reads are retained, never a partial result.
# Limit in-flight work to a small bounded share of the existing writer memory.
_assembly_work = OrderedDict()
_MAX_ASSEMBLY_WORK = 16
_MAX_ASSEMBLY_FILES = 30000
# The shortest existing local original retention window under storage pressure.
# Native warmup must cover this locally retained history, not just recent
# quote reuse: position decisions request a rolling >=240-minute path.
MIN_LOCAL_CAPTURE_RETENTION_HOURS = 12



def _snapshot_bytes(path):
    if (path.is_symlink() or getattr(path, "is_junction", lambda: False)()
            or not path.is_file() or not 0 < path.stat().st_size <= 1_000_000):
        raise ValueError("unsafe capture original")
    raw = path.read_bytes()
    if len(raw) > 1_000_000 or hashlib.sha256(raw).hexdigest() != path.stem:
        raise ValueError("corrupt capture SHA")
    return json.loads(raw)


def _snapshot_key(path, snap):
    if snap.get("kind") != "KRAKEN_CLOSED_1M_PATH_SNAPSHOT_V1":
        return None
    captured = timestamp(snap["captured_at_utc"])
    observed = timestamp(snap["observed_at_utc"])
    if observed > captured:
        return None  # same exclusion as assemble
    if (not isinstance(snap.get("pair"), str) or not snap["pair"].endswith("/EUR")
            or snap.get("source") != "KRAKEN_SPOT_EUR_PUBLIC"
            or snap.get("orders") is not False or snap.get("real_money_actions") is not False):
        raise ValueError("invalid original capture source")
    bars = snap["closed_bars"]
    if not isinstance(bars, list) or not bars or len(bars) > 720:
        raise ValueError("invalid original capture bars")
    if any(timestamp(bar["start_at_utc"])+timedelta(minutes=1)>observed for bar in bars):
        raise ValueError("open candle found in capture")
    return captured, path.stem, snap["pair"]


class OriginalCaptureCatalog:
    """One complete original-byte pass off the time-critical writer path.

    The native owner's existing lifetime lock excludes other capture writers
    and restoration. Every native publication enters this catalog. During the
    initial pass new files are registered separately, then merged atomically.
    No incomplete inventory is readable; a lookup always reopens and hashes
    the selected originals, never trusts cached prices or filesystem mtime.
    """
    def __init__(self, root):
        self.root = root
        self.lock = Lock()
        self.writing = set()
        self.added = {}
        self.by_pair = None
        self.failure = None
        self.building = False
        self.recent_since = None
        self.keys = {}

    def before_write(self, path):
        with self.lock:
            self.writing.add(path.stem)

    def after_write(self, path, snapshot, succeeded):
        with self.lock:
            self.writing.discard(path.stem)
            if not succeeded:
                self.failure = ValueError("capture publication incomplete")
                return
            key = _snapshot_key(path, snapshot)
            if key is None:
                self.failure = ValueError("invalid newly published capture")
                return
            at, digest, pair = key
            if self.by_pair is None:
                self.added[digest] = key
                return
            self.keys[digest] = (at, pair)
            row = (at, digest)
            entries = self.by_pair[pair]
            i = bisect_left(entries, row)
            if i == len(entries) or entries[i] != row:
                entries.insert(i, row)

    def build(self, *, checkpoint=lambda: None, recent_since=None):
        with self.lock:
            if self.building or (self.by_pair is not None and self.failure is None):
                return
            # Rebuild from every immutable original after a failed publication
            # or read. Do not permanently cache a failure or expose a partial
            # index; a real hash/identity conflict still fails the full pass.
            self.by_pair = None
            self.recent_since = recent_since
            self.keys.clear()
            self.added.clear()
            self.failure = None
            self.building = True
        records = {}
        try:
            with os.scandir(self.root) as entries:
                for n, entry in enumerate(entries):
                    if not entry.name.endswith(".json"):
                        # Immutable quote filenames are not candle inputs.
                        # Yield even on large quote-only directories, but do
                        # not pace them like verified snapshot disk reads.
                        if n % 128 == 0:
                            checkpoint()
                        continue
                    checkpoint()
                    # File-clock selection is only a navigation hint. The
                    # exact original time, bytes and SHA of every chosen file
                    # are still verified; older optional history is not claimed.
                    if recent_since is not None and entry.stat(follow_symlinks=False).st_mtime < recent_since.timestamp():
                        continue
                    path = Path(entry.path)
                    with self.lock:
                        if path.stem in self.writing or path.stem in self.added:
                            continue  # publisher merges its verified bytes
                    key = _snapshot_key(path, _snapshot_bytes(path))
                    if key is not None:
                        records[path.stem] = key
            # Sorting all originals is a once-per-process background task.
            # Do not hold the writer lock over disk reads or a full sort.
            by_pair = defaultdict(list)
            for a,d,p in records.values():
                by_pair[p].append((a,d))
            for items in by_pair.values():
                items.sort()
            with self.lock:
                if isinstance(self.failure, ValueError):
                    raise self.failure
                for digest, (at, _, pair) in self.added.items():
                    if digest not in records:
                        insort(by_pair[pair], (at,digest))
                self.by_pair = by_pair
                self.keys = {digest: (at, pair) for pair, entries in by_pair.items() for at, digest in entries}
                self.added.clear()
                self.failure = None
        except Exception as exc:
            with self.lock:
                self.failure = exc
            raise
        finally:
            with self.lock:
                self.building = False

    def paths(self, since, until, pair=None, *, maximum=None, latest_only=False):
        with self.lock:
            if self.failure is not None:
                if not isinstance(self.failure, ValueError):
                    raise CaptureReadBudgetExceeded("capture inventory read unavailable")
                raise ValueError("capture inventory integrity failure") from self.failure
            if self.by_pair is None or self.writing:
                raise CaptureReadBudgetExceeded("complete capture inventory pending")
            if self.recent_since is not None and since < self.recent_since:
                raise CaptureOutsideRetainedCoverage("optional historical inventory outside retained coverage")
            groups = self.by_pair.values() if pair is None else (self.by_pair.get(pair, ()),)
            selected = []
            for entries in groups:
                lo = bisect_left(entries, (since, ""))
                hi = bisect_right(entries, (until, "z"))
                if latest_only:
                    lo=max(lo,hi-1)
                if maximum is not None and len(selected)+hi-lo > maximum:
                    raise CaptureReadBudgetExceeded("recent capture index capacity exceeded")
                selected.extend(entries[lo:hi])
        return (self.root/(digest+".json") for _,digest in selected)

    def discard(self, path):
        """After verified archive retirement under the existing native owner."""
        with self.lock:
            self.added.pop(path.stem, None)
            key = self.keys.pop(path.stem, None)
            if key is not None and self.by_pair is not None:
                at, pair = key
                self.by_pair[pair].remove((at, path.stem))
                if self.recent_since is not None:
                    self.recent_since = max(self.recent_since, at + timedelta(microseconds=1))

    def history_page(self, since, until, pair, cursor, seen):
        """One bounded page of the exact chronological original interval.

        The cursor's rank detects insertion/removal in an already read prefix.
        No entire >30k selection is materialized or required before progress.
        """
        with self.lock:
            if self.failure is not None:
                if not isinstance(self.failure, ValueError):
                    raise CaptureReadBudgetExceeded("capture inventory read unavailable")
                raise ValueError("capture inventory integrity failure") from self.failure
            if self.by_pair is None or self.writing:
                raise CaptureReadBudgetExceeded("complete capture inventory pending")
            if self.recent_since is not None and since < self.recent_since:
                raise CaptureOutsideRetainedCoverage("optional historical inventory outside retained coverage")
            entries = self.by_pair.get(pair, ())
            lo = bisect_left(entries, (since, ""))
            hi = bisect_right(entries, (until, "z"))
            start = bisect_right(entries, cursor) if cursor is not None else lo
            if start-lo != seen or start > hi or (cursor is not None and entries[start-1] != cursor):
                raise ValueError("verified capture prefix changed during resumed assembly")
            return entries[start:min(hi, start+min(128,_MAX_ASSEMBLY_FILES))]



def enable_original_capture_catalog(root):
    """Called only from the existing signed, lifetime-locked native owner."""
    root = Path(root).resolve(strict=True)
    return _capture_catalogs.setdefault(root, OriginalCaptureCatalog(root))


def original_capture_catalog(root):
    return _capture_catalogs.get(Path(root).resolve())


def timestamp(x:str)->datetime:
    d=datetime.fromisoformat(x.replace("Z","+00:00"))
    if d.tzinfo is None:raise ValueError("timezone-aware clock required")
    return d.astimezone(timezone.utc)
def now()->datetime:return datetime.now(timezone.utc)
def capture_public_1m(*,pair:str,altname:str,outdir:Path,
                      loader=None,clock=now)->dict[str,Any]:
    if not pair.endswith("/EUR") or not altname.isalnum():
        raise ValueError("current confirmed Kraken EUR altname required")
    if not outdir.is_dir() or outdir.is_symlink():
        raise ValueError("host-created local capture directory required")
    if loader is None:
        def loader(symbol):
            query=urllib.parse.urlencode({"pair":symbol,"interval":1})
            request=urllib.request.Request("https://api.kraken.com/0/public/OHLC?"+query,
                        headers={"User-Agent":"v3-mini-pc-followup-spot-readonly/1"})
            reserve_public_request(request.full_url,max_wait_seconds=1.5)
            try:
                with urllib.request.urlopen(request,timeout=9) as response:
                    payload=json.loads(response.read(1_000_000).decode("utf-8"))
            except urllib.error.HTTPError as exc:
                if exc.code==429:
                    report_public_rate_limit(request.full_url,http_status=429)
                raise
            except (urllib.error.URLError, TimeoutError, ConnectionError):
                raise
            except Exception as exc:
                # The actual external read failed; budget and source validation
                # are outside this boundary and are never bypassed.
                raise PublicOHLCDeferred("PUBLIC_OHLC_TEMPORARY_TRANSPORT") from exc
            report_public_rate_limit(request.full_url,payload)
            return payload
    started=clock()
    try:
        resp=loader(altname)
    except KrakenPublicBudgetDeferred as exc:
        # The shared public rate budget denied this request before HTTP.
        # Defer optional source capture, not the writer; never bypass the budget.
        raise PublicOHLCDeferred("PUBLIC_OHLC_BUDGET_DEFERRED") from exc
    except urllib.error.HTTPError as exc:
        if exc.code not in (408, 429, 500, 502, 503, 504):
            raise
        raise PublicOHLCDeferred("PUBLIC_OHLC_TEMPORARY_HTTP") from exc
    except urllib.error.URLError as exc:
        reason=exc.reason
        if not (isinstance(reason,(TimeoutError,ConnectionError)) or
                isinstance(reason,socket.gaierror) and reason.errno==socket.EAI_AGAIN):
            raise
        raise PublicOHLCDeferred("PUBLIC_OHLC_TEMPORARY_TRANSPORT") from exc
    except (TimeoutError,ConnectionError) as exc:
        raise PublicOHLCDeferred("PUBLIC_OHLC_TEMPORARY_TRANSPORT") from exc
    received=clock()
    # A recognized temporary API response is not a valid price source. Do
    # not accept partial data or silently convert arbitrary API errors.
    transient_api_errors={"EService:Unavailable", "EService:Busy",
                          "EAPI:Rate limit exceeded"}
    errors=resp.get("error") if isinstance(resp,dict) else None
    if (isinstance(errors,list) and errors
            and all(isinstance(e,str) and e in transient_api_errors for e in errors)):
        raise PublicOHLCDeferred("PUBLIC_OHLC_TEMPORARY_API")
    result=resp.get("result") if isinstance(resp,dict) and not resp.get("error") else None
    if not isinstance(result,dict):
        raise ValueError("Kraken Spot EUR 1m source unavailable")
    entries=[v for k,v in result.items() if k!="last"]
    if len(entries)!=1 or not isinstance(entries[0],list):
        raise ValueError("ambiguous Kraken 1m array")
    rows=[]
    for raw in entries[0]:
        if not isinstance(raw,list) or len(raw)<7:raise ValueError("invalid 1m OHLC")
        at=datetime.fromtimestamp(int(raw[0]),timezone.utc)
        if at+timedelta(minutes=1)>started:continue
        op,hi,lo,close=(float(raw[k]) for k in (1,2,3,4))
        if not 0<lo<=min(op,close)<=max(op,close)<=hi:
            raise ValueError("malformed real Kraken OHLC")
        rows.append({"start_at_utc":at.isoformat(),"open":op,"high":hi,
                     "low":lo,"close":close})
    if not rows:
        raise PublicOHLCDeferred("PUBLIC_OHLC_NO_CLOSED_MINUTE")
    rows.sort(key=lambda x:x["start_at_utc"])
    if len({x["start_at_utc"] for x in rows})!=len(rows):
        raise ValueError("duplicate 1m source times")
    # Kraken can return hundreds of historical candles on EVERY 5-minute
    # observation. They were not observed prospectively and would later be
    # rejected by assemble() (maximum supported live lag is 60 minutes).
    # Keep only candles within that exact provenance ceiling: no additional
    # request, no lossy compression of eligible bars, and no unbounded
    # duplicate raw OHLC archives for the future one-writer Paper path.
    returned_closed_count=len(rows)
    rows=[bar for bar in rows
          if received-(timestamp(bar["start_at_utc"])+timedelta(minutes=1))
          <=timedelta(minutes=60)]
    if not rows:
        raise PublicOHLCDeferred("PUBLIC_OHLC_NO_RECENT_CLOSED_MINUTE")
    report={"kind":"KRAKEN_CLOSED_1M_PATH_SNAPSHOT_V1",
            "source":"KRAKEN_SPOT_EUR_PUBLIC","pair":pair,"altname":altname,
            "observed_at_utc":started.isoformat(),
            "captured_at_utc":received.isoformat(),
            "closed_bars":rows,"orders":False,"real_money_actions":False}
    data=(json.dumps(report,separators=(",",":"),sort_keys=True)+"\n").encode()
    digest=hashlib.sha256(data).hexdigest()
    p=outdir/(digest+".json")
    catalog = original_capture_catalog(outdir)
    if catalog is not None:
        catalog.before_write(p)
    succeeded = False
    try:
        publish_immutable_bytes(p, data, conflict_message="capture digest collision")
        succeeded = True
    finally:
        if catalog is not None:
            catalog.after_write(p, report, succeeded)
    return {"status":"CLOSED_KRAKEN_1M_SNAPSHOT_SAVED",
            "count":len(rows),
            "historical_closed_rows_not_archived":returned_closed_count-len(rows),
            "sha256":digest,"file":str(p),
            "observed_at_utc":started.isoformat(),"captured_at_utc":received.isoformat()}

def assemble(*,snapshots:Path,pair:str,entry_at_utc:str,
             observed_at_utc:str,max_live_capture_lag_minutes:int=15,
             deadline:float|None=None,monotonic=time.monotonic,
             last_bar_before_utc:str|None=None, quarantine_conflicts:bool=False)->dict[str,Any]:
    if not snapshots.is_dir() or snapshots.is_symlink():
        raise ValueError("capture folder missing or symlink")
    if type(max_live_capture_lag_minutes) is not int or not 1<=max_live_capture_lag_minutes<=60:
        raise ValueError("bounded live-capture delay required")
    # No historical backfill from next day's OHLC may masquerade as
    # actually archived capture: only witnessed snapshots count.
    entry=timestamp(entry_at_utc);now_at=timestamp(observed_at_utc)
    end = timestamp(last_bar_before_utc) if last_bar_before_utc is not None else None
    if end is not None and end <= entry:
        raise ValueError("invalid capture evidence interval")
    # A valid prospective candle before end cannot be captured later than
    # its close plus the unchanged capture lag (one extra minute is inclusive).
    last_capture = min(now_at, end+timedelta(minutes=1+max_live_capture_lag_minutes)) if end else now_at
    catalog = original_capture_catalog(snapshots)
    all_rows={}
    conflicts=set()
    work_key=None
    state=None
    def check_budget():
        if deadline is not None and monotonic() >= deadline:
            raise CaptureReadBudgetExceeded("capture assembly time budget exhausted")
    def stamp(path):
        if path.is_symlink() or getattr(path,"is_junction",lambda:False)():
            raise ValueError("unsafe capture original")
        st=path.stat()
        return st.st_size,st.st_mtime_ns,st.st_ctime_ns
    check_budget()
    def files():
        if catalog is not None:
            yield from catalog.paths(entry, last_capture, pair, maximum=_MAX_ASSEMBLY_FILES)
            return
        with os.scandir(snapshots) as entries:
            for item in entries:
                check_budget()
                if item.name.endswith(".json"):
                    yield Path(item.path)
    # For native history, freeze the evidence clock and retain only a cursor,
    # bounded minute results and a streaming stamp digest. A second incremental
    # pass validates a resumed prefix once, rather than rescanning it on every
    # time slice. Live evidence is never claimed beyond the frozen capture clock.
    if catalog is not None and deadline is not None and end is not None:
        work_key=(str(snapshots.resolve()),pair,entry,end,max_live_capture_lag_minutes,quarantine_conflicts)
        state=_assembly_work.get(work_key)
        if state is not None and now_at < state["observed"]:
            _assembly_work.pop(work_key,None)
            state=None
        if state is None:
            state={"observed":now_at,"observed_text":observed_at_utc,"until":last_capture,
                   "cursor":None,"index":0,"rows":{},"conflicts":set(),
                   "digest":hashlib.sha256(),"verify_cursor":None,"verify_index":0,
                   "verify_digest":hashlib.sha256(),"verifying":False,"resumed":False}
            if len(_assembly_work)>=_MAX_ASSEMBLY_WORK:
                _assembly_work.popitem(last=False)
            _assembly_work[work_key]=state
        else:
            state["resumed"]=True
            _assembly_work.move_to_end(work_key)
        now_at=state["observed"]
        observed_at_utc=state["observed_text"]
        all_rows=state["rows"]
        conflicts=state["conflicts"]
    def stamp_digest(digest, row, identity):
        digest.update(repr((row,identity)).encode("utf-8"))
    def selected_files():
        if state is None:
            for path in files():
                yield None,path
            return
        while not state["verifying"]:
            check_budget()
            page=catalog.history_page(entry,state["until"],pair,state["cursor"],state["index"])
            if not page:
                state["verifying"]=True
                break
            for row in page:
                yield row,snapshots/(row[1]+".json")
    try:
        for row,p in selected_files():
            check_budget()
            before=stamp(p) if state is not None else None
            snap=_snapshot_bytes(p)
            # Commit a verified file as one unit. Timeouts inside it leave
            # the preceding prefix reusable; no partially verified candles.
            local_rows={}
            local_conflicts=set()
            if snap.get("kind")=="KRAKEN_CLOSED_1M_PATH_SNAPSHOT_V1" and snap.get("pair")==pair:
                observed=timestamp(snap["observed_at_utc"])
                captured=timestamp(snap["captured_at_utc"])
                if observed<=captured<=now_at:
                    if (snap.get("source") != "KRAKEN_SPOT_EUR_PUBLIC"
                            or snap.get("orders") is not False or snap.get("real_money_actions") is not False):
                        raise ValueError("invalid original capture source")
                    for b in snap["closed_bars"]:
                        check_budget()
                        at=timestamp(b["start_at_utc"])
                        if at+timedelta(minutes=1)>observed:raise ValueError("open candle found in capture")
                        if at<entry or (end is not None and at>=end):continue
                        if captured-(at+timedelta(minutes=1))>timedelta(minutes=max_live_capture_lag_minutes):continue
                        key=at.isoformat()
                        prior=local_rows.get(key,all_rows.get(key))
                        if prior is not None and prior!=b:
                            if not quarantine_conflicts:
                                raise ValueError("different captured prices for same closed 1m")
                            local_conflicts.add(key)
                        if key not in conflicts and key not in local_conflicts:
                            local_rows[key]=b
            if state is not None and stamp(p)!=before:
                raise ValueError("capture original changed during verification")
            conflicts.update(local_conflicts)
            all_rows.update(local_rows)
            for key in local_conflicts:
                all_rows.pop(key,None)
            if len(all_rows)+len(conflicts)>5000 and state is not None:
                raise ValueError("bounded historical minute path exceeded")
            if state is not None:
                stamp_digest(state["digest"],row,before)
                state["cursor"]=row
                state["index"]+=1
        if state is not None and state["resumed"]:
            while True:
                check_budget()
                page=catalog.history_page(entry,state["until"],pair,state["verify_cursor"],state["verify_index"])
                if not page:
                    if (state["verify_index"] != state["index"]
                            or state["verify_digest"].digest() != state["digest"].digest()):
                        raise ValueError("verified capture original changed during resumed assembly")
                    break
                for row in page:
                    check_budget()
                    stamp_digest(state["verify_digest"],row,stamp(snapshots/(row[1]+".json")))
                    state["verify_cursor"]=row
                    state["verify_index"]+=1
        check_budget()
    except CaptureOutsideRetainedCoverage:
        if work_key is not None:
            _assembly_work.pop(work_key,None)
        raise
    except CaptureReadBudgetExceeded as exc:
        if state is not None and state["index"]:
            raise CaptureAssemblyPending("verified capture prefix ready to resume") from exc
        raise
    except Exception:
        if work_key is not None:
            _assembly_work.pop(work_key,None)
        raise
    if work_key is not None:
        _assembly_work.pop(work_key,None)
    return {"kind":"KRAKEN_CLOSED_1M_PATH_CAPTURE_V1",
            "source":"KRAKEN_SPOT_EUR_PUBLIC","pair":pair,
            "captured_at_utc":observed_at_utc,
            "closed_bars":[all_rows[k] for k in sorted(all_rows)],
            "source_snapshots_with_conflicts":bool(conflicts),
            **({"excluded_conflicting_minutes":sorted(conflicts)} if conflicts else {}),
            "no_future_backfill":True,
            "max_original_snapshot_lag_minutes":max_live_capture_lag_minutes,
            "historical_late_backfill_excluded":True}


def require_prospective_assembled_path(*,assembled:dict[str,Any],pair:str,allow_excluded_conflicts:bool=False)->None:
    """Structural provenance gate for already assembled public Kraken 1m data.

    This is NOT independent host/Cloud authentication. Actual exchange 1m
    snapshots must already have been verified by assemble(): per-file SHA
    against original persisted bytes, observed/closed clock, original live
    witness lag and immutable duplicate-price rejection. Requiring all of
    its exact status flags prevents callers from directly feeding arbitrary
    timestamp-matching historical OHLC into a mature Paper followup.
    """
    if (not isinstance(assembled,dict)
            or assembled.get("kind")!="KRAKEN_CLOSED_1M_PATH_CAPTURE_V1"
            or assembled.get("source")!="KRAKEN_SPOT_EUR_PUBLIC"
            or assembled.get("pair")!=pair
            or assembled.get("no_future_backfill") is not True
            or assembled.get("historical_late_backfill_excluded") is not True
            or (assembled.get("source_snapshots_with_conflicts") is not False and
                not (allow_excluded_conflicts and assembled.get("source_snapshots_with_conflicts") is True))):
        raise ValueError("verified prospective assembled Kraken 1m capture required")
    lag=assembled.get("max_original_snapshot_lag_minutes")
    if type(lag) is not int or not 1<=lag<=15:
        raise ValueError("strict 15-minute original source witness lag required")
    bars=assembled.get("closed_bars")
    if not isinstance(bars,list) or len(bars)>5000:
        raise ValueError("bounded verified 1m bars required")
    captured=timestamp(assembled["captured_at_utc"])
    excluded=assembled.get("excluded_conflicting_minutes",[])
    if (not isinstance(excluded,list) or len(excluded)>5000
            or bool(excluded)!=assembled.get("source_snapshots_with_conflicts")
            or any(not isinstance(item,str) for item in excluded)):
        raise ValueError("invalid excluded conflict evidence")
    conflict_times={timestamp(item) for item in excluded}
    if len(conflict_times)!=len(excluded) or any(t.second or t.microsecond or t+timedelta(minutes=1)>captured for t in conflict_times):
        raise ValueError("invalid conflicting minute")
    previous=None
    for row in bars:
        if not isinstance(row,dict) or "start_at_utc" not in row:
            raise ValueError("invalid closed minute source row")
        moment=timestamp(row["start_at_utc"])
        if (moment.second!=0 or moment.microsecond!=0 or moment in conflict_times
                or moment+timedelta(minutes=1)>captured
                or (previous is not None and moment<=previous)):
            raise ValueError("open duplicate or unordered minute evidence")
        previous=moment

def conflicts_in_horizon(assembled, entry, hours):
    first=entry.replace(second=0,microsecond=0)
    if first<entry:first+=timedelta(minutes=1)
    end=first+timedelta(hours=hours)
    return any(first<=timestamp(item)<end for item in assembled.get("excluded_conflicting_minutes",[]))


def early_path_coverage(*,assembled:dict[str,Any],entry_at_utc:str,
                        observed_at_utc:str)->dict[str,Any]:
    """Pure early-warning check on ALREADY captured, trustworthy 1m snapshots.

    This is not an OHLC backfill or another source poll. Detect genuine gaps
    before a 6/24h final receipt irreversibly becomes CENSORED. The 2-minute
    stable clock margin excludes the newest exchange candle. An old missing
    minute is not repaired using an OHLC response fetched after the fact.
    """
    if (not isinstance(assembled,dict)
            or assembled.get("kind")!="KRAKEN_CLOSED_1M_PATH_CAPTURE_V1"
            or assembled.get("source")!="KRAKEN_SPOT_EUR_PUBLIC"
            or assembled.get("no_future_backfill") is not True):
        raise ValueError("verified prospective assembled 1m path required")
    bars=assembled.get("closed_bars")
    if not isinstance(bars,list) or len(bars)>5000:
        raise ValueError("bounded closed 1m evidence required")
    at=timestamp(observed_at_utc)
    entry=timestamp(entry_at_utc)
    if at<entry:
        raise ValueError("source observation cannot predate candidate")
    first=entry.replace(second=0,microsecond=0)
    if first<entry:
        first+=timedelta(minutes=1)
    last_stable=(at-timedelta(minutes=2)).replace(second=0,microsecond=0)-timedelta(minutes=1)
    # A single candidate is tracked for at most the already supported 72h.
    last_stable=min(last_stable,first+timedelta(minutes=72*60-1))
    start_times=set()
    for bar in bars:
        if not isinstance(bar,dict):
            raise ValueError("invalid prospective minute evidence")
        t=timestamp(bar["start_at_utc"])
        if t in start_times or t.second or t.microsecond:
            raise ValueError("duplicate or non-minute 1m evidence")
        start_times.add(t)
    missing=0
    first_missing=None
    old_gap=False
    contiguous_prefix=0
    prefix_active=True
    cursor=first
    while cursor<=last_stable:
        if cursor in start_times:
            if prefix_active:
                contiguous_prefix+=1
        else:
            missing+=1
            if first_missing is None:
                first_missing=cursor
            prefix_active=False
            if at-(cursor+timedelta(minutes=1))>timedelta(minutes=15):
                old_gap=True
        cursor+=timedelta(minutes=1)
    expected=max(0,int((last_stable-first).total_seconds()//60)+1)
    status=("WAIT_FIRST_STABLE_MINUTE" if expected==0
            else "SOURCE_1M_GAP_PAST_PROVENANCE_LIMIT" if old_gap
            else "SOURCE_1M_RECENT_GAP_MONITOR" if missing
            else "CONTIGUOUS_PROSPECTIVE_1M_AS_OF_STABLE_CUTOFF")
    return {
        "kind":"V3_EARLY_1M_PROSPECTIVE_COVERAGE_READONLY_V1",
        "status":status,
        "first_expected_start_utc":first.isoformat(),
        "first_missing_start_utc":first_missing.isoformat() if first_missing else None,
        "expected_stable_minutes":expected,
        "missing_stable_minutes":missing,
        "contiguous_prefix_minutes":contiguous_prefix,
        "gap_past_15m_provenance_limit":old_gap,
        "retroactive_market_labels_authorized":False,
        "model_http_calls":0,"new_schedules":0,"orders":False,
    }
