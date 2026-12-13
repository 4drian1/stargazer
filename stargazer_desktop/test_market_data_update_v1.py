"""market_data 统一目录 + 一键更新的离线回归测试（无网络、写 tmp）。

覆盖：配置解析、.day/.lc5 编解码、TDX 分钟校验与发布、THS JSONP 解析与
边界日网格校验、迁移校验、编排器缺口报告。运行:
  python test_market_data_update_v1.py
"""
import io
import json
import os
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import market_data_config_v1 as cfg  # noqa: E402
import tdx_supply_v1 as S  # noqa: E402
import ths_board_kline_v1 as K  # noqa: E402

DAY = 20261117


def pack_day_row(date, o, h, l, c, amount=1.0, vol=100):
    # 真实 .day 记录：date + o/h/l/c（uint32 定点价）+ amount f32 + vol + reserved
    return struct.pack('<IIIIIfII', date, int(o * 100), int(h * 100), int(l * 100),
                       int(c * 100), amount, vol, 0)


def make_lc5(day, minutes, close=10.0):
    y, m, d = day // 10000, day // 100 % 100, day % 100
    packed = (y - 2004) * 2048 + m * 100 + d
    out = bytearray()
    for minute in minutes:
        out += struct.pack('<HHfffffiI', packed, minute, close, close, close, close,
                           1000.0, 500, 0)
    return bytes(out)


