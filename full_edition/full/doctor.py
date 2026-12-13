"""Read-only capability and coverage diagnostics for local and portable execution."""
from datetime import datetime

from full.market_data import get_provider
from rules_lab.settings import SETTINGS


def inspect(code='600519', day=None):
    provider=get_provider()
    receipt=provider.manifest()
    from full.strong_pool import ZONE
    date=int(day or datetime.now(ZONE).strftime('%Y%m%d'))
    rows=provider.daily_rows(code,600,date)
    days=provider.calendar_days()
    latest=rows[-1]['date'] if rows else None
    minutes=provider.minute_bars(code,latest) if latest else None
    checks=dict(daily=bool(rows),ma250=len(rows)>=250,calendar=bool(days),
                next_session=bool(latest and any(d>latest for d in days)),
                minutes=bool(minutes),universe=bool(provider.stock_stems()),
                raw_prices=receipt.get('price_basis') in ('RAW_TDX_VIPDOC','RAW'),
                volume_units=receipt.get('volume_unit') not in (None,'UNVERIFIED'),
                names=bool(provider.stock_names()))
    return dict(ok=checks['daily'] and checks['calendar'],provider=receipt,sample=dict(code=code,
        history_rows=len(rows),daily_through=latest,minute_count=len(minutes or [])),checks=checks,
        paths={k:str(getattr(SETTINGS,k)) for k in ('data_dir','state_dir','cache_dir','models_dir','config_dir')},
        limitations=['ok仅代表样本日线与日历可读；全市场与各周期覆盖需按任务范围核验。'])


def main():
    import argparse,json
    parser=argparse.ArgumentParser()
    parser.add_argument('--code',default='600519');parser.add_argument('--day',type=int)
    args=parser.parse_args()
    try:
        result=inspect(args.code,args.day)
    except (ValueError,OSError,KeyError,TypeError) as exc:
        result=dict(ok=False,error=str(exc))
    print(json.dumps(result,ensure_ascii=False,indent=2))
    return 0 if result['ok'] else 1


if __name__=='__main__':
    raise SystemExit(main())
