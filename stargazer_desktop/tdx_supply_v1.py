"""通达信盘后供应：日 K 走官方 zip，5 分钟走 eltdx(TDX 7709)。暂存-校验-发布。

- 日线: HEAD https://data.tdx.com.cn/vipdoc/hsjday.zip，Last-Modified 变化才重下；
  仅发布"最后记录日期 > 本地"且通过二进制校验的 .day，原子替换，留 .bak 回滚。
- 分钟: 只对"日线已有目标交易日、但 .lc5 缺该日"的代码拉取（停牌自然跳过）；
  校验 48 格时间网格 + OHLC/量额合法后按 TDX 原生二进制追加发布。
- 全部写入 market_data（见 market_data_config_v1），失败保留上次有效数据。
"""
import json
import email.utils
import io
import math
import os
import shutil
import struct
import sys
import time
import urllib.request
import zipfile
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import market_data_config_v1 as cfg

ZIP_URL = 'https://data.tdx.com.cn/vipdoc/hsjday.zip'
_VENDORED = Path(__file__).resolve().parent / 'vendor'
ELTDX_DEPS = _VENDORED if (_VENDORED / 'eltdx').is_dir() else \
    Path(__file__).resolve().parent.parent / 'tmp' / 'tdx_postclose_probe' / 'eltdx_probe_deps'
GRID_MINUTES = sorted(set([9 * 60 + m for m in range(35, 61, 5)] + [10 * 60 + m for m in range(0, 61, 5)]
                          + [11 * 60 + m for m in range(0, 31, 5)] + [13 * 60 + m for m in range(5, 61, 5)]
                          + [14 * 60 + m for m in range(0, 56, 5)] + [15 * 60]))
INDICES = {'sh999999': 'sh000001', 'sz399001': 'sz399001', 'sz399006': 'sz399006'}
MEMBER = __import__('re').compile(r'^(sh|sz|bj)/lday/([a-z0-9]+\.day)$', __import__('re').I)
# 分钟更新宇宙：个股 + 三个监控指数；TDX 板块指数(sh88*)本地口径与 hq 服务器不同，
# 板块行情统一走同花顺供应，这里排除。
MINUTE_STEM = __import__('re').compile(r'^(sh(60|68)\d{4}|sz(00|30)\d{4}|bj\d{6}|sh999999|sz399001|sz399006)$')


def _state():
    p = cfg.state_file()
    return json.loads(p.read_text(encoding='utf-8')) if p.is_file() else {}


def _save_state(doc):
    p = cfg.state_file()
    atomic_bytes(p, json.dumps(doc, ensure_ascii=False, indent=1).encode())


def _day_last_date_bytes(body):
    if len(body) % 32 or len(body) < 32:
        return None
    (date,) = struct.unpack('<I', body[-32:-28])
    return date if 19900101 <= date <= 21000101 else None


def atomic_bytes(path, body):
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_suffix(path.suffix + '.part')
    try:
        part.write_bytes(body)
        os.replace(part, path)
    finally:
        part.unlink(missing_ok=True)


def daily_index_sessions(vip, day):
    result = {}
    for stem in INDICES:
        path = vip / stem[:2] / 'lday' / (stem + '.day')
        days = _day_records(path.read_bytes()) if path.is_file() else {}
        result[stem] = {'latest': max(days, default=None), 'has_target': day in days}
    return result


def _day_records(body):
    if not body or len(body) % 32:
        raise ValueError('INVALID_DAY_FILE_SIZE')
    result = {}
    previous = 0
    for offset in range(0, len(body), 32):
        day = struct.unpack_from('<I', body, offset)[0]
        if not 19900101 <= day <= 21000101 or day <= previous:
            raise ValueError('INVALID_DAY_FILE_ORDER')
        result[day] = body[offset:offset + 32]
        previous = day
    return result