class CfgTest(unittest.TestCase):
    def test_env_wins(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.environ['STARGAZER_MARKET_DATA'] = tmp
            self.assertEqual(cfg.market_root(), Path(tmp))
            self.assertEqual(cfg.vipdoc_root(), Path(tmp) / 'vipdoc')
            del os.environ['STARGAZER_MARKET_DATA']


class CodecTest(unittest.TestCase):
    def test_day_last_date(self):
        body = pack_day_row(20261116, 1, 2, 1, 2) + pack_day_row(DAY, 10, 11, 9, 10.5)
        self.assertEqual(S._day_last_date_bytes(body), DAY)
        self.assertIsNone(S._day_last_date_bytes(b'abc'))

    def test_lc5_pack_parse_roundtrip(self):
        bars = [(m, 1.0 + m, 2.0 + m, 1.0, 1.5 + m, 1000.0, 400 + m) for m in S.GRID_MINUTES]
        body = S.pack_lc5(DAY, bars)
        self.assertEqual(len(body), 32 * 48)
        recs = S._lc5_records(body)
        self.assertEqual(len(recs), 48)
        self.assertEqual(recs[0][0], DAY)
        self.assertEqual(recs[-1][1], 900)
        self.assertEqual(recs[5][7], 400 + S.GRID_MINUTES[5])

    def test_validate_day_bars(self):
        full = [(m, 1, 2, 1, 1.5, 100.0, 10) for m in S.GRID_MINUTES]
        self.assertIsNone(S.validate_day_bars(DAY, full))
        bad = full[:47]
        self.assertIsNotNone(S.validate_day_bars(DAY, bad))
        broken = [(m, 1, 2, 1, 1.5, 100.0, 10) for m in S.GRID_MINUTES]
        broken[3] = (broken[3][0], 0, 2, 1, 1.5, 100.0, 10)
        self.assertIsNotNone(S.validate_day_bars(DAY, broken))


class ThsParseTest(unittest.TestCase):
    def _jsonp(self, rows, num=None):
        data = ';'.join(','.join([str(r[0])] + ['%.3f' % x for x in r[1:]]) for r in rows)
        doc = {'rt': '0930-1130,1300-1500', 'num': num or len(rows), 'data': data}
        return ('quotebridge_v4_line_bk_886069_30_last(%s)' % json.dumps(doc)).encode()

    def rows_for(self, day, minutes):
        return [[day * 10000 + (m // 60) * 100 + m % 60, 1, 2, 1, 1.5, 1000.0, 500.0]
                for m in minutes]

    def test_parse_and_validate(self):
        rows = self.rows_for(DAY, K.GRID_MINUTES)
        doc, parsed = K._parse_line(self._jsonp(rows), '886069')
        self.assertEqual(len(parsed), 48)
        usable, err = K._validate_5m(parsed)
        self.assertIsNone(err)
        self.assertEqual(usable, [DAY])

    def test_board_name_with_parentheses(self):
        # 回归：板块名含括号（共封装光学(CPO)）时贪婪正则曾把组1切错
        rows = self.rows_for(DAY, K.GRID_MINUTES)
        data = ';'.join(','.join([str(r[0])] + ['%.3f' % x for x in r[1:]]) for r in rows)
        doc = {'rt': '0930-1130,1300-1500', 'num': 48, 'data': data, 'name': '共封装光学(CPO)'}
        raw = ('quotebridge_v4_line_bk_886033_31_last2400(%s)' % json.dumps(doc, ensure_ascii=False)).encode()
        _d, parsed = K._parse_line(raw, '886033')
        self.assertEqual(len(parsed), 48)

    def test_boundary_days_allowed(self):
        rows = self.rows_for(20261116, K.GRID_MINUTES[:20])  # 首日截断
        rows += self.rows_for(DAY, K.GRID_MINUTES)          # 完整末日
        usable, err = K._validate_5m(rows)
        self.assertIsNone(err)
        self.assertEqual(usable, [DAY])

    def test_middle_day_incomplete_rejected(self):
        rows = self.rows_for(20261113, K.GRID_MINUTES)
        rows += self.rows_for(20261116, K.GRID_MINUTES[:10])  # 中间日缺格
        rows += self.rows_for(DAY, K.GRID_MINUTES)
        usable, err = K._validate_5m(rows)
        self.assertIsNotNone(err)
        self.assertIn('20261116', err)

    def test_incorrect_callback_identity_is_rejected(self):
        with self.assertRaisesRegex(ValueError, 'THS_INDEX_CODE_MISMATCH'):
            K._parse_line(self._jsonp(self.rows_for(DAY,K.GRID_MINUTES)), '886033')

    def test_stale_primary_and_incomplete_grid_use_alternate_routes(self):
        older = DAY - 1
        old_m5 = self.rows_for(older,K.GRID_MINUTES)
        target_m5 = self.rows_for(DAY,K.GRID_MINUTES)
        calls = []
        def response(url, **kwargs):
            calls.append(url)
            if '/01/' in url:
                return self._jsonp([[older if '/v6/' in url else DAY,1,2,1,1.5,48000,24000]])
            if '/v4/' in url:
                return self._jsonp(old_m5 + target_m5[:-1])
            return self._jsonp(old_m5 + target_m5)
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ,STARGAZER_MARKET_DATA=tmp):
            old_file=cfg.ths_root('kline_5m')/'886069.json'
            old_file.parent.mkdir(parents=True)
            old_file.write_text(json.dumps({'days':{str(older):{'bars':old_m5},
                                                    str(DAY):{'bars':target_m5[:-1]}}}))
            with patch.object(K,'_get',side_effect=response):
                result=K.update_code('886069',DAY,keep_days=1)
                self.assertTrue(result['ok'])
                self.assertEqual(result['status'],'READY')
                self.assertEqual(len(calls),4)
                self.assertTrue(all('?stargazer=' in u for u in calls))
                self.assertIn('/v6/',result['m5']['route'])
                self.assertTrue(K.coverage('886069',DAY)['minutes_ready'])
                self.assertEqual(json.loads(old_file.read_bytes())['days'][str(older)]['bars'],old_m5)
                self.assertTrue(K.update_code('886069',DAY,keep_days=1)['ok'])
                self.assertEqual(len(calls),4)

    def test_every_route_stale_preserves_local_files(self):
        older = DAY - 1
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ,STARGAZER_MARKET_DATA=tmp):
            day_path=cfg.ths_root('kline_daily')/'886069.json'
            minute_path=cfg.ths_root('kline_5m')/'886069.json'
            daily={'rows':[[older,1,2,1,1.5,10,10]]}
            minutes={'days':{str(older):{'bars':self.rows_for(older,K.GRID_MINUTES)}}}
            for p,value in ((day_path,daily),(minute_path,minutes)):
                p.parent.mkdir(parents=True)
                p.write_text(json.dumps(value))
            prior = {p:p.read_bytes() for p in (day_path, minute_path)}
            def response(url, **kwargs):
                return self._jsonp(daily['rows'] if '/01/' in url else minutes['days'][str(older)]['bars'])
            with patch.object(K,'_get',side_effect=response):
                result=K.update_code('886069',DAY,keep_days=1)
            self.assertEqual(result['status'],'WAITING_SOURCE')
            self.assertEqual(result['daily']['status'],'WAITING_SOURCE')
            self.assertEqual(result['m5']['status'],'WAITING_SOURCE')
            self.assertEqual(prior,{p:p.read_bytes() for p in prior})

    def test_two_successive_days_reject_full_grid_with_nonfinal_prices(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ,STARGAZER_MARKET_DATA=tmp):
            for day in (DAY, DAY+1):
                good = self.rows_for(day, K.GRID_MINUTES)
                wrong = [row.copy() for row in good]
                wrong[-1][4] = 1.1
                picked = []
                def response(url, **kwargs):
                    if '/01/' in url:
                        date = day if 'last365' in url else day-1
                        return self._jsonp([[date,1,2,1,1.5,48000,24000]])
                    picked.append(url)
                    return self._jsonp(wrong if '/v4/' in url else good)
                with patch.object(K,'_get',side_effect=response):
                    result=K.update_code('886069',day,keep_days=1)
                    self.assertTrue(result['ok'])
                    self.assertTrue(result['aligned'])
                    self.assertIn('/v6/',result['m5']['route'])
                    self.assertTrue(any('/v4/' in url for url in picked))
                with patch.object(K,'_get',side_effect=AssertionError('refetched aligned day')):
                    self.assertTrue(K.update_code('886069',day)['ok'])

    def test_closed_daily_snapshot_reconciles_already_available_minutes(self):
        board = {'1': DAY, '7': 1, '8': 2, '9': 1, '11': 1.5, '13': 48000, '19': 24000}
        def today(clock):
            data = json.dumps({'bk_886069': board | {'dt': clock}})
            return f'quotebridge_v4_line_bk_886069_01_today({data})'.encode()
        with self.assertRaisesRegex(ValueError,'THS_DAILY_TODAY_NOT_CLOSED'):
            K._parse_line(today('1455'),'886069')
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ,STARGAZER_MARKET_DATA=tmp):
            minute = cfg.ths_root('kline_5m')/'886069.json'
            minute.parent.mkdir(parents=True)
            minute.write_text(json.dumps({'days':{str(DAY):{'bars':self.rows_for(DAY,K.GRID_MINUTES)}}}))
            def response(url, **kwargs):
                self.assertIn('/01/',url)
                return today('1510') if 'today.js' in url else self._jsonp([[DAY,1,2,1,1.2,30000,14000]])
            with patch.object(K,'_get',side_effect=response):
                result=K.update_code('886069',DAY)
            self.assertTrue(result['aligned'])
            self.assertIn('today.js',result['daily']['route'])
            self.assertEqual(result['m5']['status'],'ALREADY_CURRENT')


