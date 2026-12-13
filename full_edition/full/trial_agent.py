"""Candidate-only integration: the original installed assistant is untouched."""
import json
from pathlib import Path
import re
from time import perf_counter
from uuid import uuid4


def authorizes(message, name):
    if re.search(r'不要|不需要|别|取消|能否|可否|是否|能不能|可不可以|[？?]|吗',message):
        return False
    patterns={
        'prepare_golden_plan':r'(加入|添加|纳入|加到|加进).*计划',
        'research_proposal':r'(制定|调整|提出|生成|保存|推荐|研究).*(战法|策略|规则|建议)',
        'wl_add_watch':r'(加入|添加|纳入).*观察',
        'wl_add_position':r'登记.*持仓',
        'wl_remove':r'(移除|删除).*(观察|持仓)',
        'record_trade':r'(我|已经|已).*(买入了|卖出了|买了|卖了|成交|清仓了)',
    }
    return bool(re.search(patterns[name],message))


def install(server):
    from agent import brain
    from full import agent_workbench as work
    import golden_stock_analysis as golden
    import conversation_plans

    handbook = Path(__file__).with_name('current_strategy.md').read_text(encoding='utf-8')
    brain.load_system_prompt = lambda cfg: handbook
    original_dispatch = brain.Brain._dispatch
    original_chat = brain.Brain.chat
    original_remember = brain.Brain._remember_golden
    original_view = conversation_plans.tool_view
    original_render = golden.render_stock_golden_map
    original_slash = server.handle_slash
    import deepseek_api
    import chat_archive
    original_tool_content=chat_archive.tool_content
    def compact_row(row):
        value={k:v for k,v in row.items() if not isinstance(v,(dict,list))}
        for key in ('boards','board_codes'):
            if key in row:value[key]=row[key]
        binding=row.get('rule_binding')
        if binding:
            value['rule_binding']={k:binding.get(k) for k in ('rule_ref','day','available_at','sha256')}
            value['rule_binding']['zones']=[{k:z.get(k) for k in ('lower','upper','node')} for z in binding.get('zones',[])]
        return value
    def compact_fact(value):
        def bands(rows):
            return [{k:b.get(k) for k in ('lower','upper','independent_groups','known_at','frozen_day')} for b in rows]
        positions=value.get('positions') or {}
        market=value.get('market') or {}
        market_positions=market.get('positions') or {}
        return dict(contract=value['contract'],code=value['code'],cutoff=value['cutoff'],
                    data_through=value['data_through'],snapshot_sha=value['snapshot_sha'],
                    evidence_id=value.get('evidence_id'),facts=value['facts'],quote=value['quote'],
                    daily_qualification={k:v for k,v in (value.get('daily_qualification') or {}).items() if k!='structural_reference'},
                    structure=dict(status=value['structure']['status'],segments_count=value['structure']['segments_count'],
                                   centers=bands(value['structure']['centers']),periods=value['structure']['periods'],
                                   pending=value['structure']['pending'],input_gaps=value['structure']['input_gaps'][-5:]),
                    positions=dict(support=bands([positions['support']]) if positions.get('support') else [],
                                   pressure=bands([positions['pressure']]) if positions.get('pressure') else [],inside=bands(positions.get('inside',[]))),
                    events=value['events'][-5:],state=value['state'],evidence_link=value['evidence_link'],
                    execution_map={k:v for k,v in value['execution_map'].items() if k!='bands'},
                    display_map=value['display_map'],limitations=value['limitations'],
                    market={**{k:v for k,v in market.items() if k!='positions'},
                            'support':bands([market_positions['support']]) if market_positions.get('support') else [],
                            'pressure':bands([market_positions['pressure']]) if market_positions.get('pressure') else []})
    def tool_content(result,file):
        if isinstance(result,dict) and (result.get('contract') in ('CURRENT_STRATEGY_FACTS_V1','WORKBENCH_V1','STRATEGY_BATCH_V1') or 'recorded_positions' in result and isinstance(result['recorded_positions'],list)):
            import assistant_workflow
            raw=json.dumps(result,ensure_ascii=False,default=str,allow_nan=False)
            if len(raw)>10000:
                evidence=assistant_workflow.store('tool_evidence',dict(session=file.stem,result=json.loads(raw)))
                if result.get('contract')=='CURRENT_STRATEGY_FACTS_V1':
                    summary=compact_fact(result)
                elif result.get('contract')=='WORKBENCH_V1':
                    plan=result['confirmed_plan']
                    summary=dict(result,watch=[compact_row(r) for r in result['watch']],
                                 confirmed_plan=dict(plan,stocks=[compact_row(r) for r in plan.get('stocks') or []]),
                                 recorded_positions=dict(result['recorded_positions'],positions=[compact_row(r) for r in result['recorded_positions'].get('positions',[])]))
                elif result.get('contract')=='STRATEGY_BATCH_V1':
                    summary=result
                else:
                    summary=dict(result,recorded_positions=[dict(row,strategy=compact_fact(row['strategy'])) if row.get('strategy') else row for row in result['recorded_positions']])
                return assistant_workflow.encoded(dict(summary,evidence_id=evidence['id'],detail_notice='现行事实摘要已载入，完整来源与端点证据保存在本地。')).decode()
        return original_tool_content(result,file)
    chat_archive.tool_content=tool_content
    original_complete=deepseek_api.complete
    def checked_complete(*args,**kwargs):
        reply=original_complete(*args,**kwargs)
        offered=kwargs.get('tools')
        messages=args[1] if len(args)>1 else kwargs.get('messages')
        if offered and messages and messages[0].get('content')==handbook:
            allowed={t['function']['name'] for t in offered}
            for call in reply.choices[0].message.tool_calls or []:
                try:
                    value=json.loads(call.function.arguments or '{}')
                    if not isinstance(value,dict) or call.function.name not in allowed:
                        raise ValueError('未提供的工具或参数不是对象')
                except (ValueError,TypeError):
                    call.function.arguments=json.dumps({'_invalid_arguments':True})
        return reply
    deepseek_api.complete=checked_complete

    def render(result, **kwargs):
        if result.get('contract') != 'CURRENT_STRATEGY_FACTS_V1':
            return original_render(result, **kwargs)
        lines = [f"{result['code']} · 截止 {result['cutoff']} · 数据截至 {result['data_through']}"]
        lines += list(result['facts'].values())
        lines += ['图表参考版本：'+str(result['display_map'].get('version')),
                  '执行绑定与图表参考分列，图表不会改写原计划。',
                  '证据：'+result['snapshot_sha']]
        return '\n\n'.join(lines)

    golden.render_stock_golden_map = render
    def current_slash(message, cfg):
        parts=message.split()
        command=parts[0].lower()
        try:
            if command == '/quote':
                return dict(text=render(work.stock(parts[1])) if len(parts)>1 else '请输入 /quote 六位股票代码')
            if command == '/check':
                current=work.context(cfg)
                lines=[work.render_context(current)]
                for p in current['recorded_positions'].get('positions',[]):
                    try:
                        lines.append(render(work.stock(p['code'])))
                    except (ValueError,OSError,KeyError,TypeError):
                        lines.append(p['code']+'：当前行情或结构缺数，不能判定。')
                return dict(text='\n\n'.join(lines))
            if command in ('/scan','/score'):
                return dict(text='请在交易计划运行现行盘后选股；单股核对可用 /quote 代码，模型分析请明确指定Tarot或Pyxis。')
            if command in ('/watch','/pos'):
                if len(parts)<(2 if command=='/watch' else 6) or not re.fullmatch(r'\d{6}',parts[1]):
                    return dict(text='请输入完整命令与六位股票代码；登记持仓还需名称、价格、日期与原记录字段。',error=True)
                result=original_slash(message,cfg)
                if result.get('error'):
                    return result
                return dict(text=('观察登记已处理；规则触发仍需有效的当前绑定与同源行情，请在观察名单核对。' if command=='/watch' else '持仓登记已处理；请在持仓页核对记录，并用现行结构事实检查，不代表自动执行交易。'))
            if command not in ('/buy','/sell','/del','/flow','/news','/model'):
                return dict(text='可用命令：/quote 代码、/check、/watch 代码、/news、/flow。计划与研究建议可直接用中文描述。')
            return original_slash(message,cfg)
        except (ValueError,OSError,KeyError,TypeError) as exc:
            return dict(text='当前事实读取失败：'+str(exc),error=True)
    server.handle_slash=current_slash
    golden.stock_golden_levels = work.stock
    golden.stock_golden_maps = lambda codes: {c:work.stock(c) for c in codes}
    brain.stock_golden_levels = work.stock
    brain.Brain._remember_golden = lambda self, value: value if value.get('contract') == 'CURRENT_STRATEGY_FACTS_V1' else original_remember(self,value)
    conversation_plans.tool_view = lambda value: value if value.get('contract') in ('CURRENT_STRATEGY_FACTS_V1','WORKBENCH_V1') else original_view(value)

    def execute(self, name, args):
        if not isinstance(args,dict) or args.get('_invalid_arguments'):
            return dict(error='工具参数格式无效或工具未开放，未执行操作。')
        if name in ('prepare_golden_plan','research_proposal','wl_add_watch','wl_add_position','wl_remove','record_trade'):
            if not authorizes(getattr(self,'current_user_input',''),name):
                return dict(error='本轮没有明确的操作指令，未修改本地记录；请用户明确提出需要执行的操作。')
        if name in ('stock_golden_levels','stock_check','strategy_stock'):
            return work.stock(**args)
        if name == 'structure_chart':
            from full.agent_artifacts import chart
            result=chart(**args)
            self.turn_artifacts.append(result['chat_marker'])
            return result
        if name == 'cohort_research':
            from full.research_graph import run
            return run(**args)
        if name == 'strategy_knowledge':
            from full.agent_knowledge import search
            return search(**args)
        if name == 'strategy_batch':
            from full.agent_batch import run
            result=run(self.cfg,**args)
            for row in result['results']:
                if row.get('chart'):
                    self.turn_artifacts.append(row['chart']['chat_marker'])
            return dict(result,request={k:v for k,v in result['request'].items() if k not in ('source_manifest','provider_config')},
                        results=[dict(row,facts=compact_fact(row['facts']),previous={k:v for k,v in (row.get('previous') or {}).items() if k in ('cutoff','data_through','facts','snapshot_sha')}) if row.get('facts') else row for row in result['results']])
        if name == 'workbench_context':
            return work.context(self.cfg)
        if name == 'strategy_rules':
            return work.current_rules()
        if name == 'research_evidence':
            evidence=[]
            for item in work.evidence():
                data=item['data']
                summary={k:data[k] for k in ('expr','p_day','rule_ref','day','summary','comparison','coverage','limitations') if k in data}
                summary['rows_n']=len(data.get('rows') or [])
                evidence.append(dict(id=item['id'],path=item['path'],summary=summary,limitations=item['limitations']))
            return dict(evidence=evidence,proposals=[{k:p[k] for k in ('id','hypothesis','baseline_ref','changes','status','validation')} for p in work.proposals()])
        if name == 'stock_dossier':
            result=work.dossier(**args)
            return dict(result,records=[{k:v for k,v in row.items() if k not in ('execution_map','events')} for row in result['records']])
        if name == 'research_proposal':
            return work.propose(**args)
        if name == 'prepare_golden_plan':
            from full.trial_plan_chat import add_codes
            codes = args.get('codes') or []
            if not codes:
                return dict(reply='请提供要加入当前待确认计划的六位股票代码。')
            if args.get('profile'):
                return dict(reply='旧组合票数参数已弃用，请在策略规则中修改现行条件。未修改计划。')
            result = add_codes('请把'+'、'.join(codes)+'加入计划')
            self.last_plan_result = result
            return result
        if name == 'check_portfolio':
            import services
            positions = services.portfolio_positions(self.cfg)
            result = []
            for p in positions.get('positions', []):
                try:
                    result.append(dict(position=p, strategy=work.stock(p['code'])))
                except (ValueError,OSError,KeyError,TypeError) as exc:
                    result.append(dict(position=p, status='UNKNOWN', reason=str(exc)))
            return dict(recorded_positions=result, cash=None, sellable_shares=None,
                        scope='登记持仓及现行结构事实，不是券商实时账户或旧巡检止损建议。')
        if name == 'scan_sector_rules':
            from full import unified_live
            draft = unified_live.latest()
            rows = [r for r in (draft or {}).get('rows', []) if args['board_name'] in r.get('boards', [])]
            return dict(status='CURRENT_FROZEN_SELECTION_ONLY', board=args['board_name'],
                        data_date=(draft or {}).get('p_day'), rule_ref=(draft or {}).get('rule_ref'),
                        rows=rows[:args.get('top',5)], total=len(rows),
                        note='读取本次冻结名单，不是新扫描；需要更新时在交易计划运行盘后选股。未修改规则。')
        return original_dispatch(self, name, args)

    def dispatch(self,name,args):
        started=perf_counter()
        record=dict(tool=name,status='RUNNING')
        if hasattr(self,'turn_trace'):
            self.turn_trace.append(record)
        try:
            value=execute(self,name,args)
            record['status']='TOOL_ERROR' if isinstance(value,dict) and value.get('error') else 'RETURNED'
            if record['status']=='TOOL_ERROR':
                from full.status_reports import issue
                issue('助手工具未完成',value['error'],source=name)
            return value
        except Exception as exc:
            record['status']='FAILED'
            import logging
            logging.exception('Assistant tool failed: %s', name)
            from full.status_reports import issue
            report=issue('助手工具执行失败',str(exc),source=name,
                         action='查看错误详情。可继续读取当前规则和研究证据，修正依赖或补齐数据后重试该工具。')
            return dict(status='UNKNOWN', error=report['detail'], tool=name,report_id=report['id'],
                        error_type=type(exc).__name__,
                        next_action='核对工具错误与数据来源。可继续调用strategy_rules、strategy_knowledge和research_evidence读取独立证据。')
        finally:
            record['seconds']=round(perf_counter()-started,4)
    brain.Brain._dispatch = dispatch

    def chat(self, user_input, on_tool=None):
        self.current_user_input=user_input
        self.turn_artifacts=[]
        self.turn_trace=[]
        if self.messages and self.messages[0].get('role') == 'system':
            self.messages[0]['content'] = handbook
        from rules_lab.paths import STATE,atomic_write_json,canonical_sha
        trace_id=uuid4().hex
        started=perf_counter()
        status='FAILED'
        try:
            answer=original_chat(self, user_input, on_tool)
            status='RETURNED'
        finally:
            atomic_write_json(STATE/'agent_runs'/(trace_id+'.json'),dict(id=trace_id,status=status,
                request_sha=canonical_sha(user_input),seconds=round(perf_counter()-started,4),tools=self.turn_trace))
        if self.turn_artifacts:
            marker='\n'.join(dict.fromkeys(self.turn_artifacts))
            answer+='\n\n'+marker
            import chat_archive
            attachment=dict(role='assistant',content=marker)
            self.messages.append(attachment)
            chat_archive.append(self.archive,[attachment])
        return answer
    brain.Brain.chat = chat

    descriptions = {
        'stock_golden_levels':'读取现行黄金强共振、执行冻结绑定、缠论结构与数据截止；不使用旧观察区计算。',
        'stock_check':'现行单股战法事实，日线资格、结构、强共振与量价；缺数如实标记。',
        'scan_sector_rules':'读取当前冻结名单内的指定板块；不是新扫描，不修改计划。',
        'check_portfolio':'读取登记持仓和现行结构事实，券商资金和可卖数量未接入。',
        'prepare_golden_plan':'将明确指定的股票加入当前观察日待确认草案；不自动确认，不支持旧票数组合。'}
    for tool in brain.TOOLS:
        fn = tool['function']
        if fn['name'] in descriptions:
            fn['description'] = descriptions[fn['name']]
            if fn['name'] == 'prepare_golden_plan':
                fn['parameters'] = dict(type='object', properties=dict(codes=dict(type='array',items=dict(type='string'))), required=['codes'])
    for name, desc, props, required in [
        ('strategy_rules','读取当前启用的冻结规则全文、版本与战法约定，不依赖单股行情计算。',{},[]),
        ('strategy_batch','按相同截止批量核对观察名单、持仓、正式计划或指定代码，逐股保存进度，支持配图及前次事实对照。',
         dict(scope=dict(type='string',enum=['watch','positions','plan']),codes=dict(type='array',items=dict(type='string')),
              cutoff=dict(type='integer'),charts=dict(type='boolean')),[]),
        ('structure_chart','按指定截止生成分型、笔、线段、中枢和黄金强共振图，保存聊天附件。',
         dict(code=dict(type='string'),period=dict(type='string',enum=['1d','5m']),cutoff=dict(type='integer'),
              layers=dict(type='array',items=dict(type='string')),count=dict(type='integer')),['code']),
        ('cohort_research','在现有LangGraph中批量复盘指定日期范围的历史模型选股并保存研究报告，包含未成熟、缺数与对照统计。',
         dict(start_day=dict(type='integer'),end_day=dict(type='integer'),asof_day=dict(type='integer'),
              model_only=dict(type='boolean'),archive_ids=dict(type='array',items=dict(type='string')),experiment=dict(type='object')),['start_day','end_day']),
        ('strategy_knowledge','检索项目战法文档与已配置原文知识目录，返回原文片段、文件名和行号。',dict(query=dict(type='string')),['query']),
        ('strategy_stock','读取单股现行战法与同截止指数事实，解释触发、未触发或缺数。',dict(code=dict(type='string'),cutoff=dict(type='integer')),['code']),
        ('workbench_context','读取当前草案、已确认计划、登记持仓、后台任务。',{},[]),
        ('stock_dossier','查询该股最近30次本地事实核对，比较当时截止、规则绑定、结构与事件，不事后改写。',dict(code=dict(type='string')),['code']),
        ('research_evidence','读取本地已完成的因子挖掘、研究和历史回放证据，列出缺失验证。',{},[]),
        ('research_proposal','用户明确要求制定或调整战法时保存研究建议；不发布、不启用、不改模型。',
         dict(hypothesis=dict(type='string'),baseline_ref=dict(type='string'),evidence_ids=dict(type='array',items=dict(type='string')),changes=dict(type='object')),['hypothesis','baseline_ref','evidence_ids'])]:
        brain.TOOLS.append(dict(type='function',function=dict(name=name,description=desc,
            parameters=dict(type='object',properties=props,required=required))))
    work.install(server.app, server.get_cfg)
