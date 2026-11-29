"""AP4 research only. No runtime import path, writes, network or live settings.
All thresholds for B-E must be supplied by the research caller, never defaults.
A uses original estimator. OHLC cannot establish actual quote or fill.
"""
from datetime import timedelta
import math
from paper_evaluator.v3_experimental_paper_pathwise_economics_v1 import estimate_closed_1m_paper_path
from paper_evaluator.v3_entry_handoff_probe import utc


def positive(x):
    if type(x) not in (int,float) or not math.isfinite(x) or x<=0: raise ValueError('positive research parameter required')
    return float(x)


def compare(case, parameters):
    """Matched entries and costs, conservative stop first; next-bar amendments.
    Caller must provide original continuous source plus externally defined regime
    and train/validation assignment. No automatic best-variant selection.
    """
    base=estimate_closed_1m_paper_path(**case)
    if base['status']!='MATURE_ESTIMATED_PAPER_NET_NOT_VERIFIED_FILL':
        return {'status':base['status'],'variants':None,'economic_selection':False}
    if set(parameters)!={'break_even_r','atr_period','atr_multiple','momentum_period','time_review_minutes','partial_r','partial_fraction','min_partial_eur'}:
        raise ValueError('complete explicit experiment parameters required')
    br=positive(parameters['break_even_r']); am=positive(parameters['atr_multiple']); pr=positive(parameters['partial_r'])
    pf=positive(parameters['partial_fraction']); minimum=positive(parameters['min_partial_eur'])
    ap,mp,tr=[parameters[k] for k in ('atr_period','momentum_period','time_review_minutes')]
    if not all(type(x) is int and 1<=x<=4320 for x in (ap,mp,tr)) or not 0<pf<1: raise ValueError('invalid research parameters')
    ask=case['entry_ask_eur']; original_stop=case['stop_eur']; trigger=case['stage2_trigger_eur']
    fee=case.get('taker_fee_pct_each_side',.6)/100; spread=case.get('spread_assumption_pct',.2)/100; slip=case.get('slippage_pct_each_side',.08)/100
    scout=case.get('scout_eur',50); second=case.get('stage2_eur',50); sell_factor=(1-spread/2)*(1-slip)*(1-fee)
    entry=utc(case['entry_at_utc']); expiry=entry+timedelta(minutes=case['stage2_ttl_minutes'])
    # Baseline may stop early: the original validates the complete horizon before
    # simulating. Other variants still receive the same complete horizon.
    target=entry+timedelta(minutes=case['horizon_minutes']); bars=[]
    for b in case['closed_1m_bars']:
        bars.append(b)
        if utc(b['start_at_utc'])+timedelta(minutes=1)>=target:break
    def run(variant):
        qty=scout/(ask*(1+slip)); cost=scout*(1+fee); total_qty=qty
        proceeds=0.; stop=original_stop; peak=ask; prev=ask
        stage2=False; partial=False; pending=None; armed=False
        true_ranges=[]; closes=[]; lows=[]; highwater=0.; dd=0.; reason='HORIZON'; at=None; partial_count=0
        capital_minutes=0.; bars_held=0; risk_eur=cost-qty*original_stop*sell_factor
        first_armed_at=None; stop_updates=0; realized_terminal=False
        for b in bars:
            at=utc(b['start_at_utc']); op,hi,lo,cl=[b[k] for k in ('open','high','low','close')]
            # All stop checks precede pending sales, Stage2 and later-bar signals.
            if lo<=stop:
                proceeds+=qty*min(op,stop)*sell_factor;qty=0.;reason='STOP';realized_terminal=True;break
            if pending=='EXIT' and qty:
                proceeds+=qty*op*sell_factor;qty=0.;reason='MOMENTUM_TIME_NEXT_OPEN';realized_terminal=True;break
            if pending=='PARTIAL' and qty and not partial:
                amount=qty*pf
                if amount*op*sell_factor>=minimum and (qty-amount)*op*sell_factor>=minimum and op*sell_factor>=max(0.,(cost-proceeds)/qty):
                    proceeds+=amount*op*sell_factor;qty-=amount;partial=True;partial_count+=1
            pending=None
            if not stage2 and not partial and at<expiry and hi>=trigger:
                added=second/(max(trigger,op)*(1+spread/2+slip))
                qty+=added;total_qty+=added;cost+=second*(1+fee);stage2=True
                risk_eur=cost-total_qty*original_stop*sell_factor
            # Comparable, explicitly approximate close-to-close drawdown and
            # time-weighted capital exposure; no intrabar peak is a realized gain.
            pnl=proceeds+qty*cl*sell_factor-cost;highwater=max(highwater,pnl);dd=max(dd,highwater-pnl)
            capital_minutes+=cost*qty/total_qty;bars_held+=1
            peak=max(peak,hi);true_ranges.append(max(hi-lo,abs(hi-prev),abs(lo-prev)));closes.append(cl);lows.append(lo);prev=cl
            floor=max(0.,(cost-proceeds)/(qty*sell_factor))
            previous_stop=stop
            # R is the NET modeled original stop loss, not gross price distance.
            if variant!='A' and pnl>=br*risk_eur and floor<cl:
                if not armed:first_armed_at=(at+timedelta(minutes=1)).isoformat()
                armed=True
            if armed and floor<cl:stop=max(stop,floor)
            if variant in ('C','D','E') and armed and len(true_ranges)>=ap:
                proposed=peak-am*sum(true_ranges[-ap:])/ap
                if floor<=proposed<cl:stop=max(stop,proposed)
            if stop>previous_stop:stop_updates+=1
            # Time alone is never a sale trigger. D/E require a contemporaneous
            # momentum/structure break after the explicit review interval;
            # this can release loss-making stagnant capital, not only winners.
            if (variant in ('D','E') and len(closes)>mp
                    and (at+timedelta(minutes=1)-entry).total_seconds()>=tr*60
                    and cl<closes[-mp-1] and cl<min(lows[-mp-1:-1])):
                pending='EXIT'
            elif variant=='E' and not partial and pnl>=pr*risk_eur and cl>=floor:
                pending='PARTIAL'
        # Horizon marks are comparison estimates, not executed terminal exits.
        if qty:proceeds+=qty*bars[-1]['close']*sell_factor;qty=0.
        return {'net_pnl_eur':round(proceeds-cost,6),'net_return_pct':round(100*(proceeds-cost)/cost,6),'exit_reason':reason,'exit_at_utc':at.isoformat(),'stage2_modelled_filled':stage2,'partial_count':partial_count,'max_close_drawdown_eur':round(dd,6),'capital_eur_minutes':round(capital_minutes,6),'bars_held':bars_held,'net_risk_eur':round(risk_eur,6),'first_net_protection_armed_at_utc':first_armed_at,'stop_updates':stop_updates,'modeled_terminal_exit':realized_terminal,'research_only':True}
    matched=run('A')
    if not math.isclose(matched['net_pnl_eur'],base['net_pnl_eur'],rel_tol=0,abs_tol=1e-6) or matched['stage2_modelled_filled']!=base['stage2_modelled_filled']:
        raise ValueError('baseline A diverges from original pathwise estimator')
    return {'status':'RESEARCH_ESTIMATES_ONLY','economic_selection':False,'variants':{'A':{**base,**matched},'B':run('B'),'C':run('C'),'D':run('D'),'E':run('E')},'limitations':'OHLC modeled costs; horizon marks not actual fills; no population selection or live parameter authorization'}
