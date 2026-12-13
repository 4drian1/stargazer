"""Original TDX parsing semantics behind the market provider boundary."""
from pathlib import Path
import struct
from rules_lab.settings import SETTINGS, legacy_dependencies
legacy_dependencies()
STOCK_PREFIXES = ('sh60','sh68','sz00','sz30','bj')


def same_volume(a,b):
    # Accept only equality or an exact float32 conversion of the other value.
    return a==b or struct.unpack('<f',struct.pack('<f',a))[0]==b or struct.unpack('<f',struct.pack('<f',b))[0]==a

class TDXProvider:
    name = 'tdx'

    def __init__(self, config):
        self.config = config

    def root(self):
        saved = self.config.get('tdx_path')
        if saved:
            return Path(saved).expanduser()
        import market_data_config_v1
        return market_data_config_v1.vipdoc_root()

    def history_root(self):
        saved=self.config.get('tdx_history_path')
        return Path(saved).expanduser() if saved else None

    def minute_history(self, code, cutoff):
        from full.market_data import stem
        value = stem(code)
        file = self.root()/value[:2]/'fzline'/(value+'.lc5')
        if not file.exists():
            return []
        stat = file.stat()
        return [dict(b) for b in _minutes(str(file),stat.st_mtime_ns,stat.st_size) if b['ts']<=cutoff]

    def manifest(self):
        calendar = self.calendar_days()
        from rules_lab.paths import canonical_sha
        roots=[self.root()]+([self.history_root()] if self.history_root() else [])
        files=[(root,p) for root in roots for venue in ('sh','sz','bj')
               for folder,pattern in [('lday','*.day'),('fzline','*.lc5')]
               if root==self.root() or folder=='lday' for p in sorted((root/venue/folder).glob(pattern))]
        revision=canonical_sha([(str(root),str(p.relative_to(root)),p.stat().st_size,p.stat().st_mtime_ns) for root,p in files])
        return dict(provider=self.name,price_basis='RAW_TDX_VIPDOC',volume_unit='TDX_RAW_VOLUME',
                    attribute_time_basis='CURRENT_FILE_METADATA_NOT_POINT_IN_TIME',
                    amount_unit='CNY',timezone='Asia/Shanghai',calendar_through=max(calendar,default=None),
                    history_root=str(self.history_root()) if self.history_root() else None,
                    universe=len(self.stock_stems()),capabilities=dict(daily=True,minutes=True,calendar=bool(calendar),
                    universe=True,live=False),root=str(self.root()),revision=revision)

    def calendar_days(self) -> list[int]:
        import importlib.util
        import json
        package = importlib.util.find_spec('akshare')
        if package and package.origin:
            file = Path(package.origin).parent/'file_fold/calendar.json'
            if file.is_file():
                return sorted(set(map(int,json.loads(file.read_bytes()))))
        installed = SETTINGS.desktop_dir.parent/'_dev_venv/Lib/site-packages/akshare/file_fold/calendar.json'
        if installed.is_file():
            return sorted(set(map(int,json.loads(installed.read_bytes()))))
        from rules_lab.paths import SNAPSHOT
        return sorted(set(map(int,json.loads((SNAPSHOT/'calendar.json').read_bytes())['days'])))


    def stock_stems(self) -> list[str]:
        """全市场股票代码（sh60/sh68/sz00/sz30/bj），不含指数/板块/基金。"""
        vip = self.root()
        out = []
        for ex in ('sh', 'sz', 'bj'):
            d = vip / ex / 'lday'
            if not d.is_file() and not d.is_dir():
                continue
            for f in sorted(d.glob('*.day')):
                stem = f.stem
                if any(stem.startswith(p) for p in STOCK_PREFIXES):
                    out.append(stem)
        return out


    def daily_rows(self, stem: str, last_n: int, end_day: int) -> list[dict]:
        rows=self._daily_rows(self.root(),stem,last_n,end_day)
        history=self.history_root()
        if history and history.resolve()!=self.root().resolve():
            older=self._daily_rows(history,stem,last_n,end_day)
            merged={row['date']:row for row in older}
            for row in rows:
                previous=merged.get(row['date'])
                if previous and (any(round(row[k],2)!=round(previous[k],2) for k in ('open','high','low','close'))
                                 or not same_volume(row['volume'],previous['volume'])
                                 or abs(row['amount']-previous['amount'])>.01):
                    raise ValueError(f'TDX_HISTORY_CONFLICT:{stem}:{row["date"]}；主目录与历史补充目录同日行情不一致，未混用')
                if previous and row['volume']!=previous['volume']:
                    row=dict(row,history_volume_precision='FLOAT32_ROUNDTRIP_PRIMARY_VALUE_RETAINED')
                merged[row['date']]=row
            rows=[merged[day] for day in sorted(merged)][-last_n:]
        return rows

    def _daily_rows(self, root, stem: str, last_n: int, end_day: int) -> list[dict]:
        """返回 end_day 往前 last_n 个交易日的日线行（含 end_day）。"""
        import tdx_daily_source_v2 as td
        from full.market_data import stem as normalize
        stem=normalize(stem)
        path = root / stem[:2] / 'lday' / (stem + '.day')
        if not path.is_file():
            return []
        try:
            frame, _meta = td.read_day(path, int(end_day))
        except ValueError as exc:
            from full.market_data import INDEX_STEMS
            if stem not in INDEX_STEMS.values() or str(exc)!='TDX_DAY_BAD_VALUES':
                raise
            from full.data_center import _iter_day
            from full.structure_facts import valid_bar
            records=[r for r in _iter_day(path) if r[0]<=end_day][-last_n:]
            dates=[r[0] for r in records]
            if dates!=sorted(set(dates)):
                raise ValueError('INDEX_DAILY_ORDER_OR_DUPLICATE')
            rows=[dict(date=d,open=o/100,high=h/100,low=l/100,close=c/100,volume=v,amount=a)
                  for d,o,h,l,c,a,v,_ in records]
            if any(not valid_bar(r) or not isinstance(r['amount'],(int,float)) or r['amount']<0 for r in rows):
                raise ValueError('INDEX_DAILY_INVALID_USED_WINDOW')
            return rows
        frame = frame.tail(last_n)
        rows = []
        for i, (_, r) in enumerate(frame.iterrows()):
            rows.append(dict(
                date=int(r['date']),
                open=float(r['open']),
                high=float(r['high']),
                low=float(r['low']),
                close=float(r['close']),
                volume=float(r['volume']),
                amount=float(r['amount']),
            ))
        return rows


    def minute_bars(self, stem: str, day: int) -> list[dict] | None:
        from full.market_data import stem as normalize
        stem=normalize(stem)
        from tdx_native_reader_v1 import parse_lc5
        f = self.root() / stem[:2] / 'fzline' / (stem + '.lc5')
        if not f.is_file():
            return None
        try:
            rows = parse_lc5(f.read_bytes())
        except Exception:
            return None
        out = []
        for r in rows:
            if r['day'] != int(day):
                continue
            out.append(dict(ts=int(r['ts']), open=r['open'], high=r['high'],
                            low=r['low'], close=r['close'],
                            volume=float(r['raw_volume']), amount=float(r['amount'])))
        return out or None


    def float_shares(self, stem: str) -> float | None:
        from full.market_data import stem as normalize
        stem=normalize(stem)
        import tdx_daily_source_v2 as td
        hq = self.root().parent / 'T0002' / 'hq_cache'
        try:
            recs = td.base_records(hq / 'base.dbf')
            v = recs.get(stem)
            return float(v['float_share']) if v else None
        except Exception:
            return None


    def stock_names(self) -> dict[str, str]:
        import tdx_daily_source_v2 as td
        hq = self.root().parent / 'T0002' / 'hq_cache'
        out = {}
        for m in ('shs.tnf', 'szs.tnf', 'bjs.tnf'):
            p = hq / m
            if p.is_file():
                try:
                    out.update(td.names_from_tnf(p))
                except Exception:
                    pass
        return out


from functools import lru_cache

@lru_cache(maxsize=40)
def _minutes(path, modified, size):
    from tdx_native_reader_v1 import parse_lc5
    return [dict(b, **{k:round(b[k],2) for k in ('open','high','low','close')},
                 volume=b['raw_volume'],complete=True) for b in parse_lc5(Path(path).read_bytes())]
