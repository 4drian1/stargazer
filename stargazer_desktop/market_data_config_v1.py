"""统一盘后数据目录配置。界面与所有读写端都从这里解析实际路径。

解析顺序：环境变量 STARGAZER_MARKET_DATA > data/market_data_root.txt > D:/stargazer/market_data。
目录布局（与通达信安装目录同构，读端 root() 指向 vipdoc）：
  <root>/vipdoc/{sh,sz,bj}/{lday,fzline}/   个股+指数 日K(.day) 与5分钟(.lc5)
  <root>/T0002/hq_cache/                    base.dbf gbbq shs.tnf szs.tnf bjs.tnf
  <root>/ths/kline_daily/{code}.json       同花顺板块日K（按板块代码，一年一文件）
  <root>/ths/kline_5m/{code}.json          同花顺板块5分钟（滚动窗口，含逐日索引）
  <root>/ths/constituents/{code}/{day}.json 盘后板块成分（与行情绑定同一身份）
  <root>/ths/catalog/                      同花顺官方概念目录快照
旧通达信板块历史等原始归档由迁移工具放入 <root>/archive/。
"""
import os
from pathlib import Path

DEFAULT = 'D:/stargazer/market_data'


def market_root():
    env = os.environ.get('STARGAZER_MARKET_DATA')
    if env:
        return Path(env)
    import paths
    override = Path(paths.data_file('data/market_data_root.txt', seed_from_bundle=False))
    if override.is_file() and override.read_text(encoding='utf-8').strip():
        return Path(override.read_text(encoding='utf-8').strip())
    return Path(DEFAULT)


def vipdoc_root():
    """读端（tdx_daily_source_v2 / index_minutes_v1）需要的 vipdoc 路径。"""
    return market_root() / 'vipdoc'


def hq_cache_root():
    return market_root() / 'T0002' / 'hq_cache'


def ths_root(kind):
    assert kind in ('kline_daily', 'kline_5m', 'constituents', 'catalog')
    return market_root() / 'ths' / kind


def configured():
    return vipdoc_root().is_dir()


def state_file():
    return market_root() / 'state' / 'update_state.json'
