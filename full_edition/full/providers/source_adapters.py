# -*- coding: utf-8 -*-
"""多数据源适配层（盘后选股数据接入）

统一接口（每个数据源一个适配器）：
    daily_bars(code, end=None, count=250) -> list[dict]
    minute_bars(code, day) -> list[dict] | None     # 5 分钟 48 根/日
    index_daily(symbol) -> list[dict]               # 'SSE'/'SZSE'/'CYB'
    universe() -> list[str]                          # 可为 None（在线源不枚举）
    diagnostics() -> dict

行格式统一（不含除权语义处理，由各调用方按 RAW 纪律重算 pre_close）：
    {date:int(YYYYMMDD), open, high, low, close, volume:int, amount:float,
     pre_close:float|None, source:str}
分钟行：{ts:int(YYYYMMDDHHMM), day:int, open, high, low, close, volume, amount}

已适配：tdx（本地通达信）、stockdb、ths（同花顺）、eastmoney（东方财富）。
在线源全部带主备路由与网络异常回报，绝不伪造数据。
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import struct
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

UA = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)',
      'Referer': 'https://q.10jqka.com.cn/'}


# --------------------------------------------------------------------------- #
# 工具
# --------------------------------------------------------------------------- #
def _ok_row(r):
    try:
        return (r['open'] > 0 and r['high'] >= max(r['open'], r['close'])
                and r['low'] <= min(r['open'], r['close']) and r['low'] > 0)
    except Exception:
        return False


def _mk_opener():
    return urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _get_json(opener, url, timeout=15, tries=3):
    last = None
    for _ in range(tries):
        try:
            req = urllib.request.Request(url, headers=UA)
            with opener.open(req, timeout=timeout) as r:
                return json.loads(r.read().decode('utf-8', 'replace'))
        except Exception as ex:
            last = ex
            time.sleep(0.8)
    raise RuntimeError(f'HTTP_FAIL:{type(last).__name__}:{str(last)[:80]}')


class BaseSource:
    name = 'base'

    def daily_bars(self, code, end=None, count=250):
        raise NotImplementedError

    def minute_bars(self, code, day):
        raise NotImplementedError

    def index_daily(self, symbol):
        raise NotImplementedError

    def universe(self):
        return None

    def diagnostics(self):
        return dict(source=self.name, ok=False, error='NOT_IMPLEMENTED')


# --------------------------------------------------------------------------- #
# 通达信（本地 vipdoc，只读）
# --------------------------------------------------------------------------- #
class TdxSource(BaseSource):
    """本地通达信 vipdoc 只读。root 指向 vipdoc 目录（含 sh/sz/bj）。"""
    name = 'tdx'

    def __init__(self, root):
        self.root = Path(root)

    def _stem(self, code):
        for m in ('sh', 'sz', 'bj'):
            if (self.root / m / 'lday' / (m + code + '.day')).is_file():
                return m + code
        return None

    def daily_bars(self, code, end=None, count=250):
        stem = self._stem(code)
        if not stem:
            return None
        raw = (self.root / stem[:2] / 'lday' / (stem + '.day')).read_bytes()
        if len(raw) % 32:
            return None
        rows = []
        prev = None
        for d, o, h, l, c, a, v, _ in struct.iter_unpack('<IIIIIfII', raw):
            if end and d > end:
                continue
            r = dict(date=d, open=o / 100, high=h / 100, low=l / 100, close=c / 100,
                     volume=int(v), amount=float(a), pre_close=prev, source='tdx_raw')
            if _ok_row(r):
                rows.append(r)
            prev = c / 100
        return rows[-count:] if rows else None

    def minute_bars(self, code, day):
        stem = self._stem(code)
        if not stem:
            return None
        p = self.root / stem[:2] / 'fzline' / (stem + '.lc5')
        if not p.is_file():
            return None
        body = p.read_bytes()
        if len(body) % 32:
            return None
        out = []
        for packed, minute, o, h, l, c, amt, vol, _r in struct.iter_unpack('<HHfffffiI', body):
            dd = ((packed // 2048 + 2004) * 10000 + (packed % 2048 // 100) * 100 + (packed % 2048) % 100)
            if dd != day:
                continue
            out.append(dict(ts=dd * 1000000 + (minute // 60) * 10000 + (minute % 60) * 100,
                            day=dd, open=float(o), high=float(h), low=float(l), close=float(c),
                            volume=int(vol), amount=float(amt)))
        return sorted(out, key=lambda r: r['ts']) or None

    def index_daily(self, symbol):
        stems = {'SSE': 'sh999999', 'SZSE': 'sz399001', 'CYB': 'sz399006'}
        s = stems.get(symbol)
        if not s:
            return None
        p = self.root / s[:2] / 'lday' / (s + '.day')
        if not p.is_file():
            return None
        raw = p.read_bytes()
        rows = []
        prev = None
        for d, o, h, l, c, a, v, _ in struct.iter_unpack('<IIIIIfII', raw):
            r = dict(date=d, open=o / 100, high=h / 100, low=l / 100, close=c / 100,
                     volume=int(v), amount=float(a), pre_close=prev, source='tdx_index')
            if _ok_row(r):
                rows.append(r)
            prev = c / 100
        return rows[-250:] or None

    def diagnostics(self):
        n = sum(1 for m in ('sh', 'sz', 'bj')
                for _ in (self.root / m / 'lday').glob('*.day')) if self.root.is_dir() else 0
        return dict(source=self.name, ok=self.root.is_dir(), root=str(self.root),
                    daily_files=n)


# --------------------------------------------------------------------------- #
# StockDB（本机 HTTP）
# --------------------------------------------------------------------------- #
class StockdbSource(BaseSource):
    name = 'stockdb'

    def __init__(self, base='http://127.0.0.1:7899'):
        self.base = base
        self.op = _mk_opener()

    def _get(self, table, code, date='*'):
        t = urllib.parse.quote(f'{table}:{code}:{date}')
        import msgpack
        req = urllib.request.Request(f'{self.base}/?cmd=get&t={t}',
                                     headers={'Accept': 'application/json'})
        with self.op.open(req, timeout=120) as r:
            raw = r.read()
        try:
            return json.loads(raw.decode('utf-8', 'replace'))
        except Exception:
            return msgpack.unpackb(raw, raw=False, strict_map_key=False)

    def _recs(self, obj):
        if isinstance(obj, list):
            out = [x[1] for x in obj if isinstance(x, (list, tuple)) and len(x) >= 2 and isinstance(x[1], dict)]
            return out or ([x for x in obj if isinstance(x, dict)] if obj else [])
        return [obj] if isinstance(obj, dict) else []

    def daily_bars(self, code, end=None, count=250):
        recs = self._recs(self._get('日k', code))
        rows, prev = [], None
        for r in sorted(recs, key=lambda x: x['date']):
            if end and int(r['date']) > end:
                continue
            d = dict(date=int(r['date']), open=float(r['open']), high=float(r['high']),
                     low=float(r['low']), close=float(r['close']), volume=int(r.get('volume') or 0),
                     amount=float(r.get('amount') or 0), pre_close=prev, source='stockdb_daily')
            if _ok_row(d):
                rows.append(d)
            prev = float(r['close'])
        return rows[-count:] or None

    def minute_bars(self, code, day):
        """分钟k 为 1 分钟粒度（242 根/日）；聚合成 5 分钟桶，桶端=段末 HHMM。"""
        recs = sorted(self._recs(self._get('分钟k', code, f'{day}*')), key=lambda r: r['date'])
        if not recs:
            return None
        # 只保留标准 5 分钟交易槽（与 TDX lc5 一致：0935-1130 / 1305-1500）
        def _std_slot(hhmm):
            return (935 <= hhmm <= 1130) or (1305 <= hhmm <= 1500)
        buckets = {}
        for r in recs:
            hhmm = (int(r['date']) // 100) % 10000
            m = (hhmm // 100) * 60 + hhmm % 100
            end_min = ((m - 1) // 5 + 1) * 5            # 段末（按日分钟数，正确处理小时进位）
            end5 = (end_min // 60) * 100 + end_min % 60
            if not _std_slot(end5):
                continue
            b = buckets.setdefault(end5, dict(ts=day * 1000000 + end5 * 100, day=day,
                                              open=r['open'], high=r['high'], low=r['low'],
                                              close=r['close'], volume=0, amount=0.0))
            b['high'] = max(b['high'], r['high'])
            b['low'] = min(b['low'], r['low'])
            b['close'] = r['close']
            b['volume'] += int(r.get('volume') or 0)
            b['amount'] += float(r.get('amount') or 0)
        out = [b for k, b in sorted(buckets.items())]
        return out or None

    def index_daily(self, symbol):
        codes = {'SSE': '999999', 'SZSE': '399001', 'CYB': '399006'}
        c = codes.get(symbol)
        if not c:
            return None
        recs = self._recs(self._get('日k', c))
        rows, prev = [], None
        for r in sorted(recs, key=lambda x: x['date']):
            d = dict(date=int(r['date']), open=float(r['open']), high=float(r['high']),
                     low=float(r['low']), close=float(r['close']), volume=int(r.get('volume') or 0),
                     amount=float(r.get('amount') or 0), pre_close=prev, source='stockdb_index')
            if _ok_row(d):
                rows.append(d)
            prev = float(r['close'])
        return rows[-250:] or None

    def diagnostics(self):
        try:
            r = self.daily_bars('600519', count=5)
            return dict(source=self.name, ok=bool(r), base=self.base,
                        sample_n=len(r) if r else 0)
        except Exception as ex:
            return dict(source=self.name, ok=False, base=self.base,
                        error=f'{type(ex).__name__}:{str(ex)[:80]}')


# --------------------------------------------------------------------------- #
# 同花顺（在线，主备路由）
# --------------------------------------------------------------------------- #
class ThsSource(BaseSource):
    """同花顺 d.10jqka.com.cn K 线接口。hs_<code> 个股、zs_ 指数。"""
    name = 'ths'

    ROUTES_DAILY = ['https://d.10jqka.com.cn/v4/line/hs_%s/01/all.js',
                    'https://d.10jqka.com.cn/v6/line/hs_%s/01/all.js']
    ROUTES_5M = ['https://d.10jqka.com.cn/v4/line/hs_%s/30/last.js',
                 'https://d.10jqka.com.cn/v6/line/hs_%s/30/last.js',
                 'https://d.10jqka.com.cn/v4/line/hs_%s/31/last2400.js',
                 'https://d.10jqka.com.cn/v6/line/hs_%s/31/last2400.js']
    WRAP = re.compile(r'^quotebridge_v\d+_line_\w+_\d+_\w+\((.*)\)\s*;?\s*$', re.S)

    def __init__(self):
        self.op = _mk_opener()

    def _fetch(self, code, routes):
        errors = []
        for url in routes:
            u = url % code
            for attempt in range(2):
                try:
                    req = urllib.request.Request(u, headers=UA)
                    with self.op.open(req, timeout=12) as r:
                        raw = r.read().decode('utf-8', 'replace')
                    m = self.WRAP.match(raw.strip())
                    if not m:
                        errors.append(u + ' -> WRAP_UNMATCHED')
                        break
                    d = json.loads(m.group(1))
                    return d, dict(route=u, sha256=hashlib.sha256(raw.encode()).hexdigest())
                except Exception as ex:
                    if attempt == 1:
                        errors.append(f'{u} -> {type(ex).__name__}:{str(ex)[:60]}')
                    else:
                        time.sleep(0.5)
        return None, dict(errors=errors)

    @staticmethod
    def _decode_daily(d, source, day_filter=None):
        """THS 日线压缩格式（01/all.js，前复权）：
        dates=MMDD 列表（年随 MMDD 回卷递增）；price 扁平逗号串，每日 4 数
        [open, highDiff, lowDiff, closeDiff]（fen，priceFactor=100）；
        high=open+highDiff, low=open-lowDiff, close=open+closeDiff。
        前复权使早期价格可为负，负值行按校验丢弃（不得混入行情计算）。"""
        start = int(str(d.get('start') or '0') or 0)
        dates = str(d.get('dates') or '').split(',')
        nums = [float(x) for x in str(d.get('price') or '').split(',') if x != '']
        vols = str(d.get('volumn') or '').split(',')
        if not dates or len(nums) != len(dates) * 4:
            raise ValueError('THS_DAILY_LAYOUT')
        year = start // 10000 if start else 2000
        prev_mmdd = None
        rows, prev_close = [], None
        for i, mmdd in enumerate(dates):
            mm = int(mmdd)
            if prev_mmdd is not None and mm < prev_mmdd:
                year += 1
            prev_mmdd = mm
            ymd = year * 10000 + mm
            if day_filter and ymd > day_filter:
                continue
            o, hd, ld, cd = nums[i * 4:i * 4 + 4]
            vol = int(float(vols[i])) if i < len(vols) and vols[i] else 0
            r = dict(date=ymd, open=o / 100, high=(o + hd) / 100, low=(o - ld) / 100,
                     close=(o + cd) / 100, volume=vol, amount=0.0,
                     pre_close=prev_close, source=source)
            if _ok_row(r):
                rows.append(r)
            prev_close = r['close']
        return rows

    def daily_bars(self, code, end=None, count=250):
        d, meta = self._fetch(code, self.ROUTES_DAILY)
        if not d:
            raise RuntimeError('THS_ROUTES_EXHAUSTED:' + ';'.join(meta['errors'])[:200])
        rows = self._decode_daily(d, 'ths_daily', end)
        return rows[-count:] or None

    def minute_bars(self, code, day):
        d, meta = self._fetch(code, self.ROUTES_5M)
        if not d:
            raise RuntimeError('THS_5M_ROUTES_EXHAUSTED:' + ';'.join(meta['errors'])[:200])
        items = str(d.get('data') or '').split(';')
        out = []
        for it in items:
            parts = it.split(',')
            if len(parts) < 6:
                continue
            ts_str = parts[0]
            if not ts_str.isdigit() or len(ts_str) < 12:
                continue
            dd = int(ts_str[:8])
            if dd != day:
                continue
            hhmm = int(ts_str[8:12])
            out.append(dict(ts=day * 1000000 + hhmm * 100, day=day,
                            open=float(parts[1]), high=float(parts[2]), low=float(parts[3]),
                            close=float(parts[4]), volume=int(float(parts[5] or 0)),
                            amount=float(parts[6]) if len(parts) > 6 and parts[6] else 0.0))
        return sorted(out, key=lambda r: r['ts']) or None

    def index_daily(self, symbol):
        codes = {'SSE': '1A0001', 'SZSE': '2A01', 'CYB': '3A01'}
        c = codes.get(symbol)
        if not c:
            return None
        return self.daily_bars(c, count=250)

    def diagnostics(self):
        try:
            r = self.daily_bars('600519', count=5)
            return dict(source=self.name, ok=bool(r), sample_n=len(r) if r else 0)
        except Exception as ex:
            return dict(source=self.name, ok=False,
                        error=f'{type(ex).__name__}:{str(ex)[:120]}')


# --------------------------------------------------------------------------- #
# 东方财富（在线，push2his kline）
# --------------------------------------------------------------------------- #
class EastmoneySource(BaseSource):
    name = 'eastmoney'

    BASE = 'https://push2his.eastmoney.com/api/qt/stock/kline/get'
    F1 = 'f1,f2,f3,f4,f5,f6'
    F2 = 'f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61'

    def __init__(self):
        self.op = _mk_opener()

    def _secid(self, code):
        return ('1.' if code.startswith('6') else '0.') + code

    def _kline(self, secid, klt, beg='0', end='20500101', lmt=500):
        q = dict(secid=secid, fields1=self.F1, fields2=self.F2, klt=klt, fqt='0',
                 beg=beg, end=end, lmt=lmt)
        url = self.BASE + '?' + urllib.parse.urlencode(q)
        d = _get_json(self.op, url)
        data = (d or {}).get('data')
        if not data:
            raise RuntimeError('EASTMONEY_NO_DATA:' + secid)
        rows = []
        for line in data['klines']:
            p = line.split(',')
            # f51 日期(日K)或日期时间(5m), f52开 f53收 f54高 f55低 f56量 f57额
            rows.append((p[0], float(p[1]), float(p[3]), float(p[4]), float(p[2]),
                         int(float(p[5])), float(p[6])))
        return rows

    def daily_bars(self, code, end=None, count=250):
        rows = self._kline(self._secid(code), 101)
        out, prev = [], None
        for ds, o, h, l, c, vol, amt in rows:
            dd = int(ds.replace('-', '')[:8])
            if end and dd > end:
                continue
            r = dict(date=dd, open=o, high=h, low=l, close=c, volume=vol, amount=amt,
                     pre_close=prev, source='eastmoney_daily')
            if _ok_row(r):
                out.append(r)
            prev = c
        return out[-count:] or None

    def minute_bars(self, code, day):
        rows = self._kline(self._secid(code), 5, beg=str(day), end=str(day), lmt=500)
        out = []
        for ds, o, h, l, c, vol, amt in rows:
            dd = int(ds.replace('-', '').replace(':', '').replace(' ', '')[:8])
            if dd != day:
                continue
            hhmm = int(ds.replace('-', '').replace(':', '').replace(' ', '')[8:12])
            out.append(dict(ts=day * 1000000 + hhmm * 100, day=day, open=o, high=h, low=l,
                            close=c, volume=vol, amount=amt))
        return sorted(out, key=lambda r: r['ts']) or None

    def index_daily(self, symbol):
        secids = {'SSE': '1.000001', 'SZSE': '0.399001', 'CYB': '0.399006'}
        s = secids.get(symbol)
        if not s:
            return None
        rows = self._kline(s, 101)
        out, prev = [], None
        for ds, o, h, l, c, vol, amt in rows:
            dd = int(ds.replace('-', '')[:8])
            r = dict(date=dd, open=o, high=h, low=l, close=c, volume=vol, amount=amt,
                     pre_close=prev, source='eastmoney_index')
            if _ok_row(r):
                out.append(r)
            prev = c
        return out[-250:] or None

    def diagnostics(self):
        try:
            r = self.daily_bars('600519', count=5)
            return dict(source=self.name, ok=bool(r), sample_n=len(r) if r else 0)
        except Exception as ex:
            return dict(source=self.name, ok=False,
                        error=f'{type(ex).__name__}:{str(ex)[:120]}')


# --------------------------------------------------------------------------- #
# 注册表
# --------------------------------------------------------------------------- #
SOURCES = {
    'tdx': lambda **kw: TdxSource(kw.get('root') or os.environ.get('STARGAZER_TDX_ROOT', '')),
    'stockdb': lambda **kw: StockdbSource(kw.get('base') or 'http://127.0.0.1:7899'),
    'ths': lambda **kw: ThsSource(),
    'eastmoney': lambda **kw: EastmoneySource(),
}


def get_source(name, **cfg):
    if name not in SOURCES:
        raise ValueError('UNKNOWN_SOURCE:' + str(name))
    return SOURCES[name](**cfg)


def probe_all(**cfg):
    """全源诊断：返回每源的连接状态与样本数，不阻塞（单源失败不影响其它）。"""
    out = {}
    for name in SOURCES:
        try:
            s = get_source(name, **cfg)
            out[name] = s.diagnostics()
        except Exception as ex:
            out[name] = dict(source=name, ok=False,
                             error=f'{type(ex).__name__}:{str(ex)[:120]}')
    return out
