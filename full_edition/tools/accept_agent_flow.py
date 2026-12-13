"""Candidate assistant tool loop acceptance with a deterministic fake model."""
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch,Mock
from uuid import uuid4
import importlib.util
import json
import os
import shutil
import sys
import time

runtime=Path(sys.argv[1]).resolve();report=Path(sys.argv[2]).resolve()
packaged=runtime/'stagazer_r/full_edition'
full=Path(__file__).resolve().parents[1] if '--source' in sys.argv else packaged
work=full/'_tmp'/('agent_flow_'+uuid4().hex);work.mkdir(parents=True)
classic=runtime/'_acceptance'/work.name/'stargazer_desktop/dist';(classic/'data').mkdir(parents=True)
for name in ('config.yaml','data/trade_plan.json','data/watchlist.json','data/tdx_root.txt'):
    target=classic/name;target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(runtime/'stargazer_desktop/dist'/name,target)
os.environ.update(STARGAZER_PROJECT_ROOT=str(runtime),STARGAZER_DATA_ROOT=str(classic/'data'),
    STARGAZER_DESKTOP_DIR=str(classic),STARGAZER_TDX_ROOT=(classic/'data/tdx_root.txt').read_text('utf8').strip(),
    STARGAZER_TRIAL_RULES_URL='http://127.0.0.1:1',RULES_LAB_STATE_DIR=str(work/'state'),
    STARGAZER_CONFIG_DIR=str(packaged/'data'),STARGAZER_MODELS_DIR=str(runtime/'stargazer_ml'))
shutil.copytree(packaged/'run/state/rules',work/'state/rules')
sys.path[:0]=[str(runtime/'stargazer_desktop'),str(full),str(runtime/'stargazer_ml/v5_hybrid/risk_r0_v1')]
import paths
paths.APP_DIR=str(classic);paths.FROZEN=True
import server,deepseek_api
from full import agent_workbench

queue=[];calls=[]
class Message:
    def __init__(self,tool=None,args='{}',content=None):
        self.content=content
        self.tool_calls=[SimpleNamespace(id=uuid4().hex,function=SimpleNamespace(name=tool,arguments=args))] if tool else None
    def model_dump(self,**kwargs):
        if not self.tool_calls:return dict(role='assistant',content=self.content)
        return dict(role='assistant',tool_calls=[dict(id=t.id,type='function',function=dict(name=t.function.name,arguments=t.function.arguments)) for t in self.tool_calls])
def fake_complete(*args,**kwargs):
    calls.append(kwargs)
    if not queue:raise AssertionError('Unexpected extra model call')
    item=queue.pop(0)
    if isinstance(item,Exception):raise item
    return SimpleNamespace(choices=[SimpleNamespace(message=item)])
deepseek_api.complete=fake_complete
service_file=full/'tools/desktop_trial_services.py' if '--source' in sys.argv else runtime/'desktop_trial_services.py'
spec=importlib.util.spec_from_file_location('agent_flow_services',service_file)
service=importlib.util.module_from_spec(spec);spec.loader.exec_module(service)
service.ROOT=runtime;service.FULL=full;service.DESKTOP=runtime/'stargazer_desktop';service.PROD_RUNTIME=classic;service.install_extensions(server)
from agent.brain import Brain
def run(message,*responses):
    queue[:]=responses;brain=Brain(fresh=True);reply=brain.chat(message);assert not queue
    return brain,reply

brain,reply=run('你好',Message(content='你好，今天需要核对什么？'));assert reply.startswith('你好')
actual_tools={}
for name,args in [('strategy_rules',{}),('strategy_knowledge',dict(query='绿盘 黄金 缠论')),
                  ('stock_check',dict(code='001388',cutoff=20261202150000)),
                  ('strategy_stock',dict(code='002275',cutoff=20261202150000)),
                  ('stock_golden_levels',dict(code='605258',cutoff=20261202150000)),
                  ('check_portfolio',{}),('workbench_context',{}),('research_evidence',{}),
                  ('stock_dossier',dict(code='002275'))]:
    result=brain._dispatch(name,args)
    assert not result.get('error'),(name,result)
    import chat_archive
    loaded=json.loads(chat_archive.tool_content(result,brain.archive))
    assert loaded.get('status')!='RESULT_ARCHIVED_NOT_LOADED',(name,'Tool result not usable by model')
    if result.get('contract')=='CURRENT_STRATEGY_FACTS_V1':
        assert loaded.get('facts'),(name,'Facts were archived but not loaded',len(json.dumps(result)))
    actual_tools[name]=result.get('contract') or result.get('rule_ref') or 'RETURNED'
    if name=='check_portfolio':
        assert all(not row.get('reason') and row.get('strategy',{}).get('contract')=='CURRENT_STRATEGY_FACTS_V1' for row in result['recorded_positions']),result
        assert all(row.get('strategy',{}).get('facts') for row in loaded['recorded_positions'])
batch=brain._dispatch('strategy_batch',dict(codes=['002275','001388'],cutoff=20261202150000))
assert batch.get('contract')=='STRATEGY_BATCH_V1' and all(row['status']=='KNOWN' for row in batch['results']),batch
assert json.loads(chat_archive.tool_content(batch,brain.archive)).get('contract')=='STRATEGY_BATCH_V1'
actual_tools['strategy_batch']='ACTUAL_LANGGRAPH_TWO_STOCKS'
for exception in (ModuleNotFoundError('SIMULATED_MISSING_DEPENDENCY'),RuntimeError('SIMULATED_SOURCE_CHANGED')):
    with patch.object(agent_workbench,'stock',side_effect=exception):
        failure=brain._dispatch('strategy_stock',dict(code='002275'))
        assert failure['status']=='UNKNOWN' and failure['report_id']
        assert brain.turn_trace[-1]['status']=='FAILED'
        assert not brain._dispatch('strategy_rules',{}).get('error')
