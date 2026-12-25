#!/usr/bin/env python3
"""One-shot V3 Paper append-only Mini-PC -> Supabase relay. No service key.

No activation endpoint, no orders, no V2R4 runtime modifications, no schedule.
Only push bytes already durably journalled on the isolated V3 host directory.
"""
from __future__ import annotations
import ssl
import time
import argparse,hashlib,json,os,re,urllib.request,urllib.error,uuid
from pathlib import Path
from typing import Any

ENDPOINT="https://nlgzjmqgwueojlyqmoru.supabase.co/functions/v1/v3-paper-evidence-relay"
REVISION="V3-EXPERIMENTAL-PAPER-20261011-ALL-LESSONS-001"
# Identity-only accidental-misuse fence: the original native OS owner
# (in selective_tick) must explicitly grant post-CAS non-CANARY receipt sync.
# Not a physical authentication secret or independent release authorization.
_RELEASED_CLOUD_SYNC_NATIVE_OWNER=object()

def batch(journal:Path,series_id:str,acked:set[str],limit:int=30,*,prioritize_trade=False)->list[dict[str,Any]]:
    rows, trades=[],[]
    trade_phases={"PAPER_FILL","PAPER_STAGE2","PAPER_PARTIAL_EXIT","PAPER_STOP_UPDATE","PAPER_EXIT"}
    if not journal.is_dir() or journal.is_symlink():
        raise ValueError("separate existing V3 host journal required")
    # The directory listing already supplies file type on Windows. Do not
    # issue two additional path-stat calls for every ACKed receipt.
    with os.scandir(journal) as entries:
        originals = sorted((entry for entry in entries if entry.name.endswith(".json")),
                           key=lambda entry: entry.name)
    for entry in originals:
        if entry.is_symlink() or not entry.is_file(follow_symlinks=False):
            raise ValueError("unsafe V3 receipt path")
        p = Path(entry.path)
        # In the native locked path the position/journal fold independently
        # validates originals. ACK enumeration need not reparse already ACKed
        # bytes; only immutable, still-pending receipts can be posted.
        if prioritize_trade and p.stem in acked:
            continue
        raw=p.read_bytes()
        if len(raw)>16000:raise ValueError("too large receipt")
        r=json.loads(raw)
        if r.get("series_id")!=series_id:continue
        if r.get("revision")!=REVISION or r.get("real_money_actions") is not False:
            raise ValueError("unsafe V3 receipt")
        event_id=hashlib.sha256("|".join(str(r[k]) for k in
            ("series_id","candidate_id","phase","event_key")).encode()).hexdigest()
        if p.stem!=event_id:raise ValueError("local filename/canonical event identity conflict")
        if event_id in acked:continue
        envelope={"event_id":event_id,"sha256":hashlib.sha256(raw).hexdigest(),
                  "canonical_json":raw.decode("utf-8")}
        if prioritize_trade and r["phase"] in trade_phases:
            trades.append(envelope)
            if len(trades)>=limit:break
        elif len(rows)<limit:
            rows.append(envelope)
            if not prioritize_trade and len(rows)>=limit:break
    return (trades+rows)[:limit]


def _post_to_existing_relay(url:str,token:str,payload:dict[str,Any], *, timeout: int = 25)->dict[str,Any]:
    """Original authenticated Edge transport; bounded response, no logging tokens."""
    request=urllib.request.Request(
        url,data=json.dumps(payload).encode("utf-8"),method="POST",
        headers={"Content-Type":"application/json",
                 "X-V3-Paper-Evidence-Token":token,
                 "User-Agent":"minipc-v3-paper-cloud/1"})
    with urllib.request.urlopen(request,timeout=timeout) as response:
        return json.loads(response.read(50000).decode("utf-8"))


class TransientCloudReadUnavailable(ValueError):
    """The active-series read exhausted its retry on transient transport errors."""


class TransientCloudReceiptAckUnavailable(ValueError):
    """A released series receipt upload has no confirmed transport outcome."""


