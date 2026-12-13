"""Persist actionable diagnostics without storing request bodies or credentials."""
from datetime import datetime, timezone, timedelta
from threading import RLock
import re
from uuid import uuid4
from contextlib import closing
import json
import sqlite3

from rules_lab.paths import STATE, assert_write_allowed, canonical_sha

LOCK=RLock()


def database():
    file=assert_write_allowed(STATE/'status_reports/diagnostics.sqlite')
    file.parent.mkdir(parents=True,exist_ok=True)
    connection=sqlite3.connect(file,timeout=5)
    connection.execute('CREATE TABLE IF NOT EXISTS reports (id TEXT PRIMARY KEY, signature TEXT UNIQUE, data TEXT NOT NULL)')
    return connection


def entries(connection):
    return [json.loads(row[0]) for row in connection.execute('SELECT data FROM reports ORDER BY rowid DESC LIMIT 200')]


def safe_text(value):
    text=str(value)
    text=re.sub(r'https?://[^\s<>"\']+', '[地址已隐藏]', text)
    text=re.sub(r'\b(?:sk-|SEC)[A-Za-z0-9_-]{8,}', '[凭证已隐藏]', text)
    text=re.sub(r'(?i)(?:token|api[_ -]?key|secret|signature|authorization)\s*[:=]\s*[^\s,;]+', '[凭证已隐藏]', text)
    return text[:2000]


def issue(title, detail, *, source='', severity='error', missing=None, action=None, key=None, reopen=False):
    missing=[safe_text(v) for v in (missing or [])][:30]
    with LOCK, closing(database()) as connection, connection:
        connection.execute('BEGIN IMMEDIATE')
        fingerprint=safe_text(key or source+'|'+title+'|'+safe_text(detail)+'|'+canonical_sha(missing))
        stored=connection.execute('SELECT data FROM reports WHERE signature=?',(fingerprint,)).fetchone()
        existing=json.loads(stored[0]) if stored else None
        if existing:
            existing['count']+=1
            existing['last_at']=datetime.now(timezone(timedelta(hours=8))).isoformat(timespec='seconds')
            if reopen and existing['dismissed']:
                existing['dismissed'] = False
                existing['reopened_at_count'] = existing['count']
            result=existing
        else:
            result=dict(id=uuid4().hex,title=safe_text(title),detail=safe_text(detail),
                        source=source,severity=severity,missing=missing,
                        action=safe_text(action or '核对数据来源与配置，修正后重新运行；可复制本报告用于排查。'),
                        count=1,last_at=datetime.now(timezone(timedelta(hours=8))).isoformat(timespec='seconds'),dismissed=False)
        connection.execute('INSERT INTO reports(id,signature,data) VALUES(?,?,?) ON CONFLICT(signature) DO UPDATE SET data=excluded.data',
                           (result['id'],fingerprint,json.dumps(result,ensure_ascii=False)))
        connection.execute('DELETE FROM reports WHERE id NOT IN (SELECT id FROM reports ORDER BY rowid DESC LIMIT 200)')
        return result


