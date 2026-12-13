"""Exercise new state/research logic from the actual runtime, with isolated scratch writes."""
import importlib.util
import json
from pathlib import Path
import sys
import unittest

runtime=Path(sys.argv[1]).resolve();report=Path(sys.argv[2]).resolve()
sys.path[:0]=[str(runtime/'stagazer_r/full_edition'),str(runtime/'stargazer_desktop')]
from full import chart_annotations, agent_workbench
for module in (chart_annotations,agent_workbench):
    assert Path(module.__file__).is_relative_to(runtime)
suite=unittest.TestSuite()
for name in ('test_workbench','test_chain_audit','test_chart_agent_flow','test_provider_research','test_background_notice','test_sessions_diagnostics','test_chart_repair','test_source_boundary'):
    source=Path(__file__).resolve().parents[1]/'tests'/(name+'.py')
    spec=importlib.util.spec_from_file_location('packaged_'+name,source)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    suite.addTests(unittest.defaultTestLoader.loadTestsFromModule(module))
result=unittest.TextTestRunner().run(suite)
assert result.wasSuccessful()
(report/'packaged_workbench.json').write_text(json.dumps(dict(ok=True,tests=result.testsRun,actual_packaged_modules=True,paid_calls=0,real_messages=0)),encoding='utf8')
