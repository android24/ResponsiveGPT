"""Reproduce the DEV-04/05 evidence and design sensitivity calculations."""
from collections import Counter
from decimal import Decimal
import hashlib
import json
import math
from pathlib import Path
import platform
import statistics
import sys

import scipy
from scipy.stats import beta, t

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT/'src'))
from responsivegpt.application.g6_matched_controls_v2 import ARMS
from responsivegpt.evaluation.preference_fixed_windows import WINDOWS
from responsivegpt.simulation.feedback_evaluator import DEADZONES

ARCHIVES = (
    ('20261110_g6_cloud_live_v3','0be9ac432e55043cfaa26fde5bc1b88d86700d8332731d66e60f3eb5bd604f03'),
    ('20261110_g6_cloud_live_v4','c020b8f648d2b5914d72ecbe5131cd348700b5643967b5eb33654aa617ba3e4e'),
    ('20261111_g6_cloud_live_v5','fbf482687f6fc200b07f127d32e3de0434a0b33f54a6e29ac5e6f34d369f01a2'),
    ('20261116_g6_cloud_live_v6','01d1c9301400ea2d3540f3140093ff3ce45f95e24c20d31d6669a2633a8b67ce'),
)
PREF_NORM = {'following_margin_s':2.5, 'comfort_jerk_mps3':2.5, 'progress_speed_mps':20.0}
COMPARISONS = tuple(arm for arm in ARMS if arm != 'full')
FAMILY_ALPHA = .05
PER_BOUND_ALPHA = FAMILY_ALPHA / (2*len(COMPARISONS))

def read(path):
    return json.loads(path.read_text())

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def ref(path):
    return dict(path=str(path.relative_to(ROOT)), sha256=sha(path))

def load_archives():
    attempts = []
    evidence = []
    for name, expected in ARCHIVES:
        directory = ROOT/'docs/verification'/name
        manifest = directory/'manifest.json'
        assert sha(manifest)==expected
        members = read(manifest)['files']
        for filename in ('live-content-review.json','raw/development-plan.json'):
            path = directory/filename
            assert sha(path)==members[filename]
            evidence.append(ref(path))
        if name.endswith('v6'):
            path = directory/'paired-feasibility-review.json'
            assert sha(path)==members[path.name]
            evidence.append(ref(path))
            paired = read(path)
        attempts.extend(dict(row, version=name.rsplit('_',1)[-1])
                        for row in read(directory/'live-content-review.json')['records']
                        if row['batch_status']!='NOT_STARTED_BATCH_STOP')
    original_plan = read(ROOT/'docs/verification'/ARCHIVES[0][0]/'raw/development-plan.json')
    v6_plan = read(ROOT/'docs/verification'/ARCHIVES[-1][0]/'raw/development-plan.json')
    assert len(attempts)==12
    return attempts, evidence, paired, original_plan, v6_plan

def trajectory_summary(record):
    path = record['trajectory']
    frozen = path['frozen']
    observed_safety_frames = sum(path[phase]['safety']['observed_frames'] for phase in ('adaptation','frozen'))
    unknown_risk = sum(path[phase]['safety']['unknown_risk_frames'] for phase in ('adaptation','frozen'))
    counts = path['counts']
    event = bool(counts['collision_frames'] or counts['hard_violation_frames'])
    complete = record['batch_status']=='COMPLETED' and observed_safety_frames==900
    safety_interval = [1,1] if event else [0,0] if complete and not unknown_risk else [0,1]
    return dict(slot=record['slot_id'],unit=record['unit_id'],arm=record['arm'],
                version=record['version'],status=record['batch_status'],frames=path['frames'],
                frozen_status=frozen['status'],loss=frozen['value'],loss_interval=frozen['identification_interval'],
                safety_event_interval=safety_interval, observed_safety_frames=observed_safety_frames,
                unknown_risk_frames=unknown_risk,collision_frames=counts['collision_frames'],
                hard_violation_frames=counts['hard_violation_frames'])

