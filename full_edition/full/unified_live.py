"""Frozen board selection and rule-bound notifications for the desktop trial."""
from __future__ import annotations
from rules_lab.paths import path_ref, resolve_ref

from collections import Counter
from datetime import datetime
import math
import subprocess
import sys
import os
from pathlib import Path
from rules_lab.settings import SETTINGS

from full import strong_pool
from rules_lab import rules
from rules_lab.factors import apply_formula_factors, compute_selection_factors
from rules_lab.interpreter import evaluate
from rules_lab.paths import ROOT, SNAPSHOT, STATE, atomic_write_json, read_json, canonical_sha

RULE_ID = 'strong_sector_live'
LEGACY = {'lvp_golden', 'strong_pullback'}
ARCHIVED_TEST_REFS = {'my_rule@v1', 'my_rule@v2'}
ORIGIN = 'RULE_STRONG_SECTOR'
STORE = STATE / 'live_selection'


def is_archived_rule(ref):
    return ref in ARCHIVED_TEST_REFS or ref.split('@')[0] in LEGACY


def install_default():
    from full.webapp import _ACTIVE_RULE, _active_rule_ref, model_switch

    index = rules._read_index()
    if RULE_ID not in index['latest']:
        preset = rules.prepare(rules.get('lvp_golden'), version='v1')
        preset.update(rule_id=RULE_ID, title='强势回调 · 监控板块',
                      selection={'op': 'AND', 'children': [
                          {'field': 'history_days', 'op': '>=', 'value': 62}]},
                      trigger={'op': 'AND', 'children': [
                          {'field': 'quote_fresh', 'op': '==', 'value': 1},
                          {'field': 'decline_from_prev_close', 'op': '>=', 'value': .035},
                          {'field': 'price_in_zone', 'op': '==', 'value': 1}]},
                      notes='现行强势回调漏斗与黄金地图先执行，表单条件在其上追加筛选。')
        file = rules._write_draft(preset)
        index['drafts'][RULE_ID] = path_ref(file)
        rules._write_index(index)
        rules.publish(RULE_ID, version='v1', consume_draft=True)
    # Identical drafts still belong to the user; startup must not delete them.
    marker = STORE / 'initialized.json'
    if not marker.is_file():
        switch_path, switch = model_switch()
        atomic_write_json(switch_path, dict(switch, selection=False))
        atomic_write_json(marker, {'initialized': True})
    if is_archived_rule(_active_rule_ref()):
        atomic_write_json(_ACTIVE_RULE, {'ref': RULE_ID + '@' + rules.get(RULE_ID)['version']})


def install_structure_revision():
    """Version the new built-in contract without rewriting frozen bindings or drafts."""
    from full.webapp import _ACTIVE_RULE, _active_rule_ref

    current = rules.get(RULE_ID)
    if current.get('events', {}).get('structure_version') or current['version'] != 'v1':
        return
    preset = rules.prepare(current, version='v2', status='PUBLISHED')
    preset['events']['structure_version'] = 'STRUCTURE_20261130_V1'
    preset.update(trigger={'op':'AND', 'children':[
                      {'field':'quote_fresh', 'op':'==', 'value':1},
                      {'field':'price_in_zone', 'op':'==', 'value':1}]},
                  notes='日线资格；初次严格跌超3%；一买试探或F0后A/B先到一次；量比换手不设硬门槛。')
    preset['sha256'] = rules.content_sha(preset)
    path = rules._published() / (RULE_ID+'@v2.json')
    if path.exists():
        return
    atomic_write_json(path, preset)
    index = rules._read_index()
    index['latest'][RULE_ID] = 'v2'
    index.setdefault('versions', {}).setdefault(RULE_ID, []).append('v2')
    rules._write_index(index)
    if _active_rule_ref() == RULE_ID+'@v1':
        atomic_write_json(_ACTIVE_RULE, {'ref':RULE_ID+'@v2'})


def latest():
    path = STORE / 'latest.json'
    pointer = read_json(path) if path.is_file() else None
    if not pointer:
        return None
    draft = read_json(STORE / (pointer['id'] + '.json'))
    if strong_pool.content_hash(draft) != pointer['id']:
        raise ValueError('规则草案指纹不一致')
    return dict(draft, id=pointer['id'], rejected=bool(pointer.get('rejected')))


