"""Pending segment chains must not be presented as absence of a market structure."""
from pathlib import Path
import subprocess
import unittest


class CenterDisplayEvidence(unittest.TestCase):
    def test_discontinuous_segments_and_pending_endpoint_are_explained(self):
        source=Path(__file__).resolve().parents[1]/'full/static/structure.js'
        script=r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const source=fs.readFileSync(process.argv[1],'utf8').replace('const root =','window.__centerEvidence=centerEvidence; const root =');
const context={window:{},document:{getElementById:()=>null}};vm.createContext(context);vm.runInContext(source,context);
const describe=context.window.__centerEvidence;
const segments=Array.from({length:12},(_,i)=>({chain_key:[0,Math.floor(i/2)]}));
const pending={segments,current_chain:[0,14],pending:[{chain_key:[0,14],candidates:{a:'OLD_DIRECTION_RESUMED',b:'WAIT_OPPOSING_END_ORDER'}}]};
const text=describe(pending);
assert(text.includes('线段12条'));assert(text.includes('最多2条'));
assert(text.includes('不能跨断链'));assert(text.includes('反向端点顺序待确认'));
assert(text.includes('不等于认定该股不存在中枢'));
pending.pending.unshift({chain_key:[0,0],candidates:{a:'CROSS_BOUNDARY_OWNERSHIP_UNRESOLVED'}});
assert.equal(describe(pending),text,'old chain must not overwrite the current pending reason');
assert(describe({segments:[],pending:[]}).includes('最多0条'));
assert(describe({segments:[{chain_key:[0,0]},{chain_key:[0,0]},{chain_key:[0,0]}]}).includes('仍须满足同级重叠'));
"""
        result=subprocess.run(['node','-e',script,str(source)],capture_output=True,text=True)
        self.assertEqual(result.returncode,0,result.stderr)
