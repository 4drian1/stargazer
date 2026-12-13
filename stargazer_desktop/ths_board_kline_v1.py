"""同花顺板块行情供应：日 K + 原生 5 分钟 OHLCV/成交额，主备路由 + 502/504 重试。

数据身份：以同花顺官方板块指数代码（bk_886069 / bk_881153 …）为唯一键，
与盘后成分（ths_board_identity 体系）绑定同一身份。
存储（market_data/ths/）：
  kline_daily/{code}.json   全年日 K（行: yyyymmdd,o,h,l,c,vol,amt）
  kline_5m/{code}.json      滚动会话窗口（默认 40 个交易日），days: {day: {bars, source}}
校验：返回数据日期、48 格交易时间网格、OHLC 与量额合法性；不通过不落盘。
"""
import hashlib
import json
import math
import re
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import market_data_config_v1 as cfg

UA = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)',
      'Referer': 'https://q.10jqka.com.cn/'}
ROUTES_5M_FULL = ['https://d.10jqka.com.cn/v4/line/bk_%s/31/last2400.js',
                  'https://d.10jqka.com.cn/v4/line/bk_%s/30/last.js',
                  'https://d.10jqka.com.cn/v6/line/bk_%s/31/last2400.js',
                  'https://d.10jqka.com.cn/v6/line/bk_%s/30/last.js',
                  'https://d.10jqka.com.cn/v4/line/bk_%s/31/last1200.js',
                  'https://d.10jqka.com.cn/v6/line/bk_%s/31/last1200.js']
ROUTES_5M_INCR = ['https://d.10jqka.com.cn/v4/line/bk_%s/30/last.js',
                  'https://d.10jqka.com.cn/v6/line/bk_%s/30/last.js']
ROUTES_DAILY = ['https://d.10jqka.com.cn/v6/line/bk_%s/01/%s.js',
                'https://d.10jqka.com.cn/v4/line/bk_%s/01/%s.js']
GRID_MINUTES = sorted(set([9 * 60 + m for m in range(35, 61, 5)] + [10 * 60 + m for m in range(0, 61, 5)]
                          + [11 * 60 + m for m in range(0, 31, 5)] + [13 * 60 + m for m in range(5, 61, 5)]
                          + [14 * 60 + m for m in range(0, 56, 5)] + [15 * 60]))
# 回调名形如 quotebridge_v4_line_bk_886033_31_last2400；板块名里可能带括号
# （如 共封装光学(CPO)），回调名部分不能用贪婪 \S+ 越过它。
WRAP = re.compile(r'^quotebridge_v\d+_line_bk_(\d+)_\d+_\w+\((.*)\)\s*;?\s*$', re.S)
# 关注板块（同花顺口径名称）。身份解析走 ths_board_catalog 官方目录（实时+已验证缓存），
# 不用手填代码；仅两个任务指定身份写死覆盖：房地产=881153、影视院线=881274。
WATCH_NAMES = ['储能', '半导体', '共封装光学(CPO)', '数据中心(AIDC)', '农业种植', '创新药',
               '油气开采及服务', '军工', '房地产', '通信服务', '通用设备', '存储芯片']
CODE_OVERRIDES = {'房地产': ('881153', 'industry'), '影视院线': ('881274', 'industry')}



class RouteExhausted(Exception):
    pass


class TargetSessionMissing(Exception):
    pass


def _fresh_routes(urls):
    now = datetime.now(ZoneInfo('Asia/Shanghai'))
    return [f'{url}?stargazer={now:%Y%m%d%H%M}' for url in dict.fromkeys(urls)]


def _get(url, timeout=15, tries=4):
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                body = resp.read()
            if not body.strip():
                raise ValueError('THS_EMPTY_BODY')
            return body
        except urllib.error.HTTPError as exc:
            last = exc
            if exc.code in (502, 504, 503, 429) and i + 1 < tries:
                time.sleep(2.0 * (i + 1))
                continue
            raise
        except (urllib.error.URLError, TimeoutError, ConnectionError, ValueError) as exc:
            last = exc
            if i + 1 < tries:
                time.sleep(2.0 * (i + 1))
                continue
            raise
    raise last


