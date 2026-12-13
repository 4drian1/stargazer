"""Chart display preferences, independent from annotations and execution bindings."""
from datetime import datetime
import re
from threading import RLock

from rules_lab.paths import STATE, atomic_write_json, canonical_sha, read_json

LOCK=RLock()
LAYERS={'golden','center','fractals','pens','segments','ma250'}


def save(key,value):
    if not isinstance(key,str) or len(key)>180 or not re.fullmatch(r'.+:(\d{6}|SSE|SZSE|CYB|STAR50)',key):
        raise ValueError('图表工作区无效')
    if not isinstance(value,dict) or set(value)!={'period','count','offset','cutoff','toggles'}:
        raise ValueError('图表设置无效')
    if (value['period'] not in ('1d','5m') or type(value['count']) is not int or not 20<=value['count']<=500
            or type(value['offset']) is not int or not 0<=value['offset']<=100000
            or not isinstance(value['toggles'],list) or any(v not in LAYERS for v in value['toggles'])):
        raise ValueError('图表设置无效')
    if value['cutoff']:
        datetime.fromisoformat(value['cutoff'])
    with LOCK:
        atomic_write_json(STATE/'chart_views'/(canonical_sha(key)+'.json'),dict(key=key,value=value))


def install(app):
    from flask import jsonify,request
    @app.route('/api/trial/chart-views',methods=['GET','POST'])
    def chart_views():
        try:
            if request.method=='GET':
                rows=[read_json(p) for p in sorted((STATE/'chart_views').glob('*.json'),key=lambda p:p.stat().st_mtime)[-200:]]
                return jsonify(ok=True,views=[[r['key'],r['value']] for r in rows])
            body=request.get_json(silent=True) or {}
            save(body.get('key'),body.get('value'))
            return jsonify(ok=True)
        except (ValueError,TypeError,KeyError) as exc:
            return jsonify(ok=False,error=str(exc)),400