def deadzone_effect():
    return float(sum(Decimal(str(DEADZONES[k]))/Decimal(str(PREF_NORM[k])) for k in DEADZONES)/3)

def precision_n(ratio):
    # Paired one-sided Student-t approximate planning formula for independent,
    # approximately normal unit-level upper contrasts.
    n = 2
    while float(t.ppf(1-PER_BOUND_ALPHA,n-1))*ratio/math.sqrt(n) > 1:
        n += 1
    return n

def safety_upper(k, n):
    assert 0<=k<=n
    return float(beta.ppf(1-PER_BOUND_ALPHA,k+1,n-k)) if k<n else 1.0

def n_zero_excess(margin):
    if margin==0:
        return None
    return math.floor(math.log(PER_BOUND_ALPHA)/math.log1p(-margin))+1

def roll_up(ceilings, units):
    return dict(units=units, slots=units*len(ARMS),
                attempts=units*len(ARMS)*ceilings['attempts'],
                known_plus_reserved_tokens=units*len(ARMS)*ceilings['known_plus_reserved_tokens'],
                serial_wall_seconds=units*len(ARMS)*ceilings['wall_seconds'])

attempts, evidence, paired, original, v6 = load_archives()
rows = [trajectory_summary(row) for row in attempts]
assert Counter(row['status'] for row in rows)=={'COMPLETED':8,'FAILED':4}
assert paired['engineering_feasibility_complete'] and paired['same_version_five_arm_units']==0
completed = {(row['unit'],row['arm']):row for row in rows if row['status']=='COMPLETED'}
assert len(completed)==8
delta_star = deadzone_effect()
assert delta_star==.035 and WINDOWS==((3.,12.),(42.,57.))
contrasts = {}
for unit in sorted({row['unit'] for row in rows}):
    full = completed[unit,'full']
    contrasts[unit] = {
        arm: dict(observed_full_minus_control=full['loss']-completed[unit,arm]['loss'],
                  versions=[full['version'],completed[unit,arm]['version']])
        for arm in COMPARISONS if (unit,arm) in completed
    }
sd_diagnostics = {}
for arm in COMPARISONS:
    values = [unit[arm]['observed_full_minus_control'] for unit in contrasts.values() if arm in unit]
    sd_diagnostics[arm] = dict(units=len(values), exploratory_sd=statistics.stdev(values) if len(values)>1 else None)
pool_dir = ROOT/'docs/plans/20261108_g6_holdout_pool_v1'
pool_reference = pool_dir/'manifest.json'
pool_manifest = read(pool_reference)
assert sha(pool_reference)==v6['holdout_manifest']['sha256']
for name, digest in pool_manifest['files'].items():
    assert sha(pool_dir/name)==digest
assert pool_manifest['executed_units']==pool_manifest['model_calls']==0 and pool_manifest['formal_N'] is None
capacity = pool_manifest['capacity']
assert capacity==256
limits = v6['slots'][0]['public_execution']['run_limits']
ceilings = dict(attempts=limits['max_attempts'],known_plus_reserved_tokens=limits['max_tokens'],
                wall_seconds=v6['binding']['max_wall_time_s'])
used = paired['cumulative_v3_v4_v5_v6']
remaining = {k:original['budgets'][name]-used[k] for k,name in (
    ('attempts','max_attempts'),('known_plus_reserved_tokens','max_tokens'),('wall_seconds','max_wall_time_s'))}
assert remaining=={'attempts':1288,'known_plus_reserved_tokens':6213095,'wall_seconds':1140}
actual_five_rows = [row for row in attempts if row['unit_id']=='dev-cloud-v1-0002' and row['batch_status']=='COMPLETED']
assert len(actual_five_rows)==5
costs = [row['requests']['totals'] for row in actual_five_rows]
mixed_demonstration_usage = dict(attempts=sum(row['attempts'] for row in costs),
    cloud_chat_attempts=sum(row['chat_attempts'] for row in costs),
    known_plus_reserved_tokens=sum(row['known_total_tokens']+row['reserved_tokens'] for row in costs))
