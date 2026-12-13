"""盘后数据一键更新编排器：缺口检查 → 分源拉取（暂存-校验-发布）→ 状态落盘。

重复点击幂等：已齐备的数据直接跳过，只补缺口；失败源保留上次有效数据并在
状态里写明原因。供应方尚未发布当天完整数据时标记「等待数据源更新」。
用法:
  python postclose_data_update_v1.py run [day]      # 全量编排（关注板块）
  python postclose_data_update_v1.py catalog [day]  # 额外跑同花顺官方概念目录批量
  python postclose_data_update_v1.py state          # 打印当前状态
"""
import json
import sys
import threading
import time
import traceback
from datetime import datetime, time as dtime
from pathlib import Path
from zoneinfo import ZoneInfo

import cross_process_lock_v1 as cpl
import market_data_config_v1 as cfg
import tdx_supply_v1
import ths_board_kline_v1 as ths

_running = threading.Lock()


def is_running():
    if _running.locked():
        return True
    lock = cfg.market_root() / 'state' / 'update.lock'
    if not lock.with_suffix('.lock.lock').is_file():
        return False
    try:
        with cpl.FileLock(lock,timeout=0):
            return False
    except TimeoutError:
        return True

def trading_days():
    import tdx_daily_source_v2 as td
    return td.calendar_days()


def target_day(explicit=None, now=None):
    if explicit:
        return int(explicit)
    now = now or datetime.now(ZoneInfo('Asia/Shanghai'))
    days = [d for d in trading_days() if d <= int(now.strftime('%Y%m%d'))]
    today = days[-1] if days else None
    if today == int(now.strftime('%Y%m%d')) and now.time() < dtime(15, 0):
        return days[-2] if len(days) > 1 else None
    return today


def _read(p):
    return json.loads(p.read_text(encoding='utf-8')) if p.is_file() else {}


def _write(p, doc):
    tdx_supply_v1.atomic_bytes(p, json.dumps(doc, ensure_ascii=False, indent=1).encode())


def state_path():
    return cfg.state_file()


def load_state():
    return _read(state_path())


def save_state(doc):
    _write(state_path(), doc)


# --------------------------------------------------------------------------- #
# 缺口检查（只读，不写）
# --------------------------------------------------------------------------- #
def gap_report(day):
    vip = cfg.vipdoc_root()
    rep = dict(target_day=day, market_root=str(cfg.market_root()), sources={})
    indices = tdx_supply_v1.daily_index_sessions(vip, day)
    last = indices['sh999999']['latest']
    rep['sources']['tdx_daily'] = dict(latest=last, gap=0 if all(i['has_target'] for i in indices.values()) else 1,
                                     indices=indices)
    minutes = (load_state().get('steps') or {}).get('tdx_minutes') or {}
    need = minutes.get('gap')
    missing_sessions = minutes.get('missing_sessions') or {}
    minute_indices = {stem: tdx_supply_v1.lc5_last_day(vip / stem[:2] / 'fzline' / (stem+'.lc5'))
                      for stem in tdx_supply_v1.INDICES}
    rep['sources']['tdx_minutes'] = dict(latest=min(minute_indices.values()) if all(minute_indices.values()) else None,
                                         gap_codes=len(need) if isinstance(need,dict) else None,
                                         sample=sorted(need or {})[:8], indices=minute_indices,
                                         target_gap_codes=(sum(str(day) in dates for dates in missing_sessions.values())
                                                           if 'missing_sessions' in minutes else None))
    boards = {}
    for item in ths.cached_board_items():
        if item.get('index_code'):
            code = str(item['index_code'])
            boards[item['name']] = dict(code=code, **ths.coverage(code,day))
    rep['sources']['ths_boards'] = boards
    return rep


# --------------------------------------------------------------------------- #
# 成分（同花顺官方页面，身份与行情同一指数代码）
# --------------------------------------------------------------------------- #
def update_constituents(day, names=None, items=None):
    import ths_board_identity_v1 as identity
    from ths_board_supply_v1 import Transport
    items = items if items is not None else [i for i in ths.board_items()
                                             if not names or i['name'] in names]
    store = cfg.market_root() / 'ths'
    out = {}
    observed_day = datetime.now(ZoneInfo('Asia/Shanghai')).strftime('%Y%m%d')
    for item in items:
        code = str(item['index_code'])
        full = dict(key='ths:' + code, name=item['name'], source='ths', type=item.get('kind', 'concept'),
                    index_code=code, web_id=str(item.get('web_id') or code), legacy_codes=[])
        try:
            members, provenance = identity.constituent_record(full, str(store))
            cutoff = int(observed_day)*1000000+150000
            fetched_at = int((provenance or {}).get('fetched_at') or 0)
            needs_close_refresh = int(observed_day) == day and fetched_at < cutoff
            if not members or (provenance or {}).get('day') != observed_day or needs_close_refresh:
                identity.fetch_constituents(full, Transport(), str(store), observed_day)
                members, provenance = identity.constituent_record(full, str(store))
            actual_day = (provenance or {}).get('day')
            state = 'OK' if members and actual_day == observed_day else 'WAITING_SOURCE'
            out[item['name']] = dict(status=state, members=len(members or []), provenance=actual_day)
        except Exception as exc:
            out[item['name']] = dict(status='FAILED', error='%s:%s' % (type(exc).__name__, str(exc)[:120]))
        time.sleep(0.2)
    ok = sum(1 for v in out.values() if v['status'] == 'OK')
    return dict(ok='%d/%d' % (ok, len(out)), boards=out)


