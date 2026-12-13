from copy import deepcopy
from datetime import datetime,timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4
import json
import subprocess
import unittest

from rules_lab.paths import TMP,atomic_write_json
from full import status_reports,structure_runtime,chart_minutes
from full.structure_facts import daily_gaps,draw,daily_qualification,ma250


class ChartRepair(unittest.TestCase):
    def folder(self):
        path=TMP/'chart_repair_tests'/uuid4().hex;path.mkdir(parents=True);return path

    def test_empty_replay_is_not_a_failure_and_old_false_reports_are_removed(self):
        from contextlib import closing
        with patch.object(status_reports,'STATE',self.folder()):
            false=status_reports.issue('操作未完成','NO_RUN',source='/api/last_run')
            other=status_reports.issue('操作未完成','NETWORK_FAILURE',source='/api/last_run')
            status_reports.remove_empty_state_errors()
            with closing(status_reports.database()) as connection:
                self.assertEqual([r['id'] for r in status_reports.entries(connection)],[other['id']])
            self.assertIsNone(status_reports.inspect(dict(error='NO_RUN'),'/api/last_run'))
            self.assertIsNone(status_reports.inspect(dict(ok=False,error='NO_RUN'),'/api/review'))
            self.assertIsNotNone(status_reports.inspect(dict(ok=False,error='NO_RUN'),'/api/backtest/run',409))

    def test_daily_gap_splits_structure_and_cannot_supply_sixty_or_ma250(self):
        calendar=[int((datetime(2025,1,1)+timedelta(days=i)).strftime('%Y%m%d')) for i in range(320)]
        rows=[dict(date=day,ts=day*1000000+150000,open=10,high=11+(i%5),low=9-(i%3)*.1,close=10) for i,day in enumerate(calendar) if i<260 or i>=300]
        gaps=daily_gaps(rows,calendar)
        self.assertEqual(gaps[0]['missing_days'],40)
        current=draw(rows,rows[-1]['ts'],period=0,calendar=calendar)
        self.assertEqual(len(current['resets']),1)
        boundary=calendar[300]*1000000+150000
        self.assertFalse(any(p['start_at']<boundary<=p['end_at'] for p in current['pens']+current['segments']))
        qualification=daily_qualification(rows,rows[-1]['ts'],calendar)
        self.assertEqual(qualification['historical_count'],20)
        self.assertIsNone(qualification['historical_low'])
        self.assertEqual(ma250(rows,rows[-1]['ts'],calendar)['status'],'DAILY_CALENDAR_GAP')
        early=draw(rows,rows[259]['ts'],period=0,calendar=calendar)
        self.assertEqual(early['resets'],[])

    def test_live_cache_keeps_matching_native_volume_and_amount(self):
        folder=self.folder()
        day=20261203;at=day*1000000+93500
        raw=dict(ts=at,open=10.,high=11.,low=9.,close=10.,volume=321.,amount=3210.,complete=True)
        incoming=dict(raw,volume=None,amount=None,activity_verified=False)
        config=dict(source='tdx',tdx_path=str(folder/'vipdoc'))
        atomic_write_json(chart_minutes.cache_path('SSE',day,state=folder,config=config),dict(bars=[incoming],source='PUBLIC'))
        provider=SimpleNamespace(name='tdx',daily_rows=lambda *a:[],minute_history=lambda *a:[raw])
        with patch.object(structure_runtime,'STATE',folder),patch('full.market_data.get_provider',return_value=provider),patch.object(structure_runtime,'source_config',return_value=config):
            _,bars,_=structure_runtime.read_market('SSE',at)
        self.assertEqual(bars[0]['volume'],321.)
        self.assertEqual(bars[0]['amount'],3210.)

    def test_public_index_volume_is_preserved_without_claiming_verified_units(self):
        values=[dict(day=d,open=10,high=11,low=9,close=10,volume=123) for d in ('2026-12-02 15:00:00','2026-12-03 09:35:00','2026-12-03 09:40:00')]
        with patch('public_index_feed_v1.fetch',return_value=(json.dumps(values),'fixture',20261203093600)):
            bars=chart_minutes.index_prefix('SSE',20261203093500,20261202,10)
        self.assertEqual(bars[0]['volume'],123.)
        self.assertFalse(bars[0]['activity_verified'])
        self.assertEqual(bars[0]['volume_unit'],'PUBLIC_INDEX_RAW_UNVERIFIED')

    def test_segment_clip_and_ma_warmup_reset_use_actual_javascript(self):
        source=Path(__file__).resolve().parents[1]/'full/static/structure.js'
        script=r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert');const source=fs.readFileSync(process.argv[1],'utf8').replace('const root =','window.math={clippedMove,maSeries};const root =');