def install_gold_map_revision():
    """Version the corrected new-plan map without touching old plans or user drafts."""
    from full.webapp import _ACTIVE_RULE,_active_rule_ref
    from full.chart_price_map import VERSION as map_version
    current=rules.get(RULE_ID)
    if current['version']!='v2' or current.get('events',{}).get('golden_map_version'):
        return
    preset=rules.prepare(current,version='v3',status='PUBLISHED')
    preset['events']['golden_map_version']=map_version
    preset['notes']='日线资格、绿盘低吸与已确认结构；新计划只绑定未扩边的独立强共振带，旧计划保持原绑定。'
    preset['sha256']=rules.content_sha(preset)
    path=rules._published()/(RULE_ID+'@v3.json')
    if path.exists():
        return
    atomic_write_json(path,preset)
    index=rules._read_index();index['latest'][RULE_ID]='v3'
    index.setdefault('versions',{}).setdefault(RULE_ID,[]).append('v3')
    rules._write_index(index)
    if _active_rule_ref()==RULE_ID+'@v2':
        atomic_write_json(_ACTIVE_RULE,{'ref':RULE_ID+'@v3'})


def save(draft):
    ident = strong_pool.content_hash(draft)
    atomic_write_json(STORE / (ident + '.json'), draft)
    atomic_write_json(STORE / 'latest.json', {'id': ident})
    return ident


def readiness(draft, now=None):
    now = now or datetime.now(strong_pool.ZONE)
    if draft['rejected']:
        return '草案已拒绝'
    deadline = datetime.strptime(str(draft['day']) + '0930', '%Y%m%d%H%M').replace(tzinfo=strong_pool.ZONE)
    if now >= deadline:
        return '已过观察日 09:30 确认截止时间，请重新选股'
    if draft['boards'] != strong_pool.strong_watch():
        return '监控板块已变化，请重新选股'
    if not draft['in_plan']:
        return '本次没有可纳入交易计划的候选'
    return ''


