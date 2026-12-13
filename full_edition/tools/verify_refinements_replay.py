"""Exercise real replay and backtest in a candidate-only acceptance run directory."""
import json
import os
from pathlib import Path
import sys

runtime=Path(sys.argv[1]).resolve()
report=Path(sys.argv[2]).resolve()
full=runtime/'stagazer_r/full_edition'
sys.path[:0]=[str(full),str(runtime/'stargazer_desktop'),
    str(runtime/'stargazer_ml/v5_hybrid/risk_r0_v1'),
    str(runtime/'stargazer_ml/v5_hybrid/green_common_profile')]
os.environ['RULES_LAB_RUN_ROOT']=str(full/'_tmp/refinements_replay/runs')
from full import cli
from full.webapp import create_app
result={}
rc=cli.main(['run','--rule','lvp_golden@v1','--days','20261118','--no-restart-check'],result=result)
assert rc==0,result
app=create_app()
with app.test_client() as client:
    response=client.post('/api/backtest/run',json={})
    backtest=response.get_json()
assert response.status_code==200 and backtest['ok'],backtest
report.write_text(json.dumps(dict(ok=True,replay=result,backtest=backtest,
    acceptance_run_root=os.environ['RULES_LAB_RUN_ROOT'],paid_calls=0,real_pushes=0),
    ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps(dict(ok=True,replay=result,backtest={k:v for k,v in backtest.items() if k!='rows'}),ensure_ascii=False))