def cloud_transport_exception_detail(exc: BaseException) -> dict[str, Any] | None:
    """Retain typed original transport evidence, never URLs, text or credentials."""
    original = exc.__cause__
    if not isinstance(original, OSError):
        return None
    reason = original.reason if isinstance(original, urllib.error.URLError) else original
    detail: dict[str, Any] = {"exception_class": type(original).__name__[:100]}
    if isinstance(reason, BaseException):
        detail["reason_class"] = type(reason).__name__[:100]
    if isinstance(original, urllib.error.HTTPError):
        detail["http_status"] = original.code
    for key in ("errno", "winerror", "verify_code"):
        value = getattr(reason, key, None)
        if type(value) is int:
            detail[key] = value
    return detail


def _read_transport_retry_eligible(exc: Exception) -> bool:
    # Only the external request boundary uses this rule. Never interpret a
    # failed request as an active series or as an accepted receipt.
    if isinstance(exc, urllib.error.HTTPError):
        return exc.code in (408, 425, 429) or 500 <= exc.code < 600
    reason = exc.reason if isinstance(exc, urllib.error.URLError) else exc
    return not isinstance(reason, ssl.SSLError)


def read_active_paper_series(*,series_id:str,token:str,
        relay_url:str=ENDPOINT,post=None)->dict[str,Any]:
    """One authenticated, read-only live Supabase source through SAME relay.

    This callback can be passed to the existing release-bound V3 single
    native-owner functions. Its response is NOT physical owner verification,
    CAS proof, six E2E release receipts, budget approval or activation.
    Never silently fall back to a local JSON config or an old CANARY series.
    """
    if (not isinstance(series_id,str)
            or re.fullmatch(r"PAPER-V3-[0-9]{8}T[0-9]{6}Z",series_id) is None
            or not isinstance(token,str) or not 24<=len(token)<=512):
        raise ValueError("exact non-CANARY Paper series and relay credential required")
    payload={"action":"read_active_paper_series","series_id":series_id}
    try:
        reply = (post or _post_to_existing_relay)(relay_url, token, payload)
    except Exception as exc:
        if not _read_transport_retry_eligible(exc):
            raise ValueError("authenticated original Cloud readback unavailable") from exc
        # Repeat only the read-only action. Keep the extra wait short and
        # leave the original reply validation and writer gates in place.
        time.sleep(0.25)
        try:
            if post is None:
                reply = _post_to_existing_relay(relay_url, token, payload, timeout=5)
            else:
                reply = post(relay_url, token, payload)
        except Exception as retry_exc:
            if _read_transport_retry_eligible(retry_exc):
                raise TransientCloudReadUnavailable(
                    "temporary active Paper series readback unavailable"
                ) from retry_exc
            raise ValueError("authenticated original Cloud readback unavailable") from retry_exc
    if (not isinstance(reply,dict) or reply.get("ok") is not True
            or reply.get("kind")!="V3_PAPER_ACTIVE_SERIES_READONLY_V1"
            or reply.get("series_id")!=series_id
            or reply.get("status")!="active"
            or reply.get("strategy_revision")!=REVISION
            or reply.get("read_only") is not True
            or reply.get("orders") is not False
            or reply.get("real_money_actions") is not False
            or reply.get("cloud_cas_performed") is not False
            or reply.get("physical_release_proofs_credited")!=0
            or not isinstance(reply.get("observed_at_utc"),str)
            or not isinstance(reply.get("config"),dict)):
        raise ValueError("authenticated Cloud Paper-series release response not verified")
    # Only the original native owner validates observed clock freshness,
    # exact repo/bundle/strategy SHA pins and old V2R4 no-rearm/aftercare
    # with physical task/Cloud evidence. Never synthesize missing flags here.
    original={key:reply[key] for key in (
        "series_id","status","strategy_revision","observed_at_utc","config")}
    # Optional additive projection. Its amount is validated under the native
    # lock; absent/malformed budget must not break the original release read.
    if "paper_budget" in reply: original["paper_budget"]=reply["paper_budget"]
    return original


def _replace_json(path: Path, value: dict[str, Any]) -> None:
    tmp=path.with_name(path.name+"."+uuid.uuid4().hex+".tmp")
    try:
        with tmp.open("x",encoding="utf-8") as f:
            json.dump(value,f,sort_keys=True);f.flush();os.fsync(f.fileno())
        os.replace(tmp,path)
    finally:
        tmp.unlink(missing_ok=True)


