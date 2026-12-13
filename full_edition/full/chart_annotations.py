"""Personal chart drawings. These records are never read by the rule engine."""
from copy import deepcopy
from datetime import datetime
import math
import re
from threading import RLock

from rules_lab.paths import STATE, atomic_write_json, canonical_sha, read_json

LOCK = RLock()
KINDS = {'line', 'horizontal', 'ray', 'rectangle', 'fib', 'text', 'measure','arrow','channel'}


def identity(key):
    if not isinstance(key, dict) or set(key) != {'workspace', 'code', 'period'}:
        raise ValueError('标注工作区无效')
    if (not isinstance(key['workspace'], str) or not 0 < len(key['workspace']) <= 100
            or not re.fullmatch(r'\d{6}|SSE|SZSE|CYB|STAR50', str(key['code']))
            or key['period'] not in ('1d', '5m')):
        raise ValueError('标注工作区无效')
    return canonical_sha(key)


def read(key):
    path = STATE/'chart_annotations'/(identity(key)+'.json')
    return read_json(path) if path.exists() else dict(key=key, revision=0, drawings=[])


def save(key, drawings, revision):
    ident = identity(key)
    if not isinstance(drawings, list) or len(drawings) > 300 or type(revision) is not int:
        raise ValueError('每个工作区最多保存300条标注')
    ids = set()
    for d in drawings:
        if (not isinstance(d, dict) or d.get('kind') not in KINDS
                or not re.fullmatch(r'[a-zA-Z0-9_-]{1,80}', str(d.get('id', '')))
                or d['id'] in ids or type(d.get('visible', True)) is not bool
                or not re.fullmatch(r'#[0-9a-fA-F]{6}', str(d.get('color', '')))
                or not isinstance(d.get('text', ''), str) or len(d.get('text', '')) > 160):
            raise ValueError('标注内容无效')
        ids.add(d['id'])
        if (type(d.get('width',2)) is not int or not 1<=d.get('width',2)<=4
                or d.get('dash','solid') not in ('solid','dashed')):
            raise ValueError('标注线型无效')
        points = d.get('points')
        if not isinstance(points, list) or len(points) != (1 if d['kind'] in ('horizontal', 'text') else 3 if d['kind']=='channel' else 2):
            raise ValueError('标注锚点无效')
        for p in points:
            if (not isinstance(p, dict) or type(p.get('ts')) is not int
                    or type(p.get('price')) not in (float, int) or not math.isfinite(p['price'])
                    or p['price'] <= 0):
                raise ValueError('标注价格无效')
            datetime.strptime(str(p['ts']), '%Y%m%d%H%M%S')
    with LOCK:
        current = read(key)
        if current['revision'] != revision:
            raise ValueError('标注已被另一窗口更新，请重新读取后编辑')
        value = dict(key=deepcopy(key), revision=revision+1, drawings=deepcopy(drawings))
        atomic_write_json(STATE/'chart_annotations'/(ident+'.json'), value)
        return value


def install(app):
    from flask import jsonify, request

    @app.route('/api/trial/annotations', methods=['GET', 'POST'])
    def annotations():
        try:
            body = request.get_json(silent=True) if request.method == 'POST' else dict(request.args)
            key = body.get('key') if request.method == 'POST' else body
            value = save(key, body.get('drawings'), body.get('revision')) if request.method == 'POST' else read(key)
            return jsonify(ok=True, **value)
        except (ValueError, TypeError, KeyError) as exc:
            return jsonify(ok=False, error=str(exc)), 409
