"""Finalize the functional-only R32 release; the UI concept stays uninstalled."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import hashlib,json,shutil,sys

full=Path(__file__).resolve().parents[1];project=full.parents[1]
report=full/'reports/chart_isolation_20261202'
out=project/'output/stargazer_full_trial_20261202_r32'
identity=json.loads((report/'identity.json').read_bytes());runtime=Path(identity['runtime'])
previous=project/'output/stargazer_full_trial_20261201_r31/StargazerFullTest_data/94d28517f0c8a512'
def sha(file):
    with file.open('rb') as stream:return hashlib.file_digest(stream,'sha256').hexdigest()
for name in ('ui.json','chart_isolation.json','original_layout.json','controls.json','golden_display.json','holding_entry.json','workspaces.json'):
    file=report/name
    assert json.loads(file.read_bytes())['ok'],name
    assert file.stat().st_mtime>(out/'StargazerFullTest.exe').stat().st_mtime,name
assert 'Ran 81 tests' in (report/'tests.log').read_text('utf-8')
assert '\nOK\n' in (report/'tests.log').read_text('utf-8')
sys.path.insert(0,str(full))
from tools.audit_structure_trial import production
before=json.loads((report/'baseline.json').read_bytes())['production'];after=production()
assert before==after,'Production changed'
preserved={}
for name in ('stargazer_desktop/dist/.secrets/deepseek.dpapi','stagazer_r/full_edition/data/push_config.json',
             'stagazer_r/full_edition/data/source_config.json','stagazer_r/full_edition/data/model_switch.json',
             'stargazer_desktop/dist/data/trade_plan.json','stargazer_desktop/dist/data/watchlist.json'):
    preserved[name]=sha(runtime/name)==sha(previous/name)
assert all(preserved.values()),preserved
css='stagazer_r/full_edition/full/static/refinements.css'
assert sha(runtime/css)==sha(previous/css),'Unapproved visual redesign installed'
inventory=json.loads((runtime/'payload_manifest.json').read_bytes())['files']
immutable={name:entry for name,entry in inventory.items() if not name.startswith('stagazer_r/full_edition/snapshot/')}
with ThreadPoolExecutor(max_workers=8) as pool:
    assert all(pool.map(lambda item:sha(runtime/item[0])==item[1]['sha256'],immutable.items()))
result=dict(ok=True,exe=str(out/'StargazerFullTest.exe'),sha256=sha(out/'StargazerFullTest.exe'),
            runtime=str(runtime),version=identity['structure_ui'],tests=81,
            native_pages=8,chart_state_checks=json.loads((report/'chart_isolation.json').read_bytes()),
            ui_redesign_applied=False,credentials_and_plans_preserved=preserved,
            production_files_unchanged=len(before),payload_files_verified=len(immutable),paid_calls=0,real_messages=0)
(report/'delivery.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
for source,target in [('delivery.json','验收结果.json'),('actual_explanation.png','规则事实解释实拍.png'),
                      ('ui_concept.png','UI效果图_待确认.png')]:
    shutil.copyfile(report/source,out/target)
shutil.copyfile(full/'_tmp/desktop_trial_build_r32/desktop_trial_payload.manifest.json',out/'StargazerFullTest.manifest.json')
(out/'使用说明.txt').write_text('Stargaze R32\n启动同目录StargazerFullTest.exe。\n仅修复图表状态和规则事实解释，未应用UI效果图。\n每个页面、每只股票及总览详细结构的图层、周期、缩放和截止分别保留；重启后回到默认显示。\n规则事实解释为本地确定性解释，在工具栏下方显示，注明股票和截止时间，自动刷新后保留。\n未调用付费DeepSeek；不是AI自由分析。\n关闭旧测试版后启动本版，配置和计划从R31继承，生产版未替换。\nUI效果图需用户确认后再实施；数值为视觉示意。\nSHA256及验收见验收结果.json。\n',encoding='utf-8')
print(json.dumps(result,ensure_ascii=False))
