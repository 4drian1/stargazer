"""Conversation navigation over existing append-only chat archives."""
import json
import re
from pathlib import Path

from rules_lab.paths import STATE, atomic_write_json, read_json


def install(server):
    from flask import jsonify, request
    import assistant_workflow as workflow
    import chat_archive
    original_open=chat_archive.open_session

    def open_session(system, fresh=False):
        pointer=STATE/'chat_sessions/active.json'
        if not fresh and pointer.exists():
            identifier=read_json(pointer).get('id')
            try:
                file=locate(identifier)
                if file.parent!=root()/'history/trash':
                    return file,[system]+[r for r in records(file) if r.get('role')!='system']
            except ValueError:
                pass
        file,rows=original_open(system,fresh=fresh)
        atomic_write_json(pointer,dict(id=file.stem.removeprefix('chat_session_')))
        return file,rows
    chat_archive.open_session=open_session

    def root():
        return workflow.root()

    def locate(identifier):
        if not isinstance(identifier, str) or not re.fullmatch(r'[a-f0-9]{32}', identifier):
            raise ValueError('对话编号无效')
        for folder in (root(), root()/'history', root()/'history/trash'):
            path = folder/('chat_session_'+identifier+'.jsonl')
            if path.is_file() and not path.is_symlink() and path.resolve().is_relative_to(root().resolve()):
                return path
        raise ValueError('对话不存在')

    def records(file):
        return [json.loads(line) for line in file.read_text(encoding='utf-8').splitlines() if line.strip()]

    def view(identifier=None):
        brain = getattr(server,'_brain',None)
        metadata = STATE/'chat_sessions/titles.json'
        titles = read_json(metadata) if metadata.exists() else {}
        items = []
        for folder in (root(), root()/'history', root()/'history/trash'):
            for file in folder.glob('chat_session_*.jsonl'):
                ident = file.stem.removeprefix('chat_session_')
                if not re.fullmatch(r'[a-f0-9]{32}', ident) or file.is_symlink():
                    continue
                error = None
                try:
                    rows = records(file)
                except (ValueError, OSError) as exc:
                    rows = []
                    error = '记录无法读取（'+type(exc).__name__+'）'
                messages = [r for r in rows if r.get('role') in ('user','assistant') and r.get('content')]
                title = titles.get(ident) or next((r['content'][:40] for r in messages if r['role']=='user'), '新对话')
                items.append(dict(id=ident, title=title, updated_at=file.stat().st_mtime,
                                  preview=messages[-1]['content'][:80] if messages else '',
                                  messages_n=len(messages), active=bool(brain and file==brain.archive), error=error,
                                  archived=folder==root()/'history', deleted=folder==root()/'history/trash'))
        result = dict(ok=True, items=sorted(items,key=lambda r:r['updated_at'],reverse=True),
                      active=brain.archive.stem.removeprefix('chat_session_') if brain else None)
        if identifier:
            result['messages'] = [r for r in records(locate(identifier))
                                  if r.get('role') in ('user','assistant') and r.get('content')]
        return result

    @server.app.route('/api/trial/sessions', methods=['GET','POST'])
    def sessions():
        if request.method=='GET':
            try:
                with workflow.LOCK:
                    return jsonify(view(request.args.get('id')))
            except (ValueError,OSError,TypeError,KeyError) as exc:
                return jsonify(ok=False,error=str(exc)),400
        if not server._brain_lock.acquire(blocking=False):
            return jsonify(ok=False,error='助手任务正在运行，完成后可切换或管理对话'),409
        try:
            with workflow.LOCK:
                task = server.app.config.get('STARGAZER_CHAT_BUSY')
                if task and task():
                    return jsonify(ok=False,error='助手任务正在运行，完成后可切换或管理对话'),409
                body = request.get_json(silent=True) or {}
                action = body.get('action')
                brain = server.get_brain()
                if action=='new':
                    from agent.brain import Brain
                    server._brain=Brain(fresh=True)
                else:
                    file = locate(body.get('id'))
                    if action=='select':
                        if file.parent==root()/'history/trash':
                            raise ValueError('请先从回收站恢复对话')
                        rows=records(file)
                        policy=Path(__file__).with_name('current_strategy.md').read_text(encoding='utf-8')
                        from agent.brain import Brain
                        resumed=Brain()
                        resumed.archive=file
                        resumed.messages=[dict(role='system',content=policy)]+[r for r in rows if r.get('role')!='system']
                        server._brain=resumed
                    elif action=='rename':
                        title=body.get('title')
                        if not isinstance(title,str) or not 1<=len(title.strip())<=80:
                            raise ValueError('对话标题为1至80个字符')
                        metadata=STATE/'chat_sessions/titles.json'
                        titles=read_json(metadata) if metadata.exists() else {}
                        titles[body['id']]=title.strip()
                        atomic_write_json(metadata,titles)
                    elif action in ('archive','restore','delete'):
                        if file==brain.archive:
                            raise ValueError('请先切换到其他对话，再管理当前对话')
                        folder=root()/('history/trash' if action=='delete' else 'history' if action=='archive' else '')
                        target=folder/file.name
                        if target!=file:
                            folder.mkdir(parents=True,exist_ok=True)
                            if target.exists():
                                raise ValueError('目标已存在，请刷新对话列表')
                            file.rename(target)
                    else:
                        raise ValueError('对话操作无效')
                atomic_write_json(STATE/'chat_sessions/active.json',dict(id=server.get_brain().archive.stem.removeprefix('chat_session_')))
                return jsonify(view())
        except (ValueError,OSError,TypeError,KeyError,AttributeError) as exc:
            return jsonify(ok=False,error=str(exc)),400
        finally:
            server._brain_lock.release()