def _parse_line(raw, code):
    text = raw.decode('utf-8', 'replace').strip()
    m = WRAP.match(text)
    if not m:
        exc = ValueError('THS_JSONP_WRAP_MISMATCH')
        exc.snippet = text[:120]
        raise exc
    if m.group(1) != str(code):
        raise ValueError('THS_INDEX_CODE_MISMATCH')
    doc = json.loads(m.group(2))
    session = doc.get('bk_' + str(code))
    if isinstance(session, dict):
        clock = str(session.get('dt',''))
        if not re.fullmatch(r'\d{4}', clock) or not 1500 <= int(clock) <= 2359:
            raise ValueError('THS_DAILY_TODAY_NOT_CLOSED')
        try:
            row = [int(session['1'])] + [float(session[key]) for key in ('7','8','9','11','13','19')]
        except (KeyError, TypeError) as exc:
            raise ValueError('THS_DAILY_TODAY_FORMAT') from exc
        return doc, [row]
    data = doc.get('data') or ''
    rows = []
    for rec in data.split(';'):
        if not rec:
            continue
        f = rec.split(',')
        if len(f) < 7 or not f[0].isdigit():
            raise ValueError('THS_ROW_FORMAT')
        rows.append([int(f[0])] + [float(x) for x in f[1:7]])
    if not rows:
        raise ValueError('THS_EMPTY_DATA')
    return doc, rows


def _validate_daily(rows):
    prev = 0
    for r in rows:
        if r[0] <= prev or not (19900101 <= r[0] <= 21000101):
            return 'THS_DAILY_ORDER'
        if not (all(math.isfinite(v) for v in r[1:]) and
                0 < r[3] <= min(r[1],r[4]) <= max(r[1],r[4]) <= r[2] and min(r[5:]) >= 0):
            return 'THS_DAILY_VALUES'
        prev = r[0]
    return None


def _validate_5m(rows):
    days = {}
    for r in rows:
        day, minute = r[0] // 10000, ((r[0] % 10000) // 100) * 60 + r[0] % 100
        days.setdefault(day, []).append(minute)
        if not (all(math.isfinite(v) for v in r[1:]) and
                0 < r[3] <= min(r[1],r[4]) <= max(r[1],r[4]) <= r[2] and min(r[5:]) >= 0):
            return None, 'THS_5M_VALUES %d' % r[0]
    ordered = sorted(days)
    usable = []
    for pos, day in enumerate(ordered):
        minutes = sorted(days[day])
        boundary = pos == 0 or pos == len(ordered) - 1
        if minutes == GRID_MINUTES:
            usable.append(day)
        elif boundary:
            continue
        else:
            return None, 'THS_5M_GRID day=%d n=%d' % (day, len(minutes))
    if not usable:
        return None, 'THS_5M_NO_COMPLETE_DAY'
    return usable, None


