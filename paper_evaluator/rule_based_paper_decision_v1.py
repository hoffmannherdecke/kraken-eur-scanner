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


def horizon_observations(bars, *, interval):
    """Summarize only contiguous closed, already witnessed input.

    Directional efficiency is observed displacement / travelled distance.
    Excursion and support are descriptive opportunity/risk bounds, not
    probabilities, expected returns or a promise to reach prior highs.
    """
    if interval not in (1, 15):
        return {}
    result = {}
    for minutes in (15, 30, 60, 120, 240, 360, 1440, 4320):
        if minutes % interval:
            continue
        count = minutes // interval + 1
        tail = bars[-count:]
        if len(tail) != count:
            continue
        try:
            times = [(_utc(b["start_at_utc"]).timestamp() if "start_at_utc" in b
                      else _number(b["start_utc"])) for b in tail]
            if any(b-a != interval*60 for a,b in zip(times,times[1:])):
                continue
            closes = [_number(b["close"]) for b in tail]
            highs = [_number(b["high"]) for b in tail[1:]]
            lows = [_number(b["low"]) for b in tail[1:]]
            if min(closes+highs+lows) <= 0:
                continue
            change = 100*(closes[-1]/closes[0]-1)
            travelled = math.fsum(abs(b-a) for a,b in zip(closes,closes[1:]))
            direction = ((closes[-1]-closes[0])/travelled if travelled else 0.0)
            result[str(minutes)] = {
                "return_pct":round(change,8),
                "efficiency":round(direction,8),
                "range_pct":round(100*(max(highs)-min(lows))/closes[-1],8),
                "support_eur":min(lows[:-1] or lows),
                "resistance_eur":max(highs[:-1] or highs),
            }
        except (ValueError, KeyError, TypeError, OverflowError, ZeroDivisionError):
            continue
    return result


def economic_trend(horizons, *, friction_pct):
    """One smooth strength/quality scale for entry and continued holding.

    Dampen tiny movements relative to round-trip costs; do not make all
    windows independent votes. Missing horizons do not receive a zero vote.
    """
    weighted = []
    observed = {}
    for key in ("15","30","60","120","240","360","1440","4320"):
        try:
            row = horizons[key]
            move, eff, span = (_number(row[k]) for k in ("return_pct","efficiency","range_pct"))
            if not -1 <= eff <= 1 or span < 0:
                continue
            scale = max(friction_pct, span, 1e-8)
            # Efficiency multiplies observed directional displacement (not
            # volatility alone); larger horizons gain weight logarithmically.
            strength = max(-1.0,min(1.0,move/scale))*abs(eff)
            weight = math.log1p(int(key)/15)
            weighted.append((strength,weight))
            observed[key] = strength
        except (ValueError, KeyError, TypeError, OverflowError):
            continue
    return (math.fsum(x*w for x,w in weighted)/math.fsum(w for _,w in weighted)
            if weighted else 0.0), observed


def qualified_horizon_snapshot(snapshot, pair, now, *, decision_at=None):
    """Validate compact, clock-bound market observations, not a forecast.

    A current native snapshot must describe the latest closed 15m interval.
    An entry snapshot must have been known by the actual entry decision.
    Return only complete numeric price structures; old receipts stay valid.
    """
    try:
        if snapshot["pair"] != pair:
            return {}
        closed,observed,known=(_utc(snapshot[k]) for k in
            ("last_closed_at_utc","observed_at_utc","known_at_utc"))
        if not closed<=observed<=known<=now or (observed-closed).total_seconds()>1350:
            return {}
        if decision_at is None:
            if closed.timestamp()!=int(now.timestamp())//900*900:
                return {}
        elif not known<=decision_at<=now or (decision_at-known).total_seconds()>MAX_EVIDENCE_AGE_SECONDS:
            return {}
        result={}
        for key in ("15","30","60","120","240","360","1440","4320"):
            row=snapshot["horizons"].get(key)
            if not isinstance(row,dict):
                continue
            try:
                move,eff,span,support,resistance=(_number(row[k]) for k in
                    ("return_pct","efficiency","range_pct","support_eur","resistance_eur"))
                if -1<=eff<=1 and span>=0 and 0<support<=resistance:
                    result[key]={"return_pct":move,"efficiency":eff,"range_pct":span,
                                 "support_eur":support,"resistance_eur":resistance}
            except (KeyError,TypeError,ValueError,OverflowError):
                continue
        return result
    except (KeyError,TypeError,ValueError,OverflowError,AttributeError):
        return {}


def position_horizon_context(horizons, context, pair, now, fill_at, entry, mid, friction):
    """Fresh post-entry samples first, then current existing native 15m data.

    Entry observations are *not* rolled forward as today's candles. For a
    horizon not yet observed anew they supply only a declining support
    anchor, corroborated by the current market, never a hard-stop override.
    """
    current={k:v for k,v in horizons.items() if k in ("15","30","60","120","240","360","1440","4320")}
    origins={k:"WITNESSED_CLOSED_1M" for k in current}
    fresh=qualified_horizon_snapshot(context.get("native_closed_15m_horizons"),pair,now)
    for k,v in fresh.items():
        if k not in current:
            current[k]=v; origins[k]="CURRENT_NATIVE_CLOSED_15M"
    snapshot=entry.get("entry_horizon_snapshot") if isinstance(entry,dict) else None
    initial=qualified_horizon_snapshot(snapshot,pair,now,decision_at=fill_at)
    prior_strength,prior_components=economic_trend(initial,friction_pct=friction)
    market=economic_market_context(context,pair,now)
    # Prior support is an evidence-backed anchor, not a rolling return;
    # no price-only/stale-source positive signal and no repeat of the same
    # horizon when freshly observed evidence exists.
    anchors={}
    source=qualitative_thesis(context,pair,now,{},trend=prior_strength,market=market,friction=friction)
    if (market>0 or source["direct_direction"]=="POSITIVE") and prior_strength>0:
        age=(now-fill_at).total_seconds()/60
        for k,score in prior_components.items():
            if k not in current and score>0 and 0<=age<int(k) and mid>initial[k]["support_eur"]:
                anchors[k]={"support_eur":initial[k]["support_eur"],
                            "score":score*(1-age/int(k))}
    return current,origins,anchors


def economic_context_witness(context, pair):
    """Only fields actually consumed by the strategy; no source fetch or secret.

    Keep original PIT clocks, numeric values and source identities. A source
    absent from the decision stays absent. Large unrelated sector membership
    lists are projected to the exact candidate-pair membership predicate.
    """
    def fields(row, names):
        return {k:row[k] for k in names.split() if k in row} if isinstance(row,dict) else {}
    output={}
    if "global_market_crosscheck" in context:
        row=context["global_market_crosscheck"]
        output["global_market_crosscheck"]={
            **fields(row,"pair source_verified source_owner source_id observed_at_utc known_at_utc"),
            "candidate_relative_strength":fields(row.get("candidate_relative_strength"),"rolling_24h_pct vs_btc_pct_points vs_eth_pct_points"),
            "market_breadth":fields(row.get("market_breadth"),"positive_pct fresh_pairs universe_pairs")}
    if "economic_history" in context:
        output["economic_history"]=fields(context["economic_history"],
            "pair day_returns_pct recent_episode_returns_pct recent_episode_ages_hours followup_episode_returns research_class_returns selected_class_returns open_cost_eur pair_open_stop_risk_eur pair_open_positions prior_pair_entries budget_eur portfolio_stop_risk_pct spendable_cash_eur portfolio_open_cost_eur trade_ack_complete")
    if "research_context" in context:
        sources=context["research_context"].get("sources",{})
        output["research_context"]={"sources":{name:{
            **fields(sources[name],"state source_owner source_id observed_at_utc known_at_utc"),
            "values":fields(sources[name].get("values"),names)}
            for name,names in (
                ("macro_h5","event_id event_type news_category official_confirmation event_scope"),
                ("news_sentiment","event_id sentiment official_confirmation event_scope scope_verified direct_pair_beneficiary coin_relevance_verified impact_mechanism"),
                ("smart_money_h10","consensus_direction independent_wallet_count approximate_net_exposure_change_quote approximate_gross_fill_notional_quote capture_wallet_count capture_success_count research_consensus_not_buy_authority"),
                ("polymarket_h11","event_id event_scope scope_verified persistent_context_only observed_probability_delta market_liquidity_usd market_resolved direct_positive_outcome_for_pair direct_negative_outcome_for_pair coin_relevance_verified impact_mechanism"),
                ("market_phase_radar","confidence regime"),
                ("derivatives_h2","funding_venue basis_venue funding_rate_pct basis_pct open_interest_delta_pct"),
                ("onchain_h8","netflow_direction active_addresses_change_pct"),
                ("onchain_tvl_context","chain_tvl_change_pct")) if name in sources}}
    if "source_macro_reaction" in context:
        output["source_macro_reaction"]=fields(context["source_macro_reaction"],
            "pair source_id event_at_utc known_at_utc reaction_at_utc direction")
    if "source_persistent_reactions" in context:
        output["source_persistent_reactions"]={name:fields(row,
            "pair source_id hint_id scope event_at_utc known_at_utc reaction_at_utc direction")
            for name,row in context["source_persistent_reactions"].items()
            if isinstance(row,dict) and row.get("pair")==pair and name in ("news_sentiment","polymarket_h11")}
    if "source_assisted_entry" in context:
        row=context["source_assisted_entry"]
        hints=[]
        for hint in row.get("hints",[]):
            item=fields(hint,"name scope observed_at_utc known_at_utc event_at_utc source_owner source_id hint_id economic_direction impact_mechanism source_strength")
            if "pairs" in hint:
                item["pairs"]=[pair] if pair in hint["pairs"] else []
            if "causal_return_windows" in hint:
                item["causal_return_windows"]=hint["causal_return_windows"]
            hints.append(item)
        output["source_assisted_entry"]={
            **fields(row,"pair reaction_at_utc short_returns_pct market_up_windows market_down_windows"),
            "hints":hints}
    if "source_event_hints" in context:
        output["source_event_hints"]=[]
        for hint in context["source_event_hints"]:
            item=fields(hint,"name scope observed_at_utc known_at_utc event_at_utc source_owner source_id hint_id economic_direction impact_mechanism source_strength")
            item["pairs"]=[pair] if pair in hint.get("pairs",[]) else []
            output["source_event_hints"].append(item)
    if "native_closed_15m_horizons" in context:
        row=context["native_closed_15m_horizons"]
        output["native_closed_15m_horizons"]={
            **fields(row,"pair observed_at_utc known_at_utc last_closed_at_utc"),
            "horizons":{k:fields(v,"return_pct efficiency range_pct support_eur resistance_eur")
                        for k,v in row.get("horizons",{}).items() if k in ("15","30","60","120","240","360","1440","4320")}}
    return output


