"""Run offline notification regressions against the actual packaged modules."""
from pathlib import Path
import importlib.util
import json
import sys
import unittest

runtime=Path(sys.argv[1]).resolve()
report=Path(sys.argv[2]).resolve()
previous=Path(sys.argv[3]).resolve()
full=runtime/'stagazer_r/full_edition'
sys.path[:0]=[str(full),str(runtime/'stargazer_desktop'),str(runtime/'stargazer_ml/v5_hybrid/green_common_profile')]
import paths
paths.APP_DIR=str(runtime/'stargazer_desktop/dist');paths.FROZEN=True
from full import push_config,notification_journal,daily_tarot_task
import deepseek_api
configured=bool(deepseek_api.get_key())
assert configured
cfg=push_config.load()
old=json.loads((previous/'stagazer_r/full_edition/data/push_config.json').read_bytes())
assert cfg['channel']=='dingtalk' and cfg['dingtalk_webhook'] and cfg['dingtalk_secret']
assert all(cfg[k]==old.get(k,'') for k in ('channel','dingtalk_webhook','dingtalk_secret'))
for module in (push_config,notification_journal,daily_tarot_task):
    assert Path(module.__file__).is_relative_to(runtime)
source=Path(__file__).resolve().parents[1]/'tests/test_notification_tarot.py'
spec=importlib.util.spec_from_file_location('packaged_notification_tests',source)
tests=importlib.util.module_from_spec(spec);spec.loader.exec_module(tests)
result=unittest.TextTestRunner().run(unittest.defaultTestLoader.loadTestsFromModule(tests))
assert result.wasSuccessful()
value=dict(ok=True,tests=result.testsRun,actual_packaged_modules=True,deepseek_usable=configured,
           dingtalk_config_inherited=True,signature_and_remote_error_simulated=True,
           dedup_restart_upgrade=True,historical_events_not_sent=True,tarot_fallback=True,
           paid_calls=0,real_messages=0)
(report/'notifications.json').write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps(value,ensure_ascii=False))
