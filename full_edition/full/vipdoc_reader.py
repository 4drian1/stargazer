"""Compatibility API for existing callers; all reads use the configured provider."""
from full.market_data import get_provider, stem

def vipdoc_root():
    provider=get_provider()
    if not hasattr(provider,'root'):
        raise ValueError('PROVIDER_HAS_NO_VIPDOC_ROOT')
    return provider.root()

def calendar_days():
    return get_provider().calendar_days()

def stock_stems():
    return get_provider().stock_stems()

def daily_rows(code,last_n,end_day):
    return get_provider().daily_rows(stem(code),last_n,end_day)

def minute_bars(code,day):
    return get_provider().minute_bars(stem(code),day)

def float_shares(code):
    return get_provider().float_shares(stem(code))

def stock_names():
    return get_provider().stock_names()