def economic_market_context(context, pair, now):
    """Fresh, scoped Kraken benchmark and breadth, with coverage-aware weight.

    Use native source facts, not an arbitrary score supplied by a caller.
    Declining market conditions qualify the opportunity but do not hard-veto it.
    """
    row = context.get("global_market_crosscheck")
    if not isinstance(row,dict) or row.get("pair") != pair or row.get("source_verified") is not True:
        return 0.0
    try:
        observed,known = (_utc(row[k]) for k in ("observed_at_utc","known_at_utc"))
        if not observed <= known <= now or not 0 <= (now-observed).total_seconds() <= 180:
            return 0.0
        rel=row.get("candidate_relative_strength",{})
        breadth=row.get("market_breadth",{})
        own=rel.get("rolling_24h_pct")
        own=_number(own) if own is not None else None
        b=_number(breadth["positive_pct"])
        count,universe=(_number(breadth[k]) for k in ("fresh_pairs","universe_pairs"))
        if not 0<count<=universe or not 0<=b<=100:
            return 0.0
        relative=[]
        for k in ("vs_btc_pct_points","vs_eth_pct_points"):
            try: relative.append(math.tanh(_number(rel[k])/max(2,abs(own or 0))))
            except (KeyError,ValueError,TypeError): pass
        observations=[(2*b/100-1)*count/universe]
        if own is not None: observations.append(math.tanh(own/5))
        if relative: observations.append(sum(relative)/len(relative))
        result=math.fsum(observations)/len(observations)
        return max(-1.0,min(1.0,result))
    except (ValueError,KeyError,TypeError,OverflowError,ZeroDivisionError):
        return 0.0


def economic_history_penalty(context, pair):
    """Only acknowledged, independent day-cohort evidence from the owner fold.

    A continuous, capped penalty is not a coin blacklist, and profitable
    new market information can outweigh it. No self-tuning of parameters.
    """
    try:
        row=context["economic_history"]
        if row["pair"]!=pair:
            return 0.0
        days=row["day_returns_pct"]
        values=[_number(x) for x in days] if isinstance(days,list) else []
        # Independent days measure persistent weakness; a same-day cluster is
        # one episode, not repeated independent statistical confirmation.
        persistent=0.
        if len(values)>=3:
            mean=math.fsum(values)/len(values)
            sem=math.sqrt(math.fsum((x-mean)**2 for x in values)/(len(values)-1)/len(values))
            persistent=min(1.,max(0.,-mean-2*sem)/3)*len(values)/(len(values)+5)
        episodes=row.get("recent_episode_returns_pct",[])
        # Repeated actual failed trades can lower confidence before three days
        # have elapsed. Grouped 6h episodes are bounded, never a coin blacklist.
        recent=[_number(x) for x in episodes][-4:] if isinstance(episodes,list) else []
        cluster=0.
        if len(recent)>=2:
            cluster=.5*max(0.,min(1.,-math.fsum(recent)/len(recent)/3))*sum(x<0 for x in recent)/len(recent)
        # A first acknowledged loss is a small, time-decaying warning, not
        # independent proof of a persistent bad coin. Use the same episode
        # cohort, never add it again to the persistent/cluster penalty.
        acute=0.
        ages=row.get("recent_episode_ages_hours",[])
        if recent and isinstance(ages,list) and len(ages)==len(recent):
            age=_number(ages[-1])
            if 0<=age<=24:
                acute=.35*min(1.,max(0.,-recent[-1]/3))*(1-age/24)
        return max(persistent,cluster,acute)
    except (KeyError,ValueError,TypeError,OverflowError,ZeroDivisionError):
        return 0.0


def economic_followup_feedback(context,pair,trend,friction,*,position=False):
    """Small corroborating, cost-aware learning signal, not estimated profit.
    Require three independent episode observations and an independent present
    trend. A positive missed-opportunity history alone never permits a buy.
    """
    hist=context.get("economic_history",{})
    batches=hist.get("followup_episode_returns",{}) if hist.get("pair")==pair else {}
    evidence={}
    signals=[]
    for name in ("REJECT","WAIT","BUY_SCOUT","POST_EXIT"):
        try:
            rows=batches.get(name,[])
            if not isinstance(rows,list): continue
            returns=[]
            for row in rows[-30:]:
                close,mae=(_number(v) for v in row)
                if name=="BUY_SCOUT":
                    # Already a cost-inclusive synthetic estimate. Never mix
                    # it with acknowledged actual trading cash returns.
                    returns.append(close)
                elif mae<=0:
                    # Descriptive close versus friction and adverse excursion;
                    # MFE is deliberately not treated as an attainable gain.
                    returns.append(close-friction-max(0.,-mae))
            n=len(returns)
            mean=math.fsum(returns)/n if n else 0.
            signal=0.
            if n>=3:
                sem=math.sqrt(math.fsum((x-mean)**2 for x in returns)/(n-1)/n)
                lower,upper=mean-2*sem,mean+2*sem
                direction=max(0.,lower)+min(0.,upper)
                signal=.125*math.tanh(direction/max(friction,.01))*n/(n+5)
            # Entry learns from rejected, waiting and synthetic BUY outcomes.
            # Position retention uses actual post-exit observations only.
            # Neither can override a contrary present price trend.
            active=(name=="POST_EXIT") if position else name!="POST_EXIT"
            # Repeated adverse outcomes must also temper an apparently
            # positive entry trend. Positive historical observations still
            # require independent present confirmation; never invent a BUY.
            corroborated = signal*trend>0 or (not position and signal<0)
            contribution=signal*min(1.,abs(trend)) if active and corroborated else 0.
            if active: signals.append(contribution)
            if n:
                evidence[name]={"episode_count":n,"mean_cost_risk_adjusted_observation_pct":round(mean,6),
                                "contribution":round(contribution,6)}
        except (ValueError,TypeError,KeyError,OverflowError,ZeroDivisionError):
            continue
    return max(-.125,min(.125,math.fsum(signals))),evidence


def persistent_reaction_strength(context,row,name,now,trend,*,horizon):
    try:
        r=context.get("source_persistent_reactions",{}).get(name,{})
        observed,known=(_utc(row[k]) for k in ("observed_at_utc","known_at_utc"))
        event,k,reaction=(_utc(r[key]) for key in ("event_at_utc","known_at_utc","reaction_at_utc"))
        pair=context.get("economic_history",{}).get("pair") or context.get("global_market_crosscheck",{}).get("pair")
        direction=r["direction"]
        if (row["source_id"]!=r["source_id"] or event!=observed or k!=known or direction not in (-1,1)
                or (pair and r["pair"]!=pair) or not observed<=known<=reaction<=now
                or (reaction-known).total_seconds()<60 or direction*trend<=0):
            return 0.
        return direction*min(1.,abs(trend))*max(0.,1-(now-observed).total_seconds()/horizon)
    except (KeyError,ValueError,TypeError,AttributeError,OverflowError):
        return 0.