def _matches_daily(daily, rows):
    bars = sorted(row for row in rows if row[0] // 10000 == daily[0])
    if not bars:
        return False
    rolled = (bars[0][1], max(row[2] for row in bars), min(row[3] for row in bars),
              bars[-1][4], math.fsum(row[5] for row in bars), math.fsum(row[6] for row in bars))
    return all(math.isclose(derived, value, rel_tol=1e-9, abs_tol=.001)
               for derived, value in zip(rolled, daily[1:]))


def _try_routes(urls, code, validator, label, target_day=None, *, expected_daily=None, prefer=None):
    errors = []
    source_days = []
    target_bars = 0
    daily_mismatch = False
    fallback = None
    for url in urls:
        try:
            raw = _get(url, timeout=8, tries=1) if target_day is not None else _get(url)
            doc, rows = _parse_line(raw, code)
            if target_day is not None and label == '5m':
                expected_times = {m//60*100+m%60 for m in GRID_MINUTES}
                timestamps = {r[0]%10000 for r in rows if r[0]//10000 == target_day}
                target_bars = max(target_bars, len(timestamps & expected_times))
            verdict = validator(rows)
            usable, err = verdict if isinstance(verdict, tuple) else (None, verdict)
            if err:
                errors.append('%s -> %s' % (url, err))
                continue
            if target_day is not None:
                available = usable if usable is not None else [row[0] for row in rows]
                if target_day not in available:
                    source_days.append(max(available))
                    continue
                if expected_daily is not None and not _matches_daily(expected_daily, rows):
                    daily_mismatch = True
                    continue
            result = (rows, usable, dict(route=url, sha256=hashlib.sha256(raw).hexdigest(),
                                         num=doc.get('num'), fetched_at=datetime.now().isoformat()))
            if prefer is None or prefer(rows):
                return result
            if fallback is None:
                fallback = result
        except (urllib.error.HTTPError, urllib.error.URLError, ValueError, TimeoutError,
                ConnectionError) as exc:
            snippet = ''
            if isinstance(exc, ValueError):
                snippet = ' body=' + str(getattr(exc, 'snippet', ''))[:80]
            errors.append('%s -> %s:%s%s' % (url, type(exc).__name__, str(exc)[:60], snippet))
    if fallback is not None:
        return fallback
    if daily_mismatch:
        raise TargetSessionMissing(f'{label} {code} {target_day} 分钟汇总与日K不一致')
    if 0 < target_bars < len(GRID_MINUTES):
        raise TargetSessionMissing(f'{code} {target_day} 来源最多返回 {target_bars}/{len(GRID_MINUTES)} 根五分钟K')
    if source_days:
        raise TargetSessionMissing(f'{label} {code} 缺完整 {target_day}，来源最近完整日 {max(source_days)}')
    raise RouteExhausted('%s %s 全部 %d 条路由失败: %s' % (label, code, len(urls), ' | '.join(errors)))


def resolve_index_code(web_id, name=None, kind='concept'):
    """概念/行业详情页 board-hq 标题里给出官方指数代码（如 储能<span>885921</span>）。
    名称相符才采信，防止抓错身份。"""
    from ths_board_catalog_v1 import GROUPS, decode
    url = 'https://q.10jqka.com.cn/%s/detail/code/%s/' % (GROUPS[kind], web_id)
    raw = _get(url)
    try:
        text = decode(raw)
    except UnicodeDecodeError:
        text = raw.decode('gb18030', 'replace')
    m = re.search(r'<h3>(.*?)<span>(88\d{4})</span></h3>', text, re.S)
    if not m:
        raise ValueError('THS_INDEX_CODE_NOT_FOUND')
    if name and name not in _strip(m.group(1)):
        raise ValueError('THS_INDEX_CODE_NAME_MISMATCH %s' % _strip(m.group(1)))
    return m.group(2)


def _strip(value):
    return re.sub('<[^>]+>', '', value).strip()


def update_daily(code, year=None, *, target_day=None, reference_minutes=None):
    year = year or datetime.now().year
    p = cfg.ths_root('kline_daily') / ('%s.json' % code)
    urls = [u % (code, year) for u in ROUTES_DAILY]
    if target_day is not None:
        recent = [u % (code, 'last365') for u in ROUTES_DAILY]
        short = [u % (code, 'last') for u in reversed(ROUTES_DAILY)]
        today = [u % (code, 'today') for u in ROUTES_DAILY]
        urls = _fresh_routes(recent + urls + today + short)
    prefer = None
    if reference_minutes:
        def prefer(rows):
            return _matches_daily(next(row for row in rows if row[0] == target_day), reference_minutes)
    rows, _usable, meta = _try_routes(urls, code, _validate_daily, 'daily', target_day, prefer=prefer)
    old = json.loads(p.read_bytes()).get('rows', []) if p.is_file() else []
    merged = {row[0]: row for row in old}
    merged.update({row[0]: row for row in rows if target_day is None or row[0] <= target_day})
    if target_day is None and old and max(r[0] for r in old) > rows[-1][0]:
        return dict(status='STALE_RESPONSE', code=code, last_day=max(r[0] for r in old), source_latest=rows[-1][0])
    doc = dict(code=str(code), kind='daily', year=year, rows=[merged[d] for d in sorted(merged)], source=meta)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix('.part')
    tmp.write_text(json.dumps(doc, ensure_ascii=False), encoding='utf-8')
    tmp.replace(p)
    return dict(status='OK', code=code, days=len(rows), last_day=rows[-1][0], route=meta['route'])


def _fetch_5m_best_effort(code):
    """逐条路由尝试，取会话数最多的成功结果；覆盖 ≥40 会话即提前停。
    d.10jqka 的边缘节点对 31/* 大窗口路径间歇性返回空回调/502，多路由轮换 +
    取最优能在此类故障窗口拿到可用数据（哪怕只是 3 会话增量）。"""
    errors, best = [], None
    year, stamp = datetime.now().year, datetime.now().strftime('%Y%m%d%H%M')
    historical = [f'https://d.10jqka.com.cn/{version}/line/bk_{code}/{period}/{year}.js?{stamp}'
                  for version, period in (('v4','30'),('v4','31'),('v6','31'))]
    for url in [*historical, *(u % code for u in ROUTES_5M_FULL + ROUTES_5M_INCR)]:
        try:
            raw = _get(url)
            doc, rows = _parse_line(raw, code)
            usable, err = _validate_5m(rows)
            if err:
                errors.append('%s -> %s' % (url, err))
                continue
            meta = dict(route=url, sha256=hashlib.sha256(raw).hexdigest(),
                        num=doc.get('num'), fetched_at=datetime.now().isoformat())
            if best is None or (usable[-1], len(usable)) > (best[1][-1], len(best[1])):
                best = (rows, usable, meta)
            if len(usable) >= 40:
                break
        except Exception as exc:
            errors.append('%s -> %s:%s' % (url, type(exc).__name__, str(exc)[:60]))
        time.sleep(1.2)
    if best is None:
        raise RouteExhausted('5m %s 全部路由失败: %s' % (code, ' | '.join(errors)))
    return best


def update_5m(code, keep_days=40, *, target_day=None, expected_daily=None):
    p = cfg.ths_root('kline_5m') / ('%s.json' % code)
    old_days = {}
    if p.is_file():
        try:
            old_days = json.loads(p.read_text(encoding='utf-8')).get('days', {})
        except Exception:
            old_days = {}
    if target_day is not None:
        small = [u % code for u in ROUTES_5M_INCR]
        small += [u.replace('/last.js','/last100.js') % code for u in ROUTES_5M_INCR]
        year = target_day // 10000
        wide = [f'https://d.10jqka.com.cn/v4/line/bk_{code}/30/{year}.js',
                f'https://d.10jqka.com.cn/v6/line/bk_{code}/30/{year}.js',
                f'https://d.10jqka.com.cn/v4/line/bk_{code}/30/last2400.js',
                f'https://d.10jqka.com.cn/v6/line/bk_{code}/31/{year}.js']
        wide += [u % code for u in ROUTES_5M_FULL if '/31/last2400.js' in u]
        urls = (small + wide) if len(old_days) >= keep_days else (wide + small)
        rows, usable, meta = _try_routes(_fresh_routes(urls), code, _validate_5m, '5m', target_day,
                                         expected_daily=expected_daily)
    elif len(old_days) >= keep_days:
        # 稳态：只碰增量小文件；失败再退到大窗口
        try:
            urls = [u % code for u in ROUTES_5M_INCR]
            rows, usable, meta = _try_routes(urls, code, _validate_5m, '5m')
        except RouteExhausted:
            rows, usable, meta = _fetch_5m_best_effort(code)
    else:
        rows, usable, meta = _fetch_5m_best_effort(code)
    days = {}
    for r in rows:
        days.setdefault(r[0] // 10000, []).append(r)
    p.parent.mkdir(parents=True, exist_ok=True)
    merged = dict(old_days)
    for d in usable:
        if d == target_day:
            merged[str(d)] = dict(bars=days[d])
        elif target_day is None or d < target_day:
            merged.setdefault(str(d), dict(bars=days[d]))
    keep = sorted(set(sorted(merged)[-keep_days:]) | set(old_days))
    doc = dict(code=str(code), kind='5m', days={d: merged[d] for d in keep},
               updated_at=datetime.now().isoformat(), source=meta)
    tmp = p.with_suffix('.part')
    tmp.write_text(json.dumps(doc, ensure_ascii=False), encoding='utf-8')
    tmp.replace(p)
    return dict(status='OK', code=code, sessions=len(keep), days=[int(d) for d in keep],
                new_days=sorted(map(int, set(merged) - old_days.keys())), route=meta['route'])


def _catalog_cache():
    p = cfg.ths_root('catalog') / 'watch_boards.json'
    doc = {}
    if p.is_file():
        try:
            doc = json.loads(p.read_text(encoding='utf-8'))
        except Exception:
            doc = {}
    return p, doc


def cached_board_items():
    return list(_catalog_cache()[1].get('items', {}).values())


def board_items(refresh=False, names=None):
    """关注板块清单（身份 = 同花顺指数代码），目录解析结果缓存到 market_data/ths/catalog。"""
    p, doc = _catalog_cache()
    items = doc.get('items', {})
    changed = False
    import ths_board_catalog_v1 as cat
    import ths_board_identity_v1 as identity
    index_catalog = cfg.ths_root('catalog') / 'index_codes.json'
    cached = json.loads(index_catalog.read_bytes()) if index_catalog.is_file() else {}
    aliases={'pcb':'PCB概念','cpo':'共封装光学(CPO)','存储':'存储芯片','煤炭':'煤炭概念'}
    names = list(dict.fromkeys(aliases.get(name.casefold(), name) for name in (WATCH_NAMES if names is None else names)))
    for name in names:
        if not refresh and items.get(name, {}).get('index_code'):
            continue
        if name in CODE_OVERRIDES:
            code, kind = CODE_OVERRIDES[name]
            items[name] = dict(name=name, index_code=code, web_id=code, kind=kind, source='task_override')
        else:
            from postclose_risk_runtime import directory
            registered = identity.resolve(name, directory()/'board_identities')
            hits = [registered] if registered else [dict(name=item['name'], type=item['kind'], web_id=web, index_code=item['index_code'])
                    for web, item in cached.items() if item.get('kind') in ('concept','industry')
                    and item.get('index_code') and item.get('name','').casefold() == name.casefold()]
            if not hits:
                hits, _notes = cat.search(name, {})
            exact = [h for h in hits if h['name'] == name]
            hit = exact[0] if exact else (hits[0] if len(hits) == 1 else None)
            if not hit:
                items[name] = dict(name=name, error='IDENTITY_UNRESOLVED')
            else:
                items[name] = dict(name=name, index_code=str(hit['index_code']),
                                   kind=hit['type'], web_id=str(hit['web_id']), source='ths_catalog')
        changed = True
    if changed or 'resolved_at' not in doc:
        p.parent.mkdir(parents=True, exist_ok=True)
        doc = dict(resolved_at=datetime.now().isoformat(), items=items)
        p.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding='utf-8')
    return [items[name] for name in names]


def _daily_state(code):
    path = cfg.ths_root('kline_daily') / (str(code)+'.json')
    return json.loads(path.read_bytes()).get('rows', []) if path.is_file() else []


def _minute_state(code):
    path = cfg.ths_root('kline_5m') / (str(code)+'.json')
    return json.loads(path.read_bytes()).get('days', {}) if path.is_file() else {}


def coverage(code, day):
    daily = _daily_state(code)
    minute = _minute_state(code)
    bars = (minute.get(str(day)) or {}).get('bars') or []
    good, error = _validate_5m(bars) if bars else ([], 'MISSING_DAY')
    daily_row = next((r for r in reversed(daily) if r[0]==day), None)
    minute_ready = not error and good==[day]
    aligned = _matches_daily(daily_row, bars) if daily_row is not None and minute_ready else None
    return dict(daily_latest=daily[-1][0] if daily else None, daily_ready=daily_row is not None,
                minutes_ready=minute_ready, minutes_latest=max(map(int,minute),default=None),
                m5_days=len(minute), aligned=aligned)


def update_code(code, day, keep_days=40):
    before = coverage(code, day)
    steps = {}
    def attempt(key, needed, update):
        try:
            steps[key] = update() if needed else dict(status='ALREADY_CURRENT')
        except TargetSessionMissing as exc:
            steps[key] = dict(status='WAITING_SOURCE', error=str(exc))
        except (OSError, ValueError, RouteExhausted) as exc:
            steps[key] = dict(status='FAILED', error=str(exc)[:200])
    def refresh_daily():
        bars = _minute_state(code)[str(day)]['bars'] if before['minutes_ready'] else None
        return update_daily(code, year=day//10000, target_day=day, reference_minutes=bars)
    attempt('daily', not before['daily_ready'] or before['aligned'] is False, refresh_daily)
    current = coverage(code, day)
    daily_row = next((r for r in reversed(_daily_state(code)) if r[0]==day), None)
    attempt('m5', not current['minutes_ready'] or current['aligned'] is False,
            lambda: update_5m(code, keep_days, target_day=day, expected_daily=daily_row))
    after = coverage(code, day)
    ready = after['aligned'] is True
    failure = any(value['status']=='FAILED' for value in steps.values())
    return dict(code=code, ok=ready, status='READY' if ready else 'FAILED' if failure else 'WAITING_SOURCE',
                **steps, **after)


def update_board(name, keep_days=40):
    item = next((v for v in board_items() if v['name'] == name), None)
    if not item or item.get('error'):
        return dict(name=name, ok=False, error=item.get('error') if item else 'NOT_IN_WATCHLIST')
    code = str(item['index_code'])
    out = dict(name=name, code=code)
    try:
        out['daily'] = update_daily(code)
    except RouteExhausted as exc:
        out['daily'] = dict(status='FAILED', error=str(exc)[:200])
    try:
        out['m5'] = update_5m(code, keep_days=keep_days)
    except RouteExhausted as exc:
        out['m5'] = dict(status='FAILED', error=str(exc)[:200])
    out['ok'] = out['daily'].get('status') == 'OK' and out['m5'].get('status') == 'OK'
    return out


def main():
    import sys
    names = sys.argv[1:] or list(WATCH_NAMES)
    results = [update_board(n) for n in names]
    ok = sum(1 for r in results if r['ok'])
    print(json.dumps(dict(ok='%d/%d' % (ok, len(results)), results=results),
                     ensure_ascii=False)[:2000])
    for r in results:
        if not r['ok']:
            print('FAIL', r['name'], json.dumps(r, ensure_ascii=False)[:300])


if __name__ == '__main__':
    main()
