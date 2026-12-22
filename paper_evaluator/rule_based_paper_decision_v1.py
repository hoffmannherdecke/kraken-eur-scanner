"""Pure, zero-cost candidate decision shared by V2R4 and future V3 paper.

The rules are hypotheses for PAPER experimentation, not a claim of edge.
Only proven closed Kraken 1/5/15m candles and source-bound quotes can yield
BUY_SCOUT. No LLM, trading, disk, timers, secrets or network calls here.
"""
from __future__ import annotations

import math
from datetime import datetime, timezone, timedelta

FEE_PCT_PER_SIDE = 0.60
SLIPPAGE_PCT_PER_SIDE = 0.08
MAX_SPREAD_PCT = 0.35
MAX_CANDIDATE_AGE_SECONDS = 900
MAX_EVIDENCE_AGE_SECONDS = 120
# Explicit V3 Paper entry profile; V2R4 keeps the original defaults.
V3_PAPER_BUY_MAX_SPREAD_PCT = 0.20
V3_PAPER_BUY_MIN_VOLUME_RATIO = 2.0
# Experimental alternate route, requiring independent closed short momentum.
V3_PAPER_EARLY_MIN_VOLUME_RATIO = 1.2
V3_PAPER_EARLY_MAX_SPREAD_PCT = 0.35


def _utc(value):
    d = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if d.tzinfo is None:
        raise ValueError("naive time")
    return d.astimezone(timezone.utc)


def _number(value):
    if type(value) not in (float, int):
        raise ValueError("non-numeric evidence")
    n = float(value)
    if not math.isfinite(n):
        raise ValueError("nonfinite evidence")
    return n


def _decision(kind, lane, reason, summary, *, missing=None, watch=None,
              ttl=0, stop=None, target=None, net=None, reward_risk=None):
    return {
        "decision": kind, "setup_lane": lane,
        "summary": summary, "reason_codes": [reason],
        "missing_triggers": list(missing or []),
        "stop_eur": stop, "ttl_minutes": ttl,
        "expected_remaining_move_pct": target,
        "risk_reward_after_costs": reward_risk if kind == "BUY_SCOUT" else None,
        "stage2_trigger_eur": (
            round(target["stage2_eur"], 10) if kind == "BUY_SCOUT" and isinstance(target, dict)
            else None
        ),
        "stage2_ttl_minutes": 30 if kind == "BUY_SCOUT" else 0,
        "watch_conditions": list(watch or []),
    }


def _reject(code, summary):
    return _decision("REJECT", "NONE", code, summary)


def fetch_rule_evidence(altname, pair, *, loader):
    """Reuse the tested read-only closed-candle adapter as public evidence.

    Importing this data-only helper never invokes V3 writer/model/release code.
    It is not a decision and carries no automatic permission to trade.
    """
    from paper_evaluator.successor_coin_entry_evidence_v1 import fetch_public_entry_evidence
    return fetch_public_entry_evidence(altname, pair, loader=loader)


def _qualified_context_hints(context, pair, now, frame):
    """Use only the native scanner's already-qualified, point-in-time reaction.

    A missing/invalid hint is neutral. It can never create a forecast or waive
    an execution guard. Market-wide hints require the observed broad response.
    """
    row = context.get("source_assisted_entry")
    if not isinstance(row, dict) or row.get("pair") != pair:
        return []
    try:
        reaction = _utc(row["reaction_at_utc"])
        end = _utc(frame["last_closed_bar_end_utc"])
        if not 0 <= (now-reaction).total_seconds() <= MAX_EVIDENCE_AGE_SECONDS:
            return []
        returns = row["short_returns_pct"]
        windows = row["market_up_windows"]
        hints = row["hints"]
        if not isinstance(returns, dict) or not isinstance(windows, list) or not isinstance(hints, list):
            return []
        positive = {k for k in ("ret1m", "ret2m", "ret5m") if _number(returns.get(k, 0)) > 0}
        if not positive:
            return []
    except (KeyError, TypeError, ValueError, OverflowError):
        return []
    result = []
    for hint in hints:
        try:
            name, scope = hint["name"], hint["scope"]
            if name not in ("macro_h5", "news_sentiment", "polymarket_h11", "smart_money_h10"):
                continue
            if scope == "market":
                if not positive.intersection(windows):
                    continue
            elif scope not in ("coin", "sector") or pair not in hint["pairs"]:
                continue
            observed, known, event = (_utc(hint[k]) for k in
                                      ("observed_at_utc", "known_at_utc", "event_at_utc"))
            # At least one complete minute after the event was known. No
            # pre-publication candle or delayed source may justify the boost.
            if not observed <= known <= reaction or not event <= reaction:
                continue
            if end-timedelta(minutes=1) < max(known,event):
                continue
            max_age = 900 if name == "polymarket_h11" else 1800
            if not 0 <= (now-max(observed,event)).total_seconds() <= max_age:
                continue
            if not all(isinstance(hint.get(k), str) and hint[k] for k in ("source_owner", "source_id", "hint_id")):
                continue
            result.append(name)
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
    return sorted(set(result))