def economic_research_context(context,now,trend,friction):
    """PIT research source risk/confirmation, no automatic promotion.

    H2 positioning can indicate crowded exposure, not predict price. H8
    ambiguous flow deliberately remains neutral without verified exchange
    attribution. Research verdicts never stand in for realized cash returns.
    """
    research=context.get("research_context")
    sources=research.get("sources",{}) if isinstance(research,dict) else {}
    weighted={}
    if not isinstance(sources,dict):
        return 0.,weighted
    for name in ("market_phase_radar","derivatives_h2","onchain_h8","smart_money_h10","news_sentiment","polymarket_h11","onchain_tvl_context","macro_h5"):
        try:
            row=sources[name]
            obs,known=(_utc(row[k]) for k in ("observed_at_utc","known_at_utc"))
            if row["state"]!="AVAILABLE_PIT_CONTEXT_ONLY" or not row["source_owner"] or not row["source_id"] or not obs<=known<=now:
                continue
            v=row["values"]
            age=(now-obs).total_seconds()
            if name=="market_phase_radar" and age<=10800:
                confidence=_number(v["confidence"])
                if not 0<=confidence<=1:
                    continue
                sign={"RISK_OFF":-1,"RECOVERY_CONFIRMED":1,"RISK_ON":1}.get(v.get("regime"),0)
                weighted[name]=.15*sign*confidence*(1-age/10800)
            elif name=="derivatives_h2" and age<=3600 and v.get("funding_venue") and v.get("basis_venue"):
                # Positive funding/basis with increasing OI is a crowding
                # risk condition; mirrored negative crowding is not a BUY.
                funding,basis,oi=(_number(v[k]) for k in ("funding_rate_pct","basis_pct","open_interest_delta_pct"))
                crowding=math.tanh(max(0.,funding+basis)/max(.01,friction))
                participation=math.tanh(max(0.,oi)/max(.01,friction))
                # OI alone is not bullish: it can corroborate an independent
                # positive trend only when carry is not already crowded.
                weighted[name]=(.10*max(0.,trend)*(1-crowding)-.15*crowding)*participation*(1-age/3600)
            elif name=="macro_h5" and 1800<age<=21600:
                # No assumed directional surprise. A previously witnessed
                # market-wide, post-publication reaction is retained only
                # while the independently observed longer trend confirms it.
                r=context.get("source_macro_reaction",{})
                reaction,event,k=(_utc(r[key]) for key in ("reaction_at_utc","event_at_utc","known_at_utc"))
                direction=r["direction"]
                expected_pair=context.get("economic_history",{}).get("pair") or context.get("global_market_crosscheck",{}).get("pair")
                if (r.get("source_id")!=row["source_id"] or (expected_pair and r.get("pair")!=expected_pair)
                        or v.get("official_confirmation") is not True
                        or direction not in (-1,1) or not obs<=max(event,k)<=reaction<=now
                        or direction*trend<=0 or (reaction-max(event,k)).total_seconds()<60):
                    continue
                weighted[name]=.12*direction*min(1.,abs(trend))*(1-age/21600)
            elif name=="smart_money_h10" and age<=1800:
                # The public cohort reports derivatives exposure, not spot
                # acquisition. Use participation as risk/conviction context,
                # never as a confirmed spot-buy catalyst.
                if row["source_owner"] not in ("EXISTING_H10_HYPERLIQUID_PROSPECTIVE_CAPTURE",
                        "EXISTING_H10_HYPERLIQUID_PUBLIC_COHORT") or v.get("research_consensus_not_buy_authority") is not True:
                    continue
                count=_number(v["independent_wallet_count"])
                net,gross=(_number(v[k]) for k in ("approximate_net_exposure_change_quote","approximate_gross_fill_notional_quote"))
                direction={"LONG":1,"SHORT":-1}.get(v.get("consensus_direction"),0)
                if count<2 or gross<=0 or abs(net)>gross*(1+1e-8) or direction*net<=0:
                    continue
                coverage=1.
                if row["source_owner"]=="EXISTING_H10_HYPERLIQUID_PUBLIC_COHORT":
                    coverage=_number(v["capture_success_count"])/_number(v["capture_wallet_count"])
                    if not .8<=coverage<=1:continue
                weighted[name]=.12*direction*abs(net/gross)*min(1.,count/8)*coverage*(1-age/1800)
            elif name=="news_sentiment" and 1800<age<=21600:
                # The immediate thesis already consumes qualified fresh
                # catalysts; persistent official outcomes contribute once.
                if (row["source_owner"] not in ("OFFICIAL_PUBLIC_SEC_RSS","OFFICIAL_PUBLIC_KRAKEN_EVENT_RSS")
                        or v.get("official_confirmation") is not True or v.get("coin_relevance_verified") is not True
                        or not v.get("impact_mechanism")):
                    if row["source_owner"] in ("PUBLIC_PUBLISHER_EVENT_RSS","OFFICIAL_PUBLIC_SEC_RSS","OFFICIAL_PUBLIC_KRAKEN_EVENT_RSS"):
                        weighted[name]=.10*persistent_reaction_strength(context,row,name,now,trend,horizon=21600)
                    continue
                direction={"POSITIVE":1,"NEGATIVE":-1}.get(v.get("sentiment"),0)
                if direction==1 and v.get("direct_pair_beneficiary") is not True:continue
                weighted[name]=.15*direction*(1-age/21600)
            elif name=="polymarket_h11" and (900<age<=7200 or v.get("persistent_context_only") is True and age<=7200):
                if (row["source_owner"]!="EXISTING_H11_POLYMARKET_TARGETED_CAPTURE"
                        or v.get("market_resolved") is not False or v.get("coin_relevance_verified") is not True
                        or not v.get("impact_mechanism")):
                    if row["source_owner"]=="EXISTING_H11_POLYMARKET_TARGETED_CAPTURE":
                        weighted[name]=.08*persistent_reaction_strength(context,row,name,now,trend,horizon=7200)
                    continue
                positive=v.get("direct_positive_outcome_for_pair") is True
                negative=v.get("direct_negative_outcome_for_pair") is True
                if positive==negative:continue
                delta=_number(v["observed_probability_delta"])
                liquidity=_number(v["market_liquidity_usd"])
                if not 0<abs(delta)<=1 or liquidity<10000:continue
                weighted[name]=.12*(1 if positive else -1)*math.tanh(delta/.10)*(1-age/7200)
            elif name=="onchain_tvl_context" and age<=129600:
                # Chain TVL is a mark-to-market amount, not capital inflow.
                # Negative TVL can corroborate an independently negative
                # trend, not create a positive standalone token signal.
                if row["source_owner"]!="EXISTING_H8_DEFILLAMA_PUBLIC_CHAIN_TVL":continue
                change=_number(v["chain_tvl_change_pct"])
                weighted[name]=-.05*math.tanh(max(0.,-change)/10)*max(0.,-trend)*(1-age/129600)
            elif name=="onchain_h8" and age<=129600:
                # Only explicitly exchange-attributed flows; generic network
                # transfers have no assumed economic direction.
                direction={"EXCHANGE_NET_INFLOW":-1,"EXCHANGE_NET_OUTFLOW":1}.get(v.get("netflow_direction"),0)
                strength=.10*direction
                # Activity is adoption/attention context, not exchange flows.
                # It may corroborate independently observed price direction,
                # never create a directional claim from address counts alone.
                if "active_addresses_change_pct" in v:
                    activity=_number(v["active_addresses_change_pct"])
                    if activity>0 and trend:
                        strength+=.10*math.tanh(activity/100)*max(-1.,min(1.,trend))
                weighted[name]=strength*(1-age/129600)
        except (KeyError,ValueError,TypeError,OverflowError,AttributeError):
            continue
    if weighted.get("onchain_h8",0)<0 and weighted.get("onchain_tvl_context",0)<0:
        weighted["onchain_tvl_context"]=0.
    if "news_sentiment" in weighted and "polymarket_h11" in weighted:
        news,poly=weighted["news_sentiment"],weighted["polymarket_h11"]
        if news*poly>0:
            # One economic development may appear as both an article and
            # prediction-market move. Conservative shared-event cap.
            weighted[min(("news_sentiment","polymarket_h11"),key=lambda k:abs(weighted[k]))]=0.
    return max(-.25,min(.25,math.fsum(weighted.values()))),weighted


def witnessed_continuation(evidence, *, ask, bid, costs):
    """Independent closed breakout or sustained trend, not future high.

    A repeated impulse is only a cost-adjusted research scenario. Its
    magnitude is bounded by the observed 4h move; an unresolved
    overhead level still bounds that scenario. The breakout low defines
    a separate short-horizon invalidation; otherwise use original structure.
    Neither changes a stop for an open trade.
    """
    try:
        f=evidence["frames"]
        horizons=f["15"]["economic_horizons"]
        returns=[_number(horizons[k]["return_pct"]) for k in ("60","240")]
        efficiencies=[_number(horizons[k]["efficiency"]) for k in ("60","240")]
        if min(returns)<=0 or returns[1]<=costs or efficiencies[0]<=0 or efficiencies[1]<=0:
            return None
        c1=_number(f["1"]["closed_close_eur"])
        short=f["1"]["closed_short_returns_pct"]
        if _number(short["5"])<=0 or c1< _number(f["15"]["closed_close_eur"])*.995:
            return None
        # The newest *confirmed* breakout is chosen on its own evidence,
        # not because its stop makes a desired payout ratio pass.
        candidates=[]
        for k in ("5","15"):
            frame=f[k]
            close=_number(frame["closed_close_eur"])
            low=_number(frame["closed_low_eur"])
            prior=frame.get("prior_5_closed_high_eur")
            if k=="15" and prior is None:
                bars=evidence.get("initial_pit_closed_15m_ohlc",[])[-4:]
                if (len(bars)==4 and all(bars[i]["start_utc"]-bars[i-1]["start_utc"]==900 for i in range(1,4))
                    and bars[-1]["start_utc"]+900==int(_utc(frame["last_closed_bar_end_utc"]).timestamp())
                    and math.isclose(_number(bars[-1]["close"]),close,rel_tol=1e-8)
                    and math.isclose(_number(bars[-1]["low"]),low,rel_tol=1e-8)):
                    prior=max(_number(b["high"]) for b in bars[:-1])
            if prior is not None and 0< _number(prior)<close and c1>=_number(prior) and bid>=_number(prior) and low<bid and _number(frame["volume_ratio_prior_5"])>1:
                candidates.append((k,low,_number(prior),close))
                break
        # A sustained trend need not repeatedly break a fresh high to
        # stay executable. For a held higher structure after a pullback use
        # the original invalidation, not an invented nearby low.
        old_low=_number(f["15"]["recent_8bar_low_eur"])
        if candidates:
            interval,low,prior,close=candidates[0]
            if not 0.5<=(ask-low)/ask*100<=5.0:
                candidates=[]
        if not candidates:
            if not (efficiencies[0]>=.5 or efficiencies[1]>=.5) or c1<_number(f["5"]["closed_close_eur"])*.995 or bid<=old_low:
                return None
            interval,low,prior,close="15",old_low,None,_number(f["15"]["closed_close_eur"])
        if low<=0 or low>=bid or not .5<=(ask-low)/ask*100<=5.:
            return None
        # The 4h observation is the reference for a 4h thesis. A short
        # 1h move is not a ceiling on a longer holding opportunity.
        # Distinct unbroken barriers remain limiting, and both horizons
        # must independently confirm direction.
        impulse=returns[1]
        barriers=[100*(_number(v["resistance_eur"])/ask-1) for v in horizons.values()
                  if _number(v["resistance_eur"])>ask]
        return {"interval_min":int(interval),"invalidation_eur":low,"broken_high_eur":prior,
                "breakout_close_eur":close if candidates else None,"observed_impulse_pct":impulse,
                "scenario_pct":min([impulse]+barriers),"not_a_forecast":True,
                "mode":"CLOSED_BREAKOUT" if candidates else "SUSTAINED_ORIGINAL_STRUCTURE"}
    except (KeyError,ValueError,TypeError,OverflowError,ZeroDivisionError):
        return None


