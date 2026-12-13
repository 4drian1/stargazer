from pathlib import Path
import subprocess
import unittest


class BackgroundNotice(unittest.TestCase):
    def test_research_banner_does_not_accumulate_and_clears_when_finished(self):
        script=r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert');let interval,tasks=[{path:'/api/research/evaluate',status:'RUNNING'}];
const status={textContent:'',setAttribute(){}};
const c={window:{fetch:async()=>({json:async()=>({tasks})}),dispatchEvent(){}},location:{pathname:'/trial-module/review',href:'http://localhost/'},document:{createElement:()=>status,addEventListener(){}},setInterval:fn=>interval=fn,setTimeout(){},Date,CustomEvent:class{}};
vm.createContext(c);vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),c);
(async()=>{await new Promise(r=>setImmediate(r));const first=status.textContent;assert(first.includes('因子评估'));await interval();await interval();assert.equal(status.textContent,first);tasks=[];await interval();assert.equal(status.textContent,'');})().catch(e=>{console.error(e);process.exitCode=1});
"""
        source=Path(__file__).resolve().parents[1]/'full/static/background.js'
        result=subprocess.run(['node','-e',script,str(source)],capture_output=True,text=True)
        self.assertEqual(result.returncode,0,result.stderr)

    def test_old_success_is_silent_and_new_completion_expires(self):
        script=r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const source=fs.readFileSync(process.argv[1],'utf8');
let clock=0,job={id:'old',status:'SUCCEEDED'},interval;
const status={textContent:'',setAttribute(){}};
const context={window:{fetch:async url=>({json:async()=>url.includes('/tasks/chat')?job:{tasks:[]}}),dispatchEvent(){}},
 location:{pathname:'/',href:'http://localhost/'},document:{createElement:()=>status,addEventListener(){}},
 setInterval:fn=>interval=fn,setTimeout(){},Date:{now:()=>clock},CustomEvent:class{}};
vm.createContext(context);vm.runInContext(source,context);
const flush=()=>new Promise(resolve=>setImmediate(resolve));
(async()=>{
 await flush();assert.equal(status.textContent,'');
 job={id:'new',status:'RUNNING'};await interval();assert(status.textContent.includes('后台处理'));
 job={id:'new',status:'SUCCEEDED'};await interval();assert(status.textContent.includes('已完成'));
 clock=6000;await interval();assert.equal(status.textContent,'');await interval();assert.equal(status.textContent,'');
 job={id:'failure',status:'FAILED',error:'工具失败'};await interval();assert.equal(status.textContent,'工具失败');
 clock=15000;await interval();assert.equal(status.textContent,'');
})().catch(error=>{console.error(error);process.exitCode=1});
"""
        source=Path(__file__).resolve().parents[1]/'full/static/background.js'
        result=subprocess.run(['node','-e',script,str(source)],capture_output=True,text=True)
        self.assertEqual(result.returncode,0,result.stderr)
