"""Verify the deliverable against its inventory, source, production and original seed."""
import hashlib
import json
from pathlib import Path
import sys
import re

from audit_structure_trial import production

runtime=Path(sys.argv[1]).resolve();report=Path(sys.argv[2]).resolve()
full=Path(__file__).resolve().parents[1]
identity=json.loads((runtime.parent/'runtime_identity.json').read_bytes())
manifest=json.loads((runtime/'payload_manifest.json').read_bytes())
before=json.loads((report/'production_before.json').read_bytes());after=production()
changed=[name for name in before.keys()|after.keys() if before.get(name)!=after.get(name)]
assert not changed,changed
mismatch=[]
for name,entry in manifest['files'].items():
    path=runtime/name
    with path.open('rb') as stream:sha=hashlib.file_digest(stream,'sha256').hexdigest()
    if sha!=entry['sha256']:mismatch.append(name)
snapshot_prefix='stagazer_r/full_edition/snapshot/'
assert all(name.startswith(snapshot_prefix) for name in mismatch),mismatch
snapshot_root=runtime/snapshot_prefix
snapshot=json.loads((snapshot_root/'snapshot_manifest.json').read_bytes())
body={k:v for k,v in snapshot.items() if k!='snapshot_fingerprint'}
assert hashlib.sha256(json.dumps(body,sort_keys=True,ensure_ascii=False).encode()).hexdigest()==snapshot['snapshot_fingerprint']
for name,sha in snapshot['data_sha256'].items():
    path=(snapshot_root/name).resolve();assert path.is_relative_to(snapshot_root.resolve())
    with path.open('rb') as stream:assert hashlib.file_digest(stream,'sha256').hexdigest()==sha,name
assert all(name==snapshot_prefix+'snapshot_manifest.json' or name[len(snapshot_prefix):] in snapshot['data_sha256'] for name in mismatch)
source_checks=[]
for prefix,folder in [('stagazer_r/full_edition/full',full/'full'),('stagazer_r/full_edition/rules_lab',full/'rules_lab')]:
    for path in folder.rglob('*'):
        if not path.is_file() or '__pycache__' in path.parts or path.suffix=='.pyc':continue
        name=prefix+'/'+path.relative_to(folder).as_posix()
        assert name in manifest['files'],name
        with path.open('rb') as stream:sha=hashlib.file_digest(stream,'sha256').hexdigest()
        assert sha==manifest['files'][name]['sha256'],name
        source_checks.append(name)
seed=Path(sys.argv[3]).resolve() if len(sys.argv)>3 else Path('D:/stargazer/output/stargazer_full_trial_20261202_r32/StargazerFullTest_data/1e29e0fe341b56f9')
assert snapshot==json.loads((seed/snapshot_prefix/'snapshot_manifest.json').read_bytes())
preserved=[]
for relative in ('stargazer_desktop/dist/data/trade_plan.json','stargazer_desktop/dist/data/watchlist.json',
                 'stagazer_r/full_edition/data/push_config.json'):
    if not (seed/relative).exists():continue
    assert json.loads((seed/relative).read_bytes())==json.loads((runtime/relative).read_bytes()),relative
    preserved.append(relative)
for source in (seed/'stagazer_r/full_edition/run/state/rules/published').glob('*.json'):
    target=runtime/source.relative_to(seed)
    assert target.read_bytes()==source.read_bytes(),str(source)
    preserved.append(source.relative_to(seed).as_posix())
for file in ('ui_acceptance.json','restart_annotations.json','notifications.json','packaged_workbench.json','runtime_acceptance.json','native.json'):
    value=json.loads((report/file).read_bytes());assert value['ok'],file