# --------------------------------------------------------------------------- #
# 编排
# --------------------------------------------------------------------------- #
def run(day=None, with_constituents=True, boards=None, with_catalog=True):
    day = target_day(day)
    if not day:
        return dict(status='NO_TRADING_DAY')
    started = datetime.now().isoformat()
    if not _running.acquire(blocking=False):
        return dict(status='ALREADY_RUNNING', started_at=load_state().get('started_at'))
    try:
        lock = cfg.market_root() / 'state' / 'update.lock'
        lock.parent.mkdir(parents=True, exist_ok=True)
        with cpl.FileLock(lock, timeout=1):
            try:
                return _run_locked(day, started, with_constituents, boards, with_catalog)
            finally:
                state = load_state()
                if state.get('running'):
                    save_state(dict(state, running=False, status='INTERRUPTED'))
    except TimeoutError:
        return dict(status='ALREADY_RUNNING', started_at=load_state().get('started_at'))
    finally:
        _running.release()


def _run_locked(day, started, with_constituents, boards, with_catalog):
    save_state(dict(task='market_data_update', target_day=day, started_at=started, running=True))
    result = dict(target_day=day, started_at=started, steps={})
    try:
        result['steps']['tdx_daily'] = tdx_supply_v1.update_daily(day)
    except Exception as exc:
        result['steps']['tdx_daily'] = dict(status='FAILED', error='%s:%s' % (type(exc).__name__, str(exc)[:200]),
                                            traceback=traceback.format_exc()[-500:])
    indexes = {}
    try:
        indexes = tdx_supply_v1.daily_index_sessions(cfg.vipdoc_root(), day)
        minute_step = tdx_supply_v1.update_minutes(day)
        missing_daily = [k for k,v in indexes.items() if not v['has_target']]
        if missing_daily:
            minute_step['missing_daily_indices'] = missing_daily
        result['steps']['tdx_minutes'] = minute_step
    except Exception as exc:
        result['steps']['tdx_minutes'] = dict(status='FAILED', error='%s:%s' % (type(exc).__name__, str(exc)[:200]),
                                              traceback=traceback.format_exc()[-500:])
    try:
        result['steps']['tdx_metadata'] = tdx_supply_v1.update_metadata(day)
    except Exception as exc:
        result['steps']['tdx_metadata'] = dict(status='FAILED',error='%s:%s' % (type(exc).__name__, str(exc)[:200]))
    items = ths.board_items(names=boards)
    ths_res = {}
    for item in items:
        name, code = item['name'], item.get('index_code')
        try:
            ths_res[name] = ths.update_code(code,day) if code else dict(ok=False, status='IDENTITY_UNRESOLVED')
        except (OSError,ValueError) as exc:
            ths_res[name] = dict(ok=False,status='FAILED',error=f'{type(exc).__name__}:{str(exc)[:160]}')
    ok = sum(1 for r in ths_res.values() if r.get('ok'))
    result['steps']['ths_boards'] = dict(ok='%d/%d' % (ok, len(ths_res)), boards=ths_res)
    if with_constituents:
        try:
            result['steps']['ths_constituents'] = update_constituents(day, items=[i for i in items if i.get('index_code')])
        except Exception as exc:
            result['steps']['ths_constituents'] = dict(status='FAILED', error=str(exc)[:200])
    if with_catalog:
        result['steps']['ths_catalog'] = run_catalog(day)
    result['finished_at'] = datetime.now().isoformat()
    # 等待数据源更新判定：目标日未出现在供应数据里
    waiting = []
    dd = result['steps'].get('tdx_daily', {})
    if dd.get('status') == 'OK' and indexes and not all(i['has_target'] for i in indexes.values()):
        waiting.append('tdx_daily')
    for name, r in ths_res.items():
        if r.get('status') == 'WAITING_SOURCE':
            waiting.append('ths:%s' % name)
    if result['steps']['tdx_metadata']['status']=='WAITING_SOURCE':
        waiting.append('tdx_metadata')
    result['waiting_sources'] = waiting
    minutes = result['steps']['tdx_minutes']
    try:
        result['data_asof'] = tdx_supply_v1.latest_aligned_index_session(cfg.vipdoc_root(),day)
    except (OSError, ValueError) as exc:
        result['data_asof'] = None
        result['index_data_error'] = f'{type(exc).__name__}:{str(exc)[:160]}'
    incomplete = (dd.get('status') != 'OK' or minutes.get('status') != 'OK' or bool(minutes.get('gap'))
                  or result['steps']['tdx_metadata']['status']!='OK'
                  or any(not r.get('ok') for r in ths_res.values())
                  or (result['steps'].get('ths_catalog') or {}).get('failed_n',0)>0
                  or bool((result['steps'].get('ths_catalog') or {}).get('directory_errors'))
                  or (result['steps'].get('ths_constituents') or {}).get('status') == 'FAILED'
                  or (bool(indexes) and result['data_asof'] != day)
                  or any(r['status']!='OK' for r in (result['steps'].get('ths_constituents') or {}).get('boards',{}).values()))
    result['status'] = 'WAITING_SOURCE' if waiting else 'PARTIAL' if incomplete else 'FINISHED'
    result['running'] = False
    save_state(result)
    return result