const context={window:{},document:{getElementById:()=>null}};vm.createContext(context);vm.runInContext(source,context);
const all=Array.from({length:20},(_,i)=>({ts:i,close:10})),visible=all.slice(10);
const clip=context.window.math.clippedMove({start_at:5,end_at:15,start_price:10,end_price:20},all,visible);
assert.equal(clip.a,0);assert.equal(clip.b,5);assert.equal(clip.low,15);assert.equal(clip.high,20);
assert.equal(context.window.math.clippedMove({start_at:1,end_at:5},all,visible),null);
const history=Array.from({length:520},(_,i)=>({ts:i,close:10,gap_before:i===300}));
assert.equal(context.window.math.maSeries(history).at(-1).ts,299);
const longer=Array.from({length:600},(_,i)=>({ts:i,close:10,gap_before:i===300}));
assert.equal(new Set(context.window.math.maSeries(longer).map(p=>p.series)).size,2);
"""
        result=subprocess.run(['node','-e',script,str(source)],capture_output=True,text=True)
        self.assertEqual(result.returncode,0,result.stderr)

    def test_rule_title_does_not_change_published_record(self):
        from full.webapp import _rule_title
        rule=dict(rule_id='strong_sector_live',version='v3',title='强势回调 · 监控板块')
        before=deepcopy(rule)
        self.assertEqual(_rule_title(rule),'绿盘低吸+黄金分割')
        self.assertEqual(before,rule)

    def test_exported_chart_uses_center_time_bounds_and_clips_segments(self):
        import xml.etree.ElementTree as ET
        from full import agent_artifacts
        folder=self.folder()
        bars=[dict(ts=20261201000000+93500+i*500,open=10,high=12,low=9,close=11,volume=100) for i in range(40)]
        center=dict(start_at=bars[24]['ts'],end_at=bars[29]['ts'],known_at=bars[31]['ts'],zd=10,zg=11)
        structure=dict(centers=[center],fractals=[],pens=[],pending_pens=[],pending_segments=[],
                       segments=[dict(start_at=bars[10]['ts'],end_at=bars[30]['ts'],start_price=9,end_price=12,confirmed=True)])
        view=dict(daily_bars=bars,minute_bars=bars,daily_structure=structure,structure=structure,
                  map=dict(asof=20261130),positions=dict(bands=[dict(lower=10,upper=10.1)]),source={},sha256='fixture')
        with patch('full.structure_runtime.snapshot',return_value=view),patch.object(agent_artifacts,'STATE',folder):
            result=agent_artifacts.chart('002275',cutoff=20261201150000,count=20)
        svg=ET.fromstring((folder/'agent_artifacts'/(result['id']+'.svg')).read_bytes())
        box=next(n for n in svg.iter() if n.get('data-auto-layer')=='center')
        self.assertLess(float(box.get('width')),1050)
        band=next(n for n in svg.iter() if n.get('data-auto-layer')=='golden')
        self.assertIsNone(band.get('stroke'))
        segment=next(n for n in svg.iter() if n.get('stroke')=='#d19bed')
        self.assertGreaterEqual(float(segment.get('x1')),50)
        self.assertLess(float(segment.get('x2')),1100)
