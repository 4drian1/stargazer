"""One durable assistant job, independent of the currently mounted page."""
from copy import deepcopy
from datetime import datetime
from pathlib import Path
from threading import RLock, Thread
from uuid import uuid4

from rules_lab.paths import STATE, atomic_write_json, read_json


def install(server):
    from flask import jsonify, request
    import chat_archive
    file=STATE/'background_tasks/chat.json'
    lock=RLock()
    state=read_json(file) if file.exists() else dict(status='IDLE')
    if state['status']=='RUNNING':
        state.update(status='INTERRUPTED',error='程序已重启，上一条任务中断；未自动重试模型请求')
        atomic_write_json(file,state)
    original_chat=server.app.view_functions['chat']
    original_session=server.app.view_functions['api_chat_session']
    server.app.config['STARGAZER_CHAT_BUSY']=lambda:state['status']=='RUNNING'

    def session():
        if not server._brain_lock.acquire(blocking=False):
            with lock:
                    return jsonify(dict(deepcopy(state.get('session') or dict(messages=[],session='')),ok=True,running=True))
        try:
            response=server.app.make_response(original_session())
            if response.status_code==200:
                with lock:
                    state['session']=response.get_json()
            return response
        finally:
            server._brain_lock.release()

    def start():
        body=request.get_json(silent=True) or {}
        if not isinstance(body.get('message'),str) or not body['message'].strip():
            return jsonify(ok=False,error='空消息'),400
        with lock:
            if state['status']=='RUNNING':
                if body==state.get('request'):
                    return jsonify(ok=True,id=state['id'],running=True),202
                return jsonify(ok=False,error='上一条对话仍在后台处理，请等待完成'),409
            # Read before starting the worker, so session GET never waits for AI.
            with server.app.test_request_context('/api/chat/session'):
                current=server.app.make_response(original_session()).get_json()
            message_count=len(server.get_brain().messages)
            state.clear()
            state.update(id=uuid4().hex,status='RUNNING',started_at=datetime.now().isoformat(),
                         session=current,request=body)
            state['session']['messages'].append(dict(role='user',content=body['message']))
            atomic_write_json(file,state)
            identifier=state['id']

        def work():
            try:
                with server.app.test_request_context('/api/chat',method='POST',json=body):
                    response=server.app.make_response(original_chat())
                    result=response.get_json()
                with server._brain_lock:
                    brain=server.get_brain()
                    # Plan replies bypass Brain.chat; archive them too.
                    if len(brain.messages)==message_count:
                        messages=[dict(role='user',content=body['message']),dict(role='assistant',content=result.get('reply') or result.get('error') or '任务已完成，请查看交易计划')]
                        brain.messages.extend(messages);chat_archive.append(brain.archive,messages)
                    elif result.get('reply') and (not brain.messages or brain.messages[-1].get('role')!='assistant'):
                        message=dict(role='assistant',content=result['reply'])
                        brain.messages.append(message);chat_archive.append(brain.archive,[message])
                    saved=dict(ok=True,session=brain.archive.stem,messages=[m for m in brain.messages[-20:] if m.get('role') in ('user','assistant') and m.get('content')])
                with lock:
                    state.update(status='SUCCEEDED' if response.status_code<400 and not str(result.get('reply','')).startswith('对话失败') else 'FAILED',
                                 result=result,http_status=response.status_code,session=saved,finished_at=datetime.now().isoformat(),
                                 tools=deepcopy(getattr(brain,'turn_trace',[])))
                    atomic_write_json(file,state)
                    if state['status']=='FAILED':
                        from full.status_reports import issue
                        issue('助手任务未完成',result.get('error') or result.get('reply') or '助手返回异常',source='/api/chat',key=state['id'])
            except Exception as exc:
                import traceback
                traceback.print_exc()
                with lock:
                    state.update(status='FAILED',error=f'助手任务失败（{type(exc).__name__}）',result=dict(reply=f'对话失败（{type(exc).__name__}）'),http_status=500)
                    atomic_write_json(file,state)
                    from full.status_reports import issue
                    issue('助手任务失败',str(exc),source='/api/chat',key=state['id'])
        Thread(target=work,daemon=True,name='trial-assistant-chat').start()
        return jsonify(ok=True,id=identifier,running=True),202

    @server.app.get('/api/trial/tasks/chat')
    def task_state():
        with lock:
            value={k:deepcopy(v) for k,v in state.items() if k not in ('session','request')}
            brain=getattr(server,'_brain',None)
            if state['status']=='RUNNING':
                value['tools']=deepcopy(getattr(brain,'turn_trace',[]))
            value['current_session']=bool(brain and brain.archive.stem==(state.get('session') or {}).get('session'))
            return jsonify(value)

    def session_guard():
        with lock:
            if request.method=='POST' and state['status']=='RUNNING':
                return jsonify(ok=False,error='助手任务仍在后台运行，请完成后再新建会话'),409
        return session()

    server.app.view_functions['chat']=start
    server.app.view_functions['api_chat_session']=session_guard


def install_operations(app, *, paths=None, state_route='/api/trial/tasks/operation'):
    """Keep long research, import and replay operations alive after navigation."""
    from flask import jsonify, request
    from rules_lab.paths import STATE
    store=STATE/'background_tasks'
    lock=RLock()
    states={}
    paths=paths or {'/api/run','/api/research/library','/api/research/mine','/api/research/evaluate','/api/data/import'}
    for route in list(app.url_map.iter_rules()):
        if route.rule not in paths or 'POST' not in route.methods:
            continue
        name=route.endpoint
        original=app.view_functions[name]
        path=route.rule
        file=store/(name+'.json')
        state=read_json(file) if file.exists() else dict(status='IDLE',path=path)
        if state['status']=='RUNNING':
            state.update(status='INTERRUPTED',error='程序已重启，任务中断；未自动重跑')
            atomic_write_json(file,state)
        states[path]=state
        def start(original=original,path=path,file=file,state=state):
            body=request.get_json(silent=True) or {}
            with lock:
                if state['status']=='RUNNING':
                    return jsonify(ok=False,error='此操作仍在后台运行，请等待'),409
                state.clear();state.update(id=uuid4().hex,status='RUNNING',path=path,started_at=datetime.now().isoformat())
                atomic_write_json(file,state)
                identifier=state['id']
            def work():
                try:
                    with app.test_request_context(path,method='POST',json=body):
                        response=app.make_response(original())
                        result=response.get_json()
                    with lock:
                        state.update(status='SUCCEEDED' if response.status_code<400 and result.get('ok') is not False else 'FAILED',
                                     result=result,http_status=response.status_code,finished_at=datetime.now().isoformat())
                        atomic_write_json(file,state)
                        from full.status_reports import inspect
                        inspect(result,path,response.status_code)
                except Exception as exc:
                    import traceback
                    traceback.print_exc()
                    with lock:
                        state.update(status='FAILED',error=f'后台任务失败（{type(exc).__name__}）',http_status=500,
                                     result=dict(ok=False,error=f'后台任务失败（{type(exc).__name__}）'))
                        atomic_write_json(file,state)
                        from full.status_reports import issue
                        issue('后台任务失败',str(exc),source=path,key=state['id'])
            Thread(target=work,daemon=True,name='trial-'+name).start()
            return jsonify(ok=True,id=identifier,running=True),202
        app.view_functions[name]=start

    @app.get(state_route)
    def operation_state():
        with lock:
            if request.args.get('path'):
                return jsonify(deepcopy(states.get(request.args['path'],dict(status='IDLE'))))
            return jsonify(tasks=[{k:deepcopy(v) for k,v in s.items() if k!='result'} for s in states.values()])