class DailyArchiveTest(unittest.TestCase):
    def test_head_and_get_share_fresh_url_and_reuse_cache(self):
        requests = []
        class Response(io.BytesIO):
            headers = {'Last-Modified':'current','Content-Length':'3'}
        def fetch(req, **kwargs):
            if isinstance(req, str):
                requests.append(('GET', req))
            else:
                requests.append((req.method, req.full_url))
            return Response(b'new')
        with tempfile.TemporaryDirectory() as tmp, patch.object(S.urllib.request,'urlopen',side_effect=fetch):
            folder=Path(tmp)
            (folder/'hsjday.zip').write_bytes(b'old')
            (folder/'hsjday.zip.meta.json').write_text(json.dumps({'last_modified':'stale','bytes':3}))
            cache, status = S.ensure_daily_zip(folder)
            self.assertEqual((cache.read_bytes(),status),(b'new','DOWNLOADED'))
            self.assertEqual(S.ensure_daily_zip(folder)[1],'CACHED')
        self.assertEqual([method for method,_ in requests],['HEAD','GET','HEAD'])
        self.assertIn('?stargazer=',requests[0][1])
        self.assertEqual(requests[0][1],requests[1][1])

    def test_truncated_download_leaves_previous_package_intact(self):
        class Response(io.BytesIO):
            headers = {'Last-Modified':'current','Content-Length':'4'}
        with tempfile.TemporaryDirectory() as tmp, patch.object(S.urllib.request,'urlopen',side_effect=lambda *a,**k: Response(b'no')):
            folder=Path(tmp)
            old=folder/'hsjday.zip'
            old.write_bytes(b'previous')
            with self.assertRaisesRegex(ValueError,'TDX_DAILY_ZIP_LENGTH_MISMATCH'):
                S.ensure_daily_zip(folder)
            self.assertEqual(old.read_bytes(),b'previous')
            self.assertFalse((folder/'hsjday.zip.part').exists())