def _lc5_records(body):
    out = []
    for packed, minute, o, h, l, c, amount, volume, _r in struct.iter_unpack('<HHfffffiI', body):
        day = ((packed // 2048 + 2004) * 10000 + (packed % 2048 // 100) * 100 + (packed % 2048) % 100)
        out.append((day, minute, o, h, l, c, amount, volume))
    return out


def lc5_last_day(path):
    if not path.is_file() or path.stat().st_size < 32:
        return None
    with path.open('rb') as f:
        f.seek(-32, 2)
        rec = f.read(32)
    packed, _m = struct.unpack('<HH', rec[:4])
    return ((packed // 2048 + 2004) * 10000 + (packed % 2048 // 100) * 100 + (packed % 2048) % 100)


def latest_aligned_index_session(vip, through):
    """Find the newest recently available day with daily and complete index bars."""
    common = None
    for stem in INDICES:
        daily = vip / stem[:2] / 'lday' / (stem + '.day')
        minute = vip / stem[:2] / 'fzline' / (stem + '.lc5')
        if not daily.is_file() or not minute.is_file():
            return None
        days = _day_records(daily.read_bytes())
        with minute.open('rb') as file:
            size = file.seek(0, 2)
            if size % 32:
                raise ValueError('INVALID_LC5_FILE_SIZE')
            file.seek(max(0, size - 32 * len(GRID_MINUTES) * 12))
            rows = _lc5_records(file.read())
        sessions = {}
        for day, *bar in rows:
            sessions.setdefault(day, []).append(bar)
        complete = {day for day, bars in sessions.items()
                    if day <= through and day in days and validate_day_bars(day,bars) is None}
        common = complete if common is None else common & complete
        if not common:
            return None
    return max(common)


# --------------------------------------------------------------------------- #
# 日线（zip）
# --------------------------------------------------------------------------- #
def daily_zip_head(url):
    req = urllib.request.Request(url, method='HEAD', headers={'Cache-Control': 'no-cache'})
    with urllib.request.urlopen(req, timeout=20) as resp:
        return resp.headers.get('Last-Modified'), int(resp.headers.get('Content-Length') or 0)


def ensure_daily_zip(staging):
    staging.mkdir(parents=True, exist_ok=True)
    cache = staging / 'hsjday.zip'
    meta_p = staging / 'hsjday.zip.meta.json'
    meta = json.loads(meta_p.read_text(encoding='utf-8')) if meta_p.is_file() else {}
    now = datetime.now(ZoneInfo('Asia/Shanghai'))
    url = f'{ZIP_URL}?stargazer={now:%Y%m%d%H%M}'
    last_mod, length = daily_zip_head(url)
    if not last_mod or not length:
        raise ValueError('TDX_DAILY_ZIP_HEADERS_INCOMPLETE')
    if meta.get('last_modified') == last_mod and cache.is_file() and cache.stat().st_size == length:
        return cache, 'CACHED'
    part = staging / 'hsjday.zip.part'
    try:
        with urllib.request.urlopen(url, timeout=60) as resp, part.open('wb') as dest:
            if resp.headers.get('Last-Modified') != last_mod:
                raise ValueError('TDX_DAILY_ZIP_VERSION_CHANGED')
            shutil.copyfileobj(resp, dest, 1024 * 1024)
        actual = part.stat().st_size
        if actual != length:
            raise ValueError(f'TDX_DAILY_ZIP_LENGTH_MISMATCH expected={length} got={actual}')
        os.replace(part, cache)
        atomic_bytes(meta_p, json.dumps({'last_modified': last_mod, 'bytes': length}).encode())
    finally:
        part.unlink(missing_ok=True)
    return cache, 'DOWNLOADED'


def publish_daily(target_day, zip_path, progress_every=1000):
    vip = cfg.vipdoc_root()
    updated = skipped = bad = 0
    bad_members = []
    with zipfile.ZipFile(zip_path) as zf:
        names = [n for n in zf.namelist() if MEMBER.fullmatch(n)]
        for i, name in enumerate(names):
            if not MINUTE_STEM.fullmatch(Path(name).stem):
                continue
            body = zf.read(name)
            new_last = _day_last_date_bytes(body)
            if not new_last:
                bad += 1
                bad_members.append(name)
                continue
            rel = Path(*name.split('/'))
            pub = vip / rel
            previous = None
            if pub.is_file():
                previous = pub.read_bytes()
                if previous == body:
                    skipped += 1
                    continue
            try:
                incoming = _day_records(body)
                merged = _day_records(previous) if previous else {}
            except ValueError:
                bad += 1
                bad_members.append(name)
                continue
            added = {date: rec for date, rec in incoming.items() if date <= target_day and date not in merged}
            if not added:
                skipped += 1
                continue
            merged.update(added)
            if previous is not None:
                atomic_bytes(pub.with_suffix(pub.suffix + '.bak'), previous)
            atomic_bytes(pub, b''.join(merged[d] for d in sorted(merged)))
            updated += 1
            if progress_every and updated % progress_every == 0:
                print('daily publish %d/%d' % (i + 1, len(names)), flush=True)
    return dict(status='OK', target_day=target_day, updated=updated, skipped=skipped,
                bad=bad, bad_members=bad_members[:20], index_days=daily_index_sessions(vip, target_day))


def update_daily(target_day):
    try:
        zip_path, how = ensure_daily_zip(cfg.market_root() / 'state' / 'staging')
    except urllib.error.URLError as exc:
        return dict(status='FETCH_ERROR', error=str(exc)[:200])
    rep = publish_daily(target_day, zip_path)
    rep['zip'] = how
    rep['zip_last_modified'] = json.loads(
        (cfg.market_root() / 'state' / 'staging' / 'hsjday.zip.meta.json').read_text(encoding='utf-8')
    )['last_modified']
    st = _state()
    st['tdx_daily'] = dict(day=target_day, at=datetime.now().isoformat(), **rep)
    _save_state(st)
    return rep


# --------------------------------------------------------------------------- #
# 分钟（eltdx）
# --------------------------------------------------------------------------- #
def _client():
    if str(ELTDX_DEPS) not in sys.path:
        sys.path.insert(0, str(ELTDX_DEPS))
    from eltdx import TdxClient
    return TdxClient(timeout=6, heartbeat_interval=None)


def _metadata_zip(url, day):
    head=urllib.request.Request(url,method='HEAD',headers={'Cache-Control':'no-cache'})
    with urllib.request.urlopen(head,timeout=8) as response:
        stamp=email.utils.parsedate_to_datetime(response.headers['Last-Modified']).astimezone(ZoneInfo('Asia/Shanghai'))
        if int(stamp.strftime('%Y%m%d')) != day:
            return None
    deadline=time.monotonic()+120
    with urllib.request.urlopen(url,timeout=20) as response:
        if email.utils.parsedate_to_datetime(response.headers['Last-Modified']) != stamp:
            return None
        body=bytearray()
        while time.monotonic()<deadline:
            block=response.read1(1024*1024)
            if not block:
                return stamp,body
            body.extend(block)
            if len(body)>=65*1024**2:
                raise ValueError('TDX_METADATA_ARCHIVE_TOO_LARGE')
    raise TimeoutError('TDX_METADATA_TRANSFER_DEADLINE')


def update_metadata(day):
    """Archive dated security names and validate both official metadata ZIPs."""
    from tdx_daily_source_v2 import base_records, events_by_code, security_names_snapshot
    hq = cfg.hq_cache_root()
    now = datetime.now(ZoneInfo('Asia/Shanghai'))
    local_days = {name: (int(datetime.fromtimestamp((hq/name).stat().st_mtime, ZoneInfo('Asia/Shanghai')).strftime('%Y%m%d'))
                         if (hq/name).is_file() else 0)
                  for name in ('base.dbf','gbbq','shs.tnf','szs.tnf','bjs.tnf')}
    names_ready = min(local_days[name] for name in ('shs.tnf','szs.tnf','bjs.tnf')) >= day
    if not names_ready:
        names_ready = security_names_snapshot(hq,day) is not None
    if not names_ready and int(now.strftime('%Y%m%d')) == day:
        names = {}
        with _client() as client:
            for market in ('sh','sz','bj'):
                for row in client.codes.a_shares(market):
                    if row.name and row.name.strip() and row.full_code.startswith(market):
                        names[row.full_code] = row.name.strip()
        if not all(any(key.startswith(m) for key in names) for m in ('sh','sz','bj')):
            raise ValueError('TDX_SECURITY_TABLE_INCOMPLETE')
        filename=hq/f'security_names_{day}.json'
        atomic_bytes(filename,json.dumps(dict(source='TDX_SECURITY_LIST_044D',date=day,
            observed_at=int(now.strftime('%Y%m%d%H%M%S')),names=names),ensure_ascii=False).encode())
        names_ready=True
    waiting = [] if names_ready else ['security_names']
    errors = {}
    for package,name,verify in (('base','base.dbf',base_records),('gbbq','gbbq',events_by_code)):
        if local_days[name]>=day:
            continue
        url=f'https://www.tdx.com.cn/products/data/data/dbf/{package}.zip?stargazer={now:%Y%m%d%H%M}'
        staged=hq/(name+'.validate')
        try:
            payload=_metadata_zip(url,day)
            if payload is None:
                waiting.append(name)
                continue
            stamp,body=payload
            with zipfile.ZipFile(io.BytesIO(body)) as archive:
                entry=archive.getinfo(name)
                if entry.file_size>16*1024**2:
                    raise ValueError('TDX_METADATA_MEMBER_TOO_LARGE')
                content=archive.read(entry)
            target=hq/name
            atomic_bytes(staged,content)
            if not verify(staged):
                raise ValueError('TDX_METADATA_EMPTY:'+name)
            os.utime(staged,(stamp.timestamp(),stamp.timestamp()))
            if target.is_file():
                atomic_bytes(target.with_suffix(target.suffix+'.bak'),target.read_bytes())
            staged.replace(target)
            local_days[name] = day
        except (OSError, ValueError, TypeError, KeyError, zipfile.BadZipFile) as exc:
            errors[name] = f'{type(exc).__name__}:{str(exc)[:130]}'
            waiting.append(name)
        finally:
            staged.unlink(missing_ok=True)
    return dict(status='PARTIAL' if errors else 'WAITING_SOURCE' if waiting else 'OK',
                missing=waiting, errors=errors,
                local_days={name:local_days[name] for name in ('base.dbf','gbbq')})


def validate_day_bars(day, bars):
    """bars: list of (minute, o,h,l,c, amount, volume_wire)。返回错误码或 None。"""
    minutes = sorted(m for m, *_ in bars)
    if minutes != GRID_MINUTES:
        want = set(GRID_MINUTES) - set(minutes)
        extra = set(minutes) - set(GRID_MINUTES)
        return 'GRID_MISMATCH missing=%s extra=%s' % (sorted(want)[:6], sorted(extra)[:6])
    for m, o, h, l, c, amount, vol in bars:
        if not (all(math.isfinite(v) for v in (o,h,l,c,amount,vol)) and
                0 < l <= min(o,c) <= max(o,c) <= h and vol >= 0 and amount >= 0):
            return 'INVALID_BAR_VALUES minute=%d' % m
    return None


def pack_lc5(day, bars):
    y, m, d = day // 10000, day // 100 % 100, day % 100
    packed = (y - 2004) * 2048 + m * 100 + d
    out = bytearray()
    for minute, o, h, l, c, amount, vol in sorted(bars):
        out += struct.pack('<HHfffffiI', packed, minute,
                           float(o), float(h), float(l), float(c), float(amount), int(vol), 0)
    return bytes(out)


def codes_needing_minutes(target_day, universe=None, *, historical=None):
    """Find missing or incomplete sessions where the local daily file shows trading."""
    from tdx_daily_source_v2 import calendar_days
    window = [day for day in calendar_days() if day <= target_day][-40:]
    vip = cfg.vipdoc_root()
    delisted = json.loads(Path(__file__).with_name('tdx_confirmed_delistings_v1.json').read_bytes())
    need = {}
    for ex in ('sh', 'sz', 'bj'):
        lday = vip / ex / 'lday'
        fz = vip / ex / 'fzline'
        if not lday.is_dir():
            continue
        for f in sorted(lday.glob('*.day')):
            stem = f.stem
            if universe and stem not in universe:
                continue
            if not MINUTE_STEM.match(stem):
                continue
            with f.open('rb') as stream:
                stream.seek(max(0, f.stat().st_size - 32 * (len(window) + 4)))
                tail = stream.read()
            if not tail or len(tail) % 32:
                continue
            days = [day for day, _, _, _, close, _, vol, _ in struct.iter_unpack('<IIIIIfII', tail)
                    if day in window and close > 0 and (vol > 0 or stem in INDICES)]
            if not days:
                continue
            listing = delisted.get(stem)
            archive_only = (listing and stem not in INDICES and
                            listing['last_trading_day'] < listing['delisted_day'] <= target_day
                            and max(days) <= listing['last_trading_day'])
            lc5 = fz / (stem + '.lc5')
            actual = {}
            if lc5.is_file():
                size = lc5.stat().st_size
                if size % 32 == 0:
                    with lc5.open('rb') as stream:
                        stream.seek(max(0, size - 32 * 49 * (len(window) + 4)))
                        for day, *bar in _lc5_records(stream.read()):
                            if day in window:
                                actual.setdefault(day, []).append(bar)
            missing = [day for day in days if not actual.get(day) or validate_day_bars(day, actual[day])]
            if missing and archive_only:
                if historical is not None:
                    historical[stem] = dict(listing,missing_days=missing)
            elif missing:
                need[stem] = missing
    return need


def fetch_bars_for(client, stem, days):
    from eltdx import to_jsonable
    from eltdx.protocol.constants import MAX_KLINE_PAGE_SIZE
    src = INDICES.get(stem, stem)
    from tdx_daily_source_v2 import calendar_days
    today = int(datetime.now(ZoneInfo('Asia/Shanghai')).strftime('%Y%m%d'))
    oldest = min(days)
    oldest_date = datetime.strptime(str(oldest),'%Y%m%d').date()
    count = min(48 * sum(oldest <= day <= today for day in calendar_days()) + 48, 7200)
    out = {}
    start = 0
    previous_oldest = None
    while start < count:
        raw = to_jsonable(client.bars.get(src, period='5m', start=start,
                          count=min(MAX_KLINE_PAGE_SIZE, count-start), adjust='none'))
        if raw['exchange'] + raw['code'] != src:
            raise ValueError('RESPONSE_CODE_MISMATCH %s != %s' % (raw['exchange'] + raw['code'], src))
        page = raw['bars']
        if not page:
            break
        timestamps = [datetime.fromisoformat(bar['time']) for bar in page]
        if (any(a >= b for a,b in zip(timestamps,timestamps[1:]))
                or (previous_oldest is not None and timestamps[-1] >= previous_oldest)):
            raise ValueError('TDX_5M_PAGE_ORDER')
        for t, bar in zip(timestamps,page):
            day = t.year * 10000 + t.month * 100 + t.day
            if day in days:
                out.setdefault(day, []).append(
                    (t.hour * 60 + t.minute, bar['open'], bar['high'], bar['low'], bar['close'],
                     bar['amount'], bar['volume_wire_value']))
        if timestamps[0].date() < oldest_date:
            break
        if days <= out.keys() and all(validate_day_bars(day,out[day]) is None for day in days):
            break
        previous_oldest = timestamps[0]
        start += len(page)
    return out


def publish_minutes(stem, day, bars):
    fz = cfg.vipdoc_root() / stem[:2] / 'fzline' / (stem + '.lc5')
    error = validate_day_bars(day, bars)
    if error:
        raise ValueError(error)
    old = fz.read_bytes() if fz.is_file() else b''
    by_day = {}
    for i, record in enumerate(_lc5_records(old)):
        by_day.setdefault(record[0], bytearray()).extend(old[i*32:(i+1)*32])
    body = pack_lc5(day, bars)
    if by_day.get(day) == body:
        return
    by_day[day] = body
    if old:
        atomic_bytes(fz.with_suffix(fz.suffix + '.bak'), old)
    atomic_bytes(fz, b''.join(by_day[d] for d in sorted(by_day)))


def update_minutes(target_day, limit=None, progress_every=200):
    historical = {}
    need = codes_needing_minutes(target_day,historical=historical)
    if limit:
        need = dict(list(need.items())[:limit])
    result = dict(status='OK', target_day=target_day, updated=0, gap={}, fetched=0,
                  missing_sessions={},historical_delisted=historical)
    if not need:
        result['note'] = '无缺口'
        return result
    done = 0
    with _client() as client:
        for stem, days in need.items():
            failures = {}
            try:
                got = fetch_bars_for(client, stem, set(days))
            except Exception as exc:
                error = '%s:%s' % (type(exc).__name__, str(exc)[:80])
                failures = {day:error for day in days}
                got = {}
                if target_day in failures and len(days)>1:
                    try:
                        got = fetch_bars_for(client, stem, {target_day})
                    except Exception as retry:
                        failures[target_day] = '%s:%s' % (type(retry).__name__, str(retry)[:80])
            written = False
            for day in days:
                bars = got.get(day)
                if not bars and day in failures:
                    continue
                error = validate_day_bars(day,bars) if bars else 'NO_BARS_FOR_DAY %d' % day
                if error:
                    failures[day] = error
                    continue
                try:
                    publish_minutes(stem, day, bars)
                    written = True
                    failures.pop(day,None)
                except (OSError, ValueError, struct.error) as exc:
                    failures[day] = '%s:%s' % (type(exc).__name__, str(exc)[:80])
            if failures:
                result['missing_sessions'][stem] = failures
                result['gap'][stem] = failures.get(target_day) or next(iter(failures.values()))
            if written:
                result['updated'] += 1
                done += 1
                if progress_every and done % progress_every == 0:
                    print('minutes %d/%d' % (done, len(need)), flush=True)
    result['fetched'] = done
    st = _state()
    st['tdx_minutes'] = dict(day=target_day, at=datetime.now().isoformat(),
                             updated=result['updated'], gap_n=len(result['gap']))
    _save_state(st)
    return result


def main():
    day = int(sys.argv[1]) if len(sys.argv) > 1 else 20261117
    what = sys.argv[2] if len(sys.argv) > 2 else 'all'
    if what in ('all', 'daily'):
        print('DAILY', json.dumps(update_daily(day), ensure_ascii=False)[:800], flush=True)
    if what in ('all', 'minutes'):
        print('MINUTES', json.dumps(update_minutes(day), ensure_ascii=False)[:800], flush=True)


if __name__ == '__main__':
    main()
