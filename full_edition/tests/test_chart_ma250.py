"""Execute the actual chart calculation in JS, including the clipped-line regression."""
from pathlib import Path
import subprocess
import unittest


class ChartMA250(unittest.TestCase):
    def test_full_period_history_incomplete_bar_and_visible_price_range(self):
        source=Path(__file__).resolve().parents[1]/'full/static/structure.js'
        script=r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const source=fs.readFileSync(process.argv[1],'utf8').replace('const root =','window.__math={maSeries,priceRange}; const root =');
const context={window:{},document:{getElementById:()=>null}};vm.createContext(context);vm.runInContext(source,context);
const {maSeries,priceRange}=context.window.__math;
const bars=Array.from({length:600},(_,i)=>({ts:i,close:i<500?200:10,high:i<500?201:11,low:i<500?199:9}));
const values=maSeries(bars),visible=values.filter(p=>p.ts>=500);
assert.equal(values.length,351);assert.equal(visible.length,100);
assert(Math.abs(visible.at(-1).value-124)<1e-10);
const range=priceRange(bars.slice(-100),visible);
assert(range.high>=199.24);assert(range.low<=9);
for(const point of visible)assert(point.value>=range.low&&point.value<=range.high);
assert.equal(maSeries(bars.slice(0,249)).length,0);
assert.equal(maSeries(bars.slice(0,250)).length,1);
const forming=[...bars,{ts:600,close:99999,complete:false}];
assert.equal(maSeries(forming).at(-1).ts,599);
const fiveMinute=bars.map(b=>({...b,ts:20261201000000+b.ts*500}));
assert.equal(maSeries(fiveMinute).slice(-100).length,100);
assert.equal(maSeries(fiveMinute).at(-1).value,values.at(-1).value);
const warm=Array.from({length:850},(_,i)=>({ts:i,close:10}));
assert.equal(maSeries(warm).filter(p=>p.ts>=350).length,500);
console.log('MA250: daily/5m, 250-bar warmup, forming bar exclusion and unclipped range passed');
"""
        result=subprocess.run(['node','-e',script,str(source)],capture_output=True,text=True)
        self.assertEqual(result.returncode,0,result.stderr)

    def test_daily_extra_history_is_chart_only_and_causal(self):
        from full.structure_runtime import chart_daily_history
        from unittest.mock import patch
        from datetime import datetime,timedelta
        dates=[int((datetime(2020,1,1)+timedelta(days=i)).strftime('%Y%m%d')) for i in range(1000)]
        raw=[dict(date=day,open=10,high=11,low=9,close=10) for day in dates]
        base=[dict(ts=day*1000000+150000,open=10,high=11,low=9,close=10) for day in dates[-601:-1]]
        cutoff=dates[-1]*1000000+100000
        from types import SimpleNamespace
        with patch('full.market_data.get_provider',return_value=SimpleNamespace(daily_rows=lambda *args:raw)):
            history=chart_daily_history(base,dict(symbol='600000'),cutoff)
        self.assertEqual(len(history),850)
        self.assertLess(history[-1]['ts'],cutoff)
        self.assertEqual(history[-1]['ts'],base[-1]['ts'])
        self.assertEqual(len(base),600)
