"""Build a blocked formal protocol draft and verify the current holdout boundary."""
import csv
import hashlib
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(ROOT/'src'), str(ROOT)]
from responsivegpt.interface.g6_cloud_development import collect_exposure

BASE = ROOT/'docs/plans/20261028_execution'
V6 = ROOT/'docs/verification/20261116_g6_cloud_live_v6'
CONTRACT = BASE/'contracts/20261107_w0_v1'

def read(path):
    return json.loads(path.read_text())

def ref(path):
    return dict(path=str(path.relative_to(ROOT)),sha256=hashlib.sha256(path.read_bytes()).hexdigest())

def store(name, value):
    (HERE/name).write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n')

assessment = read(HERE/'design-assessment.json')
freeze = read(BASE/'protocol-freeze.json')
assert freeze['formal_protocol_frozen'] is False
index, pool = collect_exposure()
assert index['holdout_manifest']==assessment['dev06']['pool_manifest']
assert pool['formal_N'] is None and pool['executed_units']==pool['model_calls']==0
target_overlap = set(index['target_fingerprints']) & set(index['holdout_target_fingerprints'])
context_overlap = set(index['context_fingerprints']) & set(index['holdout_context_fingerprints'])
assert not target_overlap and not context_overlap
holdout_check = dict(status='PASS_CANDIDATE_POOL_PROVENANCE_AND_EXPOSURE',
    candidate_pool=index['holdout_manifest'],capacity=pool['capacity'],
    verified_pool_members=assessment['dev06']['members_verified'],
    formal_n=None,executed_units=0,model_calls=0,
    owned_sources=len(index['owned_sources']),prepared_sources=len(index['prepared_sources']),
    exposed_target_groups=len(index['target_fingerprints']),exposed_context_groups=len(index['context_fingerprints']),
    target_overlap=0,context_overlap=0, selection=pool['selection_policy'])
store('holdout-integrity.json',holdout_check)
reference = read(V6/'raw/development-plan.json')
for name,digest in reference['source_sha256'].items():
    assert ref(ROOT/name)['sha256']==digest
sources = dict(
    v6_plan=ref(V6/'raw/development-plan.json'), development_summary=ref(HERE/'design-assessment.json'),
    evaluation_contract=ref(CONTRACT/'evaluation-clock-and-missingness.md'),
    safety_contract=ref(CONTRACT/'risk-and-constraint-contract.md'),
    application=reference['source_sha256'], candidate_pool=index['holdout_manifest'],
    holdout_integrity=ref(HERE/'holdout-integrity.json'),
)
# Select the candidate using only contract values and development metadata.
candidate = {key:dict(status='FIXED_BY_G1',value=freeze['fields'][key])
             for key in freeze['required_before_G1_pass']}
def propose(key,value,reason):
    candidate[key]=dict(status='DRAFT',value=value,reason=reason)
def pending(key,reason):
    candidate[key]=dict(status='PENDING',value=None,reason=reason)

propose('primary_metric_formula_direction',dict(
    evaluator='g6_staged_fixed_behavior_v3', direction='smaller_is_better', units='dimensionless',
    window_seconds=assessment['dev04']['windows_s'], windows_weight=[.5,.5],
    normalization=assessment['dev04']['normalization'],
    formula='mean_windows(mean(|mean_gap_over_speed-h_star|/2.5, max(0,rms_jerk-j_star)/2.5, |mean_speed-v_star|/20))'),
    'Existing W0 metric and G6 frozen evaluation, with no fitted weights.')
propose('smallest_effect_delta_star_and_rationale',dict(delta_star=.035,
    anchor='Equal contribution of a reduction by one P1 dead-zone scale in each of three loss components, then equal frozen windows.',
    source=sources['evaluation_contract']), 'Candidate operational interpretation in the stated simulator.')
pending('safety_margin_and_rationale','Task-relevant maximum allowed excess probability and uncertainty basis have not been agreed.')
propose('primary_comparisons_and_multiplicity',dict(
    main=assessment['design']['main_comparisons'], reference='full', contrast='full_minus_control',
    preference_and_safety_joint_upper_bounds=8, family_alpha=.05, one_sided_alpha=.00625,
    substantive_if='preference_U < -delta_star and safety_U < safety_margin',
    preference_estimand='mean paired frozen behavior loss difference over declared independent units',
    safety_estimand='excess probability of at least one collision or recorded hard violation over the whole 900-frame run',
    safety_bound='Exact binomial upper bound on possible Full-only event probability, a conservative upper bound on paired risk difference.'),
    'Candidate Bonferroni family includes both endpoints. Exact method presumes IID units under declared population.')