def _entry_economics(context,evidence,candidate,now,ask,atr,costs):
    horizons=evidence["frames"]["15"].get("economic_horizons") or {}
    trend, components=economic_trend(horizons,friction_pct=costs)
    market=economic_market_context(context,candidate["pair"],now)
    history=economic_history_penalty(context,candidate["pair"])
    concentration=0.0
    try:
        row=context["economic_history"]
        if row["pair"]==candidate["pair"]:
            concentration=max(0.,min(1.,_number(row["open_cost_eur"])/max(1.,_number(row["budget_eur"]))))
    except (KeyError,TypeError,ValueError,OverflowError):
        pass
    # A range already travelled is not remaining upside. Use witnessed
    # overhead within the structural horizon; in price discovery
    # allow only a directional extension of the existing ATR scenario.
    old_gross=4*atr/ask*100
    overhead=[]
    for key in ("60","120","240","360","1440","4320","15","30"):
        try:
            resistance=_number(horizons[key]["resistance_eur"])
            if key in components and resistance>ask:
                overhead.append((int(key),100*(resistance/ask-1)))
        except (KeyError,ValueError,TypeError,OverflowError):
            continue
    # Local highs are monitored in the trajectory, not mistaken for the
    # only exit target of a multi-hour recovery. A one-hour-or-longer
    # observed barrier bounds the scenario; no extrapolation of travelled
    # range beyond the volatility ceiling.
    longer=[value for minutes,value in overhead if minutes>=60]
    ceiling=max(longer or [value for _,value in overhead],default=None)
    barrier_support = None
    if components:
        short_strength=max(0.,components.get("15",0.),components.get("30",0.),components.get("60",0.))
        extension=old_gross*max(0.,min(1.,trend+short_strength*(1-abs(trend))))
        if ceiling is None:
            gross=extension
        else:
            nearest=min(value for _,value in overhead)
            # Credit beyond the nearest still-unbroken barrier depends on
            # actual longer trend quality and observed closed-bar breakout
            # with volume. This is a conservative scenario, not probability.
            longer_strength=max(0.,trend)
            breakout=0.
            for key in ("5","15"):
                try:
                    row=evidence["frames"][key]
                    close,prior,volume=(_number(row[k]) for k in
                        ("closed_close_eur","prior_5_closed_high_eur","volume_ratio_prior_5"))
                    if prior>0 and close>prior and volume>1:
                        breakout=max(breakout,math.tanh(volume-1)*math.tanh(100*(close/prior-1)/max(costs,.01)))
                except (KeyError,ValueError,TypeError,OverflowError):
                    continue
            barrier_support=max(0.,min(1.,longer_strength+(1-longer_strength)*short_strength*breakout))
            # Each distinct intervening barrier consumes continuation support;
            # overlapping nested horizons at the same price are one barrier.
            bands=sorted({round(value,6) for _,value in overhead if value<=ceiling})
            gross=bands[0]
            for i,(lower,upper) in enumerate(zip(bands,bands[1:]),1):
                gross+=(upper-lower)*barrier_support**i
            gross=min(old_gross,gross)
    else:
        # Legacy exact decision inputs without extended bars retain the
        # existing local-volatility scenario, clearly marked as unverified.
        gross=old_gross
    # Genuine fast independent closed-candle response may compensate for
    # broader weakness. Dampen noisy unaligned minutes, cap this contribution.
    short=evidence["frames"]["1"].get("closed_short_returns_pct") or {}
    rapid=0.0
    try:
        moves=[_number(short[k]) for k in ("1","2","5") if k in short]
        if len(moves)>=2 and all(v>0 for v in moves):
            rapid=.5*math.tanh(max(moves)/max(costs,.01))
    except (ValueError,TypeError,OverflowError):
        pass
    portfolio=0.0
    try:
        portfolio=max(0.,min(1.,_number(context["economic_history"]["portfolio_stop_risk_pct"])/100))
    except (KeyError,ValueError,TypeError,OverflowError):
        pass
    research,research_contributions=economic_research_context(context,now,trend,costs)
    feedback,learning=economic_followup_feedback(context,candidate["pair"],trend,costs)
    score=trend + .5*market - .5*history - concentration - portfolio + (rapid if components or market else 0)+research+feedback
    frame=evidence["frames"]["15"]
    interval_clock=evidence.get("original_interval_observations",{}).get("15",evidence)
    snapshot={"pair":candidate["pair"],"observed_at_utc":interval_clock["observed_at_utc"],
              "known_at_utc":interval_clock["known_at_utc"],"last_closed_at_utc":frame["last_closed_bar_end_utc"],
              "horizons":horizons}
    checked=qualified_horizon_snapshot(snapshot,candidate["pair"],now,decision_at=now)
    return gross,score,{"trend":round(trend,6),"market":round(market,6),
                        **({"entry_horizon_snapshot":{**snapshot,"horizons":checked}} if checked else {}),
                        "history_penalty":round(history,6),"concentration":round(concentration,6),
                        "portfolio_stop_risk":round(portfolio,6),"rapid_reversal_support":round(rapid,6),
                        "horizons":components,"research_contributions":research_contributions,"followup_learning":learning,
                        "gross_scenario_pct":round(gross,6),
                        "remaining_resistance_ceiling_pct":round(ceiling,6) if ceiling is not None else None,
                        "nearest_observed_resistance_pct":round(min(value for _,value in overhead),6) if overhead else None,
                        "atr_ceiling_pct":round(old_gross,6),
                        "barrier_continuation_support":round(barrier_support,6) if barrier_support is not None else None,
                        "scenario_is_not_forecast":True,
                        "opportunity_basis":"WITNESSED_OVERHEAD" if ceiling is not None else "DIRECTIONAL_EXTENSION" if components else "LOCAL_ATR_ONLY"}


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


def _qualified_context_hints(context, pair, now, frame, *, direction=1, return_rows=False):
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
        windows = row["market_up_windows" if direction>0 else "market_down_windows"]
        hints = row["hints"]
        if not isinstance(returns, dict) or not isinstance(windows, list) or not isinstance(hints, list):
            return []
        positive = {k for k in ("ret1m", "ret2m", "ret5m") if direction*_number(returns.get(k, 0)) > 0}
        if not positive:
            return []
    except (KeyError, TypeError, ValueError, OverflowError):
        return []
    result = []
    for hint in hints:
        try:
            name, scope = hint["name"], hint["scope"]
            if hint.get("economic_direction") in ("POSITIVE","NEGATIVE") and hint["economic_direction"] != ("POSITIVE" if direction>0 else "NEGATIVE"):
                continue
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
            # A reaction window must start after the event was knowable.
            # Do not qualify a pre-event price rise/fall as event evidence.
            causal_windows={k for k in positive if reaction-timedelta(minutes=int(k[3:-1]))>=max(known,event)}
            # New native witnesses include precise observed price anchors.
            # Older immutable receipts retain their original semantics.
            if "causal_return_windows" in hint:
                if not isinstance(hint["causal_return_windows"],list):
                    continue
                causal_windows.intersection_update(hint["causal_return_windows"])
            if not causal_windows or (scope=="market" and not causal_windows.intersection(windows)):
                continue
            result.append(hint if return_rows else name)
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
    return result if return_rows else sorted(set(result))


def economic_source_score(context,pair,now,frame):
    positive_rows=_qualified_context_hints(context,pair,now,frame,return_rows=True)
    negative_rows=_qualified_context_hints(context,pair,now,frame,direction=-1,return_rows=True)
    positive=sorted({h["name"] for h in positive_rows})
    negative=sorted({h["name"] for h in negative_rows})
    contributions={}
    for hint in positive_rows+negative_rows:
        try:
            name=hint["name"]
            if name not in positive and name not in negative:
                continue
            age=(now-max(_utc(hint["event_at_utc"]),_utc(hint["observed_at_utc"]))).total_seconds()
            limit=900 if name=="polymarket_h11" else 1800
            strength=.125*max(0.,1-age/limit)*max(0.,min(1.,_number(hint.get("source_strength",1.))))
            # If the same source confirms conflicting reactions, neutralize.
            sign=int(name in positive)-int(name in negative)
            contributions[name]=sign*max(abs(contributions.get(name,0.)),strength)
        except (ValueError,TypeError,KeyError,OverflowError):
            continue
    return max(-.25,min(.25,math.fsum(contributions.values()))),positive,negative


