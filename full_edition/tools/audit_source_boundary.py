"""Reproduce source-boundary failures using disposable records only."""
import gzip
import json
import os
from pathlib import Path
import struct
import sys
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

full=Path(__file__).resolve().parents[1]
report=Path(sys.argv[1]).resolve();report.mkdir(parents=True,exist_ok=True)
work=full/'_tmp'/('source_audit_'+uuid4().hex);work.mkdir(parents=True)
os.environ.update(STARGAZER_STATE_DIR=str(work/'state'),STARGAZER_CONFIG_DIR=str(work/'config'))
sys.path.insert(0,str(full))
from rules_lab.paths import atomic_write_json
from full import data_center,market_data,structure_runtime,webapp

columns=['date','open','high','low','close','volume','amount','prev_close','pct_chg','is_st','float_mv','adj_factor']
original=[[20261127,10,11,9,10,100,1000,None,None,0,None,1],
          [20261130,11,12,10,11,100,1100,10,.1,0,None,1]]
snapshot=work/'snapshot';snapshot.mkdir()
(snapshot/'daily.json.gz').write_bytes(gzip.compress(json.dumps(dict(columns=columns,codes={'600000':original})).encode()))
source=work/'vipdoc/sh/lday';source.mkdir(parents=True)
file=source/'sh600000.day'
def day(date,close):return struct.pack('<IIIIIfII',date,int(close*100),int((close+1)*100),int((close-1)*100),int(close*100),1000.,100,0)

# A historical conflict with an unchanged last common day must be caught.
file.write_bytes(day(20261127,20)+day(20261130,11))
conflict=data_center.scan(source.parents[1],snapshot)['entries'][0]

# An older missing date must be recognized even if the last date is unchanged.
file.write_bytes(day(20261126,9)+day(20261127,10)+day(20261130,11))
history=data_center.scan(source.parents[1],snapshot)['entries'][0]
imported=data_center.import_daily(source.parents[1],snapshot,include_minutes=False)
stored=json.loads(gzip.decompress((snapshot/'daily.json.gz').read_bytes()))['codes']['600000']

# A different TDX root with no minutes must not receive another root's cache.
bar=dict(ts=20261203093500,open=10.,high=11.,low=9.,close=10.,volume=100.,amount=1000.)
atomic_write_json(work/'state/structure_live/SSE_20261203.json',dict(source='OLD_ROOT_CACHE',bars=[bar]))
provider=SimpleNamespace(name='tdx',root=lambda:work/'different_root',daily_rows=lambda *a:[],minute_history=lambda *a:[])
with patch.object(market_data,'get_provider',return_value=provider),patch.object(structure_runtime,'source_config',return_value=dict(source='tdx',tdx_path=str(work/'different_root'))):
    _,minutes,origin=structure_runtime.read_market('SSE',20261203094000)

# Diagnostics should work for a selected snapshot provider too.
app=webapp.create_app();app.config['TESTING']=False
with patch.object(market_data,'get_provider',return_value=SimpleNamespace(name='snapshot')):
    response=app.test_client().get('/api/source/diagnostics')

value=dict(ok=True,product_code_changed=False,paid_calls=0,real_messages=0,findings=[
    dict(id='historical_import_skipped',reproduced=history['status']=='DUPLICATE' and imported['status']=='NOTHING_NEW' and len(stored)==2,
         scan_status=history['status'],import_status=imported['status'],input_days=3,stored_days=len(stored)),
    dict(id='non_tail_price_conflict_ignored',reproduced=conflict['status']!='CONFLICT',scan_status=conflict['status'],changed_day=20261127,last_common_day=20261130),
    dict(id='minute_cache_crosses_source_roots',reproduced=bool(minutes),new_source_native_minutes=0,returned_minutes=len(minutes),returned_source=origin['minute_source']),
    dict(id='snapshot_diagnostics_http500',reproduced=response.status_code==500,http_status=response.status_code)])
assert all(row['reproduced'] for row in value['findings']),value
(report/'source_boundary_audit.json').write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf8')
print(json.dumps(value,ensure_ascii=False))
