#!/usr/bin/env python3
"""Validate a prospective official macro-event calendar capture."""
from __future__ import annotations

import argparse
import json
import os,tempfile
from urllib.parse import urlparse
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

def parse_utc(s:str)->datetime:
    d=datetime.fromisoformat(s.replace("Z","+00:00"))
    if d.tzinfo is None:
        raise ValueError("timestamp must be timezone-aware")
    return d.astimezone(timezone.utc)

def main()->int:
    ap=argparse.ArgumentParser()
    ap.add_argument("capture",type=Path)
    ap.add_argument("--context",type=Path,help="Existing V3 latest-verified-sources.json (optional)")
    args=ap.parse_args()
    j=json.loads(args.capture.read_text("utf-8"))
    errors=[]
    if j.get("kind")!="V3_H5_OFFICIAL_EVENT_CALENDAR_CAPTURE_V1":
        errors.append("kind mismatch")
    if j.get("status")!="PROSPECTIVE_CAPTURE":
        errors.append("status mismatch")
    captured=parse_utc(j["captured_at_utc"])
    tz=ZoneInfo(j["timezone"])
    source_ids={x.get("id") for x in (j.get("sources") or [])}
    if not source_ids:
        errors.append("sources required")
    ids=[]
    for e in j.get("events") or []:
        eid=e.get("event_id"); ids.append(eid)
        local=datetime.fromisoformat(e["scheduled_local"])
        if local.tzinfo is not None:
            errors.append(f"{eid}: scheduled_local must be naive")
            continue
        resolved=local.replace(tzinfo=tz).astimezone(timezone.utc)
        stated=parse_utc(e["scheduled_utc"])
        known=parse_utc(e["known_at_utc"])
        if resolved!=stated:
            errors.append(f"{eid}: UTC conversion mismatch {resolved} != {stated}")
        if known!=captured:
            errors.append(f"{eid}: known_at must equal prospective capture timestamp")
        if known>=stated:
            errors.append(f"{eid}: event must be future relative to capture")
        refs=set(e.get("source_ids") or [])
        if not refs or not refs.issubset(source_ids):
            errors.append(f"{eid}: invalid source references")
    if len(ids)!=len(set(ids)):
        errors.append("duplicate event_id")
    g=j.get("guardrails") or {}
    if g.get("retroactive_use_before_capture_allowed") is not False:
        errors.append("retroactive use must be false")
    if g.get("event_outcome_or_statement_content_included") is not False:
        errors.append("outcome/content must not be included")
    if g.get("market_direction_label_included") is not False:
        errors.append("direction label must not be included")
    if g.get("automatic_trade_gate_enabled") is not False:
        errors.append("automatic trade gate must be false")
    if g.get("real_money_actions") is not False:
        errors.append("real-money actions must be false")

    out={
      "kind":"V3_H5_EVENT_CALENDAR_CAPTURE_VALIDATION_V1",
      "status":"PASS" if not errors else "FAIL",
      "captured_at_utc":j.get("captured_at_utc"),
      "event_count":len(j.get("events") or []),
      "event_ids":ids,
      "errors":errors,
      "guardrails":{
        "retroactive_backfill_allowed":False,
        "strategy_changed":False,
        "orders":False,
        "real_money_actions":False
      }
    }
    if args.context and not errors:
        # Publish only the already validated official calendar to the existing
        # context file. No outcome, surprise or bullish claim is manufactured.
        try:
            path=args.context
            if not path.parent.is_dir() or any(p.is_symlink() or getattr(p,"is_junction",lambda:False)() for p in (path,*path.parents)):
                raise ValueError("unsafe existing context path")
            urls={r["id"]:r["url"] for r in j["sources"]}
            official=[]
            for e in j["events"]:
                url=next((urls[k] for k in e["source_ids"] if urlparse(urls[k]).scheme=="https" and (urlparse(urls[k]).hostname or "").endswith(".gov") and not urlparse(urls[k]).username and not urlparse(urls[k]).password),None)
                if url: official.append({"event_id":e["event_id"],"event_type":e.get("event_family"),"event_time_utc":e["scheduled_utc"],"source_url":url})
            if not official: raise ValueError("no official calendar evidence")
            prior=json.loads(path.read_text("utf-8")) if path.is_file() and path.stat().st_size<=50000 else {} if not path.exists() else None
            if not isinstance(prior,dict): raise ValueError("invalid existing context")
            prior["macro_h5"]={"source_verified":True,"source_owner":"EXISTING_H5_OFFICIAL_CALENDAR_CAPTURE",
                "source_id":j["captured_at_utc"],"observed_at_utc":j["captured_at_utc"],"known_at_utc":j["captured_at_utc"],
                "event_scope":"market","official_confirmation":True,"scheduled_only":True,"events":official}
            fd,tmp=tempfile.mkstemp(prefix=path.name+".",suffix=".tmp",dir=path.parent)
            try:
                with os.fdopen(fd,"w",encoding="utf-8") as f: json.dump(prior,f,sort_keys=True,allow_nan=False)
                os.replace(tmp,path)
            finally: Path(tmp).unlink(missing_ok=True)
            out["existing_context_updated"]=True
        except (OSError,ValueError,TypeError,KeyError,AttributeError):
            out["existing_context_updated"]=False
    print(json.dumps(out,sort_keys=True))
    return 0 if not errors else 2

if __name__=="__main__":
    raise SystemExit(main())
