"""Market source selection and symbol conversion shared by every application entry."""
import json
import re
from functools import lru_cache
from typing import Protocol

from rules_lab.settings import SETTINGS

INDEX_STEMS = dict(SSE='sh999999', SZSE='sz399001', CYB='sz399006', STAR50='sh000688')


def stem(code):
    value = str(code)
    if value in INDEX_STEMS:
        return INDEX_STEMS[value]
    if re.fullmatch(r'(sh|sz|bj)\d{6}', value):
        return value
    if re.fullmatch(r'\d{6}\.(SH|SZ|BJ)', value):
        return value[-2:].lower()+value[:6]
    if re.fullmatch(r'\d{6}', value):
        return ('sh' if value.startswith(('60','68')) else 'sz' if value.startswith(('00','30')) else 'bj')+value
    raise ValueError('INVALID_MARKET_SYMBOL')


def symbol(code):
    value = stem(code)
    return value[2:]+'.'+value[:2].upper()


class MarketDataProvider(Protocol):
    name: str
    def calendar_days(self) -> list[int]: ...
    def stock_stems(self) -> list[str]: ...
    def daily_rows(self, code, last_n, end_day) -> list[dict]: ...
    def minute_bars(self, code, day) -> list[dict] | None: ...
    def minute_history(self, code, cutoff) -> list[dict]: ...
    def float_shares(self, code) -> float | None: ...
    def stock_names(self) -> dict: ...
    def manifest(self) -> dict: ...


def config():
    file = SETTINGS.config_dir/'source_config.json'
    try:
        value = json.loads(file.read_bytes())
    except FileNotFoundError:
        value = {}
    import os
    if os.environ.get('STARGAZER_PROVIDER'):
        value['source'] = os.environ['STARGAZER_PROVIDER']
    if os.environ.get('STARGAZER_TDX_ROOT'):
        root = os.environ['STARGAZER_TDX_ROOT']
        from pathlib import Path
        value.setdefault('tdx_path',str(Path(root)/'vipdoc' if (Path(root)/'vipdoc').is_dir() else Path(root)))
    return value


_FACTORIES = {}


def register(name, factory):
    _FACTORIES[name] = factory
    _provider.cache_clear()


@lru_cache(maxsize=8)
def _provider(key):
    value = json.loads(key)
    name = value.get('source') or 'tdx'
    if name in _FACTORIES:
        return _FACTORIES[name](value)
    if name == 'tdx':
        from full.providers.tdx import TDXProvider
        return TDXProvider(value)
    if name == 'snapshot':
        from full.providers.snapshot import SnapshotProvider
        return SnapshotProvider(value)
    if name in ('stockdb','ths','eastmoney'):
        from full.providers.online import OnlineProvider
        return OnlineProvider(value)
    raise ValueError('PROVIDER_NOT_REGISTERED:'+name)


def get_provider(value=None):
    value=dict(config() if value is None else value)
    if value.get('source')=='snapshot':
        from pathlib import Path
        manifest=Path(value.get('snapshot_path') or SETTINGS.data_dir)/'snapshot_manifest.json'
        stat=manifest.stat()
        value['_manifest_signature']=[stat.st_mtime_ns,stat.st_size]
    return _provider(json.dumps(value, sort_keys=True))


def cache_scope(value=None):
    value=dict(config() if value is None else value)
    from rules_lab.paths import canonical_sha
    if value.get('source','tdx')=='tdx':
        from pathlib import Path
        root=Path(value['tdx_path']) if value.get('tdx_path') else get_provider(value).root()
        history=value.get('tdx_history_path')
        value=dict(source='tdx',root=str(root.expanduser().resolve()),
                   history_root=str(Path(history).expanduser().resolve()) if history else None)
    elif value.get('source')=='snapshot':
        value=dict(value,snapshot_fingerprint=get_provider(value).receipt['snapshot_fingerprint'])
    return canonical_sha(value)[:16]