def run_catalog(day=None, limit=None):
    """同花顺官方概念目录批量更新。以官网当前目录为准（旧归档里很多板块
    已无板块指数，详情页不给出 88 代码，归为 no_index 而不是失败）。
    指数代码从详情页标题解析（名称相符才采信），按日缓存。"""
    import ths_board_catalog_v1 as cat
    day = target_day(day)
    seen, concepts = set(), []
    directory_errors = {}
    for kind in ('concept', 'industry'):
        try:
            for k, web_id, name in sorted(cat._directory(kind)):
                if web_id not in seen:
                    seen.add(web_id)
                    concepts.append((web_id, name, k))
        except Exception as exc:
            directory_errors[kind] = str(exc)[:180]
    if limit:
        concepts = concepts[:limit]
    ok, fail, no_index = {}, {}, []
    streak = 0
    for i, (web_id, name, kind) in enumerate(concepts):
        try:
            code = resolve_index_code_cached(web_id, name, kind)
        except ValueError as exc:
            if 'NOT_FOUND' in str(exc) or 'MISMATCH' in str(exc):
                no_index.append(web_id)
                streak = 0
            else:
                fail[web_id] = str(exc)[:100]
                streak += 1
            time.sleep(2.5)
            continue
        try:
            update = ths.update_code(code,day)
            if not update['ok']:
                fail[web_id] = update
                continue
            ok[code] = dict(name=name, daily_last=update['daily_latest'], m5=update['m5_days'])
            streak = 0
        except Exception as exc:
            fail[web_id] = '%s:%s' % (type(exc).__name__, str(exc)[:100])
            streak += 1
            if streak >= 5:
                print('catalog 连续失败 %d，冷却 90s' % streak, flush=True)
                time.sleep(90)
                streak = 0
        if i % 25 == 0:
            print('catalog %d/%d ok=%d no_index=%d fail=%d' % (i + 1, len(concepts), len(ok), len(no_index), len(fail)), flush=True)
        if not update['daily'].get('status') == update['m5'].get('status') == 'ALREADY_CURRENT':
            time.sleep(2.5)
    rep = dict(target_day=day, total=len(concepts), ok_n=len(ok), no_index_n=len(no_index),
               failed_n=len(fail), no_index=no_index, ok_boards=ok, failures=fail,
               directory_errors=directory_errors,
               finished_at=datetime.now().isoformat())
    p = cfg.market_root() / 'state' / ('catalog_update_%s.json' % day)
    _write(p, rep)
    return rep


_RESOLVE_CACHE = None


def resolve_index_code_cached(web_id, name, kind='concept'):
    """web_id→指数代码解析结果按日缓存，重复点击不重复打详情页。"""
    global _RESOLVE_CACHE
    p = cfg.ths_root('catalog') / 'index_codes.json'
    doc = {}
    if p.is_file():
        try:
            doc = json.loads(p.read_text(encoding='utf-8'))
        except Exception:
            doc = {}
    day = datetime.now().strftime('%Y%m%d')
    ent = doc.get(web_id)
    if not (ent and ent.get('name') == name and ent.get('kind') == kind):
        code = ths.resolve_index_code(web_id, name, kind)
        ent = dict(day=day, name=name, kind=kind, index_code=code)
        doc[web_id] = ent
        _write(p,doc)
    return ent['index_code']


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else 'run'
    day = sys.argv[2] if len(sys.argv) > 2 else None
    if mode == 'run':
        print(json.dumps(run(day), ensure_ascii=False)[:3000])
    elif mode == 'catalog':
        print(json.dumps(run_catalog(day), ensure_ascii=False)[:2000])
    elif mode == 'state':
        print(json.dumps(load_state(), ensure_ascii=False)[:2000])
    elif mode == 'gaps':
        print(json.dumps(gap_report(target_day(day)), ensure_ascii=False)[:2000])


if __name__ == '__main__':
    main()
