"""Rules Lab preview/replay use the live structural fact tape and transition function."""
from datetime import datetime

from full.pullback_state import step
from full.structure_facts import daily_qualification, draw, market_for, structural_reference
from full.structure_runtime import strategy_tape
from rules_lab.paths import canonical_sha


def run_monitor(snap, rule, freeze, run, inbox, events, *, tag='', **unused):
    day, previous = int(freeze['day']), int(freeze['observation_day'])
    counts = dict(touch_events=0, missing_minute=0, bars=0, true=0, false=0, unknown=0,
                  no_fill=0, indicator_done=0, indicator_waiting=0, resumed_first_touch=0,
                  duplicate_trigger_bars=0)
    missing, samples = [], []
    cutoff = day*1000000+150000
    start_states = run.read('structure', 'before_%s.json'%day, default=None)
    if start_states is None:
        start_states = run.read('structure', 'rounds.json', default={})
        if any(s.get('last_at', 0)//1000000 >= day for s in start_states.values()):
            raise ValueError('STRUCTURE_REPLAY_PRIOR_CHECKPOINT_REQUIRED')
        run.write('structure', 'before_%s.json'%day, value=start_states)
    end_states = dict(start_states)
    for stock in freeze['candidates']:
        code = stock['code']
        today = snap.minute_bars(day, code) or []
        if not today:
            counts['missing_minute'] += 1
            missing.append(dict(code=code, reason='NO_MINUTE_FILE_FOR_DAY'))
            continue
        days = [d for d in snap.minute_days() if int(d)<=day][-10:]
        bars = [b for d in days for b in snap.minute_bars(int(d), code) or []]
        bars.sort(key=lambda b:b['ts'])
        zones = stock.get('zones') or [dict(lower=stock['zone_lower'], upper=stock['zone_upper'])]
        daily = daily_qualification(snap.daily_asof(code, previous), previous*1000000+150000,snap.calendar)
        prior_bars = [b for b in bars if b['ts']//1000000<day]
        prior_structure = draw(prior_bars,previous*1000000+150000,calendar=snap.calendar)
        daily['structural_reference'] = structural_reference(snap.daily_asof(code,previous), prior_bars,
                                                            prior_structure,previous*1000000+150000,snap.calendar)
        mapping = dict(previous_close=stock['pre_close_D'], daily=daily)
        mapping['sha256'] = canonical_sha(mapping)
        view = dict(cutoff=cutoff, minute_bars=bars, structure=draw(bars,cutoff,calendar=snap.calendar),
                    map=mapping, market=market_for(code), periods={'1':dict(status='MISSING',reason='一分钟未接入')})
        bound = dict(zones=zones, atr_ref=stock['atr14'], float_mv=None, day=day, rule=rule,
                     rule_ref=freeze['rule_ref'], available_at=datetime.strptime(str(day)+'092500','%Y%m%d%H%M%S').isoformat()+'+08:00')
        row = dict(code=code, rule_binding=bound)
        def history_reader(stock_code, current_day):
            return [(int(d), b['ts'], b['close'], b.get('volume',0)) for d in days if int(d)<current_day
                    for b in snap.minute_bars(int(d), stock_code) or []]
        state = start_states.get(code, {})
        for bar, facts in strategy_tape(row, view, history_reader):
            counts['bars'] += 1
            state, generated = step(state, bar, facts)
            for item in generated:
                eid = item['id']
                # This branch records signals only. It does not invent executable
                # fills from missing next bars or equate a notice with a holding.
                event = dict(item, event_id=eid, day=day, bar_close=item['price'],
                             zone_lower=stock['zone_lower'], zone_upper=stock['zone_upper'],
                             first_observed_at=str(item['at']), delivery_status='LOCAL_ONLY',
                             fill=dict(mode='SIGNAL_ONLY',status='NO_FILL',can_fill=False,fill_price=None,
                                       no_fill_reason='SIGNAL_ONLY_REPLAY_NO_EXECUTION'),
                             indicators={}, indicator_status='NOT_REQUIRED', facts=facts)
                existing = events.get(eid)
                if not existing:
                    events.put(event)
                else:
                    counts['duplicate_trigger_bars'] += 1
                inbox.send(dict(event_id=eid,kind=item['kind'],day=day,code=code,
                    rule_ref=freeze['rule_ref'], title=item['kind']+' '+code,
                    body=dict(facts=facts, event=item), delivery='LOCAL_ONLY',
                    address='LOCAL_SIMULATED_INBOX', sent_at=str(item['at'])))
                counts['touch_events'] += int(not existing)
                samples.append(dict(event_id=eid, code=code, kind=item['kind'], at=item['at']))
        end_states[code] = state
    run.write('structure', 'rounds.json', value=end_states)
    summary = dict(contract='STRUCTURE_MONITOR_V1',day=day,rule_ref=freeze['rule_ref'],
                   candidate_count=len(freeze['candidates']),counts=counts,samples=samples,
                   missing_minute=missing, inbox_counts=inbox.counts(),
                   resent=[], recovery=dict(terminal=len(events.events())),
                   snapshot=snap.snapshot_ref(), indicator_receipts=[],
                   note='与实跑共用strategy_tape和step；仅记录信号，无模拟成交。')
    run.write('out','monitor_%s%s.json'%(day,tag),value=summary)
    if not tag:
        run.journal(day,'MONITOR',dict(touches=counts['touch_events']))
    return summary