def _tarot_scores(rows, p_day, work):
    work.mkdir(parents=True, exist_ok=True)
    request = work / 'tarot_input.json'
    output = work / 'tarot_scores.json'
    atomic_write_json(request, dict(observation_day=p_day, candidates=[
        dict(code=r['code'], zone_lower=r['zones'][0]['lower'] if r['zones'] else None,
             zone_upper=r['zones'][0]['upper'] if r['zones'] else None) for r in rows]))
    completed = subprocess.run(
        [sys.executable, '-B', '-m', 'full.tarot_shadow', '--freeze', str(request),
         '--snapshot', str(SNAPSHOT), '--out', str(output), '--candidate-only'],
        cwd=ROOT, capture_output=True, encoding='utf-8', errors='replace', timeout=300,
        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    if completed.returncode:
        lines = completed.stderr.strip().splitlines()
        raise ValueError('Tarot 评分失败：' + (lines[-1][:180] if lines else str(completed.returncode)))
    return {r['code']: r for r in read_json(output)['table']}


def partition(rows, score_table=None):
    """The frozen strong pool order is inherited when Tarot is off."""
    eligible = []
    for row in rows:
        if score_table is not None:
            model = score_table.get(row['code']) or {}
            score = model.get('tarot_score')
            admitted = model.get('arm') in ('正式入选(TOP10)', '已评分未进前十')
            valid = admitted and isinstance(score, (float, int)) and math.isfinite(score)
            row['tarot_score'] = score if valid else None
            row['tarot_reason'] = ('' if valid else model.get('reason') or 'Tarot 没有可用的正式评分')
            if not valid:
                continue
        if row['zones']:
            eligible.append(row)
    if score_table is not None:
        eligible.sort(key=lambda r: (-r['tarot_score'], r['code']))
    return [r['code'] for r in eligible[:10]]


def generate(sync_daily, now=None, *, score=_tarot_scores):
    from full.vipdoc_reader import calendar_days
    from full.webapp import _active_rule_ref, model_switch
    from rules_lab.snapshot import open_snapshot
    from strong_pool_display_v1 import nearby_observation_zones

    now = now or datetime.now(strong_pool.ZONE)
    p_day, day = strong_pool._day_pair(now, calendar_days())
    rule = rules.get(_active_rule_ref())
    rule_ref = rule['rule_id'] + '@' + rule['version']
    if rule['rule_id'] in LEGACY:
        raise ValueError('请先载入现行强势回调规则')
    with_model = bool(model_switch()[1].get('selection'))
    sync_daily(p_day)
    strong_pool.prepare(now)
    frozen = read_json(strong_pool.STORE / 'strong_pool.json')
    if (frozen['data_date'], frozen['observation_date']) != (p_day, day):
        raise ValueError('板块强势池与本次选股日期不一致')
    snap = open_snapshot(p_day, daily_only=True)
    rows = []
    decisions = Counter()
    structural_selection = None
    if rule.get('events', {}).get('structure_version'):
        from rules_lab.selection import run_selection
        from full.webapp import _scratch
        structural_selection = run_selection(snap, rule, p_day, _scratch('live_structure_selection'))
    for stock in frozen['rows']:
        history = snap.daily_asof(stock['code'], p_day)
        env = compute_selection_factors(history, rule['zone'])
        apply_formula_factors(env, rule)
        result = evaluate(rule['selection'], env)
        decisions[result.verdict] += 1
        if (structural_selection is not None and stock['code'] not in structural_selection['accepted']) or result.verdict != 'TRUE':
            continue
        zones = [dict(node=node, lower=lo, upper=hi)
                 for node, lo, hi in nearby_observation_zones(stock['positions'], stock['reference_close'])]
        if structural_selection is not None:
            zones = structural_selection['rows'][stock['code']]['zone']['zones']
        rows.append({k: stock[k] for k in ('code', 'name', 'boards', 'atr_ref', 'reference_close')}
                    | dict(zones=zones, float_mv=env.get('float_mv')))
    work = STORE / 'scoring' / str(p_day)
    scores = score(rows, p_day, work) if with_model and rows else ({} if with_model else None)
    leaders = partition(rows, scores)
    model_receipt={}
    if with_model and rows:
        output=work/'tarot_scores.json'
        if output.is_file():
            report=read_json(output)
            model_receipt=dict(model_sha256=(report.get('summary') or {}).get('model_sha256'),
                               scoring_sha=canonical_sha(report))
    draft = dict(p_day=p_day, day=day, created_at=now.isoformat(timespec='seconds'),
                 rules=rule, rule_ref=rule_ref, model_enabled=with_model, boards=frozen['boards'],
                 constituents=frozen['constituents'], universe=decisions.total(), decisions=dict(decisions),
                 snapshot=frozen['snapshot_fingerprint'], rows=rows, in_plan=leaders,model_receipt=model_receipt)
    save(draft)
    return latest()


def binding(draft, row, *, zone=None):
    return dict(rule_ref=draft['rule_ref'], rule=draft['rules'], zones=zone or row['zones'],
                atr_ref=row['atr_ref'], p_day=draft['p_day'], day=draft['day'],
                float_mv=row.get('float_mv'), boards=row['boards'],
                available_at=draft['created_at'],
                **({'structure_version': 'STRUCTURE_20261130_V1'}
                   if draft['rules'].get('events', {}).get('structure_version') else {}))


def describe_rule(rule):
    from full.webapp import FIELD_UI

    def describe(node):
        if 'children' in node:
            parts = [describe(c) for c in node['children']]
            return ('非 ' + parts[0] if node['op'] == 'NOT' else
                    '（' + (' 且 ' if node['op'] == 'AND' else ' 或 ').join(parts) + '）')
        meta = FIELD_UI.get(node['field']) or {}
        value = node['value']
        power = meta.get('display_power') or 0
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            value = format(value / 10**power, '.10g')
        return f"{meta.get('label', node['field'])} {node['op']} {value}{meta.get('unit', '')}"

    return describe(rule['trigger'])


def plan_rows(draft):
    lookup = {r['code']: r for r in draft['rows']}
    for code in draft['in_plan']:
        row = lookup[code]
        if code in draft.get('manual_codes',[]) and not row['zones']:
            yield dict(code=code,name=row['name'],source='USER_MANUAL_REVIEW',selection_qualified=False,
                       buy_zone=None,observe_only=True,entry_rule=dict(condition='仅观察，不执行；缺少合格强共振观察区'),
                       invalidations=[],evidence_refs=[draft['rule_ref'],draft['snapshot']],valid_until=str(draft['day'])+'150000')
            continue
        band = row['zones'][0]
        edit = (draft.get('edits') or {}).get(code, {})
        manual=code in draft.get('manual_codes',[])
        yield dict(code=code, name=row['name'], source='USER_MANUAL_REVIEW' if manual else ORIGIN, selection_qualified=not manual,
                   buy_zone=[band['lower'], band['upper']], observe_only=False,
                   entry_rule=dict(condition=describe_rule(draft['rules'])),
                   invalidations=[edit.get('abandon') or '黄金观察区外等待重新到位'],
                   user_requests=[edit[k] for k in ('add', 'stop') if edit.get(k)],
                   valid_until=str(draft['day']) + '150000',
                   evidence_refs=[draft['rule_ref'], draft['snapshot']],
                   rule_binding=binding(draft, row))


def public(draft):
    return {k: draft[k] for k in ('id', 'p_day', 'day', 'created_at', 'rule_ref', 'model_enabled',
                                  'boards', 'constituents', 'universe', 'decisions', 'in_plan')} | {
        'rule_title': draft['rules']['title'], 'remaining': [r for r in draft['rows'] if r['code'] not in draft['in_plan']]}


def live_targets(day):
    desktop=SETTINGS.desktop_dir
    data = Path(os.environ.get('STARGAZER_DATA_ROOT') or (desktop if desktop.name=='dist' else desktop/'dist')/'data')
    formal = strong_pool._read(data / 'trade_plan.json')
    watched = strong_pool._read(data / 'watchlist.json')
    targets = {}
    for source, items in [('观察名单', watched.get('watch', [])), ('交易计划', formal.get('stocks', []))]:
        for row in items:
            bound = row.get('rule_binding')
            if not bound or day < bound['day'] or (source == '交易计划' and day != bound['day']):
                continue
            if rules.content_sha(bound['rule']) != bound['rule'].get('sha256'):
                continue
            targets[row['code']] = dict(row, alert_source=source)
    return targets


def _minute_fields(node):
    if 'children' in node:
        return set().union(*(_minute_fields(child) for child in node['children']))
    return {node['field']}


_QUOTE_ONLY = {'quote_fresh', 'in_session', 'decline_from_prev_close', 'price_in_zone',
               'zone_distance_atr', 'dist_to_zone_upper_pct', 'dist_to_zone_lower_pct'}


def _history_bars(code, day):
    from full.vipdoc_reader import calendar_days
    from full.market_data import get_provider
    from tdx_native_reader_v1 import validate_day

    days = [d for d in calendar_days() if d < day][-10:]
    by_day = {d: [] for d in days}
    for bar in get_provider().minute_history(code,day*1000000):
        d=bar['ts']//1000000
        if d in by_day:
            by_day[d].append(dict(bar,day=d,raw_volume=bar.get('raw_volume',bar.get('volume'))))
    return [(d, b['ts'], b['close'], b['raw_volume']) for d in days
            if validate_day(by_day[d], d)['eligible'] for b in by_day[d]]


def _current_bars(code, end, previous_close):
    from full.vipdoc_reader import calendar_days, minute_bars
    from tdx_native_reader_v1 import grid_5min

    day = end // 1000000
    expected = [t for t in grid_5min(day) if t <= end]
    if not expected:
        return []
    venue = 'sh' if code.startswith(('60', '68')) else 'sz' if code.startswith(('00', '30')) else 'bj'
    local = [b for b in minute_bars(venue + code, day) or [] if b['ts'] <= end]
    if [b['ts'] for b in local] == expected:
        return local
    from full.market_data import get_provider
    if get_provider().name!='tdx':
        raise ValueError('所选数据源尚无覆盖当前截止的完整5分钟行情')
    from full.strong_touch import _live_five
    from public_stock_minutes_v1 import fetch, parse

    previous = max(d for d in calendar_days() if d < day)
    raw, _ = fetch(code)
    minutes = parse(raw, code, previous, end, previous_close)
    complete = _live_five(minutes, {}, day, end)
    bars, consumed = [], 0
    for bar in complete:
        end = bar['nominal_end']
        start = consumed
        while consumed < len(minutes) and minutes[consumed]['date'] <= end:
            consumed += 1
        if not bar['complete']:
            continue
        bars.append(dict(ts=end, open=bar['open'], close=bar['close'], high=bar['high'], low=bar['low'],
                         complete=True, volume=bar['volume'], amount=sum(m['amount'] for m in minutes[start:consumed])))
    return bars


def _factors_for_quote(row, quote, zone, bars, histories):
    from rules_lab.factors import compute_trigger_factors

    frozen = row['rule_binding']
    price, prev, ts = quote['price'], quote['prev'], int(quote['time'])
    lower, upper = zone['lower'], zone['upper']
    env = {}
    if bars:
        last = bars[-1]
        env = compute_trigger_factors(last, dict(
            day=ts // 1000000, asof_ts=ts, max_age_seconds=360, pre_close=prev,
            zone_lower=lower, zone_upper=upper, atr14=frozen['atr_ref'], tolerance_atr=0,
            bar_count=len(bars), today_bars=[(b['ts'], b['close'], b['volume']) for b in bars],
            completed_volumes=[b['volume'] for b in bars], hist_minutes=histories,
            cum_amount_so_far=sum(b['amount'] for b in bars), float_mv=frozen['float_mv']))
    env.update(quote_fresh=1, in_session=1, price_in_zone=1,
               decline_from_prev_close=round(1-price/prev, 12), zone_distance_atr=0,
               dist_to_zone_upper_pct=100*(price/upper-1), dist_to_zone_lower_pct=100*(price/lower-1))
    apply_formula_factors(env, frozen['rule'])
    return env


def evaluate_quote(row, quote, now, *, minute_reader=_current_bars):
    """A quote must be in a frozen band at the time the rule matches."""
    from tdx_native_reader_v1 import grid_5min
    from rules_lab.factors import ts_to_seconds

    b = row['rule_binding']
    if datetime.strptime(b['available_at'], '%Y-%m-%dT%H:%M:%S%z') > now:
        return 'NOT_ACTIVE', None
    ts = int(quote['time'])
    day = ts // 1000000
    if ts < int(now.strftime('%Y%m%d'))*1000000 + 93000:
        return 'NOT_ACTIVE', None
    zone = next((z for z in b['zones'] if z['lower'] <= quote['price'] <= z['upper']), None)
    if zone is None:
        return 'OUTSIDE_ZONE', None
    rule = b['rule']
    fields = _minute_fields(rule['trigger'])
    bars, histories = [], []
    if fields - _QUOTE_ONLY:
        completed = [t for t in grid_5min(day) if t <= ts]
        if completed and ts_to_seconds(ts) - ts_to_seconds(completed[-1]) <= 360:
            try:
                bars = minute_reader(row['code'], completed[-1], quote['prev'])
                if [v['ts'] for v in bars] != completed:
                    bars = []
                if bars and any(f.startswith(('m5_', 'm15_', 'm30_')) or f == 'same_time_vol_ratio'
                                for f in fields):
                    histories = _history_bars(row['code'], day)
            except (OSError, ValueError, TypeError, KeyError):
                bars, histories = [], []
    facts = _factors_for_quote(row, quote, zone, bars, histories)
    verdict = evaluate(rule['trigger'], facts).verdict
    if verdict != 'TRUE':
        return ('CONDITIONS_UNVERIFIED' if verdict == 'UNKNOWN' else 'CONDITIONS_NOT_MET'), None
    following = next((z for z in b['zones'] if z['upper'] < zone['lower']), None)
    return 'MATCHED', dict(code=row['code'], name=row.get('name') or quote.get('name') or row['code'],
                  at=str(ts), observed_at=now.isoformat(timespec='seconds'), price=quote['price'],
                  quote=quote, lower=zone['lower'], upper=zone['upper'], next_band=following,
                  priority='P1', boards=b['boards'], kind='STRONG_ZONE_TOUCH',
                  source=row['alert_source'], rule_ref=b['rule_ref'],
                  binding_sha=strong_pool.content_hash(b), delivery='PENDING',
                  indicator_status='PENDING', attempts=0,
                  condition=describe_rule(rule), trigger_values={k: facts.get(k) for k in sorted(fields)})
