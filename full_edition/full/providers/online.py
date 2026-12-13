"""Existing optional adapters with explicit limitations at the provider boundary."""
from full.market_data import stem
from full.providers.source_adapters import get_source
from full.providers.tdx import TDXProvider


class OnlineProvider:
    def __init__(self, config):
        self.config=config
        self.name=config['source']
        if self.name=='stockdb':
            from urllib.parse import urlsplit
            address=urlsplit(config.get('stockdb_base','http://127.0.0.1:7899'))
            if address.scheme!='http' or address.hostname not in ('localhost','127.0.0.1','::1') or address.username or address.password or address.path not in ('','/') or address.query or address.fragment:
                raise ValueError('StockDB只允许本机只读HTTP数据源')
        self.reader=get_source(self.name,base=config.get('stockdb_base','http://127.0.0.1:7899'))

    def calendar_days(self):
        return TDXProvider({}).calendar_days()

    def stock_stems(self):
        return sorted(stem(code) for code in self.config.get('universe',[]))

    def daily_rows(self, code, last_n, end_day):
        value=stem(code)
        if value in ('sh999999','sz399001','sz399006','sh000688'):
            names=dict(sh999999='SSE',sz399001='SZSE',sz399006='CYB',sh000688='STAR50')
            rows=self.reader.index_daily(names[value]) or []
        else:
            rows=self.reader.daily_bars(value[2:],end=end_day,count=last_n) or []
        return [dict(r) for r in rows if r['date']<=end_day][-last_n:]

    def minute_bars(self, code, day):
        # Historical/current minute semantics require source-specific verification.
        return None

    def minute_history(self, code, cutoff):
        return []

    def float_shares(self, code):
        return None

    def stock_names(self):
        return {}

    def manifest(self):
        return dict(provider=self.name,price_basis='FORWARD_ADJUSTED' if self.name=='ths' else 'RAW',
            volume_unit='UNVERIFIED',amount_unit='UNVERIFIED',timezone='Asia/Shanghai',
            capabilities=dict(daily=True,minutes=False,calendar=True,universe=bool(self.config.get('universe')),live=False),
            limitations=['股票枚举需配置universe；量额、股本、历史属性与分钟语义待逐源验收。'])