def qualitative_thesis(context, pair, now, frame, *, trend=0., market=0., friction=1.5):
    """Interpret evidence as competing economic mechanisms, not additive votes.
    
    Direct source implications can precede a price reaction. Ambiguous market
    announcements/odds are not directional until a causal reaction exists.
    Source provenance is checked again; same-source conflicts stay unresolved.
    No forecast or automatic source promotion. This is a Paper hypothesis.
    """
    sources={}
    for hint in context.get("source_event_hints",[]):
        try:
            name=hint["name"]; scope=hint["scope"]
            if scope not in ("coin","sector") or pair not in hint["pairs"]:
                continue
            if name not in ("news_sentiment","smart_money_h10","polymarket_h11"):
                continue
            direction=hint["economic_direction"]
            if direction not in ("POSITIVE","NEGATIVE") or not hint.get("impact_mechanism"):
                continue
            obs,known,event=(_utc(hint[k]) for k in ("observed_at_utc","known_at_utc","event_at_utc"))
            max_age=900 if name=="polymarket_h11" else 1800
            if not obs<=known<=now or not event<=known or not 0<=(now-max(obs,event)).total_seconds()<=max_age:
                continue
            if not all(isinstance(hint.get(k),str) and hint[k] for k in ("source_owner","source_id","hint_id")):
                continue
            # This context originates exclusively in the native qualified source
            # owner; never interpret an arbitrary market headline/odds mapping.
            if name=="news_sentiment" and hint["source_owner"] not in ("OFFICIAL_PUBLIC_SEC_RSS","OFFICIAL_PUBLIC_KRAKEN_EVENT_RSS"):
                continue
            if name=="smart_money_h10" and hint["source_owner"]!="EXISTING_H10_HYPERLIQUID_PROSPECTIVE_CAPTURE":
                continue
            if name=="polymarket_h11" and hint["source_owner"]!="EXISTING_H11_POLYMARKET_TARGETED_CAPTURE":
                continue
            item={"name":name,"direction":direction,"source_id":hint["source_id"],
                  "impact_mechanism":hint["impact_mechanism"],
                  "known_at_utc":hint["known_at_utc"],"observed_at_utc":hint["observed_at_utc"],
                  "freshness":max(0.,1-(now-max(obs,event)).total_seconds()/max_age)*max(0.,min(1.,_number(hint.get("source_strength",1.))))}
            prior=sources.get(name)
            if prior and prior["direction"]!=direction:
                item["direction"]="CONFLICT"
            sources[name]=item
        except (KeyError,ValueError,TypeError,OverflowError,AttributeError):
            continue
    reaction_context={**context}
    if isinstance(context.get("source_assisted_entry"),dict):
        entry=context["source_assisted_entry"]
        reaction_context["source_assisted_entry"]={**entry,"hints":[h for h in entry.get("hints",[]) if isinstance(h,dict) and h.get("name") not in sources]}
    reaction,positive,negative=economic_source_score(reaction_context,pair,now,frame)
    # Independent directly relevant source is not required to have positive
    # momentum. Opposing evidence lowers conviction; repeated claims are not
    # multiple independent votes. Related broad reactions are corroboration.
    pos=max((r["freshness"] for r in sources.values() if r["direction"]=="POSITIVE"),default=0.)
    neg=max((r["freshness"] for r in sources.values() if r["direction"]=="NEGATIVE"),default=0.)
    direction=("CONFLICT" if pos and neg else "POSITIVE" if pos else "NEGATIVE" if neg else "UNRESOLVED")
    if direction=="POSITIVE":
        scenario="DIRECT_CATALYST_OR_CAPITAL_ACCUMULATION"
    elif direction=="NEGATIVE":
        scenario="DIRECT_THESIS_DETERIORATION"
    elif direction=="CONFLICT":
        scenario="CONFLICTING_DIRECT_INFORMATION"
    elif trend>0 and market>0:
        scenario="RELATIVE_LEADERSHIP_OR_TREND_CONTINUATION"
    elif trend<0 and market>0:
        scenario="POSSIBLE_ROTATION_OR_RECOVERY"
    elif trend<0 and market<0:
        scenario="BROAD_DETERIORATION"
    else:
        scenario="PRICE_STRUCTURE_WITH_UNCERTAINTY"
    # The direct implication supersedes interpreting a same-source reaction
    # as a duplicate vote. Direction matters; certainty is never assumed.
    return {"scenario":scenario,"direct_direction":direction,
            "direct_sources":list(sources.values()),"direct_support":pos,"direct_opposition":neg,
            "reaction_score":reaction,"reaction_positive":positive,"reaction_negative":negative,
            "source_impulse":max(-1.,min(1.,pos-neg+reaction)),
            "scenario_is_hypothesis":True}

PAPER_MIN_NOTIONAL_EUR = 40.
PAPER_MAX_NOTIONAL_EUR = 240.
PAPER_ALLOCATION_KIND = "R7_COMPARATIVE_PAPER_ALLOCATION_V2"


def opportunity_quality(context, evidence, *, net_pct, downside_pct, direction):
    """Comparable *scenario* quality, not a fitted probability or forecast.

    The loss side includes costs. Observed class outcomes temper the hypothesis
    with shrinkage toward neutral, so sparse/no data cannot manufacture alpha.
    No fixed daily buy target; a negative-cost scenario is never executable.
    """
    hist=context.get("economic_history",{})
    learned=hist.get("research_class_returns",{}).get(evidence.get("r7_opportunity_class"),[])
    returns=[float(v) for v in learned if type(v) in (float,int) and math.isfinite(v)][-30:]
    empirical=math.fsum(returns)/(len(returns)+8) if returns else 0.
    score=_number(evidence.get("combined_score",0.))
    support=math.tanh(score+empirical/max(downside_pct,.01))
    # Symmetric opportunity trade-off: strong independent current evidence can
    # compensate nearer reward; weakness requires more reward, not smaller buys.
    required_ratio=math.exp(-support*math.log(2.)+max(0.,-score))
    rr=net_pct/downside_pct
    # Separate actual-entry scout estimates from the uniform no-buy replay:
    # these policies differ, so never pool their returns as one distribution.
    selected=hist.get("selected_class_returns",{}).get(evidence.get("r7_opportunity_class"),[])
    selected=[float(v) for v in selected if type(v) in (float,int) and math.isfinite(v)][-30:]
    calibrated=len(returns)>=8
    expected=math.fsum(returns)/len(returns) if calibrated else None
    wins=[v for v in returns if v>0]
    losses=[-v for v in returns if v<=0]
    p=(len(wins)+2)/(len(returns)+4) if calibrated else None
    gain=math.fsum(wins)/len(wins) if wins else 0.
    loss=math.fsum(losses)/len(losses) if losses else downside_pct
    conservative_loss=max(loss,downside_pct)
    break_even=conservative_loss/(gain+conservative_loss) if calibrated else None
    empirical_pass=calibrated and expected>0 and p>break_even
    # Keep a positive current scenario, original structural stop and costs.
    # Sufficient adverse evidence cannot be overridden by a high ATR target.
    selected_adverse=len(selected)>=8 and math.fsum(selected)/len(selected)<=0
    adverse=calibrated and expected<=0 and selected_adverse
    qualified=bool(direction and net_pct>0 and not adverse and (empirical_pass or rr>=required_ratio))
    rank=(max(0.,p*gain-(1-p)*conservative_loss)/downside_pct if empirical_pass else rr/required_ratio)
    return {"scenario_net_pct":net_pct,"scenario_downside_pct":downside_pct,
            "scenario_reward_risk":rr,"required_scenario_ratio":required_ratio,
            "scenario_rank":rank,"research_episode_count":len(returns),
            "research_shrunk_net_pct":empirical,
            "economic_basis":"OBSERVED_SIX_HOUR_STOP_FIRST_EPISODES" if calibrated else "UNCALIBRATED_PAPER_HYPOTHESIS",
            "empirical_admission":bool(empirical_pass),"empirical_adverse_both_cohorts":bool(adverse),
            "observed_average_net_pct":expected,"observed_shrunk_positive_episode_fraction":p,
            "observed_break_even_fraction":break_even,"selected_episode_count":len(selected),
            "selected_scout_estimate_mean_net_pct":math.fsum(selected)/len(selected) if selected else None,
            "independent_direction":bool(direction),"qualified":qualified,
            "not_a_forecast":True}


def renewed_pair_opportunity(context, evidence, frames, *, ask, stop, spread, now):
    """Distinguish a new thesis from a second evaluation of the same signal.

    Existing signed Stage2 management is separate. Only a new scout is
    compared with an authenticated previous entry, not a future outcome.
    """
    history=context.get("economic_history",{})
    prior_entries=history.get("prior_pair_entries")
    if prior_entries is None:
        # Legacy offline fixtures have no original inventory witness.
        return {"eligible":True,"reason":"NO_ORIGINAL_ENTRY_COMPARISON"}
    prior=prior_entries.get("OPEN") or prior_entries.get("CLOSED")
    is_open=history.get("pair_open_positions",0)>0
    if not prior or (is_open and not prior_entries.get("OPEN")):
        return {"eligible":not is_open,"reason":"OPEN_ENTRY_EVIDENCE_UNAVAILABLE" if is_open else "FIRST_ENTRY"}
    try:
        at=_utc(prior["entry_at_utc"]); end15=_utc(frames["15"]["last_closed_bar_end_utc"])
        end5=_utc(frames["5"]["last_closed_bar_end_utc"])
        original_ask=_number(prior["ask_eur"]); original_stop=_number(prior["stop_eur"])
        if at>now or min(original_ask,original_stop)<=0: raise ValueError("invalid prior entry")
        closed=prior.get("closed_at_utc")
        old_gross=prior.get("scenario_gross_pct")
        gross=_number(evidence["gross_scenario_pct"])
        same_structure=math.isclose(stop,original_stop,rel_tol=1e-8)
        # A recently closed position cannot immediately be opened from the
        # same still-active structure. A later genuinely distinct structure
        # may be assessed normally, without a time-based exclusion.
        if not is_open and closed and end15>_utc(closed) and not same_structure and abs(stop/original_stop-1)*100>max(spread,.01):
            return {"eligible":True,"reason":"NEW_STRUCTURE_AFTER_EXIT"}
        prior_end=_utc(prior["last_closed_at_utc"]) if prior.get("last_closed_at_utc") else at
        continuation=evidence.get("witnessed_continuation") or {}
        new_bar=end15>max(at,prior_end)
        new_breakout=False
        if continuation.get("mode")=="CLOSED_BREAKOUT":
            interval=str(continuation["interval_min"])
            close_at=_utc(frames[interval]["last_closed_bar_end_utc"])
            new_breakout=close_at>at and _number(continuation["breakout_close_eur"])>original_ask*(1+spread/100)
        improved_price=end5>at and ask<original_ask*(1-spread/100)
        higher_structure=new_bar and stop>original_stop*(1+spread/100)
        new_source=any(_utc(row["event_at_utc"])>at and row["hint_id"] not in prior.get("positive_source_ids",[])
            for row in evidence.get("qualified_positive_source_events",[]))
        new_fact=new_breakout or higher_structure or improved_price or new_source
        if not is_open and closed and end15>_utc(closed) and new_fact and old_gross is not None and abs(gross-_number(old_gross))>max(spread,.01):
            return {"eligible":True,"reason":"NEW_CLOSED_SCENARIO_AFTER_EXIT"}
        quality=evidence["opportunity_quality"]
        net=_number(quality["scenario_net_pct"]); risk=_number(quality["scenario_downside_pct"])
        rr=_number(quality["scenario_reward_risk"])
        try:
            old_net=_number(prior["scenario_net_pct"]); old_risk=_number(prior["scenario_downside_pct"])
            old_rr=_number(prior["scenario_reward_risk"])
            # An improvement must exceed quote friction rather than merely
            # changing a timestamp, or reusing the same hypothetical upside.
            required=_number(quality.get("required_scenario_ratio",1.))
            surplus_improvement=(net-old_net)+required*(old_risk-risk)
            improvement=(net>0 and rr>old_rr and surplus_improvement>=max(spread,.01))
            if new_source and net>=old_net and rr>=old_rr:
                improvement=improvement or _number(quality["scenario_rank"])>_number(prior["scenario_rank"])
        except (ValueError,TypeError,KeyError):
            improvement=False  # no comparable legacy entry; Stage2 remains available
        return {"eligible":bool(new_fact and improvement),"reason":"NEW_ECONOMIC_OPPORTUNITY" if new_fact and improvement else "REPEATED_OR_NOT_IMPROVED_ENTRY",
                "previous_entry_at_utc":prior["entry_at_utc"],"new_breakout":new_breakout,
                "new_structure":higher_structure,"improved_price":improved_price,"new_source":new_source,
                "economic_improvement":improvement}
    except (ValueError,TypeError,KeyError,OverflowError):
        return {"eligible":False,"reason":"PRIOR_ENTRY_COMPARISON_UNVERIFIED"}


