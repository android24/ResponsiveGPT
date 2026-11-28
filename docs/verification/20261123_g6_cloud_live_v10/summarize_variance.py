"""Summarize the actual seven-unit development variance and retained missingness."""
from collections import Counter
import json
import math
from pathlib import Path
import statistics

from scipy.stats import chi2,t

HERE=Path(__file__).resolve().parent
COMPARISONS=('fixed_profile','full_history_direct','transparent_update','respond_pattern_plus_transparent')
ALPHA_PER_BOUND=.05/8
HALFWIDTH=.035/2

def read(name):
    return json.loads((HERE/name).read_text())

def observed_value(entry):
    trajectory=entry.get('trajectory')
    if entry['batch_status']!='COMPLETED' or not trajectory:
        return None
    frozen=trajectory['frozen']
    return frozen['value'] if frozen['status']=='observed' else None

def interval(entry):
    frozen=entry.get('trajectory',{}).get('frozen',entry.get('declared_missing_frozen',{}))
    return frozen.get('identification_interval')

def planned_n(sd):
    if sd is None:
        return None
    if sd==0:
        return 2
    low,high=2,2
    while t.ppf(1-ALPHA_PER_BOUND,high-1)*sd/math.sqrt(high)>HALFWIDTH:
        high*=2
    while low<high:
        middle=(low+high)//2
        if t.ppf(1-ALPHA_PER_BOUND,middle-1)*sd/math.sqrt(middle)<=HALFWIDTH:
            high=middle
        else:
            low=middle+1
    return low

live=read('cumulative-content-review.json')
proof=read('cumulative-content-review.json')
units={}
for entry in live['records']:
    units.setdefault(entry['unit_id'],{})[entry['arm']]=entry
assert len(units)==7
by_comparison={}
for arm in COMPARISONS:
    deltas=[]
    bounds=[]
    coverage=[]
    for unit,entries in sorted(units.items()):
        full=entries['full']
        other=entries[arm]
        left,right=observed_value(full),observed_value(other)
        value=left-right if left is not None and right is not None else None
        a,b=interval(full),interval(other)
        bound=[a[0]-b[1],a[1]-b[0]] if a is not None and b is not None else None
        if value is not None:
            deltas.append(value)
        bounds.append(bound)
        coverage.append(dict(unit_id=unit,full_status=full['batch_status'],control_status=other['batch_status'],
            full_endpoint_status=full.get('trajectory',{}).get('frozen',{}).get('status'),
            control_endpoint_status=other.get('trajectory',{}).get('frozen',{}).get('status'),
            descriptive_delta=value,identification_interval=bound))
    n=len(deltas)
    sd=statistics.stdev(deltas) if n>=2 else None
    upper_sd=math.sqrt((n-1)*sd*sd/chi2.ppf(.05/4,n-1)) if sd is not None else None
    identified=[sum(bound[k] for bound in bounds)/7 for k in (0,1)] if all(bound is not None for bound in bounds) else None
    by_comparison[arm]=dict(declared_independent_units=7,observed_complete_pairs=n,
        full_cohort_identification_interval=identified,reference_mean=statistics.mean(deltas) if deltas else None,
        reference_sample_sd=sd,conditional_simultaneous_95_sd_upper=upper_sd,
        complete_pair_conditional_precision_n=planned_n(upper_sd),
        preliminary_precision_halfwidth=HALFWIDTH,all_units_observed=n==7,
        interpretation='Conditional normal-theory planning calculation. Missing/censored units retain intervals and prevent unconditional complete-case variance claims.',
        coverage=coverage)
all_pairs=all(record['all_units_observed'] for record in by_comparison.values())
candidate_n=max((record['complete_pair_conditional_precision_n'] or 0) for record in by_comparison.values()) if all_pairs else None
output=dict(status='ACTUAL_DEVELOPMENT_VARIANCE_REVIEW',independent_units=7,
    completed_five_arm_units=proof['method_equivalent_five_arm_units'],comparison_count=4,
    comparisons=by_comparison,all_predeclared_pairs_observed=all_pairs,
    conditional_preference_precision_candidate_n=candidate_n,formal_N=None,
    formal_n_decision='Requires safety criterion, target precision, outcome distribution and resource review.',
    scientific_claims='NOT_EVALUATED')
(HERE/'variance-review.json').write_text(json.dumps(output,ensure_ascii=False,indent=2)+'\n')
print(json.dumps(dict(all_pairs_observed=all_pairs,precision_candidate_n=candidate_n,
    comparisons={arm:{k:v for k,v in row.items() if k in ('observed_complete_pairs','reference_sample_sd','conditional_simultaneous_95_sd_upper','complete_pair_conditional_precision_n')}
                 for arm,row in by_comparison.items()}),ensure_ascii=False))