def sync_once(*,journal:Path,series_id:str,ack_file:Path,token:str,
              relay_url:str=ENDPOINT,post=None,
              _released_cloud_sync_capability:object=None)->dict[str,Any]:
    if not series_id.startswith("PAPER-V3-") or len(token)<24:
        raise ValueError("V3 identity or relay token missing")
    # A real non-CANARY Paper series must never be able to post its original
    # receipts through the CANARY-only CLI or a parallel worker. The caller
    # must hold the original native OS lock AND verify fresh active Cloud
    # series + release SHA pins before invoking the existing sync_once.
    if (re.fullmatch(r"PAPER-V3-[0-9]{8}T[0-9]{6}Z",series_id)
            and _released_cloud_sync_capability is not _RELEASED_CLOUD_SYNC_NATIVE_OWNER):
        raise ValueError("released V3 Paper Cloud sync requires locked active-series owner")
    if ack_file.exists():
        state=json.loads(ack_file.read_text("utf-8"))
        if state.get("series_id")!=series_id or state.get("revision")!=REVISION:
            raise ValueError("cloud acknowledgement from another series")
    else:
        state={"schema":1,"series_id":series_id,"revision":REVISION,"acked":[]}
    if not ack_file.parent.is_dir():
        raise ValueError("ACK root missing, no implicit runtime directory")
    acked=set(state["acked"])
    out=batch(journal,series_id,acked,
              prioritize_trade=_released_cloud_sync_capability is _RELEASED_CLOUD_SYNC_NATIVE_OWNER)
    if not out:return {"status":"NO_UNSYNCED_V3_RECEIPTS","count":0,"paper_only":True}
    payload={"action":"sync_paper_receipts","series_id":series_id,
             "strategy_revision":REVISION,"receipts":out}
    try:
        response = (post or _post_to_existing_relay)(relay_url, token, payload)
    except Exception as exc:
        if (_released_cloud_sync_capability is _RELEASED_CLOUD_SYNC_NATIVE_OWNER
                and _read_transport_retry_eligible(exc)):
            # The next authorized cycle resends immutable receipts. The relay
            # accepts existing event IDs only when their content hashes match.
            raise TransientCloudReceiptAckUnavailable(
                "temporary Paper receipt acknowledgement unavailable"
            ) from exc
        raise
    if (not isinstance(response,dict) or response.get("ok") is not True
            or response.get("accepted_receipts")!=len(out)
            or response.get("series_id")!=series_id):
        raise ValueError("no exact cloud V3 journal acknowledgement")
    state["acked"]=sorted(acked|{r["event_id"] for r in out})
    # A crash after a successful Cloud POST must NOT let one abandoned
    # fixed-name .tmp file block every future 5-minute synchronization.
    # Unique sibling temp + atomic replacement also preserves the older ACK
    # until the new bytes are durable; the actual cloud write is idempotent.
    try:
        _replace_json(ack_file, state)
    except Exception as exc:
        if _released_cloud_sync_capability is _RELEASED_CLOUD_SYNC_NATIVE_OWNER:
            # Even after a confirmed POST the local atomic replacement may
            # have succeeded or failed. Re-read original ACK/journal next
            # cycle; never carry a speculative in-memory ACK forward.
            raise TransientCloudReceiptAckUnavailable(
                "local Paper acknowledgement persistence uncertain") from exc
        raise
    return {"status":"V3_RECEIPTS_CLOUD_ACK_VERIFIED","count":len(out),
            "total_acked":len(state["acked"]),"paper_only":True,"orders":False}

def main()->int:
    p=argparse.ArgumentParser()
    p.add_argument("--journal",type=Path,required=True)
    p.add_argument("--series",required=True)
    p.add_argument("--ack-file",type=Path,required=True)
    p.add_argument("--relay-secret-file",type=Path,required=True)
    p.add_argument("--execute-cloud-sync",action="store_true")
    a=p.parse_args()
    if not a.execute_cloud_sync:
        print(json.dumps({"status":"PREFLIGHT_ONLY_NO_CLOUD_WRITE",
                          "local_receipts":len(list(a.journal.glob("*.json")))}))
        return 0
    token=a.relay_secret_file.read_text("utf-8").strip()
    print(json.dumps(sync_once(journal=a.journal,series_id=a.series,
                               ack_file=a.ack_file,token=token),sort_keys=True))
    return 0

if __name__=="__main__":
    raise SystemExit(main())