pending('sample_size_and_independent_unit_rationale',
        'The single mixed-revision unit has no eligible same-revision five-arm variance. Freeze precision target, calibrate paired dispersion and possible excess event frequency, then choose attainable N.')
propose('missing_failure_exclusion_rules',dict(
    denominator='all predeclared paired units', replacement=False, outcome_based_filter=False,
    preference_interval='For valid physical envelopes use [Full_lower-control_upper, Full_upper-control_lower]; report coverage and partial identification separately from sampling error.',
    corrupt_identity_or_clock='mark invalid, disclose, preserve intended denominator; no primary claim without justified compatible bounds',
    safety_interval='[1,1] if any positive observed; [0,0] only with complete valid adjudication; otherwise [0,1].',
    safety_unknown_upper='Count a possible Full-only event when Full upper is 1 and control lower is 0.',
    stops='Keep incomplete runs, events, consumed resources and pending reservations. No opportunistic retry, restart or sample replacement.'),
    'W0 physical bounds and v3-v6 failure records.')
propose('model_and_generation_settings',reference['binding'], 'Current validated development configuration, subject to formal runner verification.')
for key in ('max_model_requests','max_total_tokens','max_wall_time_seconds'):
    pending(key,'Requires fixed N, authorized resources and a formal runner with tested cumulative accounting.')
pending('split_manifest_path','256 candidates verified; no prefix assigned until formal N is fixed.')
pending('run_manifest_path','No formal N, runnable formal entry point or config hashes yet.')
propose('source_data_kb_metric_hashes',sources,'Source tree and candidate data pinned. Formal run configs and KB identity still require final lock.')
pending('holdout_sealed_at','Candidate pool sealed in its own manifest. Formal split and seal timestamp await fixed N.')
pending('formal_frozen_at','After all G6 criteria and formal entry checks pass.')
expected = freeze['required_before_G6_pass']
assert set(candidate)==set(expected)
assert all(candidate[key]['value'] is None for key in expected if candidate[key]['status']=='PENDING')
columns = ('formal_run_id','unit_id','ordinal','arm','config_path','config_sha256','input_sha256',
           'source_sha256','model_binding_sha256','metric_sha256','max_attempts','max_tokens',
           'max_wall_seconds','status','raw_result_path')
template = HERE/'formal-run-manifest.template.csv'
with template.open('w',newline='') as file:
    csv.writer(file).writerow(columns)
with template.open(newline='') as file:
    assert list(csv.DictReader(file))==[]
store('protocol-draft.json',dict(
    schema_version='g6_formal_protocol_draft_v1',plan_id=freeze['plan_id'],
    status='DRAFT_G6_HOLD',executable=False,formal_protocol_frozen=False,
    paid_model_calls_authorized=False, formal_N=None, active_freeze=ref(BASE/'protocol-freeze.json'),
    source=ref(HERE/'design-assessment.json'),pool=holdout_check,fields=candidate,
    future_run_manifest=dict(template=ref(template),row_count=0,per_unit_arm_order=assessment['design']['five_arms'],
                               rule='Materialize exactly N x 5 unique slot IDs from first N sealed candidate ordinals. Keep evaluation targets behind evaluator boundary.',
                               execution_requirement='Dedicated formal entry must check G6 PASS, immutable plan and separate approval.'),
    statistical_sources=[
        dict(title='NIST Exact Binomial Confidence Limits',url='https://www.itl.nist.gov/div898/software/dataplot/refman2/auxillar/exacbici.htm'),
        dict(title='NIST Bonferroni method',url='https://itl.nist.gov/div898/handbook/prc/section4/prc473.htm'),
        dict(title='NIST Upper one-sided confidence interval for a mean',url='https://www.itl.nist.gov/div898/handbook/prc/section2/prc221.htm'),
    ],
))
print(json.dumps(dict(draft_fields=len(candidate), pending_fields=[k for k,v in candidate.items() if v['status']=='PENDING'],
                      candidate_pool=holdout_check,formal_run_rows=0)))
