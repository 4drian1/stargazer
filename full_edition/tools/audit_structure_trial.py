"""Read-only source/production inventory; reports contain hashes, never secrets."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
from datetime import datetime

FULL = Path(__file__).resolve().parents[1]
PROJECT = FULL.parents[1]
REPORT = FULL / 'reports/structure_trial_20261130'


def fingerprint(path):
    with path.open('rb') as stream:
        digest = hashlib.file_digest(stream, 'sha256').hexdigest()
    return dict(bytes=path.stat().st_size, sha256=digest)


def production():
    root = PROJECT / 'stargazer_desktop'
    files = [root / 'dist/Stargazer.exe', root / 'dist/config.yaml']
    for folder in (root / 'web', root / 'dist/.secrets'):
        files.extend(p for p in folder.rglob('*') if p.is_file())
    data = root / 'dist/data'
    files.extend(p for p in data.glob('*') if p.is_file())
    for name in ('assistant', 'pentacles_demo', 'local_records'):
        folder = data / name
        files.extend(p for p in folder.glob('*') if p.is_file())
    for name in ('assistant', 'pentacles_demo'):
        files.extend(p for p in (data / 'local_records' / name).glob('*') if p.is_file())
    risk = data / 'postclose_risk'
    files.extend(p for p in risk.glob('*') if p.is_file())
    for name in ('strong_sector', 'board_identities'):
        files.extend(p for p in (risk / name).glob('*.json') if p.is_file())
    files.extend(p for p in (root / 'dist').glob('push_*') if p.is_file())
    return {str(p.relative_to(PROJECT)): fingerprint(p) for p in sorted(set(files))}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--finish', action='store_true')
    args = parser.parse_args()
    REPORT.mkdir(parents=True, exist_ok=True)
    baseline = REPORT / 'baseline.json'
    current = production()
    if args.finish:
        before = json.loads(baseline.read_text(encoding='utf-8'))['production']
        changed = [p for p in before.keys() | current.keys() if before.get(p) != current.get(p)]
        result = dict(production_unchanged=not changed, changed=changed, production=current)
        target = REPORT / 'production_finish.json'
    else:
        if baseline.exists():
            raise SystemExit('Baseline already exists; refusing to overwrite')
        status = subprocess.check_output(['git', 'status', '--porcelain'], cwd=FULL).decode('utf-8')
        head = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=FULL).decode().strip()
        tracked = subprocess.check_output(['git', 'ls-files', '-m', '-o', '--exclude-standard'], cwd=FULL).decode().splitlines()
        snapshots = REPORT / 'initial_source'
        initial = {}
        for name in tracked:
            path = FULL / name
            if not path.is_file() or name.startswith('reports/structure_trial_20261130/'):
                continue
            initial[name] = fingerprint(path)
            dest = snapshots / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(path.read_bytes())
        (REPORT / 'initial.diff').write_bytes(subprocess.check_output(['git', 'diff', '--binary'], cwd=FULL))
        result = dict(at=datetime.now().isoformat(), head=head, status=status,
                      initial_source=initial, production=current)
        target = baseline
    target.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(dict(report=str(target), production_files=len(current),
                          production_unchanged=result.get('production_unchanged')), ensure_ascii=False))


if __name__ == '__main__':
    main()
