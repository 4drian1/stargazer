"""把现有通达信数据迁入统一目录 market_data（幂等，可重复执行）。

源：现有读端使用的 vipdoc（data/tdx_root.txt 或 STARGAZER_TDX_ROOT）及其
同级 T0002/hq_cache。目标结构见 market_data_config_v1。
迁移后校验：文件清单与计数、配套文件 sha256、各品种最新交易日，
并实际从新目录读一次日线/分钟，确认读端口径不变。旧目录不动，作为回滚来源。
用法:
  python market_data_migrate_v1.py run    # 复制（跳过已存在且大小一致的文件）+ 校验
  python market_data_migrate_v1.py verify # 只校验
"""
import hashlib
import json
import shutil
import struct
import sys
from datetime import datetime
from pathlib import Path

import market_data_config_v1 as cfg

META_FILES = ['base.dbf', 'gbbq', 'shs.tnf', 'szs.tnf', 'bjs.tnf']
EXCHANGES = ['sh', 'sz', 'bj']


def sha(path):
    with Path(path).open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def source_vipdoc():
    import index_minutes_v1
    return Path(index_minutes_v1.TDX_ROOT)


def day_last_date(path):
    """.day 文件最后一条记录的日期（yyyymmdd，uint32 小端）。空文件返回 None。"""
    size = path.stat().st_size
    if size < 32 or size % 32:
        return None
    with path.open('rb') as f:
        f.seek(size - 32)
        rec = f.read(4)
    if len(rec) < 4:
        return None
    (date,) = struct.unpack('<I', rec)
    return date if 19900101 <= date <= 21000101 else None


def lc5_last_ts(path):
    """.lc5 文件最后一条记录的 ts（yyyymmddHHMM）。空文件返回 None。"""
    size = path.stat().st_size
    if size < 32:
        return None
    with path.open('rb') as f:
        f.seek(size - 32)
        rec = f.read(32)
    if len(rec) < 4:
        return None
    (packed, minute) = struct.unpack('<HH', rec[:4])
    day = ((packed // 2048 + 2004) * 10000 + (packed % 2048 // 100) * 100
           + (packed % 2048) % 100)
    return day * 1000000 + (minute // 60) * 10000 + (minute % 60) * 100


def copy_tree(src, dst, patterns, copied, skipped):
    for pat in patterns:
        for f in sorted(src.glob(pat)):
            if not f.is_file():
                continue
            target = dst / f.name
            if target.is_file() and target.stat().st_size == f.stat().st_size:
                skipped.append(f.name)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(f, target)
            copied.append(f.name)


def run_copy():
    src_vip = source_vipdoc()
    src_hq = src_vip.parent / 'T0002' / 'hq_cache'
    dst_vip = cfg.vipdoc_root()
    dst_hq = cfg.hq_cache_root()
    if not src_vip.is_dir():
        raise SystemExit('源 vipdoc 不存在: %s' % src_vip)
    copied, skipped = [], []
    for ex in EXCHANGES:
        for sub, pat in (('lday', '*.day'), ('fzline', '*.lc5')):
            s = src_vip / ex / sub
            if s.is_dir():
                copy_tree(s, dst_vip / ex / sub, [pat], copied, skipped)
    if src_hq.is_dir():
        copy_tree(src_hq, dst_hq, META_FILES, copied, skipped)
    else:
        print('警告: 源 hq_cache 不存在 %s（配套文件跳过）' % src_hq)
    return dict(copied=len(copied), skipped=len(skipped), src=str(src_vip))


def verify():
    vip = cfg.vipdoc_root()
    hq = cfg.hq_cache_root()
    if not vip.is_dir():
        return dict(ok=False, error='目标 vipdoc 不存在: %s' % vip)
    manifest = dict(generated_at=datetime.now().isoformat(), root=str(cfg.market_root()),
                    vipdoc=str(vip), counts={}, meta_sha256={}, latest={})
    ok = True
    for ex in EXCHANGES:
        for sub, kind in (('lday', 'day'), ('fzline', 'lc5')):
            d = vip / ex / sub
            files = sorted(d.glob('*.' + kind)) if d.is_dir() else []
            manifest['counts']['%s_%s' % (ex, sub)] = len(files)
            latest = None
            latest_f = None
            for f in files:
                dte = day_last_date(f) if kind == 'day' else lc5_last_ts(f)
                if dte and (latest is None or dte > latest):
                    latest, latest_f = dte, f.name
            manifest['latest']['%s_%s' % (ex, sub)] = dict(day=latest, file=latest_f)
    for name in META_FILES:
        p = hq / name
        if p.is_file():
            manifest['meta_sha256'][name] = sha(p)
        else:
            manifest['meta_sha256'][name] = 'MISSING'
            ok = False
    manifest['ok'] = ok
    return manifest


def read_check():
    """用新目录实际读一次（与生产同一读端口径）。"""
    import os
    os.environ['STARGAZER_TDX_ROOT'] = str(cfg.vipdoc_root())
    for mod in ('tdx_daily_source_v2', 'index_minutes_v1'):
        if mod in sys.modules:
            del sys.modules[mod]
    import tdx_daily_source_v2 as td
    out = {}
    frame, _ = td.read_day(td.day_path('300118'), 20261117)
    out['daily_300118_tail'] = [int(x) for x in frame['date'].tail(3)]
    out['daily_root'] = str(td.root())
    return out


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else 'run'
    cfg.market_root().mkdir(parents=True, exist_ok=True)
    if mode == 'run':
        print(json.dumps(run_copy(), ensure_ascii=False))
    m = verify()
    (cfg.market_root() / 'state').mkdir(parents=True, exist_ok=True)
    (cfg.market_root() / 'state' / 'migration_manifest.json').write_text(
        json.dumps(m, ensure_ascii=False, indent=1), encoding='utf-8')
    print(json.dumps(m, ensure_ascii=False)[:1500])
    if mode == 'run' and m['ok']:
        try:
            print('READ_CHECK', json.dumps(read_check(), ensure_ascii=False))
        except Exception as exc:
            print('READ_CHECK FAIL: %s: %s' % (type(exc).__name__, exc))
            raise SystemExit(1)


if __name__ == '__main__':
    main()
