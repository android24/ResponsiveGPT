"""New sidecar analysis of old immutable raw data; never rename the original run."""
import gzip
import hashlib
import json
from pathlib import Path
import sys
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2]
sys.path.insert(0,str(ROOT/'src'))
from responsivegpt.evaluation.preference_fixed_windows import FixedWindowPreferenceEvaluator,WINDOWS
OLD=ROOT/'docs/verification/20261108_g6_development_v1'
old_review=json.loads((OLD/'raw-development-review.json').read_text());results=[];emergency=[]
for item in old_review['rows']:
    path=ROOT/item['raw_path'];cfg=json.loads((path/'config.json').read_text())
    targets=json.loads((path/'evaluation/targets.json').read_text())['targets']
    with gzip.open(path/'trajectory.jsonl.gz','rt') as f:rows=[json.loads(line) for line in f]
    metric=FixedWindowPreferenceEvaluator(targets,initial_gap_m=cfg['initial']['gap_m']).score_run(cfg['users'][0],rows)
    assert metric['status']=='observed' and metric['observed_window_count']==4
    for missing in item['metric']['unknown_frames']:
        time=rows[missing['index']]['execution']['outcome']['episode_time_s']
        assert not any(lo<=time<hi for lo,hi in WINDOWS)
        emergency.append(dict(raw_path=item['raw_path'],source_frame=missing['index'],episode_outcome_time_s=time,reason=missing['reason']))
    results.append(dict(raw_path=item['raw_path'],original_run_id=item['run_id'],original_candidate_status=item['metric']['status'],
        original_source_identity_sha256=hashlib.sha256((path/'run_identity.json').read_bytes()).hexdigest(),fixed_window_analysis=metric))
result=dict(status='NEW_SIDECAR_REANALYSIS_OF_UNCHANGED_V1_RAW_NOT_A_NEW_RUN',original_manifest_sha256=hashlib.sha256((OLD/'manifest.json').read_bytes()).hexdigest(),
    original_v1_candidate_statuses=old_review['candidate_metric_statuses'],window_definition_origin='20261107 W0 evaluation-clock-and-missingness.md, predates all G6 results',
    fixed_window_runs_observed=16,fixed_windows_observed=64,all_original_unknown_frames_outside_fixed_windows=True,
    retained_emergency_infeasible_frames=emergency,rows=results)
(HERE/'v1-window-reanalysis.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
print({'original_runs':16,'fixed_windows_observed':64,'retained_outside_window_infeasible_frames':len(emergency)})
