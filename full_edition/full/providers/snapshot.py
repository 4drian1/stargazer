"""Immutable exported market snapshot with verified file hashes."""
from functools import cached_property
import gzip
import hashlib
import json
from pathlib import Path

from full.market_data import stem
from rules_lab.settings import SETTINGS


class SnapshotProvider:
    name = 'snapshot'

    def __init__(self, config):
        self.path = Path(config.get('snapshot_path') or SETTINGS.data_dir).expanduser().resolve()
        self.receipt = json.loads((self.path/'snapshot_manifest.json').read_bytes())
        if self.receipt.get('contract') != 'RULES_LAB_SNAPSHOT_MANIFEST_V1':
            raise ValueError('SNAPSHOT_CONTRACT_MISMATCH')
        body = {k:v for k,v in self.receipt.items() if k!='snapshot_fingerprint'}
        digest = hashlib.sha256(json.dumps(body,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
        if digest != self.receipt['snapshot_fingerprint']:
            raise ValueError('SNAPSHOT_FINGERPRINT_MISMATCH')
        for name, digest in self.receipt['data_sha256'].items():
            file = (self.path/name).resolve()
            if self.path not in file.parents or hashlib.sha256(file.read_bytes()).hexdigest()!=digest:
                raise ValueError('SNAPSHOT_FILE_MISMATCH:'+name)

    def _read(self, name):
        file = self.path/name
        raw = file.read_bytes()
        expected=self.receipt['data_sha256'].get(name)
        if expected is None or hashlib.sha256(raw).hexdigest()!=expected:
            raise ValueError('SNAPSHOT_FILE_MISMATCH:'+name)
        return json.loads(gzip.decompress(raw) if file.suffix=='.gz' else raw)

    @cached_property
    def daily(self):
        d = self._read('daily.json.gz')
        return {code:[dict(zip(d['columns'], row)) for row in rows] for code,rows in d['codes'].items()}

    @cached_property
    def minutes(self):
        if not (self.path/'minutes.json.gz').is_file():
            return dict(columns=[],days={})
        return self._read('minutes.json.gz')

    def calendar_days(self):
        return sorted(map(int,self._read('calendar.json')['days']))

    def stock_stems(self):
        return sorted(stem(code) for code in self.daily)

    def daily_rows(self, code, last_n, end_day):
        value = stem(code)
        rows = self.daily.get(value[2:], self.daily.get(value, []))
        return [dict(r) for r in rows if r['date']<=end_day][-last_n:]

    def minute_bars(self, code, day):
        value = stem(code)
        rows = self.minutes['days'].get(str(day),{}).get(value[2:],[])
        return [dict(zip(self.minutes['columns'], r)) for r in rows] or None

    def minute_history(self, code, cutoff):
        return [dict(b,complete=True) for day in sorted(self.minutes['days'])
                if int(day)<=cutoff//1000000 for b in self.minute_bars(code,int(day)) or [] if b['ts']<=cutoff]

    def float_shares(self, code):
        return None

    def stock_names(self):
        return self.receipt.get('stock_names',{})

    def manifest(self):
        inherited=self.receipt.get('provider',{})
        return dict(**{k:v for k,v in self.receipt.items() if k not in ('provider','stock_names','board_memberships','volume_unit','amount_unit','capabilities','limitations')},provider=self.name,
                    volume_unit=inherited.get('volume_unit','UNVERIFIED'),amount_unit=inherited.get('amount_unit','UNVERIFIED'),
                    capabilities=dict(daily=True,minutes=(self.path/'minutes.json.gz').is_file(),
                    calendar=True,universe=True,live=False),limitations=['历史属性以快照导出覆盖为准；实时行情未供应。'])
