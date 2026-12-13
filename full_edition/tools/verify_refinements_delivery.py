"""Offline acceptance against an extracted candidate. Never invokes a paid model or sends alerts."""
import argparse
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import sys
import time
from unittest.mock import patch


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream,'sha256').hexdigest()


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--runtime',type=Path,required=True)
    parser.add_argument('--report',type=Path,required=True)
    args=parser.parse_args()
    runtime=args.runtime.resolve()
    full=runtime/'stagazer_r/full_edition'
    sys.path[:0]=[str(full),str(runtime/'stargazer_desktop'),
        str(runtime/'stargazer_ml/v5_hybrid/risk_r0_v1'),
        str(runtime/'stargazer_ml/v5_hybrid/green_common_profile')]
    manifest=json.loads((runtime/'payload_manifest.json').read_bytes())
    mismatches=[name for name,entry in manifest['files'].items()
                if not (runtime/name).is_file() or digest(runtime/name)!=entry['sha256']]
    assert not mismatches,mismatches
    os.environ.update(STARGAZER_TRIAL_EXE=str(runtime.parent/'StargazerFullTest.exe'),
                      STARGAZER_MARKET_DATA=str(runtime/'market_data'))
    import paths
    paths.APP_DIR=str(runtime/'stargazer_desktop/dist')
    paths.FROZEN=True
    from full import trial_review, vipdoc_reader
    import pentacles_review_data
    import assistant_workflow as workflow
    configured=json.loads((full/'data/source_config.json').read_bytes())['tdx_path']
    assert vipdoc_reader.vipdoc_root()==Path(configured)
    population=trial_review.population(20261130)
    assert population and population['data_date']==20261127
    assert len(population['rows'])==136
    pentacles_review_data.local_day=trial_review.local_day
    facts=pentacles_review_data.collect(population,20261130,Path(paths.data_file('data/pentacles_demo')), {})
    assert facts['summary']['valid_daily_rows']==136,facts['summary']
    assert not facts['daily_mirror']['missing']
    captured=[]
    def block_paid(cfg,messages,**kwargs):
        captured.append(json.loads(messages[-1]['content']))
        raise ValueError('ACCEPTANCE_PAID_CALL_BLOCKED')
    with patch.object(workflow,'complete',side_effect=block_paid), \
         patch.object(workflow,'store',side_effect=AssertionError('Acceptance must not save a review')):
        trial_review.start({},20261130,fallback=lambda *a: (_ for _ in ()).throw(AssertionError('Wrong review population')))
        deadline=time.monotonic()+45
        while workflow.JOB['running'] and time.monotonic()<deadline:
            time.sleep(.05)
        assert not workflow.JOB['running']
        assert workflow.JOB['error']=='ACCEPTANCE_PAID_CALL_BLOCKED',workflow.JOB['error']
        assert len(captured)==1 and captured[0]['candidate_count']==136
    from full.structure_runtime import snapshot
    from full.strong_pool import ZONE
    view=snapshot('SSE',int(datetime.now(ZONE).strftime('%Y%m%d%H%M%S')))
    assert view['daily_bars'][-1]['date']==20261130
    assert view['map']['asof']==20261130
    assert all(b['independent_groups']>=2 for b in view['positions']['bands'])
    result=dict(ok=True,payload_files_verified=len(manifest['files']),payload_mismatches=mismatches,
        runtime=str(runtime),python=sys.executable,configured_root_matches=True,
        review=dict(observation_day=20261130,original_selection_day=population['data_date'],
                    complete_population=136,valid_daily_rows=facts['summary']['valid_daily_rows'],
                    source_receipts=population['selection_receipts'],missing=[],
                    threaded_workflow_reached_blocked_paid_boundary=True,paid_calls=0,reviews_written=0),
        index=dict(daily_through=view['daily_through'],minute_through=view['minute_through'],
                   frozen_asof=view['map']['asof'],golden_bands=len(view['map']['bands']),
                   displayed_strong_bands=len(view['positions']['bands'])))
    args.report.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(result,ensure_ascii=False))


if __name__=='__main__':
    main()