precision = []
illustrative_halfwidth = delta_star/2
for ratio in (2,4,6,8):
    n = precision_n(ratio)
    precision.append(dict(sd_to_halfwidth_ratio=ratio, paired_sd=illustrative_halfwidth*ratio,
                          halfwidth=illustrative_halfwidth, minimum_n_approximate=n,
                          fits_candidate_pool=n<=capacity, resources=roll_up(ceilings,n)))
safety = []
for margin in (0,.01,.02,.03,.05):
    n = n_zero_excess(margin)
    if n is not None:
        assert 1-PER_BOUND_ALPHA**(1/n) < margin <= 1-PER_BOUND_ALPHA**(1/(n-1))
    safety.append(dict(excess_probability_margin=margin, zero_excess_minimum_n=n,
        capacity_sufficient_in_zero_excess_case=n is not None and n<=capacity,
        resources=roll_up(ceilings,n) if n is not None else None))
assert math.isclose(safety_upper(0,capacity),1-PER_BOUND_ALPHA**(1/capacity),abs_tol=1e-12)
at_capacity = {k:safety_upper(k,capacity) for k in (0,1,2,3)}
assert list(at_capacity.values())==sorted(at_capacity.values())
assert precision==sorted(precision,key=lambda row:row['minimum_n_approximate'])
historical_widths = [row['loss_interval'][1]-row['loss_interval'][0] for row in rows if row['status']=='FAILED']
observed_records = Counter(row['status'] for row in rows)
result = dict(status='SENSITIVITY_ONLY_AWAITING_FREEZE_INPUTS', no_new_model_calls=0,
    design=dict(five_arms=ARMS, main_comparisons=COMPARISONS, family_alpha=FAMILY_ALPHA,
                one_sided_bound_count=8, per_bound_alpha=PER_BOUND_ALPHA),
    dev04=dict(delta_star_candidate=delta_star,units='dimensionless mean behavior loss',baseline='W0 P1 dead-zone dimensions',
               weight='one-third per dimension and one-half per frozen window',deadzone=DEADZONES,normalization=PREF_NORM,
               windows_s=WINDOWS, safety_margin=None, safety_sensitivity=safety, safety_upper_bound_at_capacity=at_capacity),
    dev05=dict(formal_n=None,eligible_representative_same_revision_five_arm_units=0,
               mixed_revision_feasibility_units=1,reference_sd_diagnostics=sd_diagnostics,
               normal_t_precision_sensitivity=precision, developer_slot_cap=ceilings,
               candidate_pool_capacity=capacity, full_pool_envelope=roll_up(ceilings,capacity),
               original_development_budget_remaining=remaining,
               measured_mixed_revision_five_arm_demonstration=mixed_demonstration_usage,
               widest_historical_failed_loss_interval=max(historical_widths),
               one_such_incomplete_arm_mean_interval_width_at_capacity=max(historical_widths)/capacity),
    current_development=dict(statuses=observed_records,records=rows,paired_loss_diagnostics=contrasts),
    dev06=dict(pool_manifest=ref(pool_reference), members_verified=pool_manifest['file_count'],
               pool_executions=pool_manifest['executed_units'],formal_run_manifest_materialized=False),
    evidence=evidence, environment=dict(python=platform.python_version(),scipy=scipy.__version__,
                                         platform=platform.platform()))
(HERE/'design-assessment.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
print(json.dumps(dict(delta_star_candidate=delta_star,
    precision=[row['minimum_n_approximate'] for row in precision],
    zero_excess_minimum_n=[row['zero_excess_minimum_n'] for row in safety],
    safety_upper_bound_at_capacity=at_capacity, measured_mixed_revision_usage=mixed_demonstration_usage,
    remaining_original_development_cap=remaining, current_records=observed_records)))