def assess(candidate, ticker, context, spec, control, *, decision_at_utc=None, v3_paper_entry_profile=False):
    """Return executable V2R4-compatible decision using closed public data.

    No automatic positive signal from scanner strength, an absent optional
    source, or the hypothetical ATR-based reward estimate.
    """
    now = _utc(decision_at_utc) if decision_at_utc else datetime.now(timezone.utc)
    try:
        if (candidate.get("action") != "REVIEW_ONLY_NOT_ORDER"
                or not str(candidate["pair"]).endswith("/EUR")
                or not candidate.get("candidate_id")
                or not candidate.get("altname")
                or spec.get("real_money_actions_enabled") is not False
                or control.get("real_money_actions_enabled") is not False):
            return _reject("RULE_SOURCE_AUTHORITY_MISSING", "Paper source authority not confirmed.")
        event_at = _utc(candidate["event_time_utc"])
        age = (now - event_at).total_seconds()
        triggered = candidate.get("v2r4_fresh_recheck_context") or {}
        if not isinstance(triggered, dict):
            return _reject("RULE_RECHECK_RECEIPT_INVALID", "WAIT continuation has invalid context.")
        receipt = triggered.get("trigger_receipt") or {}
        if not isinstance(receipt, dict):
            return _reject("RULE_RECHECK_RECEIPT_INVALID", "WAIT continuation has invalid receipt.")
        fresh_recheck = False
        if triggered.get("kind") == "V2R4_TRIGGERED_FRESH_PAPER_RECHECK":
            try:
                receipt_at = _utc(receipt["observed_at_utc"])
                fresh_recheck = (
                    receipt.get("kind") == "V2R4_PAPER_WAIT_TRIGGER_RECEIPT"
                    and receipt.get("candidate_id") == candidate["candidate_id"]
                    and receipt.get("pair") == candidate["pair"]
                    and receipt.get("paper_only") is True
                    and receipt.get("matched") is True
                    and receipt.get("expired") is False
                    and receipt.get("real_money_actions_enabled") is False
                    and receipt.get("next_action") == "FRESH_PAPER_RECHECK_ONLY"
                    and event_at <= receipt_at <= now
                    and (now-receipt_at).total_seconds() <= 120
                )
            except (KeyError, TypeError, ValueError):
                fresh_recheck = False
            if not fresh_recheck:
                return _reject("RULE_RECHECK_RECEIPT_INVALID", "WAIT continuation requires a fresh matching receipt.")
        max_age = 3600 if fresh_recheck else MAX_CANDIDATE_AGE_SECONDS
        if not 0 <= age <= max_age:
            return _reject("RULE_CANDIDATE_STALE", "Candidate or WAIT continuation is too old.")
        ask, bid, spread = (
            _number(ticker["ask"]), _number(ticker["bid"]),
            _number(ticker["spread_pct"]))
        if not 0 < bid <= ask or not 0 <= spread <= MAX_SPREAD_PCT:
            return _reject("RULE_EXECUTION_SPREAD_OR_QUOTE", "Invalid or expensive Kraken EUR quote.")
        if v3_paper_entry_profile:
            spread=max(spread,round((ask-bid)/((ask+bid)/2)*100,8))
            if spread>MAX_SPREAD_PCT:
                return _reject("RULE_EXECUTION_SPREAD_OR_QUOTE", "Invalid or expensive Kraken EUR quote.")
        meta = context.get("kraken_pair_metadata") or {}
        if meta.get("available") is not True or meta.get("status") != "online":
            return _reject("RULE_KRAKEN_PAIR_NOT_VERIFIED", "No verified online Kraken Spot EUR market.")
        evidence = context.get("candidate_entry_evidence") or {}
        if (evidence.get("kind") != "SUCCESSOR_COIN_ENTRY_EVIDENCE_V1"
                or evidence.get("pair") != candidate["pair"]
                or evidence.get("status") != "COMPLETE"):
            return _reject("RULE_CLOSED_OHLC_MISSING", "Closed 1m/5m/15m candles are required.")
        observed, known = _utc(evidence["observed_at_utc"]), _utc(evidence["known_at_utc"])
        if not observed <= known <= now or (now-known).total_seconds() > MAX_EVIDENCE_AGE_SECONDS:
            return _reject("RULE_SOURCE_CLOCK_INVALID", "Closed candle evidence is stale or future-known.")
        frames = evidence["frames"]
        if not isinstance(frames, dict) or set(frames) != {"1", "5", "15"}:
            return _reject("RULE_FRAMES_INCOMPLETE", "Required closed market intervals absent.")
        for period in ("1", "5", "15"):
            frame = frames[period]
            end = _utc(frame["last_closed_bar_end_utc"])
            if (frame.get("status") != "VALID" or
                    frame.get("interval_min") != int(period) or
                    not 0 <= (observed-end).total_seconds() <= int(period)*90):
                return _reject("RULE_FRAME_NOT_FRESH_CLOSED", "Invalid or unclosed market candle.")
        f1, f5, f15 = frames["1"], frames["5"], frames["15"]
        c1, c5, c15 = (_number(f["closed_close_eur"]) for f in (f1, f5, f15))
        high5 = _number(f5["closed_high_eur"])
        atr = _number(f15["atr14_eur"])
        low = _number(f15["recent_8bar_low_eur"])
        volume = _number(f5["volume_ratio_prior_5"])
        if min(c1, c5, c15, high5, atr, low) <= 0 or volume < 0 or low >= ask:
            return _reject("RULE_INVALID_STRUCTURE", "Structural stop, ATR or volume not available.")
        if (abs(ask/c1-1)*100 > 3 or ask/c15 > 1.06):
            return _reject("RULE_LATE_CHASE", "Current ask has run too far beyond confirmed closed structure.")
        risk_pct = (ask-low)/ask*100
        # Shorter witnessed structure can be used for a NEW scout only.
        # It never increases the existing 5% risk ceiling or moves a live stop.
        short = f1.get("closed_short_returns_pct") or {}
        early_momentum = False
        minute_volume = 0.0
        if v3_paper_entry_profile:
            try:
                r1, r2, r5 = (_number(short[k]) for k in ("1", "2", "5"))
                minute_volume = _number(f1["volume_ratio_prior_5"])
                early_momentum = (r1 > 0 and r2 >= 0.75 and r5 >= 0
                                  and c1 >= c15 and ask >= c1*0.995)
            except (KeyError, TypeError, ValueError):
                pass
            if early_momentum and risk_pct > 5.0:
                try:
                    short_low = _number(f5["closed_low_eur"])
                    short_risk = (ask-short_low)/ask*100
                    if 0 < short_low < bid and 0.5 <= short_risk <= 5.0:
                        low, risk_pct = short_low, short_risk
                except (KeyError, TypeError, ValueError):
                    pass
        if not 0.5 <= risk_pct <= 5.0:
            return _reject("RULE_STOP_NOT_EXECUTABLE", "Structural stop outside permitted risk band.")
        # A research target assumption, explicitly not a claimed market forecast.
        # Net projected upside must cover two taker fees, spread and slippage.
        hypothetical_gross_pct = 4*atr/ask*100
        costs_pct = 2*FEE_PCT_PER_SIDE + spread + 2*SLIPPAGE_PCT_PER_SIDE
        net_pct = hypothetical_gross_pct-costs_pct
        net_rr = net_pct/risk_pct
        strong_price = (c1 >= c5 >= c15 and ask >= c1*0.995)
        buy_volume_floor = V3_PAPER_BUY_MIN_VOLUME_RATIO if v3_paper_entry_profile else 1.2
        buy_spread_ceiling = V3_PAPER_BUY_MAX_SPREAD_PCT if v3_paper_entry_profile else MAX_SPREAD_PCT
        adequate_volume = volume >= buy_volume_floor
        # A weak bounce during a witnessed multi-bar decline is a watch,
        # not automatic continuation. A real rapid recovery can still buy.
        weak_recovery = False
        if v3_paper_entry_profile:
            try:
                bars = evidence["initial_pit_closed_15m_ohlc"][-4:]
                closes = [_number(b["close"]) for b in bars]
                if (len(bars)==4 and all(bars[i]["start_utc"]-bars[i-1]["start_utc"]==900
                                         for i in range(1,4))
                        and all(x>0 for x in closes)
                        and sum(closes[i]<closes[i-1] for i in range(1,4))>=2):
                    weak_recovery = (100*(1-closes[-1]/closes[0])>=costs_pct
                                     and c1<max(closes[:-1]) and not early_momentum)
            except (KeyError,TypeError,ValueError,IndexError):
                pass
        standard = strong_price and adequate_volume and spread <= buy_spread_ceiling and not weak_recovery
        early = (v3_paper_entry_profile and early_momentum
                 and spread <= V3_PAPER_EARLY_MAX_SPREAD_PCT
                 and (volume >= V3_PAPER_EARLY_MIN_VOLUME_RATIO
                      or (volume >= 0.7 and minute_volume >= 2.0)))
        base_buy = (standard or early) and net_pct >= 2.0 and net_rr >= 1.5
        # Independently confirmed minute-volume or nearer closed structure:
        # only for a new V3 scout, never a live stop or a wider risk ceiling.
        # The lower economic thresholds are the existing WAIT evidence floors,
        # not a newly invented forecast. Preserve the legacy BUY path.
        minute_supported = False
        if v3_paper_entry_profile and early_momentum:
            try:
                minute_supported = (minute_volume >= 2.0
                    and f1.get("volume_ratio_status") == "VALID"
                    and _number(f1["closed_volume_base"])*c1 >= _number(spec["entry"]["scout_notional_eur"]))
            except (KeyError, TypeError, ValueError):
                pass
        experimental_buy = False
        if not base_buy and v3_paper_entry_profile and early_momentum and (early or minute_supported):
            trial_low, trial_risk = low, risk_pct
            try:
                short_low = _number(f5["closed_low_eur"])
                short_risk = (ask-short_low)/ask*100
                if low < short_low < bid and 0.5 <= short_risk <= risk_pct:
                    trial_low, trial_risk = short_low, short_risk
            except (KeyError, TypeError, ValueError):
                pass
            if (trial_low < bid and net_pct >= 1.5
                    and net_pct/trial_risk >= 1.25):
                low, risk_pct, net_rr = trial_low, trial_risk, net_pct/trial_risk
                experimental_buy = True
        # A qualified source/observed reaction can compensate for the rigid
        # 2m momentum threshold, not for uneconomic pricing or poor liquidity.
        # Never inflate the ATR reward; use the existing WAIT evidence floors
        # with actual all-in downside. No missing source penalizes standard BUY.
        context_buy = False
        if not (base_buy or experimental_buy) and v3_paper_entry_profile:
            hints = _qualified_context_hints(context, candidate["pair"], now, f1)
            if hints:
                try:
                    r1, r2, r5 = (_number(short[k]) for k in ("1", "2", "5"))
                    liquid = (f1.get("volume_ratio_status") == "VALID"
                              and _number(f1["closed_volume_base"])*c1 >= _number(spec["entry"]["scout_notional_eur"])
                              and (volume >= 0.7 or minute_volume >= 2.0))
                    trial_low, trial_risk = low, risk_pct
                    short_low = f5.get("closed_low_eur")
                    if type(short_low) in (float,int) and math.isfinite(short_low):
                        short_risk = (ask-short_low)/ask*100
                        if low < short_low < bid and 0.5 <= short_risk <= risk_pct:
                            trial_low, trial_risk = short_low, short_risk
                    context_buy = (r1 > 0 and r2 > 0 and r5 >= 0 and c1 >= c15
                        and ask >= c1*0.995 and not weak_recovery and liquid
                        and spread <= V3_PAPER_EARLY_MAX_SPREAD_PCT and trial_low < bid
                        and net_pct >= 1.5 and net_pct/(trial_risk+costs_pct) >= 1.25)
                    if context_buy:
                        low, risk_pct, net_rr = trial_low, trial_risk, net_pct/(trial_risk+costs_pct)
                except (KeyError, TypeError, ValueError, OverflowError):
                    pass
        if base_buy or experimental_buy or context_buy:
            trigger = max(ask*1.003, high5*1.001)
            if trigger <= ask or (trigger-ask)/ask*100 > 2:
                return _reject("RULE_STAGE2_CONFIRMATION_TOO_FAR", "No valid near-term Stage 2 level.")
            return {
                "decision": "BUY_SCOUT", "setup_lane": "CONTINUITY",
                "summary": "Paper-only closed-candle continuation with structural stop, volume and cost coverage; ATR reward is a research assumption.",
                "reason_codes": ["RULE_V3_SOURCE_CONTEXT_RESEARCH_PASS" if context_buy
                                 else "RULE_V3_SHORT_MOMENTUM_RESEARCH_PASS" if experimental_buy
                                 else "RULE_EARLY_MOMENTUM_COST_AND_RISK_PASS" if early and not standard
                                 else "RULE_CLOSED_PRICE_VOLUME_AND_RISK_PASS"],
                "missing_triggers": [], "stop_eur": round(low, 10),
                "ttl_minutes": 0,
                "expected_remaining_move_pct": round(hypothetical_gross_pct, 4),
                "risk_reward_after_costs": round(net_rr, 4),
                "stage2_trigger_eur": round(trigger, 10),
                "stage2_ttl_minutes": 30,
                "watch_conditions": [],
            }
        # WAIT remains machine-executable; never infer a signal from prose.
        near_momentum = (v3_paper_entry_profile and candidate.get("entry_origin") != "WAIT_RECHECK"
                         and early_momentum and (early or minute_supported) and net_pct > 0)
        if (v3_paper_entry_profile and short and c1 >= c15 and volume >= 0.7
                and net_pct >= 1.5 and net_rr >= 1.25) or near_momentum:
            # One-minute watch is only a REVIEW trigger. Fresh P4 rechecks
            # every economic and risk condition including current spread.
            return _decision(
                "WAIT", "CONTINUITY", "RULE_EARLY_CONFIRMATION_PENDING",
                "Review again on a new closed minute with a stronger price.",
                watch=[{"metric": "closed_1m_close_eur", "op": ">=", "value": round(c1*1.002, 10)},
                       {"metric": "spread_pct", "op": "<=", "value": V3_PAPER_EARLY_MAX_SPREAD_PCT}],
                ttl=30)
        if c5 >= c15 and volume >= 0.7 and net_pct >= 1.5 and net_rr >= 1.25:
            threshold = round(max(c5, high5)*1.002, 10)
            missing = ["Closed 5m close above recent high", f"Closed 5m volume ratio at least {buy_volume_floor}"]
            watch = [{"metric": "closed_5m_close_eur", "op": ">=", "value": threshold},
                     {"metric": "closed_5m_volume_ratio_5", "op": ">=", "value": buy_volume_floor}]
            if v3_paper_entry_profile:
                missing.append("Current spread at most 0.20 percent")
                watch.append({"metric": "spread_pct", "op": "<=", "value": buy_spread_ceiling})
            return _decision(
                "WAIT", "CONTINUITY", "RULE_CONFIRMATION_PENDING",
                "Wait for next closed 5m breakout and volume confirmation.",
                missing=missing, watch=watch, ttl=30)
        rejected = _reject("RULE_RISK_OR_CONTINUITY_NOT_PROVEN",
                           "No cost-adjusted closed-candle entry or executable WAIT confirmation.")
        if v3_paper_entry_profile:
            checks = (
                ("RULE_PRICE_CONTINUITY_NOT_PROVEN", strong_price),
                ("RULE_BUY_VOLUME_BELOW_FLOOR", adequate_volume),
                ("RULE_BUY_SPREAD_ABOVE_CEILING", spread <= buy_spread_ceiling),
                ("RULE_HYPOTHETICAL_NET_EDGE_BELOW_FLOOR", net_pct >= 2.0),
                ("RULE_HYPOTHETICAL_REWARD_RISK_BELOW_FLOOR", net_rr >= 1.5),
            )
            rejected["reason_codes"].extend(code for code, passed in checks if not passed)
        return rejected
    except (KeyError, TypeError, ValueError, OverflowError, ZeroDivisionError):
        return _reject("RULE_SOURCE_INVALID", "Incomplete or invalid source data; no paper entry.")
