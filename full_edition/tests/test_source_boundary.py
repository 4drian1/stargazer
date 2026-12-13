import gzip
import json
from pathlib import Path
import struct
from types import SimpleNamespace
from unittest.mock import patch
import unittest
from uuid import uuid4

from rules_lab.paths import TMP,atomic_write_json
from full import data_center,market_data,structure_runtime,webapp,chart_minutes


class SourceBoundary(unittest.TestCase):
    def folder(self):
        path=TMP/'source_fix_tests'/uuid4().hex;path.mkdir(parents=True);return path

    def fixture(self):
        root=self.folder();snap=root/'snapshot';snap.mkdir()
        columns=['date','open','high','low','close','volume','amount','prev_close','pct_chg','is_st','float_mv','adj_factor']
        rows=[[20261127,10,11,9,10,100,1000,9,.11111,1,12345,1],
              [20261130,11,12,10,11,100,1100,10,.1,1,12345,1]]
        (snap/'daily.json.gz').write_bytes(gzip.compress(json.dumps(dict(columns=columns,codes={'600000':rows})).encode()))
        atomic_write_json(snap/'calendar.json',dict(days=['20261126','20261127','20261130']))
        atomic_write_json(snap/'snapshot_manifest.json',dict(contract='RULES_LAB_SNAPSHOT_MANIFEST_V1'))
        source=root/'vipdoc';(source/'sh/lday').mkdir(parents=True)
        return root,snap,source

    def write(self,source,rows,code='sh600000'):
        target=source/code[:2]/'lday'/(code+'.day');target.parent.mkdir(parents=True,exist_ok=True)
        target.write_bytes(b''.join(struct.pack('<IIIIIfII',day,int(close*100),int((close+1)*100),int((close-1)*100),int(close*100),1000.,100,0) for day,close in rows))

    def test_backfill_import_and_second_import_are_idempotent(self):
        root,snap,source=self.fixture()
        self.write(source,[(20261126,9),(20261127,10),(20261130,11)])
        self.assertEqual(data_center.scan(source,snap)['entries'][0]['missing_dates'],1)
        with patch('full.vipdoc_reader.calendar_days',return_value=[20261126,20261127,20261130]):
            value=data_center.import_daily(source,snap,include_minutes=False)
        self.assertEqual(value['status'],'PUBLISHED',value)
        rows=json.loads(gzip.decompress((snap/'daily.json.gz').read_bytes()))['codes']['600000']
        self.assertEqual([r[0] for r in rows],[20261126,20261127,20261130])
        self.assertIsNone(rows[0][9]);self.assertIsNone(rows[0][10])
        self.assertEqual(rows[1][7],9)
        self.assertEqual(rows[1][9:11],[1,12345])
        before=(snap/'daily.json.gz').read_bytes()
        self.assertEqual(data_center.import_daily(source,snap,include_minutes=False)['status'],'NOTHING_NEW')
        self.assertEqual(before,(snap/'daily.json.gz').read_bytes())

    def test_earlier_conflict_refuses_entire_import_without_modifying_snapshot(self):
        root,snap,source=self.fixture()
        self.write(source,[(20261127,20),(20261130,11),(20261201,12)])
        before={p.name:p.read_bytes() for p in snap.iterdir()}
        result=data_center.import_daily(source,snap,include_minutes=False)
        self.assertEqual(result['status'],'CONFLICT_REFUSED')
        self.assertEqual(result['conflicts'][0]['date'],20261127)
        self.assertEqual(before,{p.name:p.read_bytes() for p in snap.iterdir()})

    def test_multiple_files_merge_missing_days_and_deduplicate_identical_rows(self):
        root, snap, _ = self.fixture()
        source = root / 'archives'
        self.write(source / 'a', [(20261126, 9), (20261127, 10), (20261130, 11)])
        self.write(source / 'b', [(20261127, 10), (20261201, 12)])
        entries = data_center.scan(source, snap)['entries']
        self.assertEqual([(e['code'], e['src_rows'], e['missing_dates']) for e in entries],
                         [('600000', 4, 2)])
        with patch('full.vipdoc_reader.calendar_days', return_value=[20261126, 20261127, 20261130, 20261201]):
            result = data_center.import_daily(source, snap, include_minutes=False)
        self.assertEqual(result['imported'], 1)
        rows = json.loads(gzip.decompress((snap / 'daily.json.gz').read_bytes()))['codes']['600000']
        self.assertEqual([row[0] for row in rows], [20261126, 20261127, 20261130, 20261201])
        self.assertEqual(rows[-1][7], 11)
        self.assertEqual(data_center.import_daily(source, snap, include_minutes=False)['status'], 'NOTHING_NEW')

    def test_multiple_files_conflict_on_new_date_refuses_import(self):
        root, snap, _ = self.fixture()
        source = root / 'archives'
        self.write(source / 'a', [(20261130, 11), (20261201, 12)])
        self.write(source / 'b', [(20261130, 11), (20261201, 13)])
        before = {p.name: p.read_bytes() for p in snap.iterdir()}
        result = data_center.import_daily(source, snap, include_minutes=False)
        self.assertEqual(result['status'], 'CONFLICT_REFUSED')
        conflict = result['conflicts'][0]
        self.assertEqual((conflict['code'], conflict['date']), ('600000', 20261201))
        self.assertEqual([Path(p).parts[0] for p in conflict['files']], ['a', 'b'])
        self.assertEqual(before, {p.name: p.read_bytes() for p in snap.iterdir()})

    def test_production_pre_close_schema_and_reordered_columns_import_new_session(self):
        root,snap,source=self.fixture()
        p=snap/'daily.json.gz';d=json.loads(gzip.decompress(p.read_bytes()))
        d['columns']=[k.replace('prev_close','pre_close').replace('adj_factor','qfq_factor') for k in d['columns']]
        order=list(reversed(range(len(d['columns']))))
        d['columns']=[d['columns'][i] for i in order]
        d['codes']['600000']=[[r[i] for i in order] for r in d['codes']['600000']]
        p.write_bytes(gzip.compress(json.dumps(d).encode()))
        self.write(source,[(20261127,10),(20261130,11),(20261201,12)])
        with patch('full.vipdoc_reader.calendar_days',return_value=[20261127,20261130,20261201]):
            result=data_center.import_daily(source,snap,include_minutes=False)
        self.assertEqual(result['status'],'PUBLISHED',result)
        stored=json.loads(gzip.decompress(p.read_bytes()));row=dict(zip(stored['columns'],stored['codes']['600000'][-1]))
        self.assertEqual(row['pre_close'],11);self.assertEqual(row['qfq_factor'],1)
        self.assertEqual(row['close'],12);self.assertEqual(len(stored['columns']),len(stored['codes']['600000'][-1]))

    def test_invalid_date_order_is_not_published(self):
        root,snap,source=self.fixture()
        self.write(source,[(20261130,11),(20261127,10)])
        self.assertEqual(data_center.import_daily(source,snap,include_minutes=False)['status'],'INVALID_SOURCE')

    def test_two_daily_roots_fill_history_keep_recent_and_reject_conflicts(self):
        from full.providers.tdx import TDXProvider
        root=self.folder();primary=root/'primary';history=root/'history'
        self.write(primary,[(20261127,10),(20261130,11)])
        self.write(history,[(20261126,9),(20261127,10)])
        provider=TDXProvider(dict(tdx_path=str(primary),tdx_history_path=str(history)))
        self.assertEqual([r['date'] for r in provider.daily_rows('600000',20,20261130)],[20261126,20261127,20261130])
        self.assertEqual([r['date'] for r in provider.daily_rows('600000',20,20261126)],[20261126])
        self.write(history,[(20261126,9),(20261127,20)])
        with self.assertRaisesRegex(ValueError,'TDX_HISTORY_CONFLICT'):
            provider.daily_rows('600000',20,20261130)

    def test_source_scopes_include_history_and_old_minutes_cannot_cross_roots(self):
        root=self.folder()
        a=dict(source='tdx',tdx_path=str(root/'one'))
        b=dict(source='tdx',tdx_path=str(root/'two'))
        self.assertNotEqual(market_data.cache_scope(a),market_data.cache_scope(dict(a,tdx_history_path=str(root/'history'))))
        bar=dict(ts=20261203093500,open=10.,high=11.,low=9.,close=10.,volume=100,amount=1000)
        atomic_write_json(chart_minutes.cache_path('SSE',20261203,state=root,config=a),dict(source='A',bars=[bar]))
        provider=SimpleNamespace(name='tdx',daily_rows=lambda *args:[],minute_history=lambda *args:[])
        with patch.object(structure_runtime,'STATE',root),patch.object(structure_runtime,'source_config',return_value=b),patch.object(market_data,'get_provider',return_value=provider):
            self.assertEqual(structure_runtime.read_market('SSE',20261203094000)[1],[])
        with patch.object(structure_runtime,'STATE',root),patch.object(structure_runtime,'source_config',return_value=a),patch.object(market_data,'get_provider',return_value=provider):
            self.assertEqual(len(structure_runtime.read_market('SSE',20261203094000)[1]),1)

    def test_volume_float32_roundtrip_is_marked_and_real_activity_conflict_is_rejected(self):
        from full.providers.tdx import TDXProvider,same_volume
        self.assertFalse(same_volume(132235901,132235902))
        root=self.folder();primary=root/'primary';history=root/'history'
        self.write(primary,[(20261127,10)]);self.write(history,[(20261127,10)])
        for directory,volume in ((primary,132235900),(history,132235904)):
            file=directory/'sh/lday/sh600000.day';values=list(struct.unpack('<IIIIIfII',file.read_bytes()));values[6]=volume
            file.write_bytes(struct.pack('<IIIIIfII',*values))
        provider=TDXProvider(dict(tdx_path=str(primary),tdx_history_path=str(history)))
        row=provider.daily_rows('600000',20,20261127)[0]
        self.assertEqual(row['volume'],132235900)
        self.assertEqual(row['history_volume_precision'],'FLOAT32_ROUNDTRIP_PRIMARY_VALUE_RETAINED')
        values[6]+=1024;(history/'sh/lday/sh600000.day').write_bytes(struct.pack('<IIIIIfII',*values))
        with self.assertRaisesRegex(ValueError,'TDX_HISTORY_CONFLICT'):
            provider.daily_rows('600000',20,20261127)

    def test_one_cent_price_conflict_is_not_treated_as_rounding(self):
        root,snap,source=self.fixture()
        self.write(source,[(20261127,10.01),(20261130,11)])
        self.assertEqual(data_center.import_daily(source,snap,include_minutes=False)['status'],'CONFLICT_REFUSED')
        from full.providers.tdx import TDXProvider
        history=root/'history';self.write(history,[(20261127,10),(20261130,11)])
        provider=TDXProvider(dict(tdx_path=str(source),tdx_history_path=str(history)))
        with self.assertRaisesRegex(ValueError,'TDX_HISTORY_CONFLICT'):
            provider.daily_rows('600000',20,20261130)

    def test_snapshot_and_online_source_diagnostics_do_not_require_tdx(self):
        root=self.folder();app=webapp.create_app()
        for source in ('snapshot','ths','eastmoney'):
            with self.subTest(source=source),patch.object(webapp,'source_config',return_value=(root/'source.json',dict(source=source))),patch.object(market_data,'get_provider',return_value=SimpleNamespace(manifest=lambda:dict(provider=source))):
                result=app.test_client().get('/api/source/diagnostics')
                self.assertEqual(result.status_code,200,result.json)
                self.assertTrue(result.json['ok'])
                self.assertFalse(result.json['tdx']['active'])

    def test_changed_source_is_not_allowed_to_reuse_refresh_or_write_other_cache(self):
        from datetime import datetime
        from full.strong_pool import ZONE
        root=self.folder();a=dict(source='tdx',tdx_path=str(root/'one'));b=dict(source='tdx',tdx_path=str(root/'two'))
        now=datetime.now(ZONE);cutoff=int(now.replace(hour=10,minute=0,second=0).strftime('%Y%m%d%H%M%S'))
        with patch.object(structure_runtime,'source_config',return_value=b),patch.object(chart_minutes,'index_prefix') as fetch:
            result=chart_minutes.refresh('SSE',cutoff,[],[],source_scope=market_data.cache_scope(a))
            self.assertEqual(result['error'],'SOURCE_CHANGED');fetch.assert_not_called()
        with patch.object(chart_minutes,'ATTEMPTS',{}),patch.object(chart_minutes,'index_prefix',side_effect=OSError) as fetch:
            for config in (a,b):
                with patch.object(structure_runtime,'source_config',return_value=config):
                    chart_minutes.refresh('SSE',cutoff,[dict(date=20261130,close=10)],[])
            self.assertEqual(fetch.call_count,2)

    def test_history_configuration_can_be_cleared_and_active_tasks_block_switches(self):
        root=self.folder();source=root/'vipdoc';(source/'sh/lday').mkdir(parents=True)
        file=root/'source.json';doc=dict(source='tdx',tdx_path=str(source),tdx_history_path=str(source))
        atomic_write_json(file,doc);app=webapp.create_app()
        with patch.object(webapp,'source_config',return_value=(file,dict(doc))):
            self.assertEqual(app.test_client().post('/api/source/config',json=dict(source='tdx',tdx_history_path='')).status_code,200)
            self.assertNotIn('tdx_history_path',json.loads(file.read_bytes()))
        original=file.read_bytes()
        self.assertTrue(webapp._DATA_LOCK.acquire(blocking=False))
        try:
            with patch.object(webapp,'source_config',return_value=(file,dict(doc))):
                self.assertEqual(app.test_client().post('/api/source/config',json=dict(source='tdx',tdx_path=str(source))).status_code,409)
        finally:webapp._DATA_LOCK.release()
        self.assertEqual(original,file.read_bytes())

    def test_history_settings_are_imported_once_and_user_clear_survives_restart(self):
        from full.trial_migration import migrate
        root=self.folder();runtime=root/'runtime';full=runtime/'stagazer_r/full_edition';classic=runtime/'stargazer_desktop/dist'
        production=root/'project/stargazer_desktop/dist';history=root/'project/market_data/vipdoc';primary=root/'primary'
        for path in (full/'data',classic,production):path.mkdir(parents=True,exist_ok=True)
        for code in ('sz399001','sh999999','sz002275'):
            self.write(primary,[(20261127,10),(20261130,11)],code)
            self.write(history,[(20261126,9),(20261127,10)],code)
        for path in (classic,production):(path/'config.yaml').write_text('push: {}\n',encoding='utf8')
        source=full/'data/source_config.json'
        atomic_write_json(source,dict(source='tdx',tdx_path=str(primary)))
        migrate(runtime,None,production)
        imported=json.loads(source.read_bytes())
        self.assertEqual(Path(imported['tdx_history_path']),history)
        imported.pop('tdx_history_path');atomic_write_json(source,imported)
        migrate(runtime,None,production)
        self.assertNotIn('tdx_history_path',json.loads(source.read_bytes()))

    def test_chart_and_service_ui_versions_are_consistent(self):
        import re
        from rules_lab.paths import ROOT
        service=ROOT.parents[1]/'desktop_trial_services.py'
        if not service.exists():service=ROOT/'tools/desktop_trial_services.py'
        pattern=r'STRUCTURE_UI_\d{8}_V\d+'
        chart=re.search(pattern,(ROOT/'full/static/structure.js').read_text('utf8')).group()
        self.assertEqual(chart,re.search(pattern,service.read_text('utf8')).group())