with patch.object(agent_workbench,'stock',return_value=dict(status='UNKNOWN',code='002275')) as reader:
    brain,reply=run('检查一下002275的当前事实',Message('stock_check',json.dumps(dict(code='002275'))),Message(content='资料待核验。'))
    reader.assert_called_once_with(code='002275');assert reply=='资料待核验。'
with patch('full.trial_plan_chat.add_codes') as write:
    brain,reply=run('001330怎么样',Message('prepare_golden_plan',json.dumps(dict(codes=['001330']))),Message(content='没有修改计划。'))
    write.assert_not_called();assert '没有明确' in brain.messages[-2]['content']
    brain,reply=run('不要把001330加入计划',Message('prepare_golden_plan',json.dumps(dict(codes=['001330']))),Message(content='没有修改计划。'))
    write.assert_not_called()
with patch.object(agent_workbench,'propose',return_value=dict(status='HYPOTHESIS_ONLY',id='fixture')) as propose:
    run('请推荐规则调整建议',Message('research_proposal',json.dumps(dict(hypothesis='检验假设',baseline_ref='current@v3',evidence_ids=['fixture']))),Message(content='已保存待验证建议。'))
    propose.assert_called_once()
with patch.object(agent_workbench,'stock') as reader:
    brain,reply=run('检查一下002275的当前事实',Message('stock_check','{not json'),Message(content='参数有误，未执行工具。'))
    reader.assert_not_called();assert '参数格式无效' in brain.messages[-2]['content']
with patch('services.trade_add') as trade:
    brain,reply=run('聊聊近期市场',Message('record_trade','{}'),Message(content='没有登记成交。'))
    trade.assert_not_called();assert '参数格式无效' in brain.messages[-2]['content']

marker='STARGAZER_ARTIFACT_'+'a'*64
with patch('full.agent_artifacts.chart',return_value=dict(chat_marker=marker,id='a'*64)) as chart:
    brain,reply=run('请生成一张结构图',Message('structure_chart',json.dumps(dict(code='002275',period='5m'))),Message(content='结构图已生成。'))
    chart.assert_called_once_with(code='002275',period='5m')
    assert marker in reply and marker in brain.archive.read_text('utf8')
with patch('full.research_graph.run',return_value=dict(id='fixture',comparison={},coverage={})) as research:
    run('复盘最近三个月的模型选股',Message('cohort_research',json.dumps(dict(start_day=20260901,end_day=20261202))),Message(content='历史研究已完成，缺数已注明。'))
    research.assert_called_once()
with patch('full.agent_knowledge.search',return_value=dict(matches=[])) as knowledge:
    run('检索当前战法约定',Message('strategy_knowledge',json.dumps(dict(query='中枢确认'))),Message(content='尚未找到对应文档。'))
    knowledge.assert_called_once()

# Exercise the actual durable HTTP job and failure archiving without a paid provider.
queue[:]=[ValueError('SIMULATED_AI_TIMEOUT')];server._brain=None
client=server.app.test_client();response=client.post('/api/chat',json=dict(message='你好，请介绍自己'))
assert response.status_code==202
for _ in range(100):
    job=client.get('/api/trial/tasks/chat').json
    if job['status']!='RUNNING':break
    time.sleep(.03)
assert job['status']=='FAILED',job
session=client.get('/api/chat/session');assert session.status_code==200
assert '对话失败' in session.json['messages'][-1]['content']
# Resume a real Brain archive through the new HTTP navigation and continue its tool loop.
resumable=server.get_brain().archive
session_id=resumable.stem.removeprefix('chat_session_')
assert client.post('/api/trial/sessions',json=dict(action='new')).status_code==200
assert client.post('/api/trial/sessions',json=dict(action='select',id=session_id)).status_code==200
queue[:]=[Message(content='续聊验收回复')]
assert client.post('/api/chat',json=dict(message='你好，请继续上次的讨论')).status_code==202
for _ in range(200):
    job=client.get('/api/trial/tasks/chat').json
    if job['status']!='RUNNING':break
    time.sleep(.03)
assert job['status']=='SUCCEEDED',job
assert server.get_brain().archive==resumable
assert '续聊验收回复' in resumable.read_text('utf8')
server._brain=None
assert server.get_brain().archive==resumable
result=dict(ok=True,normal_chat=True,read_only_tools=True,question_and_negation_do_not_mutate=True,
    actual_unmocked_tools=actual_tools,tool_failure_preserves_rule_reader=True,
    real_brain_archive_resumed_and_continued=True,selected_session_survives_restart=True,
    chart_tool_and_archive_attachment=True,cohort_tool=True,knowledge_tool=True,
    explicit_research_proposal=True,malformed_tool_arguments_do_not_crash=True,unoffered_tools_rejected=True,
    failed_job_not_reported_success=True,failure_visible_in_session=True,paid_calls=0,real_messages=0)
(report/'agent_flow.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8');print(json.dumps(result,ensure_ascii=False))
