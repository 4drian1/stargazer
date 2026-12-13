"""Validate repaired boundaries in the shipped modules against real local inputs."""
from pathlib import Path
import hashlib
import json
import os
import sys
from uuid import uuid4

runtime=Path(sys.argv[1]).resolve();report=Path(sys.argv[2]).resolve()
full=runtime/'stagazer_r/full_edition';work=full/'_tmp'/('source_acceptance_'+uuid4().hex)
work.mkdir(parents=True)
os.environ.update(STARGAZER_STATE_DIR=str(work/'state'),STARGAZER_CONFIG_DIR=str(full/'data'),
                  STARGAZER_DESKTOP_DIR=str(runtime/'stargazer_desktop'),STARGAZER_MODELS_DIR=str(runtime/'stargazer_ml'))
sys.path[:0]=[str(full),str(runtime/'stargazer_desktop'),str(runtime)]
from full import market_data,structure_runtime
from full.structure_facts import daily_gaps
from full.providers.tdx import TDXProvider

provider=market_data.get_provider()
config=market_data.config()
assert config['tdx_history_path']
primary=TDXProvider(dict(source='tdx',tdx_path=config['tdx_path']))
samples=[];checks=[]
for code in ('SZSE','SSE','CYB','002275','300118','605258','001388','STAR50'):
    stem=market_data.stem(code)
    paths=[root/stem[:2]/'lday'/(stem+'.day') for root in (provider.root(),provider.history_root())]
    before={p:hashlib.sha256(p.read_bytes()).hexdigest() for p in paths if p.exists()}
    raw=primary.daily_rows(code,600,20261203)
    rows=provider.daily_rows(code,600,20261203)
    if raw:
        assert rows[-1]==raw[-1],code
    assert all(hashlib.sha256(p.read_bytes()).hexdigest()==value for p,value in before.items())
    gaps=daily_gaps(rows,provider.calendar_days())
    samples.append(dict(code=code,primary_rows=len(raw),combined_rows=len(rows),
                        daily_through=rows[-1]['date'] if rows else None,gaps=gaps))
    if code=='SZSE':
        assert daily_gaps(raw,provider.calendar_days())[-1]['missing_days']==302
        assert len(rows)==600 and not gaps and rows[-1]['date']==20261203
    checks.append(code)

from full.webapp import create_app
from unittest.mock import patch
app=create_app();client=app.test_client()
with patch('_stockdb.http_get_raw',side_effect=OSError('Offline acceptance')):
    diagnostic=client.get('/api/source/diagnostics')
assert diagnostic.status_code==200 and diagnostic.json['tdx']['active']
assert diagnostic.json['tdx']['path']==config['tdx_path']
assert json.loads((full/'data/tdx_history_import.json').read_bytes())['imported']
value=dict(ok=True,actual_packaged_modules=True,source_history_imported=True,
           latest_daily_preserved=True,original_market_files_unchanged=True,
           szse_302_missing_sessions_recovered=True,diagnostics_uses_selected_root=True,
           samples=samples,paid_calls=0,real_messages=0)
(report/'source_boundary_fixed.json').write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf8')
print(json.dumps(value,ensure_ascii=False))
