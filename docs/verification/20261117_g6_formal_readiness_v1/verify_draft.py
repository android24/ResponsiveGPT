"""Check the draft conclusions independently of the planning calculations."""
import csv
import json
import math
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
BASE = ROOT/'docs/plans/20261028_execution'

def read(path):
    return json.loads(path.read_text())

draft = read(HERE/'protocol-draft.json')
assessment = read(HERE/'design-assessment.json')
freeze = read(BASE/'protocol-freeze.json')
assert draft['executable'] is draft['paid_model_calls_authorized'] is draft['formal_protocol_frozen'] is False
assert draft['formal_N'] is None and freeze['formal_protocol_frozen'] is False
assert set(draft['fields'])==set(freeze['required_before_G6_pass'])
with (HERE/'formal-run-manifest.template.csv').open(newline='') as file:
    assert list(csv.DictReader(file))==[]
assert draft['pool']['target_overlap']==draft['pool']['context_overlap']==0
alpha=.05/8
safety = assessment['dev04']['safety_sensitivity']
assert [row['zero_excess_minimum_n'] for row in safety]==[None,505,252,167,99]
for row in safety:
    margin = row['excess_probability_margin']
    n = row['zero_excess_minimum_n']
    if n is not None:
        # Probability of zero events at the minimally acceptable p.
        assert (1-margin)**n < alpha <= (1-margin)**(n-1)
for index, upper in assessment['dev04']['safety_upper_bound_at_capacity'].items():
    k = int(index)
    n = draft['pool']['capacity']
    cdf = sum(math.comb(n,i)*upper**i*(1-upper)**(n-i) for i in range(k+1))
    assert math.isclose(cdf,alpha,rel_tol=1e-10)
assert assessment['dev05']['eligible_representative_same_revision_five_arm_units']==0
assert len(assessment['current_development']['records'])==12
command = [sys.executable,'scripts/run_g6_cloud_development.py','check','--plan',str((HERE/'protocol-draft.json').relative_to(ROOT))]
denied = subprocess.run(command,cwd=ROOT,capture_output=True,text=True)
assert denied.returncode and 'versioned development-only draft is required' in denied.stderr
(HERE/'formal-draft-execution-denied.log').write_text(denied.stdout+denied.stderr)
evidence = dict(status='PASS_DRAFT_INTEGRITY',zero_cost_model_calls=0,
                holdout_generated_or_executed=0,formal_run_rows=0,
                draft_command=command,draft_command_exit_code=denied.returncode,
                safety_exact_check='Binomial CDF independently checked for 0-3 possible events and minimum N')
(HERE/'draft-verification.json').write_text(json.dumps(evidence,indent=2)+'\n')
print(json.dumps(evidence))