def inspect(data, path, status=200):
    if not isinstance(data,dict):
        return None
    if path in ('/api/last_run','/api/review') and data.get('error')=='NO_RUN' and status<400:
        return None
    if path == '/api/pentacles/state' and status < 400 and data.get('analysis_status') == 'FAILED':
        return None
    if path=='/api/structure/snapshot' and data.get('snapshot'):
        snapshot=data['snapshot'];quality=snapshot.get('quality') or {}
        missing=[f"日线 {g['first_missing']}—{g['last_missing']} 缺{g['missing_days']}个交易日" for g in quality.get('daily_gaps',[])]
        if quality.get('daily_missing'):missing.append('本地日线缺失')
        if quality.get('minute_volume_missing'):missing.append(f"当前100根内有{quality['minute_volume_missing']}根分钟成交量缺失")
        if missing:
            return issue(str(snapshot.get('code'))+' 图表数据不完整','缺口处结构已断开，缺失量额不会补零或推算。',
                         source=path,severity='warning',missing=missing,
                         action='在通达信补齐所列历史日线、分钟数据后刷新图表。个股同时核对是否停牌，缺数区间无法确认新结构。')
    if status>=400 or data.get('ok') is False or data.get('error'):
        detail=data.get('error') or data.get('note') or data.get('reason') or '请求失败，请查看程序日志'
        return issue('操作未完成',detail,source=path,
                     missing=data.get('missing') if isinstance(data.get('missing'),list) else [],
                     reopen=path == '/api/trial/unified/select')
    if path=='/api/research/evaluate' and data.get('summary'):
        immature=[str(row.get('p_day')) for row in data.get('days',[]) if row.get('rank_ic_1d') is None]
        if immature:
            return issue('部分研究结果待核验','以下交易日尚无有效IC，可能缺少成熟标签、有效样本或因子差异。',
                         source=path,severity='warning',missing=immature,
                         action='查看逐日覆盖与已标注样本，补齐后续行情或扩大有效样本后重算。')
    if path=='/api/research/library':
        unavailable=[str(row.get('label') or row.get('name'))+' '+str(row.get('error') or '没有有效IC')
                     for row in data.get('rows',[]) if row.get('ok') is False or row.get('ic') is None]
        if unavailable:
            return issue('部分因子未取得有效结果','已完成的因子结果可以查看，以下因子需要继续核对。',
                         source=path,severity='warning',missing=unavailable,
                         action='核对逐因子的错误、样本与标签覆盖，再选择所需因子单独评估。')
    if path in ('/api/market_data/state','/api/data/import'):
        gaps=data.get('missing') or []
        sources=(data.get('gaps') or {}).get('sources') or {}
        for code,value in ((sources.get('tdx_daily') or {}).get('indices') or {}).items():
            if not value.get('has_target'):
                gaps=[*gaps,f"{code} 缺 {data.get('target_day')} 日线，当前截至 {value.get('latest') or '无'}"]
        for code,day in ((sources.get('tdx_minutes') or {}).get('indices') or {}).items():
            if not day or day<int(data.get('target_day') or 0):
                gaps=[*gaps,f"{code} 缺 {data.get('target_day')} 五分钟线，当前截至 {day or '无'}"]
        if data.get('configured') is False:
            gaps=[*gaps,'行情路径未配置或目录不可用']
        fatal=(data.get('state') or {}).get('fatal')
        if fatal:
            gaps=[*gaps,safe_text(fatal)]
        if gaps:
            missing=[str(v) for v in gaps] if isinstance(gaps,list) else [str(k)+' '+str(v) for k,v in gaps.items()] if isinstance(gaps,dict) else [str(gaps)]
            return issue('数据覆盖不完整','部分数据未就绪，相关功能可能无法计算。',source=path,severity='warning',
                         missing=missing,action='在数据源中补齐所列日期、代码或周期，再更新数据并重试。')
    return None


def remove_empty_state_errors():
    with LOCK, closing(database()) as connection, connection:
        for row in entries(connection):
            if row.get('source') in ('/api/last_run','/api/review') and row.get('detail')=='NO_RUN':
                connection.execute('DELETE FROM reports WHERE id=?',(row['id'],))


def install(app):
    from flask import jsonify, request
    remove_empty_state_errors()

    @app.route('/api/trial/status-reports',methods=['GET','POST'])
    def reports():
        with LOCK, closing(database()) as connection, connection:
            rows=entries(connection)
            if request.method=='POST':
                body=request.get_json(silent=True) or {}
                if isinstance(body.get('client'),dict):
                    value=body['client']
                    if not all(isinstance(value.get(k),str) and len(value[k])<=2000 for k in ('title','detail','source')):
                        return jsonify(ok=False,error='报告参数无效'),400
                    report=issue(value['title'],value['detail'],source=safe_text(value['source']))
                    return jsonify(ok=True,id=report['id'])
                match=next((r for r in rows if r['id']==body.get('id')),None)
                if not match:
                    return jsonify(ok=False,error='报告不存在'),404
                match['dismissed']=True
                connection.execute('UPDATE reports SET data=? WHERE id=?',(json.dumps(match,ensure_ascii=False),match['id']))
            return jsonify(ok=True,items=rows)

    @app.after_request
    def capture(response):
        if response.direct_passthrough or not request.path.startswith('/api/') or request.path.startswith('/api/trial/status-reports'):
            return response
        data=response.get_json(silent=True) if response.is_json else {}
        if response.status_code>=400 and not data:
            data=dict(error='服务返回 HTTP '+str(response.status_code)+'，请查看程序日志')
        try:
            report=inspect(data,request.path,response.status_code)
        except (OSError,sqlite3.Error):
            app.logger.exception('Status report could not be saved')
            return response
        if report:
            response.headers['X-Stargazer-Report']=report['id']
        return response
