"""Runtime paths with legacy isolation and explicitly configured portable write roots."""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
import time
from pathlib import Path
from .settings import SETTINGS

ROOT = Path(__file__).resolve().parents[1]          # full_edition/
SNAPSHOT = SETTINGS.data_dir
RUN = ROOT / 'run'
STATE = SETTINGS.state_dir
if not SETTINGS.external and STATE != ROOT and ROOT not in STATE.parents:
    raise ValueError('STATE_OUTSIDE_FULL_EDITION')
CACHE = SETTINGS.cache_dir
BUILD = STATE/'build' if SETTINGS.external else RUN/'build'
REPORTS = STATE/'reports' if SETTINGS.external else ROOT / 'reports'
RULES = ROOT / 'rules'
TESTS = ROOT / 'tests'
TMP = CACHE/'tmp' if SETTINGS.external else ROOT / '_tmp'
TOOLS = ROOT / 'tools'
SCRATCH = TMP / 'accept_scratch'

SUBDIRS = (
    SNAPSHOT, RUN, STATE, CACHE, BUILD, REPORTS, RULES, TMP, TOOLS,
    STATE / 'rules', STATE / 'rules' / 'drafts', STATE / 'rules' / 'published',
    STATE / 'tasks', STATE / 'freeze', STATE / 'events', STATE / 'inbox',
    STATE / 'locks', STATE / 'runs', STATE / 'research',
)

PORT = SETTINGS.port


def ensure_dirs() -> None:
    for d in SUBDIRS:
        if SETTINGS.external and d in (SNAPSHOT, RUN, RULES, TOOLS):
            continue
        d.mkdir(parents=True, exist_ok=True)


def make_scratch(tag: str) -> Path:
    SCRATCH.mkdir(parents=True, exist_ok=True)
    return Path(tempfile.mkdtemp(prefix=tag + '_', dir=str(SCRATCH)))


def run_root() -> Path:
    """run 目录根：默认 run/state/runs，测试可用环境变量重定向。"""
    override = os.environ.get('RULES_LAB_RUN_ROOT')
    root = Path(override) if override else STATE / 'runs'
    root.mkdir(parents=True, exist_ok=True)
    return root


def test_root() -> Path | None:
    override = os.environ.get('RULES_LAB_TEST_ROOT')
    return Path(override) if override else None


def report_root() -> Path:
    REPORTS.mkdir(parents=True, exist_ok=True)
    return REPORTS


def read_json(path):
    return json.loads(Path(path).read_bytes())


def path_ref(path):
    p=Path(path).resolve()
    if SETTINGS.external and (p==STATE or STATE in p.parents):
        return '@state/'+p.relative_to(STATE).as_posix()
    return str(p.relative_to(ROOT))


def resolve_ref(ref):
    base=STATE if ref.startswith('@state/') else ROOT
    path=(base/(ref[7:] if ref.startswith('@state/') else ref)).resolve()
    if path!=base and base not in path.parents:
        raise ValueError('RULE_REFERENCE_OUTSIDE_ROOT')
    return path


def assert_write_allowed(path) -> Path:
    """Resolve symlinks and restrict writes to the configured runtime roots."""
    p = Path(path).resolve()
    if SETTINGS.external:
        if any(p == r or r in p.parents for r in (STATE, CACHE, SETTINGS.config_dir)):
            if p == SNAPSHOT or SNAPSHOT in p.parents:
                raise RuntimeError('WRITE_TO_READ_ONLY_DATA:'+str(p))
            return p
        raise RuntimeError('WRITE_OUTSIDE_CONFIGURED_DIRS:'+str(p))
    if p.drive.upper() != ROOT.drive.upper() or p.drive.upper() != 'D:':
        raise RuntimeError('WRITE_OUTSIDE_D_DRIVE:' + str(p))
    try:
        p.relative_to(ROOT)
    except ValueError:
        raise RuntimeError('WRITE_OUTSIDE_FULL_EDITION:' + str(p))
    return p


def atomic_write_bytes(path, data: bytes) -> Path:
    p = assert_write_allowed(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=p.parent,prefix=p.name+'.',suffix='.tmp',delete=False) as fh:
        tmp=Path(fh.name)
        fh.write(data)
        fh.flush()
        os.fsync(fh.fileno())
    try:
        last = None
        for _ in range(6):
            try:
                os.replace(tmp, p)
                return p
            except OSError as exc:    # Windows：杀软/索引可能短暂占用目标文件
                last = exc
                time.sleep(0.4)
        raise last
    finally:
        tmp.unlink(missing_ok=True)


def atomic_write_json(path, value) -> Path:
    raw = json.dumps(value, ensure_ascii=False, sort_keys=True,
                     separators=(',', ':'), allow_nan=False).encode('utf-8')
    return atomic_write_bytes(path, raw)


def canonical_bytes(value) -> bytes:
    return json.dumps(value, sort_keys=True, ensure_ascii=False,
                      separators=(',', ':')).encode('utf-8')


def sha256_bytes(body: bytes) -> str:
    return hashlib.sha256(body).hexdigest()


def canonical_sha(value) -> str:
    return sha256_bytes(canonical_bytes(value))


def sha256_file(path) -> str:
    return sha256_bytes(Path(path).read_bytes())