class MigrateVerifyTest(unittest.TestCase):
    def test_verify_synthetic(self):
        import market_data_migrate_v1 as mig
        with tempfile.TemporaryDirectory() as tmp:
            os.environ['STARGAZER_MARKET_DATA'] = tmp
            try:
                vip = cfg.vipdoc_root()
                (vip / 'sh/lday').mkdir(parents=True)
                (vip / 'sh/fzline').mkdir(parents=True)
                (vip / 'sh/lday/sh600000.day').write_bytes(pack_day_row(20261116, 1, 2, 1, 2) * 2)
                (vip / 'sh/fzline/sh600000.lc5').write_bytes(make_lc5(DAY, S.GRID_MINUTES))
                hq = cfg.hq_cache_root()
                hq.mkdir(parents=True)
                for name in mig.META_FILES:
                    (hq / name).write_bytes(b'x')
                rep = mig.verify()
                self.assertTrue(rep['ok'])
                self.assertEqual(rep['latest']['sh_lday']['day'], 20261116)
                self.assertEqual(rep['latest']['sh_fzline']['day'], DAY * 1000000 + 150000)
                self.assertEqual(rep['counts']['sh_lday'], 1)
            finally:
                del os.environ['STARGAZER_MARKET_DATA']


class PublishMinutesTest(unittest.TestCase):
    def test_publish_appends_and_backup(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.environ['STARGAZER_MARKET_DATA'] = tmp
            try:
                fz = cfg.vipdoc_root() / 'sz/fzline'
                fz.mkdir(parents=True)
                stem = 'sz300118'
                old = make_lc5(20261116, S.GRID_MINUTES)
                (fz / (stem + '.lc5')).write_bytes(old)
                bars = [(m, 1, 2, 1, 1.5, 100.0, 10) for m in S.GRID_MINUTES]
                S.publish_minutes(stem, DAY, bars)
                body = (fz / (stem + '.lc5')).read_bytes()
                self.assertEqual(len(body), 96 * 32)
                days = {r[0] for r in S._lc5_records(body)}
                self.assertEqual(days, {20261116, DAY})
                self.assertTrue((fz / (stem + '.lc5.bak')).is_file())
            finally:
                del os.environ['STARGAZER_MARKET_DATA']


class GapReportTest(unittest.TestCase):
    def test_gap_report_synthetic(self):
        import postclose_data_update_v1 as U
        with tempfile.TemporaryDirectory() as tmp:
            os.environ['STARGAZER_MARKET_DATA'] = tmp
            try:
                vip = cfg.vipdoc_root()
                (vip / 'sh/lday').mkdir(parents=True)
                body = pack_day_row(20261116, 1, 2, 1, 2) + pack_day_row(20261117, 1, 2, 1, 2)
                (vip / 'sh/lday/sh999999.day').write_bytes(body)
                rep = U.gap_report(20261118)
                self.assertEqual(rep['sources']['tdx_daily']['latest'], 20261117)
                self.assertEqual(rep['sources']['tdx_daily']['gap'], 1)
            finally:
                del os.environ['STARGAZER_MARKET_DATA']


if __name__ == '__main__':
    unittest.main(verbosity=1)