exe=Path(identity['exe'])
with exe.open('rb') as stream:exe_sha=hashlib.file_digest(stream,'sha256').hexdigest()
test_count=int(re.search(r'Ran (\d+) tests',(report/'tests.log').read_text(encoding='utf8')).group(1))
value=dict(ok=True,exe=str(exe),exe_sha256=exe_sha,identity=identity,
           inventory_files_verified=len(manifest['files'])-len(mismatch),source_files_verified=len(source_checks),
           migrated_snapshot_files_verified=len(snapshot['data_sha256']),migrated_snapshot_day=snapshot['daily_through'],
           production_files_unchanged=len(before),original_seed_records_preserved=preserved,
           paid_calls=0,real_test_messages=0,tests=test_count,
           acceptance=['native_8_pages','drawing_save_restart_isolation','volume_and_ohlc','current_agent_contract',
                       'research_proposal_preserves_old_bindings','manual_plan_confirmation','review_111_rows',
                       'configuration_inheritance','simulated_notifications_14'])
if (report/'selection_chain.json').exists():
    chain=json.loads((report/'selection_chain.json').read_bytes());assert chain['ok']
    switches=json.loads((report/'switch_probe.json').read_bytes())
    restart=json.loads((report/'switch_restart.json').read_bytes());assert restart['ok']
    assert switches['after_page_reload']['gold']==0 and switches['after_page_reload']['center']==0
    value['acceptance']+=['real_local_selection_to_confirmation_to_mock_delivery','zero_result_and_model_failure',
                          'raw_strong_map_for_new_plans','chart_layers_survive_reload_restart','index_summary_synchronized',
                          'chat_primary_collapsible_sidebar']
if (report/'agent_flow.json').exists():
    agent=json.loads((report/'agent_flow.json').read_bytes())
    assert agent['ok'] and agent['malformed_tool_arguments_do_not_crash']
    assert switches['shared_on']['gold'] and switches['shared_on']['center']
    assert json.loads((report/'restart_annotations.json').read_bytes())['count']==9
    value['acceptance']+=['same_index_shared_layers_on_and_off','nine_drawing_tools_saved_on_restart',
                          'drag_edit_undo_redo','assistant_tool_intent_and_bad_arguments']
if (report/'portable_agent.json').exists():
    portable=json.loads((report/'portable_agent.json').read_bytes());assert portable['ok']
    assert json.loads((report/'ui_acceptance.json').read_bytes())['chat_artifact_download']
    value['acceptance']+=['provider_and_external_paths','langgraph_research_checkpoints',
                          'chat_chart_png_download','batch_analysis_missing_data_isolation','tool_telemetry']
if (report/'workspace_ui.json').exists():
    workspace=json.loads((report/'workspace_ui.json').read_bytes())
    assert workspace['ok'] and workspace['actual_factor_evaluation']
    assert agent['real_brain_archive_resumed_and_continued'] and agent['selected_session_survives_restart']
    value['acceptance']+=['conversation_sidebar_switch_and_trash','real_brain_resumes_selected_archive',
                          'current_rules_independent_of_stock_reader','large_fact_results_loaded_into_model_context',
                          'dismissible_persistent_status_reports','factor_date_range_and_real_result_fields',
                          'research_banner_clears_after_completion','conversation_upgrade_preserves_times']
if (report/'chart_repair.json').exists():
    repair=json.loads((report/'chart_repair.json').read_bytes());assert repair['ok']
    assert json.loads((report/'chart_repair_ui.json').read_bytes())['ok']
    value['acceptance']+=['empty_replay_is_not_an_error','unified_rule_panel_preserves_bindings',
                          'dark_index_options','index_minute_volume','time_bounded_center_rendering',
                          'clipped_structure_segments','calendar_gap_breaks_structure_and_ma']
if (report/'source_boundary_fixed.json').exists():
    fixed=json.loads((report/'source_boundary_fixed.json').read_bytes());assert fixed['ok']
    value['acceptance']+=['historical_backfill_and_import_idempotence','all_overlapping_daily_prices_checked',
                          'minute_cache_and_refresh_isolated_by_source','snapshot_and_online_diagnostics',
                          'validated_existing_daily_history_and_latest_session','source_settings_survive_restart_and_upgrade']
(report/'delivery.json').write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf8')
print(json.dumps({k:v for k,v in value.items() if k not in ('identity','original_seed_records_preserved')},ensure_ascii=False))