def adaptive_scout_allocation(*, context, pair, ask, stop, net_rr, evidence, metadata):
    """Only EUR 40–240 new Paper buys, or no fill. No market-minimum scouts.

    The owner-authorized maximum at the existing 2% reference stop determines
    the per-coin EUR risk envelope. Original stops, cash and ACK are unchanged.
    Old V1 receipts retain their separate original validation rules.
    """
    row=context.get("economic_history",{})
    if not isinstance(row,dict) or not all(k in row for k in ("trade_ack_complete","spendable_cash_eur","budget_eur","pair")):
        return None
    def reject(reason):
        return {"kind":PAPER_ALLOCATION_KIND,"scout_eur":0.,"reason":reason}
    if row["pair"]!=pair or row["trade_ack_complete"] is not True:
        return reject("CAPITAL_UNVERIFIED")
    try:
        cash=_number(row["spendable_cash_eur"]); budget=_number(row["budget_eur"])
        if cash<=0 or budget<=0: raise ValueError("no capital")
        fee=FEE_PCT_PER_SIDE/100; slip=SLIPPAGE_PCT_PER_SIDE/100
        factor=(1-slip)*(1-fee)
        risk=1+fee-stop/ask*factor
        reference=min(PAPER_MAX_NOTIONAL_EUR,budget)*(1+fee-.98*factor)
        if not 0<stop<ask or risk<=0: raise ValueError("risk")
        rr=max(0.,_number(net_rr))
        quality=evidence.get("opportunity_quality",{})
        rank=_number(quality.get("scenario_rank",rr))
        thesis=evidence.get("qualitative_thesis",{})
        impulse=_number(thesis.get("source_impulse",0.))
        research=evidence.get("research_contributions",{})
        if isinstance(research,dict):
            impulse+=max(-.25,min(.25,math.fsum(_number(v) for v in research.values())))
        conviction=max(0.,min(1.,rank/(1+rank)*(1+max(-.5,min(.5,impulse)))))
        conviction*=1-.5*economic_history_penalty(context,pair)*(1-max(0.,min(1.,impulse)))
        risk_load=max(0.,_number(row.get("portfolio_stop_risk_pct",0.)))/100
        open_cost=max(0.,_number(row.get("open_cost_eur",0.)))
        group_risk=max(0.,_number(row.get("pair_open_stop_risk_eur",0.)))
        # Aggregate same-coin exposure: no repeated independent risk allowance.
        cap=min(PAPER_MAX_NOTIONAL_EUR,cash/(1+fee),max(0.,reference-group_risk)/risk,
                max(0.,PAPER_MAX_NOTIONAL_EUR-open_cost/(1+fee)))
        capacity=min(cap,max(0.,_number(evidence.get("entry_liquidity_capacity_eur",evidence.get("closed_minute_turnover_eur",cap)))))/(1+risk_load)
        # Admission already established the comparative economic quality.
        # Size admitted positions *within* the owner's 40–240 range;
        # never manufacture capacity for an inadmissible or cash-limited case.
        amount=math.floor(100*(PAPER_MIN_NOTIONAL_EUR+(capacity-PAPER_MIN_NOTIONAL_EUR)*conviction
                   if quality.get("qualified") is True and capacity>=PAPER_MIN_NOTIONAL_EUR
                   else capacity*conviction))/100
        min_qty=float(metadata["ordermin"]); costmin=float(metadata["costmin"])
        min_cost=max(costmin,min_qty*ask)
        if not math.isfinite(min_cost) or min_qty<=0 or costmin<0:
            raise ValueError("market minimum")
        qty=math.floor(amount/ask*1e10)/1e10
        # Do not inflate weak hypotheses or round up against a risk/cash limit.
        if amount<PAPER_MIN_NOTIONAL_EUR or qty*ask<PAPER_MIN_NOTIONAL_EUR-1e-8 or qty<min_qty or qty*ask<costmin or amount>capacity:
            amount=0.
        return {"kind":PAPER_ALLOCATION_KIND,"scout_eur":amount,
                "reference_risk_eur":reference,"stop_risk_eur":amount*risk,
                "pair_open_stop_risk_eur":group_risk,"pair_open_cost_eur":open_cost,
                "budget_eur":budget,"max_scout_eur":PAPER_MAX_NOTIONAL_EUR,
                "cash_before_eur":cash,"minimum_order_eur":min_cost,
                "ordermin":min_qty,"costmin":costmin,"conviction":conviction,
                "reason":"RISK_AND_OPPORTUNITY_SIZED" if amount else "VIRTUAL_RESEARCH_BELOW_40_OR_CAPACITY"}
    except (ValueError,KeyError,TypeError,OverflowError,ZeroDivisionError):
        return reject("CAPITAL_OR_RISK_UNVERIFIED")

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
        structural_basis="ORIGINAL_CLOSED_15M_STRUCTURE"
        costs_pct = 2*FEE_PCT_PER_SIDE + spread + 2*SLIPPAGE_PCT_PER_SIDE
        continuation=witnessed_continuation(evidence,ask=ask,bid=bid,costs=costs_pct) if v3_paper_entry_profile else None
        if risk_pct>5 and continuation and continuation["mode"]=="CLOSED_BREAKOUT":
            low=continuation["invalidation_eur"]
            risk_pct=(ask-low)/ask*100
            structural_basis="ORIGINAL_CLOSED_BREAKOUT_STRUCTURE"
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
        # The original structural invalidation and target must describe the
        # same opportunity. Never select a nearer 5m low to make a trade fit.
        # A short trade is still possible when its witnessed structure fits.
        if not 0.5 <= risk_pct <= 5.0 or low>=bid:
            if v3_paper_entry_profile and risk_pct>5.0 and low<bid and candidate.get("entry_origin")!="WAIT_RECHECK":
                # Wait for an executable lower entry instead of chasing a
                # still higher breakout. A new complete P4 revalidates the
                # structure, sources, spread, costs and risk from scratch.
                return {**_decision("WAIT","EXTENDED","RULE_STRUCTURAL_PULLBACK_REQUIRED",
                    "Wait for a closer entry to the original structural support.",ttl=30,
                    watch=[{"metric":"ask_eur","op":"<=","value":round(low/.95,10)},
                           {"metric":"bid_eur","op":">","value":round(low,10)}]),
                    "economic_evidence":{"structural_stop_eur":low,"structural_risk_pct":risk_pct,
                        "atr15_eur":atr,"stop_basis":"ORIGINAL_CLOSED_15M_STRUCTURE"}}
            return _reject("RULE_STOP_NOT_EXECUTABLE", "Original structural stop outside permitted risk/volatility band.")
        # A research target assumption, explicitly not a claimed market forecast.
        # Net projected upside must cover two taker fees, spread and slippage.
        hypothetical_gross_pct = 4*atr/ask*100
        costs_pct = 2*FEE_PCT_PER_SIDE + spread + 2*SLIPPAGE_PCT_PER_SIDE
        economic_score=0.0
        economic_evidence={}
        if v3_paper_entry_profile:
            hypothetical_gross_pct,economic_score,economic_evidence = _entry_economics(
                context,evidence,candidate,now,ask,atr,costs_pct)
        thesis={}
        if v3_paper_entry_profile:
            thesis=qualitative_thesis(context,candidate["pair"],now,f1,
                trend=economic_evidence.get("trend",0.),market=economic_evidence.get("market",0.),friction=costs_pct)
            economic_evidence["qualitative_thesis"]=thesis
            economic_evidence.update(structural_stop_eur=low,structural_risk_pct=risk_pct,atr15_eur=atr,
                                     stop_basis=structural_basis,
                                     structural_stop_atr=(bid-low)/atr)
        if v3_paper_entry_profile and continuation:
            hypothetical_gross_pct=max(hypothetical_gross_pct,continuation["scenario_pct"])
            economic_evidence["witnessed_continuation"]=continuation
        if v3_paper_entry_profile:
            # Distinct witnessed setups, not a universal four-ATR forecast.
            horizons = economic_evidence.get("horizons", {})
            longer = max((v for k,v in horizons.items() if int(k)>=60), default=0.)
            recent = max((horizons.get(k,0.) for k in ("15","30","60")), default=0.)
            market = economic_evidence.get("market",0.)
            direct = thesis.get("direct_direction")=="POSITIVE"
            opportunity = ("CATALYST" if direct else "MOMENTUM" if early_momentum else
                           "TREND" if longer>0 and recent>0 else
                           "ROTATION" if market>0 and c1>=c15 else "RECOVERY")
            reference = hypothetical_gross_pct
            ceiling=economic_evidence.get("remaining_resistance_ceiling_pct")
            nearest=economic_evidence.get("nearest_observed_resistance_pct")
            if direct and type(nearest) in (int,float) and nearest>0:
                hypothetical_gross_pct=max(hypothetical_gross_pct,min(nearest,4*atr/ask*100))
            # Multi-hour scenarios use witnessed structure, not the 15m
            # volatility ceiling. Continuation credit scales with independent
            # observed direction; never extrapolate beyond known resistance.
            economic_evidence.update(r7_opportunity_class=opportunity,
                reference_gross_scenario_pct=reference,
                gross_scenario_pct=hypothetical_gross_pct,
                all_in_cost_pct=costs_pct, research_experiment=True)
        net_pct = hypothetical_gross_pct-costs_pct
        # Price noise is part of economic downside even when a valid local
        # structure makes the actual executable stop unusually close.
        economic_risk_pct=max(risk_pct,100*atr/ask) if v3_paper_entry_profile else risk_pct
        if v3_paper_entry_profile:
            economic_evidence["economic_downside_pct"]=economic_risk_pct+costs_pct
            # A calibrated net observation is a different economic basis
            # from an assumed resistance/ATR target. Use its conservative
            # shrunk after-cost value as the P4 economic scenario if stronger.
            empirical_basis=opportunity_quality(context,economic_evidence,
                net_pct=net_pct,downside_pct=economic_risk_pct+costs_pct,direction=True)
            historical_net=empirical_basis["research_shrunk_net_pct"]
            if empirical_basis["empirical_admission"] and historical_net>max(0.,net_pct):
                economic_evidence["technical_gross_scenario_pct"]=hypothetical_gross_pct
                hypothetical_gross_pct=costs_pct+historical_net
                net_pct=historical_net
                economic_evidence.update(gross_scenario_pct=hypothetical_gross_pct,
                    observed_net_scenario_basis="SHRUNK_ACKED_STOP_FIRST_RESEARCH_EPISODES")
        # All-in downside includes costs, consistent with P4 revalidation.
        net_rr = net_pct/(economic_risk_pct+costs_pct) if v3_paper_entry_profile else net_pct/risk_pct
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
            # Use the already selected actual structural invalidation level.
            # Do not shorten it merely to improve the payout ratio.
            if low < bid and net_pct >= 1.5 and net_pct/(economic_risk_pct+costs_pct) >= 1.25:
                net_rr = net_pct/(economic_risk_pct+costs_pct)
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
                    context_buy = (r1 > 0 and r2 > 0 and r5 >= 0 and c1 >= c15
                        and ask >= c1*0.995 and not weak_recovery and liquid
                        and spread <= V3_PAPER_EARLY_MAX_SPREAD_PCT and low < bid
                        and net_pct >= 1.5 and net_pct/(economic_risk_pct+costs_pct) >= 1.25)
                    if context_buy:
                        net_rr = net_pct/(economic_risk_pct+costs_pct)
                except (KeyError, TypeError, ValueError, OverflowError):
                    pass
        if v3_paper_entry_profile:
            source_score,hints,negative_hints=economic_source_score(context,candidate["pair"],now,f1)
            # Qualified source evidence can support a borderline real setup,
            # while negative multi-horizon/market/history evidence raises
            # the required net edge rather than creating a permanent veto.
            # Correlated releases are not independent directional votes.
            # Source implication itself may justify an early exploratory scout
            # before technical momentum has formed; an adverse source may
            # invalidate the thesis even when price indicators look good.
            economic_score += thesis.get("source_impulse",source_score)
            economic_evidence["source_score"]=round(source_score,6)
            economic_evidence["qualified_positive_sources"]=hints
            qualified_events=[{"hint_id":h["hint_id"],"event_at_utc":h["event_at_utc"]}
                for h in _qualified_context_hints(context,candidate["pair"],now,f1,return_rows=True)
                if h.get("economic_direction")=="POSITIVE" and h.get("scope")=="coin"]
            economic_evidence["qualified_positive_source_ids"]=[h["hint_id"] for h in qualified_events]
            economic_evidence["qualified_positive_source_events"]=qualified_events
            economic_evidence["qualified_negative_sources"]=negative_hints
            economic_evidence["combined_score"]=round(economic_score,6)
            if economic_evidence.get("horizons") or economic_score:
                # A non-directional high ATR cannot by itself meet increased
                # downside requirements; a genuine rapid reversal is tradable
                # when its independent momentum/volume and all-in edge suffice.
                downside=economic_risk_pct+costs_pct
                required_rr=1.25+max(0.,-economic_score)+economic_evidence.get("history_penalty",0.)*(1-thesis.get("direct_support",0.))+max(0.,thesis.get("direct_opposition",0.)-thesis.get("direct_support",0.))
                economically_supported = net_pct >= 1.5 + max(0.,-economic_score)*costs_pct and net_pct/downside >= required_rr
                if not economically_supported:
                    base_buy=experimental_buy=context_buy=False
                elif economic_score>0 and not (base_buy or experimental_buy or context_buy):
                    # Existing real volume/price and spread guards, independent
                    # evidence of a continuation rather than a source-only BUY.
                    aligned = c1>=c15 and ask>=c1*.995 and (strong_price or early_momentum)
                    actual_liquid=((f1.get("volume_ratio_status")=="VALID" or (direct and f1.get("status")=="VALID")) and
                        type(f1.get("closed_volume_base")) in (int,float) and
                        _number(f1["closed_volume_base"])*c1>=_number(spec["entry"]["scout_notional_eur"]))
                    if aligned and actual_liquid and volume>=.7 and spread<=buy_spread_ceiling and low<bid and not weak_recovery:
                        context_buy=True
                    # A directly attributable catalyst is a distinct economic
                    # opportunity, not a technical confirmation of 1/2/5m.
                    # Still require fresh executable liquidity, structural
                    # invalidation, no chase and the same all-in economics.
                    if (thesis.get("direct_direction")=="POSITIVE"
                            and thesis.get("direct_support",0)>0
                            and not weak_recovery and actual_liquid
                            and ask>=c1*.995 and low<bid and spread<=MAX_SPREAD_PCT):
                        context_buy=True
                    # Relative leadership or an emerging recovery can start
                    # without all three short candles aligned, but it needs
                    # actual positive price/market response, rather than hope.
                    if (thesis.get("scenario") in ("RELATIVE_LEADERSHIP_OR_TREND_CONTINUATION","POSSIBLE_ROTATION_OR_RECOVERY")
                            and actual_liquid and c1>=c15 and ask>=c1*.995
                            and economic_evidence.get("market",0)>0 and low<bid
                            and spread<=buy_spread_ceiling and not weak_recovery
                            and any(type(v) in (float,int) and v>0 for v in short.values())):
                        context_buy=True
                if base_buy or experimental_buy or context_buy:
                    net_rr=net_pct/downside
        flexible_buy=False
        if v3_paper_entry_profile:
            actual_liquid=((f1.get("volume_ratio_status")=="VALID" or (direct and f1.get("status")=="VALID")) and
                type(f1.get("closed_volume_base")) in (int,float) and
                _number(f1["closed_volume_base"])*c1>=PAPER_MIN_NOTIONAL_EUR)
            minute_turnover=max(0.,_number(f1.get("closed_volume_base",0.))*c1) if (f1.get("volume_ratio_status")=="VALID" or (direct and f1.get("status")=="VALID")) and type(f1.get("closed_volume_base")) in (float,int) else 0.
            liquidity_capacity=minute_turnover
            if continuation:
                try:
                    # An isolated quiet minute is not the full liquidity
                    # window of a multi-hour trade. Conservative per-minute
                    # averages from both already verified 5m and 15m candles,
                    # not a sum of overlapping volumes or order-book depth.
                    averages=[_number(frames[k]["closed_volume_base"])*_number(frames[k]["closed_low_eur"])/int(k)
                              for k in ("5","15")]
                    if all(frames[k].get("status")=="VALID" and _number(frames[k]["closed_low_eur"])>0 and _number(frames[k]["closed_volume_base"])>=0 for k in ("5","15")):
                        liquidity_capacity=max(minute_turnover,min(averages))
                except (KeyError,ValueError,TypeError,OverflowError):
                    pass
            if actual_liquid or (continuation and liquidity_capacity>=PAPER_MIN_NOTIONAL_EUR):
                actual_liquid=True
            positive_minutes=sum(type(v) in (float,int) and v>0 for v in short.values())
            independent_source=bool(direct or hints)
            if "economic_history" not in context and "closed_volume_base" not in f1:
                actual_liquid=bool(standard or early)  # historical comparison only
            direction=(standard or early_momentum or bool(continuation) or
                (longer>0 and recent>0 and c1>=c15) or
                (market>0 and positive_minutes>=2) or
                (independent_source and c1>=c15 and positive_minutes>=2 and all(v>=0 for v in short.values())) or direct)
            quality=opportunity_quality(context,economic_evidence,net_pct=net_pct,
                downside_pct=economic_risk_pct+costs_pct,direction=direction)
            economic_evidence["opportunity_quality"]=quality
            if actual_liquid and (type(f1.get("closed_volume_base")) in (float,int) or continuation):
                economic_evidence["closed_minute_turnover_eur"]=minute_turnover
                economic_evidence["entry_liquidity_capacity_eur"]=liquidity_capacity
            executable=(actual_liquid and (volume>=.7 or minute_volume>=1. or standard or early or bool(continuation) or direct or quality["empirical_admission"])
                and (not weak_recovery or direct) and (ask>=c1*.995 or bool(continuation) or direct) and low<bid and spread<=(MAX_SPREAD_PCT if early_momentum or direct or continuation else buy_spread_ceiling)
                and (thesis.get("direct_direction")!="NEGATIVE" or economic_score>0))
            # All paths, including old strong signals, face the same economic
            # comparison. Hypotheses below the required payoff go to research.
            admitted=quality["qualified"] and executable
            base_buy=base_buy and admitted
            experimental_buy=experimental_buy and admitted
            context_buy=context_buy and admitted
            flexible_buy=admitted and not (base_buy or experimental_buy or context_buy)
            economic_evidence["virtual_research_only"]=not admitted
            economic_evidence["flexible_paper_scout"]=False
        if v3_paper_entry_profile and (base_buy or experimental_buy or context_buy or flexible_buy):
            comparison=renewed_pair_opportunity(context,economic_evidence,frames,ask=ask,stop=low,spread=spread,now=now)
            economic_evidence["pair_entry_comparison"]=comparison
            if not comparison["eligible"]:
                economic_evidence["virtual_research_only"]=True
                return {**_reject("RULE_PAIR_ENTRY_NOT_NEW_OR_IMPROVED",
                    "Same-pair entry requires independently renewed economic opportunity; existing positions retained."),
                    "economic_evidence":economic_evidence}
        if base_buy or experimental_buy or context_buy or flexible_buy:
            trigger = max(ask*1.003, high5*1.001)
            if v3_paper_entry_profile and trigger>ask*1.02 and (economic_score>0 or flexible_buy):
                # The distant previous high is not a reason to block a valid
                # scout; Stage2 must still clear its actual current price,
                # economic, signed risk and fresh-bid gates later.
                trigger=ask*1.02
            if trigger <= ask or (trigger-ask)/ask*100 > 2+1e-8:
                return _reject("RULE_STAGE2_CONFIRMATION_TOO_FAR", "No valid near-term Stage 2 level.")
            return {
                "decision": "BUY_SCOUT", "setup_lane": "CONTINUITY",
                "summary": "Paper-only economic thesis supported by executable price, structural risk and cost coverage; opportunity is a scenario, not a forecast.",
                "reason_codes": ["RULE_V3_WITNESSED_CONTINUATION" if continuation and flexible_buy else "RULE_V3_COMPARATIVE_OPPORTUNITY" if flexible_buy
                                 else "RULE_V3_SOURCE_CONTEXT_RESEARCH_PASS" if context_buy
                                 else "RULE_V3_SHORT_MOMENTUM_RESEARCH_PASS" if experimental_buy
                                 else "RULE_EARLY_MOMENTUM_COST_AND_RISK_PASS" if early and not standard
                                 else "RULE_CLOSED_PRICE_VOLUME_AND_RISK_PASS"],
                "missing_triggers": [], "stop_eur": round(low, 10),
                "ttl_minutes": 0,
                "expected_remaining_move_pct": round(hypothetical_gross_pct, 4),
                "risk_reward_after_costs": round(net_pct/(risk_pct+costs_pct) if v3_paper_entry_profile else net_rr, 4),
                "stage2_trigger_eur": round(trigger, 10),
                "stage2_ttl_minutes": 60 if v3_paper_entry_profile and thesis.get("direct_direction")=="POSITIVE" else 30,
                "watch_conditions": [],
                **({"economic_evidence":economic_evidence} if v3_paper_entry_profile else {}),
            }
        # A promising multi-hour thesis must not be rechecked only on an
        # even higher breakout when the present price already lacks all-in
        # reward/risk. Retain one bounded, economically actionable pullback
        # watch. No wider stop, target inflation or new BUY authorization.
        if (v3_paper_entry_profile and candidate.get("entry_origin")!="WAIT_RECHECK"
                and economic_evidence.get("trend",0.)>0 and net_pct>0
                and any(score>0 for key,score in economic_evidence.get("horizons",{}).items() if int(key)>=60)
                and any(economic_evidence.get("horizons",{}).get(key,0.)>0 for key in ("15","30","60"))
                and thesis.get("direct_direction")!="NEGATIVE" and not weak_recovery
                and not economically_supported):
            # Solve exactly the existing cost/risk inequalities against the
            # current scenario target, original stop and ATR noise floor.
            # The target is a fixed observation-time scenario, not a forecast.
            target=ask*(1+hypothetical_gross_pct/100)
            required_net=1.5+max(0.,-economic_score)*costs_pct
            cap=min(
                low/.95, # unchanged maximum initial structural risk
                100*target/(100+costs_pct+required_net),
                100*(target+required_rr*low)/((1+required_rr)*(100+costs_pct)),
                100*(target-required_rr*atr)/(100+costs_pct*(1+required_rr)))
            cap=math.floor(cap*1e10)/1e10
            # Must admit a price within the *existing* 0.5–5% risk band.
            # Recheck on a fresh closed minute and still-valid actual bid.
            if low/.995<=cap<ask:
                return {**_decision("WAIT","CONTINUITY","RULE_ECONOMIC_PULLBACK_REVIEW",
                    "Intact longer trend; review only if the existing all-in economic edge can improve at a lower entry.",
                    ttl=30,watch=[
                        {"metric":"ask_eur","op":"<=","value":cap},
                        {"metric":"bid_eur","op":">","value":round(low,10)},
                        {"metric":"closed_1m_close_eur","op":">=","value":round(low,10)},
                        {"metric":"spread_pct","op":"<=","value":spread}]),
                    "economic_evidence":{**economic_evidence,"economic_pullback_target_eur":target,
                        "economic_pullback_max_ask_eur":cap,"economic_pullback_required_rr":required_rr,
                        "economic_pullback_required_net_pct":required_net}}
        # A distant observed target is conditional, not a basis for a
        # BUY. Retain the existing single fresh review for a potentially
        # economic breakout rather than converting every uncertain
        # opportunity into a terminal rejection. No fresh P4 may reuse this
        # conditional ceiling as its executable net edge.
        review_net,review_rr=net_pct,net_rr
        barrier_trigger=None
        if v3_paper_entry_profile and candidate.get("entry_origin")!="WAIT_RECHECK":
            limit=economic_evidence.get("remaining_resistance_ceiling_pct")
            nearest=economic_evidence.get("nearest_observed_resistance_pct")
            if limit is not None and nearest is not None and nearest<limit:
                conditional=min(economic_evidence["atr_ceiling_pct"],limit)-costs_pct
                if conditional>net_pct:
                    review_net=conditional
                    review_rr=conditional/(economic_risk_pct+costs_pct)
                    if net_pct<1.5 or net_rr<1.25:
                        barrier_trigger=ask*(1+nearest/100)
        # WAIT remains machine-executable; never infer a signal from prose.
        near_momentum = (v3_paper_entry_profile and candidate.get("entry_origin") != "WAIT_RECHECK"
                         and early_momentum and (early or minute_supported) and review_net > 0)
        if (v3_paper_entry_profile and short and c1 >= c15 and volume >= 0.7
                and review_net >= 1.5 and review_rr >= 1.25) or near_momentum:
            # One-minute watch is only a REVIEW trigger. Fresh P4 rechecks
            # every economic and risk condition including current spread.
            return {**_decision(
                "WAIT", "CONTINUITY", "RULE_EARLY_CONFIRMATION_PENDING",
                "Review again on a new closed minute with a stronger price.",
                watch=[{"metric": "closed_1m_close_eur", "op": ">=", "value": round(max(c1*1.002,barrier_trigger or 0), 10)},
                       {"metric": "spread_pct", "op": "<=", "value": V3_PAPER_EARLY_MAX_SPREAD_PCT}],
                ttl=30),"economic_evidence":economic_evidence}
        if c5 >= c15 and volume >= 0.7 and review_net >= 1.5 and review_rr >= 1.25:
            threshold = round(max(max(c5, high5)*1.002,barrier_trigger or 0), 10)
            missing = ["Closed 5m close above recent high", f"Closed 5m volume ratio at least {buy_volume_floor}"]
            watch = [{"metric": "closed_5m_close_eur", "op": ">=", "value": threshold},
                     {"metric": "closed_5m_volume_ratio_5", "op": ">=", "value": buy_volume_floor}]
            if v3_paper_entry_profile:
                missing.append("Current spread at most 0.20 percent")
                watch.append({"metric": "spread_pct", "op": "<=", "value": buy_spread_ceiling})
            return {**_decision(
                "WAIT", "CONTINUITY", "RULE_CONFIRMATION_PENDING",
                "Wait for next closed 5m breakout and volume confirmation.",
                missing=missing, watch=watch, ttl=30),
                **({"economic_evidence":economic_evidence} if v3_paper_entry_profile else {})}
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
            rejected["economic_evidence"]=economic_evidence
        return rejected
    except (KeyError, TypeError, ValueError, OverflowError, ZeroDivisionError):
        return _reject("RULE_SOURCE_INVALID", "Incomplete or invalid source data; no paper entry.")
